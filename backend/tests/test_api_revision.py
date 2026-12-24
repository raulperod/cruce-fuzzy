"""Pruebas de la API de las decisiones tomadas a mano sobre un cruce."""

from __future__ import annotations

import io
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import openpyxl
import pytest
from fastapi.testclient import TestClient

from main import app
from servicios.sesiones import gestor
from tests.ayudantes_salida import generar_descarga
from tests.conftest import escribir_csv
from tests.test_api import crear_sesion, cruzar, subir

FILAS_A = [
    ["NOMBRE", "REVISION"],
    ["Ana Ruiz", "vieja"],
    ["Luis Gil", "vieja"],
    ["Rosa Nava", "vieja"],
    ["Marta Soto", "vieja"],
]
# Marta cruza con 90: con umbral 85 es la única dudosa.
FILAS_B = [["NOMBRE", "CLAVE"], ["ANA RUIZ", "1"], ["LUIS GIL", "2"], ["MARTA SOTA", "3"]]

QUITAR_MARTA = {"indice_a": 3, "accion": "quitar"}
DAR_LUIS_A_ROSA = {"indice_a": 2, "accion": "usar", "indice_b": 1}


@pytest.fixture
def cliente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(gestor, "raiz", tmp_path / "sesiones")
    with TestClient(app) as instancia:
        yield instancia


def con_cruce(cliente: TestClient, tmp_path: Path, **extra: Any) -> tuple[str, str]:
    """Una sesión con el cruce hecho: la sesión y la dirección del cruce."""
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, "a", escribir_csv(tmp_path / "a.csv", FILAS_A))
    subir(cliente, sesion, "b", escribir_csv(tmp_path / "b.csv", FILAS_B))
    tarea = cruzar(cliente, sesion, umbral=85, **extra)
    return sesion, f"/api/sesion/{sesion}/cruce/{tarea}"


def previa(cliente: TestClient, url: str, **cuerpo: Any) -> dict[str, Any]:
    respuesta = cliente.post(
        f"{url}/vista_previa", json={"columnas_a": ["NOMBRE"], "columnas_b": ["CLAVE"]} | cuerpo
    )
    assert respuesta.status_code == 200, respuesta.text
    return dict(respuesta.json())


def filas_de(datos: dict[str, Any]) -> list[int]:
    return [detalle["indice_a"] for detalle in datos["detalles"]]


def descargar(cliente: TestClient, url: str, sesion: str, **cuerpo: Any) -> bytes:
    datos = generar_descarga(
        cliente, f"{url}/salida", {"columnas_a": ["NOMBRE"], "formato": "csv"} | cuerpo
    )
    respuesta = cliente.get(f"/api/sesion/{sesion}/descargas/{datos['id_descarga']}")
    assert respuesta.status_code == 200
    return respuesta.content


def lineas(contenido: bytes) -> list[str]:
    return contenido.decode("utf-8-sig").splitlines()


# --- Vista previa -----------------------------------------------------------


def test_sin_decisiones_la_respuesta_es_la_de_siempre(cliente: TestClient, tmp_path: Path) -> None:
    _, url = con_cruce(cliente, tmp_path)
    datos = previa(cliente, url)
    assert datos == previa(cliente, url, decisiones=[])
    assert datos["columnas"] == ["NOMBRE", "CLAVE", "PUNTUACION", "ESTADO", "VALOR_COMPARADO_B"]
    assert filas_de(datos) == [0, 1, 2, 3]
    assert {detalle["revision"] for detalle in datos["detalles"]} == {None}
    assert datos["conteos"] == {
        "cruzadas": 3,
        "sin_cruce": 1,
        "dudosas": 1,
        "dudosas_revisadas": 0,
        "incompletas": 0,
        "revisadas": 0,
    }


def test_los_conteos_siguen_a_las_decisiones(cliente: TestClient, tmp_path: Path) -> None:
    _, url = con_cruce(cliente, tmp_path)
    datos = previa(cliente, url, decisiones=[QUITAR_MARTA])
    assert datos["conteos"] == {
        "cruzadas": 2,
        "sin_cruce": 2,
        "dudosas": 1,
        "dudosas_revisadas": 1,
        "incompletas": 0,
        "revisadas": 1,
    }
    assert datos["filas"][3] == ["Marta Soto", None, "0", "SIN_CRUCE", ""]
    # La quitada enseña lo más parecido, como cualquier otra sin cruce.
    assert datos["detalles"][3]["revision"] == "QUITADA A MANO"
    assert datos["detalles"][3]["candidato"] == "MARTA SOTA"
    # El archivo de vista previa no gana una columna: lo decidido va en los detalles.
    assert "REVISION" not in datos["columnas"]


def test_cada_filtro_con_decisiones(cliente: TestClient, tmp_path: Path) -> None:
    _, url = con_cruce(cliente, tmp_path)
    decisiones = [QUITAR_MARTA, DAR_LUIS_A_ROSA]

    def filtradas(estado: str) -> list[int]:
        return filas_de(previa(cliente, url, decisiones=decisiones, estado=estado))

    assert filtradas("CRUZADO") == [0, 1, 2]
    assert filtradas("SIN_CRUCE") == [3]
    # Las dudosas son las del programa: decidir una no la saca de la lista.
    assert filtradas("DUDOSO") == [3]
    assert filtradas("REVISADO") == [2, 3]


def test_repetido_sigue_a_las_decisiones(cliente: TestClient, tmp_path: Path) -> None:
    _, url = con_cruce(cliente, tmp_path)
    detalles = previa(cliente, url, decisiones=[DAR_LUIS_A_ROSA])["detalles"]
    assert [detalle["repetido"] for detalle in detalles] == [False, True, True, False]


def test_fila_devuelve_solo_esa_sin_mirar_el_filtro(cliente: TestClient, tmp_path: Path) -> None:
    _, url = con_cruce(cliente, tmp_path)
    datos = previa(cliente, url, decisiones=[QUITAR_MARTA], fila=3, estado="CRUZADO")
    assert filas_de(datos) == [3] and datos["total"] == 1
    assert datos["conteos"]["revisadas"] == 1


@pytest.mark.parametrize(
    "decision",
    [
        {"indice_a": 4, "accion": "confirmar"},
        {"indice_a": 0, "accion": "usar", "indice_b": 3},
        {"indice_a": 0, "accion": "usar"},
        {"indice_a": 2, "accion": "quitar"},
    ],
)
@pytest.mark.parametrize("ruta", ["vista_previa", "salida"])
def test_decision_no_valida_es_un_400(
    cliente: TestClient, tmp_path: Path, decision: dict[str, Any], ruta: str
) -> None:
    _, url = con_cruce(cliente, tmp_path)
    respuesta = cliente.post(
        f"{url}/{ruta}", json={"columnas_a": ["NOMBRE"], "decisiones": [decision]}
    )
    assert respuesta.status_code == 400
    assert respuesta.json()["error"]["codigo"] == "DECISION_NO_VALIDA"


@pytest.mark.parametrize("ruta", ["vista_previa", "salida"])
def test_uno_a_uno_no_admite_una_pareja_ocupada(
    cliente: TestClient, tmp_path: Path, ruta: str
) -> None:
    _, url = con_cruce(cliente, tmp_path, permitir_multiples=False)
    respuesta = cliente.post(
        f"{url}/{ruta}", json={"columnas_a": ["NOMBRE"], "decisiones": [DAR_LUIS_A_ROSA]}
    )
    assert respuesta.status_code == 400
    assert respuesta.json()["error"]["codigo"] == "PAREJA_OCUPADA"


@pytest.mark.parametrize(
    "decisiones",
    [
        [{"indice_a": numero, "accion": "confirmar"} for numero in range(5001)],
        [{"indice_a": -1, "accion": "confirmar"}],
        [{"indice_a": 0, "accion": "borrar"}],
    ],
)
def test_decisiones_mal_formadas(
    cliente: TestClient, tmp_path: Path, decisiones: list[dict[str, Any]]
) -> None:
    _, url = con_cruce(cliente, tmp_path)
    respuesta = cliente.post(f"{url}/vista_previa", json={"decisiones": decisiones})
    assert respuesta.status_code == 422


@pytest.mark.parametrize("ruta", ["vista_previa", "salida"])
@pytest.mark.parametrize(
    "filas",
    [
        [["NOMBRE", "CLAVE"], ["ANA RUIZ", "1"]],
        [["OTRA", "CLAVE"], ["x", "1"], ["y", "2"]],
        # Las mismas filas y columnas, con otras personas: se aplicaba sin avisar.
        [["NOMBRE", "CLAVE"], ["EVA PAZ", "7"], ["PEDRO SOL", "8"], ["MARTA SOTA", "9"]],
    ],
)
def test_otro_b_subido_despues_no_es_un_error_interno(
    cliente: TestClient, tmp_path: Path, filas: list[list[str]], ruta: str
) -> None:
    """Con el resultado abierto se puede volver a subir B: más corto o con otras columnas."""
    sesion, url = con_cruce(cliente, tmp_path)
    subir(cliente, sesion, "b", escribir_csv(tmp_path / "otro.csv", filas))
    respuesta = cliente.post(
        f"{url}/{ruta}", json={"columnas_a": ["NOMBRE"], "decisiones": [DAR_LUIS_A_ROSA]}
    )
    assert respuesta.status_code == 400
    assert "vuelva a cruzar" in respuesta.json()["error"]["mensaje"].lower()


# --- Archivo ----------------------------------------------------------------


def test_el_csv_lleva_revision_solo_con_decisiones(cliente: TestClient, tmp_path: Path) -> None:
    sesion, url = con_cruce(cliente, tmp_path)
    assert lineas(descargar(cliente, url, sesion))[0].split(",")[-1] == "VALOR_COMPARADO_B"

    decisiones = [{"indice_a": 0, "accion": "confirmar"}, QUITAR_MARTA, DAR_LUIS_A_ROSA]
    todas = lineas(descargar(cliente, url, sesion, decisiones=decisiones))
    assert todas[0].split(",")[-1] == "REVISION"
    assert [linea.split(",")[-1].strip('"') for linea in todas[1:]] == [
        "CONFIRMADA",
        "",
        "CAMBIADA A MANO",
        "QUITADA A MANO",
    ]

    sin_cruce = lineas(descargar(cliente, url, sesion, decisiones=decisiones, solo_sin_cruce=True))
    assert len(sin_cruce) == 2 and sin_cruce[1].startswith("Marta Soto")


def test_el_xlsx_lleva_revision(cliente: TestClient, tmp_path: Path) -> None:
    sesion, url = con_cruce(cliente, tmp_path)
    contenido = descargar(cliente, url, sesion, decisiones=[QUITAR_MARTA], formato="xlsx")
    hoja = openpyxl.load_workbook(io.BytesIO(contenido)).worksheets[0]
    valores = [fila[-1] for fila in hoja.iter_rows(values_only=True)]
    assert valores[0] == "REVISION" and valores[-1] == "QUITADA A MANO"


def test_una_columna_propia_revision_no_choca(cliente: TestClient, tmp_path: Path) -> None:
    sesion, url = con_cruce(cliente, tmp_path)
    propia = {"columnas_a": ["NOMBRE", "REVISION"]}
    assert lineas(descargar(cliente, url, sesion, **propia))[0].startswith("NOMBRE,REVISION,")
    con = lineas(descargar(cliente, url, sesion, decisiones=[QUITAR_MARTA], **propia))
    assert con[0].startswith("NOMBRE,A_REVISION,") and con[0].endswith(",REVISION")


# --- Candidatos -------------------------------------------------------------

HOMONIMOS_A = [["NOMBRE", "NACIMIENTO"], ["Ana Ruiz", "05/05/1985"], ["Eva Paz", "S/D"]]
HOMONIMOS_B = [
    ["NOMBRE", "FECHA", "CLAVE"],
    ["ANA RUIZ", "1990-01-01", "1"],
    ["ANA RUIZ", "", "2"],
    ["ANA RUIZ", "1985-05-05", "3"],
    ["EVA PAZ", "1970-01-01", "4"],
    *[[f"PERSONA {numero:02d}", "2000-01-01", "x"] for numero in range(25)],
]


def con_homonimos(cliente: TestClient, tmp_path: Path, **extra: Any) -> str:
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, "a", escribir_csv(tmp_path / "a.csv", HOMONIMOS_A))
    subir(cliente, sesion, "b", escribir_csv(tmp_path / "b.csv", HOMONIMOS_B))
    exacta = {"columna_exacta_a": "NACIMIENTO", "columna_exacta_b": "FECHA"}
    tarea = cruzar(cliente, sesion, umbral=85, **(exacta | extra))
    return f"/api/sesion/{sesion}/cruce/{tarea}"


def pedir(cliente: TestClient, url: str, indice_a: int, **cuerpo: Any) -> dict[str, Any]:
    respuesta = cliente.post(f"{url}/candidatos", json={"indice_a": indice_a} | cuerpo)
    assert respuesta.status_code == 200, respuesta.text
    return dict(respuesta.json())


def test_candidatos_con_columna_exacta(cliente: TestClient, tmp_path: Path) -> None:
    url = con_homonimos(cliente, tmp_path)
    datos = pedir(cliente, url, 0, columnas_a=["NACIMIENTO"], columnas_b=["CLAVE"])
    assert (datos["valor_a"], datos["exacto_a"]) == ("Ana Ruiz", "05/05/1985")
    assert datos["celdas_a"] == ["05/05/1985"]
    assert datos["actual"] == {
        "indice_b": 2,
        "valor": "ANA RUIZ",
        "puntuacion": 100,
        "parecidos": None,
        "celdas": ["3"],
        "exacto": "1985-05-05",
        "situacion_exacta": "igual",
        "usada_por": None,
        "usada_por_fila": None,
    }
    assert datos["uno_a_uno"] is False
    # La actual no se repite, y son cinco además de ella.
    assert len(datos["candidatos"]) == 5 and datos["hay_mas"]
    primeros = [(c["indice_b"], c["situacion_exacta"]) for c in datos["candidatos"][:2]]
    assert primeros == [(0, "distinto"), (1, "sin_dato")]


def test_la_quitada_a_mano_no_culpa_a_la_columna_exacta(
    cliente: TestClient, tmp_path: Path
) -> None:
    """Ana sí tenía una pareja con su fecha: se la quitó una persona."""
    url = con_homonimos(cliente, tmp_path)
    quitar_ana = {"indice_a": 0, "accion": "quitar"}
    ana, eva = previa(cliente, url, columnas_a=[], columnas_b=[], decisiones=[quitar_ana])[
        "detalles"
    ]
    assert (ana["candidato"], ana["motivo"], ana["exacto_a"]) == ("ANA RUIZ", None, None)
    assert eva["motivo"] == "sin_dato_a"


def test_candidatos_de_una_fila_sin_pareja(cliente: TestClient, tmp_path: Path) -> None:
    datos = pedir(cliente, con_homonimos(cliente, tmp_path), 1)
    assert datos["actual"] is None
    primero = datos["candidatos"][0]
    assert (primero["indice_b"], primero["puntuacion"]) == (3, 100)
    assert primero["situacion_exacta"] == "sin_dato"  # la de A no lo tiene


def test_candidatos_sin_columna_exacta(cliente: TestClient, tmp_path: Path) -> None:
    url = con_homonimos(cliente, tmp_path, columna_exacta_a=None, columna_exacta_b=None)
    datos = pedir(cliente, url, 0)
    assert datos["exacto_a"] is None
    assert datos["actual"]["exacto"] is datos["actual"]["situacion_exacta"] is None


def test_candidatos_con_busqueda(cliente: TestClient, tmp_path: Path) -> None:
    url = con_homonimos(cliente, tmp_path)
    datos = pedir(cliente, url, 0, busqueda="persona")
    assert len(datos["candidatos"]) == 20 and datos["hay_mas"]
    datos = pedir(cliente, url, 0, busqueda="paz eva")
    assert [c["indice_b"] for c in datos["candidatos"]] == [3] and not datos["hay_mas"]


def test_se_llega_a_todos_los_homonimos(cliente: TestClient, tmp_path: Path) -> None:
    """Con el nombre idéntico no hay forma de acotar la búsqueda: hay que poder ver más."""
    sesion = crear_sesion(cliente)
    muchos = [["NOMBRE"], *[["JUAN PEREZ"] for _ in range(60)]]
    subir(cliente, sesion, "a", escribir_csv(tmp_path / "a.csv", [["NOMBRE"], ["Juan Perez"]]))
    subir(cliente, sesion, "b", escribir_csv(tmp_path / "b.csv", muchos))
    url = f"/api/sesion/{sesion}/cruce/{cruzar(cliente, sesion)}"
    datos = pedir(cliente, url, 0, limite=100)
    vistas = {datos["actual"]["indice_b"], *(c["indice_b"] for c in datos["candidatos"])}
    assert vistas == set(range(60)) and not datos["hay_mas"]
    datos = pedir(cliente, url, 0, busqueda="juan", limite=40)
    assert len(datos["candidatos"]) == 40 and datos["hay_mas"]


def test_con_umbral_cero_tambien_se_revisa(cliente: TestClient, tmp_path: Path) -> None:
    sesion, _ = con_cruce(cliente, tmp_path)
    url = f"/api/sesion/{sesion}/cruce/{cruzar(cliente, sesion, umbral=0)}"
    assert pedir(cliente, url, 2)["candidatos"]
    previa(cliente, url, decisiones=[{"indice_a": 0, "accion": "usar", "indice_b": 1}])


def test_candidatos_dice_quien_usa_cada_fila(cliente: TestClient, tmp_path: Path) -> None:
    _, url = con_cruce(cliente, tmp_path, permitir_multiples=False)

    def de_luis(**cuerpo: Any) -> tuple[str | None, int | None]:
        datos = pedir(cliente, url, 2, busqueda="luis", **cuerpo)
        # Lo dice el cruce hecho, no el interruptor del paso 3, que pudo moverse después.
        assert datos["uno_a_uno"] is True
        return datos["candidatos"][0]["usada_por"], datos["candidatos"][0]["usada_por_fila"]

    assert de_luis() == ("Luis Gil", 1)
    assert de_luis(decisiones=[{"indice_a": 1, "accion": "quitar"}]) == (None, None)


def test_candidatos_sigue_la_pareja_elegida(cliente: TestClient, tmp_path: Path) -> None:
    _, url = con_cruce(cliente, tmp_path)
    actual = pedir(cliente, url, 2, decisiones=[DAR_LUIS_A_ROSA])["actual"]
    assert actual["indice_b"] == 1 and actual["puntuacion"] < 85
    assert actual["usada_por"] == "Luis Gil"


@pytest.mark.parametrize(
    ("cuerpo", "estado", "codigo"),
    [
        ({"indice_a": 4}, 400, "DECISION_NO_VALIDA"),
        ({"indice_a": 0, "columnas_b": ["NO"]}, 400, "COLUMNA_INEXISTENTE"),
        ({"indice_a": 0, "busqueda": "a"}, 422, None),
        ({"indice_a": 0, "busqueda": "a" * 201}, 422, None),
        ({"indice_a": -1}, 422, None),
        ({"indice_a": 0, "limite": 1001}, 422, None),
    ],
)
def test_candidatos_no_validos(
    cliente: TestClient, tmp_path: Path, cuerpo: dict[str, Any], estado: int, codigo: str | None
) -> None:
    _, url = con_cruce(cliente, tmp_path)
    respuesta = cliente.post(f"{url}/candidatos", json=cuerpo)
    assert respuesta.status_code == estado
    if codigo:
        assert respuesta.json()["error"]["codigo"] == codigo


def test_candidatos_tras_subir_otro_archivo(cliente: TestClient, tmp_path: Path) -> None:
    sesion, url = con_cruce(cliente, tmp_path)
    subir(cliente, sesion, "b", escribir_csv(tmp_path / "otro.csv", FILAS_B[:2]))
    respuesta = cliente.post(f"{url}/candidatos", json={"indice_a": 0})
    assert respuesta.status_code == 400
    assert respuesta.json()["error"]["codigo"] == "DECISION_NO_VALIDA"


def test_la_busqueda_no_va_a_los_registros(
    cliente: TestClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _, url = con_cruce(cliente, tmp_path)
    with caplog.at_level("DEBUG"):
        pedir(cliente, url, 0, busqueda="zutano")
    assert "zutano" not in caplog.text


@pytest.mark.parametrize("campo", ["desplazamiento", "fila"])
def test_una_posicion_desmesurada_se_rechaza(
    cliente: TestClient, tmp_path: Path, campo: str
) -> None:
    """No cabe en el entero de la tabla: daba un error interno."""
    _, url = con_cruce(cliente, tmp_path)
    respuesta = cliente.post(f"{url}/vista_previa", json={"columnas_a": ["NOMBRE"], campo: 2**63})
    assert respuesta.status_code == 422


def test_todas_las_vistas_por_paginas_tienen_tope() -> None:
    """También las de una pantalla nueva: se buscan en la aplicación, no en una lista."""
    esquemas = app.openapi()["components"]["schemas"]
    con_paginas = {
        nombre: esquema["properties"]["desplazamiento"]
        for nombre, esquema in esquemas.items()
        if esquema.get("properties", {}).get("desplazamiento", {}).get("type") == "integer"
    }
    assert len(con_paginas) >= 5
    assert [nombre for nombre, campo in con_paginas.items() if "maximum" not in campo] == []

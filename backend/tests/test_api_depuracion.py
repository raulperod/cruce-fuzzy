"""API de la depuración de duplicados: qué fila se conserva y los archivos que salen."""

from __future__ import annotations

import io
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from config import ajustes
from main import app
from rutas import duplicados as rutas_duplicados
from servicios.sesiones import gestor
from tests.ayudantes_salida import capturar_pesos, generar_con_error, generar_descarga
from tests.conftest import escribir_csv
from tests.test_api_duplicados import buscar, crear_sesion, subir

# Con «ratio» y umbral 90: grupo 1 = filas 0, 4 y 8; los grupos 2 y 3 se encadenan (A≈B y
# B≈C, pero A≉C), así que hay que revisarlos.
FILAS = [
    ["NOMBRE", "ALTA", "NOTA"],
    ["ANA RUIZ", "01/02/2020", "S/D"],
    ["abcdefghijklmnopqrst", "", ""],
    ["abcdefghijklmnopqrxy", "2020-05-01", "x"],
    ["abcdefghijklmnopwxyz", "", ""],
    ["ANA RUIZ", "2021-03-01 00:00:00", "=1+1"],
    ["98765432109876543210", "", ""],
    ["98765432109876543abc", "", ""],
    ["98765432109876dddabc", "", ""],
    ["ANA RUIZ", "05/03/21", "z"],
    ["SOLA", "", ""],
]


@pytest.fixture
def cliente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(gestor, "raiz", tmp_path / "sesiones")
    with TestClient(app) as instancia:
        yield instancia


@pytest.fixture
def sesion(cliente: TestClient, tmp_path: Path) -> str:
    identificador = crear_sesion(cliente)
    subir(cliente, identificador, escribir_csv(tmp_path / "padron.csv", FILAS))
    return identificador


@pytest.fixture
def url(cliente: TestClient, sesion: str) -> str:
    # 85: a tres letras de veinte, los de cada cadena se parecen de dos en dos.
    tarea = buscar(cliente, sesion, algoritmo="ratio", umbral=85)
    return f"/api/sesion/{sesion}/duplicados/{tarea}"


def previa(cliente: TestClient, url: str, **cuerpo: Any) -> dict[str, Any]:
    respuesta = cliente.post(f"{url}/vista_previa", json=cuerpo)
    assert respuesta.status_code == 200, respuesta.text
    return dict(respuesta.json())


def conservadas(datos: dict[str, Any]) -> list[int]:
    return [d["fila"] for d in datos["detalles"] if d["conserva"]]


def error(respuesta: Any) -> tuple[int, str]:
    return respuesta.status_code, respuesta.json()["error"]["codigo"]


# --- Vista previa ------------------------------------------------------------


def test_sin_nada_elegido_propone_la_mas_completa(cliente: TestClient, url: str) -> None:
    datos = previa(cliente, url)
    assert datos["columnas"][:4] == ["GRUPO", "PARECIDO", "REVISAR", "FILA_ORIGINAL"]
    assert datos["total"] == 9
    assert [d["fila"] for d in datos["detalles"]] == [0, 4, 8, 1, 2, 3, 5, 6, 7]
    assert [d["grupo"] for d in datos["detalles"]] == [1, 1, 1, 2, 2, 2, 3, 3, 3]
    # La 0 pierde: su nota es «S/D». De los grupos por revisar no se quita nada.
    assert conservadas(datos) == [4, 1, 2, 3, 5, 6, 7]
    assert datos["conteos"] == {
        "quitadas": 2, "quedan": 8, "pendientes": 2, "decididos": 0, "sin_fecha": 0,
    }  # fmt: skip
    assert (datos["siguiente"], datos["propuesta"]) == (2, None)


@pytest.mark.parametrize(("regla", "fila"), [("primera", 0), ("ultima", 8), ("completa", 4)])
def test_cada_regla(cliente: TestClient, url: str, regla: str, fila: int) -> None:
    assert conservadas(previa(cliente, url, regla=regla, grupo=1)) == [fila]


def test_reciente_con_fechas_mezcladas(cliente: TestClient, url: str) -> None:
    """La de año de dos cifras no se lee como fecha: no gana."""
    decision = {"grupo": 3, "todas": True}
    datos = previa(cliente, url, regla="reciente", columna_fecha="ALTA", decisiones=[decision])
    assert conservadas(datos)[0] == 4
    assert datos["conteos"]["sin_fecha"] == 0
    datos = previa(cliente, url, regla="reciente", columna_fecha="ALTA")
    assert datos["conteos"]["sin_fecha"] == 1


@pytest.mark.parametrize("columna", ["NOTA", "NO ESTÁ"])
def test_columna_de_fecha_que_no_sirve(cliente: TestClient, url: str, columna: str) -> None:
    for ruta in ("vista_previa", "salida"):
        respuesta = cliente.post(
            f"{url}/{ruta}",
            json={"regla": "reciente", "columna_fecha": columna}
            | ({"filas": "depurado"} if ruta == "salida" else {}),
        )
        assert respuesta.status_code in (400, 404)
        assert columna in respuesta.json()["error"]["mensaje"]


def test_un_solo_grupo(cliente: TestClient, url: str) -> None:
    datos = previa(cliente, url, grupo=1, limite=1)
    assert ([d["fila"] for d in datos["detalles"]], datos["total"]) == ([0], 3)
    # La propuesta viene aunque no esté en la página: sin ella, el panel no la marcaría.
    assert (datos["propuesta"], datos["siguiente"]) == (4, 2)
    assert previa(cliente, url, grupo=3)["siguiente"] == 2
    assert cliente.post(f"{url}/vista_previa", json={"grupo": 9}).status_code == 404


def test_decidir_no_mueve_la_lista(cliente: TestClient, url: str) -> None:
    antes = previa(cliente, url, filtro="revisar")
    decisiones = [{"grupo": 2, "conservar": [2]}, {"grupo": 1, "conservar": [0, 8]}]
    datos = previa(cliente, url, filtro="revisar", decisiones=decisiones)
    assert datos["filas"] == antes["filas"]
    assert conservadas(datos) == [2, 5, 6, 7]
    assert [d["decidido"] for d in datos["detalles"]] == [True] * 3 + [False] * 3
    assert datos["conteos"] == {
        "quitadas": 3, "quedan": 7, "pendientes": 1, "decididos": 2, "sin_fecha": 0,
    }  # fmt: skip


@pytest.mark.parametrize("decisiones", [[], [{"grupo": 1, "conservar": [0]}]])
@pytest.mark.parametrize("ruta", ["vista_previa", "salida"])
def test_otro_archivo_subido_despues(
    cliente: TestClient, sesion: str, url: str, tmp_path: Path, decisiones: Any, ruta: str
) -> None:
    """Las mismas filas y columnas, con otras personas: se quitaría a quien no es."""
    otras = [FILAS[0], *[[f"OTRA {n}", "", ""] for n in range(10)]]
    subir(cliente, sesion, escribir_csv(tmp_path / "otro.csv", otras))
    respuesta = cliente.post(f"{url}/{ruta}", json={"decisiones": decisiones, "filas": "depurado"})
    assert error(respuesta) == (400, "DECISION_NO_VALIDA")


@pytest.mark.parametrize("ruta", ["vista_previa", "salida"])
def test_otro_archivo_subido_mientras_se_depura(
    cliente: TestClient,
    sesion: str,
    url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    ruta: str,
) -> None:
    """La huella ya se había comprobado: hay que volver a compararla con la de la búsqueda."""
    otras = [FILAS[0], *[[f"OTRA {n}", "", ""] for n in range(10)]]
    original = rutas_duplicados.depurar

    def con_otra_subida(*argumentos: Any) -> Any:
        depuracion = original(*argumentos)
        subir(cliente, sesion, escribir_csv(tmp_path / "otro.csv", otras))
        return depuracion

    monkeypatch.setattr(rutas_duplicados, "depurar", con_otra_subida)
    if ruta == "vista_previa":
        assert error(cliente.post(f"{url}/vista_previa", json={})) == (400, "DECISION_NO_VALIDA")
        return
    estado = generar_con_error(cliente, f"{url}/salida", {"filas": "depurado", "formato": "csv"})
    assert estado["codigo_error"] == "RESULTADO_CADUCADO"


@pytest.mark.parametrize(
    ("cuerpo", "estado"),
    [
        ({"decisiones": [{"grupo": 1, "conservar": [1]}]}, 400),
        ({"decisiones": [{"grupo": 7, "todas": True}]}, 400),
        ({"decisiones": [{"grupo": 1}]}, 400),
        ({"decisiones": [{"grupo": n, "todas": True} for n in range(5001)]}, 422),
        ({"decisiones": [{"grupo": 1, "conservar": list(range(1001))}]}, 422),
        ({"regla": "reciente"}, 422),
        ({"regla": "otra"}, 422),
    ],
)
def test_no_validas(cliente: TestClient, url: str, cuerpo: Any, estado: int) -> None:
    assert cliente.post(f"{url}/vista_previa", json=cuerpo).status_code == estado
    cuerpo = cuerpo | {"filas": "depurado"}
    assert cliente.post(f"{url}/salida", json=cuerpo).status_code == estado


# --- Descargas ---------------------------------------------------------------


def descargar(cliente: TestClient, url: str, **cuerpo: Any) -> tuple[str, bytes]:
    datos = generar_descarga(cliente, f"{url}/salida", cuerpo)
    sesion = url.split("/")[3]
    archivo = cliente.get(f"/api/sesion/{sesion}/descargas/{datos['id_descarga']}")
    assert archivo.status_code == 200
    return datos["nombre_archivo"], archivo.content


def lineas(contenido: bytes) -> list[str]:
    return contenido.decode("utf-8-sig").splitlines()


def test_depurado_xlsx(cliente: TestClient, url: str) -> None:
    nombre, contenido = descargar(cliente, url, filas="depurado", regla="primera")
    assert nombre == "padron_depurado.xlsx"
    libro = load_workbook(io.BytesIO(contenido))
    assert libro.sheetnames == ["Resultado", "Quitadas"]
    assert [c.value for c in libro["Resultado"][1]] == ["NOMBRE", "ALTA", "NOTA"]
    nombres = [fila[0] for fila in libro["Resultado"].iter_rows(min_row=2, values_only=True)]
    assert nombres == ["ANA RUIZ", *[f[0] for f in FILAS[2:5]], *[f[0] for f in FILAS[6:9]], "SOLA"]
    quitadas = list(libro["Quitadas"].iter_rows(min_row=2, values_only=True))
    assert [fila[:4] for fila in quitadas] == [(6, 1, "2", "REGLA"), (10, 1, "2", "REGLA")]
    # Una fórmula del archivo sigue siendo texto también aquí.
    celda = libro["Quitadas"]["G2"]
    assert (celda.data_type, str(celda.value).lstrip("'")) == ("s", "=1+1")


def test_depurado_xlsx_sin_nada_que_quitar(cliente: TestClient, url: str) -> None:
    todas = [{"grupo": 1, "todas": True}]
    _, contenido = descargar(cliente, url, filas="depurado", decisiones=todas)
    libro = load_workbook(io.BytesIO(contenido))
    assert (libro.sheetnames, libro["Resultado"].max_row) == (["Resultado"], 11)
    respuesta = cliente.post(f"{url}/salida", json={"filas": "quitadas", "decisiones": todas})
    assert respuesta.status_code == 400
    assert "ninguna fila" in respuesta.json()["error"]["mensaje"]


def test_depurado_y_quitadas_csv(cliente: TestClient, url: str) -> None:
    decisiones = [{"grupo": 2, "conservar": [2]}]
    comun: dict[str, Any] = {"formato": "csv", "regla": "ultima", "decisiones": decisiones}
    nombre, contenido = descargar(cliente, url, filas="depurado", **comun)
    assert nombre == "padron_depurado.csv"
    assert len(lineas(contenido)) == 1 + 6
    nombre, contenido = descargar(cliente, url, filas="quitadas", **comun)
    assert nombre == "padron_quitadas.csv"
    assert lineas(contenido)[0] == "FILA_ORIGINAL,GRUPO,SE_CONSERVO,DECISION,NOMBRE,ALTA,NOTA"
    assert [linea.split(",")[:4] for linea in lineas(contenido)[1:]] == [
        ["2", "1", "10", "REGLA"],
        ["6", "1", "10", "REGLA"],
        ["3", "2", "4", "A MANO"],
        ["5", "2", "4", "A MANO"],
    ]


@pytest.mark.parametrize("filas", ["duplicados", "todas"])
def test_las_descargas_de_siempre_no_miran_la_regla(
    cliente: TestClient, url: str, filas: str
) -> None:
    antes = descargar(cliente, url, formato="csv", filas=filas)
    decisiones = [{"grupo": 1, "conservar": [8]}]
    assert (
        descargar(cliente, url, formato="csv", filas=filas, regla="ultima", decisiones=decisiones)
        == antes
    )


def test_tope_de_excel(cliente: TestClient, url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ajustes, "max_filas_excel", 5)
    progreso = generar_con_error(cliente, f"{url}/salida", {"filas": "depurado"})
    assert progreso["codigo_error"] == "DEMASIADAS_FILAS"


def test_el_peso_cuenta_las_dos_hojas(
    cliente: TestClient, url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    pesos = capturar_pesos(monkeypatch)
    descargar(cliente, url, filas="depurado")
    # 8 filas de 3 columnas y 2 quitadas de 7.
    assert pesos[-1]["cifra"] == 8 * 3 + 2 * 7

"""Pruebas de la API del cruce por varias columnas."""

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
from tests.conftest import escribir_csv
from tests.test_api import crear_sesion, cruzar, subir
from tests.test_api_revision import descargar, filas_de, lineas, pedir

FILAS_A = [
    ["PATERNO", "MATERNO", "NOMBRES", "NOMBRE", "DOMICILIO", "FOLIO", "NADA"],
    ["RUIZ", "SOTO", "ANA", "ANA RUIZ SOTO", "Calle Roble 10", "1", ""],
    ["GIL", "", "LUIS", "LUIS GIL", "", "2", "S/D"],
    ["NAVA", "PAZ", "ROSA", "ROSA NAVA PAZ", "Centro 5", "3", ""],
]
FILAS_B = [
    ["COMPLETO", "CALLE", "COLONIA", "CLAVE"],
    ["ANA RUIZ SOTO", "Av. Hidalgo 900", "Norte", "1"],
    ["ANA RUIZ SOTO", "C. Roble 10", "", "2"],
    ["LUIS GIL", "Juárez 4", "Sur", "3"],
]
DOMICILIO = {"columnas_a": ["DOMICILIO"], "columnas_b": ["CALLE", "COLONIA"]}
CON_DOMICILIO = {"columna_b": "COMPLETO", "umbral": 85, "otros_datos": [DOMICILIO]}


@pytest.fixture
def cliente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(gestor, "raiz", tmp_path / "sesiones")
    with TestClient(app) as instancia:
        yield instancia


def con_archivos(cliente: TestClient, tmp_path: Path) -> str:
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, "a", escribir_csv(tmp_path / "a.csv", FILAS_A))
    subir(cliente, sesion, "b", escribir_csv(tmp_path / "b.csv", FILAS_B))
    return sesion


def con_cruce(cliente: TestClient, tmp_path: Path, **cuerpo: Any) -> str:
    sesion = con_archivos(cliente, tmp_path)
    tarea = cruzar(cliente, sesion, **(CON_DOMICILIO | cuerpo))
    return f"/api/sesion/{sesion}/cruce/{tarea}"


def previa(cliente: TestClient, url: str, **cuerpo: Any) -> dict[str, Any]:
    respuesta = cliente.post(
        f"{url}/vista_previa", json={"columnas_a": ["FOLIO"], "columnas_b": ["CLAVE"]} | cuerpo
    )
    assert respuesta.status_code == 200, respuesta.text
    return dict(respuesta.json())


def test_el_domicilio_distingue_a_los_homonimos(cliente: TestClient, tmp_path: Path) -> None:
    datos = previa(cliente, con_cruce(cliente, tmp_path))
    assert [fila[1] for fila in datos["filas"]] == ["2", "3", None]
    ana, luis, rosa = (detalle["parecidos"] for detalle in datos["detalles"])
    assert ana[0] == 100 and 80 <= ana[1] < 100
    assert luis == [100, None]
    assert rosa is None
    # Los parecidos no son columnas de la tabla.
    assert "PUNTUACION" in datos["columnas"]
    assert not [columna for columna in datos["columnas"] if columna.startswith("PARECIDO")]


def test_el_nombre_en_partes_es_un_solo_dato(cliente: TestClient, tmp_path: Path) -> None:
    url = con_cruce(
        cliente,
        tmp_path,
        columna_a="PATERNO",
        unir_a=["MATERNO", "NOMBRES"],
        otros_datos=[],
        umbral=100,
    )
    datos = previa(cliente, url)
    assert [fila[1] for fila in datos["filas"]] == ["1", "3", None]
    assert [detalle["parecidos"] for detalle in datos["detalles"]] == [None] * 3
    assert datos["conteos"]["incompletas"] == 0
    assert pedir(cliente, url, 0)["valor_a"] == "RUIZ SOTO ANA"


def test_el_filtro_de_las_que_les_falto_un_dato(cliente: TestClient, tmp_path: Path) -> None:
    url = con_cruce(cliente, tmp_path)
    datos = previa(cliente, url, estado="INCOMPLETO")
    assert (filas_de(datos), datos["conteos"]["incompletas"]) == ([1], 1)
    # Como las dudosas: decidir una no la saca de la lista.
    quitar = {"indice_a": 1, "accion": "quitar"}
    datos = previa(cliente, url, estado="INCOMPLETO", decisiones=[quitar])
    assert (filas_de(datos), datos["conteos"]["incompletas"]) == ([1], 1)
    assert datos["detalles"][0]["parecidos"] is None


def test_decidir_pone_el_parecido_de_la_elegida(cliente: TestClient, tmp_path: Path) -> None:
    url = con_cruce(cliente, tmp_path)
    usar = {"indice_a": 0, "accion": "usar", "indice_b": 0}
    datos = previa(cliente, url, fila=0, decisiones=[usar])
    del_panel = pedir(cliente, url, 0)["candidatos"][0]
    assert del_panel["indice_b"] == 0
    assert datos["detalles"][0]["parecidos"] == del_panel["parecidos"]
    assert datos["filas"][0][datos["columnas"].index("PUNTUACION")] == str(del_panel["puntuacion"])


def test_candidatos_con_el_parecido_de_cada_dato(cliente: TestClient, tmp_path: Path) -> None:
    url = con_cruce(cliente, tmp_path)
    datos = pedir(cliente, url, 0)
    assert datos["valor_a"] == "ANA RUIZ SOTO"
    assert datos["actual"]["indice_b"] == 1
    assert [len(c["parecidos"]) for c in (datos["actual"], *datos["candidatos"])] == [2, 2, 2]
    datos = pedir(cliente, url, 1, busqueda="hidalgo")
    assert [c["indice_b"] for c in datos["candidatos"]] == [0]
    assert datos["candidatos"][0]["parecidos"][1] is None


def test_la_fila_sin_cruce_enseña_lo_mas_parecido(cliente: TestClient, tmp_path: Path) -> None:
    url = con_cruce(cliente, tmp_path)
    (detalle,) = previa(cliente, url, estado="SIN_CRUCE")["detalles"]
    assert detalle["candidato"] and 0 < detalle["puntuacion_candidato"] < 85


def test_con_columna_exacta(cliente: TestClient, tmp_path: Path) -> None:
    exacta = {"columna_exacta_a": "FOLIO", "columna_exacta_b": "CLAVE"}
    url = con_cruce(cliente, tmp_path, umbral=70, **exacta)
    datos = previa(cliente, url)
    assert [fila[1] for fila in datos["filas"]] == ["1", None, None]
    assert datos["detalles"][1]["motivo"] == "exacto_distinto"
    assert pedir(cliente, url, 0)["actual"]["situacion_exacta"] == "igual"


def test_una_columna_de_numeros_como_principal(cliente: TestClient, tmp_path: Path) -> None:
    """Al decidir se lee sólo un trozo de la columna, y no puede cambiar cómo se escribe."""
    sesion = crear_sesion(cliente)
    lado = [["CLAVE", "ZONA"], ["1.0", "Norte"], ["2.5", "Sur"]]
    subir(cliente, sesion, "a", escribir_csv(tmp_path / "a.csv", lado))
    subir(cliente, sesion, "b", escribir_csv(tmp_path / "b.csv", lado))
    zona = {"columnas_a": ["ZONA"], "columnas_b": ["ZONA"]}
    tarea = cruzar(cliente, sesion, columna_a="CLAVE", columna_b="CLAVE", otros_datos=[zona])
    url = f"/api/sesion/{sesion}/cruce/{tarea}"
    usar = {"indice_a": 0, "accion": "usar", "indice_b": 1}
    cuerpo = {"columnas_a": ["CLAVE"], "columnas_b": ["CLAVE"], "fila": 0}
    cambiada = previa(cliente, url, decisiones=[usar], **cuerpo)
    candidatos = pedir(cliente, url, 0)["candidatos"]
    assert cambiada["detalles"][0]["parecidos"] == candidatos[0]["parecidos"]


# --- Rechazos -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("cuerpo", "columna", "archivo"),
    [
        ({"unir_a": ["NOMBRE"]}, "NOMBRE", "A"),
        ({"unir_b": ["CALLE"]}, "CALLE", "B"),
        ({"otros_datos": [DOMICILIO, DOMICILIO]}, "DOMICILIO", "A"),
        ({"otros_datos": [DOMICILIO | {"columnas_b": ["CALLE", "CALLE"]}]}, "CALLE", "B"),
        ({"columna_exacta_a": "FOLIO", "columna_exacta_b": "CALLE"}, "CALLE", "B"),
    ],
)
def test_una_columna_se_usa_una_sola_vez(
    cliente: TestClient, tmp_path: Path, cuerpo: dict[str, Any], columna: str, archivo: str
) -> None:
    sesion = con_archivos(cliente, tmp_path)
    cuerpo = {"columna_a": "NOMBRE"} | CON_DOMICILIO | cuerpo
    respuesta = cliente.post(f"/api/sesion/{sesion}/cruce", json=cuerpo)
    assert respuesta.status_code == 400, respuesta.text
    mensaje = respuesta.json()["error"]["mensaje"]
    assert f"«{columna}»" in mensaje and f"Archivo {archivo}" in mensaje


@pytest.mark.parametrize(
    "cuerpo",
    [{"unir_a": ["NO ESTA"]}, {"otros_datos": [DOMICILIO | {"columnas_a": ["NO ESTA"]}]}],
)
def test_una_columna_que_no_existe(
    cliente: TestClient, tmp_path: Path, cuerpo: dict[str, Any]
) -> None:
    sesion = con_archivos(cliente, tmp_path)
    cuerpo = {"columna_a": "NOMBRE"} | CON_DOMICILIO | cuerpo
    respuesta = cliente.post(f"/api/sesion/{sesion}/cruce", json=cuerpo)
    assert respuesta.status_code == 400
    assert "NO ESTA" in respuesta.json()["error"]["mensaje"]


def test_un_dato_sin_ningun_valor(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_archivos(cliente, tmp_path)
    vacio = {"columnas_a": ["NADA"], "columnas_b": ["COLONIA"]}
    cuerpo = {"columna_a": "NOMBRE"} | CON_DOMICILIO | {"otros_datos": [vacio]}
    respuesta = cliente.post(f"/api/sesion/{sesion}/cruce", json=cuerpo)
    assert respuesta.status_code == 400
    mensaje = respuesta.json()["error"]["mensaje"]
    assert "«NADA»" in mensaje and "Archivo A" in mensaje


def test_un_dato_que_se_queda_vacio_al_limpiarlo(cliente: TestClient, tmp_path: Path) -> None:
    sesion = crear_sesion(cliente)
    for ranura, nota in (("a", "(*)"), ("b", "Centro")):
        ruta = escribir_csv(tmp_path / f"{ranura}.csv", [["NOMBRE", "NOTA"], ["ANA RUIZ", nota]])
        subir(cliente, sesion, ranura, ruta)
    cuerpo = {
        "columna_a": "NOMBRE",
        "columna_b": "NOMBRE",
        "otros_datos": [{"columnas_a": ["NOTA"], "columnas_b": ["NOTA"]}],
    }
    respuesta = cliente.post(f"/api/sesion/{sesion}/cruce", json=cuerpo)
    assert respuesta.status_code == 400
    assert "«NOTA»" in respuesta.json()["error"]["mensaje"]


@pytest.mark.parametrize(
    "cuerpo",
    [
        {"otros_datos": [DOMICILIO] * 4},
        {"otros_datos": [DOMICILIO | {"columnas_a": ["X"] * 5}]},
        {"otros_datos": [DOMICILIO | {"columnas_b": []}]},
        {"otros_datos": [DOMICILIO | {"importancia": "mucha"}]},
        {"unir_a": ["X"] * 4},
        {"unir_a": [""]},
        {"unir_a": ["X" * 301]},
    ],
)
def test_peticiones_mal_formadas(
    cliente: TestClient, tmp_path: Path, cuerpo: dict[str, Any]
) -> None:
    sesion = crear_sesion(cliente)
    cuerpo = {"columna_a": "NOMBRE"} | CON_DOMICILIO | cuerpo
    assert cliente.post(f"/api/sesion/{sesion}/cruce", json=cuerpo).status_code == 422


# --- Archivo ------------------------------------------------------------------

NUEVAS = ["PARECIDO_NOMBRE", "PARECIDO_DOMICILIO", "DATOS_COMPARADOS"]


def test_el_csv_lleva_el_parecido_de_cada_dato(cliente: TestClient, tmp_path: Path) -> None:
    url = con_cruce(cliente, tmp_path)
    sesion = url.split("/")[3]
    cabecera, ana, luis, rosa = lineas(descargar(cliente, url, sesion))
    assert cabecera.split(",")[-3:] == NUEVAS
    assert ana.split(",")[-3] == "100" and ana.endswith("2 de 2")
    assert luis.split(",")[-3:] == ["100", "", "1 de 2"]
    assert rosa.split(",")[-3:] == ["", "", ""]
    quitar = [{"indice_a": 0, "accion": "quitar"}]
    cabecera, ana, *_ = lineas(descargar(cliente, url, sesion, decisiones=quitar))
    assert cabecera.split(",")[-4:] == [*NUEVAS, "REVISION"]
    assert ana.split(",")[-4:] == ["", "", "", "QUITADA A MANO"]


def test_el_xlsx_lleva_el_parecido_de_cada_dato(cliente: TestClient, tmp_path: Path) -> None:
    url = con_cruce(cliente, tmp_path)
    contenido = descargar(cliente, url, url.split("/")[3], formato="xlsx")
    hoja = openpyxl.load_workbook(io.BytesIO(contenido)).worksheets[0]
    filas = [fila[-3:] for fila in hoja.iter_rows(values_only=True)]
    assert list(filas[0]) == NUEVAS and filas[2] == (100, None, "1 de 2")


def test_unir_columnas_no_añade_nada_al_archivo(cliente: TestClient, tmp_path: Path) -> None:
    url = con_cruce(cliente, tmp_path, otros_datos=[], unir_b=["CLAVE"], umbral=50)
    cabecera = lineas(descargar(cliente, url, url.split("/")[3]))[0]
    assert cabecera == "NOMBRE,PUNTUACION,ESTADO,VALOR_COMPARADO_B"

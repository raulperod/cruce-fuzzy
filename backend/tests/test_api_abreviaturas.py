"""Las abreviaturas equivalentes, por la API: en Cruzar, en Encontrar duplicados y en las
configuraciones guardadas."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from servicios import configuraciones
from tests.conftest import crear_xlsx
from tests.test_api_cabecera import _subir_a, bajar, cliente, hojas, lanzar, sesion

__all__ = ["cliente", "sesion"]

PROPIAS = [{"abreviatura": "SEP", "significado": "Secretaría de Educación Pública"}]


def limpieza(**extra: Any) -> dict[str, Any]:
    return {"abreviaturas": True, "equivalencias": PROPIAS} | extra


def _dos_archivos(cliente: TestClient, sesion: str, tmp_path: Path) -> str:
    a = [["NOMBRE"], ["FCO. HDEZ. GLEZ."], ["SEP Sonora"]]
    b = [["NOMBRE"], ["Secretaría de Educación Pública Sonora"], ["Francisco Hernández González"]]
    for ranura, filas in (("a", a), ("b", b)):
        ruta = crear_xlsx(tmp_path / f"{ranura}.xlsx", {"H": filas})
        _subir_a(cliente, f"/api/sesion/{sesion}/archivos/{ranura}", ruta)
    return f"/api/sesion/{sesion}/cruce"


def _puntuaciones(cliente: TestClient, sesion: str, ruta: str, opciones: Any) -> list[Any]:
    cuerpo = {"columna_a": "NOMBRE", "columna_b": "NOMBRE", "umbral": 95}
    url = lanzar(cliente, ruta, cuerpo | opciones)
    pedido = {"columnas_a": ["NOMBRE"], "columnas_b": ["NOMBRE"], "formato": "xlsx"}
    filas = next(iter(hojas(bajar(cliente, sesion, f"{url}/salida", pedido)).values()))
    assert filas[1][0] == "FCO. HDEZ. GLEZ."
    return [fila[filas[0].index("PUNTUACION")] for fila in filas[1:]]


def test_al_cruzar(cliente: TestClient, sesion: str, tmp_path: Path) -> None:
    ruta = _dos_archivos(cliente, sesion, tmp_path)
    assert _puntuaciones(cliente, sesion, ruta, {"normalizacion": limpieza()}) == [100, 100]
    # Quien no las pide, como las configuraciones de antes, obtiene lo de siempre.
    assert _puntuaciones(cliente, sesion, ruta, {}) == [0, 0]


@pytest.mark.parametrize("tarea", ["cruce", "duplicados"])
def test_una_que_no_vale_no_lanza_nada(
    cliente: TestClient, sesion: str, tmp_path: Path, tarea: str
) -> None:
    ruta = _dos_archivos(cliente, sesion, tmp_path).replace("cruce", tarea)
    cuerpo = {"columna_a": "NOMBRE", "columna_b": "NOMBRE", "columna": "NOMBRE"}
    repetida = [*PROPIAS, {"abreviatura": "sep", "significado": "Septiembre"}]
    respuesta = cliente.post(
        ruta, json=cuerpo | {"normalizacion": limpieza(equivalencias=repetida)}
    )
    assert respuesta.status_code == 400
    assert "dos veces" in respuesta.json()["error"]["mensaje"]
    # Con ellas apagadas no estorban.
    apagadas = limpieza(equivalencias=repetida, abreviaturas=False)
    assert cliente.post(ruta, json=cuerpo | {"normalizacion": apagadas}).status_code == 202
    for malas in ([{"abreviatura": "x" * 41, "significado": "y"}], PROPIAS * 201):
        respuesta = cliente.post(
            ruta, json=cuerpo | {"normalizacion": limpieza(equivalencias=malas)}
        )
        assert respuesta.status_code == 422


def test_la_lista_se_puede_ver(cliente: TestClient) -> None:
    clases = cliente.get("/api/abreviaturas").json()
    assert [clase["nombre"] for clase in clases] == [
        "Nombres y apellidos",
        "Domicilios",
        "Escuelas y dependencias",
    ]
    assert {"significado": "María", "abreviaturas": ["ma", "mª"]} in clases[0]["palabras"]


def _configuracion(normalizacion: dict[str, Any]) -> dict[str, Any]:
    return {
        "formato": "crucefuzzy-configuracion",
        "version": 1,
        "tarea": "duplicados",
        "duplicados": {
            "columna": "NOMBRE",
            "umbral": 90,
            "algoritmo": "ratio",
            "normalizacion": normalizacion,
        },
    }


def test_en_una_configuracion_guardada() -> None:
    def opciones(normalizacion: dict[str, Any]) -> Any:
        leida = configuraciones.leer_configuracion(_configuracion(normalizacion), "duplicados")
        return configuraciones.opciones_de(leida)["normalizacion"]

    assert opciones(limpieza())["equivalencias"] == PROPIAS
    # Una de antes no las lleva: apagadas, para que dé lo mismo que cuando se guardó.
    antigua = opciones({"minusculas": True})
    assert (antigua["abreviaturas"], antigua["equivalencias"]) == (False, [])
    mala = limpieza(equivalencias=[{"abreviatura": "a b", "significado": "c"}])
    with pytest.raises(configuraciones.ConfiguracionInvalida, match="una sola palabra"):
        opciones(mala)

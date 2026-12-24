"""API de configuraciones guardadas: emparejar una configuración con los
archivos de la sesión."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.conftest import crear_xlsx
from tests.test_api import archivos, cliente, crear_sesion  # noqa: F401
from tests.test_api import subir as subir_cruce
from tests.test_api_consolidacion import base, devuelto  # noqa: F401
from tests.test_api_consolidacion import subir as subir_consolidacion
from tests.test_configuraciones import archivo_cruce


def resolver(api: TestClient, sesion: str, tarea: str, configuracion: Any) -> Any:
    return api.post(
        f"/api/sesion/{sesion}/configuracion/resolver",
        json={"tarea_abierta": tarea, "configuracion": configuracion},
    )


def por_campo(respuesta: Any) -> dict[tuple[str, int | None], dict[str, Any]]:
    return {(c["campo"], c["indice"]): c for c in respuesta.json()["columnas"]}


def cruce_de_ejemplo() -> dict[str, Any]:
    """Configuración pensada para los archivos de ``tests.test_api``:
    A tiene NOMBRE y CLAVE; B, NOMBRE y EXPEDIENTE."""
    datos = archivo_cruce()
    datos["cruce"].update(
        columna_a="nombre",
        columna_b="Nombre",
        salida_a=["CLAVE"],
        salida_b=["EXPEDIENTE", "CURP"],
    )
    return datos


def test_resolver_cruce_por_api(cliente: TestClient, archivos: tuple[Path, Path]) -> None:  # noqa: F811
    sesion = crear_sesion(cliente)
    subir_cruce(cliente, sesion, "a", archivos[0])
    subir_cruce(cliente, sesion, "b", archivos[1])

    respuesta = resolver(cliente, sesion, "cruce", cruce_de_ejemplo())
    assert respuesta.status_code == 200
    campos = por_campo(respuesta)
    assert campos[("columna_b", None)]["estado"] == "encontrada"
    assert campos[("columna_b", None)]["columna"] == "NOMBRE"
    assert campos[("salida_b", 1)]["estado"] == "ausente"
    assert respuesta.json()["opciones"]["umbral"] == 85


def test_resolver_sin_archivos_deja_todo_pendiente(cliente: TestClient) -> None:  # noqa: F811
    respuesta = resolver(cliente, crear_sesion(cliente), "cruce", cruce_de_ejemplo())
    assert respuesta.status_code == 200
    assert {c["estado"] for c in respuesta.json()["columnas"]} == {"pendiente"}


def test_resolver_consolidar_usa_columnas_comunes(
    cliente: TestClient,  # noqa: F811
    base: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    sesion = crear_sesion(cliente)
    subir_consolidacion(cliente, sesion, base, "base")
    subir_consolidacion(
        cliente, sesion, devuelto(tmp_path / "uno.xlsx", [["SO/1", "N"]]), "aportaciones"
    )
    otro = crear_xlsx(
        tmp_path / "dos.xlsx", {"Hoja1": [["CLAVE", "PUESTA", "EXTRA"], ["SO/2", "S", "x"]]}
    )
    subir_consolidacion(cliente, sesion, otro, "aportaciones")

    configuracion = {
        "formato": "crucefuzzy-configuracion",
        "version": 1,
        "tarea": "consolidar",
        "consolidar": {
            "columna_clave_base": "id_key",
            "columna_clave_aportacion": "CLAVE",
            "parejas": [
                {"destino": "id_puesta", "origen": "PUESTA"},
                {"destino": "nombre", "origen": "EXTRA"},
            ],
        },
    }
    campos = por_campo(resolver(cliente, sesion, "consolidar", configuracion))
    assert campos[("parejas.origen", 0)]["estado"] == "encontrada"
    # EXTRA sólo está en uno de los devueltos: no es común a todos.
    assert campos[("parejas.origen", 1)]["estado"] == "ausente"
    assert campos[("parejas.destino", 1)]["estado"] == "encontrada"


def test_resolver_separar_por_api(cliente: TestClient, base: Path) -> None:  # noqa: F811
    sesion = crear_sesion(cliente)
    subir_consolidacion(cliente, sesion, base, "base")
    configuracion = {
        "formato": "crucefuzzy-configuracion",
        "version": 1,
        "tarea": "separar",
        "separar": {"columnas": ["ID PUESTA"]},
    }
    campos = por_campo(resolver(cliente, sesion, "separar", configuracion))
    assert campos[("columnas", 0)] == {
        "campo": "columnas",
        "indice": 0,
        "guardada": "ID PUESTA",
        "estado": "encontrada",
        "columna": "id_puesta",
        "parecido": None,
    }


def test_resolver_rechaza_otra_tarea(cliente: TestClient) -> None:  # noqa: F811
    respuesta = resolver(cliente, crear_sesion(cliente), "separar", cruce_de_ejemplo())
    assert respuesta.status_code == 400
    error = respuesta.json()["error"]
    assert error["codigo"] == "CONFIGURACION_INVALIDA"
    assert error["mensaje"] == "Este archivo es una configuración de Cruzar, no de Separar."


def test_resolver_rechaza_lo_que_no_es_json(cliente: TestClient) -> None:  # noqa: F811
    respuesta = cliente.post(
        f"/api/sesion/{crear_sesion(cliente)}/configuracion/resolver",
        content=b"esto no es json",
        headers={"content-type": "application/json"},
    )
    assert respuesta.status_code == 400
    assert respuesta.json()["error"]["mensaje"] == (
        "Este archivo no es una configuración de CruceFuzzy."
    )


def test_resolver_rechaza_cuerpo_grande(cliente: TestClient) -> None:  # noqa: F811
    datos = cruce_de_ejemplo()
    datos["nombre"] = "x" * 70_000
    respuesta = resolver(cliente, crear_sesion(cliente), "cruce", datos)
    assert respuesta.status_code == 400
    assert respuesta.json()["error"]["mensaje"] == (
        "El archivo es demasiado grande para ser una configuración."
    )


def test_resolver_no_registra_nombres_de_columna(
    cliente: TestClient,  # noqa: F811
    archivos: tuple[Path, Path],  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    sesion = crear_sesion(cliente)
    subir_cruce(cliente, sesion, "a", archivos[0])
    with caplog.at_level(logging.INFO):
        resolver(cliente, sesion, "cruce", cruce_de_ejemplo())
    texto = caplog.text
    assert "configuración resuelta" in texto
    for nombre in ("NOMBRE", "EXPEDIENTE", "CLAVE", "CURP"):
        assert nombre not in texto


def test_resolver_cruce_con_columnas_exactas(
    cliente: TestClient,  # noqa: F811
    archivos: tuple[Path, Path],  # noqa: F811
) -> None:
    sesion = crear_sesion(cliente)
    subir_cruce(cliente, sesion, "a", archivos[0])
    subir_cruce(cliente, sesion, "b", archivos[1])
    datos = cruce_de_ejemplo()
    datos["cruce"].update(columna_exacta_a="clave", columna_exacta_b="Expediente")
    respuesta = resolver(cliente, sesion, "cruce", datos)
    assert respuesta.status_code == 200
    campos = por_campo(respuesta)
    assert campos[("columna_exacta_a", None)]["columna"] == "CLAVE"
    assert campos[("columna_exacta_b", None)]["columna"] == "EXPEDIENTE"


def test_resolver_tarea_duplicados(cliente: TestClient, archivos: tuple[Path, Path]) -> None:  # noqa: F811
    sesion = crear_sesion(cliente)
    subir_cruce(cliente, sesion, "a", archivos[0])
    datos = {
        "formato": "crucefuzzy-configuracion",
        "version": 1,
        "tarea": "duplicados",
        "duplicados": {
            "columna": "nombre",
            "columna_exacta": "Clave",
            "umbral": 92,
            "algoritmo": "ratio",
        },
    }
    respuesta = resolver(cliente, sesion, "duplicados", datos)
    assert respuesta.status_code == 200
    campos = por_campo(respuesta)
    assert campos[("columna", None)]["columna"] == "NOMBRE"
    assert campos[("columna_exacta", None)]["columna"] == "CLAVE"
    assert respuesta.json()["opciones"]["umbral"] == 92


def test_resolver_tarea_comparar(cliente: TestClient, archivos: tuple[Path, Path]) -> None:  # noqa: F811
    sesion = crear_sesion(cliente)
    subir_cruce(cliente, sesion, "a", archivos[0])
    subir_cruce(cliente, sesion, "b", archivos[1])
    datos = {
        "formato": "crucefuzzy-configuracion",
        "version": 1,
        "tarea": "comparar",
        "comparar": {"columna_clave_original": "nombre", "columna_clave_nueva": "Nombre"},
    }
    respuesta = resolver(cliente, sesion, "comparar", datos)
    assert respuesta.status_code == 200
    campos = por_campo(respuesta)
    assert campos[("columna_clave_original", None)]["columna"] == "NOMBRE"
    assert campos[("columna_clave_nueva", None)]["columna"] == "NOMBRE"
    assert respuesta.json()["opciones"]["columnas_excluidas"] == []


def test_api_resolver_limpiar(cliente: TestClient, archivos: tuple[Path, Path]) -> None:  # noqa: F811
    datos = {
        "formato": "crucefuzzy-configuracion",
        "version": 1,
        "tarea": "limpiar",
        "limpiar": {
            "columnas": [
                {
                    "nombre": "nombre",
                    "espacios": True,
                    "mayusculas": "mayusculas",
                    "quitar_acentos": True,
                    "conservar_enie": False,
                }
            ]
        },
    }
    sesion = crear_sesion(cliente)
    pendiente = resolver(cliente, sesion, "limpiar", datos)
    assert pendiente.status_code == 200
    assert por_campo(pendiente)[("columnas", 0)]["estado"] == "pendiente"

    subir_cruce(cliente, sesion, "a", archivos[0])
    respuesta = resolver(cliente, sesion, "limpiar", datos)
    assert respuesta.status_code == 200
    campo = por_campo(respuesta)[("columnas", 0)]
    assert campo["estado"] == "encontrada"
    assert campo["columna"] == "NOMBRE"
    assert respuesta.json()["opciones"]["columnas"][0]["mayusculas"] == "mayusculas"


def test_api_resolver_limpiar_sugiere_la_que_solo_se_parece(
    cliente: TestClient,  # noqa: F811
    archivos: tuple[Path, Path],  # noqa: F811
) -> None:
    """«nombres» no es «NOMBRE» ni se le parece por la forma, pero pasa el umbral de 80
    con margen sobre «CLAVE»: se sugiere, y no se aplica sola."""
    datos = {
        "formato": "crucefuzzy-configuracion",
        "version": 1,
        "tarea": "limpiar",
        "limpiar": {
            "columnas": [
                {
                    "nombre": "nombres",
                    "espacios": True,
                    "mayusculas": "sin_cambio",
                    "quitar_acentos": False,
                    "conservar_enie": True,
                }
            ]
        },
    }
    sesion = crear_sesion(cliente)
    subir_cruce(cliente, sesion, "a", archivos[0])
    respuesta = resolver(cliente, sesion, "limpiar", datos)
    assert respuesta.status_code == 200, respuesta.text
    campo = por_campo(respuesta)[("columnas", 0)]
    assert campo["estado"] == "sugerida"
    assert campo["columna"] == "NOMBRE"
    assert campo["parecido"] >= 80


def test_resolver_reglas(cliente: TestClient, archivos: tuple[Path, Path]) -> None:  # noqa: F811
    datos = {
        "formato": "crucefuzzy-configuracion",
        "version": 1,
        "tarea": "reglas",
        "reglas": {
            "reglas": [
                {"clase": "valores", "columna": "nombre", "tipo": "lista", "valores": ["A", "B"]}
            ],
            "columnas_captura": ["CLAVE"],
        },
    }
    sesion = crear_sesion(cliente)
    pendiente = resolver(cliente, sesion, "reglas", datos)
    assert pendiente.status_code == 200
    assert por_campo(pendiente)[("reglas.columnas", 0)]["estado"] == "pendiente"

    subir_cruce(cliente, sesion, "a", archivos[0])
    respuesta = resolver(cliente, sesion, "reglas", datos)
    assert respuesta.status_code == 200
    campos = por_campo(respuesta)
    assert campos[("reglas.columnas", 0)]["estado"] == "encontrada"
    assert campos[("reglas.columnas", 0)]["columna"] == "NOMBRE"
    assert campos[("reglas.columnas", 1)]["columna"] == "CLAVE"
    assert respuesta.json()["opciones"]["proteger"] is False

    datos["reglas"]["contrasena"] = "secreta"
    rechazada = resolver(cliente, sesion, "reglas", datos)
    assert rechazada.status_code == 400
    assert "secreta" not in rechazada.text

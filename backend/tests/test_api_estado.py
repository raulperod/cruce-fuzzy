"""«Estado del servidor» por la API: sólo administradores, y sin nada que no deba salir."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from config import ajustes
from servicios import acceso
from servicios import actividad as modulo_actividad
from servicios.actividad import Apunte
from servicios.sesiones import gestor
from servicios.tareas import registro_tareas
from tests.conftest import CLAVE_ANA, entrar

RUTA = "/api/estado"


@pytest.fixture
def admin(cliente: TestClient) -> TestClient:
    entrar(cliente, "admin", "clave-de-admin-1")
    return cliente


def apuntar(resultado: str = "fallo", trabajo: str = "cruzar", motivo: str = "") -> None:
    acceso.actividad().apuntar(
        Apunte(
            usuario="ana",
            ip="10.0.0.7",
            tipo="TRABAJO_TERMINADO",
            trabajo=trabajo,
            detalle={"archivos": ["PADRON SECRETO.xlsx"]} | ({"motivo": motivo} if motivo else {}),
            resultado=resultado,  # type: ignore[arg-type]
        )
    )


def test_solo_administradores(cliente: TestClient) -> None:
    assert cliente.get(RUTA).status_code == 401
    entrar(cliente, "ana", CLAVE_ANA)
    respuesta = cliente.get(RUTA)
    assert respuesta.status_code == 403
    assert respuesta.json()["error"]["codigo"] == "ACCESO_DENEGADO"


def test_sin_control_de_acceso_no_existe(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "autenticacion_activada", False)
    assert cliente.get(RUTA).status_code == 404


def test_lo_que_responde(admin: TestClient) -> None:
    respuesta = admin.get(RUTA)
    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.headers["cache-control"] == "no-store"
    cuerpo = respuesta.json()
    assert set(cuerpo) == {"avisos", "equipo", "copias", "trabajos", "sesiones", "fallas", "desde"}
    assert cuerpo["equipo"]["disco"]["total"] > 0
    # En las pruebas no hay ninguna copia de la base.
    aviso = next(a for a in cuerpo["avisos"] if a["codigo"] == "COPIA_ATRASADA")
    assert aviso["titulo"] and aviso["que_hacer"]


def test_mirarlo_no_se_apunta(admin: TestClient) -> None:
    antes = acceso.actividad().contar(modulo_actividad.FiltroActividad())
    admin.get(RUTA)
    assert acceso.actividad().contar(modulo_actividad.FiltroActividad()) == antes


def test_fallas_de_la_semana_por_tarea_y_motivo(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    almacen = acceso.actividad()
    reloj = almacen._reloj
    monkeypatch.setattr(almacen, "_reloj", lambda: reloj() - timedelta(days=9))
    apuntar(motivo="ERROR_INTERNO")
    monkeypatch.setattr(almacen, "_reloj", reloj)
    apuntar(motivo="ARCHIVO_CORRUPTO")
    apuntar(motivo="ARCHIVO_CORRUPTO")
    apuntar(trabajo="unir")
    apuntar("bien")
    apuntar("cancelado")
    respuesta = admin.get(RUTA)
    fallas = respuesta.json()["fallas"]
    assert [(f["trabajo"], f["motivo"], f["cuantas"]) for f in fallas] == [
        ("cruzar", "ARCHIVO_CORRUPTO", 2),
        ("unir", "", 1),
    ]
    assert datetime.fromisoformat(fallas[0]["ultima"]).tzinfo is not None
    assert "SECRETO" not in respuesta.text


def test_los_trabajos_dicen_de_quien_son_y_nada_mas(admin: TestClient, tmp_path: Path) -> None:
    sesion = gestor.crear("ana")
    empezo, seguir = threading.Event(), threading.Event()

    def largo(_: object) -> None:
        empezo.set()
        seguir.wait(10)

    registro_tareas.lanzar(sesion, largo, dueno="ana", trabajo="cruzar")
    try:
        assert empezo.wait(10)
        respuesta = admin.get(RUTA)
    finally:
        seguir.set()
    cuerpo = respuesta.json()
    (trabajo,) = cuerpo["trabajos"]
    assert set(trabajo) == {"trabajo", "nombre", "en_cola", "segundos", "porcentaje"}
    assert (trabajo["trabajo"], trabajo["nombre"]) == ("cruzar", "Ana López")
    assert cuerpo["sesiones"] == 1
    assert sesion.identificador not in respuesta.text
    assert str(tmp_path) not in respuesta.text and tmp_path.name not in respuesta.text


def test_un_apunte_danado_no_tumba_la_pantalla(admin: TestClient) -> None:
    apuntar(motivo="ARCHIVO_CORRUPTO")
    apuntar(trabajo="unir", motivo="ARCHIVO_VACIO")
    almacen = acceso.actividad()
    with almacen._cerrojo, almacen._conexion:
        almacen._conexion.execute(
            "UPDATE actividad SET detalle = 'roto', fecha = '9 de enero' WHERE trabajo = 'unir'"
        )
    respuesta = admin.get(RUTA)
    assert respuesta.status_code == 200, respuesta.text
    fallas = {f["trabajo"]: f for f in respuesta.json()["fallas"]}
    assert fallas["cruzar"]["motivo"] == "ARCHIVO_CORRUPTO"
    assert (fallas["unir"]["motivo"], fallas["unir"]["ultima"]) == ("", None)


def test_el_trabajo_de_una_cuenta_borrada_sale_sin_nombre(admin: TestClient) -> None:
    empezo, seguir = threading.Event(), threading.Event()

    def largo(_: object) -> None:
        empezo.set()
        seguir.wait(10)

    registro_tareas.lanzar(gestor.crear("fantasma"), largo, dueno="fantasma", trabajo="cruzar")
    try:
        assert empezo.wait(10)
        respuesta = admin.get(RUTA)
    finally:
        seguir.set()
    assert respuesta.json()["trabajos"][0]["nombre"] == ""
    assert "fantasma" not in respuesta.text

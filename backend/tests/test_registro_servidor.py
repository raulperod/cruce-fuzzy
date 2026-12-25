"""Las trazas del registro del servidor dicen dónde falló, nunca con qué dato (regla 4)."""

from __future__ import annotations

import asyncio
import io
import logging
import sys
import time
from collections.abc import Callable
from pathlib import Path

import polars as pl
import pytest
from fastapi.testclient import TestClient
from uvicorn.logging import DefaultFormatter

from main import app
from servicios.registro_servidor import traza_sin_datos
from servicios.sesiones import Sesion, gestor
from servicios.tareas import ESTADO_ERROR, RegistroTareas, Tarea

# Compuestos: la traza cita las líneas del código, y ahí no deben poder aparecer enteros.
CELDA = "CELDA" + "_DE_MENTIRA"
COLUMNA = "COLUMNA" + "_DE_MENTIRA"


def convertir(*_: object) -> None:
    """Un error real de polars, que cita la columna y el valor."""
    pl.Series(COLUMNA, [CELDA]).cast(pl.Int64)


def capturar(funcion: Callable[[], object]) -> BaseException:
    try:
        funcion()
    except BaseException as error:
        return error
    raise AssertionError("tenía que fallar")


def esperar(tarea: Tarea) -> None:
    limite = time.monotonic() + 10
    while tarea.terminada is None and time.monotonic() < limite:
        time.sleep(0.01)


def escrito(nombre: str, registrar: Callable[[logging.Logger], None]) -> str:
    """Lo que escribe un registro con el formato de uvicorn, que no es el de la aplicación."""
    salida = io.StringIO()
    manejador = logging.StreamHandler(salida)
    manejador.setFormatter(DefaultFormatter("%(levelprefix)s %(message)s", use_colors=False))
    registro = logging.getLogger(nombre)
    registro.addHandler(manejador)
    try:
        registrar(registro)
    finally:
        registro.removeHandler(manejador)
    return salida.getvalue()


def test_el_error_de_polars_si_lleva_datos() -> None:
    """Si polars dejara de citarlos, las pruebas de abajo no probarían nada."""
    texto = str(capturar(convertir))
    assert CELDA in texto and COLUMNA in texto


def test_error_inesperado_en_una_ruta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(gestor, "raiz", tmp_path / "sesiones")
    monkeypatch.setattr(gestor, "crear", convertir)
    with TestClient(app, raise_server_exceptions=False) as cliente:
        assert cliente.post("/api/sesion").status_code == 500

    assert "error no controlado" in caplog.text
    assert "InvalidOperationError" in caplog.text and "in convertir" in caplog.text
    assert CELDA not in caplog.text and COLUMNA not in caplog.text


def test_error_inesperado_en_una_tarea(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    sesion = Sesion(identificador="s" * 43, directorio=tmp_path, creada=0, ultimo_acceso=0)
    tareas = RegistroTareas()
    tarea = tareas.lanzar(sesion, convertir, "prueba", dueno="s")
    esperar(tarea)
    tareas.cerrar()

    assert tarea.estado == ESTADO_ERROR
    assert "InvalidOperationError" in caplog.text and "in convertir" in caplog.text
    assert CELDA not in caplog.text and COLUMNA not in caplog.text


def test_tampoco_en_la_copia_que_escribe_uvicorn() -> None:
    """Starlette relanza el error tras responder y uvicorn lo escribe por su cuenta."""
    error = capturar(convertir)
    texto = escrito(
        "uvicorn.error", lambda r: r.error("Exception in ASGI application\n", exc_info=error)
    )
    assert "Exception in ASGI application" in texto and "InvalidOperationError" in texto
    assert CELDA not in texto and COLUMNA not in texto


def test_tampoco_en_una_tarea_de_asyncio_que_nadie_espero() -> None:
    """asyncio pone el ``repr`` del error en el propio mensaje, no sólo en la traza."""

    def registrar(_: logging.Logger) -> None:
        bucle = asyncio.new_event_loop()
        try:
            futuro = bucle.create_future()
            error = ValueError(CELDA)
            futuro.set_exception(error)
            bucle.call_exception_handler(
                {
                    "message": "Task exception was never retrieved",
                    "exception": error,
                    "future": futuro,
                }
            )
        finally:
            futuro.exception()
            bucle.close()

    texto = escrito("asyncio", registrar)
    assert "Task exception was never retrieved" in texto and "ValueError" in texto
    assert CELDA not in texto


def test_errores_encadenados_agrupados_y_con_notas() -> None:
    def encadenar() -> None:
        try:
            raise KeyError(COLUMNA)
        except KeyError as origen:
            grupo = ExceptionGroup(CELDA, [ValueError(CELDA), OSError(28, CELDA)])
            grupo.add_note(CELDA)
            raise grupo from origen

    texto = traza_sin_datos(capturar(encadenar))
    for clase in ("KeyError", "ExceptionGroup", "ValueError"):
        assert clase in texto
    # El número del sistema (disco lleno) sí: es lo que dice qué hacer y no es un dato.
    assert "OSError [errno 28]" in texto
    assert CELDA not in texto and COLUMNA not in texto


def test_una_cadena_de_errores_en_circulo_termina() -> None:
    uno, otro = ValueError(CELDA), TypeError(CELDA)
    uno.__cause__, otro.__cause__ = otro, uno
    texto = traza_sin_datos(uno)
    assert texto.count("ValueError") == 1 and texto.count("TypeError") == 1


def test_un_aviso_sin_error_no_cambia() -> None:
    texto = escrito("cruce_fuzzy.prueba", lambda r: r.warning("%d filas\nsegunda línea", 3))
    assert texto == "WARNING:  3 filas\nsegunda línea\n"


def test_exc_info_sin_ningun_error_en_curso() -> None:
    assert sys.exc_info() == (None, None, None)
    texto = escrito("cruce_fuzzy.prueba", lambda r: r.warning("hola", exc_info=True))
    assert texto.startswith("WARNING:  hola")

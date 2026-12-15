"""Los almacenes de usuarios y entradas del proceso.

No importa FastAPI. Hay uno de cada por proceso, sobre la misma conexión, el
mismo cerrojo y el mismo reloj (así lo exigen los almacenes). Sólo existen con
el control de acceso activado: con él apagado no se abre ni se crea la base.

Se crean al arrancar (``preparar_almacenes`` desde el ciclo de vida) y, si
alguien los pide antes, al pedirlos. Las pruebas los rehacen sobre otra
carpeta con ``cerrar_almacenes`` + ``preparar_almacenes``, que es también
cómo se simula un reinicio del servidor.
"""

from __future__ import annotations

import contextlib
import sqlite3
import threading

from config import ajustes
from servicios.actividad import AlmacenActividad
from servicios.base_datos import abrir_base
from servicios.entradas import AlmacenEntradas
from servicios.usuarios import AlmacenUsuarios

NOMBRE_BASE = "usuarios.sqlite3"

_cerrojo_creacion = threading.Lock()
_conexion: sqlite3.Connection | None = None
_almacenes: tuple[AlmacenUsuarios, AlmacenEntradas] | None = None
_actividad: AlmacenActividad | None = None


def preparar_almacenes() -> tuple[AlmacenUsuarios, AlmacenEntradas]:
    """Abre la base en ``ajustes.directorio_datos`` y crea los almacenes.

    Usuarios, entradas y actividad, sobre la misma conexión y el mismo cerrojo.
    Si ya estaban creados, devuelve los dos primeros tal cual (la actividad, con
    ``actividad()``).
    """
    global _conexion, _almacenes, _actividad
    with _cerrojo_creacion:
        if _almacenes is None:
            conexion = abrir_base(ajustes.directorio_datos / NOMBRE_BASE)
            cerrojo = threading.Lock()
            _actividad = AlmacenActividad(conexion, cerrojo)
            _almacenes = (AlmacenUsuarios(conexion, cerrojo), AlmacenEntradas(conexion, cerrojo))
            _conexion = conexion
        return _almacenes


def almacenes() -> tuple[AlmacenUsuarios, AlmacenEntradas]:
    """Los almacenes del proceso; se crean si todavía no existían."""
    actuales = _almacenes
    return actuales if actuales is not None else preparar_almacenes()


def conexion_compartida() -> sqlite3.Connection:
    """La conexión de la base que comparten los almacenes del proceso (la abre si hace falta).

    Para observar lo que hacen (las pruebas cuentan sus sentencias o miran si hay una
    transacción abierta). Quien escriba en la base lo hace por los almacenes, que
    toman el cerrojo; nunca directamente por aquí.
    """
    almacenes()
    actual = _conexion
    assert actual is not None  # la acaba de abrir preparar_almacenes
    return actual


def actividad() -> AlmacenActividad:
    """El registro de actividad del proceso, con la conexión y el cerrojo de ``almacenes()``.

    Sólo existe con el control de acceso activado: apagado no se apunta nada ni
    se crea la base. Pedirlo entonces es un error de programación y lanza
    ``RuntimeError`` antes de abrir nada; quien apunta comprueba antes
    ``ajustes.autenticacion_activada`` (las tareas 2 y 3 lo hacen en un solo
    punto). La consola (``herramientas.usuarios``) no pasa por aquí: abre la base
    ella misma, porque se usa antes de activar el control.
    """
    if not ajustes.autenticacion_activada:
        raise RuntimeError(
            "El registro de actividad sólo existe con el control de acceso activado; "
            "compruebe ajustes.autenticacion_activada antes de apuntar."
        )
    actual = _actividad
    if actual is None:
        preparar_almacenes()
        actual = _actividad
    assert actual is not None  # lo acaba de crear preparar_almacenes
    return actual


def cerrar_almacenes() -> None:
    """Cierra la base y olvida los almacenes (al parar el servidor, o en las pruebas)."""
    global _conexion, _almacenes, _actividad
    with _cerrojo_creacion:
        _almacenes = None
        _actividad = None
        if _conexion is not None:
            with contextlib.suppress(sqlite3.Error):
                _conexion.close()
            _conexion = None


def barrer() -> int:
    """Borra las entradas caducadas, si el control está en uso. Devuelve cuántas."""
    actuales = _almacenes
    if actuales is None:
        return 0
    return actuales[1].barrer()

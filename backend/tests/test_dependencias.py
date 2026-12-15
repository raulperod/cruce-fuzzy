"""La lista bloqueada de Linux debe ser la de Windows con sólo lo que cambia por plataforma.

Se instala con `pip install --no-deps`, así que si una versión se desvía o falta un paquete
indirecto, el fallo aparecería en la Raspberry y no aquí.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
WINDOWS = RAIZ / "requirements-bloqueado.txt"
LINUX = RAIZ / "requirements-bloqueado-linux.txt"


def _normalizar(nombre: str) -> str:
    """Nombre canónico según PEP 503."""
    return re.sub(r"[-_.]+", "-", nombre).lower()


def _leer(ruta: Path) -> dict[str, str]:
    paquetes: dict[str, str] = {}
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#"):
            continue
        nombre, version = linea.split("==")
        paquetes[_normalizar(nombre)] = version
    return paquetes


def test_linux_mismas_versiones_que_windows() -> None:
    windows, linux = _leer(WINDOWS), _leer(LINUX)
    comunes = windows.keys() & linux.keys()
    assert comunes, "las dos listas no comparten ningún paquete"
    distintas = {n: (windows[n], linux[n]) for n in comunes if windows[n] != linux[n]}
    assert distintas == {}


def test_linux_solo_difiere_en_lo_de_plataforma() -> None:
    windows, linux = set(_leer(WINDOWS)), set(_leer(LINUX))
    # uvloop: uvicorn[standard] lo pide en todo sistema que no sea Windows (marcador
    # `sys_platform != 'win32'` en su METADATA). Sustituye al bucle de eventos de asyncio.
    # colorama NO está en ninguna: click 8.5.0 ya no lo pide en Windows, y por eso la
    # lista de Windows no lo trae (sólo lo arrastran pytest y otras herramientas de
    # desarrollo, que no entran aquí).
    assert windows - linux == set()
    assert linux - windows == {"uvloop"}


def test_linux_sin_marca_de_orden_y_con_saltos_de_unix() -> None:
    datos = LINUX.read_bytes()
    assert not datos.startswith(b"\xef\xbb\xbf"), "lleva marca de orden de bytes (BOM)"
    assert not datos.startswith((b"\xff\xfe", b"\xfe\xff")), "no está en UTF-8"
    assert b"\r" not in datos, "lleva saltos de línea de Windows"
    datos.decode("utf-8")

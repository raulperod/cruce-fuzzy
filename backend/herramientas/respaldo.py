"""Comando de la copia diaria de la base de usuarios.

Uso, desde la carpeta ``backend``::

    python -m herramientas.respaldo [--antes-de-actualizar | --antes-de-volver] [--carpeta RUTA]

Lo lanza un temporizador del sistema una vez al día (``usuarios-*.sqlite3``) y
``actualizar.sh`` antes de tocar nada (``--antes-de-actualizar``:
``antes-de-actualizar-*.sqlite3``) o antes de un ``--volver``
(``--antes-de-volver``: ``antes-de-volver-*.sqlite3``). Cada clase tiene su propia
cuenta de copias, para que ni las diarias ni las de cada ``--volver`` empujen
fuera la que abre la versión anterior). La base puede estar en uso por el servidor,
así que **no se copia el archivo**: se usa la copia en línea de SQLite
(``Connection.backup``), que da una imagen coherente aunque alguien esté escribiendo.
La copia se escribe en un archivo ``.parcial`` y sólo toma su nombre al
terminar: una falla a medias nunca deja una copia que cuente entre las que se
conservan. **Una copia nunca sustituye a otra**: si el nombre ya existe (dos en
el mismo minuto), se le añaden los segundos o un número. Sólo se imprime el
nombre de la copia, nunca nombres de usuario.
"""

from __future__ import annotations

import argparse
import contextlib
import itertools
import os
import re
import sqlite3
import sys
import time
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from config import ajustes
from herramientas.comun import AnalizadorEnEspanol, FormatoEnEspanol, en_espanol
from servicios.acceso import NOMBRE_BASE

# Fecha, hora (HHMM o, si el minuto ya tenía una, HHMMSS) y un número si también el
# segundo la tenía. Cada clase de copia se poda aparte, con su propio patrón.
_PATRON_COPIA = re.compile(r"^usuarios-(\d{8})-(\d{4}(?:\d{2})?)(?:-(\d+))?\.sqlite3$")
_PATRON_ANTES = re.compile(r"^antes-de-actualizar-(\d{8})-(\d{6})(?:-(\d+))?\.sqlite3$")
_PATRON_VOLVER = re.compile(r"^antes-de-volver-(\d{8})-(\d{6})(?:-(\d+))?\.sqlite3$")
_PATRON_PARCIAL = re.compile(
    r"^(usuarios|antes-de-actualizar|antes-de-volver)-[\d-]+\.sqlite3\.\d+\.parcial(-wal|-shm)?$"
)
_SEGUNDOS_HUERFANO = 3600
# Nombres que se prueban antes de rendirse (nunca se llega: es una guarda).
_MAX_NOMBRES = 1000
# Lo que devuelve el comando si no hay base: actualizar.sh sigue sin copia sólo
# en este caso (ante cualquier otra falla se detiene). No cambiarlo sin cambiar allí.
CODIGO_SIN_BASE = 3

AYUDA_FINAL = """Se lanza desde la carpeta backend. Guarda una copia por ejecución, con la fecha y
la hora en el nombre, y conserva sólo las más recientes (ajuste
CRUCE_COPIAS_BASE_USUARIOS, 7 por defecto). Con --antes-de-actualizar, la copia
se llama antes-de-actualizar-... y se cuenta aparte (ajuste
CRUCE_COPIAS_ANTES_DE_ACTUALIZAR, 3 por defecto); con --antes-de-volver, la de
antes de cada vuelta atrás, antes-de-volver-... (CRUCE_COPIAS_ANTES_DE_VOLVER, 3 por
defecto). Ejemplo:

  python -m herramientas.respaldo --carpeta /var/lib/cruce_fuzzy/respaldos
"""


def listar_copias(carpeta: Path) -> list[Path]:
    """Las copias de la base de ``carpeta``, de las tres clases, ordenadas por nombre.

    No los ``.parcial`` (una copia a medias) ni nada más que haya en la carpeta. Si no
    se puede leer la carpeta, ``OSError``.
    """
    patrones = (_PATRON_COPIA, _PATRON_ANTES, _PATRON_VOLVER)
    return sorted(
        archivo
        for archivo in carpeta.iterdir()
        if archivo.is_file() and any(patron.match(archivo.name) for patron in patrones)
    )


def _abrir_origen(ruta_base: Path) -> sqlite3.Connection:
    """Abre la base en **sólo lectura**: copiar nunca debe escribir en la original.

    ``abrir_base`` marcaría la versión del esquema, crearía la clave que falte y
    se negaría a abrir una base de una versión más nueva, que es justo la que
    hay que poder copiar al volver atrás tras una actualización. Con WAL, leer no
    estorba al servidor ni el servidor a la lectura.
    """
    espera_ms = ajustes.tiempo_espera_base_ms
    conexion = sqlite3.connect(
        f"{ruta_base.resolve().as_uri()}?mode=ro", uri=True, timeout=espera_ms / 1000
    )
    conexion.execute(f"PRAGMA busy_timeout = {int(espera_ms)}")
    return conexion


def _volcar(origen: sqlite3.Connection, parcial: Path) -> None:
    """Copia la base abierta en ``origen`` al archivo ``parcial``."""
    destino = sqlite3.connect(parcial)
    try:
        origen.backup(destino)
        # La copia hereda el modo WAL: se deja en el normal para que sea un solo archivo.
        destino.execute("PRAGMA journal_mode = DELETE")
    finally:
        destino.close()


def _borrar_parciales_viejos(carpeta: Path) -> None:
    """Quita los ``.parcial`` (y sus -wal/-shm) de más de una hora: restos de un corte."""
    limite = time.time() - _SEGUNDOS_HUERFANO
    for archivo in carpeta.iterdir():
        if _PATRON_PARCIAL.match(archivo.name):
            with contextlib.suppress(OSError):
                if archivo.stat().st_mtime < limite:
                    archivo.unlink()


def _orden(coincidencia: re.Match[str]) -> tuple[str, str, int]:
    """Fecha, hora con segundos (``HHMM`` cuenta como ``HHMM00``) y número."""
    fecha, hora, numero = coincidencia.groups()
    return fecha, hora.ljust(6, "0"), int(numero or 1)


def _podar(
    carpeta: Path, conservar: int, nueva: Path, patron: re.Pattern[str] = _PATRON_COPIA
) -> None:
    """Deja ``conservar`` copias de la clase de ``patron`` contando la ``nueva``, que
    nunca se borra.

    Sólo mira los nombres de esa clase: las diarias no cuentan para las de antes de
    actualizar ni al revés. Se excluye la nueva de las candidatas porque, con el
    reloj atrasado, por nombre podría parecer la más vieja.
    """
    otras: list[tuple[tuple[str, str, int], Path]] = []
    for archivo in carpeta.iterdir():
        coincidencia = patron.match(archivo.name)
        if coincidencia and archivo.name != nueva.name:
            otras.append((_orden(coincidencia), archivo))
    otras.sort()
    sobran = len(otras) - max(conservar - 1, 0)
    for _, vieja in otras[: max(sobran, 0)]:
        vieja.unlink()


def _podar_su_clase(
    carpeta: Path, nueva: Path, antes_de_actualizar: bool, antes_de_volver: bool = False
) -> None:
    if antes_de_actualizar:
        _podar(carpeta, ajustes.copias_antes_de_actualizar, nueva, _PATRON_ANTES)
    elif antes_de_volver:
        _podar(carpeta, ajustes.copias_antes_de_volver, nueva, _PATRON_VOLVER)
    else:
        _podar(carpeta, ajustes.copias_base_usuarios, nueva, _PATRON_COPIA)


def _nombres(
    ahora: datetime, antes_de_actualizar: bool, antes_de_volver: bool = False
) -> Iterator[str]:
    """Los nombres que puede llevar la copia, en el orden en que se prueban."""
    con_segundos = f"{ahora:%Y%m%d-%H%M%S}"
    if antes_de_actualizar:
        prefijo = "antes-de-actualizar"
    elif antes_de_volver:
        prefijo = "antes-de-volver"
    else:
        prefijo = "usuarios"
        yield f"{prefijo}-{ahora:%Y%m%d-%H%M}.sqlite3"
    yield f"{prefijo}-{con_segundos}.sqlite3"
    for numero in itertools.count(2):
        yield f"{prefijo}-{con_segundos}-{numero}.sqlite3"


def _enlazar_sin_pisar(parcial: Path, final: Path) -> None:
    """Da a ``parcial`` también el nombre ``final``; si ya existe, ``FileExistsError``.

    ``os.replace`` sustituiría en silencio una copia del mismo nombre. Un enlace
    duro, en cambio, falla si el nombre existe, y de una vez: dos ejecuciones a la
    vez no pueden quedarse con el mismo.
    """
    try:
        os.link(parcial, final)
    except FileExistsError:
        raise
    except OSError:
        # Un disco sin enlaces duros (FAT, alguna unidad de red): se reserva el
        # nombre creándolo sólo si no existe, y se sustituye esa reserva, que es nuestra.
        # La reserva entra en el try desde el principio: una interrupción justo
        # después de crearla no puede dejar un archivo vacío con nombre de copia.
        reservada = False
        try:
            descriptor = os.open(final, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            reservada = True
            os.close(descriptor)
            os.replace(parcial, final)
        except BaseException:
            if reservada:
                with contextlib.suppress(OSError):
                    final.unlink()
            raise


def _poner_nombre(parcial: Path, carpeta: Path, nombres: Iterator[str]) -> Path:
    """Da a la copia terminada el primer nombre libre de ``nombres``."""
    for nombre in itertools.islice(nombres, _MAX_NOMBRES):
        final = carpeta / nombre
        try:
            _enlazar_sin_pisar(parcial, final)
        except FileExistsError:
            continue
        with contextlib.suppress(OSError):  # si queda, se borra con los huérfanos
            parcial.unlink()
        return final
    raise FileExistsError("no queda ningún nombre libre para la copia")


def copiar_base(
    ruta_base: Path,
    carpeta: Path,
    ahora: datetime,
    *,
    podar: bool = True,
    antes_de_actualizar: bool = False,
    antes_de_volver: bool = False,
) -> Path:
    """Guarda una copia coherente de la base en ``carpeta`` y devuelve su ruta.

    Si falla, no queda ningún archivo nuevo y las copias anteriores se conservan:
    la poda sólo se hace una vez la nueva está completa. Con ``podar=False`` se
    omite (la ejecuta quien llama, para informar aparte si falla). Nunca
    sustituye una copia que ya exista (véase ``_enlazar_sin_pisar``).
    """
    carpeta.mkdir(mode=0o700, parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        _borrar_parciales_viejos(carpeta)
    nombres = _nombres(ahora, antes_de_actualizar, antes_de_volver)
    primero = next(nombres)
    # El pid evita que dos ejecuciones del mismo minuto se pisen el parcial.
    parcial = carpeta / f"{primero}.{os.getpid()}.parcial"
    origen = _abrir_origen(ruta_base)
    try:
        try:
            _volcar(origen, parcial)
            with contextlib.suppress(OSError):  # en Windows los permisos no aplican
                os.chmod(parcial, 0o600)
            final = _poner_nombre(parcial, carpeta, itertools.chain([primero], nombres))
        except BaseException:
            with contextlib.suppress(OSError):
                parcial.unlink()
            raise
    finally:
        with contextlib.suppress(sqlite3.Error):
            origen.close()
    if podar:
        _podar_su_clase(carpeta, final, antes_de_actualizar, antes_de_volver)
    return final


def _preparar_analizador() -> argparse.ArgumentParser:
    analizador = en_espanol(
        AnalizadorEnEspanol(
            prog="python -m herramientas.respaldo",
            description="Copia de seguridad de la base de usuarios.",
            epilog=AYUDA_FINAL,
            formatter_class=FormatoEnEspanol,
            add_help=False,
        )
    )
    clase = analizador.add_mutually_exclusive_group()
    clase.add_argument(
        "--antes-de-actualizar",
        action="store_true",
        help="la copia que hace actualizar.sh: se guarda y se cuenta aparte de las diarias",
    )
    clase.add_argument(
        "--antes-de-volver",
        action="store_true",
        help="la copia que hace actualizar.sh --volver: se cuenta aparte de las demás",
    )
    analizador.add_argument(
        "--carpeta",
        type=Path,
        help="carpeta donde guardar las copias (por defecto, «respaldos» junto a la de datos)",
    )
    return analizador


def main(argv: list[str]) -> int:
    """Punto de entrada. Devuelve el código de salida (0 si todo fue bien)."""
    argumentos = _preparar_analizador().parse_args(argv)
    ruta_base = ajustes.directorio_datos / NOMBRE_BASE
    carpeta: Path = argumentos.carpeta or ajustes.directorio_datos.parent / "respaldos"
    # abrir_base crearía una base vacía: copiar «nada» y podar las buenas sería un desastre.
    if not ruta_base.is_file():
        print(
            "No hay base de usuarios que copiar: todavía no se ha creado ningún usuario o la "
            "carpeta de datos no es la correcta (ajuste CRUCE_DIRECTORIO_DATOS). No se hizo "
            "ninguna copia.",
            file=sys.stderr,
        )
        return CODIGO_SIN_BASE
    antes = bool(argumentos.antes_de_actualizar)
    al_volver = bool(argumentos.antes_de_volver)
    try:
        copia = copiar_base(
            ruta_base,
            carpeta,
            datetime.now(),
            podar=False,
            antes_de_actualizar=antes,
            antes_de_volver=al_volver,
        )
    except (sqlite3.Error, OSError):
        print(
            "No se pudo hacer la copia de la base de usuarios. Compruebe que hay espacio en el "
            "disco y que se puede escribir en la carpeta de copias, o inténtelo de nuevo en "
            "unos segundos si el servidor está trabajando. Las copias anteriores no se "
            "tocaron.",
            file=sys.stderr,
        )
        return 1
    except KeyboardInterrupt:
        print("\nCancelado. No se hizo ninguna copia.", file=sys.stderr)
        return 1
    print(f"Copia hecha: {copia.name}")
    try:
        _podar_su_clase(carpeta, copia, antes, al_volver)
    except OSError:
        # La copia ya está hecha y es buena: esto no es una falla de la copia.
        print(
            "Aviso: la copia se hizo, pero no se pudieron borrar las antiguas. Revise los "
            "permisos de la carpeta de copias; si no se arregla, se irán acumulando.",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

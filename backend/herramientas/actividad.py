"""Comando para comprobar y sacar el registro de actividad.

Uso, desde la carpeta ``backend``::

    python -m herramientas.actividad verificar [--copias CARPETA]
    python -m herramientas.actividad exportar [--desde AAAA-MM-DD] [--hasta AAAA-MM-DD]
                                              [--salida ARCHIVO]

Pensado para quien instala el servidor, que puede tenerlo arrancado. **Sólo lee**:
abre la base en sólo lectura (como ``herramientas.respaldo``), no escribe en ella ni
apunta nada en el registro (para ejecutarlo ya hace falta tener acceso a la
Raspberry). No necesita que el control de acceso esté activado, pero respeta
``CRUCE_DIRECTORIO_DATOS``.

``verificar`` recorre la cadena entera (cada ejecución es un proceso nuevo, así que
nunca se aprovecha lo comprobado antes) y la compara con cada copia de la carpeta
de respaldos. Sale con 0 si todo cuadra (los avisos no cambian el código), con 1
si hay un problema en la base o en alguna copia y con 3 (``CODIGO_SIN_BASE``, el
mismo de ``herramientas.respaldo``) si todavía no hay base: sin administrador no hay
registro que comprobar, y ``comprobar.sh`` no debe decir que se ha tocado. Lo usa
``comprobar.sh``.

``exportar`` da el mismo CSV que la descarga de la aplicación.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import re
import sqlite3
import sys
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import NoReturn

from config import ajustes
from errores import ArchivoCorrupto, ErrorAplicacion, RecursoNoEncontrado, ServidorOcupado
from herramientas.comun import AnalizadorEnEspanol, FormatoEnEspanol, en_espanol
from herramientas.respaldo import CODIGO_SIN_BASE, listar_copias
from servicios.acceso import NOMBRE_BASE
from servicios.actividad import (
    PRIMER_DIA_FILTRO,
    ULTIMO_DIA_FILTRO,
    AlmacenActividad,
    Integridad,
    abrir_solo_lectura,
    filtro_por_dias,
)
from servicios.actividad_csv import csv_actividad
from servicios.usuarios import nombres_de_cuentas

__all__ = ["CODIGO_SIN_BASE", "main"]

AYUDA_FINAL = """Se lanza desde la carpeta backend. Sólo lee: no cambia la base ni apunta nada.
verificar sale con 0 si todo cuadra, con 1 si hay un problema y con 3 si todavía no
hay base de usuarios. Ejemplos:

  python -m herramientas.actividad verificar
  python -m herramientas.actividad exportar --desde 2026-01-01 --salida actividad.csv
"""


@contextlib.contextmanager
def _abierta(ruta_base: Path) -> Iterator[sqlite3.Connection]:
    """La base en sólo lectura, cerrada siempre al salir."""
    conexion = abrir_solo_lectura(ruta_base)
    try:
        yield conexion
    finally:
        with contextlib.suppress(sqlite3.Error):
            conexion.close()


def _dia(texto: str) -> date:
    try:
        dia = date.fromisoformat(texto)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"«{texto}» no es una fecha. Escríbala así: AAAA-MM-DD (por ejemplo, 2026-11-04)."
        ) from None
    # Como en la API: antes no hay apuntes y en los extremos del calendario no se puede
    # pasar el día a la hora local.
    if not PRIMER_DIA_FILTRO <= dia <= ULTIMO_DIA_FILTRO:
        raise argparse.ArgumentTypeError(
            f"«{texto}» está fuera de las fechas admitidas. Escriba un día entre "
            f"{PRIMER_DIA_FILTRO.isoformat()} y {ULTIMO_DIA_FILTRO.isoformat()}."
        )
    return dia


def _decir_fecha(momento: datetime | None) -> str:
    if momento is None:
        return ""
    try:
        return f" desde el {momento.astimezone():%Y-%m-%d}"
    except (OverflowError, ValueError, OSError):
        return ""


# --- verificar ------------------------------------------------------------------------


@dataclass(frozen=True)
class _Comparada:
    """Una copia y lo que salió al compararla: su ``Integridad`` o, si no se pudo, por qué."""

    copia: Path
    resultado: Integridad | None
    error: str | None = None


def _verificar(argumentos: argparse.Namespace, ruta_base: Path) -> int:
    explicita: Path | None = argumentos.copias
    carpeta = explicita or ajustes.directorio_datos.parent / "respaldos"
    if explicita is not None and not carpeta.is_dir():
        print(
            f"La carpeta de copias «{carpeta}» no existe. Compruebe el nombre que escribió.",
            file=sys.stderr,
        )
        return 1
    fallos = 0
    with _abierta(ruta_base) as conexion:
        registro = AlmacenActividad(conexion, threading.Lock())
        base = registro.verificar()
        if base.integra:
            if base.comprobados == 0:
                print("Registro de actividad: íntegro (todavía no hay apuntes).")
            else:
                print(
                    f"Registro de actividad: íntegro. {_apuntes(base.comprobados, 'comprobado')}"
                    f"{_decir_fecha(base.desde)}."
                )
        else:
            fallos += 1
            print(f"Registro de actividad: ATENCIÓN. {base.problema}", file=sys.stderr)
            print(
                "El registro se modificó fuera de la aplicación. Conserve las copias de "
                "la carpeta de respaldos y avise a quien instaló el servidor.",
                file=sys.stderr,
            )
        if base.aviso:
            print(f"Aviso: {base.aviso}")
        try:
            copias = listar_copias(carpeta) if carpeta.is_dir() else []
        except OSError:
            # La base sí se leyó: decir «no se pudo leer la base» confundiría.
            print(
                f"No se pudo leer la carpeta de copias «{carpeta}»: compruebe que se puede "
                "leer. Sin ella, el registro no se comparó con las copias.",
                file=sys.stderr,
            )
            return 1
        if not copias:
            print(f"No hay copias de la base en «{carpeta}» con las que comparar.")
        comparadas = [_comparar(registro, copia) for copia in copias]
    for comparada in comparadas:
        fallos += _contar(comparada, comparadas)
    return 1 if fallos else 0


def _apuntes(cifra: int, adjetivo: str = "") -> str:
    """«1 apunte comprobado», «27 apuntes comprobados»: el plural según la cifra."""
    plural = "" if cifra == 1 else "s"
    texto = f"{cifra} apunte{plural}"
    return f"{texto} {adjetivo}{plural}" if adjetivo else texto


def _comparar(registro: AlmacenActividad, copia: Path) -> _Comparada:
    try:
        return _Comparada(copia, registro.comparar_con_copia(copia))
    except ServidorOcupado:
        # Reintentable: no dice nada de la copia, pero no se puede dar por comprobada.
        return _Comparada(
            copia,
            None,
            "no se pudo comparar porque la base está ocupada. Vuelva a intentarlo en unos "
            "segundos.",
        )
    except (RecursoNoEncontrado, ArchivoCorrupto) as error:
        return _Comparada(copia, None, f"PROBLEMA. {error.mensaje}")


def _restaurada(rota: Integridad, comparadas: list[_Comparada]) -> Path | None:
    """La copia que lo más probable es que se restaurara: cuadra y termina justo antes
    del apunte donde ``rota`` deja de cuadrar (desde ahí, la base cuenta otra historia)."""
    if rota.apunte is None:
        return None
    for otra in comparadas:
        resultado = otra.resultado
        if resultado is not None and resultado.integra and resultado.ultimo == rota.apunte - 1:
            return otra.copia
    return None


def _contar(comparada: _Comparada, comparadas: list[_Comparada]) -> int:
    """Lo dice en pantalla y devuelve 1 si es un problema, 0 si no."""
    nombre = comparada.copia.name
    resultado = comparada.resultado
    if resultado is None:
        print(f"Copia «{nombre}»: {comparada.error}", file=sys.stderr)
        return 1
    if not resultado.integra:
        print(f"Copia «{nombre}»: PROBLEMA. {resultado.problema}", file=sys.stderr)
        restaurada = _restaurada(resultado, comparadas)
        if restaurada is not None:
            print(
                f"  La base cuadra con la copia «{restaurada.name}» hasta su último apunte y "
                "deja de cuadrar con ésta justo después: lo normal es que se restaurara "
                f"«{restaurada.name}». Si fue así, aparte las copias posteriores a ella. "
                "Si nadie volvió a una copia, no aparte nada y avise a quien administra el "
                "servidor: puede ser una manipulación, y esas copias son la prueba.",
                file=sys.stderr,
            )
        return 1
    print(f"Copia «{nombre}»: cuadra con la base ({_apuntes(resultado.comprobados)}).")
    if resultado.aviso:
        print(f"Aviso sobre la copia «{nombre}»: {resultado.aviso}")
    return 0


# --- exportar -------------------------------------------------------------------------


def _escribir(contenido: bytes, salida: Path | None) -> int:
    if salida is None:
        sys.stdout.buffer.write(contenido)
        sys.stdout.buffer.flush()
        return 0
    try:
        # «x»: nunca se escribe encima de un archivo que ya existe (podría ser la base).
        descriptor = os.open(salida, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        print(
            f"Ya existe «{salida}». Elija otro nombre para el archivo o bórrelo antes.",
            file=sys.stderr,
        )
        return 1
    except OSError:
        print(
            f"No se pudo crear «{salida}». Compruebe que la carpeta existe y que se puede "
            "escribir en ella.",
            file=sys.stderr,
        )
        return 1
    try:
        with os.fdopen(descriptor, "wb") as archivo:
            archivo.write(contenido)
    except OSError:
        with contextlib.suppress(OSError):
            salida.unlink()
        print(
            f"No se pudo escribir «{salida}». Compruebe que queda espacio en el disco.",
            file=sys.stderr,
        )
        return 1
    print(f"Archivo guardado: {salida}", file=sys.stderr)
    return 0


def _exportar(argumentos: argparse.Namespace, ruta_base: Path) -> int:
    desde: date | None = argumentos.desde
    hasta: date | None = argumentos.hasta
    if desde is not None and hasta is not None and hasta < desde:
        print(
            "La fecha «hasta» es anterior a la fecha «desde»: no habría ningún apunte. "
            "Revise las fechas.",
            file=sys.stderr,
        )
        return 1
    filtro = filtro_por_dias(desde=desde, hasta=hasta)
    tope = ajustes.max_filas_csv_actividad
    with _abierta(ruta_base) as conexion:
        filas = AlmacenActividad(conexion, threading.Lock()).consultar_con_tope(filtro, tope)
        if filas is None:
            cifra = f"{tope:,}".replace(",", " ")
            print(
                f"Hay más de {cifra} apuntes con esas fechas y no caben en un archivo. "
                "Por favor, afine las fechas (--desde y --hasta) y vuelva a exportar.",
                file=sys.stderr,
            )
            return 1
        # Sin ``AlmacenUsuarios``, que puede escribir: sólo se leen los nombres.
        contenido = csv_actividad(filas, nombres_de_cuentas(conexion))
    return _escribir(contenido, argumentos.salida)


# --- analizador y entrada -------------------------------------------------------------


class _Analizador(AnalizadorEnEspanol):
    """Los errores de uso, en español y con las órdenes de este comando."""

    def error(self, message: str) -> NoReturn:
        print(f"No se pudo entender la orden: {_traducir(message)}", file=sys.stderr)
        print(f"Para ver cómo se usa, escriba: {self.prog} --help", file=sys.stderr)
        sys.exit(2)


def _traducir(mensaje: str) -> str:
    if mensaje.startswith("the following arguments are required:"):
        return "Falta la orden (verificar o exportar)."
    if mensaje.startswith("unrecognized arguments:"):
        return f"No se reconoce: {mensaje.split(':', 1)[1].strip()}."
    if "invalid choice:" in mensaje:
        elegida = mensaje.split("invalid choice:", 1)[1].split("(", 1)[0].strip()
        return f"No existe la orden {elegida}. Las órdenes son verificar y exportar."
    if "expected one argument" in mensaje:
        opcion = mensaje.removeprefix("argument ").split(":", 1)[0]
        return f"A {opcion} le falta su valor."
    fecha = re.match(r"argument (--desde|--hasta): (.*)", mensaje, re.DOTALL)
    if fecha is not None:
        # Los mensajes de ``_dia``, ya en español.
        return f"En {fecha.group(1)}: {fecha.group(2)}"
    return "Los datos escritos no son válidos."


def _preparar_analizador() -> argparse.ArgumentParser:
    analizador = en_espanol(
        _Analizador(
            prog="python -m herramientas.actividad",
            description="Comprobación y exportación del registro de actividad.",
            epilog=AYUDA_FINAL,
            formatter_class=FormatoEnEspanol,
            add_help=False,
        )
    )
    ordenes = analizador.add_subparsers(dest="orden", required=True, title="órdenes")
    verificar = en_espanol(
        ordenes.add_parser(
            "verificar",
            help="comprueba que el registro no se ha tocado, también frente a las copias",
            formatter_class=FormatoEnEspanol,
            add_help=False,
        )
    )
    verificar.add_argument(
        "--copias",
        type=Path,
        help="carpeta con las copias de la base (por defecto, «respaldos» junto a la de datos)",
    )
    exportar = en_espanol(
        ordenes.add_parser(
            "exportar",
            help="saca el registro en un CSV para abrir con Excel",
            formatter_class=FormatoEnEspanol,
            add_help=False,
        )
    )
    exportar.add_argument(
        "--desde", type=_dia, metavar="AAAA-MM-DD", help="primer día (entra), hora local"
    )
    exportar.add_argument(
        "--hasta", type=_dia, metavar="AAAA-MM-DD", help="último día (entra entero), hora local"
    )
    exportar.add_argument(
        "--salida",
        type=Path,
        help="archivo donde guardar el CSV (por defecto, la pantalla); no pisa uno que exista",
    )
    return analizador


def main(argv: list[str]) -> int:
    """Punto de entrada. Devuelve el código de salida (0 si todo fue bien)."""
    argumentos = _preparar_analizador().parse_args(argv)
    ruta_base = ajustes.directorio_datos / NOMBRE_BASE
    # Abrir una base inexistente en sólo lectura falla, pero con un mensaje técnico.
    if not ruta_base.is_file():
        print(
            "No hay base de usuarios: todavía no se ha creado ningún usuario o la carpeta de "
            "datos no es la correcta (ajuste CRUCE_DIRECTORIO_DATOS).",
            file=sys.stderr,
        )
        return CODIGO_SIN_BASE
    try:
        if argumentos.orden == "verificar":
            return _verificar(argumentos, ruta_base)
        return _exportar(argumentos, ruta_base)
    except ErrorAplicacion as error:
        print(f"No se pudo completar: {error.mensaje}", file=sys.stderr)
        return 1
    except (sqlite3.Error, OSError):
        # Sin el detalle técnico: carpeta inaccesible, base corrupta, ocupada o anterior
        # al registro de actividad.
        print(
            "No se pudo leer la base de usuarios. Compruebe que la carpeta de datos es la "
            "correcta y que se puede leer, que la aplicación ya arrancó al menos una vez "
            "con esta versión, o inténtelo de nuevo en unos segundos si el servidor está "
            "trabajando.",
            file=sys.stderr,
        )
        return 1
    except KeyboardInterrupt:
        print("\nCancelado.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

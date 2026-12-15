"""Comando para editar el archivo de ajustes del servidor sin romperlo.

Uso, desde la carpeta ``backend``::

    python -m herramientas.entorno normalizar DOMINIO
    python -m herramientas.entorno --archivo RUTA anadir-host DOMINIO
    python -m herramientas.entorno --archivo RUTA quitar-host DOMINIO
    python -m herramientas.entorno --archivo RUTA poner CLAVE VALOR

Lo usa el instalador de la Raspberry sobre ``/etc/cruce_fuzzy/entorno``: añadir un
dominio a una lista JSON con ``sed`` es frágil, y un archivo roto deja el servicio sin
arrancar. El archivo se reescribe entero en un temporal de la misma carpeta y se
sustituye de golpe (``os.replace``), conservando su modo y su dueño; los saltos de
línea del original no se tocan, y una línea nueva lleva los mismos (``\r\n`` en un
archivo escrito en Windows). Con una clave repetida se cambia la última: es la que
aplica systemd.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import NoReturn

from herramientas.comun import AnalizadorEnEspanol, FormatoEnEspanol, en_espanol

__all__ = [
    "anadir_host_permitido",
    "main",
    "normalizar_dominio",
    "poner_ajuste",
    "quitar_host_permitido",
]

_DOMINIO = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_CLAVE = re.compile(r"^CRUCE_[A-Z0-9_]+$")
# Sin el salto: ``[^\r\n]`` y ``\r?$`` para que una línea con ``\r\n`` también case.
_LINEA_HOSTS = re.compile(r"^CRUCE_HOSTS_PERMITIDOS='([^\r\n]*)'[ \t]*(?=\r?$)", re.MULTILINE)

AYUDA_FINAL = """Se lanza desde la carpeta backend. Ejemplos:

  python -m herramientas.entorno normalizar https://Cruce.Ejemplo.MX/
  python -m herramientas.entorno --archivo /etc/cruce_fuzzy/entorno anadir-host cruce.ejemplo.mx
  python -m herramientas.entorno --archivo /etc/cruce_fuzzy/entorno quitar-host viejo.ejemplo.mx
  python -m herramientas.entorno --archivo /etc/cruce_fuzzy/entorno poner CRUCE_TAMANO_MAXIMO_MB 95
"""


def normalizar_dominio(texto: str) -> str:
    """El dominio en minúsculas, sin espacios, ``http(s)://`` ni barra final.

    No admite puerto: ``Host`` se compara sin él.
    """
    limpio = texto.strip()
    for esquema in ("https://", "http://"):
        if limpio.lower().startswith(esquema):
            limpio = limpio[len(esquema) :]
            break
    limpio = limpio.rstrip("/").lower()
    if _DOMINIO.fullmatch(limpio) is None:
        raise ValueError(
            f'"{texto}" no es un nombre de dominio válido. '
            "Escríbalo como cruce.sudominio.com, sin https:// ni barras."
        )
    return limpio


def _salto(texto: str) -> str:
    """El final de línea del archivo: el de Windows si lo usa, si no el de Unix."""
    return "\r\n" if "\r\n" in texto else "\n"


def _con_salto_final(texto: str) -> str:
    return texto if texto == "" or texto.endswith("\n") else texto + _salto(texto)


def _ultima(patron: re.Pattern[str], texto: str) -> re.Match[str] | None:
    """La última línea que casa: con una clave repetida, systemd aplica la última."""
    encontradas = list(patron.finditer(texto))
    return encontradas[-1] if encontradas else None


def _lista_de_hosts(encontrada: re.Match[str]) -> list[str]:
    """La lista JSON de la línea de hosts, o un error en español si no lo es."""
    try:
        lista = json.loads(encontrada.group(1))
    except json.JSONDecodeError:
        lista = None
    if not isinstance(lista, list) or not all(isinstance(host, str) for host in lista):
        raise ValueError(
            "La línea CRUCE_HOSTS_PERMITIDOS del archivo no es una lista válida, así que no se "
            "tocó. Revísela a mano: debe ser como "
            """CRUCE_HOSTS_PERMITIDOS='["192.168.1.50","localhost"]'."""
        )
    return lista


def _con_hosts(texto_entorno: str, encontrada: re.Match[str], lista: list[str]) -> str:
    nueva = f"CRUCE_HOSTS_PERMITIDOS='{json.dumps(lista, separators=(',', ':'))}'"
    return texto_entorno[: encontrada.start()] + nueva + texto_entorno[encontrada.end() :]


def anadir_host_permitido(texto_entorno: str, dominio: str) -> str:
    """Añade ``dominio`` a la lista de ``CRUCE_HOSTS_PERMITIDOS``, sin repetirlo.

    Conserva las comillas simples (sin ellas, systemd quitaría las dobles de la lista)
    y no toca las demás líneas. Sin la línea, la crea al final. El dominio se
    normaliza aquí (``normalizar_dominio``): uno mal escrito nunca entra tal cual.
    """
    dominio = normalizar_dominio(dominio)
    encontrada = _ultima(_LINEA_HOSTS, texto_entorno)
    if encontrada is None:
        return _con_salto_final(texto_entorno) + (
            f"CRUCE_HOSTS_PERMITIDOS='{json.dumps([dominio], separators=(',', ':'))}'"
            + _salto(texto_entorno)
        )
    lista = _lista_de_hosts(encontrada)
    if dominio in lista:
        return texto_entorno
    return _con_hosts(texto_entorno, encontrada, [*lista, dominio])


def quitar_host_permitido(texto_entorno: str, dominio: str) -> str:
    """Quita ``dominio`` de la lista de ``CRUCE_HOSTS_PERMITIDOS`` (todas las veces que esté).

    Es lo contrario de ``anadir_host_permitido``: el instalador lo usa al cambiar el
    nombre de fuera, para que el anterior no siga admitido. El dominio se normaliza
    igual, así que sólo se pueden quitar nombres de dominio: la IP de la oficina y
    ``localhost`` no pasan la validación y nunca se quitan por error. Sin la línea, o
    sin el dominio en ella, no cambia nada.
    """
    dominio = normalizar_dominio(dominio)
    encontrada = _ultima(_LINEA_HOSTS, texto_entorno)
    if encontrada is None:
        return texto_entorno
    lista = _lista_de_hosts(encontrada)
    if dominio not in lista:
        return texto_entorno
    return _con_hosts(texto_entorno, encontrada, [host for host in lista if host != dominio])


def poner_ajuste(texto_entorno: str, clave: str, valor: str) -> str:
    """Pone ``clave=valor``: sustituye la línea activa o la añade al final.

    Una línea comentada con la misma clave no cuenta y no se toca. Si la clave está
    más de una vez, cambia la última, que es la que cuenta.
    """
    if _CLAVE.fullmatch(clave) is None:
        raise ValueError(
            f'"{clave}" no es un ajuste de CRUCE_FUZZY. Los ajustes empiezan por CRUCE_ y '
            "sólo llevan mayúsculas, números y guiones bajos."
        )
    if "\n" in valor or "\r" in valor:
        raise ValueError("El valor de un ajuste no puede tener saltos de línea.")
    linea = f"{clave}={valor}"
    patron = re.compile(rf"^{re.escape(clave)}=[^\r\n]*", re.MULTILINE)
    encontrada = _ultima(patron, texto_entorno)
    if encontrada is None:
        return _con_salto_final(texto_entorno) + linea + _salto(texto_entorno)
    return texto_entorno[: encontrada.start()] + linea + texto_entorno[encontrada.end() :]


def _reescribir(archivo: Path, nuevo: str) -> None:
    """Sustituye el archivo por ``nuevo`` de golpe, con el mismo modo y dueño."""
    original = archivo.stat()
    descriptor, nombre = tempfile.mkstemp(
        prefix=f".{archivo.name}.", suffix=".nuevo", dir=archivo.parent
    )
    temporal = Path(nombre)
    try:
        with os.fdopen(descriptor, "wb") as destino:
            destino.write(nuevo.encode("utf-8"))
            # Al disco antes de reemplazar: si se va la luz justo después, el archivo
            # nuevo no puede quedar vacío y dejar al servicio sin ajustes.
            destino.flush()
            os.fsync(destino.fileno())
        os.chmod(temporal, original.st_mode & 0o7777)
        if hasattr(os, "chown"):
            os.chown(temporal, original.st_uid, original.st_gid)
        os.replace(temporal, archivo)
        if os.name == "posix":
            with contextlib.suppress(OSError):
                descriptor_carpeta = os.open(archivo.parent, os.O_RDONLY)
                try:
                    os.fsync(descriptor_carpeta)
                finally:
                    os.close(descriptor_carpeta)
    except BaseException:
        with contextlib.suppress(OSError):
            temporal.unlink()
        raise


def _editar(archivo: Path, transformar: Callable[[str], str]) -> str | None:
    """Lee, transforma y escribe. Devuelve el texto nuevo, o ``None`` si no cambió nada."""
    # newline="": los saltos de línea del original se conservan tal cual.
    with archivo.open(encoding="utf-8", newline="") as origen:
        antes = origen.read()
    despues = transformar(antes)
    if despues == antes:
        return None
    _reescribir(archivo, despues)
    return despues


class _Analizador(AnalizadorEnEspanol):
    def traducir(self, mensaje: str) -> str:
        if mensaje.startswith("the following arguments are required:"):
            faltan = mensaje.split(":", 1)[1].strip()
            if "orden" in faltan:
                return "Falta la orden (normalizar, anadir-host, quitar-host o poner)."
            return f"Falta un dato obligatorio: {faltan}."
        if "invalid choice:" in mensaje:
            elegida = mensaje.split("invalid choice:", 1)[1].split("(", 1)[0].strip()
            return (
                f"No existe la orden {elegida}. Las órdenes son normalizar, anadir-host, "
                "quitar-host y poner."
            )
        return super().traducir(mensaje)


def _preparar_analizador() -> argparse.ArgumentParser:
    analizador = en_espanol(
        _Analizador(
            prog="python -m herramientas.entorno",
            description="Edición segura del archivo de ajustes del servidor.",
            epilog=AYUDA_FINAL,
            formatter_class=FormatoEnEspanol,
            add_help=False,
        )
    )
    analizador.add_argument(
        "--archivo",
        type=Path,
        help="archivo de ajustes que se edita (obligatorio con anadir-host, quitar-host y poner)",
    )
    ordenes = analizador.add_subparsers(dest="orden", required=True, title="órdenes")
    normalizar = en_espanol(
        ordenes.add_parser(
            "normalizar",
            help="escribe el dominio normalizado (sin https://, barras ni mayúsculas)",
            formatter_class=FormatoEnEspanol,
            add_help=False,
        )
    )
    normalizar.add_argument("dominio")
    anadir = en_espanol(
        ordenes.add_parser(
            "anadir-host",
            help="añade un dominio a CRUCE_HOSTS_PERMITIDOS",
            formatter_class=FormatoEnEspanol,
            add_help=False,
        )
    )
    anadir.add_argument("dominio")
    quitar = en_espanol(
        ordenes.add_parser(
            "quitar-host",
            help="quita un dominio de CRUCE_HOSTS_PERMITIDOS",
            formatter_class=FormatoEnEspanol,
            add_help=False,
        )
    )
    quitar.add_argument("dominio")
    poner = en_espanol(
        ordenes.add_parser(
            "poner",
            help="pone un ajuste CRUCE_… (sustituye el que hay o lo añade)",
            formatter_class=FormatoEnEspanol,
            add_help=False,
        )
    )
    poner.add_argument("clave")
    poner.add_argument("valor")
    return analizador


def _falta_archivo(analizador: argparse.ArgumentParser, orden: str) -> NoReturn:
    analizador.error(f"the following arguments are required: --archivo (para {orden})")


def main(argv: list[str]) -> int:
    """Punto de entrada. Devuelve el código de salida (0 si todo fue bien)."""
    analizador = _preparar_analizador()
    argumentos = analizador.parse_args(argv)
    archivo: Path | None = argumentos.archivo
    try:
        if argumentos.orden == "normalizar":
            print(normalizar_dominio(argumentos.dominio))
            return 0
        if archivo is None:
            _falta_archivo(analizador, argumentos.orden)
        if argumentos.orden == "anadir-host":
            # Antes de abrir el archivo: un dominio inválido no depende de él.
            dominio = normalizar_dominio(argumentos.dominio)
            cambio = _editar(archivo, lambda texto: anadir_host_permitido(texto, dominio))
            print(
                f"Se añadió {dominio} a los nombres permitidos en {archivo}."
                if cambio is not None
                else f"{dominio} ya estaba entre los nombres permitidos."
            )
            return 0
        if argumentos.orden == "quitar-host":
            dominio = normalizar_dominio(argumentos.dominio)
            cambio = _editar(archivo, lambda texto: quitar_host_permitido(texto, dominio))
            print(
                f"Se quitó {dominio} de los nombres permitidos en {archivo}."
                if cambio is not None
                else f"{dominio} no estaba entre los nombres permitidos."
            )
            return 0
        clave, valor = argumentos.clave, argumentos.valor
        cambio = _editar(archivo, lambda texto: poner_ajuste(texto, clave, valor))
        print(
            f"Se puso {clave}={valor} en {archivo}."
            if cambio is not None
            else f"{clave}={valor} ya estaba."
        )
        return 0
    except UnicodeDecodeError:
        # Antes que ValueError: UnicodeDecodeError es una subclase suya.
        print(
            f"«{archivo}» no está escrito en UTF-8, así que no se tocó. Guárdelo en "
            "UTF-8 y vuelva a intentarlo.",
            file=sys.stderr,
        )
        return 1
    except PermissionError:
        print(
            f"No hay permiso para leer o modificar «{archivo}». Vuelva a lanzarlo con sudo.",
            file=sys.stderr,
        )
        return 1
    except FileNotFoundError:
        print(f"No existe el archivo «{archivo}». Compruebe la ruta.", file=sys.stderr)
        return 1
    except OSError:
        print(
            f"No se pudo leer o escribir «{archivo}». Compruebe que es un archivo y que queda "
            "espacio en el disco.",
            file=sys.stderr,
        )
        return 1
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nCancelado.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

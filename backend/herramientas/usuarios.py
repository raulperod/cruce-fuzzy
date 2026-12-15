"""Comando para crear el primer administrador y recuperar el acceso.

Uso, desde la carpeta ``backend``::

    python -m herramientas.usuarios crear-administrador [--usuario U] [--nombre N]
    python -m herramientas.usuarios poner-contrasena USUARIO

Pensado para quien instala el servidor, que puede tenerlo arrancado: usa la
misma base (SQLite en modo WAL con tiempo de espera). Cada orden abre la base,
hace lo suyo y la cierra, para no retener la escritura más de lo necesario. No
necesita que el control de acceso esté activado (se usa antes de activarlo),
pero respeta ``CRUCE_DIRECTORIO_DATOS``. La contraseña se pide siempre por
teclado, sin mostrarla, y nunca se imprime ni se acepta como argumento (quedaría
en el historial de la consola).

Cada cambio queda en el registro de actividad con autor «consola», en la misma
transacción que el cambio: o se confirman los dos o ninguno. Si el apunte no se
puede escribir (la base está ocupada), el comando lo dice, sale con error y no
cambia nada.
"""

from __future__ import annotations

import argparse
import contextlib
import getpass
import sqlite3
import sys
import threading
import warnings
from collections.abc import Iterator
from pathlib import Path

from config import ajustes
from errores import ErrorAplicacion, RecursoNoEncontrado, UsuarioYaExiste
from herramientas.comun import AnalizadorEnEspanol, FormatoEnEspanol, en_espanol, traducir
from servicios.acceso import NOMBRE_BASE
from servicios.actividad import AlmacenActividad, Apunte, validar
from servicios.base_datos import abrir_base
from servicios.usuarios import AlEscribir, AlmacenUsuarios, normalizar_usuario

AUTOR = "consola"
"""Quien aparece en el registro de actividad como autor de lo que hace este comando."""

NOMBRE_ADMINISTRADOR_POR_DEFECTO = "Administrador"

AYUDA_FINAL = """Se lanza desde la carpeta backend. La contraseña se pide por teclado, sin
mostrarla. Ejemplos:

  python -m herramientas.usuarios crear-administrador --usuario admin
  python -m herramientas.usuarios poner-contrasena admin
"""


@contextlib.contextmanager
def _almacenes(ruta_base: Path) -> Iterator[tuple[AlmacenUsuarios, AlmacenActividad]]:
    """Abre la base, entrega los almacenes de usuarios y de actividad y la cierra siempre.

    Los dos sobre la misma conexión y el mismo cerrojo, como en el servidor.
    """
    conexion = abrir_base(ruta_base)
    try:
        cerrojo = threading.Lock()
        yield AlmacenUsuarios(conexion, cerrojo), AlmacenActividad(conexion, cerrojo)
    finally:
        with contextlib.suppress(sqlite3.Error):
            conexion.close()


def _apunte(registro: AlmacenActividad, tipo: str, sobre: str) -> AlEscribir:
    """El apunte del cambio, para escribirlo en su misma transacción (``al_escribir``).

    Se valida ahora, antes de abrir la transacción. Si al escribirlo la base está
    ocupada, el almacén deshace el cambio y lanza ``ServidorOcupado``.
    """
    apunte = Apunte(usuario=AUTOR, ip="", tipo=tipo, detalle={"sobre": sobre})
    validar(apunte)

    def apuntar(conexion: sqlite3.Connection) -> None:
        registro.apuntar_en(conexion, apunte)

    return apuntar


def crear_administrador(usuario: str, nombre: str, contrasena: str, ruta_base: Path) -> str:
    """Crea un administrador activo que no tiene que cambiar su contraseña y lo apunta.

    Devuelve el usuario tal como quedó guardado.
    """
    with _almacenes(ruta_base) as (almacen, registro):
        creado = almacen.crear(
            usuario,
            nombre,
            "administrador",
            contrasena,
            debe_cambiar=False,
            al_escribir=_apunte(
                registro, "CONSOLA_ADMINISTRADOR_CREADO", normalizar_usuario(usuario)
            ),
        )
        return creado.usuario


def poner_contrasena(usuario: str, contrasena: str, ruta_base: Path) -> tuple[str, bool, int]:
    """Fija la contraseña, levanta el bloqueo, cierra sus entradas y no obliga a cambiarla.

    No reactiva una cuenta desactivada (eso se hace desde la aplicación).
    Devuelve el usuario tal como está guardado, si la cuenta está desactivada
    (para que quien llama lo diga) y cuántas entradas abiertas se cerraron.
    """
    with _almacenes(ruta_base) as (almacen, registro):
        cuenta = almacen.obtener(usuario)
        if cuenta is None:
            raise RecursoNoEncontrado("No existe ese usuario.")
        cerradas = almacen.poner_contrasena(
            cuenta.usuario,
            contrasena,
            debe_cambiar=False,
            al_escribir=_apunte(registro, "CONSOLA_CONTRASENA_PUESTA", cuenta.usuario),
        )
        return cuenta.usuario, not cuenta.activo, cerradas


def _existe(usuario: str, ruta_base: Path) -> bool:
    with _almacenes(ruta_base) as (almacen, _registro):
        return almacen.obtener(usuario) is not None


def _pedir_contrasena() -> str | None:
    """Pide la contraseña dos veces; ``None`` si no coinciden o se vería (ya avisó)."""
    # Sin consola, getpass la pediría con eco visible y sólo avisaría: se aborta.
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            primera = getpass.getpass("Contraseña: ")
            segunda = getpass.getpass("Repita la contraseña: ")
        except getpass.GetPassWarning:
            print(
                "No se puede pedir la contraseña sin mostrarla en esta ventana. Ejecute el "
                "comando desde una consola normal (cmd o PowerShell, o una terminal en la "
                "Raspberry). No se hizo ningún cambio.",
                file=sys.stderr,
            )
            return None
    if primera != segunda:
        print("Las dos contraseñas no coinciden. No se hizo ningún cambio.", file=sys.stderr)
        return None
    return primera


def _crear(argumentos: argparse.Namespace, ruta_base: Path) -> int:
    usuario = argumentos.usuario or input("Usuario: ").strip()
    nombre = argumentos.nombre or NOMBRE_ADMINISTRADOR_POR_DEFECTO
    # Antes de pedir la contraseña, para no hacerla teclear en balde.
    if _existe(usuario, ruta_base):
        raise UsuarioYaExiste("Ya existe un usuario con ese nombre.")
    contrasena = _pedir_contrasena()
    if contrasena is None:
        return 1
    creado = crear_administrador(usuario, nombre, contrasena, ruta_base)
    print(f"Listo: el administrador «{creado}» está creado y puede entrar.")
    return 0


def _poner(argumentos: argparse.Namespace, ruta_base: Path) -> int:
    if not _existe(argumentos.usuario, ruta_base):
        raise RecursoNoEncontrado("No existe ese usuario.")
    contrasena = _pedir_contrasena()
    if contrasena is None:
        return 1
    cuenta, desactivada, cerradas = poner_contrasena(argumentos.usuario, contrasena, ruta_base)
    print(f"Listo: se cambió la contraseña de «{cuenta}».")
    print("Si estaba bloqueada por intentos fallidos, ya se puede entrar.")
    if cerradas == 1:
        print("Se cerró 1 entrada abierta con la contraseña anterior.")
    elif cerradas > 1:
        print(f"Se cerraron {cerradas} entradas abiertas con la contraseña anterior.")
    if desactivada:
        print(
            "Aviso: la cuenta está desactivada y sigue así. Un administrador puede "
            "reactivarla desde la aplicación; si no queda ninguno, cree uno nuevo con "
            "«crear-administrador».",
        )
    return 0


class _Analizador(AnalizadorEnEspanol):
    """Los errores de uso, en español y con las órdenes de este comando."""

    def traducir(self, mensaje: str) -> str:
        return _traducir(mensaje)


def _traducir(mensaje: str) -> str:
    """Los mensajes de argparse que pueden salir con este comando, en español."""
    if mensaje.startswith("the following arguments are required:"):
        faltan = mensaje.split(":", 1)[1].strip()
        if faltan == "orden" or "crear-administrador" in faltan:
            return "Falta la orden (crear-administrador o poner-contrasena)."
    if "invalid choice:" in mensaje:
        elegida = mensaje.split("invalid choice:", 1)[1].split("(", 1)[0].strip()
        return (
            f"No existe la orden {elegida}. Las órdenes son crear-administrador y poner-contrasena."
        )
    return traducir(mensaje)


def _preparar_analizador() -> argparse.ArgumentParser:
    analizador = en_espanol(
        _Analizador(
            prog="python -m herramientas.usuarios",
            description="Administración de usuarios para quien instala el servidor.",
            epilog=AYUDA_FINAL,
            formatter_class=FormatoEnEspanol,
            add_help=False,
        )
    )
    ordenes = analizador.add_subparsers(dest="orden", required=True, title="órdenes")
    crear = en_espanol(
        ordenes.add_parser(
            "crear-administrador",
            help="crea un administrador nuevo",
            formatter_class=FormatoEnEspanol,
            add_help=False,
        )
    )
    crear.add_argument("--usuario", help="nombre de usuario (si se omite, se pregunta)")
    crear.add_argument("--nombre", help="nombre completo (por defecto, «Administrador»)")
    poner = en_espanol(
        ordenes.add_parser(
            "poner-contrasena",
            help="cambia la contraseña de un usuario, levanta su bloqueo y cierra sus entradas",
            formatter_class=FormatoEnEspanol,
            add_help=False,
        )
    )
    poner.add_argument("usuario", help="usuario cuya contraseña se cambia")
    return analizador


def main(argv: list[str]) -> int:
    """Punto de entrada. Devuelve el código de salida (0 si todo fue bien)."""
    argumentos = _preparar_analizador().parse_args(argv)
    ruta_base = ajustes.directorio_datos / NOMBRE_BASE
    try:
        if argumentos.orden == "crear-administrador":
            return _crear(argumentos, ruta_base)
        return _poner(argumentos, ruta_base)
    except ErrorAplicacion as error:
        # Cada cambio va en una sola transacción con su apunte: si algo falla
        # (también la base ocupada al apuntar), no cambió nada.
        print(
            f"No se pudo completar: {error.mensaje} No se hizo ningún cambio.",
            file=sys.stderr,
        )
        return 1
    except (sqlite3.Error, OSError):
        # Sin el detalle técnico: carpeta inaccesible, base corrupta u ocupada.
        print(
            "No se pudo abrir la base de usuarios. Compruebe que la carpeta de datos existe "
            "y se puede escribir en ella, o inténtelo de nuevo en unos segundos si el "
            "servidor está trabajando. No se hizo ningún cambio.",
            file=sys.stderr,
        )
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nCancelado. No se hizo ningún cambio.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

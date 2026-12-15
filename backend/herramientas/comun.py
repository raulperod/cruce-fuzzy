"""Lo que comparten los comandos de consola: la ayuda y los errores de uso en español.

argparse escribe «usage:», los títulos de las secciones y sus errores en inglés y
con jerga. Quien lanza estos comandos (quien instala el servidor) los lee en
español y sin tecnicismos.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterable
from typing import NoReturn


class FormatoEnEspanol(argparse.RawDescriptionHelpFormatter):
    """argparse escribe «usage:» en inglés; quien lo lee aquí, no."""

    def add_usage(
        self,
        usage: str | None,
        actions: Iterable[argparse.Action],
        groups: Iterable[argparse._MutuallyExclusiveGroup],
        prefix: str | None = None,
    ) -> None:
        super().add_usage(usage, actions, groups, "Uso: " if prefix is None else prefix)


class AnalizadorEnEspanol(argparse.ArgumentParser):
    """Los errores de uso de argparse salen en inglés y con jerga; éstos no.

    Se usa también para las órdenes (``add_subparsers`` crea los subanalizadores
    con la misma clase). Dice qué pasó y cómo ver la ayuda; sale con 2, como
    argparse. Un comando con mensajes propios (sus órdenes) redefine ``traducir``.
    """

    def error(self, message: str) -> NoReturn:
        print(f"No se pudo entender la orden: {self.traducir(message)}", file=sys.stderr)
        print(f"Para ver cómo se usa, escriba: {self.prog} --help", file=sys.stderr)
        sys.exit(2)

    def traducir(self, mensaje: str) -> str:
        return traducir(mensaje)


def traducir(mensaje: str) -> str:
    """Los mensajes de argparse que salen con cualquier comando, en español."""
    if mensaje.startswith("the following arguments are required:"):
        return f"Falta un dato obligatorio: {mensaje.split(':', 1)[1].strip()}."
    if mensaje.startswith("unrecognized arguments:"):
        return f"No se reconoce: {mensaje.split(':', 1)[1].strip()}."
    if "expected one argument" in mensaje:
        opcion = mensaje.removeprefix("argument ").split(":", 1)[0]
        return f"A {opcion} le falta su valor."
    return "Los datos escritos no son válidos."


def en_espanol(analizador: argparse.ArgumentParser) -> argparse.ArgumentParser:
    """Títulos de las secciones y la opción de ayuda, en español."""
    analizador._positionals.title = "argumentos"
    analizador._optionals.title = "opciones"
    analizador.add_argument("-h", "--help", action="help", help="muestra esta ayuda y termina")
    return analizador

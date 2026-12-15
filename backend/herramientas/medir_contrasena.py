"""Mide lo que tarda comprobar una contraseña y propone un ajuste si es demasiado.

Uso, desde la carpeta ``backend``::

    python -m herramientas.medir_contrasena [--objetivo SEGUNDOS] [--veces N]

Cada vez que alguien entra, el servidor calcula un scrypt. Si el equipo es lento
(una Raspberry Pi), un coste alto hace esperar a todo el mundo al entrar. Este
comando mide la mediana de ``--veces`` comprobaciones con los ajustes actuales y,
si pasa del objetivo, propone el mayor ``CRUCE_SCRYPT_N`` que sí lo cumple.
**Nunca cambia nada por su cuenta**: sólo propone. La búsqueda baja por potencias
de 2 y nunca sube del valor actual. Sólo se imprimen tiempos y ajustes, nunca
contraseñas.
"""

from __future__ import annotations

import argparse
import math
import statistics
import sys
import time
from collections.abc import Callable

from config import ajustes
from herramientas.comun import AnalizadorEnEspanol, FormatoEnEspanol, en_espanol
from servicios.usuarios import _calcular_scrypt

N_MINIMO = 2**12
OBJETIVO_SEGUNDOS = 0.25
VECES = 20

_CONTRASENA_DE_PRUEBA = "contrasena-de-prueba-para-medir"
_SAL_DE_PRUEBA = b"\x00" * 16

AYUDA_FINAL = """Mide la mediana de varias comprobaciones con los ajustes actuales
(CRUCE_SCRYPT_N, CRUCE_SCRYPT_R y CRUCE_SCRYPT_P). No cambia nada: si es lento,
propone un valor. Ejemplo:

  python -m herramientas.medir_contrasena
"""


def medir(
    n: int,
    r: int,
    p: int,
    veces: int = VECES,
    reloj: Callable[[], float] = time.perf_counter,
) -> float:
    """Mediana, en segundos, de ``veces`` cálculos de scrypt con esos parámetros."""
    duraciones: list[float] = []
    for _ in range(veces):
        inicio = reloj()
        _calcular_scrypt(_CONTRASENA_DE_PRUEBA, _SAL_DE_PRUEBA, n, r, p)
        duraciones.append(reloj() - inicio)
    return statistics.median(duraciones)


def proponer_n(
    r: int,
    p: int,
    objetivo: float = OBJETIVO_SEGUNDOS,
    medir_fn: Callable[[int, int, int], float] = medir,
) -> int | None:
    """Mayor potencia de 2 entre ``2**12`` y el ``scrypt_n`` actual que cumple el objetivo.

    Parte del valor actual y baja; nunca sube. Devuelve ``None`` si ninguna cumple.
    Si el valor actual ya es menor que ``2**12``, sólo se prueba ése.
    """
    n = ajustes.scrypt_n
    while True:
        if medir_fn(n, r, p) < objetivo:
            return n
        if n // 2 < N_MINIMO:
            return None
        n //= 2


def _preparar_analizador() -> argparse.ArgumentParser:
    analizador = en_espanol(
        AnalizadorEnEspanol(
            prog="python -m herramientas.medir_contrasena",
            description="Mide cuánto tarda comprobar una contraseña en este equipo.",
            epilog=AYUDA_FINAL,
            formatter_class=FormatoEnEspanol,
            add_help=False,
        )
    )
    analizador.add_argument(
        "--objetivo",
        type=float,
        default=OBJETIVO_SEGUNDOS,
        help="segundos máximos aceptables por comprobación (por defecto, 0,25)",
    )
    analizador.add_argument(
        "--veces",
        type=int,
        default=VECES,
        help="cuántas comprobaciones medir; se usa la mediana (por defecto, 20)",
    )
    return analizador


def _formato(segundos: float) -> str:
    return f"{segundos:.3f}".replace(".", ",")


def main(argv: list[str], medir_fn: Callable[[int, int, int], float] | None = None) -> int:
    """Punto de entrada. 0 si cumple o se propone un ajuste; 1 si ninguno cumple."""
    argumentos = _preparar_analizador().parse_args(argv)
    objetivo: float = argumentos.objetivo
    veces: int = argumentos.veces
    # «not objetivo > 0» y no «objetivo <= 0»: con nan, la segunda forma lo deja pasar.
    if veces < 1 or not objetivo > 0 or math.isinf(objetivo):
        print(
            "Los datos escritos no son válidos: --veces debe ser al menos 1 y --objetivo "
            "un número mayor que 0.",
            file=sys.stderr,
        )
        return 2
    r, p = ajustes.scrypt_r, ajustes.scrypt_p
    actual = ajustes.scrypt_n
    base = medir_fn if medir_fn is not None else lambda n, r, p: medir(n, r, p, veces)
    medidas: dict[int, float] = {}

    def medir_una_vez(n: int, r: int, p: int) -> float:
        # Lo que decide y lo que se muestra es siempre la misma medición.
        if n not in medidas:
            medidas[n] = base(n, r, p)
        return medidas[n]

    print(f"Midiendo {veces} comprobaciones con el ajuste actual (CRUCE_SCRYPT_N={actual})...")
    propuesto = proponer_n(r, p, objetivo, medir_una_vez)
    meta = _formato(objetivo)
    if propuesto == actual:
        print(
            f"Cumple: comprobar una contraseña tarda unos {_formato(medidas[actual])} "
            f"segundos y el objetivo es menos de {meta}. No hace falta cambiar nada."
        )
        return 0
    if propuesto is None:
        if actual < N_MINIMO:
            motivo = (
                f"El ajuste actual (CRUCE_SCRYPT_N={actual}) tarda unos "
                f"{_formato(medidas[actual])} segundos, más de {meta}, y ya es menor que "
                f"{N_MINIMO}, el mínimo que se aconseja."
            )
        else:
            motivo = (
                f"Con el ajuste actual tarda unos {_formato(medidas[actual])} segundos y "
                f"ningún valor de CRUCE_SCRYPT_N entre {N_MINIMO} y {actual} baja de {meta}."
            )
        print(
            f"{motivo} Con un coste menor la contraseña quedaría poco protegida, así que no "
            "se propone ninguno. Pruebe con un objetivo mayor (--objetivo) o con un equipo "
            "más rápido.",
            file=sys.stderr,
        )
        return 1
    print(
        f"Es lento: con el ajuste actual tarda unos {_formato(medidas[actual])} segundos y "
        f"el objetivo es menos de {meta}. Con CRUCE_SCRYPT_N={propuesto} tardaría unos "
        f"{_formato(medidas[propuesto])}."
    )
    print()
    print("Cambiarlo no deja a nadie fuera: cada contraseña guarda los parámetros con los que")
    print("se calculó y se rehace con los nuevos la próxima vez que su dueño entre.")
    print()
    print("Para aplicarlo, escriba esta línea, tal cual, en /etc/cruce_fuzzy/entorno:")
    print()
    # Sin sangría: se copia entera y un espacio delante quedaría dentro del ajuste.
    print(f"CRUCE_SCRYPT_N={propuesto}")
    print()
    print("y reinicie con:  sudo systemctl restart cruce-fuzzy")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

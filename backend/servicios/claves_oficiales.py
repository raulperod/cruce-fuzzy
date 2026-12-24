"""CURP, RFC y nombre: qué está mal en una clave, y si un nombre cuadra con ella.

Las reglas de la CURP salen del Instructivo Normativo (DOF 18-06-2018 y 18-10-2021) y de las
Reglas para la ejecución de los procedimientos, de RENAPO. Las fórmulas de los dígitos no están
en esos documentos: son las que comparten las implementaciones públicas. Por eso un dígito que
no cuadra nunca es un error seguro (véase ``revision_archivo.NIVEL_DE``).

Aquí no se consulta nada fuera: una clave bien formada puede no existir.
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from collections.abc import Iterator
from functools import lru_cache

# Las 32 entidades (la Ciudad de México sigue siendo DF) y NE, nacida en el extranjero.
ENTIDADES = frozenset(
    (
        *("AS", "BC", "BS", "CC", "CH", "CL", "CM", "CS", "DF", "DG", "GR", "GT", "HG", "JC"),
        *("MC", "MN", "MS", "NE", "NL", "NT", "OC", "PL", "QR", "QT", "SL", "SP", "SR", "TC"),
        *("TL", "TS", "VZ", "YN", "ZS"),
    )
)
_CURP = re.compile(
    r"[A-Z][AEIOUX][A-Z]{2}[0-9]{6}[HMX][A-Z]{2}[B-DF-HJ-NP-TV-Z]{3}[0-9A-Z][0-9]", re.ASCII
)
_RFC = re.compile(r"[A-ZÑ&]{3,4}[0-9]{6}[0-9A-Z]{2}[0-9A]")
_SEPARADORES = re.compile(r"[\s\-]")
_GENERICOS = frozenset({"XAXX010101000", "XEXX010101000"})

_VALOR_CURP = {c: i for i, c in enumerate("0123456789ABCDEFGHIJKLMNÑOPQRSTUVWXYZ")}
_VALOR_RFC = {c: i for i, c in enumerate("0123456789ABCDEFGHIJKLMN&OPQRSTUVWXYZ Ñ")}


def _fecha(anio: int, mes: str, dia: str) -> dt.date | None:
    try:
        return dt.date(anio, int(mes), int(dia))
    except ValueError:
        return None


def nacimiento_de_curp(clave: str) -> dt.date | None:
    """La fecha de una CURP con la estructura correcta: un número en la posición 17 es
    hasta 1999, y una letra, desde 2000."""
    siglo = 1900 if clave[16].isdigit() else 2000
    return _fecha(siglo + int(clave[4:6]), clave[6:8], clave[8:10])


def motivos_curp(clave: str, hoy: dt.date) -> list[str]:
    """Qué está mal. De lo que impide seguir, sólo lo primero."""
    if len(clave) != 18:
        return ["curp_longitud"]
    if not _CURP.fullmatch(clave):
        return ["curp_estructura"]
    motivos = []
    nacimiento = nacimiento_de_curp(clave)
    if nacimiento is None:
        motivos.append("curp_fecha")
    elif nacimiento > hoy:
        motivos.append("curp_futura")
    entidad = clave[11:13]
    if entidad == "XX":
        motivos.append("curp_entidad_desconocida")
    elif entidad not in ENTIDADES:
        motivos.append("curp_entidad")
    if clave[16] > "J":
        motivos.append("curp_homonimia")
    if not motivos and _digito_curp(clave) != clave[17]:
        motivos.append("curp_digito")
    return motivos


def _digito_curp(clave: str) -> str:
    suma = sum(_VALOR_CURP[letra] * (18 - i) for i, letra in enumerate(clave[:17]))
    return str((10 - suma % 10) % 10)


def motivos_rfc(clave: str) -> list[str]:
    """Persona (13) o empresa (12). La fecha no dice el siglo: basta con que exista en uno."""
    motivos = []
    junta = _SEPARADORES.sub("", clave)
    if junta != clave:
        motivos.append("rfc_separadores")
    if len(junta) not in (12, 13):
        return ["rfc_longitud"]
    if junta in _GENERICOS:
        return [*motivos, "rfc_generico"]
    if not _RFC.fullmatch(junta):
        return ["rfc_estructura"]
    anio, mes, dia = junta[-9:-7], junta[-7:-5], junta[-5:-3]
    if not any(_fecha(siglo + int(anio), mes, dia) for siglo in (1900, 2000)):
        return ["rfc_fecha"]
    if _digito_rfc(junta) != junta[-1]:
        motivos.append("rfc_digito")
    return motivos


def _digito_rfc(clave: str) -> str:
    # Una empresa lleva un espacio delante, y el espacio también vale.
    suma = sum(_VALOR_RFC[letra] * (13 - i) for i, letra in enumerate(clave[:-1].rjust(12)))
    return "0123456789A"[(11 - suma % 11) % 11]


# --- El nombre -----------------------------------------------------------------

_VOCALES = frozenset("AEIOU")
_CONSONANTES = frozenset("BCDFGHJKLMNPQRSTVWXYZ")
# Preposiciones, conjunciones, artículos y contracciones que no cuentan si van delante.
_PARTICULAS = frozenset(
    (
        *("DA", "DAS", "DE", "DEL", "DER", "DI", "DIE", "DD", "Y"),
        *("EL", "LA", "LOS", "LAS", "LE", "LES", "MAC", "MC", "VAN", "VON"),
    )
)
# Delante de otro nombre ceden el sitio al segundo.
_CEDEN = frozenset({"MARIA", "MA.", "MA", "M.", "M", "JOSE", "J.", "J"})
_MAX_PALABRAS = 10


def _palabras(texto: str) -> list[str]:
    """En mayúsculas y sin acentos, pero con la Ñ."""
    con_marca = texto.upper().replace("Ñ", "\0")
    sin_acentos = "".join(
        letra
        for letra in unicodedata.normalize("NFD", con_marca)
        if unicodedata.category(letra) != "Mn"
    )
    return sin_acentos.replace("\0", "Ñ").split()


def _sin_particulas(palabras: list[str]) -> list[str]:
    indice = 0
    while indice < len(palabras) - 1 and palabras[indice] in _PARTICULAS:
        indice += 1
    return palabras[indice:]


def _letras(palabra: str) -> tuple[str, str, str]:
    """Inicial, primera vocal interna y primera consonante interna. La Ñ y los signos
    dan X si les toca el sitio."""
    inicial = palabra[0] if "A" <= palabra[0] <= "Z" else "X"
    vocal = consonante = ""
    for letra in palabra[1:]:
        signo = not ("A" <= letra <= "Z" or letra == "Ñ")
        if not vocal and (letra in _VOCALES or signo):
            vocal = "X" if signo else letra
        if not consonante and (letra in _CONSONANTES or letra == "Ñ" or signo):
            consonante = letra if letra in _CONSONANTES else "X"
        if vocal and consonante:
            break
    return inicial, vocal or "X", consonante or "X"


@lru_cache(maxsize=100_000)
def _de_apellido(texto: str) -> tuple[str, str, str]:
    palabras = _sin_particulas(_palabras(texto))
    return _letras(palabras[0]) if palabras else ("X", "X", "X")


@lru_cache(maxsize=100_000)
def _de_nombre(texto: str) -> tuple[str, str, str]:
    palabras = _palabras(texto)
    if len(palabras) > 1 and palabras[0] in _CEDEN:
        palabras = palabras[1:]
    palabras = _sin_particulas(palabras)
    return _letras(palabras[0]) if palabras else ("X", "X", "X")


def letras_del_nombre(nombre: str, paterno: str, materno: str) -> str:
    """Las siete que la CURP saca del nombre: posiciones 1 a 4 y 14 a 16."""
    n, p, m = _de_nombre(nombre), _de_apellido(paterno), _de_apellido(materno)
    return p[0] + p[1] + m[0] + n[0] + p[2] + m[2] + n[2]


def nombre_cuadra(curp: str, nombre: str, paterno: str, materno: str) -> bool:
    letras = letras_del_nombre(nombre, paterno, materno)
    # La segunda puede ser siempre X: así evita RENAPO las palabras altisonantes.
    return (
        letras[0] == curp[0]
        and curp[1] in (letras[1], "X")
        and letras[2:] == curp[2:4] + curp[13:16]
    )


def _cortes(palabras: list[str]) -> Iterator[tuple[str, str, str]]:
    """Todas las formas de leer un nombre completo, como (nombre, paterno, materno):
    con los apellidos al final o al principio. Primero, las corrientes."""
    total = len(palabras)

    def unir(desde: int, hasta: int) -> str:
        return " ".join(palabras[desde:hasta])

    # Los apellidos ocupan ``largo`` palabras, y el primero, ``primero`` de ellas.
    corrientes = sorted(
        ((largo, primero) for largo in range(1, total) for primero in range(1, largo + 1)),
        key=lambda corte: (abs(corte[0] - 2), corte[1]),
    )
    for largo, primero in corrientes:
        inicio = total - largo
        yield unir(0, inicio), unir(inicio, inicio + primero), unir(inicio + primero, total)
        yield unir(largo, total), unir(0, primero), unir(primero, largo)


def nombre_junto_cuadra(curp: str, completo: str) -> bool | None:
    """Si el nombre completo cuadra leído de alguna forma; ``None`` si no se puede decir:
    una sola palabra, o tantas que no es un nombre."""
    palabras = completo.replace(",", " ").split()
    if not 2 <= len(palabras) <= _MAX_PALABRAS:
        return None
    return any(nombre_cuadra(curp, *corte) for corte in _cortes(palabras))

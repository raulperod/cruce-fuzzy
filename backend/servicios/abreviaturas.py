"""Abreviaturas que se comparan como su palabra completa.

La lista incluida lleva **un solo significado por abreviatura**, el más corriente en
padrones y listados de México; quien use otro lo cambia con las suyas, que mandan. Quedan
fuera las que no se pueden saber: las iniciales sueltas («J.» es José, Juan o Javier) y
«C.» (ciudadano o calle).

Aquí todo va en su forma comparable: minúsculas, sin acentos ni signos.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

from errores import ConfiguracionInvalida

Equivalencia = tuple[str, str]

_NOMBRES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("María", ("ma", "mª")),
    ("Francisco", ("fco",)),
    ("Francisca", ("fca",)),
    ("Guadalupe", ("gpe",)),
    ("Fernando", ("fdo",)),
    ("Guillermo", ("gmo",)),
    ("Ignacio", ("igno",)),
    ("Santiago", ("stgo",)),
    ("Santa", ("sta",)),
    ("Santo", ("sto",)),
    ("Álvarez", ("alvz", "alvrz")),
    ("Chávez", ("chvz",)),
    ("Domínguez", ("dgez", "dguez", "dmgz")),
    ("Fernández", ("fdez", "fdz", "fndz")),
    ("Gómez", ("gmz", "gmez")),
    ("González", ("glez", "glz", "gzlz", "gzz", "gonz")),
    ("Gutiérrez", ("gtz", "gtez", "gutz")),
    ("Hernández", ("hdez", "hdz", "hndz", "hndez")),
    ("Jiménez", ("jmz", "jmnz", "jmnez")),
    ("Juárez", ("jrz",)),
    ("López", ("lpz",)),
    ("Martínez", ("mtz", "mtnz", "mtnez")),
    ("Méndez", ("mdz", "mndz", "mndez")),
    ("Pérez", ("prz",)),
    ("Ramírez", ("rmz", "rmrz", "rmirez")),
    ("Rodríguez", ("rdz", "rdgz", "rdguez", "rguez", "rodz")),
    ("Sánchez", ("schz", "snchz", "schez")),
    ("Vázquez", ("vzqz", "vqz", "vzquez")),
    ("Velázquez", ("vlzqz", "vlzquez")),
)
_DOMICILIOS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Andador", ("andr",)),
    ("Apartado", ("apdo",)),
    ("Avenida", ("av", "ave", "avda")),
    ("Boulevard", ("blvd", "blvr", "bvd", "bulevar")),
    ("Callejón", ("cjon",)),
    ("Calzada", ("calz",)),
    ("Carretera", ("carr",)),
    ("Cerrada", ("cda", "cerr")),
    ("Circuito", ("cto",)),
    ("Ciudad", ("cd",)),
    ("Colonia", ("col",)),
    ("Departamento", ("depto", "dpto")),
    ("Edificio", ("edif",)),
    ("Esquina", ("esq",)),
    ("Estado", ("edo",)),
    ("Exterior", ("ext",)),
    ("Fraccionamiento", ("fracc", "fracto")),
    ("Interior", ("int",)),
    ("Kilómetro", ("km",)),
    ("Localidad", ("loc",)),
    ("Lote", ("lt", "lte")),
    ("Manzana", ("mz", "mza", "mzna")),
    ("Municipio", ("mpio",)),
    ("Norte", ("nte",)),
    ("Número", ("num", "nro")),
    ("Oriente", ("ote",)),
    ("Pasaje", ("pje",)),
    ("Plaza", ("pza",)),
    ("Poniente", ("pte",)),
    ("Privada", ("priv",)),
    ("Prolongación", ("prol",)),
)
_ESCUELAS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Administración", ("admon",)),
    ("Administrativo", ("admvo", "adtvo")),
    ("Bachillerato", ("bach",)),
    ("Centro", ("ctro",)),
    ("Coordinación", ("coord",)),
    ("Delegación", ("deleg",)),
    ("Dirección", ("dir",)),
    ("Doctor", ("dr",)),
    ("Doctora", ("dra",)),
    ("Escuela", ("esc",)),
    ("Estatal", ("est",)),
    ("Facultad", ("fac",)),
    ("Federal", ("fed",)),
    ("General", ("gral",)),
    ("Hospital", ("hosp",)),
    ("Ingeniero", ("ing",)),
    ("Instituto", ("inst",)),
    ("Licenciado", ("lic",)),
    ("Maestra", ("mtra",)),
    ("Maestro", ("mtro",)),
    ("Nacional", ("nal", "nac")),
    ("Preescolar", ("preesc",)),
    ("Preparatoria", ("prep",)),
    ("Primaria", ("prim",)),
    ("Profesor", ("prof", "profr")),
    ("Profesora", ("profa", "profra")),
    ("Secretaría", ("sria",)),
    ("Secundaria", ("sec",)),
    ("Subdirección", ("subdir",)),
    ("Técnica", ("tec",)),
    ("Telesecundaria", ("telesec",)),
    ("Universidad", ("univ",)),
    ("Vespertino", ("vesp",)),
)
CLASES = (
    ("Nombres y apellidos", _NOMBRES),
    ("Domicilios", _DOMICILIOS),
    ("Escuelas y dependencias", _ESCUELAS),
)

# «No. 3», «Nº3», «N° 3»: sólo delante de una cifra, porque «no» también es una palabra.
NUMERO_ANTES_DE_CIFRA = r"(?i)(^|\s)(?:n[º°]\s*|no\b\.?\s*|n\.?\s+)(\d)"
_SIGNOS = re.compile(r"[^\w\s]|_")


def palabras_de(texto: str) -> list[str]:
    """Las palabras de ``texto`` en su forma comparable."""
    sin_acentos = "".join(
        letra
        for letra in unicodedata.normalize("NFD", texto.lower())
        if not unicodedata.combining(letra)
    )
    return _SIGNOS.sub(" ", sin_acentos).split()


_INCLUIDAS = {
    abreviatura: palabras_de(significado)[0]
    for _, pares in CLASES
    for significado, abreviaturas in pares
    for abreviatura in abreviaturas
}


def _propias(equivalencias: Sequence[Equivalencia]) -> dict[str, list[str]]:
    propias: dict[str, list[str]] = {}
    for abreviatura, significado in equivalencias:
        palabras, completas = palabras_de(abreviatura), palabras_de(significado)
        if not abreviatura.strip():
            raise ConfiguracionInvalida(f"Falta la abreviatura de «{significado}».")
        if len(palabras) != 1:
            raise ConfiguracionInvalida(
                f"La abreviatura «{abreviatura}» tiene que ser una sola palabra, sin espacios "
                "ni puntos en medio."
            )
        if not completas:
            raise ConfiguracionInvalida(f"Falta el significado de la abreviatura «{abreviatura}».")
        if propias.setdefault(palabras[0], completas) != completas:
            raise ConfiguracionInvalida(
                f"La abreviatura «{abreviatura}» está dos veces, con significados distintos. "
                "Deje sólo uno."
            )
    return propias


def comprobar(equivalencias: Sequence[Equivalencia]) -> None:
    """Falla, diciendo cuál, si alguna de las propias no se puede usar."""
    _propias(equivalencias)


def tabla(equivalencias: Sequence[Equivalencia]) -> dict[str, str]:
    """Abreviatura → lo que se pone en su lugar. Las propias mandan sobre la lista, y su
    significado puede llevar otras abreviaturas de ella («Esc. Prim.»)."""
    propias = _propias(equivalencias)
    completa = dict(_INCLUIDAS)
    for abreviatura, palabras in propias.items():
        completa[abreviatura] = " ".join(
            palabra
            if palabra == abreviatura or palabra in propias
            else _INCLUIDAS.get(palabra, palabra)
            for palabra in palabras
        )
    return completa

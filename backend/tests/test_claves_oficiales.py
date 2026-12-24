"""CURP, RFC y nombre: una clave cada vez.

Las claves son inventadas o los ejemplos públicos de las fuentes consultadas.
"""

from __future__ import annotations

import datetime as dt

import pytest

from servicios.claves_oficiales import (
    ENTIDADES,
    letras_del_nombre,
    motivos_curp,
    motivos_rfc,
    nacimiento_de_curp,
    nombre_cuadra,
    nombre_junto_cuadra,
)

HOY = dt.date(2026, 12, 23)
BUENA = "BOXW310820HNERXN09"


def con_digito(diecisiete: str) -> str:
    """La CURP con su dígito, por la fórmula escrita aparte de la del servicio."""
    alfabeto = "0123456789ABCDEFGHIJKLMNÑOPQRSTUVWXYZ"
    suma = sum(alfabeto.index(c) * p for c, p in zip(diecisiete, range(18, 1, -1), strict=True))
    return f"{diecisiete}{-suma % 10}"


def rfc_con_digito(sin_digito: str) -> str:
    alfabeto = "0123456789ABCDEFGHIJKLMN&OPQRSTUVWXYZ Ñ"
    suma = sum(
        alfabeto.index(c) * p for c, p in zip(sin_digito.rjust(12), range(13, 1, -1), strict=True)
    )
    return sin_digito + "0123456789A"[-suma % 11]


# --- CURP --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("clave", "esperados"),
    [
        (BUENA, []),
        (BUENA[:-1] + "8", ["curp_digito"]),
        (BUENA[:-1], ["curp_longitud"]),
        (BUENA + "1", ["curp_longitud"]),
        ("B0XW310820HNERXN09", ["curp_estructura"]),  # un cero por una O
        ("BOXW310820QNERXN09", ["curp_estructura"]),  # sexo
        ("BOXW310820HNEAXN09", ["curp_estructura"]),  # una vocal donde va consonante
        ("BOXW310820HNERXN0A", ["curp_estructura"]),
        ("BOX 310820HNERXN09", ["curp_estructura"]),
        ("BOXW311320HNERXN09", ["curp_fecha"]),
        ("BOXW310231HNERXN09", ["curp_fecha"]),
        ("BOXW310820HZZRXN09", ["curp_entidad"]),
        (con_digito("BOXW310820HXXRXN0"), ["curp_entidad_desconocida"]),
        (con_digito("BOXW310820XNERXN0"), []),
        (con_digito("BOXW310820MDFRXN0"), []),
        (con_digito("BOXW300820HNERXNA"), ["curp_futura"]),  # una letra en la 17: 2030
        (con_digito("BOXW010820HNERXNA"), []),
        (con_digito("BOXW010820HNERXNK"), ["curp_homonimia"]),
        (con_digito("BOXW000229HNERXNA"), []),
        (con_digito("BOXW000229HNERXN0"), ["curp_fecha"]),  # 1900 no fue bisiesto
    ],
)
def test_motivos_curp(clave: str, esperados: list[str]) -> None:
    assert motivos_curp(clave, HOY) == esperados


def test_nacimiento_de_curp() -> None:
    assert nacimiento_de_curp(BUENA) == dt.date(1931, 8, 20)
    assert nacimiento_de_curp(con_digito("BOXW010820HNERXNA")) == dt.date(2001, 8, 20)
    assert nacimiento_de_curp("BOXW311320HNERXN09") is None


def test_entidades() -> None:
    assert len(ENTIDADES) == 33
    assert {"DF", "NE", "SR"} <= ENTIDADES


# --- RFC ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("clave", "esperados"),
    [
        ("GODE561231GR8", []),
        ("GODE561231GR7", ["rfc_digito"]),
        ("GODE561231", ["rfc_longitud"]),
        ("GODE561231GR88", ["rfc_longitud"]),
        ("GODE-561231-GR8", ["rfc_separadores"]),
        ("GODE 561231 GR8", ["rfc_separadores"]),
        ("GODE560231GR8", ["rfc_fecha"]),
        ("G0DE561231GR8", ["rfc_estructura"]),
        ("GODE561231GRB", ["rfc_estructura"]),  # el dígito sólo puede ser 0-9 o A
        ("XAXX010101000", ["rfc_generico"]),
        ("XEXX010101000", ["rfc_generico"]),
        (rfc_con_digito("Ñ&A000229AB"), []),  # empresa, y 2000 fue bisiesto
        (rfc_con_digito("ABC100101AB"), []),
    ],
)
def test_motivos_rfc(clave: str, esperados: list[str]) -> None:
    assert motivos_rfc(clave) == esperados


# --- Nombre ------------------------------------------------------------------

# De las Reglas para la ejecución de los procedimientos, de RENAPO. Cuatro de sus ejemplos
# contradicen la regla que ilustran (J RICARDO → M, JUAN ANGEL → A, y las consonantes de
# MARIA JOSE y JOSE MARIA) y no están aquí: se sigue la regla.
PRIMERAS = [
    ("ALBERTO", "ÑANDO", "RODRIGUEZ", "XARA"),
    ("TOMAS", "CASTILLEJO", "ÑANDÚ", "CAXT"),
    ("LUCERO BEATRIZ ALONDRA", "PEREZ", "GARCIA", "PEGL"),
    ("GUADALUPE JOSE MARIA", "REYES", "GARDU", "REGG"),
    ("MARIA LUISA", "PEREZ", "HERNANDEZ", "PEHL"),
    ("MA. GUADALUPE", "ESTRADA", "LOPEZ", "EALG"),
    ("JOSE MARIA", "HERNANDEZ", "LUGO", "HELM"),
    ("JUAN JOSE", "D/AMICO", "ALVAREZ", "DXAJ"),
    ("BRAVO", "´TESSIO", "TORRES", "XETB"),
    ("ROCIO", "RIVA PALACIO", "CRUZ", "RICR"),
    ("ROBERTO", "LOPEZ-CASTILLO", "HOGAZA", "LOHR"),
    ("ILIANA", "GUILLEN", "DEL CASTILLO-RODRIGUEZ", "GUCI"),
    ("DALIA", "ARGÜELLO", "PEREZ", "AUPD"),
    ("CARLOS", "MC GREGOR", "LOPEZ", "GELC"),
    ("VAN ROB", "PEREZ", "GALEAZI", "PEGR"),
    ("ANDRES", "ICH", "RODRIGUEZ", "IXRA"),
    ("YAZBEK", "SMRZ", "JAROSVAL", "SXJY"),
    ("JULIO TOMAS", "GARDUÑO", "", "GAXJ"),
    ("JUAN", "", "", "XXXJ"),
    ("MARIA", "PEREZ", "LOPEZ", "PELM"),
]
CONSONANTES = [
    ("LUCERO BEATRIZ ALONDRA", "PEREZ", "GARCIA", "RRC"),
    ("JAVIER ENRIQUE", "ROMERO", "PALAZUELOS", "MLV"),
    ("ALBERTO", "OÑATE", "RODRIGUEZ", "XDL"),
    ("PAOLA", "EÑUMA", "ROSAS", "XSL"),
    ("ANDRES", "PO", "BARRIOS", "XRN"),
    ("MANUEL", "PEDROZA", "UEIA", "DXN"),
    ("LETICIA", "LUNA", "", "NXT"),
    ("CLAUDIO", "ZITLALPOPOCA", "", "TXL"),
    ("MA. DE LOS ANGELES", "MORENO", "SANCHEZ", "RNN"),
    ("FEDERICO", "", "", "XXD"),
    ("JUAN JOSE", "O’HARA", "ALVAREZ", "XLN"),
]


@pytest.mark.parametrize(("nombre", "paterno", "materno", "letras"), PRIMERAS)
def test_primeras_letras(nombre: str, paterno: str, materno: str, letras: str) -> None:
    assert letras_del_nombre(nombre, paterno, materno)[:4] == letras


@pytest.mark.parametrize(("nombre", "paterno", "materno", "letras"), CONSONANTES)
def test_consonantes(nombre: str, paterno: str, materno: str, letras: str) -> None:
    assert letras_del_nombre(nombre, paterno, materno)[4:] == letras


def curp_de(letras: str) -> str:
    return con_digito(f"{letras[:4]}800101HDF{letras[4:]}0")


def test_nombre_cuadra() -> None:
    curp = curp_de("PEGLRRC")
    assert nombre_cuadra(curp, "Lucero Beatriz", "Pérez", "García")
    assert not nombre_cuadra(curp, "Ana", "Pérez", "García")
    # La X con que se evita una palabra altisonante.
    assert nombre_cuadra(curp_de("PXDODMF"), "Ofelia", "Pedrero", "Domínguez")


@pytest.mark.parametrize(
    "completo",
    ["Lucero Beatriz Pérez García", "PEREZ GARCIA LUCERO BEATRIZ", "Pérez García, Lucero"],
)
def test_nombre_junto_en_los_dos_ordenes(completo: str) -> None:
    assert nombre_junto_cuadra(curp_de("PEGLRRC"), completo) is True


def test_nombre_junto() -> None:
    # Un apellido de varias palabras, y sin segundo apellido.
    assert nombre_junto_cuadra(curp_de("LOGCMRR"), "CARLOS DE LAS LOMAS GARCES") is True
    assert nombre_junto_cuadra(curp_de("GAXJRXL"), "JULIO TOMAS GARDUÑO") is True
    assert nombre_junto_cuadra(curp_de("PEGLRRC"), "ANA RUIZ MORA") is False
    assert nombre_junto_cuadra(curp_de("PEGLRRC"), "ANA") is None
    assert nombre_junto_cuadra(curp_de("PEGLRRC"), " , ") is None
    assert nombre_junto_cuadra(curp_de("PEGLRRC"), "UNO " * 11) is None

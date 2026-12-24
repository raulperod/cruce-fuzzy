"""Pruebas de la normalización previa a la comparación."""

from __future__ import annotations

import datetime as dt
from typing import Any

import polars as pl
import pytest

from servicios.normalizacion import (
    OpcionesNormalizacion,
    a_texto,
    clave_exacta,
    fechas_de,
    normalizar_serie,
    normalizar_texto,
    sin_dato,
)

TODO = OpcionesNormalizacion()
NADA = OpcionesNormalizacion(
    minusculas=False, quitar_acentos=False, colapsar_espacios=False, quitar_puntuacion=False
)


def test_normalizacion_completa() -> None:
    assert normalizar_texto("  José   PÉREZ-Muñoz, S.A. ") == "jose perez munoz s a"


def test_minusculas_aislado() -> None:
    opciones = OpcionesNormalizacion(
        minusculas=True, quitar_acentos=False, colapsar_espacios=False, quitar_puntuacion=False
    )
    assert normalizar_texto("JOSÉ PÉREZ", opciones) == "josé pérez"


def test_quitar_acentos_incluye_enye() -> None:
    opciones = OpcionesNormalizacion(
        minusculas=False, quitar_acentos=True, colapsar_espacios=False, quitar_puntuacion=False
    )
    assert normalizar_texto("MUÑOZ ÁÉÍÓÚ Ü", opciones) == "MUNOZ AEIOU U"


def test_puntuacion_se_convierte_en_espacio() -> None:
    opciones = OpcionesNormalizacion(
        minusculas=False, quitar_acentos=False, colapsar_espacios=True, quitar_puntuacion=True
    )
    # Separar es mejor que pegar: "MARIA-JOSE" no debe volverse "MARIAJOSE".
    assert normalizar_texto("MARIA-JOSE", opciones) == "MARIA JOSE"


def test_colapsar_espacios() -> None:
    opciones = OpcionesNormalizacion(
        minusculas=False, quitar_acentos=False, colapsar_espacios=True, quitar_puntuacion=False
    )
    assert normalizar_texto("ANA    LOPEZ\tGARCIA") == "ana lopez garcia"
    assert normalizar_texto("ANA    LOPEZ", opciones) == "ANA LOPEZ"


def test_sin_ninguna_opcion_solo_recorta() -> None:
    assert normalizar_texto("  José  PÉREZ  ", NADA) == "José  PÉREZ"


def test_nulos_y_vacios() -> None:
    serie = pl.Series("valor", ["Ana", None, "   "], dtype=pl.String)
    assert normalizar_serie(serie, TODO).to_list() == ["ana", "", ""]


def test_normalizar_serie_conserva_longitud() -> None:
    serie = pl.Series("valor", [f"Nombre {numero}" for numero in range(100)])
    assert len(normalizar_serie(serie, TODO)) == 100


def test_a_texto_flotantes_enteros() -> None:
    serie = pl.Series("clave", [1234.0, 5678.0, None])
    assert a_texto(serie).to_list() == ["1234", "5678", ""]


def test_a_texto_flotantes_con_decimales() -> None:
    serie = pl.Series("importe", [12.5, 3.25])
    assert a_texto(serie).to_list() == ["12.5", "3.25"]


def test_a_texto_enteros_y_texto() -> None:
    assert a_texto(pl.Series("n", [1, 2, None])).to_list() == ["1", "2", ""]
    assert a_texto(pl.Series("t", ["a", None])).to_list() == ["a", ""]


def test_fechas_en_texto_con_formatos_mezclados() -> None:
    """La falla real: una columna de fechas con una sola celda escrita como
    texto se lee entera como texto, y las demás llegan como
    «2026-10-01 00:00:00». Con un formato para toda la columna no se
    reconocía ninguna, y cada fecha salía como un cambio."""
    import datetime as dt

    from servicios.normalizacion import canonizar_par

    base = pl.Series([dt.datetime(2026, 10, 1), dt.datetime(2026, 10, 6)])
    nueva = pl.Series(["2026-10-01 00:00:00", "06/10/2026"])
    canon_base, canon_nueva = canonizar_par(base, nueva)
    assert canon_base.to_list() == canon_nueva.to_list() == ["2026-10-01", "2026-10-06"]


def test_fecha_con_hora_contra_el_mismo_texto() -> None:
    """Revisión final: el texto «2026-01-01 09:00:00» se leía como fecha y se
    le quitaba la hora; contra la misma fecha con hora salía como cambio (y en
    Consolidar se habría escrito encima de la celda de fecha)."""
    import datetime as dt

    from servicios.normalizacion import canonizar_par

    base = pl.Series([dt.datetime(2026, 1, 1, 9), dt.datetime(2026, 1, 2, 10)])
    nueva = pl.Series(["2026-01-01 09:00:00", "2026-01-02 10:00:00"])
    canon_base, canon_nueva = canonizar_par(base, nueva)
    assert canon_base.to_list() == canon_nueva.to_list()


def test_fecha_contra_texto_con_hora_es_cambio() -> None:
    """Y al revés: añadirle una hora a una fecha sí es un cambio."""
    import datetime as dt

    from servicios.normalizacion import canonizar_par

    base = pl.Series([dt.date(2026, 1, 1)])
    nueva = pl.Series(["2026-01-01 15:00:00"])
    canon_base, canon_nueva = canonizar_par(base, nueva)
    assert canon_base.to_list() != canon_nueva.to_list()


def test_una_hora_no_cambia_el_texto_de_las_demas_fechas() -> None:
    """El formato se decidía para toda la columna: una sola fecha con hora
    hacía que todas salieran con hora y no coincidieran con la otra versión."""
    import datetime as dt

    from servicios.normalizacion import canonizar_par

    base = pl.Series([dt.datetime(2026, 1, 1), dt.datetime(2026, 1, 2)])
    nueva = pl.Series([dt.datetime(2026, 1, 1), dt.datetime(2026, 1, 2, 14, 30)])
    canon_base, canon_nueva = canonizar_par(base, nueva)
    assert canon_base[0] == canon_nueva[0] == "2026-01-01"
    assert canon_base[1] != canon_nueva[1]


def test_decimal_entero_por_valor() -> None:
    """«5.0» y «5» son lo mismo aunque en la columna haya otros decimales."""
    from servicios.normalizacion import canonizar_par

    canon_base, canon_nueva = canonizar_par(pl.Series([5.0, 5.5]), pl.Series([5.0, 6.0]))
    assert canon_base[0] == canon_nueva[0]
    canon_base, canon_nueva = canonizar_par(pl.Series([100.0, 99.5]), pl.Series(["100", "99.5"]))
    assert canon_base.to_list() == canon_nueva.to_list()


# --- El dato exacto del cruce: valor a valor ------------------------------------


@pytest.mark.parametrize(
    ("valores", "esperado"),
    [
        ([dt.date(1980, 3, 5), None], ["1980-03-05", ""]),
        (
            [dt.datetime(1980, 3, 5), dt.datetime(1980, 3, 5, 9)],
            ["1980-03-05", "1980-03-05 09:00:00"],
        ),
        (["05/03/1980", "1980-03-05", "05-03-1980", "1980-03-05 00:00:00"], ["1980-03-05"] * 4),
        # Una celda ilegible no estropea las demás.
        (["05/03/1980", "S/D", "30/02/1980"], ["1980-03-05", "", "30/02/1980"]),
        ([5.0, 5.5, None], ["5", "5.5", ""]),
        (["  AbC ", "007", "   ", None, "Ñandú"], ["abc", "007", "", "", "ñandú"]),
    ],
)
def test_clave_exacta(valores: list[Any], esperado: list[str]) -> None:
    assert clave_exacta(pl.Series(valores)).to_list() == esperado


def test_clave_exacta_no_adivina_el_siglo() -> None:
    corta, igual, larga = clave_exacta(pl.Series(["05/03/80", "05/03/80", "05/03/1980"])).to_list()
    assert corta == igual != larga


def test_clave_exacta_vacia() -> None:
    assert clave_exacta(pl.Series([], dtype=pl.String)).to_list() == []


def test_clave_exacta_no_iguala_fechas_con_el_ano_corto() -> None:
    """Revisión final: «%Y» acepta años de una o dos cifras y cada formato los pone en un
    extremo. «05-03-12» (5 de marzo) y «12/03/05» (12 de marzo) se leían las dos como el año
    5 y cruzaban a dos homónimos. Sin las cuatro cifras, se comparan como texto."""
    guiones, barras = clave_exacta(pl.Series(["05-03-12", "12/03/05"])).to_list()
    assert guiones != barras
    assert clave_exacta(pl.Series(["1-2-3", "01-02-03"])).to_list() == ["1-2-3", "01-02-03"]


@pytest.mark.parametrize(
    "relleno",
    [
        *("S/D", " s/d ", "N/D", "N/A", "S/N", "Sin dato", "SIN DATOS", "Sin fecha", "No aplica"),
        *("No disponible", "NULL", "-", "---", ".", "?", "00/00/0000", "0000-00-00", "0/0/0"),
        "0000-00-00 00:00:00",
    ],
)
def test_clave_exacta_un_relleno_es_sin_dato(relleno: str) -> None:
    """«S/D» en los dos archivos no es el mismo dato: cruzaría a dos homónimos."""
    assert clave_exacta(pl.Series([relleno])).to_list() == [""]


@pytest.mark.parametrize("valor", ["0", "000", "00", "NA", "SD", "A-1", "0-1", "01/01/1900", "+"])
def test_clave_exacta_no_toma_por_relleno_un_dato(valor: str) -> None:
    assert clave_exacta(pl.Series([valor])).to_list() != [""]


def test_clave_exacta_la_medianoche_es_un_dato() -> None:
    assert clave_exacta(pl.Series([dt.time(0, 0)])).to_list() == ["00:00:00"]


@pytest.mark.parametrize(
    "escrita",
    [
        *("05/03/1980 00:00", "05/03/1980 0:00", "05/03/1980 00:00:00", "05-03-1980 00:00"),
        *("1980-03-05 00:00", "1980/03/05 00:00:00", "1980-03-05T00:00:00", "1980-03-05T00:00"),
        *("05/03/1980 12:00:00 a. m.", "05/03/1980 12:00 AM", "05/03/1980 12:00:00 a.\u00a0m."),
    ],
)
def test_clave_exacta_lee_la_fecha_con_hora(escrita: str) -> None:
    """Así salen las fechas de muchos sistemas; como texto no igualaban a la de Excel."""
    claves = clave_exacta(pl.Series([escrita, "05/03/1980"])).to_list()
    assert claves == ["1980-03-05", "1980-03-05"]


def test_clave_exacta_conserva_la_hora() -> None:
    horas = ["05/03/1980 09:30", "05/03/1980 09:30:00 a. m.", "05/03/1980 09:30 p. m."]
    assert clave_exacta(pl.Series(horas)).to_list() == [
        "1980-03-05 09:30:00",
        "1980-03-05 09:30:00",
        "1980-03-05 21:30:00",
    ]


def test_clave_exacta_con_hora_y_ano_corto_sigue_siendo_texto() -> None:
    assert clave_exacta(pl.Series(["05/03/80 00:00"])).to_list() == ["05/03/80 00:00"]


@pytest.mark.parametrize(
    "serie",
    [
        pl.Series(["Ana", " ", "S/D", "n/a", "-", "00/00/0000", "0", "NA", None, "05/03/1980"]),
        pl.Series([1, None, 0]),
        pl.Series([1.0, float("nan"), None]),
        pl.Series([dt.date(1980, 3, 5), None]),
        pl.Series([dt.datetime(1980, 3, 5, 8), None]),
        pl.Series([True, None]),
        pl.Series([None, None]),
        pl.Series([], dtype=pl.String),
    ],
)
def test_sin_dato_es_lo_mismo_que_en_la_columna_exacta(serie: pl.Series) -> None:
    assert sin_dato(serie).to_list() == (clave_exacta(serie) == "").to_list()


def test_fechas_de_valor_a_valor() -> None:
    marzo = dt.datetime(1980, 3, 5)
    escritas = [
        "05/03/1980",
        "1980-03-05 00:00:00",
        "05/03/1980 14:30",
        "05/03/1980 02:30 p. m.",
        "05/03/80",
        "S/D",
        "31/02/1980",
        None,
    ]
    tarde = marzo.replace(hour=14, minute=30)
    assert fechas_de(pl.Series(escritas)).to_list() == [marzo, marzo, tarde, tarde] + [None] * 4


def test_fechas_de_otros_tipos() -> None:
    assert fechas_de(pl.Series([dt.date(1980, 3, 5), None])).to_list() == [
        dt.datetime(1980, 3, 5),
        None,
    ]
    assert fechas_de(pl.Series([1980, 2001])).to_list() == [None, None]
    assert fechas_de(pl.Series([None, None])).to_list() == [None, None]
    assert fechas_de(pl.Series([dt.time(8)])).to_list() == [None]

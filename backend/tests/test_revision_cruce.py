"""Pruebas de las decisiones tomadas a mano sobre un cruce."""

from __future__ import annotations

import random
from collections.abc import Sequence
from typing import Any

import polars as pl
import pytest

from config import ajustes
from errores import DecisionNoValida, ParejaOcupada
from servicios.cruce_fuzzy import ConfiguracionCruce, ejecutar_cruce, preparar_candidatos_b
from servicios.cruce_varios import (
    ejecutar_cruce_varios,
    mejores_candidatos_varios,
    preparar_varios_b,
    puntuar_parejas_varios,
)
from servicios.normalizacion import OpcionesNormalizacion, clave_exacta
from servicios.revision_cruce import (
    Decision,
    aplicar_decisiones,
    buscar_candidatos,
    buscar_candidatos_varios,
    puntuar_parejas,
)

A = pl.Series("NOMBRE", ["Ana Ruiz", "Luis Gil", "Rosa Nava"])
B = pl.Series("NOMBRE", ["ANA RUIZ", "LUIS GIL", "ANA RUIS"])


def revisar(
    decisiones: Sequence[Decision], a: pl.Series = A, b: pl.Series = B, **config: Any
) -> pl.DataFrame:
    ajustes = ConfiguracionCruce(**{"umbral": 85, **config})
    tabla = ejecutar_cruce(a, b, ajustes).tabla
    return aplicar_decisiones(tabla, decisiones, lambda: [a], lambda: [b], ajustes)


def test_sin_decisiones_la_tabla_es_la_misma() -> None:
    config = ConfiguracionCruce(umbral=85)
    tabla = ejecutar_cruce(A, B, config).tabla

    def no_leer() -> list[pl.Series]:
        raise AssertionError("sin «usar» no hay que leer ninguna columna")

    revisada = aplicar_decisiones(tabla, [], no_leer, no_leer, config)
    assert revisada.drop("revision").equals(tabla)
    assert revisada["revision"].to_list() == [None, None, None]
    aplicar_decisiones(tabla, [Decision(0, "quitar")], no_leer, no_leer, config)


def test_usar_pone_la_pareja_y_su_parecido_real() -> None:
    fila = revisar([Decision(2, "usar", 1)]).row(2, named=True)
    assert fila["indice_b"] == 1
    assert (fila["estado"], fila["valor_comparado_b"]) == ("CRUZADO", "LUIS GIL")
    assert 0 < fila["puntuacion"] < 85
    assert fila["revision"] == "CAMBIADA A MANO"


def test_usar_la_del_programa_es_confirmar() -> None:
    tabla = revisar([Decision(0, "usar", 0)])
    assert tabla["revision"].to_list() == ["CONFIRMADA", None, None]
    assert tabla.drop("revision").equals(revisar([]).drop("revision"))


def test_quitar_deja_la_fila_sin_cruce() -> None:
    tabla = revisar([Decision(0, "quitar")])
    fila = tabla.row(0, named=True)
    assert (fila["indice_b"], fila["puntuacion"], fila["estado"]) == (None, 0, "SIN_CRUCE")
    assert (fila["valor_comparado_b"], fila["revision"]) == ("", "QUITADA A MANO")
    # Las demás no se mueven.
    assert tabla.slice(1).equals(revisar([]).slice(1))


def test_confirmar_vale_en_una_sin_cruce() -> None:
    fila = revisar([Decision(2, "confirmar")]).row(2, named=True)
    assert (fila["estado"], fila["revision"]) == ("SIN_CRUCE", "CONFIRMADA")


@pytest.mark.parametrize(
    "decisiones",
    [
        [Decision(3, "confirmar")],
        [Decision(-1, "confirmar")],
        [Decision(0, "usar", 3)],
        [Decision(0, "usar", -1)],
        [Decision(0, "usar")],
        [Decision(2, "quitar")],
        [Decision(0, "confirmar", 1)],
        [Decision(0, "confirmar"), Decision(0, "quitar")],
    ],
)
def test_decision_no_valida(decisiones: list[Decision]) -> None:
    with pytest.raises(DecisionNoValida):
        revisar(decisiones)


def test_uno_a_uno_no_repite_la_fila_de_b() -> None:
    with pytest.raises(ParejaOcupada):
        revisar([Decision(2, "usar", 1)], permitir_multiples=False)
    assert revisar([Decision(2, "usar", 1)])["indice_b"].to_list() == [0, 1, 1]


def test_uno_a_uno_deja_usar_la_que_se_libero_sin_importar_el_orden() -> None:
    decisiones = [Decision(1, "quitar"), Decision(2, "usar", 1)]
    for orden in (decisiones, decisiones[::-1]):
        tabla = revisar(orden, permitir_multiples=False)
        assert tabla["indice_b"].to_list() == [0, None, 1]


def test_el_parecido_a_mano_no_llega_al_umbral_por_redondeo() -> None:
    a, b = pl.Series(["HCJJAAFJDCEAC"]), pl.Series(["HCJJAAFIDCEAD"])  # 84,6
    assert puntuar_parejas(a, b, ConfiguracionCruce(umbral=85)).tolist() == [84]


def test_el_parecido_con_un_vacio_es_cero() -> None:
    # rapidfuzz da 100 a dos textos vacíos: serían idénticos dos que no tienen dato.
    vacios = pl.Series([None, "...", "Ana"], dtype=pl.String)
    otros = pl.Series([None, "", ""], dtype=pl.String)
    assert puntuar_parejas(vacios, otros, ConfiguracionCruce()).tolist() == [0, 0, 0]


PERSONAS = [
    ("ANA RUIZ", "1990-01-01"),
    ("LUIS GIL", "1970-02-02"),
    ("ANA RUIZ", "05/05/1985"),
    ("Pérez Soto, José", "S/D"),
    (None, "1985-05-05"),
]


def candidatos(
    valor_a: str | None,
    personas: Sequence[tuple[str | None, str]] = PERSONAS,
    *,
    limite: int = 5,
    busqueda: str | None = None,
    clave_a: str | None = None,
    config: ConfiguracionCruce | None = None,
) -> tuple[list[tuple[int, int]], bool]:
    config = config or ConfiguracionCruce(umbral=85)
    b = pl.Series([nombre for nombre, _ in personas], dtype=pl.String)
    claves = clave_exacta(pl.Series([fecha for _, fecha in personas], dtype=pl.String))
    return buscar_candidatos(
        valor_a,
        preparar_candidatos_b(b, config),
        config,
        clave_a=clave_a,
        claves_b=claves.to_list() if clave_a is not None else None,
        busqueda=busqueda,
        limite=limite,
    )


def test_los_homonimos_salen_por_separado_y_primero_el_del_mismo_dato() -> None:
    parejas, _ = candidatos("Ana Ruiz", clave_a="1985-05-05")
    assert parejas[:2] == [(2, 100), (0, 100)]
    # Sin columna exacta, por orden de fila.
    assert candidatos("Ana Ruiz")[0][:2] == [(0, 100), (2, 100)]


def test_sin_dato_en_a_no_da_preferencia_a_los_sin_dato_de_b() -> None:
    personas = [("ANA RUIZ", "1990-01-01"), ("ANA RUIZ", "S/D")]
    assert candidatos("Ana Ruiz", personas, clave_a="")[0] == [(0, 100), (1, 100)]


def test_da_los_mas_parecidos_y_dice_si_hay_mas() -> None:
    parejas, hay_mas = candidatos("Ana Ruiz", limite=3)
    assert [fila for fila, _ in parejas[:2]] == [0, 2] and len(parejas) == 3 and hay_mas
    assert parejas[2][1] < 85
    # La fila sin nombre no es candidata a nada: son cuatro y no cinco.
    parejas, hay_mas = candidatos("Ana Ruiz", limite=4)
    assert len(parejas) == 4 and not hay_mas


def test_la_busqueda_pide_todas_las_palabras_en_cualquier_orden() -> None:
    parejas, hay_mas = candidatos("Ana Ruiz", busqueda="jose  PEREZ")
    assert [fila for fila, _ in parejas] == [3] and not hay_mas
    assert candidatos("Ana Ruiz", busqueda="jose gil") == ([], False)


@pytest.mark.parametrize("busqueda", ["(", ".*", "[a", "\\", "  "])
def test_la_busqueda_no_es_una_expresion_regular(busqueda: str) -> None:
    config = ConfiguracionCruce(normalizacion=OpcionesNormalizacion(quitar_puntuacion=False))
    assert candidatos("Ana Ruiz", busqueda=busqueda, config=config) == ([], False)


def test_la_busqueda_literal_sin_quitar_los_signos() -> None:
    config = ConfiguracionCruce(normalizacion=OpcionesNormalizacion(quitar_puntuacion=False))
    personas = [("a.b", ""), ("axb", "")]
    parejas, _ = candidatos("ana", personas, busqueda="a.b", config=config)
    assert [fila for fila, _ in parejas] == [0]


def test_candidatos_con_vacios() -> None:
    assert candidatos("Ana Ruiz", [(None, "")]) == ([], False)
    assert candidatos("Ana Ruiz", []) == ([], False)
    assert candidatos(None) == ([], False)
    assert candidatos(None, busqueda="gil") == ([(1, 0)], False)


def test_el_candidato_no_llega_al_umbral_por_redondeo() -> None:
    assert candidatos("HCJJAAFJDCEAC", [("HCJJAAFIDCEAD", "")]) == ([(0, 84)], False)


# --- Con varios datos ----------------------------------------------------------

PESOS = [4, 2]
VARIOS_A = [
    pl.Series(["Ana Ruiz", "Luis Gil", None]),
    pl.Series(["Calle Roble 10", "Centro", "Centro"]),
]
VARIOS_B = [
    pl.Series(["ANA RUIZ", "ANA RUIZ", "LUIS GIL", "ANA RUIZ", ""]),
    pl.Series(["Hidalgo 900", "C. Roble 10", "Centro", None, "Centro"]),
]


def revisar_varios(*decisiones: Decision) -> list[dict[str, Any]]:
    config = ConfiguracionCruce(umbral=85)
    tabla = ejecutar_cruce_varios(VARIOS_A, VARIOS_B, PESOS, config).tabla
    revisada = aplicar_decisiones(
        tabla, decisiones, lambda: VARIOS_A, lambda: VARIOS_B, config, PESOS
    )
    return revisada.rows(named=True)


def test_varios_usar_pone_total_y_parecidos() -> None:
    fila = revisar_varios(Decision(0, "usar", 0))[0]
    esperado = puntuar_parejas_varios(
        [dato[:1] for dato in VARIOS_A],
        [dato[:1] for dato in VARIOS_B],
        PESOS,
        ConfiguracionCruce(),
    )
    assert (fila["indice_b"], fila["valor_comparado_b"]) == (0, "ANA RUIZ")
    assert fila["puntuacion"] == esperado.total[0] < 85
    assert (fila["parecido_0"], fila["parecido_1"]) == (100, esperado.por_dato[1][0])
    assert fila["comparados"] == 2


def test_varios_usar_una_sin_dato() -> None:
    fila = revisar_varios(Decision(0, "usar", 3))[0]
    assert (fila["puntuacion"], fila["parecido_1"], fila["comparados"]) == (100, None, 1)


def test_varios_usar_una_sin_principal() -> None:
    fila = revisar_varios(Decision(1, "usar", 4))[1]
    assert (fila["estado"], fila["puntuacion"]) == ("CRUZADO", 0)
    assert (fila["parecido_0"], fila["parecido_1"], fila["comparados"]) == (None, None, 0)


def test_varios_quitar_deja_los_parecidos_nulos() -> None:
    antes = revisar_varios()
    despues = revisar_varios(Decision(1, "quitar"))
    assert antes[1]["parecido_0"] == 100
    assert [despues[1][c] for c in ("parecido_0", "parecido_1", "comparados")] == [None] * 3
    assert despues[0] == antes[0]


def candidatos_varios(valores: Sequence[str | None], **otras: Any) -> list[tuple[int, int]]:
    config = ConfiguracionCruce(umbral=85)
    preparado = preparar_varios_b(VARIOS_B, config)
    return buscar_candidatos_varios(valores, preparado, PESOS, config, limite=10, **otras)[0]


def test_varios_los_candidatos_van_por_el_total() -> None:
    assert [fila for fila, _ in candidatos_varios(["Ana Ruiz", "Calle Roble 10"])] == [3, 1, 0, 2]
    # A igual total, antes la que se comparó con más datos.
    assert candidatos_varios(["Ana Ruiz", "C. Roble 10"])[:2] == [(1, 100), (3, 100)]


@pytest.mark.parametrize(
    ("busqueda", "filas"),
    [("roble", [1]), ("roble ana", [1]), ("ana", [3, 1, 0]), ("centro", [2]), ("roble gil", [])],
)
def test_varios_la_busqueda_mira_todos_los_datos(busqueda: str, filas: list[int]) -> None:
    # La fila 4 no tiene nombre: no es candidata a nada, aunque su colonia coincida.
    encontradas = candidatos_varios(["Ana Ruiz", "Calle Roble 10"], busqueda=busqueda)
    assert [fila for fila, _ in encontradas] == filas


def test_varios_sin_principal_no_hay_candidatos() -> None:
    assert candidatos_varios([None, "Centro"]) == []


@pytest.mark.parametrize("tabla_maxima", [0, 20_000_000])
def test_varios_el_candidato_da_lo_mismo_que_el_cruce(
    tabla_maxima: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "max_celdas_tabla_dato", tabla_maxima)
    azar = random.Random(4)

    def lado() -> list[pl.Series]:
        nombres = [" ".join(azar.choices(["ANA", "ANNA", "RUIZ", "GIL"], k=2)) for _ in range(30)]
        otros = [azar.choice([None, "CENTRO", "CENTRAL", "NORTE"]) for _ in nombres]
        return [pl.Series(nombres), pl.Series(otros)]

    a, b = lado(), lado()
    config = ConfiguracionCruce(umbral=0)
    tabla = ejecutar_cruce_varios(a, b, PESOS, config).tabla
    preparado = preparar_varios_b(b, config)
    del_cruce = tabla.select("indice_b", "puntuacion").rows()
    assert mejores_candidatos_varios(a, preparado, PESOS, config) == del_cruce
    for fila, pareja in enumerate(del_cruce):
        valores = [dato[fila] for dato in a]
        parejas, _ = buscar_candidatos_varios(valores, preparado, PESOS, config, limite=1)
        assert parejas == [pareja]

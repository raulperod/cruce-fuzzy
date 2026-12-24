"""Pruebas de la depuración: qué fila se conserva en cada grupo de duplicados."""

from __future__ import annotations

import datetime as dt
import random
from typing import Any, get_args

import polars as pl
import pytest

from errores import DecisionNoValida
from servicios.depuracion import (
    DecisionGrupo,
    Depuracion,
    ReglaConservar,
    contar_vacias,
    depurar,
    siguiente_por_revisar,
    tabla_depurada,
    tabla_quitadas,
)
from servicios.duplicados import nombre_anadida

# Grupo 1: filas 0, 2 y 5. Grupo 2, por revisar: 1 y 3. Las demás, sin grupo.
GRUPOS = [1, 2, 1, 2, None, 1, None, None]
REVISAR = [False, True, False, True, False, False, False, False]
VACIAS = [2, 0, 1, 0, 0, 1, 0, 0]
D1990, D2001 = dt.datetime(1990, 1, 1), dt.datetime(2001, 1, 1)


def tabla(grupos: list[int | None] = GRUPOS, revisar: list[bool] = REVISAR) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "fila": range(len(grupos)),
            "grupo": grupos,
            "parecido": [None if g is None else 95 for g in grupos],
            "revisar": revisar,
        },
        schema={"fila": pl.UInt32, "grupo": pl.Int64, "parecido": pl.UInt8, "revisar": pl.Boolean},
    )


def con(
    *decisiones: DecisionGrupo, regla: ReglaConservar = "completa", fechas: list[Any] | None = None
) -> Depuracion:
    serie = None if fechas is None else pl.Series(fechas, dtype=pl.Datetime("us"))
    return depurar(tabla(), decisiones, regla, pl.Series(VACIAS, dtype=pl.UInt32), serie)


def quedan(depuracion: Depuracion, grupo: int = 1) -> list[int]:
    return (
        depuracion.tabla.filter((pl.col("grupo") == grupo) & pl.col("conserva"))
        .get_column("fila")
        .to_list()
    )


def test_completa_y_su_empate() -> None:
    depuracion = con()
    assert quedan(depuracion) == [2]
    assert (depuracion.quitadas, depuracion.quedan) == (2, 6)


def test_primera_y_ultima() -> None:
    assert quedan(con(regla="primera")) == [0]
    assert quedan(con(regla="ultima")) == [5]


def test_reciente() -> None:
    assert quedan(
        con(regla="reciente", fechas=[D1990, None, D2001, None, None, D2001, None, None])
    ) == [2]
    assert quedan(
        con(regla="reciente", fechas=[D1990, None, None, None, None, D2001, None, None])
    ) == [5]


def test_grupo_sin_ninguna_fecha() -> None:
    """Decide la más completa, y se cuenta: quien eligió la fecha tiene que saberlo."""
    fechas = [None, D1990, None, D2001, None, None, None, None]
    depuracion = con(regla="reciente", fechas=fechas)
    assert (quedan(depuracion), depuracion.sin_fecha) == ([2], 1)
    assert con(DecisionGrupo(1, (0,)), regla="reciente", fechas=fechas).sin_fecha == 0


def test_por_revisar_no_se_toca() -> None:
    depuracion = con()
    assert (quedan(depuracion, 2), depuracion.pendientes) == ([1, 3], 1)
    assert depuracion.tabla.filter("propuesta").get_column("fila").to_list() == [1, 2]


@pytest.mark.parametrize(
    ("decision", "esperadas"),
    [
        (DecisionGrupo(2, (3,)), [3]),
        (DecisionGrupo(2, (1, 3)), [1, 3]),
        (DecisionGrupo(2, todas=True), [1, 3]),
    ],
)
def test_decidir(decision: DecisionGrupo, esperadas: list[int]) -> None:
    depuracion = con(decision)
    assert quedan(depuracion, 2) == esperadas
    assert (depuracion.pendientes, depuracion.decididos) == (0, 1)
    assert depuracion.tabla.filter("a_mano").get_column("fila").to_list() == [1, 3]


@pytest.mark.parametrize("regla", get_args(ReglaConservar))
def test_cambiar_la_regla_no_mueve_lo_decidido(regla: ReglaConservar) -> None:
    assert quedan(con(DecisionGrupo(1, (0,)), regla=regla, fechas=[D1990] * 8)) == [0]


@pytest.mark.parametrize(
    "decisiones",
    [
        [DecisionGrupo(9, (0,))],
        [DecisionGrupo(0, (4,))],
        [DecisionGrupo(1, (0,)), DecisionGrupo(1, (2,))],
        [DecisionGrupo(1)],
        [DecisionGrupo(1, (1,))],
        [DecisionGrupo(1, (4,))],
        [DecisionGrupo(1, (99,))],
        [DecisionGrupo(1, (0, 0))],
        [DecisionGrupo(1, (0,), todas=True)],
    ],
)
def test_no_validas(decisiones: list[DecisionGrupo]) -> None:
    with pytest.raises(DecisionNoValida):
        con(*decisiones)


def test_siguiente_da_la_vuelta() -> None:
    grupos: list[int | None] = [g for g in range(1, 8) for _ in range(2)]
    marco = tabla(grupos, [g in (2, 5, 7) for g in grupos])
    vacias = pl.Series([0] * 14, dtype=pl.UInt32)

    def siguiente(grupo: int | None, *decididos: int) -> int | None:
        decisiones = [DecisionGrupo(g, todas=True) for g in decididos]
        return siguiente_por_revisar(depurar(marco, decisiones, "completa", vacias, None), grupo)

    assert [siguiente(None), siguiente(5), siguiente(7), siguiente(3)] == [2, 7, 2, 5]
    assert (siguiente(5, 5, 7), siguiente(2, 2, 5, 7)) == (2, None)


def test_sin_ningun_grupo() -> None:
    depuracion = depurar(
        tabla([None, None], [False, False]), [], "completa", pl.Series([0, 0]), None
    )
    assert (depuracion.quitadas, depuracion.quedan, depuracion.pendientes) == (0, 2, 0)
    assert siguiente_por_revisar(depuracion, None) is None


def test_contar_vacias() -> None:
    marco = pl.DataFrame(
        {"nombre": ["Ana", "S/D", None], "edad": [1, None, None], "alta": ["-", "05/03/1980", " "]}
    )
    assert contar_vacias(marco).to_list() == [1, 2, 3]


def ingenua(
    grupos: list[int | None],
    revisar: list[bool],
    vacias: list[int],
    fechas: list[Any],
    regla: str,
    decisiones: dict[int, DecisionGrupo],
) -> list[bool]:
    """Lo mismo, fila a fila y sin prisa."""
    resultado = [True] * len(grupos)
    for grupo in {g for g in grupos if g is not None}:
        filas = [i for i, g in enumerate(grupos) if g == grupo]
        decision = decisiones.get(grupo)
        if decision is not None:
            se_quedan = set(filas) if decision.todas else set(decision.conservar)
        elif revisar[filas[0]]:
            se_quedan = set(filas)
        elif regla == "primera":
            se_quedan = {min(filas)}
        elif regla == "ultima":
            se_quedan = {max(filas)}
        else:
            candidatas = filas
            if regla == "reciente" and any(fechas[i] for i in filas):
                mayor = max(fechas[i] for i in filas if fechas[i])
                candidatas = [i for i in filas if fechas[i] == mayor]
            se_quedan = {min(candidatas, key=lambda i: (vacias[i], i))}
        for i in filas:
            resultado[i] = i in se_quedan
    return resultado


def test_al_azar_contra_una_version_ingenua() -> None:
    azar = random.Random(23)
    for _ in range(200):
        total = azar.randint(1, 30)
        crudos = [azar.choice([None, 1, 2, 3, 4, 5]) for _ in range(total)]
        # Como los da la búsqueda: seguidos desde el 1 y con dos filas o más.
        buenos = sorted({g for g in crudos if g is not None and crudos.count(g) > 1})
        numero = {g: i + 1 for i, g in enumerate(buenos)}
        grupos = [numero.get(g) if g is not None else None for g in crudos]
        marcados = {g for g in numero.values() if azar.random() < 0.3}
        revisar = [g in marcados for g in grupos]
        vacias = [azar.randint(0, 3) for _ in range(total)]
        fechas = [azar.choice([None, D1990, D2001]) for _ in range(total)]
        regla: ReglaConservar = azar.choice(get_args(ReglaConservar))
        decisiones = {}
        for grupo in numero.values():
            if azar.random() < 0.3:
                filas = [i for i, g in enumerate(grupos) if g == grupo]
                elegidas = tuple(azar.sample(filas, azar.randint(1, len(filas))))
                todas = azar.random() < 0.3
                decisiones[grupo] = DecisionGrupo(grupo, () if todas else elegidas, todas)
        depuracion = depurar(
            tabla(grupos, revisar),
            list(decisiones.values()),
            regla,
            pl.Series(vacias, dtype=pl.UInt32),
            pl.Series(fechas, dtype=pl.Datetime("us")),
        )
        conserva = depuracion.tabla.get_column("conserva").to_list()
        assert conserva == ingenua(grupos, revisar, vacias, fechas, regla, decisiones)
        assert depuracion.quitadas + depuracion.quedan == total
        for grupo in numero.values():
            assert any(c for c, g in zip(conserva, grupos, strict=True) if g == grupo)


# --- Archivos ----------------------------------------------------------------

ORIGINALES = pl.DataFrame(
    {
        "NOMBRE": list("abcdefgh"),
        "ALTA": [dt.date(2020, 1, dia) for dia in range(1, 9)],
        "EDAD": [None, *range(1, 8)],
    }
)


def test_depurada() -> None:
    depurada = tabla_depurada(ORIGINALES, con())
    assert depurada.schema == ORIGINALES.schema
    assert depurada.get_column("NOMBRE").to_list() == list("bcdegh")


def test_quitadas() -> None:
    quitadas = tabla_quitadas(ORIGINALES, con(DecisionGrupo(2, (3,))))
    assert quitadas.columns == [
        "FILA_ORIGINAL", "GRUPO", "SE_CONSERVO", "DECISION", "NOMBRE", "ALTA", "EDAD",
    ]  # fmt: skip
    assert quitadas.select(pl.nth(range(5))).rows() == [
        (2, 1, "4", "REGLA", "a"),
        (7, 1, "4", "REGLA", "f"),
        (3, 2, "5", "A MANO", "b"),
    ]
    assert quitadas.schema["ALTA"] == pl.Date


def test_quitadas_conservando_dos() -> None:
    quitadas = tabla_quitadas(ORIGINALES, con(DecisionGrupo(1, (2, 0))))
    assert quitadas.select(pl.nth(range(4))).rows() == [(7, 1, "2, 4", "A MANO")]


def test_quitadas_con_muchas_conservadas() -> None:
    marco = tabla([1] * 24, [False] * 24)
    depuracion = depurar(
        marco, [DecisionGrupo(1, tuple(range(23)))], "completa", pl.Series([0] * 24), None
    )
    quitadas = tabla_quitadas(pl.DataFrame({"N": range(24)}), depuracion)
    esperado = ", ".join(str(n) for n in range(2, 22)) + " y 3 más"
    assert quitadas.get_column("SE_CONSERVO").to_list() == [esperado]


def test_quitadas_con_choque_de_nombre() -> None:
    propias = ORIGINALES.rename({"NOMBRE": "GRUPO"})
    quitadas = tabla_quitadas(propias, con())
    assert quitadas.get_column("GRUPO").to_list() == ["a", "f"]
    assert quitadas.get_column("GRUPO_DUP").to_list() == [1, 1]
    assert tabla_depurada(propias, con()).columns == propias.columns


def test_sin_nada_que_quitar() -> None:
    depuracion = con(DecisionGrupo(1, todas=True))
    assert tabla_quitadas(ORIGINALES, depuracion).height == 0
    assert tabla_depurada(ORIGINALES, depuracion).equals(ORIGINALES)


def test_nombre_anadido_con_el_nombre_y_su_dup_ocupados() -> None:
    """Pasa al volver a procesar un archivo ya descargado de aquí."""
    originales = pl.DataFrame({"GRUPO": ["a"], "GRUPO_DUP": ["b"]})
    assert nombre_anadida("GRUPO", originales) == "GRUPO_DUP_DUP"
    assert nombre_anadida("DECISION", originales) == "DECISION"

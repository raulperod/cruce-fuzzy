"""Depurar un archivo con duplicados: qué filas de cada grupo se conservan.

La tabla de grupos (``servicios/duplicados.py``) no se toca. Con la regla y lo que haya
decidido una persona se calcula cada vez qué filas quedan, y de ahí salen la vista previa
y el archivo. Un grupo «revisar» que nadie ha decidido conserva todas sus filas: puede
estar juntando a personas distintas.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import polars as pl

from errores import DecisionNoValida
from servicios.duplicados import nombre_anadida
from servicios.normalizacion import sin_dato

# Cuántas filas conservadas se nombran junto a cada quitada; las demás, sólo cuántas.
_CONSERVADAS_A_LA_VISTA = 20

ReglaConservar = Literal["completa", "primera", "ultima", "reciente"]


@dataclass(frozen=True)
class DecisionGrupo:
    """Las filas que una persona conserva de un grupo; ``todas``: no son duplicados."""

    grupo: int
    conservar: tuple[int, ...] = ()
    todas: bool = False


@dataclass(frozen=True)
class Depuracion:
    """Qué pasa con cada fila del archivo, en su orden, y las cifras."""

    tabla: pl.DataFrame  # fila, grupo, revisar, conserva, propuesta, a_mano
    quitadas: int
    quedan: int
    # Grupos «revisar» sin decidir.
    pendientes: int
    decididos: int
    # Grupos sin decidir donde ninguna fila tenía fecha y eligió «la más completa».
    sin_fecha: int


def contar_vacias(marco: pl.DataFrame) -> pl.Series:
    """Cuántas celdas sin dato tiene cada fila («S/D» y parecidos cuentan)."""
    vacias = pl.zeros(marco.height, dtype=pl.UInt32, eager=True)
    for columna in marco.iter_columns():
        vacias = vacias + sin_dato(columna).cast(pl.UInt32)
    return vacias.alias("vacias")


def _comprobar(decisiones: Sequence[DecisionGrupo], tabla: pl.DataFrame) -> None:
    grupos = tabla.get_column("grupo").to_list() if decisiones else []
    existentes = set(grupos) - {None}
    vistos: set[int] = set()
    for decision in decisiones:
        if decision.grupo not in existentes:
            raise DecisionNoValida(
                "Un grupo que revisó ya no existe. Vuelva a buscar los duplicados."
            )
        if decision.grupo in vistos:
            raise DecisionNoValida("Hay dos decisiones para el mismo grupo. Deje sólo una.")
        vistos.add(decision.grupo)
        if decision.todas == bool(decision.conservar):
            raise DecisionNoValida("Elija al menos una fila para conservar en cada grupo.")
        if len(set(decision.conservar)) != len(decision.conservar) or any(
            fila >= len(grupos) or grupos[fila] != decision.grupo for fila in decision.conservar
        ):
            raise DecisionNoValida(
                "Una de las filas elegidas no es de ese grupo. Vuelva a revisarlo."
            )


def _propuestas(con_grupo: pl.DataFrame, regla: ReglaConservar) -> pl.DataFrame:
    """La fila que elige la regla en cada grupo. ``completa`` desempata y suple a las demás."""
    if regla == "ultima":
        orden, al_reves = ["grupo", "fila"], [False, True]
    elif regla == "primera":
        orden, al_reves = ["grupo", "fila"], [False, False]
    elif regla == "reciente":
        orden, al_reves = ["grupo", "fecha", "vacias", "fila"], [False, True, False, False]
    else:
        orden, al_reves = ["grupo", "vacias", "fila"], [False, False, False]
    return (
        con_grupo.sort(orden, descending=al_reves, nulls_last=True)
        .unique("grupo", keep="first", maintain_order=True)
        .select("fila", propuesta=pl.lit(True))
    )


def depurar(
    tabla: pl.DataFrame,
    decisiones: Sequence[DecisionGrupo],
    regla: ReglaConservar,
    vacias: pl.Series,
    fechas: pl.Series | None,
) -> Depuracion:
    """Qué filas quedan. ``vacias`` y ``fechas`` van alineadas con las filas del archivo;
    ``fechas`` sólo hace falta con la regla ``reciente``."""
    _comprobar(decisiones, tabla)
    base = tabla.select(
        "fila",
        "grupo",
        "revisar",
        vacias.alias("vacias"),
        (pl.lit(None, dtype=pl.Datetime("us")) if fechas is None else pl.lit(fechas)).alias(
            "fecha"
        ),
    )
    con_grupo = base.filter(pl.col("grupo").is_not_null())
    decididos = [decision.grupo for decision in decisiones]
    elegidas = [fila for decision in decisiones for fila in decision.conservar]
    enteros = [decision.grupo for decision in decisiones if decision.todas]
    marcada = (
        base.join(_propuestas(con_grupo, regla), on="fila", how="left", maintain_order="left")
        .with_columns(
            pl.col("propuesta").fill_null(False),
            a_mano=pl.col("grupo").is_in(decididos).fill_null(False),
        )
        .with_columns(
            conserva=pl.when(pl.col("grupo").is_null())
            .then(True)
            .when("a_mano")
            .then(pl.col("grupo").is_in(enteros) | pl.col("fila").cast(pl.Int64).is_in(elegidas))
            .otherwise(pl.col("revisar") | pl.col("propuesta"))
        )
    )
    sin_decidir = marcada.filter(pl.col("grupo").is_not_null() & ~pl.col("a_mano"))
    sin_fecha = 0
    if regla == "reciente":
        por_grupo = sin_decidir.group_by("grupo").agg(pl.col("fecha").is_null().all())
        sin_fecha = int(por_grupo.get_column("fecha").sum())
    quedan = int(marcada.get_column("conserva").sum())
    return Depuracion(
        tabla=marcada.select("fila", "grupo", "revisar", "conserva", "propuesta", "a_mano"),
        quitadas=marcada.height - quedan,
        quedan=quedan,
        pendientes=sin_decidir.filter("revisar").get_column("grupo").n_unique(),
        decididos=len(decisiones),
        sin_fecha=sin_fecha,
    )


def siguiente_por_revisar(depuracion: Depuracion, grupo: int | None) -> int | None:
    """El próximo grupo «revisar» sin decidir después de ``grupo``; al final, da la vuelta."""
    pendientes = (
        depuracion.tabla.filter(pl.col("revisar") & ~pl.col("a_mano"))
        .get_column("grupo")
        .unique()
        .sort()
        .to_list()
    )
    otros = [pendiente for pendiente in pendientes if pendiente != grupo]
    return next((p for p in otros if grupo is None or p > grupo), otros[0] if otros else None)


# ---------------------------------------------------------------------------
# Archivos
# ---------------------------------------------------------------------------


def tabla_depurada(originales: pl.DataFrame, depuracion: Depuracion) -> pl.DataFrame:
    """El archivo sin las filas quitadas: mismas columnas y mismo orden."""
    return originales.filter(depuracion.tabla.get_column("conserva"))


def tabla_quitadas(
    originales: pl.DataFrame, depuracion: Depuracion, *, fila_cabecera: int = 1
) -> pl.DataFrame:
    """Las filas quitadas, cada una con cuáles se conservaron en su lugar."""
    # Como la numera Excel: los datos empiezan debajo de los nombres de las columnas.
    numero = pl.col("fila").cast(pl.Int64) + fila_cabecera + 1
    conservadas = (
        depuracion.tabla.filter(pl.col("grupo").is_not_null() & pl.col("conserva"))
        .group_by("grupo")
        .agg(
            numero.sort().head(_CONSERVADAS_A_LA_VISTA).cast(pl.String).str.join(", "),
            cuantas=pl.len(),
        )
        .select(
            "grupo",
            se_conservo=pl.when(pl.col("cuantas") > _CONSERVADAS_A_LA_VISTA)
            .then(
                pl.format(
                    "{} y {} más",
                    "fila",
                    pl.col("cuantas").cast(pl.Int64) - _CONSERVADAS_A_LA_VISTA,
                )
            )
            .otherwise("fila"),
        )
    )
    quitadas = (
        depuracion.tabla.filter(~pl.col("conserva"))
        .join(conservadas, on="grupo", how="left")
        .sort("grupo", "fila")
    )
    anadidas = quitadas.select(
        numero.alias(nombre_anadida("FILA_ORIGINAL", originales)),
        pl.col("grupo").alias(nombre_anadida("GRUPO", originales)),
        pl.col("se_conservo").alias(nombre_anadida("SE_CONSERVO", originales)),
        pl.when("a_mano")
        .then(pl.lit("A MANO"))
        .otherwise(pl.lit("REGLA"))
        .alias(nombre_anadida("DECISION", originales)),
    )
    return anadidas.hstack(originales[quitadas.get_column("fila")])

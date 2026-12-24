"""Las decisiones de una persona sobre el resultado de un cruce.

La tabla del cruce no se modifica: con las decisiones se calcula otra, la revisada, de
la que salen la vista previa y el archivo. Así deshacer es quitar la decisión, y sin
decisiones todo es como si esto no existiera.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Literal

import numpy as np
import polars as pl
from rapidfuzz import process

from errores import DecisionNoValida, ParejaOcupada
from servicios.cruce_fuzzy import (
    ALGORITMOS,
    ESTADO_CRUZADO,
    ESTADO_SIN_CRUCE,
    CandidatosB,
    ConfiguracionCruce,
)
from servicios.normalizacion import a_texto, normalizar_serie, normalizar_texto

REVISION_CONFIRMADA = "CONFIRMADA"
REVISION_CAMBIADA = "CAMBIADA A MANO"
REVISION_QUITADA = "QUITADA A MANO"

_VOLVER_A_CRUZAR = "Puede que los archivos hayan cambiado: vuelva a cruzar."

AccionDecision = Literal["confirmar", "usar", "quitar"]


@dataclass(frozen=True)
class Decision:
    indice_a: int
    accion: AccionDecision
    indice_b: int | None = None


def _sin_redondear_al_alza(comparar: Callable[[int | None], np.ndarray], umbral: int) -> np.ndarray:
    """Las puntuaciones de ``comparar(corte)``, con la regla de ``mejores_candidatos``: la
    que no llega al umbral se queda por debajo aunque al redondear lo alcanzara."""
    con_corte = comparar(umbral)
    return np.where(con_corte >= umbral, con_corte, np.minimum(comparar(None), max(umbral - 1, 0)))


def puntuar_parejas(
    valores_a: pl.Series, valores_b: pl.Series, config: ConfiguracionCruce
) -> np.ndarray:
    """El parecido de cada valor de A con el de B que está en su misma posición.

    Cero si alguno de los dos está vacío.
    """
    textos_a = normalizar_serie(a_texto(valores_a), config.normalizacion).fill_null("").to_list()
    textos_b = normalizar_serie(a_texto(valores_b), config.normalizacion).fill_null("").to_list()

    def comparar(corte: int | None) -> np.ndarray:
        return process.cpdist(
            textos_a,
            textos_b,
            scorer=ALGORITMOS[config.algoritmo],
            score_cutoff=corte,
            dtype=np.uint8,
        )

    if not textos_a:
        return np.empty(0, dtype=np.uint8)
    puntuacion = _sin_redondear_al_alza(comparar, config.umbral)
    # Para rapidfuzz dos textos vacíos son idénticos; aquí no hay nada que comparar.
    con_texto = [bool(a and b) for a, b in zip(textos_a, textos_b, strict=True)]
    return np.where(con_texto, puntuacion, 0).astype(np.uint8)


def _comprobar(decision: Decision, filas_a: int, tiene_pareja: np.ndarray) -> None:
    if not 0 <= decision.indice_a < filas_a:
        raise DecisionNoValida(
            f"Una de las filas revisadas ya no está en el resultado. {_VOLVER_A_CRUZAR}"
        )
    if (decision.accion == "usar") != (decision.indice_b is not None):
        raise DecisionNoValida(
            "Falta decir qué fila del Archivo B se usa. Elija la pareja otra vez."
        )
    if decision.accion == "quitar" and not tiene_pareja[decision.indice_a]:
        raise DecisionNoValida("Esa fila no tenía pareja: no hay ninguna que quitar.")


def aplicar_decisiones(
    tabla: pl.DataFrame,
    decisiones: Sequence[Decision],
    leer_a: Callable[[], pl.Series],
    leer_b: Callable[[], pl.Series],
    config: ConfiguracionCruce,
) -> pl.DataFrame:
    """La tabla del cruce con lo decidido, y ``revision``: qué decidió la persona, o nulo.

    ``leer_a`` y ``leer_b`` dan las columnas comparadas; sólo se llaman si se eligió
    alguna pareja, que es lo único que obliga a calcular un parecido.
    """
    if not decisiones:
        return tabla.with_columns(pl.lit(None, dtype=pl.String).alias("revision"))

    indice_b = tabla.get_column("indice_b").fill_null(-1).to_numpy().copy()
    puntuacion = tabla.get_column("puntuacion").to_numpy().copy()
    valores_b = tabla.get_column("valor_comparado_b").to_list()
    revision: list[str | None] = [None] * tabla.height
    del_programa = indice_b.copy()
    tenia_pareja = del_programa >= 0

    elegidas: list[tuple[int, int]] = []
    for decision in decisiones:
        _comprobar(decision, tabla.height, tenia_pareja)
        fila = decision.indice_a
        if revision[fila] is not None:
            raise DecisionNoValida("Hay dos decisiones para la misma fila. Recargue la página.")
        if decision.accion == "quitar":
            indice_b[fila], puntuacion[fila], valores_b[fila] = -1, 0, ""
            revision[fila] = REVISION_QUITADA
        elif decision.indice_b is None or decision.indice_b == del_programa[fila]:
            revision[fila] = REVISION_CONFIRMADA
        else:
            elegidas.append((fila, decision.indice_b))
            revision[fila] = REVISION_CAMBIADA

    if elegidas:
        serie_a, serie_b = leer_a(), leer_b()
        filas_a = [fila for fila, _ in elegidas]
        filas_b = [fila for _, fila in elegidas]
        if len(serie_a) <= max(filas_a) or min(filas_b) < 0 or len(serie_b) <= max(filas_b):
            raise DecisionNoValida(
                f"Una de las parejas elegidas ya no está en los archivos. {_VOLVER_A_CRUZAR}"
            )
        de_b = serie_b.gather(filas_b)
        indice_b[filas_a] = filas_b
        puntuacion[filas_a] = puntuar_parejas(serie_a.gather(filas_a), de_b, config)
        for fila, valor in zip(filas_a, a_texto(de_b).to_list(), strict=True):
            valores_b[fila] = valor or ""

    # Sobre la tabla ya revisada: así no importa en qué orden se decidió.
    if not config.permitir_multiples:
        usadas = indice_b[indice_b >= 0]
        if len(np.unique(usadas)) != len(usadas):
            raise ParejaOcupada(
                "Esa fila del Archivo B ya es la pareja de otra. Deje antes sin pareja a la otra."
            )

    con_pareja = indice_b >= 0
    return tabla.with_columns(
        pl.when(pl.Series(con_pareja))
        .then(pl.Series(indice_b))
        .otherwise(None)
        .cast(tabla.schema["indice_b"])
        .alias("indice_b"),
        pl.Series("puntuacion", puntuacion),
        pl.Series("estado", np.where(con_pareja, ESTADO_CRUZADO, ESTADO_SIN_CRUCE)),
        pl.Series("valor_comparado_b", valores_b, dtype=pl.String),
        pl.Series("revision", revision, dtype=pl.String),
    )


def buscar_candidatos(
    valor_a: str | None,
    preparado: CandidatosB,
    config: ConfiguracionCruce,
    *,
    clave_a: str | None = None,
    claves_b: Sequence[str] | None = None,
    busqueda: str | None = None,
    limite: int,
) -> tuple[list[tuple[int, int]], bool]:
    """Las filas de B más parecidas a un valor de A, con su parecido, y si hay más.

    Son filas y no textos distintos: de dos homónimos salen los dos. A igual parecido va
    primero la que tiene el mismo dato exacto (``clave_a`` y ``claves_b``) y después la
    primera del archivo. Con ``busqueda``, sólo las que contienen todas sus palabras.
    """
    opciones = preparado.opciones
    if not opciones:
        return [], False
    texto_a = normalizar_texto(valor_a, config.normalizacion)

    admitidas = np.ones(len(opciones), dtype=bool)
    if busqueda is not None:
        # Lo escrito, tal cual y con sus abreviaturas completas: «sec» puede ser
        # «Secundaria» o el principio de «Secretos».
        tal_cual = replace(config.normalizacion, abreviaturas=False)
        palabras = normalizar_texto(busqueda, tal_cual).split()
        if not palabras:
            return [], False
        textos = pl.Series(opciones, dtype=pl.String)

        def contiene(palabra: str) -> np.ndarray:
            return textos.str.contains(palabra, literal=True).to_numpy()

        for palabra in palabras:
            formas = {palabra}
            if config.normalizacion.abreviaturas:
                # Las palabras completas van siempre en minúsculas y sin acentos.
                formas |= {
                    normalizar_texto(palabra, config.normalizacion),
                    normalizar_texto(palabra),
                }
            admitidas &= np.any([contiene(forma) for forma in formas], axis=0)
        if config.normalizacion.abreviaturas:
            # Y todo junto: «No.» sólo es «número» con su cifra detrás.
            completas = normalizar_texto(busqueda, config.normalizacion).split()
            admitidas |= np.all([contiene(palabra) for palabra in completas], axis=0)
    elif not texto_a:
        return [], False

    puntuacion = np.zeros(len(opciones), dtype=np.uint8)
    posiciones = np.flatnonzero(admitidas)
    if texto_a and len(posiciones):

        def comparar(corte: int | None) -> np.ndarray:
            return process.cdist(
                [texto_a],
                [opciones[posicion] for posicion in posiciones],
                scorer=ALGORITMOS[config.algoritmo],
                score_cutoff=corte,
                dtype=np.uint8,
            )[0]

        puntuacion[posiciones] = _sin_redondear_al_alza(comparar, config.umbral)

    por_fila = preparado.posicion_por_fila
    filas = np.flatnonzero((por_fila >= 0) & admitidas[por_fila])
    de_cada_fila = puntuacion[por_fila[filas]].astype(np.int16)
    otro_dato = np.zeros(len(filas), dtype=bool)
    if clave_a and claves_b is not None:
        otro_dato = np.fromiter(
            (claves_b[fila] != clave_a for fila in filas.tolist()), bool, len(filas)
        )
    orden = np.lexsort((filas, otro_dato, -de_cada_fila))[:limite]
    parejas = [(int(filas[i]), int(de_cada_fila[i])) for i in orden]
    return parejas, len(filas) > limite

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
from servicios.cruce_varios import (
    PESO_PRINCIPAL,
    Parecidos,
    VariosB,
    columnas_parecidos,
    parecidos_con_todo_b,
    puntuar_parejas_varios,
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
    leer_a: Callable[[], Sequence[pl.Series]],
    leer_b: Callable[[], Sequence[pl.Series]],
    config: ConfiguracionCruce,
    pesos: Sequence[int] = (PESO_PRINCIPAL,),
) -> pl.DataFrame:
    """La tabla del cruce con lo decidido, y ``revision``: qué decidió la persona, o nulo.

    ``leer_a`` y ``leer_b`` dan los datos comparados, uno por peso; sólo se llaman si se
    eligió alguna pareja, que es lo único que obliga a calcular un parecido.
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
    parecidos: Parecidos | None = None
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
        datos_a, datos_b = leer_a(), leer_b()
        serie_a, serie_b = datos_a[0], datos_b[0]
        filas_a = [fila for fila, _ in elegidas]
        filas_b = [fila for _, fila in elegidas]
        if len(serie_a) <= max(filas_a) or min(filas_b) < 0 or len(serie_b) <= max(filas_b):
            raise DecisionNoValida(
                f"Una de las parejas elegidas ya no está en los archivos. {_VOLVER_A_CRUZAR}"
            )
        de_b = serie_b.gather(filas_b)
        indice_b[filas_a] = filas_b
        if len(pesos) > 1:
            parecidos = puntuar_parejas_varios(
                [dato.gather(filas_a) for dato in datos_a],
                [dato.gather(filas_b) for dato in datos_b],
                pesos,
                config,
            )
            puntuacion[filas_a] = parecidos.total
        else:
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
    if len(pesos) > 1:
        tabla = _con_parecidos(tabla, con_pareja, [fila for fila, _ in elegidas], parecidos)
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


def _con_parecidos(
    tabla: pl.DataFrame, con_pareja: np.ndarray, elegidas: list[int], nuevos: Parecidos | None
) -> pl.DataFrame:
    """El parecido de cada dato: el de las parejas elegidas, y ninguno sin pareja."""
    nombres = [n for n in tabla.columns if n.startswith("parecido_")] + ["comparados"]
    cambiada = np.zeros(tabla.height, dtype=bool)
    cambiada[elegidas] = True
    de_nuevos = (
        columnas_parecidos(tabla.height, np.array(elegidas), nuevos)
        if nuevos is not None
        else [pl.Series(n, [None] * tabla.height, dtype=pl.UInt8) for n in nombres]
    )
    return tabla.with_columns(
        pl.when(~pl.Series(con_pareja))
        .then(None)
        .when(pl.Series(cambiada))
        .then(nueva)
        .otherwise(pl.col(nueva.name))
        .alias(nueva.name)
        for nueva in de_nuevos
    )


def _filas_que_contienen(
    busqueda: str, config: ConfiguracionCruce, contiene: Callable[[str], np.ndarray]
) -> np.ndarray | None:
    """Dónde están todas las palabras de una búsqueda, o ``None`` si no lleva ninguna.
    ``contiene`` dice, para cada sitio donde se busca, si tiene un texto."""
    # Lo escrito, tal cual y con sus abreviaturas completas: «sec» puede ser
    # «Secundaria» o el principio de «Secretos».
    palabras = normalizar_texto(busqueda, replace(config.normalizacion, abreviaturas=False)).split()
    if not palabras:
        return None
    de_cada_palabra = []
    for palabra in palabras:
        formas = {palabra}
        if config.normalizacion.abreviaturas:
            # Las palabras completas van siempre en minúsculas y sin acentos.
            formas |= {normalizar_texto(palabra, config.normalizacion), normalizar_texto(palabra)}
        de_cada_palabra.append(np.any([contiene(forma) for forma in formas], axis=0))
    admitidas: np.ndarray = np.all(de_cada_palabra, axis=0)
    if config.normalizacion.abreviaturas:
        # Y todo junto: «No.» sólo es «número» con su cifra detrás.
        completas = normalizar_texto(busqueda, config.normalizacion).split()
        admitidas |= np.all([contiene(palabra) for palabra in completas], axis=0)
    return admitidas


def _mas_parecidas(
    filas: np.ndarray,
    parecido: np.ndarray,
    clave_a: str | None,
    claves_b: Sequence[str] | None,
    limite: int,
    comparados: np.ndarray | None = None,
) -> tuple[list[tuple[int, int]], bool]:
    """Las primeras ``limite`` filas de B: por parecido, las del mismo dato exacto, las
    comparadas con más datos y las primeras del archivo."""
    otro_dato = np.zeros(len(filas), dtype=bool)
    if clave_a and claves_b is not None:
        otro_dato = np.fromiter(
            (claves_b[fila] != clave_a for fila in filas.tolist()), bool, len(filas)
        )
    menos = np.zeros(len(filas), dtype=np.int16) if comparados is None else -comparados
    orden = np.lexsort((filas, menos, otro_dato, -parecido))[:limite]
    return [(int(filas[i]), int(parecido[i])) for i in orden], len(filas) > limite


def buscar_candidatos_varios(
    valores_a: Sequence[str | None],
    preparado: VariosB,
    pesos: Sequence[int],
    config: ConfiguracionCruce,
    *,
    clave_a: str | None = None,
    claves_b: Sequence[str] | None = None,
    busqueda: str | None = None,
    limite: int,
) -> tuple[list[tuple[int, int]], bool]:
    """Como ``buscar_candidatos`` con varios datos: por el total, y la búsqueda encuentra
    cada palabra en cualquiera de ellos."""
    # Una fila sin principal no puede ser pareja de nadie.
    principal = preparado.codigos[:, 0]
    con_texto = np.array([bool(texto) for texto in preparado.lados[0].textos], dtype=bool)
    admitidas = con_texto[principal] if len(con_texto) else np.zeros(0, dtype=bool)
    if busqueda is not None:
        textos = [pl.Series(lado.textos, dtype=pl.String) for lado in preparado.lados]

        def contiene(palabra: str) -> np.ndarray:
            en_cada_dato = [
                textos[dato].str.contains(palabra, literal=True).to_numpy()[codigos]
                for dato, codigos in enumerate(preparado.codigos.T)
            ]
            return np.any(en_cada_dato, axis=0)

        encontradas = _filas_que_contienen(busqueda, config, contiene)
        if encontradas is None:
            return [], False
        admitidas = admitidas & encontradas
    elif not normalizar_texto(valores_a[0], config.normalizacion):
        return [], False
    if not admitidas.any():
        return [], False

    fila_a = [pl.Series([valor], dtype=pl.String) for valor in valores_a]
    parecidos = next(parecidos_con_todo_b(fila_a, preparado, pesos, config))
    filas = np.flatnonzero(admitidas)
    return _mas_parecidas(
        filas,
        parecidos.total[filas].astype(np.int16),
        clave_a,
        claves_b,
        limite,
        parecidos.comparados[filas].astype(np.int16),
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
        textos = pl.Series(opciones, dtype=pl.String)
        encontradas = _filas_que_contienen(
            busqueda,
            config,
            lambda palabra: textos.str.contains(palabra, literal=True).to_numpy(),
        )
        if encontradas is None:
            return [], False
        admitidas = encontradas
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
    return _mas_parecidas(filas, de_cada_fila, clave_a, claves_b, limite)

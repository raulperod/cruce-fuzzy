"""Cruce por varios datos a la vez, cada uno con su importancia.

El parecido de una pareja es la media, con pesos, de los datos que tienen las dos filas.
Comparar todos los datos de todas las parejas tarda unas cinco veces lo que el principal
solo, así que primero se compara el principal con un corte: el parecido con el que la
pareja aún llegaría al umbral si todo lo demás diera 100. El corte es una cota y no una
preselección aproximada: el resultado es el de comparar todo con todo (lo comprueba
``tests/test_cruce_varios.py``).

Con un solo dato por lado no se usa este módulo, sino ``cruce_fuzzy.ejecutar_cruce``.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
import polars as pl
from rapidfuzz import process

from config import ajustes
from errores import ColumnaSinDatos, ConfiguracionInvalida
from servicios.cruce_fuzzy import (
    ALGORITMOS,
    EXACTA_EN_LOS_DOS,
    CallbackProgreso,
    ConfiguracionCruce,
    EstadisticasCruce,
    LadoPreparado,
    ResultadoCruce,
    anotar_cruzadas,
    codigos_comunes,
    construir_tabla,
    hilos_segun_celdas,
    posiciones_vacias,
    preparar_lado,
    resolver_filas,
    todos_los_nucleos,
)
from servicios.normalizacion import a_texto, clave_exacta, sin_dato

Importancia = Literal["baja", "media", "alta"]
PESO_PRINCIPAL = 4
PESOS: dict[Importancia, int] = {"alta": 3, "media": 2, "baja": 1}

# Lo que cuesta completar una pareja, en comparaciones de la matriz. Sólo para prever.
_COMPARACIONES_POR_PAREJA = 130
# Y por dato, cuando pasan tantas que se combinan las matrices enteras.
_COMPARACIONES_EN_MATRICES = 2
_MUESTRA = 200
# Comparar una pareja suelta cuesta lo que varias celdas de una matriz.
_CELDAS_POR_PAREJA = 30
# La parte de un bloque que tiene que pasar el corte para combinar sus matrices enteras.
_PARTE_EN_MATRICES = 0.05

Parejas = tuple[np.ndarray, np.ndarray, np.ndarray]  # unidad de A, de B, parecido principal


def columna_repetida(comparadas: Sequence[str], exacta: str | None) -> str | None:
    """La primera columna elegida dos veces en un archivo, que contaría doble. Que la
    exacta sea la principal se dice aparte, con su propio mensaje."""
    usadas = [*comparadas, *([exacta] if exacta and exacta != comparadas[0] else [])]
    return next((c for i, c in enumerate(usadas) if c in usadas[:i]), None)


def unir_textos(columnas: Sequence[pl.Series], *, principal: bool) -> pl.Series:
    """Las columnas de un dato como un solo texto por fila, las que tengan algo.

    «S/D» y los demás rellenos cuentan como vacíos: dos iguales no son un parecido. Un
    principal de una sola columna sale sin tocar, para que el cruce sea el de siempre.
    """
    if principal and len(columnas) == 1:
        return columnas[0]
    partes = [
        pl.select(pl.when(~sin_dato(columna)).then(a_texto(columna))).to_series()
        for columna in columnas
    ]
    return pl.select(pl.concat_str(partes, separator=" ", ignore_nulls=True)).to_series()


@dataclass
class Parecidos:
    """El parecido de unas parejas: el total y el de cada dato (cero si faltó)."""

    total: np.ndarray
    por_dato: list[np.ndarray]
    presentes: list[np.ndarray]
    comparados: np.ndarray

    def de(self, pareja: int) -> list[int | None]:
        """El de cada dato de una pareja; nulo el que faltó."""
        return [
            int(valores[pareja]) if hay[pareja] else None
            for valores, hay in zip(self.por_dato, self.presentes, strict=True)
        ]


@dataclass
class _Unidades:
    """Las filas distintas de un lado: mismo dato exacto y mismos textos limpios. Van por
    dato exacto y, dentro de él, por la primera fila en que aparecen: así un empate lo
    gana la primera fila. Las filas sin principal no entran."""

    por_fila: np.ndarray  # unidad de cada fila; ``total`` si no entra
    codigos: np.ndarray  # por unidad y dato, el texto limpio
    datos: np.ndarray  # código del dato exacto, ascendente

    @property
    def total(self) -> int:
        return len(self.datos)


def _armar_unidades(
    lados: Sequence[LadoPreparado], exacto: np.ndarray, admitidas: np.ndarray
) -> _Unidades:
    con_principal = np.array([bool(texto) for texto in lados[0].textos], dtype=bool)
    if len(con_principal):
        admitidas = admitidas & con_principal[lados[0].id_norm_por_fila]
    filas = np.flatnonzero(admitidas)

    combinacion = exacto[filas]
    primera = inversa = np.empty(0, dtype=np.int64)
    for lado in lados:
        # Se renumera en cada paso: el producto de todos los tamaños no cabría en 64 bits.
        clave = combinacion * max(len(lado.textos), 1) + lado.id_norm_por_fila[filas]
        _, primera, inversa = np.unique(clave, return_index=True, return_inverse=True)
        combinacion = inversa.reshape(-1)

    orden = np.lexsort((primera, exacto[filas][primera]))
    posicion = np.empty(len(orden), dtype=np.int64)
    posicion[orden] = np.arange(len(orden))
    por_fila = np.full(len(exacto), len(orden), dtype=np.int64)
    por_fila[filas] = posicion[combinacion]
    representantes = filas[primera[orden]]
    return _Unidades(
        por_fila=por_fila,
        codigos=np.stack([lado.id_norm_por_fila[representantes] for lado in lados], axis=1),
        datos=exacto[representantes],
    )


def _distintos(codigos: np.ndarray, total: int) -> tuple[np.ndarray, np.ndarray]:
    """Los que salen, sin repetir, y en qué posición queda cada uno. Sin ordenar las
    parejas, que son millones."""
    salen = np.zeros(total, dtype=bool)
    salen[codigos] = True
    return np.flatnonzero(salen), np.cumsum(salen) - 1


class _Comparador:
    """Los textos limpios de los dos lados y cómo se puntúa una pareja."""

    def __init__(
        self,
        lados_a: Sequence[LadoPreparado],
        lados_b: Sequence[LadoPreparado],
        pesos: Sequence[int],
        config: ConfiguracionCruce,
        hilos_por_bloque: Callable[[], int] = todos_los_nucleos,
    ) -> None:
        self.textos_a = [lado.textos for lado in lados_a]
        self.textos_b = [lado.textos for lado in lados_b]
        self.pesos = list(pesos)
        self.config = config
        self.hilos = hilos_por_bloque
        self.escala = ALGORITMOS[config.algoritmo]
        self.con_texto_a = [np.array([bool(t) for t in x], dtype=bool) for x in self.textos_a]
        self.con_texto_b = [np.array([bool(t) for t in x], dtype=bool) for x in self.textos_b]
        self._tablas: dict[int, np.ndarray] = {}
        # El parecido del principal con el que aún se llega si todo lo demás diera 100.
        # Que falte un dato sólo lo sube, así que tampoco se pierden esas parejas.
        suma, principal = sum(self.pesos), self.pesos[0]
        falta = config.umbral * suma - 100 * (suma - principal)
        self.corte = max(0, -(-falta // principal))

    def parecido(self, dato: int, a: np.ndarray, b: np.ndarray) -> np.ndarray:
        """El de cada pareja de textos (por su posición) de un dato, de 0 a 100."""
        textos_a, textos_b = self.textos_a[dato], self.textos_b[dato]
        if len(a) == 0:
            return np.zeros(0, dtype=np.uint8)
        if len(textos_a) * len(textos_b) <= ajustes.max_celdas_tabla_dato:
            if dato not in self._tablas:
                self._tablas[dato] = process.cdist(
                    textos_a,
                    textos_b,
                    scorer=self.escala,
                    workers=hilos_segun_celdas(len(textos_a), len(textos_b), self.hilos),
                    dtype=np.uint8,
                )
            return self._tablas[dato][a, b]
        # Con un umbral bajo pasan casi todas las de un bloque, y la matriz de los textos
        # que salen en él cuesta decenas de veces menos.
        suyos_a, posicion_a = _distintos(a, len(textos_a))
        suyos_b, posicion_b = _distintos(b, len(textos_b))
        if len(suyos_a) * len(suyos_b) <= len(a) * _CELDAS_POR_PAREJA:
            matriz = process.cdist(
                [textos_a[i] for i in suyos_a.tolist()],
                [textos_b[i] for i in suyos_b.tolist()],
                scorer=self.escala,
                workers=hilos_segun_celdas(len(suyos_a), len(suyos_b), self.hilos),
                dtype=np.uint8,
            )
            return matriz[posicion_a[a], posicion_b[b]]
        distintas, inversa = np.unique(a * len(textos_b) + b, return_inverse=True)
        return self._una_a_una(dato, distintas // len(textos_b), distintas % len(textos_b))[
            inversa.reshape(-1)
        ]

    def _una_a_una(
        self, dato: int, a: np.ndarray, b: np.ndarray, corte: int | None = None
    ) -> np.ndarray:
        textos_a, textos_b = self.textos_a[dato], self.textos_b[dato]
        return process.cpdist(
            [textos_a[i] for i in a.tolist()],
            [textos_b[i] for i in b.tolist()],
            scorer=self.escala,
            score_cutoff=corte,
            workers=hilos_segun_celdas(len(a), 1, self.hilos),
            dtype=np.uint8,
        )

    def matriz(self, dato: int, a: np.ndarray, b: np.ndarray, textos_b: list[str]) -> np.ndarray:
        """El de todos los textos ``a`` con todos los ``b`` de un dato (``textos_b``, ya
        escritos: son los mismos en cada tramo)."""
        if dato in self._tablas:
            return self._tablas[dato][np.ix_(a, b)]
        return process.cdist(
            [self.textos_a[dato][i] for i in a.tolist()],
            textos_b,
            scorer=self.escala,
            workers=hilos_segun_celdas(len(a), len(b), self.hilos),
            dtype=np.uint8,
        )

    def presentes(self, dato: int, a: np.ndarray, b: np.ndarray) -> np.ndarray:
        return self.con_texto_a[dato][a] & self.con_texto_b[dato][b]

    def alcanzan_solas(self, a: np.ndarray, b: np.ndarray) -> np.ndarray:
        """Si el principal llega al umbral sin redondear: un 84,6 no llega a 85."""
        if len(a) == 0:
            return np.zeros(0, dtype=bool)
        return self._una_a_una(0, a, b, self.config.umbral) >= self.config.umbral

    def completar(
        self, codigos_a: np.ndarray, codigos_b: np.ndarray, principal: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """De unas parejas con su principal ya comparado, cuáles llegan al umbral (sus
        posiciones), su total y cuántos datos se compararon."""
        umbral, pesos = self.config.umbral, self.pesos
        vivas = np.arange(len(principal))
        suma = principal.astype(np.int32) * pesos[0]
        peso = np.full(len(principal), pesos[0], dtype=np.int32)
        cuantos = np.ones(len(principal), dtype=np.int32)
        presentes = {}
        for dato in range(1, len(pesos)):
            presentes[dato] = self.presentes(dato, codigos_a[:, dato], codigos_b[:, dato])
            peso += presentes[dato] * pesos[dato]
            cuantos += presentes[dato]
        pendiente = peso - pesos[0]

        for dato in [0, *sorted(presentes, key=lambda dato: -pesos[dato])]:
            if dato:
                con = np.flatnonzero(presentes[dato][vivas])
                cuales = vivas[con]
                puntos = self.parecido(dato, codigos_a[cuales, dato], codigos_b[cuales, dato])
                suma[con] += puntos.astype(np.int32) * pesos[dato]
                pendiente[con] -= pesos[dato]
            siguen = suma + 100 * pendiente >= umbral * peso
            vivas, suma, peso = vivas[siguen], suma[siguen], peso[siguen]
            pendiente, cuantos = pendiente[siguen], cuantos[siguen]

        total = suma // peso
        justas = np.flatnonzero((cuantos == 1) & (total == umbral))
        fuera = justas[
            ~self.alcanzan_solas(codigos_a[vivas[justas], 0], codigos_b[vivas[justas], 0])
        ]
        quedan = np.ones(len(vivas), dtype=bool)
        quedan[fuera] = False
        return vivas[quedan], total[quedan], cuantos[quedan]

    def puntuar(self, codigos_a: np.ndarray, codigos_b: np.ndarray) -> Parecidos:
        """El total y el parecido de cada dato de unas parejas, lleguen o no al umbral.
        Sin el principal el total es 0, pero lo demás se compara: es lo que se mira al
        rescatar a mano una fila sin nombre."""
        umbral, cuantas = self.config.umbral, len(codigos_a)
        con_principal = self.presentes(0, codigos_a[:, 0], codigos_b[:, 0])
        por_dato, presentes = [], []
        suma, peso, comparados = (np.zeros(cuantas, dtype=np.int64) for _ in range(3))
        for dato, suyo in enumerate(self.pesos):
            a, b = codigos_a[:, dato], codigos_b[:, dato]
            hay = self.presentes(dato, a, b)
            puntos = np.zeros(cuantas, dtype=np.uint8)
            puntos[hay] = self.parecido(dato, a[hay], b[hay])
            por_dato.append(puntos)
            presentes.append(hay)
            suma += puntos.astype(np.int64) * suyo
            peso += hay * suyo
            comparados += hay
        total = np.where(con_principal, suma // np.maximum(peso, 1), 0)
        justas = np.flatnonzero(con_principal & (comparados == 1) & (total == umbral))
        no_llegan = justas[~self.alcanzan_solas(codigos_a[justas, 0], codigos_b[justas, 0])]
        total[no_llegan] = por_dato[0][no_llegan] = max(umbral - 1, 0)
        return Parecidos(
            total=total.astype(np.uint8),
            por_dato=por_dato,
            presentes=presentes,
            comparados=comparados.astype(np.uint8),
        )


def _preparar(datos: Sequence[pl.Series], config: ConfiguracionCruce) -> list[LadoPreparado]:
    return [preparar_lado(serie, config.normalizacion) for serie in datos]


def _codigos(lados: Sequence[LadoPreparado]) -> np.ndarray:
    return np.stack([lado.id_norm_por_fila for lado in lados], axis=1)


def puntuar_parejas_varios(
    datos_a: Sequence[pl.Series],
    datos_b: Sequence[pl.Series],
    pesos: Sequence[int],
    config: ConfiguracionCruce,
) -> Parecidos:
    """El parecido de cada fila de A con la de B que está en su misma posición."""
    lados_a, lados_b = _preparar(datos_a, config), _preparar(datos_b, config)
    comparador = _Comparador(lados_a, lados_b, pesos, config)
    return comparador.puntuar(_codigos(lados_a), _codigos(lados_b))


# ---------------------------------------------------------------------------
# Las parejas que pasan el corte
# ---------------------------------------------------------------------------


@dataclass
class _Tramos:
    """Por cada dato exacto en común, qué unidades de A y de B lo tienen."""

    inicio_a: np.ndarray
    cuantas_a: np.ndarray
    inicio_b: np.ndarray
    cuantas_b: np.ndarray

    @property
    def celdas(self) -> np.ndarray:
        return self.cuantas_a * self.cuantas_b

    def solo(self, cuales: np.ndarray) -> _Tramos:
        return _Tramos(
            self.inicio_a[cuales],
            self.cuantas_a[cuales],
            self.inicio_b[cuales],
            self.cuantas_b[cuales],
        )


def _tramos_comunes(datos_a: np.ndarray, datos_b: np.ndarray) -> _Tramos:
    comunes = np.intersect1d(datos_a, datos_b)
    inicio_a = np.searchsorted(datos_a, comunes, side="left")
    inicio_b = np.searchsorted(datos_b, comunes, side="left")
    return _Tramos(
        inicio_a=inicio_a,
        cuantas_a=np.searchsorted(datos_a, comunes, side="right") - inicio_a,
        inicio_b=inicio_b,
        cuantas_b=np.searchsorted(datos_b, comunes, side="right") - inicio_b,
    )


def _expandir(tramos: _Tramos) -> Iterator[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """Todas las parejas (tramo, posición de A, posición de B), por tandas. Se parte por
    pareja y no por tramo: un solo nombre repetido puede dar miles de millones."""
    acumuladas = np.cumsum(tramos.celdas)
    total = int(acumuladas[-1]) if len(acumuladas) else 0
    for desde in range(0, total, ajustes.max_parejas_por_tanda):
        posicion = np.arange(desde, min(desde + ajustes.max_parejas_por_tanda, total))
        tramo = np.searchsorted(acumuladas, posicion, side="right")
        dentro = posicion - (acumuladas - tramos.celdas)[tramo]
        cuantas_b = tramos.cuantas_b[tramo]
        yield (
            tramo,
            tramos.inicio_a[tramo] + dentro // cuantas_b,
            tramos.inicio_b[tramo] + dentro % cuantas_b,
        )


@dataclass
class _PorPrincipal:
    """Las unidades de un grupo juntadas por su principal."""

    principales: np.ndarray  # textos distintos
    unidades: np.ndarray  # las del grupo, seguidas las del mismo principal
    inicio: np.ndarray
    cuantas: np.ndarray


def _por_principal(lado: _Unidades, desde: int, cuantas: int) -> _PorPrincipal:
    codigos = lado.codigos[desde : desde + cuantas, 0]
    orden = np.argsort(codigos, kind="stable")
    principales, inicio, veces = np.unique(codigos[orden], return_index=True, return_counts=True)
    return _PorPrincipal(principales, desde + orden, inicio, veces)


def _filas_por_tanda(cuentas: np.ndarray) -> Iterator[tuple[int, int]]:
    """Tramos de filas seguidas que suman como mucho una tanda (o una sola fila)."""
    acumuladas = np.cumsum(cuentas)
    desde = 0
    while desde < len(cuentas):
        antes = int(acumuladas[desde - 1]) if desde else 0
        tope = antes + ajustes.max_parejas_por_tanda
        hasta = max(int(np.searchsorted(acumuladas, tope, side="right")), desde + 1)
        yield desde, hasta
        desde = hasta


def _mejor_por_matrices(
    comparador: _Comparador,
    lado_a: _Unidades,
    lado_b: _Unidades,
    unidades_a: np.ndarray,
    b: slice,
    principales: tuple[np.ndarray, np.ndarray, np.ndarray],
) -> Iterator[Parejas]:
    """La mejor pareja de cada unidad de A con un tramo de B, comparándolo todo.

    Con un umbral bajo pasan casi todas las parejas, y completarlas una a una tarda decenas
    de veces más que combinar las matrices de cada dato. ``principales`` es la matriz del
    principal, ya hecha, con la fila de cada unidad de A y la columna de cada una de B.
    """
    umbral, pesos = comparador.config.umbral, comparador.pesos
    codigos_b = lado_b.codigos[b]
    distintos_b = [np.unique(suyos, return_inverse=True) for suyos in codigos_b.T[1:]]
    textos_b = [
        [comparador.textos_b[dato][i] for i in cuales.tolist()]
        for dato, (cuales, _) in enumerate(distintos_b, start=1)
    ]
    columnas = [principales[2], *(columna.reshape(-1) for _, columna in distintos_b)]
    con_b = [comparador.con_texto_b[dato][suyos] for dato, suyos in enumerate(codigos_b.T)]
    juntas = max(ajustes.max_celdas_tabla_dato // len(codigos_b), 1)
    por_tanda = max(ajustes.max_parejas_por_tanda // len(codigos_b), 1)

    for desde in range(0, len(unidades_a), juntas):
        tramo = unidades_a[desde : desde + juntas]
        codigos_a = lado_a.codigos[tramo]
        matrices = [(principales[0], principales[1][desde : desde + juntas])]
        for dato, (cuales, _) in enumerate(distintos_b, start=1):
            distintos_a, fila = np.unique(codigos_a[:, dato], return_inverse=True)
            matriz = comparador.matriz(dato, distintos_a, cuales, textos_b[dato - 1])
            matrices.append((matriz, fila.reshape(-1)))
        for inicio in range(0, len(tramo), por_tanda):
            suyas = slice(inicio, inicio + por_tanda)
            forma = (len(tramo[suyas]), len(codigos_b))
            suma, peso = np.zeros(forma, dtype=np.int16), np.zeros(forma, dtype=np.int16)
            cuantos = np.zeros(forma, dtype=np.int16)
            for dato, (matriz, fila) in enumerate(matrices):
                puntos = matriz[fila[suyas]][:, columnas[dato]]
                if dato == 0:
                    principal = puntos
                con_a = comparador.con_texto_a[dato][codigos_a[suyas, dato]]
                hay = con_a[:, None] & con_b[dato]
                suma += np.where(hay, puntos, 0) * np.int16(pesos[dato])
                peso += hay * np.int16(pesos[dato])
                cuantos += hay
            # Con decimales es mucho más rápido, y exacto: son números de hasta 1 300.
            total = (suma.astype(np.float32) / peso).astype(np.int16)
            orden = total * np.int16(8) + cuantos
            orden[total < umbral] = -1
            x, y = np.nonzero((cuantos == 1) & (total == umbral))
            no_llegan = ~comparador.alcanzan_solas(codigos_a[suyas][x, 0], codigos_b[y, 0])
            orden[x[no_llegan], y[no_llegan]] = -1
            # ``argmax`` da la primera, que es la que gana los empates.
            mejor = orden.argmax(axis=1)
            filas = np.flatnonzero(orden[np.arange(len(mejor)), mejor] >= 0)
            yield tramo[suyas][filas], b.start + mejor[filas], principal[filas, mejor[filas]]


def _de_un_grupo(
    comparador: _Comparador, lado_a: _Unidades, lado_b: _Unidades, tramo: tuple[int, int, int, int]
) -> Iterator[tuple[Parejas, int]]:
    """Las parejas de un grupo grande, con la matriz de sus principales distintos. Con
    cada tanda, cuántas unidades de A se terminaron con ella."""
    config = comparador.config
    grupo_a = _por_principal(lado_a, tramo[0], tramo[1])
    grupo_b = _por_principal(lado_b, tramo[2], tramo[3])
    textos_b = [comparador.textos_b[0][i] for i in grupo_b.principales.tolist()]
    for inicio in range(0, len(grupo_a.principales), config.tamano_bloque):
        fin = min(inicio + config.tamano_bloque, len(grupo_a.principales))
        matriz = process.cdist(
            [comparador.textos_a[0][i] for i in grupo_a.principales[inicio:fin].tolist()],
            textos_b,
            scorer=comparador.escala,
            # Uno menos: rapidfuzz corta antes de redondear, y un 77,8 cuenta como 78.
            score_cutoff=max(comparador.corte - 1, 0),
            workers=hilos_segun_celdas(fin - inicio, len(textos_b), comparador.hilos),
            dtype=np.uint8,
        )
        pasan = matriz >= comparador.corte
        nada = np.empty(0, dtype=np.int64)
        veces_a = grupo_a.cuantas[inicio:fin]
        cuantas = float((pasan @ grupo_b.cuantas.astype(np.float32)) @ veces_a)
        if cuantas > _PARTE_EN_MATRICES * int(veces_a.sum()) * tramo[3]:
            ultima = inicio + len(veces_a) - 1
            suyas = slice(int(grupo_a.inicio[inicio]), int(grupo_a.inicio[ultima] + veces_a[-1]))
            # Las unidades de B van seguidas desde ``tramo[2]``; las del grupo, por principal.
            columna_b = np.empty(tramo[3], dtype=np.int64)
            columna_b[grupo_b.unidades - tramo[2]] = np.repeat(
                np.arange(len(grupo_b.cuantas)), grupo_b.cuantas
            )
            for parejas_mejores in _mejor_por_matrices(
                comparador,
                lado_a,
                lado_b,
                grupo_a.unidades[suyas],
                slice(tramo[2], tramo[2] + tramo[3]),
                (matriz, np.repeat(np.arange(len(veces_a)), veces_a), columna_b),
            ):
                yield parejas_mejores, 0
            yield (nada, nada, nada), int(veces_a.sum())
            continue
        for desde, hasta in _filas_por_tanda(np.count_nonzero(pasan, axis=1)):
            fila, columna = np.nonzero(pasan[desde:hasta])
            fila += desde
            puntos = matriz[fila, columna]
            fila += inicio
            parejas = _Tramos(
                grupo_a.inicio[fila],
                grupo_a.cuantas[fila],
                grupo_b.inicio[columna],
                grupo_b.cuantas[columna],
            )
            for cual, x, y in _expandir(parejas):
                yield (grupo_a.unidades[x], grupo_b.unidades[y], puntos[cual]), 0
        yield (nada, nada, nada), int(veces_a.sum())


def _de_grupos_pequenos(
    comparador: _Comparador, lado_a: _Unidades, lado_b: _Unidades, tramos: _Tramos
) -> Iterator[tuple[Parejas, int]]:
    """Las de todos los grupos pequeños juntos: con un folio hay un grupo por fila, y una
    llamada a rapidfuzz por cada uno sería lo que más tarda."""
    contadas = 0
    acumuladas = np.cumsum(tramos.cuantas_a)
    for tramo, x, y in _expandir(tramos):
        puntos = comparador.parecido(0, lado_a.codigos[x, 0], lado_b.codigos[y, 0])
        pasan = puntos >= comparador.corte
        # Los grupos anteriores al último de la tanda ya se terminaron.
        hechas = int(acumuladas[tramo[-1]] - tramos.cuantas_a[tramo[-1]])
        yield (x[pasan], y[pasan], puntos[pasan]), hechas - contadas
        contadas = hechas
    nada = np.empty(0, dtype=np.int64)
    yield (nada, nada, nada), int(tramos.cuantas_a.sum()) - contadas


def _mejores(
    comparador: _Comparador,
    lado_a: _Unidades,
    lado_b: _Unidades,
    avisar: Callable[[int, int], None],
) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    """Para cada unidad de A, su total, la unidad de B (o -1), los datos comparados y,
    aparte, las comparaciones hechas. Los tres primeros llevan un hueco más al final: el
    de las filas que no entran."""
    # Total, datos comparados y la primera de B, en un solo entero: el mayor gana.
    clave = np.full(lado_a.total + 1, -1, dtype=np.int64)
    tramos = _tramos_comunes(lado_a.datos, lado_b.datos)
    grandes = tramos.celdas >= ajustes.celdas_minimas_matriz
    comparaciones = int(tramos.celdas.sum())
    total, hechas = int(tramos.cuantas_a.sum()), 0

    def parejas() -> Iterator[tuple[Parejas, int]]:
        if not grandes.all():
            yield from _de_grupos_pequenos(comparador, lado_a, lado_b, tramos.solo(~grandes))
        suyos = tramos.solo(grandes)
        for tramo in zip(
            suyos.inicio_a.tolist(),
            suyos.cuantas_a.tolist(),
            suyos.inicio_b.tolist(),
            suyos.cuantas_b.tolist(),
            strict=True,
        ):
            yield from _de_un_grupo(comparador, lado_a, lado_b, tramo)

    for (x, y, puntos), terminadas in parejas():
        if len(x):
            llegan, totales, cuantos = comparador.completar(
                lado_a.codigos[x], lado_b.codigos[y], puntos
            )
            comparaciones += len(x)
            suyas = (totales.astype(np.int64) * 8 + cuantos) * lado_b.total
            np.maximum.at(clave, x[llegan], suyas + (lado_b.total - 1 - y[llegan]))
        hechas += terminadas
        avisar(hechas, max(total, 1))
    if total == 0:
        avisar(0, 1)

    hay = clave >= 0
    divisor = max(lado_b.total, 1)
    unidad_b = np.where(hay, divisor - 1 - clave % divisor, -1)
    resto = np.where(hay, clave // divisor, 0)
    return resto // 8, unidad_b, resto % 8, comparaciones


# ---------------------------------------------------------------------------
# Entrada principal
# ---------------------------------------------------------------------------


@dataclass
class _Preparado:
    lados_a: list[LadoPreparado]
    lados_b: list[LadoPreparado]
    unidades_a: _Unidades
    unidades_b: _Unidades
    sin_exacta_a: int = 0
    sin_exacta_b: int = 0
    # Los datos exactos que están en los dos archivos, tengan o no principal sus filas.
    exactos_comunes: int = 0


def _preparar_todo(
    datos_a: Sequence[pl.Series],
    datos_b: Sequence[pl.Series],
    config: ConfiguracionCruce,
    exacta_a: pl.Series | None,
    exacta_b: pl.Series | None,
) -> _Preparado:
    lados_a, lados_b = _preparar(datos_a, config), _preparar(datos_b, config)
    filas_a, filas_b = len(datos_a[0]), len(datos_b[0])
    codigo_a, codigo_b = np.zeros(filas_a, dtype=np.int64), np.zeros(filas_b, dtype=np.int64)
    con_a, con_b = np.ones(filas_a, dtype=bool), np.ones(filas_b, dtype=bool)
    comunes = 0
    if exacta_a is not None and exacta_b is not None:
        claves_a, claves_b = clave_exacta(exacta_a), clave_exacta(exacta_b)
        con_a, con_b = (claves_a != "").to_numpy(), (claves_b != "").to_numpy()
        codigo_a, codigo_b = codigos_comunes(claves_a, claves_b)
        comunes = len(np.intersect1d(codigo_a[con_a], codigo_b[con_b]))
    return _Preparado(
        lados_a=lados_a,
        lados_b=lados_b,
        unidades_a=_armar_unidades(lados_a, codigo_a, con_a),
        unidades_b=_armar_unidades(lados_b, codigo_b, con_b),
        sin_exacta_a=int(np.count_nonzero(~con_a)),
        sin_exacta_b=int(np.count_nonzero(~con_b)),
        exactos_comunes=comunes,
    )


def ejecutar_cruce_varios(
    datos_a: Sequence[pl.Series],
    datos_b: Sequence[pl.Series],
    pesos: Sequence[int],
    config: ConfiguracionCruce | None = None,
    progreso: CallbackProgreso | None = None,
    *,
    exacta_a: pl.Series | None = None,
    exacta_b: pl.Series | None = None,
    hilos_por_bloque: Callable[[], int] = todos_los_nucleos,
) -> ResultadoCruce:
    """Como ``ejecutar_cruce``, con una serie por dato y lado, el principal primero.

    La tabla lleva además ``parecido_0``… (nulo si faltó o no hay pareja) y
    ``comparados``, cuántos datos tenían las dos filas.
    """
    config = config or ConfiguracionCruce()
    config.validar()
    inicio_total = time.perf_counter()

    def avisar(fase: str, hechas: int, total: int) -> None:
        if progreso is not None:
            progreso(fase, hechas, total)

    if (exacta_a is None) != (exacta_b is None):
        raise ConfiguracionInvalida(EXACTA_EN_LOS_DOS)
    filas = len(datos_a[0])
    if filas == 0:
        raise ColumnaSinDatos("La columna seleccionada del Archivo A no tiene ninguna fila.")

    marca = time.perf_counter()
    avisar("preparando", 0, filas)
    listo = _preparar_todo(datos_a, datos_b, config, exacta_a, exacta_b)
    principal_a, principal_b = listo.lados_a[0], listo.lados_b[0]
    estadisticas = EstadisticasCruce(
        filas_a=filas,
        filas_b=len(datos_b[0]),
        unicos_a=principal_a.unicos_crudos,
        unicos_b=principal_b.unicos_crudos,
        unicos_normalizados_a=len(principal_a.textos),
        unicos_normalizados_b=len(principal_b.textos),
        vacios_a=_filas_vacias(principal_a),
        vacios_b=_filas_vacias(principal_b),
        sin_exacta_a=listo.sin_exacta_a,
        sin_exacta_b=listo.sin_exacta_b,
        segundos_preparacion=time.perf_counter() - marca,
    )

    marca = time.perf_counter()
    unidades_a, unidades_b = listo.unidades_a, listo.unidades_b
    comparador = _Comparador(listo.lados_a, listo.lados_b, pesos, config, hilos_por_bloque)
    total, unidad_b, cuantos, estadisticas.comparaciones = _mejores(
        comparador,
        unidades_a,
        unidades_b,
        lambda hechas, todas: avisar("comparando", hechas, todas),
    )
    estadisticas.segundos_comparacion = time.perf_counter() - marca

    marca = time.perf_counter()
    avisar("resolviendo", 0, filas)
    de_fila = unidades_a.por_fila
    indice_b, cruzado, puntuacion, desplazadas = resolver_filas(
        total[de_fila].astype(np.uint8),
        unidad_b[de_fila],
        unidades_b.por_fila,
        unidades_b.total + 1,
        config,
        orden=(total * 8 + cuantos)[de_fila],
    )
    anotar_cruzadas(estadisticas, cruzado, desplazadas)
    tabla = construir_tabla(principal_b.crudos, indice_b, puntuacion, cruzado)
    cruzadas = np.flatnonzero(cruzado)
    parecidos = comparador.puntuar(
        _codigos(listo.lados_a)[cruzadas], _codigos(listo.lados_b)[indice_b[cruzadas]]
    )
    tabla = tabla.with_columns(columnas_parecidos(filas, cruzadas, parecidos))
    estadisticas.segundos_resolucion = time.perf_counter() - marca
    estadisticas.segundos_total = time.perf_counter() - inicio_total
    avisar("resolviendo", filas, filas)

    return ResultadoCruce(
        tabla=tabla, estadisticas=estadisticas, config=config, desplazadas=desplazadas
    )


def columnas_parecidos(total: int, filas: np.ndarray, parecidos: Parecidos) -> list[pl.Series]:
    """``parecido_0``… y ``comparados`` de una tabla de ``total`` filas, con los de
    ``filas`` y nulo en las demás."""

    def repartir(nombre: str, valores: np.ndarray, hay: np.ndarray) -> pl.Series:
        con_valor = np.zeros(total, dtype=bool)
        con_valor[filas] = hay
        todos = np.zeros(total, dtype=np.uint8)
        todos[filas] = valores
        return pl.select(
            pl.when(pl.Series(con_valor)).then(pl.Series(todos)).alias(nombre)
        ).to_series()

    return [
        *(
            repartir(f"parecido_{dato}", valores, hay)
            for dato, (valores, hay) in enumerate(
                zip(parecidos.por_dato, parecidos.presentes, strict=True)
            )
        ),
        repartir("comparados", parecidos.comparados, np.ones(len(filas), dtype=bool)),
    ]


# ---------------------------------------------------------------------------
# Una fila de A contra todo B
# ---------------------------------------------------------------------------


@dataclass
class VariosB:
    """El lado B listo para buscarle pareja a una fila de A."""

    lados: list[LadoPreparado]
    codigos: np.ndarray  # por fila y dato, el texto limpio
    textos_b: list[str | None]  # el principal, para mostrarlo


def preparar_varios_b(datos_b: Sequence[pl.Series], config: ConfiguracionCruce) -> VariosB:
    lados = _preparar(datos_b, config)
    return VariosB(lados, _codigos(lados), lados[0].crudos.to_list())


def parecidos_con_todo_b(
    datos_a: Sequence[pl.Series],
    preparado: VariosB,
    pesos: Sequence[int],
    config: ConfiguracionCruce,
) -> Iterator[Parecidos]:
    """Por cada fila de A, su parecido con todas las de B. Es para unas pocas: las de una
    página, o la que se revisa."""
    mas_textos = max((len(lado.textos) for lado in preparado.lados), default=0)
    # Tantas filas a la vez como quepan en una tabla: por encima se compararía pareja a
    # pareja, que es mucho más lento.
    juntas = max(ajustes.max_celdas_tabla_dato // max(mas_textos, 1), 1)
    for desde in range(0, len(datos_a[0]), juntas):
        lados_a = _preparar([dato.slice(desde, juntas) for dato in datos_a], config)
        comparador = _Comparador(lados_a, preparado.lados, pesos, config)
        for fila in _codigos(lados_a):
            repetida = np.broadcast_to(fila, preparado.codigos.shape)
            yield comparador.puntuar(repetida, preparado.codigos)


def mejores_candidatos_varios(
    datos_a: Sequence[pl.Series],
    preparado: VariosB,
    pesos: Sequence[int],
    config: ConfiguracionCruce,
) -> list[tuple[int, int] | None]:
    """Como ``mejores_candidatos``: para cada fila de A, la de B más parecida y su total."""
    salida: list[tuple[int, int] | None] = []
    for parecidos in parecidos_con_todo_b(datos_a, preparado, pesos, config):
        orden = np.where(
            parecidos.presentes[0],
            parecidos.total.astype(np.int32) * 8 + parecidos.comparados,
            -1,
        )
        mejor = int(orden.argmax()) if len(orden) else -1
        if mejor < 0 or orden[mejor] < 0:
            salida.append(None)
        else:
            salida.append((mejor, int(parecidos.total[mejor])))
    return salida


def _filas_vacias(lado: LadoPreparado) -> int:
    return int(np.count_nonzero(np.isin(lado.id_norm_por_fila, posiciones_vacias(lado.textos))))


def prever_varios(
    datos_a: Sequence[pl.Series],
    datos_b: Sequence[pl.Series],
    pesos: Sequence[int],
    config: ConfiguracionCruce,
    exacta_a: pl.Series | None = None,
    exacta_b: pl.Series | None = None,
) -> tuple[int, int]:
    """Lo que costará el cruce, en comparaciones de la matriz, y cuántos datos exactos hay
    en común (cero sin columna exacta).

    Cuántas parejas pasan el corte depende de los datos, así que se mira en una muestra:
    unos cuantos principales de A contra todos los de B.
    """
    listo = _preparar_todo(datos_a, datos_b, config, exacta_a, exacta_b)
    lado_a, lado_b = listo.unidades_a, listo.unidades_b
    tramos = _tramos_comunes(lado_a.datos, lado_b.datos)
    if len(tramos.celdas) == 0:
        return 0, listo.exactos_comunes

    comparador = _Comparador(listo.lados_a, listo.lados_b, pesos, config)
    # Las unidades de A y de B que comparten principal cuentan todas.
    cuales = np.unique(np.linspace(0, lado_a.total - 1, _MUESTRA).astype(np.int64))
    codigos_b, veces_b = np.unique(lado_b.codigos[:, 0], return_counts=True)
    matriz = process.cdist(
        [comparador.textos_a[0][i] for i in lado_a.codigos[cuales, 0].tolist()],
        [comparador.textos_b[0][i] for i in codigos_b.tolist()],
        scorer=comparador.escala,
        score_cutoff=max(comparador.corte - 1, 0),
        workers=-1,
        dtype=np.uint8,
    )
    pasan = float(((matriz >= comparador.corte) @ veces_b).sum()) / (len(cuales) * lado_b.total)

    grandes = tramos.celdas >= ajustes.celdas_minimas_matriz
    en_bloque, sueltas = int(tramos.celdas[grandes].sum()), int(tramos.celdas[~grandes].sum())
    completar = en_bloque * min(
        pasan * _COMPARACIONES_POR_PAREJA, _COMPARACIONES_EN_MATRICES * len(pesos)
    )
    completar += sueltas * _COMPARACIONES_POR_PAREJA
    return round(en_bloque + completar), listo.exactos_comunes

"""Encontrar filas duplicadas dentro de un mismo archivo.

Reutiliza la estrategia del cruce (``servicios/cruce_fuzzy.py``): se deduplica
antes de comparar y se compara con ``rapidfuzz.process.cdist`` por bloques.
La diferencia es que aquí el archivo se compara **consigo mismo**, así que sólo
se calcula la mitad superior de la matriz: cada pareja una vez y nunca un valor
contra sí mismo.

Reglas:

* Filas con el mismo valor tras la limpieza son el mismo único: duplicadas sin
  necesidad de compararse (parecido 100).
* Con una columna exacta, sólo se comparan filas con el mismo valor en ella
  (sin distinguir mayúsculas ni espacios de los extremos).
* Las parejas se **encadenan**: si A≈B y B≈C, A, B y C forman un grupo. Si en
  un grupo hay dos que no se parecen lo suficiente entre sí, el grupo se marca
  «revisar». Es preferible un grupo de más señalado que perder un duplicado.
* Los grupos se numeran por su primera fila en el archivo: los mismos datos
  dan siempre los mismos números.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import polars as pl
from rapidfuzz import process

from config import ajustes
from errores import ColumnaSinDatos, ConfiguracionInvalida
from servicios.cruce_fuzzy import (
    ALGORITMOS,
    CallbackProgreso,
    hilos_segun_celdas,
    preparar_lado,
    todos_los_nucleos,
)
from servicios.normalizacion import OpcionesNormalizacion, clave_exacta

registro = logging.getLogger("cruce_fuzzy.duplicados")


@dataclass(frozen=True)
class ConfiguracionDuplicados:
    """Parámetros de la búsqueda de duplicados."""

    umbral: int = field(default_factory=lambda: ajustes.umbral_duplicados_por_defecto)
    algoritmo: str = "token_sort_ratio"
    normalizacion: OpcionesNormalizacion = field(default_factory=OpcionesNormalizacion)
    tamano_bloque: int = field(default_factory=lambda: ajustes.tamano_bloque)
    max_filas_grupo: int = field(default_factory=lambda: ajustes.max_filas_grupo_duplicados)

    def validar(self) -> None:
        minimo = ajustes.umbral_minimo_duplicados
        if not minimo <= self.umbral <= 100:
            raise ConfiguracionInvalida(
                f"El umbral de similitud debe estar entre {minimo} y 100: por debajo, "
                "casi todas las filas se parecen entre sí."
            )
        if self.algoritmo not in ALGORITMOS:
            raise ConfiguracionInvalida(
                f"El algoritmo '{self.algoritmo}' no existe.",
                detalle="opciones: " + ", ".join(ALGORITMOS),
            )
        if self.tamano_bloque < 1:
            raise ConfiguracionInvalida("El tamaño de bloque debe ser al menos 1.")


@dataclass
class EstadisticasDuplicados:
    """Cifras de la búsqueda, para el resumen."""

    filas: int = 0
    grupos: int = 0
    filas_en_grupos: int = 0
    filas_sin_dato: int = 0
    grupos_revisar: int = 0
    grupos_grandes: int = 0
    mayor_grupo: int = 0
    unicos: int = 0
    comparaciones: int = 0
    segundos_total: float = 0.0

    def como_dict(self) -> dict[str, Any]:
        datos: dict[str, Any] = dict(self.__dict__)
        for clave, valor in datos.items():
            if isinstance(valor, float):
                datos[clave] = round(valor, 3)
        return datos


@dataclass
class ResultadoDuplicados:
    """Tabla ligera con el grupo de cada fila, sin las columnas del archivo."""

    tabla: pl.DataFrame  # fila, grupo, parecido, revisar
    estadisticas: EstadisticasDuplicados
    config: ConfiguracionDuplicados = field(default_factory=ConfiguracionDuplicados)
    columna: str = ""
    columna_exacta: str | None = None
    # De qué archivo salió (lo pone quien lanza): las filas son posiciones, y sobre otro
    # archivo se quitaría a otra persona.
    huella: object = field(default=None, repr=False, compare=False)
    # Celdas sin dato de cada fila; se cuentan la primera vez que hacen falta.
    vacias: pl.Series | None = field(default=None, repr=False, compare=False)


def estimar_comparaciones(unicos: int) -> int:
    """Parejas de la mitad superior de la matriz: cada una una sola vez."""
    return unicos * (unicos - 1) // 2


def componentes(
    total: int,
    origen: np.ndarray,
    destino: np.ndarray,
    etiqueta: np.ndarray | None = None,
) -> np.ndarray:
    """Componente de cada nodo (su índice mínimo), dadas las parejas unidas.

    Con ``etiqueta`` se parte de componentes ya calculadas (de bloques
    anteriores) y se le añaden estas parejas: así no hace falta guardar todas
    las parejas hasta el final.

    Unión-buscar vectorizada, sin bucle por pareja: en cada vuelta se engancha
    el **representante** mayor de cada pareja al menor y después se comprime
    del todo (cada nodo apunta directamente a su representante). Enganchar
    el nodo y no su representante, con un solo salto por vuelta, necesitaba
    una vuelta por cada pocos nodos de una cadena desordenada: 40 000 vueltas
    con 100 000 nodos. Así son unas pocas decenas.
    """
    etiqueta = np.arange(total, dtype=np.int64) if etiqueta is None else etiqueta.copy()
    if len(origen) == 0:
        return etiqueta
    while True:
        de_origen, de_destino = etiqueta[origen], etiqueta[destino]
        distintas = de_origen != de_destino
        if not distintas.any():
            return etiqueta
        de_origen, de_destino = de_origen[distintas], de_destino[distintas]
        menor = np.minimum(de_origen, de_destino)
        # Sólo se toca a los representantes, y siempre hacia un índice menor:
        # sigue siendo un bosque y no puede formarse un ciclo.
        np.minimum.at(etiqueta, de_origen, menor)
        np.minimum.at(etiqueta, de_destino, menor)
        while True:
            saltada = etiqueta[etiqueta]
            if np.array_equal(saltada, etiqueta):
                break
            etiqueta = saltada


def _codigos(serie: pl.Series) -> np.ndarray:
    """Código entero de cada valor, local a la serie (``pl.Enum``, no Categorical)."""
    unicos = serie.unique(maintain_order=True)
    return serie.cast(pl.Enum(unicos)).to_physical().to_numpy().astype(np.int64, copy=False)


def _celdas_no_nulas(matriz: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Fila y columna de cada celda distinta de cero.

    Casi toda la matriz es cero, y ``np.nonzero`` sobre ella costaba casi lo
    mismo que compararla (0,46 s por bloque de 2 000 x 100 000, medido). Se
    recorre de 8 en 8 bytes (0,04 s) y sólo se mira byte a byte en las
    palabras que tienen algo.
    """
    plana = np.ascontiguousarray(matriz).reshape(-1)
    completas = len(plana) // 8 * 8
    palabras = np.flatnonzero(plana[:completas].view(np.uint64))
    trozos = plana[:completas].reshape(-1, 8)[palabras]
    palabra, byte = np.nonzero(trozos)
    posiciones = palabras[palabra] * 8 + byte
    resto = np.flatnonzero(plana[completas:]) + completas
    posiciones = np.concatenate([posiciones, resto])
    return np.divmod(posiciones, matriz.shape[1])


def _comparar_conjunto(
    textos: list[str],
    desplazamiento: int,
    config: ConfiguracionDuplicados,
    avisar: Any,
    hilos_por_bloque: Callable[[], int] = todos_los_nucleos,
) -> Iterator[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """Parejas por encima del umbral dentro de un conjunto, sin repetir
    ninguna, bloque a bloque: quien las recibe las consume y las suelta, así
    la memoria la acota el bloque y no el total de parejas (con un umbral bajo
    pueden ser cientos de millones)."""
    escala = ALGORITMOS[config.algoritmo]
    total = len(textos)
    for inicio in range(0, total, config.tamano_bloque):
        fin = min(inicio + config.tamano_bloque, total)
        matriz = process.cdist(
            textos[inicio:fin],
            textos[inicio:],
            scorer=escala,
            score_cutoff=config.umbral,
            workers=hilos_segun_celdas(fin - inicio, total - inicio, hilos_por_bloque),
            dtype=np.uint8,
        )
        # Filas y columnas empiezan en el mismo índice: columna > fila deja
        # cada pareja una vez y nunca un valor consigo mismo.
        filas, columnas = _celdas_no_nulas(matriz)
        arriba = columnas > filas
        filas, columnas = filas[arriba], columnas[arriba]
        yield (
            filas + desplazamiento + inicio,
            columnas + desplazamiento + inicio,
            matriz[filas, columnas],
        )
        avisar(fin - inicio)


def buscar_duplicados(
    serie: pl.Series,
    serie_exacta: pl.Series | None,
    config: ConfiguracionDuplicados | None = None,
    progreso: CallbackProgreso | None = None,
    *,
    hilos_por_bloque: Callable[[], int] = todos_los_nucleos,
) -> ResultadoDuplicados:
    """Agrupa las filas de ``serie`` que parecen la misma.

    ``hilos_por_bloque`` da los hilos de cada bloque (como en ``ejecutar_cruce``);
    las matrices pequeñas siguen en uno solo.
    """
    config = config or ConfiguracionDuplicados()
    config.validar()
    inicio_total = time.perf_counter()
    filas = len(serie)

    def informar(fase: str, hechas: int, total: int) -> None:
        if progreso is not None:
            progreso(fase, hechas, total)

    if filas == 0:
        raise ColumnaSinDatos("La columna elegida no tiene ninguna fila.")

    # --- Preparación: la unidad es el par (exacta, texto limpio) ----------
    informar("preparando", 0, filas)
    lado = preparar_lado(serie, config.normalizacion)
    textos = np.array(lado.textos, dtype=object)
    validas = textos[lado.id_norm_por_fila] != ""
    codigo_exacto = np.zeros(filas, dtype=np.int64)
    if serie_exacta is not None:
        exacta = clave_exacta(serie_exacta)
        validas &= (exacta != "").to_numpy()
        codigo_exacto = _codigos(exacta)

    filas_validas = np.flatnonzero(validas)
    clave = (
        codigo_exacto[filas_validas] * max(len(lado.textos), 1)
        + lado.id_norm_por_fila[filas_validas]
    )
    unidades, unidad_por_fila = np.unique(clave, return_inverse=True)
    unidad_por_fila = unidad_por_fila.reshape(-1)
    total_unidades = len(unidades)
    texto_por_unidad = [lado.textos[i] for i in (unidades % max(len(lado.textos), 1)).tolist()]

    # --- Comparación dentro de cada conjunto de la misma exacta -----------
    _, inicios, cuentas = np.unique(
        unidades // max(len(lado.textos), 1), return_index=True, return_counts=True
    )
    a_comparar = int(cuentas[cuentas >= 2].sum())
    hechas = 0

    def avisar(cuantas: int) -> None:
        nonlocal hechas
        hechas += cuantas
        informar("comparando", hechas, a_comparar)

    informar("comparando", 0, max(a_comparar, 1))
    # Cada bloque de parejas se incorpora en cuanto llega (componentes y
    # parecido) y se suelta: nunca se guardan todas.
    etiqueta = np.arange(total_unidades, dtype=np.int64)
    parecido = np.zeros(total_unidades, dtype=np.uint8)
    comparaciones = 0
    for inicio, cuenta in zip(inicios.tolist(), cuentas.tolist(), strict=True):
        if cuenta < 2:
            continue
        for origen, destino, puntuacion in _comparar_conjunto(
            texto_por_unidad[inicio : inicio + cuenta], inicio, config, avisar, hilos_por_bloque
        ):
            # Con columna exacta casi todos los conjuntos son pequeños y sin
            # parejas: no se paga una pasada por las etiquetas para nada.
            if len(origen):
                np.maximum.at(parecido, origen, puntuacion)
                np.maximum.at(parecido, destino, puntuacion)
                etiqueta = componentes(total_unidades, origen, destino, etiqueta)
        comparaciones += estimar_comparaciones(cuenta)

    # --- Grupos -----------------------------------------------------------
    informar("agrupando", 0, filas)
    filas_por_unidad = np.bincount(unidad_por_fila, minlength=total_unidades)
    filas_por_componente = np.bincount(etiqueta, weights=filas_por_unidad, minlength=total_unidades)
    parecido[filas_por_unidad >= 2] = 100

    sin_fila = np.iinfo(np.int64).max
    primera_unidad = np.full(total_unidades, sin_fila, dtype=np.int64)
    np.minimum.at(primera_unidad, unidad_por_fila, filas_validas)
    primera_componente = np.full(total_unidades, sin_fila, dtype=np.int64)
    np.minimum.at(primera_componente, etiqueta, primera_unidad)

    indices = np.arange(total_unidades)
    raices = np.flatnonzero((etiqueta == indices) & (filas_por_componente >= 2))
    raices = raices[np.argsort(primera_componente[raices], kind="stable")]
    numero = np.zeros(total_unidades, dtype=np.int64)
    numero[raices] = np.arange(1, len(raices) + 1)

    revisar = _marcar_revisar(
        etiqueta, raices, filas_por_componente, texto_por_unidad, config, hilos_por_bloque
    )

    # --- Vuelta a filas ---------------------------------------------------
    grupo_fila = np.zeros(filas, dtype=np.int64)
    parecido_fila = np.zeros(filas, dtype=np.uint8)
    revisar_fila = np.zeros(filas, dtype=bool)
    componente_fila = etiqueta[unidad_por_fila]
    grupo_fila[filas_validas] = numero[componente_fila]
    parecido_fila[filas_validas] = parecido[unidad_por_fila]
    revisar_fila[filas_validas] = revisar[componente_fila]
    en_grupo = grupo_fila > 0

    tabla = pl.DataFrame(
        {
            "fila": np.arange(filas, dtype=np.uint32),
            "grupo": grupo_fila,
            "parecido": parecido_fila,
            "revisar": revisar_fila & en_grupo,
            "en_grupo": en_grupo,
        }
    ).select(
        "fila",
        pl.when("en_grupo").then(pl.col("grupo")).alias("grupo"),
        pl.when("en_grupo").then(pl.col("parecido")).alias("parecido"),
        "revisar",
    )

    tamanos = filas_por_componente[raices].astype(np.int64)
    estadisticas = EstadisticasDuplicados(
        filas=filas,
        grupos=len(raices),
        filas_en_grupos=int(en_grupo.sum()),
        filas_sin_dato=int(filas - len(filas_validas)),
        grupos_revisar=int(revisar[raices].sum()),
        grupos_grandes=int((tamanos > config.max_filas_grupo).sum()),
        mayor_grupo=int(tamanos.max()) if len(tamanos) else 0,
        unicos=total_unidades,
        comparaciones=comparaciones,
        segundos_total=time.perf_counter() - inicio_total,
    )
    registro.info(
        "duplicados: %d filas, %d únicos, %d grupos, %.0f ms",
        filas,
        total_unidades,
        estadisticas.grupos,
        estadisticas.segundos_total * 1000,
    )
    return ResultadoDuplicados(tabla=tabla, estadisticas=estadisticas, config=config)


def _marcar_revisar(
    etiqueta: np.ndarray,
    raices: np.ndarray,
    filas_por_componente: np.ndarray,
    texto_por_unidad: list[str],
    config: ConfiguracionDuplicados,
    hilos_por_bloque: Callable[[], int] = todos_los_nucleos,
) -> np.ndarray:
    """Por componente: verdadero si es demasiado grande o si dos de sus
    valores no se parecen lo bastante entre sí (se llegó por una cadena)."""
    revisar = np.zeros(len(etiqueta), dtype=bool)
    if not len(raices):
        return revisar
    grandes = filas_por_componente > config.max_filas_grupo
    revisar[grandes] = True

    # Miembros de cada componente, contiguos tras ordenar por etiqueta. Es un
    # bucle sobre grupos (pocos y pequeños), no sobre filas.
    orden = np.argsort(etiqueta, kind="stable")
    etiquetas_ordenadas = etiqueta[orden]
    comienzos = np.searchsorted(etiquetas_ordenadas, raices, side="left")
    finales = np.searchsorted(etiquetas_ordenadas, raices, side="right")
    escala = ALGORITMOS[config.algoritmo]
    for raiz, comienzo, final in zip(
        raices.tolist(), comienzos.tolist(), finales.tolist(), strict=True
    ):
        if grandes[raiz] or final - comienzo < 3:
            continue
        miembros = [texto_por_unidad[i] for i in orden[comienzo:final].tolist()]
        matriz = process.cdist(
            miembros,
            miembros,
            scorer=escala,
            # El mismo corte que al emparejar: sin él, un 87,5 se guarda como
            # 88 y pasaría por bueno con umbral 88. Con él, lo que no llega es 0.
            score_cutoff=config.umbral,
            workers=hilos_segun_celdas(len(miembros), len(miembros), hilos_por_bloque),
            dtype=np.uint8,
        )
        np.fill_diagonal(matriz, 100)
        revisar[raiz] = bool(matriz.min() < config.umbral)
    return revisar


# ---------------------------------------------------------------------------
# Archivo de resultado
# ---------------------------------------------------------------------------

COLUMNAS_ANADIDAS = ("GRUPO", "PARECIDO", "REVISAR", "FILA_ORIGINAL")


def filas_ordenadas(
    tabla: pl.DataFrame, *, solo_duplicados: bool, solo_revisar: bool = False
) -> pl.DataFrame:
    """Filas en el orden del archivo de resultado: por grupo y, dentro de cada
    grupo, por fila original; las que no tienen grupo, al final."""
    if solo_duplicados or solo_revisar:
        tabla = tabla.filter(pl.col("grupo").is_not_null())
    if solo_revisar:
        tabla = tabla.filter(pl.col("revisar"))
    return tabla.sort(["grupo", "fila"], nulls_last=True)


def nombre_anadida(columna: str, originales: pl.DataFrame) -> str:
    """El de una columna que se añade: con ``_DUP`` si el archivo ya tenía una así, y otro
    más si también lo tenía (pasa al volver a procesar lo descargado)."""
    while columna in originales.columns:
        columna += "_DUP"
    return columna


def construir_salida(
    originales: pl.DataFrame, filas: pl.DataFrame, *, fila_cabecera: int = 1
) -> pl.DataFrame:
    """Antepone a las columnas originales las del resultado.

    ``originales`` ya viene con las mismas filas y en el mismo orden que
    ``filas``. Si el archivo ya tenía una columna con uno de esos nombres, la
    añadida lleva ``_DUP`` y la original no se toca.
    """

    anadidas = filas.select(
        pl.col("grupo").alias(nombre_anadida("GRUPO", originales)),
        pl.col("parecido").alias(nombre_anadida("PARECIDO", originales)),
        pl.when(pl.col("revisar")).then(pl.lit("sí")).alias(nombre_anadida("REVISAR", originales)),
        # Como la numera Excel: los datos empiezan debajo de los nombres de las columnas.
        (pl.col("fila").cast(pl.Int64) + fila_cabecera + 1).alias(
            nombre_anadida("FILA_ORIGINAL", originales)
        ),
    )
    return anadidas.hstack(originales)

"""Cruce difuso entre dos columnas de texto.

Estrategia de rendimiento (el tiempo de ejecución es el requisito prioritario):

1. **Deduplicar antes de comparar.** Las filas se reducen a sus valores únicos
   normalizados con el diccionario de un ``pl.Enum``, sin ningún ``join``. En
   datos reales de padrón esto reduce el trabajo varias veces, y el coste de la
   comparación es *cuadrático*, así que la reducción se nota al cuadrado.
2. **Matriz vectorizada.** ``rapidfuzz.process.cdist`` con ``workers=-1`` y
   ``dtype=np.uint8``; el máximo por fila se obtiene con numpy. Nunca se recorre
   fila a fila en Python.
3. **Bloques de consultas** para acotar la memoria (2 000 x n_opciones bytes) y
   poder informar del progreso.

No hay preselección aproximada de candidatos. Se implementó (TF-IDF de n-gramas
de caracteres + vecinos más cercanos) y se midió: resultó **el doble de lenta**
que la matriz completa, porque la búsqueda de vecinos con vectores dispersos
también es cuadrática, y además perdía coincidencias. Las cifras están en el
README. El resultado de este módulo es, por tanto, siempre exacto.

Reglas de emparejamiento:

* Para cada fila de A se toma la mejor coincidencia de B; si la puntuación
  alcanza el umbral es ``CRUZADO``, si no ``SIN_CRUCE``.
* Los empates se resuelven de forma determinista por el menor índice de B.
* Si varias filas de B comparten el valor ganador se devuelve la **primera
  aparición**.
* Con una **columna exacta** en cada archivo sólo se comparan filas con el mismo
  dato en ella (``clave_exacta``): las reglas de arriba valen dentro de cada dato,
  y una fila sin dato no cruza.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
import polars as pl
from rapidfuzz import fuzz, process

from config import ajustes
from errores import ColumnaSinDatos, ConfiguracionInvalida
from servicios.normalizacion import (
    OpcionesNormalizacion,
    a_texto,
    clave_exacta,
    normalizar_serie,
    texto_para_mostrar,
)

ESTADO_CRUZADO = "CRUZADO"
ESTADO_SIN_CRUCE = "SIN_CRUCE"

ALGORITMOS: dict[str, Callable[..., float]] = {
    "ratio": fuzz.ratio,
    "partial_ratio": fuzz.partial_ratio,
    "token_sort_ratio": fuzz.token_sort_ratio,
    "token_set_ratio": fuzz.token_set_ratio,
    "WRatio": fuzz.WRatio,
}

DESCRIPCION_ALGORITMOS: dict[str, str] = {
    "ratio": (
        "Compara los textos carácter a carácter. Estricto con el orden: "
        "'Juan Pérez' y 'Pérez Juan' puntúan bajo."
    ),
    "partial_ratio": (
        "Busca el mejor fragmento coincidente. Útil cuando un texto está "
        "contenido en el otro: 'Pérez' dentro de 'Juan Pérez López'."
    ),
    "token_sort_ratio": (
        "Ordena alfabéticamente las palabras antes de comparar. Es la opción "
        "recomendada para nombres: tolera el orden alterado."
    ),
    "token_set_ratio": (
        "Compara el conjunto de palabras ignorando repeticiones y sobrantes. "
        "Muy tolerante: puede generar coincidencias de más."
    ),
    "WRatio": (
        "Combina varias estrategias y elige la mejor. Equilibrado cuando los "
        "textos tienen longitudes muy distintas."
    ),
}

# Comparaciones por segundo medidas con `tests/benchmark.py` (nombres de unas
# 35 letras, token_sort_ratio, todos los núcleos). Sirve para avisar al usuario
# de cuánto va a tardar un cruce antes de lanzarlo; no afecta al resultado.
COMPARACIONES_POR_SEGUNDO = 150_000_000


EXACTA_EN_LOS_DOS = "Elija la columna que debe coincidir exacta en los dos archivos, o en ninguno."


@dataclass(frozen=True)
class ConfiguracionCruce:
    """Parámetros del cruce."""

    umbral: int = 85
    algoritmo: str = "token_sort_ratio"
    normalizacion: OpcionesNormalizacion = field(default_factory=OpcionesNormalizacion)
    permitir_multiples: bool = True
    tamano_bloque: int = 2_000

    def validar(self) -> None:
        if not 0 <= self.umbral <= 100:
            raise ConfiguracionInvalida("El umbral de similitud debe estar entre 0 y 100.")
        if self.algoritmo not in ALGORITMOS:
            raise ConfiguracionInvalida(
                f"El algoritmo '{self.algoritmo}' no existe.",
                detalle="opciones: " + ", ".join(ALGORITMOS),
            )
        if self.tamano_bloque < 1:
            raise ConfiguracionInvalida("El tamaño de bloque debe ser al menos 1.")


def estimar_segundos(unicos_a: int, unicos_b: int) -> float:
    """Estimación del tiempo de comparación a partir de los valores únicos."""
    return unicos_a * unicos_b / COMPARACIONES_POR_SEGUNDO


def prever_comparaciones(
    serie_a: pl.Series, serie_b: pl.Series, exacta_a: pl.Series, exacta_b: pl.Series
) -> tuple[int, int]:
    """Las comparaciones de un cruce con columna exacta y cuántos datos hay en común.

    Sobre los textos sin limpiar, que la limpieza sólo puede reducir: es una cota
    superior, como ``estimar_segundos`` con los únicos en crudo.
    """

    def textos_por_dato(textos: pl.Series, exacta: pl.Series, nombre: str) -> pl.DataFrame:
        return (
            pl.DataFrame({"dato": clave_exacta(exacta), "texto": a_texto(textos)})
            .filter(pl.col("dato") != "")
            .group_by("dato")
            .agg(pl.col("texto").n_unique().cast(pl.Int64).alias(nombre))
        )

    comunes = textos_por_dato(serie_a, exacta_a, "de_a").join(
        textos_por_dato(serie_b, exacta_b, "de_b"), on="dato"
    )
    return int((comunes["de_a"] * comunes["de_b"]).sum()), comunes.height


@dataclass
class EstadisticasCruce:
    """Cifras del cruce, para el resumen final."""

    filas_a: int = 0
    filas_b: int = 0
    cruzadas: int = 0
    sin_cruce: int = 0
    unicos_a: int = 0
    unicos_b: int = 0
    unicos_normalizados_a: int = 0
    unicos_normalizados_b: int = 0
    vacios_a: int = 0
    vacios_b: int = 0
    comparaciones: int = 0
    desplazadas_uno_a_uno: int = 0
    # Con columna exacta: filas de cada lado sin dato en ella, que por eso no cruzan.
    sin_exacta_a: int = 0
    sin_exacta_b: int = 0
    segundos_preparacion: float = 0.0
    segundos_comparacion: float = 0.0
    segundos_resolucion: float = 0.0
    segundos_total: float = 0.0

    @property
    def porcentaje_cruce(self) -> float:
        if self.filas_a == 0:
            return 0.0
        return round(self.cruzadas * 100 / self.filas_a, 2)

    def como_dict(self) -> dict[str, Any]:
        datos: dict[str, Any] = dict(self.__dict__)
        datos["porcentaje_cruce"] = self.porcentaje_cruce
        for clave, valor in datos.items():
            if isinstance(valor, float):
                datos[clave] = round(valor, 3)
        return datos


@dataclass(frozen=True)
class DatoComparado:
    """Un dato de los que se comparan: de una a cuatro columnas por lado, y lo que cuenta."""

    columnas_a: tuple[str, ...]
    columnas_b: tuple[str, ...]
    peso: int


@dataclass
class ResultadoCruce:
    """Tabla ligera del cruce, sin materializar las columnas de salida."""

    tabla: pl.DataFrame  # indice_a, indice_b, puntuacion, estado, valor_comparado_b
    estadisticas: EstadisticasCruce
    # Con qué se hizo: el filtro «dudosas» necesita el umbral y el mejor
    # candidato de las filas sin cruce, el algoritmo y la limpieza.
    config: ConfiguracionCruce = field(default_factory=ConfiguracionCruce)
    columna_a: str = ""
    columna_b: str = ""
    columna_exacta_a: str | None = None
    columna_exacta_b: str | None = None
    # Todos los datos comparados, el principal primero. Con más de uno, la tabla lleva
    # además ``parecido_0``… y ``comparados`` (``servicios/cruce_varios.py``).
    datos: tuple[DatoComparado, ...] = ()
    # De qué archivos salió (lo pone quien lanza): las decisiones tomadas a mano son
    # posiciones, y sobre otro archivo dirían «confirmada» de otra persona.
    huella: object = field(default=None, repr=False, compare=False)
    # Por fila de A: tenía coincidencia y el uno a uno la dejó sin pareja. Nulo si se
    # permiten múltiples.
    desplazadas: np.ndarray | None = field(default=None, repr=False, compare=False)
    # El lado B ya preparado para el mejor candidato de la vista previa, con la huella
    # del archivo del que salió (lo pone y lo comprueba quien llama): preparar B en cada
    # página era la mitad de su tiempo (0,12 de 0,25 s con 100 000 filas).
    candidatos_b: tuple[object, CandidatosB] | None = field(default=None, repr=False, compare=False)

    # Lo mismo para la columna exacta de B, que da el motivo de las filas sin cruce.
    exactos_b: tuple[object, ExactosLado] | None = field(default=None, repr=False, compare=False)


@dataclass
class LadoPreparado:
    """Una columna reducida a sus valores únicos normalizados."""

    crudos: pl.Series  # valor original por fila (como texto)
    id_norm_por_fila: np.ndarray  # índice del texto normalizado, por fila
    textos: list[str]  # textos normalizados únicos
    unicos_crudos: int


CallbackProgreso = Callable[[str, int, int], None]


def todos_los_nucleos() -> int:
    """Los hilos de cada bloque por defecto: ``-1``, todos los núcleos (rapidfuzz).

    Pública porque también es el valor por defecto de ``duplicados``. Las rutas
    pasan en su lugar ``servicios.tareas.hilos_para_un_bloque``, que reparte los
    núcleos entre los trabajos pesados en marcha.
    """
    return -1


# ---------------------------------------------------------------------------
# Preparación
# ---------------------------------------------------------------------------


def preparar_lado(serie: pl.Series, opciones: OpcionesNormalizacion) -> LadoPreparado:
    """Reduce una columna a (valor por fila -> índice de texto normalizado único).

    Se apoya en ``pl.Enum``: al declarar las categorías explícitamente,
    ``to_physical`` devuelve la posición de cada valor dentro de la lista de
    únicos, de modo que la deduplicación y el mapeo inverso son una única pasada
    sin ningún ``join``.

    (No se usa ``Categorical``: en polars 1.x sus categorías viven en una caché
    global compartida entre series, así que los códigos no serían locales.)
    """
    crudos = a_texto(serie)
    if len(crudos) == 0:
        return LadoPreparado(crudos, np.empty(0, dtype=np.int64), [], 0)

    unicos_crudos = crudos.unique(maintain_order=True)
    codigo_por_fila = (
        crudos.cast(pl.Enum(unicos_crudos)).to_physical().to_numpy().astype(np.int64, copy=False)
    )

    normalizados = normalizar_serie(unicos_crudos, opciones)
    unicos_normalizados = normalizados.unique(maintain_order=True)
    id_norm_por_crudo = (
        normalizados.cast(pl.Enum(unicos_normalizados))
        .to_physical()
        .to_numpy()
        .astype(np.int64, copy=False)
    )
    textos = unicos_normalizados.to_list()

    return LadoPreparado(
        crudos=crudos,
        id_norm_por_fila=id_norm_por_crudo[codigo_por_fila],
        textos=[texto or "" for texto in textos],
        unicos_crudos=len(unicos_crudos),
    )


def indices_noposiciones_vacias(textos: list[str]) -> np.ndarray:
    return np.fromiter(
        (posicion for posicion, texto in enumerate(textos) if texto),
        dtype=np.int64,
        count=sum(1 for texto in textos if texto),
    )


# ---------------------------------------------------------------------------
# Comparación
# ---------------------------------------------------------------------------


def _comparar_fuerza_bruta(
    consultas: list[str],
    opciones: list[str],
    escala: Callable[..., float],
    umbral: int,
    tamano_bloque: int,
    avisar: Callable[[int], None],
    hilos_por_bloque: Callable[[], int] = todos_los_nucleos,
) -> tuple[np.ndarray, np.ndarray]:
    """Matriz completa por bloques. Devuelve (mejor puntuación, mejor posición).

    ``hilos_por_bloque`` da el ``workers`` de cada bloque y se consulta al empezarlo.
    """
    total = len(consultas)
    mejor_puntuacion = np.zeros(total, dtype=np.uint8)
    mejor_posicion = np.zeros(total, dtype=np.int64)

    for inicio in range(0, total, tamano_bloque):
        fin = min(inicio + tamano_bloque, total)
        matriz = process.cdist(
            consultas[inicio:fin],
            opciones,
            scorer=escala,
            score_cutoff=umbral,
            workers=hilos_por_bloque(),
            dtype=np.uint8,
        )
        mejor_puntuacion[inicio:fin] = matriz.max(axis=1)
        mejor_posicion[inicio:fin] = matriz.argmax(axis=1)
        avisar(fin)

    return mejor_puntuacion, mejor_posicion


def hilos_segun_celdas(filas: int, columnas: int, hilos_por_bloque: Callable[[], int]) -> int:
    """Los hilos que da ``hilos_por_bloque`` sólo cuando compensa: repartir una matriz
    pequeña entre hilos cuesta más (1,5 ms por llamada, medido) que compararla
    entera en uno (7 µs), y con miles de grupos o conjuntos pequeños se nota."""
    return hilos_por_bloque() if filas * columnas >= ajustes.celdas_minimas_paralelo else 1


# ---------------------------------------------------------------------------
# Columna exacta
# ---------------------------------------------------------------------------


@dataclass
class _Unidades:
    """Las parejas distintas (dato exacto, texto) de un lado, ordenadas por dato y,
    dentro de él, por la primera fila en que aparecen: así un empate lo gana la
    primera fila **de ese dato**, y no el texto que salió antes en todo el archivo."""

    por_fila: np.ndarray  # unidad de cada fila; ``len(textos)`` si la fila no entra
    textos: list[str]
    datos: np.ndarray  # código del dato exacto de cada unidad, ascendente


def codigos_comunes(claves_a: pl.Series, claves_b: pl.Series) -> tuple[np.ndarray, np.ndarray]:
    """El dato exacto de cada fila como entero, con los mismos códigos en los dos lados."""
    juntas = pl.concat([claves_a.rename("clave"), claves_b.rename("clave")])
    unicas = juntas.unique(maintain_order=True)
    codigos = juntas.cast(pl.Enum(unicas)).to_physical().to_numpy().astype(np.int64, copy=False)
    return codigos[: len(claves_a)], codigos[len(claves_a) :]


def _armar_unidades(lado: LadoPreparado, codigo: np.ndarray, con_dato: np.ndarray) -> _Unidades:
    con_texto = np.array([bool(texto) for texto in lado.textos], dtype=bool)
    filas = np.flatnonzero(con_dato & con_texto[lado.id_norm_por_fila])
    total_textos = max(len(lado.textos), 1)
    clave = codigo[filas] * total_textos + lado.id_norm_por_fila[filas]
    unicas, primera, inversa = np.unique(clave, return_index=True, return_inverse=True)
    datos = unicas // total_textos
    orden = np.lexsort((primera, datos))
    posicion = np.empty(len(orden), dtype=np.int64)
    posicion[orden] = np.arange(len(orden))

    por_fila = np.full(len(codigo), len(orden), dtype=np.int64)
    por_fila[filas] = posicion[inversa.reshape(-1)]
    return _Unidades(
        por_fila=por_fila,
        textos=[lado.textos[i] for i in (unicas[orden] % total_textos).tolist()],
        datos=datos[orden],
    )


def _comparar_por_dato(
    lado_a: _Unidades,
    lado_b: _Unidades,
    config: ConfiguracionCruce,
    avisar: Callable[[int, int], None],
    hilos_por_bloque: Callable[[], int],
) -> tuple[np.ndarray, np.ndarray, int]:
    """La mejor unidad de B para cada unidad de A, sólo entre las del mismo dato.

    Devuelve (puntuación, unidad de B o -1, comparaciones). Los dos primeros llevan un
    hueco más al final, sin coincidencia: es el de las filas que no entran.
    """
    escala = ALGORITMOS[config.algoritmo]
    puntuacion = np.zeros(len(lado_a.textos) + 1, dtype=np.uint8)
    unidad_b = np.full(len(lado_a.textos) + 1, -1, dtype=np.int64)

    comunes = np.intersect1d(lado_a.datos, lado_b.datos)
    tramos = np.stack(
        [
            np.searchsorted(lado_a.datos, comunes, side="left"),
            np.searchsorted(lado_a.datos, comunes, side="right"),
            np.searchsorted(lado_b.datos, comunes, side="left"),
            np.searchsorted(lado_b.datos, comunes, side="right"),
        ],
        axis=1,
    )
    total = int((tramos[:, 1] - tramos[:, 0]).sum())
    comparaciones = int(((tramos[:, 1] - tramos[:, 0]) * (tramos[:, 3] - tramos[:, 2])).sum())

    hechas = avisadas = 0
    for inicio_a, fin_a, inicio_b, fin_b in tramos.tolist():
        opciones = lado_b.textos[inicio_b:fin_b]
        for inicio in range(inicio_a, fin_a, config.tamano_bloque):
            fin = min(inicio + config.tamano_bloque, fin_a)
            matriz = process.cdist(
                lado_a.textos[inicio:fin],
                opciones,
                scorer=escala,
                score_cutoff=config.umbral,
                workers=hilos_segun_celdas(fin - inicio, len(opciones), hilos_por_bloque),
                dtype=np.uint8,
            )
            puntuacion[inicio:fin] = matriz.max(axis=1)
            unidad_b[inicio:fin] = matriz.argmax(axis=1) + inicio_b
            hechas += fin - inicio
            # No en cada grupo: con un folio hay tantos como filas.
            if hechas - avisadas >= config.tamano_bloque:
                avisadas = hechas
                avisar(hechas, total)
    if avisadas < total or total == 0:
        avisar(hechas, max(total, 1))
    return puntuacion, unidad_b, comparaciones


# ---------------------------------------------------------------------------
# Resolución de asignaciones
# ---------------------------------------------------------------------------


def _primera_aparicion(id_norm_por_fila: np.ndarray, total_normalizados: int) -> np.ndarray:
    """Índice de la primera fila de B que tiene cada texto normalizado."""
    representante = np.full(total_normalizados, -1, dtype=np.int64)
    if len(id_norm_por_fila):
        filas = np.arange(len(id_norm_por_fila), dtype=np.int64)
        # Asignando en orden inverso, la última escritura es la primera fila.
        representante[id_norm_por_fila[::-1]] = filas[::-1]
    return representante


def _asignar_uno_a_uno(
    puntuacion: np.ndarray,
    id_norm_b: np.ndarray,
    cruzado: np.ndarray,
    id_norm_b_por_fila: np.ndarray,
    total_normalizados_b: int,
    orden: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    """Asignación uno a uno por puntuación descendente (o por ``orden``, si se da).

    Cuando varias filas de B comparten el mismo texto normalizado, cada una
    puede absorber una fila de A distinta; se consumen en orden de aparición.
    Las filas de A que se quedan sin fila de B libre pasan a ``SIN_CRUCE``.
    """
    orden_filas = np.argsort(id_norm_b_por_fila, kind="stable")
    grupos = id_norm_b_por_fila[orden_filas]
    limites = np.arange(total_normalizados_b, dtype=np.int64)
    inicios = np.searchsorted(grupos, limites, side="left")
    finales = np.searchsorted(grupos, limites, side="right")
    punteros = inicios.copy()

    indice_b = np.full(len(puntuacion), -1, dtype=np.int64)
    cruzado_final = cruzado.copy()
    puntuacion_final = puntuacion.copy()
    desplazadas = 0

    candidatas = np.flatnonzero(cruzado)
    if len(candidatas):
        prioridad = puntuacion if orden is None else orden
        candidatas = candidatas[np.argsort(-prioridad[candidatas], kind="stable")]

    for fila in candidatas:
        grupo = id_norm_b[fila]
        puntero = punteros[grupo]
        if puntero < finales[grupo]:
            indice_b[fila] = orden_filas[puntero]
            punteros[grupo] = puntero + 1
        else:
            cruzado_final[fila] = False
            puntuacion_final[fila] = 0
            desplazadas += 1

    return indice_b, cruzado_final, puntuacion_final, desplazadas


def resolver_filas(
    puntuacion_fila: np.ndarray,
    grupo_b_fila: np.ndarray,
    grupo_b: np.ndarray,
    total_grupos_b: int,
    config: ConfiguracionCruce,
    orden: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray | None]:
    """De la mejor puntuación y el mejor grupo de B de cada fila de A, su fila de B (o -1).

    Devuelve (fila de B, si cruzó, puntuación, desplazadas por el uno a uno o ``None``).
    """
    cruzado = (puntuacion_fila >= config.umbral) & (grupo_b_fila >= 0)
    desplazadas: np.ndarray | None = None
    if config.permitir_multiples:
        representante = _primera_aparicion(grupo_b, total_grupos_b)
        indice_b = np.where(cruzado, representante[np.maximum(grupo_b_fila, 0)], -1)
        cruzado = cruzado & (indice_b >= 0)
        puntuacion_fila = np.where(cruzado, puntuacion_fila, 0).astype(np.uint8)
    else:
        con_pareja = cruzado
        indice_b, cruzado, puntuacion_fila, _ = _asignar_uno_a_uno(
            puntuacion_fila, grupo_b_fila, cruzado, grupo_b, total_grupos_b, orden
        )
        desplazadas = con_pareja & ~cruzado
    return np.where(cruzado, indice_b, -1), cruzado, puntuacion_fila, desplazadas


def anotar_cruzadas(
    estadisticas: EstadisticasCruce, cruzado: np.ndarray, desplazadas: np.ndarray | None
) -> None:
    estadisticas.cruzadas = int(np.count_nonzero(cruzado))
    estadisticas.sin_cruce = len(cruzado) - estadisticas.cruzadas
    if desplazadas is not None:
        estadisticas.desplazadas_uno_a_uno = int(np.count_nonzero(desplazadas))


# ---------------------------------------------------------------------------
# Entrada principal
# ---------------------------------------------------------------------------


def ejecutar_cruce(
    serie_a: pl.Series,
    serie_b: pl.Series,
    config: ConfiguracionCruce | None = None,
    progreso: CallbackProgreso | None = None,
    *,
    exacta_a: pl.Series | None = None,
    exacta_b: pl.Series | None = None,
    hilos_por_bloque: Callable[[], int] = todos_los_nucleos,
) -> ResultadoCruce:
    """Cruza ``serie_a`` contra ``serie_b`` y devuelve una fila por fila de A.

    Con ``exacta_a`` y ``exacta_b`` (las dos o ninguna), una fila sólo cruza con las que
    tienen el mismo dato en ellas. No es lo mismo que cruzar y descartar después: si el
    mejor nombre es un homónimo con otro dato, el correcto es el segundo.

    ``hilos_por_bloque`` da los hilos (``workers`` de rapidfuzz) de cada bloque. Por
    defecto todos los núcleos, como siempre; la medición de la concurrencia
    (``benchmark.py --concurrencia``) lo cambia para comparar las dos opciones de
    núcleos de la spec de las dos colas (§5.2). El resultado no depende de él.
    """
    config = config or ConfiguracionCruce()
    config.validar()
    inicio_total = time.perf_counter()

    def avisar(fase: str, hechas: int, total: int) -> None:
        if progreso is not None:
            progreso(fase, hechas, total)

    if (exacta_a is None) != (exacta_b is None):
        raise ConfiguracionInvalida(EXACTA_EN_LOS_DOS)
    if len(serie_a) == 0:
        raise ColumnaSinDatos("La columna seleccionada del Archivo A no tiene ninguna fila.")

    # --- Preparación ------------------------------------------------------
    marca = time.perf_counter()
    avisar("preparando", 0, len(serie_a))
    lado_a = preparar_lado(serie_a, config.normalizacion)
    lado_b = preparar_lado(serie_b, config.normalizacion)
    segundos_preparacion = time.perf_counter() - marca

    validos_a = indices_noposiciones_vacias(lado_a.textos)
    validos_b = indices_noposiciones_vacias(lado_b.textos)
    consultas = [lado_a.textos[posicion] for posicion in validos_a]
    opciones = [lado_b.textos[posicion] for posicion in validos_b]

    estadisticas = EstadisticasCruce(
        filas_a=len(serie_a),
        filas_b=len(serie_b),
        unicos_a=lado_a.unicos_crudos,
        unicos_b=lado_b.unicos_crudos,
        unicos_normalizados_a=len(lado_a.textos),
        unicos_normalizados_b=len(lado_b.textos),
        vacios_a=int(
            np.count_nonzero(np.isin(lado_a.id_norm_por_fila, posiciones_vacias(lado_a.textos)))
        ),
        vacios_b=int(
            np.count_nonzero(np.isin(lado_b.id_norm_por_fila, posiciones_vacias(lado_b.textos)))
        ),
        segundos_preparacion=segundos_preparacion,
    )

    # --- Comparación ------------------------------------------------------
    # ``grupo_a`` y ``grupo_b`` dicen, por fila, a qué se redujo cada una: su texto
    # limpio o, con columna exacta, su pareja (dato, texto).
    marca = time.perf_counter()
    if exacta_a is not None and exacta_b is not None:
        claves_a, claves_b = clave_exacta(exacta_a), clave_exacta(exacta_b)
        con_dato_a, con_dato_b = (claves_a != "").to_numpy(), (claves_b != "").to_numpy()
        estadisticas.sin_exacta_a = int(np.count_nonzero(~con_dato_a))
        estadisticas.sin_exacta_b = int(np.count_nonzero(~con_dato_b))
        codigo_a, codigo_b = codigos_comunes(claves_a, claves_b)
        unidades_a = _armar_unidades(lado_a, codigo_a, con_dato_a)
        unidades_b = _armar_unidades(lado_b, codigo_b, con_dato_b)
        mejor_puntuacion, mejor_grupo_b, estadisticas.comparaciones = _comparar_por_dato(
            unidades_a,
            unidades_b,
            config,
            lambda hechas, total: avisar("comparando", hechas, total),
            hilos_por_bloque,
        )
        grupo_a, grupo_b = unidades_a.por_fila, unidades_b.por_fila
        total_grupos_b = len(unidades_b.textos) + 1
    else:
        mejor_puntuacion = np.zeros(len(lado_a.textos), dtype=np.uint8)
        mejor_grupo_b = np.full(len(lado_a.textos), -1, dtype=np.int64)
        grupo_a, grupo_b = lado_a.id_norm_por_fila, lado_b.id_norm_por_fila
        total_grupos_b = len(lado_b.textos)
        if consultas and opciones:
            escala = ALGORITMOS[config.algoritmo]
            total_consultas = len(consultas)

            def avisar_comparacion(hechas: int) -> None:
                avisar("comparando", hechas, total_consultas)

            puntuaciones, posiciones = _comparar_fuerza_bruta(
                consultas,
                opciones,
                escala,
                config.umbral,
                config.tamano_bloque,
                avisar_comparacion,
                hilos_por_bloque,
            )
            estadisticas.comparaciones = total_consultas * len(opciones)

            mejor_puntuacion[validos_a] = puntuaciones
            mejor_grupo_b[validos_a] = validos_b[posiciones]
        else:
            avisar("comparando", len(consultas), max(len(consultas), 1))

    estadisticas.segundos_comparacion = time.perf_counter() - marca

    # --- Resolución -------------------------------------------------------
    marca = time.perf_counter()
    avisar("resolviendo", 0, len(serie_a))
    indice_b, cruzado, puntuacion_fila, desplazadas_a = resolver_filas(
        mejor_puntuacion[grupo_a], mejor_grupo_b[grupo_a], grupo_b, total_grupos_b, config
    )
    anotar_cruzadas(estadisticas, cruzado, desplazadas_a)

    tabla = construir_tabla(lado_b.crudos, indice_b, puntuacion_fila, cruzado)
    estadisticas.segundos_resolucion = time.perf_counter() - marca
    estadisticas.segundos_total = time.perf_counter() - inicio_total
    avisar("resolviendo", len(serie_a), len(serie_a))

    return ResultadoCruce(
        tabla=tabla, estadisticas=estadisticas, config=config, desplazadas=desplazadas_a
    )


@dataclass
class CandidatosB:
    """El lado B listo para buscar el mejor candidato: sus textos normalizados no
    vacíos, la fila de B de cada uno y los valores de B como texto (para mostrarlos)."""

    opciones: list[str]
    filas: np.ndarray
    textos_b: list[str | None]
    # Por fila de B, la posición de su texto en ``opciones``; −1 si está vacía. Dos
    # homónimos comparten texto, y al revisar a mano hay que poder elegir a cada uno.
    posicion_por_fila: np.ndarray


def preparar_candidatos_b(serie_b: pl.Series, config: ConfiguracionCruce) -> CandidatosB:
    lado_b = preparar_lado(serie_b, config.normalizacion)
    validos_b = indices_noposiciones_vacias(lado_b.textos)
    representante = _primera_aparicion(lado_b.id_norm_por_fila, len(lado_b.textos))
    posicion = np.full(len(lado_b.textos), -1, dtype=np.int64)
    posicion[validos_b] = np.arange(len(validos_b))
    return CandidatosB(
        opciones=[lado_b.textos[posicion] for posicion in validos_b],
        filas=representante[validos_b] if len(validos_b) else np.empty(0, dtype=np.int64),
        textos_b=a_texto(serie_b).to_list(),
        posicion_por_fila=posicion[lado_b.id_norm_por_fila],
    )


def mejores_candidatos(
    valores_a: pl.Series, serie_b: pl.Series | CandidatosB, config: ConfiguracionCruce
) -> list[tuple[int, int] | None]:
    """Para cada valor de A, la fila de B más parecida y su puntuación.

    Es para las filas que no llegaron al umbral: mostrar lo cerca que se quedaron
    ayuda a decidir si el umbral era el adecuado. Sólo se llama con las pocas
    filas de una página de la vista previa, nunca con la columna entera, así
    que la comparación principal (que descarta por debajo del umbral, y es parte
    de su rapidez) no cambia. Devuelve ``None`` para los valores vacíos.
    """
    lado_a = preparar_lado(valores_a, config.normalizacion)
    candidatos = (
        serie_b if isinstance(serie_b, CandidatosB) else preparar_candidatos_b(serie_b, config)
    )
    if len(lado_a.textos) == 0 or len(candidatos.opciones) == 0:
        return [None] * len(valores_a)

    def comparar(textos: list[str], corte: int | None) -> tuple[np.ndarray, np.ndarray]:
        matriz = process.cdist(
            textos,
            candidatos.opciones,
            scorer=ALGORITMOS[config.algoritmo],
            score_cutoff=corte,
            workers=-1,
            dtype=np.uint8,
        )
        return matriz.argmax(axis=1), matriz.max(axis=1)

    # Primero con el corte del cruce, que mira la puntuación sin redondear. Los que no
    # llegan se comparan sin él y se quedan por debajo: un 84,6 redondeado a 85 parecería
    # alcanzar un umbral de 85.
    mejor, puntuacion = comparar(lado_a.textos, config.umbral)
    lejos = np.flatnonzero(puntuacion < config.umbral)
    if len(lejos):
        mejor[lejos], sin_corte = comparar([lado_a.textos[i] for i in lejos], None)
        puntuacion[lejos] = np.minimum(sin_corte, config.umbral - 1)

    salida: list[tuple[int, int] | None] = []
    for id_norm in lado_a.id_norm_por_fila:
        if not lado_a.textos[id_norm]:
            salida.append(None)
            continue
        fila_b = int(candidatos.filas[mejor[id_norm]])
        salida.append((fila_b, int(puntuacion[id_norm])))
    return salida


MotivoSinCruce = Literal["sin_dato_a", "sin_dato_b", "exacto_distinto"]


@dataclass
class ExactosLado:
    """La columna exacta de un lado: con qué se compara cada fila y cómo se muestra."""

    claves: list[str]
    textos: list[str]


def preparar_exactos(serie: pl.Series) -> ExactosLado:
    return ExactosLado(clave_exacta(serie).to_list(), texto_para_mostrar(serie).to_list())


def motivo_sin_cruce(
    clave_a: str, clave_b: str | None, puntuacion: int | None, umbral: int, desplazada: bool
) -> MotivoSinCruce | None:
    """Por qué la columna exacta dejó sin cruce a una fila; nulo si no fue por ella.

    ``clave_b`` y ``puntuacion`` son las del candidato, el nombre más parecido de todo B.
    La fila que el uno a uno dejó sin pareja sí tenía una con el mismo dato: decir que
    no coincide sería falso.
    """
    if not clave_a:
        return "sin_dato_a"
    if desplazada or clave_b is None or puntuacion is None or puntuacion < umbral:
        return None
    if not clave_b:
        return "sin_dato_b"
    return "exacto_distinto" if clave_a != clave_b else None


def posiciones_vacias(textos: list[str]) -> np.ndarray:
    return np.fromiter(
        (posicion for posicion, texto in enumerate(textos) if not texto),
        dtype=np.int64,
        count=sum(1 for texto in textos if not texto),
    )


def construir_tabla(
    crudos_b: pl.Series,
    indice_b: np.ndarray,
    puntuacion: np.ndarray,
    cruzado: np.ndarray,
) -> pl.DataFrame:
    """Tabla ligera del cruce: una fila por fila de A."""
    total = len(indice_b)
    if len(crudos_b):
        valores_b = crudos_b.gather(np.maximum(indice_b, 0)).to_list()
    else:
        valores_b = [""] * total

    return pl.DataFrame(
        {
            "indice_a": np.arange(total, dtype=np.uint32),
            "indice_b": np.where(cruzado, indice_b, -1),
            "puntuacion": puntuacion.astype(np.uint8, copy=False),
            "estado": np.where(cruzado, ESTADO_CRUZADO, ESTADO_SIN_CRUCE),
            "valor_comparado_b": [
                valor if marca else "" for valor, marca in zip(valores_b, cruzado, strict=True)
            ],
        }
    ).with_columns(
        pl.when(pl.col("indice_b") >= 0).then(pl.col("indice_b")).otherwise(None).alias("indice_b")
    )

"""Comparar dos versiones de un archivo por una columna clave.

Sólo lee: no escribe en ninguna de las dos versiones. Reutiliza de la
consolidación la forma de normalizar la clave y de apartar las claves vacías y
repetidas, y la comparación «canónica» (fechas como fechas, sin espacios en
los extremos), pero no sus reglas de escritura: aquí una celda vaciada sí es
un cambio, y se informa de las filas añadidas y de las quitadas.

Todo va por columnas con polars: nada de bucles por fila.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import polars as pl

from errores import ColumnaInexistente, ConfiguracionInvalida
from servicios.configuraciones import forma_canonica
from servicios.consolidacion import (
    MAX_DETALLES_INCIDENCIA,
    DetalleIncidencia,
    Incidencia,
    OpcionesClave,
    indice_por_clave,
    normalizar_clave,
)
from servicios.cruce_fuzzy import CallbackProgreso
from servicios.duplicados import nombre_anadida
from servicios.normalizacion import a_texto, canonizar_par, texto_para_mostrar

registro = logging.getLogger("cruce_fuzzy.comparacion")

TIPO_RELLENO = "relleno"
TIPO_BORRADO = "borrado"
TIPO_MODIFICADO = "modificado"

INCIDENCIA_CLAVE_REPETIDA_ORIGINAL = "CLAVE_REPETIDA_ORIGINAL"
INCIDENCIA_CLAVE_REPETIDA_NUEVA = "CLAVE_REPETIDA_NUEVA"
# Filas de una versión cuya clave se repite en la otra: también quedan fuera.
INCIDENCIA_CLAVE_REPETIDA_EN_LA_OTRA = "CLAVE_REPETIDA_EN_LA_OTRA"

ORIGEN_ORIGINAL = "versión original"
ORIGEN_NUEVA = "versión nueva"


@dataclass
class Columnas:
    """Cómo se corresponden las columnas de las dos versiones."""

    # (nombre en la original, nombre en la nueva), en el orden de la nueva.
    comunes: list[tuple[str, str]]
    solo_original: list[str]
    solo_nueva: list[str]
    # Nombres que, sin mayúsculas, acentos ni signos, se repiten dentro de una
    # misma versión: no se sabe con cuál emparejarlos y no se comparan.
    chocan: list[str]


def columnas_de(original: list[str], nueva: list[str]) -> Columnas:
    """Empareja las columnas por nombre, salvo la forma (``forma_canonica``)."""

    def por_forma(nombres: list[str]) -> dict[str, list[str]]:
        grupos: dict[str, list[str]] = {}
        for nombre in nombres:
            grupos.setdefault(forma_canonica(nombre), []).append(nombre)
        return grupos

    de_original, de_nueva = por_forma(original), por_forma(nueva)
    chocan = [
        nombre
        for grupos in (de_original, de_nueva)
        for nombres in grupos.values()
        if len(nombres) > 1
        for nombre in nombres[:1]
    ]
    unicas_original = {forma: n[0] for forma, n in de_original.items() if len(n) == 1}
    unicas_nueva = {forma: n[0] for forma, n in de_nueva.items() if len(n) == 1}
    comunes = [
        (unicas_original[forma_canonica(nombre)], nombre)
        for nombre in nueva
        if forma_canonica(nombre) in unicas_original
        and unicas_nueva.get(forma_canonica(nombre)) == nombre
    ]
    emparejadas_original = {o for o, _ in comunes}
    emparejadas_nueva = {n for _, n in comunes}
    return Columnas(
        comunes=comunes,
        solo_original=[
            n
            for n in original
            if n not in emparejadas_original and forma_canonica(n) not in de_nueva
        ],
        solo_nueva=[
            n for n in nueva if n not in emparejadas_nueva and forma_canonica(n) not in de_original
        ],
        chocan=list(dict.fromkeys(chocan)),
    )


@dataclass(frozen=True)
class ConfiguracionComparacion:
    columna_clave_original: str
    columna_clave_nueva: str
    opciones_clave: OpcionesClave = field(default_factory=OpcionesClave)
    # Nombres de la versión original que no se comparan.
    columnas_excluidas: frozenset[str] = frozenset()


@dataclass
class EstadisticasComparacion:
    filas_original: int = 0
    filas_nueva: int = 0
    emparejadas: int = 0
    anadidas: int = 0
    quitadas: int = 0
    filas_con_cambios: int = 0
    celdas_cambiadas: int = 0
    rellenos: int = 0
    borrados: int = 0
    modificados: int = 0
    # (columna en la nueva, cambios), de más a menos.
    cambios_por_columna: list[tuple[str, int]] = field(default_factory=list)
    segundos_total: float = 0.0

    def como_dict(self) -> dict[str, Any]:
        datos: dict[str, Any] = dict(self.__dict__)
        datos["segundos_total"] = round(self.segundos_total, 3)
        return datos


@dataclass
class ResultadoComparacion:
    # clave, fila_original, fila_nueva, columna, tipo, antes, despues
    cambios: pl.DataFrame
    filas_anadidas: list[int]
    filas_quitadas: list[int]
    columnas: Columnas
    comparadas: list[tuple[str, str]]
    incidencias: list[Incidencia]
    estadisticas: EstadisticasComparacion
    config: ConfiguracionComparacion
    # Con qué archivos se calculó: si se vuelve a subir una versión, el
    # resultado ya no vale (lo pone y lo comprueba la ruta).
    huella: tuple[Any, ...] = ()
    # En qué fila están los nombres en la original y en la nueva, para numerar las filas
    # como se ven en Excel (lo pone la ruta).
    cabeceras: tuple[int, int] = (1, 1)


_ESQUEMA_CAMBIOS = {
    "clave": pl.String,
    "fila_original": pl.Int64,
    "fila_nueva": pl.Int64,
    "columna": pl.String,
    "tipo": pl.String,
    "antes": pl.String,
    "despues": pl.String,
}


def _indice(
    datos: pl.DataFrame,
    columna: str,
    opciones: OpcionesClave,
    origen: str,
    tipo_repetida: str,
    incidencias: list[Incidencia],
) -> tuple[pl.DataFrame, set[str]]:
    """Índice clave → fila de una versión, y las claves que se repiten en ella."""
    if columna not in datos.columns:
        raise ColumnaInexistente(f"La columna clave '{columna}' no está en la {origen}.")
    claves = normalizar_clave(datos.get_column(columna), opciones)
    no_vacias = claves.filter(claves != "")
    if datos.height > 1 and no_vacias.n_unique() <= 1:
        raise ConfiguracionInvalida(
            f"La columna clave de la {origen} tiene el mismo valor en todas las filas: "
            "no sirve para emparejar. Elija otra."
        )
    repetidas = set(no_vacias.filter(no_vacias.is_duplicated()).unique().to_list())
    originales = a_texto(datos.get_column(columna)).str.strip_chars()
    indice, _ = indice_por_clave(
        claves, originales, origen, incidencias, tipo_repetida=tipo_repetida
    )
    return indice, repetidas


def comparar_versiones(
    original: pl.DataFrame,
    nueva: pl.DataFrame,
    config: ConfiguracionComparacion,
    progreso: CallbackProgreso | None = None,
) -> ResultadoComparacion:
    """Qué filas se añadieron o quitaron y qué celdas cambiaron de una versión a otra."""
    inicio = time.perf_counter()

    def informar(fase: str, hechas: int, total: int) -> None:
        if progreso is not None:
            progreso(fase, hechas, total)

    informar("preparando", 0, 1)
    incidencias: list[Incidencia] = []
    indice_original, repetidas_original = _indice(
        original,
        config.columna_clave_original,
        config.opciones_clave,
        ORIGEN_ORIGINAL,
        INCIDENCIA_CLAVE_REPETIDA_ORIGINAL,
        incidencias,
    )
    indice_nueva, repetidas_nueva = _indice(
        nueva,
        config.columna_clave_nueva,
        config.opciones_clave,
        ORIGEN_NUEVA,
        INCIDENCIA_CLAVE_REPETIDA_NUEVA,
        incidencias,
    )
    # Una clave repetida en cualquiera de las dos queda fuera de las dos: si
    # está dos veces en la original y una en la nueva, no se sabe con cuál
    # emparejarla, y contarla como añadida o quitada sería falso.
    for indice, repetidas_en_la_otra, origen, otra in (
        (indice_original, repetidas_nueva - repetidas_original, ORIGEN_ORIGINAL, ORIGEN_NUEVA),
        (indice_nueva, repetidas_original - repetidas_nueva, ORIGEN_NUEVA, ORIGEN_ORIGINAL),
    ):
        afectadas = indice.filter(pl.col("clave").is_in(list(repetidas_en_la_otra)))
        if afectadas.height:
            recorte = afectadas.sort("fila").head(MAX_DETALLES_INCIDENCIA)
            incidencias.append(
                Incidencia(
                    tipo=INCIDENCIA_CLAVE_REPETIDA_EN_LA_OTRA,
                    origen=origen,
                    cantidad=afectadas.height,
                    detalle=(
                        f"Filas cuya clave está repetida en la {otra}: no se comparan porque "
                        "no se sabe con cuál emparejarlas."
                    ),
                    detalles=tuple(
                        DetalleIncidencia(fila=int(fila), clave=str(original))
                        for fila, original in recorte.select("fila", "original").iter_rows()
                    ),
                )
            )
    fuera = list(repetidas_original | repetidas_nueva)
    indice_original = indice_original.filter(~pl.col("clave").is_in(fuera))
    indice_nueva = indice_nueva.filter(~pl.col("clave").is_in(fuera))

    union = indice_original.select("clave", pl.col("fila").alias("fila_original")).join(
        indice_nueva.select("clave", pl.col("fila").alias("fila_nueva"), "original"),
        on="clave",
        how="full",
        coalesce=True,
    )
    quitadas = (
        union.filter(pl.col("fila_nueva").is_null()).get_column("fila_original").sort().to_list()
    )
    anadidas = (
        union.filter(pl.col("fila_original").is_null()).get_column("fila_nueva").sort().to_list()
    )
    emparejadas = union.drop_nulls(["fila_original", "fila_nueva"]).sort("fila_nueva")

    columnas = columnas_de(original.columns, nueva.columns)
    comparadas = [
        (en_original, en_nueva)
        for en_original, en_nueva in columnas.comunes
        if en_original != config.columna_clave_original
        and en_nueva != config.columna_clave_nueva
        and en_original not in config.columnas_excluidas
    ]
    posicion_en_nueva = {nombre: indice for indice, nombre in enumerate(nueva.columns)}

    filas_original = emparejadas.get_column("fila_original").to_numpy().astype(np.int64)
    filas_nueva = emparejadas.get_column("fila_nueva").to_numpy().astype(np.int64)
    base = emparejadas.select(
        pl.col("original").alias("clave"), "fila_original", "fila_nueva"
    ).with_columns(pl.col("fila_original").cast(pl.Int64), pl.col("fila_nueva").cast(pl.Int64))

    trozos: list[pl.DataFrame] = []
    for numero, (en_original, en_nueva) in enumerate(comparadas):
        informar("comparando", numero, len(comparadas))
        antes = original.get_column(en_original).gather(filas_original)
        despues = nueva.get_column(en_nueva).gather(filas_nueva)
        canon_antes, canon_despues = canonizar_par(antes, despues)
        marco = base.with_columns(
            pl.lit(en_nueva).alias("columna"),
            pl.Series("_canon_antes", canon_antes.fill_null("")),
            pl.Series("_canon_despues", canon_despues.fill_null("")),
            # Tal como venían, no en forma canónica: es lo que se lee al revisar.
            pl.Series("antes", texto_para_mostrar(antes)),
            pl.Series("despues", texto_para_mostrar(despues)),
            pl.lit(posicion_en_nueva[en_nueva]).alias("_posicion"),
        ).filter(pl.col("_canon_antes") != pl.col("_canon_despues"))
        if marco.height:
            trozos.append(
                marco.with_columns(
                    pl.when(pl.col("_canon_antes") == "")
                    .then(pl.lit(TIPO_RELLENO))
                    .when(pl.col("_canon_despues") == "")
                    .then(pl.lit(TIPO_BORRADO))
                    .otherwise(pl.lit(TIPO_MODIFICADO))
                    .alias("tipo")
                )
            )
    informar("comparando", len(comparadas), max(len(comparadas), 1))

    if trozos:
        cambios = (
            pl.concat(trozos)
            .sort("fila_nueva", "_posicion")
            .select(list(_ESQUEMA_CAMBIOS))
            .cast(_ESQUEMA_CAMBIOS)  # type: ignore[arg-type]
        )
    else:
        cambios = pl.DataFrame(schema=_ESQUEMA_CAMBIOS)

    por_columna = cambios.group_by("columna").len()
    cuenta = dict(zip(por_columna["columna"].to_list(), por_columna["len"].to_list(), strict=True))
    cambios_por_columna = sorted(
        ((nombre, cuenta[nombre]) for _, nombre in comparadas if nombre in cuenta),
        key=lambda par: (-par[1], posicion_en_nueva[par[0]]),
    )
    tipos = cambios.get_column("tipo")
    estadisticas = EstadisticasComparacion(
        filas_original=original.height,
        filas_nueva=nueva.height,
        emparejadas=emparejadas.height,
        anadidas=len(anadidas),
        quitadas=len(quitadas),
        filas_con_cambios=cambios.get_column("fila_nueva").n_unique() if cambios.height else 0,
        celdas_cambiadas=cambios.height,
        rellenos=int((tipos == TIPO_RELLENO).sum()),
        borrados=int((tipos == TIPO_BORRADO).sum()),
        modificados=int((tipos == TIPO_MODIFICADO).sum()),
        cambios_por_columna=cambios_por_columna,
        segundos_total=time.perf_counter() - inicio,
    )
    registro.info(
        "comparación: %d y %d filas, %d columnas, %d cambios, %.0f ms",
        original.height,
        nueva.height,
        len(comparadas),
        cambios.height,
        estadisticas.segundos_total * 1000,
    )
    return ResultadoComparacion(
        cambios=cambios,
        filas_anadidas=[int(fila) for fila in anadidas],
        filas_quitadas=[int(fila) for fila in quitadas],
        columnas=columnas,
        comparadas=comparadas,
        incidencias=incidencias,
        estadisticas=estadisticas,
        config=config,
    )


# ---------------------------------------------------------------------------
# Clave propuesta, tablas para la vista previa y el informe
# ---------------------------------------------------------------------------

_NOMBRE_INCIDENCIA = {
    "CLAVE_VACIA": "clave vacía",
    INCIDENCIA_CLAVE_REPETIDA_ORIGINAL: "clave repetida",
    INCIDENCIA_CLAVE_REPETIDA_NUEVA: "clave repetida",
    INCIDENCIA_CLAVE_REPETIDA_EN_LA_OTRA: "clave repetida en la otra versión",
}


# Palabras que delatan una columna clave (las mismas que usa la interfaz de
# Consolidar para proponer la suya).
_PALABRAS_CLAVE = {"id", "clave", "key", "llave", "folio", "curp", "rfc", "expediente"}
# Una clave con nombre de clave se prefiere si identifica al menos esta parte
# de las filas: un folio repetido una vez no la descarta.
_PROPORCION_CASI_UNICA = 0.9


def _nombre_de_clave(nombre: str) -> bool:
    return bool(set(forma_canonica(nombre).split()) & _PALABRAS_CLAVE)


def proponer_clave(
    columnas: Columnas,
    descripcion_original: list[dict[str, Any]],
    descripcion_nueva: list[dict[str, Any]],
    filas_original: int,
    filas_nueva: int,
) -> tuple[str | None, str | None]:
    """La columna común que mejor identifica cada fila en las dos versiones.

    Por orden: una con nombre de clave (folio, CURP…) que sea casi única; si
    no, una sin vacíos ni repetidos en ninguna versión; y, entre iguales, la
    de más valores distintos. Sin lo primero, un folio repetido una sola vez
    perdía frente a un NOMBRE único por casualidad. Es una propuesta: la
    persona la ve y la cambia.
    """
    if not columnas.comunes:
        return None, None
    de_original = {str(d["nombre"]): d for d in descripcion_original}
    de_nueva = {str(d["nombre"]): d for d in descripcion_nueva}

    def puntuacion(par: tuple[str, str]) -> tuple[bool, bool, float]:
        original, nueva = de_original.get(par[0], {}), de_nueva.get(par[1], {})

        def completa(d: dict[str, Any], filas: int) -> bool:
            return filas > 0 and d.get("unicos") == filas and d.get("no_nulos") == filas

        proporcion = min(
            int(original.get("unicos", 0)) / max(filas_original, 1),
            int(nueva.get("unicos", 0)) / max(filas_nueva, 1),
        )
        return (
            _nombre_de_clave(par[0]) and proporcion >= _PROPORCION_CASI_UNICA,
            completa(original, filas_original) and completa(nueva, filas_nueva),
            proporcion,
        )

    mejor = max(columnas.comunes, key=puntuacion)
    return mejor


def tabla_cambios(resultado: ResultadoComparacion, columna: str | None = None) -> pl.DataFrame:
    """Los cambios como se leen: una fila por celda, con números de fila de Excel."""
    cambios = resultado.cambios
    if columna is not None:
        cambios = cambios.filter(pl.col("columna") == columna)
    return cambios.select(
        pl.col("clave").alias("CLAVE"),
        pl.col("columna").alias("COLUMNA"),
        pl.col("tipo").alias("TIPO"),
        pl.col("antes").alias("ANTES"),
        pl.col("despues").alias("DESPUES"),
        (pl.col("fila_original") + resultado.cabeceras[0] + 1).alias("FILA_ORIGINAL"),
        (pl.col("fila_nueva") + resultado.cabeceras[1] + 1).alias("FILA_NUEVA"),
    )


def tabla_filas(
    datos: pl.DataFrame, filas: list[int], nombre_fila: str, *, fila_cabecera: int = 1
) -> pl.DataFrame:
    """Filas completas de una versión, con su número de fila de Excel delante.

    Si el archivo ya tenía una columna con ese nombre, la añadida lleva
    ``_DUP`` y la original no se toca.
    """
    nombre = nombre_anadida(nombre_fila, datos)
    indices = pl.Series(filas, dtype=pl.Int64)
    numeros = pl.DataFrame({nombre: indices + fila_cabecera + 1})
    return numeros.hstack(datos[indices] if filas else datos.clear())


def hojas_del_informe(
    resultado: ResultadoComparacion,
    original: pl.DataFrame,
    nueva: pl.DataFrame,
    nombres: tuple[str, str],
) -> list[tuple[str, pl.DataFrame]]:
    """Las hojas del informe de diferencias. Sólo se incluyen las que tienen
    algo, salvo el resumen, que va siempre."""
    datos = resultado.estadisticas
    config = resultado.config
    filas: list[tuple[str, str]] = [
        ("Versión original", nombres[0]),
        ("Versión nueva", nombres[1]),
        ("Columna clave", f"{config.columna_clave_original} / {config.columna_clave_nueva}"),
        ("Filas en la versión original", str(datos.filas_original)),
        ("Filas en la versión nueva", str(datos.filas_nueva)),
        ("Filas emparejadas", str(datos.emparejadas)),
        ("Filas añadidas", str(datos.anadidas)),
        ("Filas quitadas", str(datos.quitadas)),
        ("Filas con algún cambio", str(datos.filas_con_cambios)),
        ("Celdas cambiadas", str(datos.celdas_cambiadas)),
        ("Celdas rellenadas", str(datos.rellenos)),
        ("Celdas borradas", str(datos.borrados)),
        ("Celdas modificadas", str(datos.modificados)),
        ("Columnas comparadas", str(len(resultado.comparadas))),
        *[
            (f"Cambios en {columna}", str(cantidad))
            for columna, cantidad in datos.cambios_por_columna
        ],
    ]
    columnas = resultado.columnas
    if columnas.solo_original:
        filas.append(("Sólo en la versión original", ", ".join(columnas.solo_original)))
    if columnas.solo_nueva:
        filas.append(("Sólo en la versión nueva", ", ".join(columnas.solo_nueva)))
    if columnas.chocan:
        filas.append(("Con el nombre repetido (no se comparan)", ", ".join(columnas.chocan)))
    for incidencia in resultado.incidencias:
        filas.append((f"{incidencia.detalle} ({incidencia.origen})", str(incidencia.cantidad)))
    hojas = [
        (
            "Resumen",
            pl.DataFrame(
                {"DATO": [f[0] for f in filas], "VALOR": [f[1] for f in filas]},
                schema={"DATO": pl.String, "VALOR": pl.String},
            ),
        )
    ]

    cambios = tabla_cambios(resultado)
    if cambios.height:
        hojas.append(("Cambios", cambios))
    if resultado.filas_anadidas:
        anadidas = tabla_filas(
            nueva, resultado.filas_anadidas, "FILA_NUEVA", fila_cabecera=resultado.cabeceras[1]
        )
        hojas.append(("Añadidas", anadidas))
    if resultado.filas_quitadas:
        quitadas = tabla_filas(
            original,
            resultado.filas_quitadas,
            "FILA_ORIGINAL",
            fila_cabecera=resultado.cabeceras[0],
        )
        hojas.append(("Quitadas", quitadas))
    detalles = [
        (
            incidencia.origen,
            _NOMBRE_INCIDENCIA.get(incidencia.tipo, incidencia.tipo),
            detalle.clave,
            detalle.fila + resultado.cabeceras[incidencia.origen == ORIGEN_NUEVA] + 1,
        )
        for incidencia in resultado.incidencias
        for detalle in incidencia.detalles
    ]
    if detalles:
        hojas.append(
            (
                "Incidencias",
                pl.DataFrame(
                    {
                        "VERSION": [d[0] for d in detalles],
                        "TIPO": [d[1] for d in detalles],
                        "CLAVE": [d[2] for d in detalles],
                        "FILA": [d[3] for d in detalles],
                    }
                ),
            )
        )
    return hojas

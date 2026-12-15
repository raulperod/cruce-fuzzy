"""Unir varios archivos: apilar sus filas con las columnas emparejadas por nombre.

Es lo contrario de «Separar»: cada área devuelve su parte y se juntan en un
solo archivo. Sólo lee; los archivos subidos no se tocan.

* Dos columnas de archivos distintos son la misma si su nombre coincide sin
  mayúsculas, acentos, espacios ni ``_`` (``configuraciones.forma_canonica``).
  Si dentro de un mismo archivo dos columnas dan la misma forma («Nombre» y
  «NOMBRE»), no se mezclan: ésas sólo se emparejan por su nombre exacto.
* El primer archivo manda en el orden; las columnas nuevas de los demás van a
  continuación. Donde un archivo no tiene una columna, sus celdas quedan vacías.
* Si los tipos no coinciden, se busca el que no pierde nada: enteros y
  decimales → decimal; fechas y fechas con hora → fecha con hora; cualquier
  otra mezcla → texto (y se dice por qué).

Todo con expresiones de polars: nada de bucles por fila.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

import polars as pl

from servicios.configuraciones import forma_canonica
from servicios.cruce_fuzzy import CallbackProgreso
from servicios.normalizacion import texto_para_mostrar

registro = logging.getLogger("cruce_fuzzy.union")

NOMBRE_ORIGEN = "ARCHIVO"

_ENTEROS = {pl.Int8, pl.Int16, pl.Int32, pl.Int64, pl.UInt8, pl.UInt16, pl.UInt32, pl.UInt64}
_DECIMALES = {pl.Float32, pl.Float64}


@dataclass
class ColumnaUnion:
    nombre: str
    # Índice del archivo → nombre de la columna en ese archivo.
    origenes: dict[int, str] = field(default_factory=dict)
    tipo: Any = pl.String
    convertida_a_texto: bool = False
    motivo: str | None = None


@dataclass
class PlanUnion:
    columnas: list[ColumnaUnion]
    # Columna del resultado → archivos (índices) donde no está.
    faltan: dict[str, list[int]]
    # (archivo, columnas) que dentro de ese archivo dan la misma forma.
    chocan: list[tuple[int, list[str]]]


@dataclass
class ResultadoUnion:
    datos: pl.DataFrame
    nombres: list[str]
    filas_por_archivo: list[int]
    plan: PlanUnion
    nombre_origen: str | None
    segundos: float
    # Con qué archivos se calculó; lo pone y lo comprueba la ruta.
    huella: tuple[Any, ...] = ()


def tipos_utiles(marco: pl.DataFrame) -> dict[str, Any]:
    """El tipo de cada columna, o ``pl.Null`` si está vacía del todo.

    Una columna sin ningún valor (el lector la tipa como texto o como nula) no
    dice nada de su tipo, y no puede obligar a pasar a texto la misma columna
    de los demás archivos, que sí trae fechas o números.
    """
    tipos: dict[str, Any] = {}
    for nombre in marco.columns:
        serie = marco.get_column(nombre)
        vacia = serie.null_count() == serie.len() or (
            serie.dtype == pl.String and not (serie.fill_null("").str.strip_chars() != "").any()
        )
        tipos[nombre] = pl.Null if vacia else serie.dtype
    return tipos


def _categoria(tipo: Any) -> str:
    """Cómo se le dice a la persona qué hay en la columna de un archivo."""
    if tipo in _ENTEROS or tipo in _DECIMALES or isinstance(tipo, pl.Decimal):
        return "número"
    if tipo == pl.Date or isinstance(tipo, pl.Datetime) or tipo == pl.Datetime:
        return "fecha"
    if tipo == pl.Boolean:
        return "verdadero o falso"
    if tipo == pl.Time:
        return "hora"
    if tipo == pl.Duration or isinstance(tipo, pl.Duration):
        return "duración"
    return "texto"


def _tipo_comun(tipos: list[Any]) -> tuple[Any, bool]:
    """El tipo del resultado y si hubo que pasar a texto."""
    if not tipos:
        return pl.String, False
    if all(t == tipos[0] for t in tipos):
        return tipos[0], False
    if all(t in _ENTEROS or t in _DECIMALES for t in tipos):
        return (pl.Float64 if any(t in _DECIMALES for t in tipos) else pl.Int64), False
    if all(_categoria(t) == "fecha" for t in tipos):
        return pl.Datetime("us"), False
    return pl.String, True


def planificar(archivos: list[tuple[str, list[str], dict[str, Any]]]) -> PlanUnion:
    """Qué columnas tendrá el resultado y de dónde sale cada una.

    ``archivos`` va en el orden de la unión: (nombre mostrado, columnas, tipos
    de ``tipos_utiles``).
    """
    columnas: list[ColumnaUnion] = []
    por_forma: dict[str, ColumnaUnion] = {}
    por_nombre: dict[str, ColumnaUnion] = {}
    chocan: list[tuple[int, list[str]]] = []

    for indice, (_, nombres, _) in enumerate(archivos):
        formas: dict[str, list[str]] = {}
        for nombre in nombres:
            formas.setdefault(forma_canonica(nombre), []).append(nombre)
        for repetidas in formas.values():
            if len(repetidas) > 1:
                chocan.append((indice, repetidas))

        for nombre in nombres:
            forma = forma_canonica(nombre)
            # Ambigua: dos columnas del archivo con la misma forma, o un nombre
            # hecho sólo de signos («#», «-»), cuya forma vacía no dice nada.
            # Ésas sólo se emparejan por el nombre exacto.
            ambigua = len(formas[forma]) > 1 or not forma
            columna = None
            # Primero el nombre exacto, después la forma: así una columna que
            # en otro archivo chocaba no se va con la de nombre sólo parecido.
            candidata = por_nombre.get(nombre)
            if candidata is not None and indice not in candidata.origenes:
                columna = candidata
            if columna is None and not ambigua:
                candidata = por_forma.get(forma)
                if candidata is not None and indice not in candidata.origenes:
                    columna = candidata
            if columna is None:
                columna = ColumnaUnion(nombre=nombre)
                columnas.append(columna)
                por_nombre.setdefault(nombre, columna)
            columna.origenes[indice] = nombre
            if not ambigua:
                por_forma.setdefault(forma, columna)

    for columna in columnas:
        presentes = [
            (indice, archivos[indice][2].get(nombre, pl.Null))
            for indice, nombre in columna.origenes.items()
        ]
        utiles = [(indice, tipo) for indice, tipo in presentes if tipo != pl.Null]
        columna.tipo, columna.convertida_a_texto = _tipo_comun([t for _, t in utiles])
        if columna.convertida_a_texto:
            # El motivo nombra el archivo cuyo contenido no casa con el del
            # primero. Si todos son de la misma clase (p. ej. dos números de
            # tipos que no se mezclan), se dice así en vez de fallar.
            tipo_primero = utiles[0][1]
            distinto = next(
                (
                    (indice, tipo)
                    for indice, tipo in utiles
                    if _categoria(tipo) != _categoria(tipo_primero)
                ),
                None,
            )
            if distinto is None:
                columna.motivo = "los tipos no coinciden entre archivos"
            else:
                columna.motivo = f"en {archivos[distinto[0]][0]} es {_categoria(distinto[1])}"

    faltan = {
        columna.nombre: [i for i in range(len(archivos)) if i not in columna.origenes]
        for columna in columnas
        if len(columna.origenes) < len(archivos)
    }
    return PlanUnion(columnas=columnas, faltan=faltan, chocan=chocan)


def _convertir(serie: pl.Series, columna: ColumnaUnion) -> pl.Series:
    if columna.tipo == pl.String:
        if serie.dtype == pl.String:
            return serie
        # Las fechas sin microsegundos; los nulos siguen siendo nulos.
        texto = texto_para_mostrar(serie)
        return pl.select(
            pl.when(serie.is_null()).then(None).otherwise(texto).alias(serie.name)
        ).to_series()
    return serie.cast(columna.tipo, strict=False)


def unir(
    datos: list[pl.DataFrame],
    nombres: list[str],
    plan: PlanUnion,
    con_origen: bool = True,
    progreso: CallbackProgreso | None = None,
) -> ResultadoUnion:
    """Apila los archivos según el plan, en su orden."""
    inicio = time.perf_counter()
    nombres_resultado = [columna.nombre for columna in plan.columnas]
    nombre_origen = None
    if con_origen:
        # Un nombre que no se confunda con ninguna columna, tampoco salvo la
        # forma («Archivo»): ARCHIVO, ARCHIVO_DUP, ARCHIVO_2…
        ocupadas = {forma_canonica(nombre) for nombre in nombres_resultado}
        candidatos = [NOMBRE_ORIGEN, f"{NOMBRE_ORIGEN}_DUP"] + [
            f"{NOMBRE_ORIGEN}_{numero}" for numero in range(2, len(nombres_resultado) + 3)
        ]
        nombre_origen = next(c for c in candidatos if forma_canonica(c) not in ocupadas)

    trozos: list[pl.DataFrame] = []
    for indice, marco in enumerate(datos):
        if progreso is not None:
            progreso("uniendo", indice, len(datos))
        series = []
        for columna in plan.columnas:
            origen = columna.origenes.get(indice)
            if origen is None:
                serie = pl.repeat(None, marco.height, dtype=columna.tipo, eager=True).alias(
                    columna.nombre
                )
            else:
                serie = _convertir(marco.get_column(origen), columna).alias(columna.nombre)
            series.append(serie)
        if nombre_origen is not None:
            series.append(
                pl.repeat(nombres[indice], marco.height, dtype=pl.String, eager=True).alias(
                    nombre_origen
                )
            )
        trozos.append(pl.DataFrame(series))
    if progreso is not None:
        progreso("uniendo", len(datos), len(datos))

    unido = pl.concat(trozos, how="vertical") if trozos else pl.DataFrame()
    resultado = ResultadoUnion(
        datos=unido,
        nombres=list(nombres),
        filas_por_archivo=[marco.height for marco in datos],
        plan=plan,
        nombre_origen=nombre_origen,
        segundos=time.perf_counter() - inicio,
    )
    registro.info(
        "unión: %d archivos, %d filas, %d columnas, %.0f ms",
        len(datos),
        unido.height,
        unido.width,
        resultado.segundos * 1000,
    )
    return resultado

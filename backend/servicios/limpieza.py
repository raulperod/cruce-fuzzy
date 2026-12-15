"""Limpiar columnas de texto: espacios, acentos y mayúsculas.

Sólo lee: devuelve qué cambiaría en cada celda y las columnas ya limpias; no
escribe nada. El orden es siempre el mismo —espacios, acentos, mayúsculas— para
que el resultado no dependa de cómo se combinen las opciones.

Todo con expresiones de polars: nada de bucles por fila. El único bucle es el
de las columnas pedidas (30 como máximo).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Literal

import polars as pl

from config import ajustes
from errores import ConfiguracionInvalida

registro = logging.getLogger("cruce_fuzzy.limpieza")

# Caracteres del área privada de Unicode: no aparecen en datos reales, y sirven
# para que la ñ sobreviva a la descomposición que separa los acentos.
_MARCA_ENIE_MINUSCULA = ""
_MARCA_ENIE_MAYUSCULA = ""
# En el Título, para que el espacio duro separe palabras sin perderse.
_MARCA_ESPACIO_DURO = ""
_ESPACIO_DURO = "\u00a0"

# Cómo escribe el lector un booleano de Excel dentro de una columna mezclada.
_BOOLEANOS_DE_EXCEL = ["true", "false"]

_ENTEROS = {pl.Int8, pl.Int16, pl.Int32, pl.Int64, pl.UInt8, pl.UInt16, pl.UInt32, pl.UInt64}
_DECIMALES = {pl.Float32, pl.Float64}


@dataclass(frozen=True)
class OpcionesLimpieza:
    espacios: bool = True
    mayusculas: Literal["sin_cambio", "mayusculas", "minusculas", "titulo"] = "sin_cambio"
    quitar_acentos: bool = False
    conservar_enie: bool = True

    @property
    def hace_algo(self) -> bool:
        return self.espacios or self.quitar_acentos or self.mayusculas != "sin_cambio"


@dataclass(frozen=True)
class ColumnaALimpiar:
    nombre: str
    opciones: OpcionesLimpieza


@dataclass
class ResumenColumna:
    nombre: str
    cambian: int
    quedan_vacias: int
    # (antes, después) de los primeros valores distintos que cambian; después
    # nulo significa que la celda queda vacía.
    ejemplos: list[tuple[str, str | None]]


@dataclass
class ResultadoLimpieza:
    columnas: list[ResumenColumna]
    # fila (UInt32), columna (Enum), antes, despues (nulo = queda vacía).
    cambios: pl.DataFrame
    # Las columnas pedidas ya limpias, todas las filas, en el orden del archivo.
    limpias: pl.DataFrame


def motivo_no_limpiable(tipo: pl.DataType) -> str | None:
    """Por qué una columna no se puede limpiar, o ``None`` si es de texto."""
    if tipo == pl.String:
        return None
    if tipo in _ENTEROS or tipo in _DECIMALES:
        return "es de números"
    if tipo in (pl.Date, pl.Datetime, pl.Time, pl.Duration):
        return "es de fechas"
    if tipo == pl.Boolean:
        return "es de verdadero o falso"
    if tipo == pl.Null:
        return "no tiene texto"
    return "no es texto"


def expresion_limpieza(columna: str, opciones: OpcionesLimpieza) -> pl.Expr:
    """La limpieza de una columna de texto, con el mismo nombre que la original."""
    expresion = pl.col(columna)
    if opciones.espacios:
        expresion = expresion.str.replace_all(r"\s+", " ").str.strip_chars()
        expresion = pl.when(expresion == "").then(None).otherwise(expresion)
    if opciones.quitar_acentos:
        if opciones.conservar_enie:
            expresion = expresion.str.replace_all("ñ", _MARCA_ENIE_MINUSCULA, literal=True)
            expresion = expresion.str.replace_all("Ñ", _MARCA_ENIE_MAYUSCULA, literal=True)
        expresion = expresion.str.normalize("NFD").str.replace_all(r"\p{Mn}", "")
        if opciones.conservar_enie:
            expresion = expresion.str.replace_all(_MARCA_ENIE_MINUSCULA, "ñ", literal=True)
            expresion = expresion.str.replace_all(_MARCA_ENIE_MAYUSCULA, "Ñ", literal=True)
    if opciones.mayusculas == "mayusculas":
        expresion = expresion.str.to_uppercase()
    elif opciones.mayusculas == "minusculas":
        expresion = expresion.str.to_lowercase()
    elif opciones.mayusculas == "titulo":
        # Se parte por espacios simples: si no se pidió limpiar espacios, los
        # dobles se conservan como palabras vacías, y la posición se cuenta sólo
        # entre las que no lo son. La primera palabra siempre lleva mayúscula,
        # aunque sea una partícula («De la O»). El espacio duro también separa
        # palabras: se parte por él dejando una marca al principio de la
        # siguiente, que después vuelve a ser el espacio duro. Una palabra que
        # empieza por número se queda en minúscula («5ta», «1er»).
        palabra = pl.element()
        sin_marca = palabra.str.strip_chars_start(_MARCA_ESPACIO_DURO)
        posicion = (sin_marca != "").cum_sum()
        expresion = (
            expresion.str.to_lowercase()
            .str.replace_all(_ESPACIO_DURO, " " + _MARCA_ESPACIO_DURO, literal=True)
            .str.split(" ")
            .list.eval(
                pl.when(sin_marca.is_in(list(ajustes.particulas_titulo)) & (posicion > 1))
                .then(palabra)
                .when(sin_marca.str.contains(r"^\d"))
                .then(palabra)
                .otherwise(palabra.str.to_titlecase())
            )
            .list.join(" ")
            .str.replace_all(" " + _MARCA_ESPACIO_DURO, _ESPACIO_DURO, literal=True)
        )
    return expresion.alias(columna)


def _validar(datos: pl.DataFrame, columnas: list[ColumnaALimpiar]) -> None:
    if not columnas:
        raise ConfiguracionInvalida("Elija al menos una columna para limpiar.")
    vistas: set[str] = set()
    for columna in columnas:
        if columna.nombre not in datos.columns:
            raise ConfiguracionInvalida(
                f"La columna «{columna.nombre}» ya no está en el archivo. "
                "Vuelva a elegir las columnas."
            )
        if columna.nombre in vistas:
            raise ConfiguracionInvalida(
                f"La columna «{columna.nombre}» está elegida más de una vez."
            )
        vistas.add(columna.nombre)
        motivo = motivo_no_limpiable(datos.schema[columna.nombre])
        if motivo is not None:
            raise ConfiguracionInvalida(
                f"La columna «{columna.nombre}» no se puede limpiar porque {motivo}."
            )
        if not columna.opciones.hace_algo:
            raise ConfiguracionInvalida(
                f"A la columna «{columna.nombre}» no se le pidió ninguna limpieza."
            )


def limpiar(
    datos: pl.DataFrame, columnas: list[ColumnaALimpiar], desde_excel: bool = False
) -> ResultadoLimpieza:
    """Calcula qué cambia en cada columna pedida, sin tocar ``datos``.

    Con ``desde_excel``, los valores que son exactamente «true» o «false» (como
    el lector escribe un verdadero/falso de Excel en una columna mezclada) no
    cambian: en el libro la celda es un booleano, no un texto que se pueda pasar
    a mayúsculas. Coste aceptado: un texto escrito a mano exactamente «true» o
    «false» en minúsculas tampoco se cambia. En un CSV todo es texto y no se usa.
    """
    _validar(datos, columnas)
    inicio = time.perf_counter()
    tipo_columna = pl.Enum([c.nombre for c in columnas])
    por_nombre = {c.nombre: c for c in columnas}

    # En el orden del archivo, no en el de la petición.
    expresiones = [
        expresion_limpieza(n, por_nombre[n].opciones) for n in datos.columns if n in por_nombre
    ]
    if desde_excel:
        expresiones = [
            pl.when(pl.col(n).is_in(_BOOLEANOS_DE_EXCEL))
            .then(pl.col(n))
            .otherwise(expresion)
            .alias(n)
            for n, expresion in zip(
                (n for n in datos.columns if n in por_nombre), expresiones, strict=True
            )
        ]
    limpias = datos.select(expresiones)

    resumenes: list[ResumenColumna] = []
    partes: list[pl.DataFrame] = []
    for columna in columnas:
        cambios = (
            pl.DataFrame({"antes": datos[columna.nombre], "despues": limpias[columna.nombre]})
            .with_row_index("fila")
            .filter(pl.col("antes").is_not_null() & pl.col("antes").ne_missing(pl.col("despues")))
            .with_columns(pl.lit(columna.nombre, dtype=tipo_columna).alias("columna"))
            .select("fila", "columna", "antes", "despues")
        )
        ejemplos = cambios.unique(subset="antes", keep="first", maintain_order=True).head(
            ajustes.ejemplos_limpieza
        )
        resumenes.append(
            ResumenColumna(
                nombre=columna.nombre,
                cambian=cambios.height,
                quedan_vacias=cambios["despues"].null_count(),
                ejemplos=list(zip(ejemplos["antes"], ejemplos["despues"], strict=True)),
            )
        )
        partes.append(cambios)

    resultado = ResultadoLimpieza(columnas=resumenes, cambios=pl.concat(partes), limpias=limpias)
    registro.info(
        "Limpieza: %d filas, %d columnas, %d celdas cambian, %d ms",
        datos.height,
        len(columnas),
        resultado.cambios.height,
        round((time.perf_counter() - inicio) * 1000),
    )
    return resultado

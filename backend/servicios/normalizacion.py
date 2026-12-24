"""Normalización de texto previa a la comparación difusa.

Todas las operaciones se expresan como expresiones de polars para que se
apliquen de forma vectorizada sobre la serie completa. El cruce las aplica
únicamente sobre los valores *únicos* de cada columna, no sobre todas las filas.
"""

from __future__ import annotations

from dataclasses import dataclass

import polars as pl

from servicios.abreviaturas import Equivalencia, antes_de_limpiar, tabla

# Marcas diacríticas combinantes que deja la descomposición NFD.
_DIACRITICOS = r"[\u0300-\u036f]"
# Todo lo que no sea letra, número o espacio se considera puntuación.
_PUNTUACION = r"[^\p{L}\p{N}\s]"
_ESPACIOS = r"\s+"


@dataclass(frozen=True)
class OpcionesNormalizacion:
    """Pasos de normalización aplicables antes de comparar."""

    minusculas: bool = True
    quitar_acentos: bool = True
    colapsar_espacios: bool = True
    quitar_puntuacion: bool = True
    # Comparar cada abreviatura conocida como su palabra completa (``abreviaturas.py``).
    abreviaturas: bool = False
    equivalencias: tuple[Equivalencia, ...] = ()


def expresion_normalizacion(
    columna: pl.Expr, opciones: OpcionesNormalizacion | None = None
) -> pl.Expr:
    """Devuelve la expresión polars que normaliza ``columna``.

    El orden es deliberado: primero se baja a minúsculas, después se quitan los
    acentos (``MUÑOZ`` → ``munoz``), la puntuación se sustituye por un espacio
    (``MARÍA-JOSÉ`` → ``maria jose``, no ``mariajose``) y por último se colapsan
    los espacios sobrantes.
    """
    opciones = opciones or OpcionesNormalizacion()
    expr = columna.cast(pl.String).fill_null("")

    if opciones.minusculas:
        expr = expr.str.to_lowercase()
    if opciones.quitar_acentos:
        expr = expr.str.normalize("NFD").str.replace_all(_DIACRITICOS, "")
    if opciones.quitar_puntuacion:
        expr = expr.str.replace_all(_PUNTUACION, " ")
    if opciones.colapsar_espacios:
        expr = expr.str.replace_all(_ESPACIOS, " ")
    return expr.str.strip_chars()


def normalizar_serie(serie: pl.Series, opciones: OpcionesNormalizacion | None = None) -> pl.Series:
    """Normaliza una serie completa y devuelve una serie de texto."""
    if opciones is not None and opciones.abreviaturas:
        serie = serie.cast(pl.String)
        for patron, nuevo in antes_de_limpiar(opciones.equivalencias):
            serie = serie.str.replace_all(patron, nuevo)
    marco = serie.rename("valor").to_frame()
    resultado = marco.select(expresion_normalizacion(pl.col("valor"), opciones)).to_series()
    if opciones is not None and opciones.abreviaturas:
        resultado = _con_palabras_completas(resultado, opciones)
    return resultado.rename(serie.name or "valor")


def _con_palabras_completas(textos: pl.Series, opciones: OpcionesNormalizacion) -> pl.Series:
    """Cada abreviatura conocida, por su palabra completa. Sólo palabras enteras."""
    cambios = tabla(opciones.equivalencias)
    palabra = pl.element()
    if opciones.minusculas and opciones.quitar_acentos and opciones.quitar_puntuacion:
        nueva = palabra.replace(list(cambios), list(cambios.values()))
    else:
        # Las palabras no están en su forma comparable: se reconocen por ella. Y la palabra
        # completa del otro lado se lleva a la misma forma que se pone aquí.
        completas = {una: una for valor in cambios.values() for una in valor.split()}
        cambios = completas | cambios
        forma = expresion_normalizacion(palabra)
        nueva = pl.coalesce(
            forma.replace_strict(list(cambios), list(cambios.values()), default=None), palabra
        )
    return textos.str.split(" ").list.eval(nueva).list.join(" ")


def normalizar_texto(valor: str | None, opciones: OpcionesNormalizacion | None = None) -> str:
    """Normaliza un único valor. Pensado para pruebas y casos sueltos."""
    return normalizar_serie(pl.Series("valor", [valor], dtype=pl.String), opciones)[0]


def a_texto(serie: pl.Series) -> pl.Series:
    """Convierte cualquier serie a texto de forma predecible.

    Los flotantes cuyos valores son todos enteros se convierten a entero antes
    de pasar a texto, para que un identificador leído de Excel como ``1234.0``
    se compare como ``1234``.
    """
    if serie.dtype == pl.String:
        return serie.fill_null("")

    if serie.dtype in (pl.Float32, pl.Float64):
        sin_nulos = serie.drop_nulls()
        finitos = sin_nulos.filter(sin_nulos.is_finite())
        enteros = len(finitos) > 0 and bool((finitos == finitos.round(0)).all())
        maximo = finitos.abs().max()
        # 2**53 es el mayor entero que un flotante representa sin perder precisión.
        if enteros and isinstance(maximo, int | float) and float(maximo) < 2**53:
            serie = serie.cast(pl.Int64, strict=False)

    return serie.cast(pl.String, strict=False).fill_null("")


# ---------------------------------------------------------------------------
# Texto comparable (usado por la consolidación)
# ---------------------------------------------------------------------------

_FORMATOS_FECHA = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d")


def _es_temporal(tipo: pl.DataType) -> bool:
    return tipo in (pl.Date, pl.Datetime, pl.Time) or isinstance(tipo, pl.Datetime)


def _fecha_a_texto(serie: pl.Series) -> pl.Series:
    """Fecha en ISO, sin la hora cuando es medianoche.

    Valor a valor: decidirlo para toda la columna hacía que una sola fecha con
    hora pusiera la hora a todas, y entonces ninguna coincidía con la otra
    versión, que las tenía sin hora.
    """
    if serie.dtype == pl.Date:
        return serie.dt.strftime("%Y-%m-%d").fill_null("")
    if serie.dtype == pl.Time:
        return serie.dt.strftime("%H:%M:%S").fill_null("")
    valor = pl.col("valor")
    medianoche = (valor.dt.hour() + valor.dt.minute() + valor.dt.second()) == 0
    return (
        serie.rename("valor")
        .to_frame()
        .select(
            pl.when(medianoche)
            .then(valor.dt.strftime("%Y-%m-%d"))
            .otherwise(valor.dt.strftime("%Y-%m-%d %H:%M:%S"))
            .fill_null("")
        )
        .to_series()
    )


# Lo que entrega el lector cuando una columna de fechas tiene alguna celda
# escrita como texto: toda la columna pasa a texto y las fechas de verdad
# llegan así.
_FORMATOS_FECHA_HORA = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S%.f")


def _leer_fechas(texto: pl.Series, con_hora: tuple[str, ...] = _FORMATOS_FECHA_HORA) -> pl.Series:
    """Cada texto leído como fecha en el primer formato que encaje; nulo si en ninguno.

    Se conserva la hora: quitársela hacía que «2026-01-01 09:00:00» igualase a
    una fecha sin hora (un cambio real oculto) y no a la misma con hora (un
    cambio falso, que Consolidar habría escrito encima de la fecha).
    """
    candidatas = [
        texto.str.to_date(formato, strict=False).cast(pl.Datetime("us"))
        for formato in _FORMATOS_FECHA
    ] + [texto.str.to_datetime(formato, strict=False, time_unit="us") for formato in con_hora]
    return pl.select(pl.coalesce(candidatas)).to_series()


def _texto_a_fecha(serie: pl.Series) -> pl.Series | None:
    """Intenta leer una columna de texto como fechas. None si no encaja.

    Cada valor puede venir en un formato distinto: en una columna mixta, la
    mayoría llega como «2026-10-01 00:00:00» y la escrita a mano como
    «06/10/2026». Exigir un único formato para toda la columna hacía que no
    se reconociera ninguna, y cada fecha salía como un cambio falso.
    """
    texto = a_texto(serie).str.strip_chars()
    if not (texto != "").any():
        return None
    convertida = _leer_fechas(texto)
    if convertida.filter(texto != "").null_count() > 0:
        return None
    return _fecha_a_texto(convertida)


def _decimal_a_texto(serie: pl.Series) -> pl.Series:
    """Cada decimal entero como entero («5.0» → «5»), valor a valor.

    ``a_texto`` lo decide para toda la columna (es lo que conviene al cruce),
    pero al comparar dos versiones un solo decimal con fracción hacía que
    «5.0» de un lado y «5» del otro salieran como un cambio.
    """
    valor = pl.col("valor")
    entero = valor.is_finite() & (valor == valor.round(0)) & (valor.abs() < 2**53)
    return (
        serie.rename("valor")
        .to_frame()
        .select(
            pl.when(entero)
            .then(valor.cast(pl.Int64).cast(pl.String))
            .otherwise(valor.cast(pl.String))
            .fill_null("")
        )
        .to_series()
    )


def a_texto_canonico(serie: pl.Series) -> pl.Series:
    """Forma textual estable de una columna, para comparar dos versiones."""
    if _es_temporal(serie.dtype):
        return _fecha_a_texto(serie)
    if serie.dtype in (pl.Float32, pl.Float64):
        return _decimal_a_texto(serie)
    return a_texto(serie).str.strip_chars()


# Lo que se escribe para decir que no hay dato. Sólo formas que no pueden ser un valor:
# «NA» o «SD» sin barra podrían ser una clave, «0» o «000» un número y «+» un Rh.
_RELLENOS = (
    "s/d",
    "n/d",
    "n/a",
    "s/n",
    "sin dato",
    "sin datos",
    "sin fecha",
    "no aplica",
    "no disponible",
    "null",
)
# Las otras formas en que los sistemas escriben la fecha con hora. Sólo para la columna
# exacta: en Comparar y Consolidar cambiarían qué cuenta como un cambio.
_MAS_FORMATOS_FECHA_HORA = (
    *_FORMATOS_FECHA_HORA,
    *(
        f"{fecha} {hora}"
        for fecha in _FORMATOS_FECHA
        for hora in ("%H:%M:%S", "%H:%M", "%I:%M:%S %p", "%I:%M %p")
    ),
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M",
)
# «a. m.», «a.m.» o «AM», también con el espacio duro que pone Windows.
_MANANA_O_TARDE = r"\s*([ap])\.?\s*m\.?$"
_FECHA_DE_CEROS = r"^0{1,4}[-/]0{1,2}[-/]0{1,4}( 0{1,2}:00(:00)?)?$"
_SOLO_RAYAS_O_PUNTOS = r"^[-–—_.? ]*$"


def clave_exacta(serie: pl.Series) -> pl.Series:
    """El valor con el que se compara una columna que tiene que coincidir exacta, en
    Cruzar y en Encontrar duplicados, sin nulos; «» es «sin dato»: vacío o un relleno
    («S/D», «N/A», «-», «00/00/0000»). Dos rellenos no son el mismo dato, y tomarlos
    por tal juntaría a dos homónimos.

    Las fechas se leen valor a valor, no la columna entera como en ``canonizar_par``:
    una sola celda ilegible dejaría sin leer todas las demás y ninguna coincidiría con
    las fechas de Excel del otro archivo. La ilegible se queda como texto.
    """
    texto = a_texto_canonico(serie)
    if serie.dtype != pl.String or len(texto) == 0:
        return texto.fill_null("").str.to_lowercase()
    minusculas = texto.str.to_lowercase()
    fechas = _fechas_por_valor(texto)
    return pl.select(
        pl.when(_es_relleno(minusculas))
        .then(pl.lit(""))
        .when(fechas.is_not_null())
        .then(_fecha_a_texto(fechas))
        .otherwise(minusculas)
    ).to_series()


def _es_relleno(minusculas: pl.Series) -> pl.Series:
    """Lo que se escribe para decir que no hay dato, y la celda vacía."""
    return (
        minusculas.is_in(_RELLENOS)
        | minusculas.str.contains(_FECHA_DE_CEROS)
        | minusculas.str.contains(_SOLO_RAYAS_O_PUNTOS)
    )


def _fechas_por_valor(texto: pl.Series) -> pl.Series:
    """Cada texto como fecha, con todos los formatos de la columna exacta; nulo si no lo es."""
    if texto.str.contains(":", literal=True).any():
        fechas = _leer_fechas(
            texto.str.to_lowercase().str.replace(_MANANA_O_TARDE, " ${1}m").str.to_uppercase(),
            _MAS_FORMATOS_FECHA_HORA,
        )
    else:
        fechas = _leer_fechas(texto)
    # Con el año de una o dos cifras no se sabe en qué extremo está: «05-03-12» y
    # «12/03/05» se leerían como la misma fecha, y son dos.
    con_ano_entero = (fechas.dt.year() >= 1000).fill_null(False)
    return pl.select(pl.when(con_ano_entero).then(fechas)).to_series()


def sin_dato(serie: pl.Series) -> pl.Series:
    """Qué celdas no tienen dato, con el criterio de ``clave_exacta`` y sin leer fechas."""
    texto = a_texto_canonico(serie).fill_null("")
    return _es_relleno(texto.str.to_lowercase()) if serie.dtype == pl.String else texto == ""


def fechas_de(serie: pl.Series) -> pl.Series:
    """Cada valor como fecha con hora, leído como en ``clave_exacta``; nulo si no lo es."""
    if serie.dtype == pl.Date or isinstance(serie.dtype, pl.Datetime):
        return serie.cast(pl.Datetime("us"))
    if serie.dtype != pl.String or len(serie) == 0:
        return pl.Series(serie.name, [None] * len(serie), dtype=pl.Datetime("us"))
    return _fechas_por_valor(serie.fill_null("").str.strip_chars())


def texto_para_mostrar(serie: pl.Series) -> pl.Series:
    """El valor como se lee en un informe: las fechas sin microsegundos (y sin
    la hora si es medianoche); el resto, tal como venía."""
    if _es_temporal(serie.dtype):
        return _fecha_a_texto(serie)
    return a_texto(serie)


def canonizar_par(base: pl.Series, nueva: pl.Series) -> tuple[pl.Series, pl.Series]:
    """Lleva dos columnas a una forma comparable entre sí.

    Si una de las dos es una fecha, se intenta interpretar la otra también como
    fecha: así ``2026-09-01`` guardada como fecha y ``01/09/2026`` escrita a
    mano no aparecen como un cambio que en realidad no existe.
    """
    if _es_temporal(base.dtype) and not _es_temporal(nueva.dtype):
        convertida = _texto_a_fecha(nueva)
        if convertida is not None:
            return _fecha_a_texto(base), convertida
    if _es_temporal(nueva.dtype) and not _es_temporal(base.dtype):
        convertida = _texto_a_fecha(base)
        if convertida is not None:
            return convertida, _fecha_a_texto(nueva)
    return a_texto_canonico(base), a_texto_canonico(nueva)

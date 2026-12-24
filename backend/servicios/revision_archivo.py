"""«Revisar un archivo»: qué celdas parecen mal capturadas, y por qué.

Sólo señala: no corrige nada. Cada columna se revisa sobre sus valores distintos, así que un
valor repetido miles de veces se mira una. Hay dos niveles: ``error``, lo que no puede ser
correcto, y ``confirmar``, lo que es raro pero a veces legítimo. Ante la duda, ``confirmar``:
acusar de error a un dato bueno haría que se dejara de leer el informe.
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, fields
from types import MappingProxyType
from typing import Literal

import polars as pl

from config import ajustes
from errores import ColumnaInexistente, ConfiguracionInvalida
from servicios.claves_oficiales import (
    motivos_curp,
    motivos_rfc,
    nacimiento_de_curp,
    nombre_cuadra,
    nombre_junto_cuadra,
)
from servicios.normalizacion import a_texto, fechas_de, sin_dato, texto_para_mostrar

TipoRevision = Literal["curp", "rfc", "fecha", "correo", "telefono", "cp"]
Nivel = Literal["error", "confirmar"]
Progreso = Callable[[str, int, int], None]

# Hasta cuántas filas se nombran al decir dónde está repetido un valor.
MAX_FILAS_NOMBRADAS = 20
_PASO_PROGRESO = 5_000

# Cada motivo, con su nivel y lo que se le dice a la persona. ``{detalle}`` y ``{otra}`` se
# sustituyen al explicarlo.
_MOTIVOS: Mapping[str, tuple[Nivel, str]] = MappingProxyType(
    {
        "curp_longitud": ("error", "La CURP no tiene 18 caracteres."),
        "curp_estructura": (
            "error",
            "La CURP tiene letras, números o signos donde no van.",
        ),
        "curp_fecha": ("error", "La fecha que lleva la CURP no existe."),
        "curp_futura": ("error", "La fecha que lleva la CURP todavía no llega."),
        "curp_entidad": ("error", "La entidad que lleva la CURP no existe."),
        "curp_entidad_desconocida": ("confirmar", "La CURP no dice en qué entidad nació (XX)."),
        "curp_homonimia": ("confirmar", "El penúltimo carácter de la CURP no es habitual."),
        "curp_digito": (
            "confirmar",
            "El último número de la CURP no cuadra con los demás: puede haber un error de captura.",
        ),
        "rfc_longitud": ("error", "El RFC no tiene 13 caracteres (persona) ni 12 (empresa)."),
        "rfc_estructura": ("error", "El RFC tiene letras, números o signos donde no van."),
        "rfc_fecha": ("error", "La fecha que lleva el RFC no existe."),
        "rfc_generico": ("confirmar", "Es un RFC genérico, no el de una persona o empresa."),
        "rfc_separadores": ("confirmar", "El RFC está escrito con guiones o espacios."),
        "rfc_digito": (
            "confirmar",
            "El último carácter del RFC no cuadra con los demás: puede haber un error de captura.",
        ),
        "fecha_ilegible": (
            "error",
            "No se entiende como fecha, o no existe. Se lee como día/mes/año.",
        ),
        "fecha_futura": ("error", "La fecha todavía no llega."),
        "fecha_fuera": ("error", "La fecha está fuera del rango pedido ({detalle})."),
        "fecha_ano_corto": ("confirmar", "El año no está completo: no se sabe de qué siglo es."),
        "correo": ("error", "No tiene la forma de un correo (nombre@dominio.mx)."),
        "telefono": ("error", "No es un teléfono de 10 dígitos."),
        "telefono_varios": ("error", "Hay más de un teléfono en la celda."),
        "telefono_extension": ("confirmar", "El teléfono lleva extensión."),
        "telefono_iguales": ("confirmar", "El teléfono repite el mismo dígito: parece de relleno."),
        "cp": ("error", "El código postal no tiene 5 dígitos, o no existe."),
        "cp_corto": (
            "confirmar",
            "El código postal tiene 4 dígitos: Excel pudo quitarle el cero inicial.",
        ),
        "vacia": ("error", "Falta el dato, y esta columna es obligatoria."),
        "repetida": ("error", "El mismo valor está también en la fila {detalle}."),
        "no_es_nacimiento": ("error", "La fecha de la CURP no coincide con «{otra}»."),
        "no_es_sexo": ("error", "El sexo de la CURP no coincide con «{otra}»."),
        "no_es_rfc": ("confirmar", "La CURP y «{otra}» no parecen de la misma persona."),
        "no_es_nombre": ("confirmar", "Las letras de la CURP no coinciden con «{otra}»."),
    }
)
NIVEL_DE: Mapping[str, Nivel] = MappingProxyType(
    {motivo: nivel for motivo, (nivel, _) in _MOTIVOS.items()}
)
ESQUEMA = {
    "fila": pl.UInt32,
    "columna": pl.String,
    "otra_columna": pl.String,
    "nivel": pl.String,
    "motivo": pl.String,
    "detalle": pl.String,
}


@dataclass(frozen=True)
class ColumnaARevisar:
    nombre: str
    revision: TipoRevision | None = None
    obligatoria: bool = False
    sin_repetir: bool = False
    # Sólo para las fechas; los dos extremos entran.
    desde: dt.date | None = None
    hasta: dt.date | None = None
    permitir_futuras: bool = False

    @property
    def pide_algo(self) -> bool:
        return self.revision is not None or self.obligatoria or self.sin_repetir


@dataclass(frozen=True)
class Comparacion:
    """Con qué columnas de la misma fila se compara la CURP. Con ``nombre`` solo, lleva
    los apellidos dentro; con ``paterno`` y sin ``materno``, ``paterno`` lleva los dos."""

    curp: str
    nacimiento: str | None = None
    sexo: str | None = None
    rfc: str | None = None
    nombre: str | None = None
    paterno: str | None = None
    materno: str | None = None

    def columnas(self) -> list[str]:
        valores = (getattr(self, campo.name) for campo in fields(self))
        return [valor for valor in valores if valor is not None]


@dataclass
class ResultadoRevision:
    # Una fila por problema (``ESQUEMA``), por fila del archivo y, dentro, por columna: los
    # primeros que caben en una hoja de Excel (``max_filas_excel``).
    problemas: pl.DataFrame
    # Cuántos hay de cada uno (columna, motivo, nivel, cuantos), contándolos todos.
    cuentas: pl.DataFrame
    filas_con_problema: int
    # En qué fila del archivo están los nombres de las columnas.
    fila_cabecera: int
    filas: int
    columnas: list[str]
    # Lo que no se pudo revisar, para la persona.
    avisos: list[str] = field(default_factory=list)
    # Qué archivo se revisó (``rutas.generacion.huella_parquets``).
    huella: tuple[object, ...] = ()

    @property
    def primera_fila(self) -> int:
        """La primera de datos, como la numera Excel."""
        return self.fila_cabecera + 1

    @property
    def total(self) -> int:
        return int(self.cuentas.get_column("cuantos").sum())

    @property
    def errores(self) -> int:
        return int(self.cuentas.filter(pl.col("nivel") == "error").get_column("cuantos").sum())


def explicar(motivo: str, detalle: str, otra_columna: str | None) -> str:
    """El motivo, como lo lee la persona."""
    # Con ``replace`` y no con ``format``: un nombre de columna puede llevar llaves.
    texto = _MOTIVOS[motivo][1].replace("{detalle}", detalle)
    return texto.replace("{otra}", otra_columna or "")


def validar(
    columnas: Sequence[ColumnaARevisar], comparacion: Comparacion | None, existentes: Sequence[str]
) -> None:
    """Que lo pedido se pueda hacer, sin leer ningún dato."""
    if comparacion is None and not any(columna.pide_algo for columna in columnas):
        raise ConfiguracionInvalida("Elija qué revisar en al menos una columna.")
    if len(columnas) > ajustes.max_columnas_revision:
        raise ConfiguracionInvalida(
            f"Se pueden revisar como máximo {ajustes.max_columnas_revision} columnas a la vez y se "
            f"eligieron {len(columnas)}. Quite algunas y revise el resto en otra pasada."
        )
    vistas: set[str] = set()
    for columna in columnas:
        if columna.nombre not in existentes:
            raise ColumnaInexistente(f"La columna «{columna.nombre}» no existe en el archivo.")
        if columna.nombre in vistas:
            raise ConfiguracionInvalida(
                f"La columna «{columna.nombre}» está elegida más de una vez."
            )
        vistas.add(columna.nombre)
        if columna.desde and columna.hasta and columna.desde > columna.hasta:
            raise ConfiguracionInvalida(
                f"En «{columna.nombre}», la fecha inicial es posterior a la final."
            )
    if comparacion is None:
        return
    usadas = comparacion.columnas()
    for nombre in usadas:
        if nombre not in existentes:
            raise ColumnaInexistente(f"La columna «{nombre}» no existe en el archivo.")
    if len(usadas) < 2:
        raise ConfiguracionInvalida("Elija con qué columna se compara la CURP, o no la compare.")
    if len(set(usadas)) != len(usadas):
        raise ConfiguracionInvalida("Para comparar la CURP, cada columna se elige una sola vez.")
    if comparacion.nombre is None and (comparacion.paterno or comparacion.materno):
        raise ConfiguracionInvalida(
            "Para comparar los apellidos con la CURP, elija también la columna del nombre."
        )
    if comparacion.materno and not comparacion.paterno:
        raise ConfiguracionInvalida(
            "Para comparar el segundo apellido con la CURP, elija también la del primero."
        )


# --- Las revisiones de un valor --------------------------------------------------

_CORREO = re.compile(r"[^\s@,;<>()]+@(?:[^\W_](?:[\w-]*[^\W_])?\.)+[^\W\d_]{2,}")
_EXTENSION = re.compile(r"[\s,]*(?<![^\W\d_])ext(?:ensi[oó]n)?[\s.:]*\d*$", re.IGNORECASE)
_SIGNOS_TELEFONO = re.compile(r"[\s\-–—.()+]")
# Un teléfono no pasa de aquí. Las expresiones son cuadráticas: con una celda de 30 000
# dígitos paraban el servidor medio minuto.
_MAX_LARGO_TELEFONO = 100
_VARIOS_TELEFONOS = re.compile(r"(?:\d[\s\-–—.()+]*){7,}(?:[/,;]|\by\b|\bo\b)\D*(?:\d\D*){7,}")
# Cómo empieza una CURP o un RFC, aunque le falte o le sobre algo.
_PARECE_CLAVE = re.compile(r"[A-ZÑ&]{3,4}[\s\-]*\d{5}")
_FECHA_ANO_CORTO = re.compile(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{1,2})(?:\s.*)?")
# Un número de Excel en una columna mezclada puede llegar como «83000.0».
_DECIMAL_VACIO = re.compile(r"\.0+$")


def _correo(valor: str) -> list[str]:
    return [] if _CORREO.fullmatch(valor) else ["correo"]


def _telefono(valor: str) -> list[str]:
    if len(valor) > _MAX_LARGO_TELEFONO:
        return ["telefono"]
    valor = _DECIMAL_VACIO.sub("", valor)
    sin_extension = _EXTENSION.sub("", valor)
    digitos = _SIGNOS_TELEFONO.sub("", sin_extension)
    if _VARIOS_TELEFONOS.search(sin_extension) or (digitos.isdecimal() and len(digitos) == 20):
        return ["telefono_varios"]
    for prefijo in ("521", "52"):
        if len(digitos) == 10 + len(prefijo) and digitos.startswith(prefijo):
            digitos = digitos[len(prefijo) :]
    if not (digitos.isascii() and digitos.isdecimal() and len(digitos) == 10):
        return ["telefono"]
    motivos = ["telefono_iguales"] if len(set(digitos)) == 1 else []
    return [*motivos, "telefono_extension"] if sin_extension != valor else motivos


def _codigo_postal(valor: str) -> list[str]:
    valor = _DECIMAL_VACIO.sub("", valor)
    if not (valor.isascii() and valor.isdecimal()) or int(valor) == 0:
        return ["cp"]
    return {5: [], 4: ["cp_corto"]}.get(len(valor), ["cp"])


def _ano_corto(valor: str) -> bool:
    """Si es una fecha a la que sólo le falta el siglo: día/mes/año, o año-mes-día cuando
    lo primero no puede ser un día."""
    partes = _FECHA_ANO_CORTO.fullmatch(valor)
    if partes is None:
        return False
    dia, mes, anio = (int(parte) for parte in partes.groups())
    if not 1 <= dia <= 31:
        dia, anio = anio, dia
    try:
        dt.date(2000 + anio, mes, dia)
    except ValueError:
        return False
    return True


# --- Las revisiones de una columna -------------------------------------------------


def _tabla(filas: list[int], motivos: list[str], detalles: list[str]) -> pl.DataFrame:
    return pl.DataFrame(
        {"fila": filas, "motivo": motivos, "detalle": detalles},
        schema={"fila": pl.UInt32, "motivo": pl.String, "detalle": pl.String},
    )


def _por_valor(valores: pl.DataFrame, juzgar: Callable[[str], list[str]]) -> pl.DataFrame:
    """``juzgar`` una vez cada valor distinto de ``valores`` (fila, valor)."""
    distintos, motivos = [], []
    for valor in valores.get_column("valor").unique().to_list():
        for motivo in juzgar(valor):
            distintos.append(valor)
            motivos.append(motivo)
    malos = pl.DataFrame(
        {"valor": distintos, "motivo": motivos},
        schema={"valor": pl.String, "motivo": pl.String},
    )
    return valores.join(malos, on="valor", maintain_order="left_right").select(
        "fila", "motivo", pl.lit("").alias("detalle")
    )


def _dia(fecha: dt.date) -> str:
    return f"{fecha.day:02d}/{fecha.month:02d}/{fecha.year:04d}"


def _rango(columna: ColumnaARevisar) -> str:
    if columna.desde and columna.hasta:
        return f"del {_dia(columna.desde)} al {_dia(columna.hasta)}"
    if columna.desde:
        return f"desde el {_dia(columna.desde)}"
    return f"hasta el {_dia(columna.hasta)}" if columna.hasta else ""


def _fechas(
    serie: pl.Series, valores: pl.DataFrame, columna: ColumnaARevisar, hoy: dt.date
) -> pl.DataFrame:
    leidas = valores.with_columns(
        fechas_de(serie).gather(valores.get_column("fila")).cast(pl.Date).alias("fecha")
    )
    ilegibles = _por_valor(
        leidas.filter(pl.col("fecha").is_null()).select("fila", "valor"),
        lambda valor: ["fecha_ano_corto" if _ano_corto(valor) else "fecha_ilegible"],
    )
    fecha = pl.col("fecha")
    futura = pl.lit(False) if columna.permitir_futuras else fecha > hoy
    fuera = pl.lit(False)
    if columna.desde:
        fuera = fuera | (fecha < columna.desde)
    if columna.hasta:
        fuera = fuera | (fecha > columna.hasta)
    malas = (
        leidas.filter(fecha.is_not_null() & (futura | fuera))
        .with_columns(futura.alias("futura"))
        .select(
            "fila",
            pl.when("futura")
            .then(pl.lit("fecha_futura"))
            .otherwise(pl.lit("fecha_fuera"))
            .alias("motivo"),
            pl.when("futura").then(pl.lit("")).otherwise(pl.lit(_rango(columna))).alias("detalle"),
        )
    )
    return pl.concat([ilegibles, malas])


def _repetidas(valores: pl.DataFrame, primera_fila: int) -> pl.DataFrame:
    grupos = (
        valores.with_columns(pl.col("valor").str.to_uppercase())
        .group_by("valor")
        .agg(pl.col("fila").sort())
        .filter(pl.col("fila").list.len() > 1)
        .get_column("fila")
    )
    filas, detalles = [], []
    for grupo in grupos.to_list():
        # Con una de más basta para quitar la propia y que sigan saliendo todas las que caben.
        primeras = grupo[: MAX_FILAS_NOMBRADAS + 1]
        restantes = max(0, len(grupo) - 1 - MAX_FILAS_NOMBRADAS)
        final = f" y {restantes} más" if restantes else ""

        def nombrar(otras: list[int], final: str = final) -> str:
            nombradas = otras[:MAX_FILAS_NOMBRADAS]
            return ", ".join(str(otra + primera_fila) for otra in nombradas) + final

        filas += grupo
        detalles += [nombrar([otra for otra in primeras if otra != fila]) for fila in primeras]
        # Las demás nombran a las mismas: un solo texto para todas.
        detalles += [nombrar(primeras)] * (len(grupo) - len(primeras))
    return _tabla(filas, ["repetida"] * len(filas), detalles)


def _revisar_columna(
    serie: pl.Series, columna: ColumnaARevisar, hoy: dt.date, primera_fila: int
) -> pl.DataFrame:
    vacias = sin_dato(serie)
    valores = (
        pl.DataFrame({"valor": a_texto(serie).str.strip_chars()})
        .with_row_index("fila")
        .filter(~vacias)
    )
    partes = [_tabla([], [], [])]
    match columna.revision:
        case "curp":
            partes.append(_por_valor(valores, lambda v: motivos_curp(v.upper(), hoy)))
        case "rfc":
            partes.append(_por_valor(valores, lambda v: motivos_rfc(v.upper())))
        case "fecha":
            partes.append(_fechas(serie, valores, columna, hoy))
        case "correo":
            partes.append(_por_valor(valores, _correo))
        case "telefono":
            partes.append(_por_valor(valores, _telefono))
        case "cp":
            partes.append(_por_valor(valores, _codigo_postal))
    if columna.obligatoria:
        filas = vacias.arg_true().to_list()
        partes.append(_tabla(filas, ["vacia"] * len(filas), [""] * len(filas)))
    if columna.sin_repetir:
        partes.append(_repetidas(valores, primera_fila))
    return pl.concat(partes)


# --- La CURP contra la fila ----------------------------------------------------------

_SEXOS = MappingProxyType(
    {"H": "H", "HOMBRE": "H", "MASCULINO": "H", "MUJER": "M", "F": "M", "FEMENINO": "M"}
)


def _texto_de(datos: pl.DataFrame, nombre: str | None) -> list[str]:
    """La columna en mayúsculas, sin espacios en los extremos y con los rellenos vacíos."""
    if nombre is None:
        return [""] * datos.height
    serie = datos.get_column(nombre)
    texto = a_texto(serie).str.strip_chars().str.to_uppercase()
    return (
        pl.select(pl.when(sin_dato(serie)).then(pl.lit("")).otherwise(texto)).to_series().to_list()
    )


def _sexos(textos: list[str], nombre: str, avisos: list[str]) -> list[str]:
    """``H``, ``M`` o vacío. La «M» sola es mujer si la columna usa «H» y masculino si usa
    «F»; si usa las dos, o ninguna, no se puede saber."""
    distintos = set(textos)
    letra = {(True, False): "M", (False, True): "H"}.get(("H" in distintos, "F" in distintos), "")
    if "M" in distintos and not letra:
        avisos.append(
            f"En «{nombre}» no se puede saber si «M» es mujer o masculino: esas filas no se "
            "compararon con la CURP."
        )
    return [letra if texto == "M" else _SEXOS.get(texto, "") for texto in textos]


def _mismo_rfc(curp: str, rfc: str) -> bool:
    # La CURP escribe X donde el RFC escribe Ñ, & o la letra de una palabra altisonante.
    return all(a == b or "X" in (a, b) for a, b in zip(curp[:4], rfc[:4], strict=True)) and (
        curp[4:10] == rfc[4:10]
    )


def _rfc_de_persona(texto: str) -> str:
    motivos = motivos_rfc(texto) if texto else ["rfc_longitud"]
    limpio = re.sub(r"[\s\-]", "", texto)
    sirve = len(limpio) == 13 and "rfc_generico" not in motivos
    return limpio if sirve and all(NIVEL_DE[m] != "error" for m in motivos) else ""


def _comparar(
    datos: pl.DataFrame,
    comparacion: Comparacion,
    hoy: dt.date,
    avisos: list[str],
    informar: Callable[[int], None],
) -> pl.DataFrame:
    curps = _texto_de(datos, comparacion.curp)
    # Sólo con una CURP sin errores: con otra, la fecha o el sexo que se leen no son nada.
    buenas = {
        curp
        for curp in set(curps)
        if curp and all(NIVEL_DE[motivo] != "error" for motivo in motivos_curp(curp, hoy))
    }
    filas: list[int] = []
    otras: list[str] = []
    motivos: list[str] = []

    def senalar(fila: int, otra: str, motivo: str) -> None:
        filas.append(fila)
        otras.append(otra)
        motivos.append(motivo)

    if comparacion.nacimiento is not None:
        nacimientos = fechas_de(datos.get_column(comparacion.nacimiento)).cast(pl.Date).to_list()
        for fila, (curp, nacimiento) in enumerate(zip(curps, nacimientos, strict=True)):
            if nacimiento and curp in buenas and nacimiento_de_curp(curp) != nacimiento:
                senalar(fila, comparacion.nacimiento, "no_es_nacimiento")
    if comparacion.sexo is not None:
        sexos = _sexos(_texto_de(datos, comparacion.sexo), comparacion.sexo, avisos)
        for fila, (curp, sexo) in enumerate(zip(curps, sexos, strict=True)):
            if sexo and curp in buenas and curp[10] != "X" and curp[10] != sexo:
                senalar(fila, comparacion.sexo, "no_es_sexo")
    if comparacion.rfc is not None:
        escritos = _texto_de(datos, comparacion.rfc)
        de_persona = {texto: _rfc_de_persona(texto) for texto in set(escritos)}
        for fila, (curp, texto) in enumerate(zip(curps, escritos, strict=True)):
            rfc = de_persona[texto]
            if rfc and curp in buenas and not _mismo_rfc(curp, rfc):
                senalar(fila, comparacion.rfc, "no_es_rfc")
    if comparacion.nombre is not None:
        nombres = _texto_de(datos, comparacion.nombre)
        paternos = _texto_de(datos, comparacion.paterno)
        maternos = _texto_de(datos, comparacion.materno)
        for fila, (curp, nombre, paterno, materno) in enumerate(
            zip(curps, nombres, paternos, maternos, strict=True)
        ):
            if fila % _PASO_PROGRESO == 0:
                informar(fila)
            if not nombre or curp not in buenas:
                continue
            if comparacion.materno is not None:
                cuadra: bool | None = (
                    nombre_cuadra(curp, nombre, paterno, materno) if paterno else None
                )
            elif comparacion.paterno is not None:
                cuadra = nombre_junto_cuadra(curp, f"{nombre} {paterno}") if paterno else None
            else:
                cuadra = nombre_junto_cuadra(curp, nombre)
            if cuadra is False:
                senalar(fila, comparacion.nombre, "no_es_nombre")
    return _tabla(filas, motivos, [""] * len(filas)).with_columns(
        pl.Series("otra_columna", otras, dtype=pl.String)
    )


def revisar(
    datos: pl.DataFrame,
    columnas: Sequence[ColumnaARevisar],
    comparacion: Comparacion | None,
    hoy: dt.date,
    progreso: Progreso | None = None,
    *,
    fila_cabecera: int = 1,
) -> ResultadoRevision:
    """Los problemas de ``datos``. ``hoy`` es la misma fecha para todo el archivo.

    Se cuentan todos y se guardan los primeros que caben en una hoja: con todo mal, 300 000
    filas y 25 columnas dan 15 millones, que ocupaban 4,6 GB."""
    pedidas = [columna for columna in columnas if columna.pide_algo]
    avisos: list[str] = []
    problemas = pl.DataFrame(schema={**ESQUEMA, "posicion": pl.UInt32})
    cuentas = [
        pl.DataFrame(
            schema={
                "columna": pl.String,
                "motivo": pl.String,
                "nivel": pl.String,
                "cuantos": pl.UInt32,
            }
        )
    ]
    con_problema = pl.Series("fila", [], dtype=pl.UInt32)

    def agregar(parte: pl.DataFrame, nombre: str) -> None:
        nonlocal problemas, con_problema
        nuevos = parte.select(
            "fila",
            pl.lit(nombre).alias("columna"),
            pl.col("otra_columna")
            if "otra_columna" in parte.columns
            else pl.lit(None, dtype=pl.String).alias("otra_columna"),
            pl.col("motivo").replace_strict(NIVEL_DE, return_dtype=pl.String).alias("nivel"),
            "motivo",
            "detalle",
            pl.lit(datos.columns.index(nombre), dtype=pl.UInt32).alias("posicion"),
        )
        cuentas.append(
            nuevos.group_by("columna", "motivo", "nivel", maintain_order=True).agg(
                pl.len().cast(pl.UInt32).alias("cuantos")
            )
        )
        con_problema = pl.concat([con_problema, nuevos.get_column("fila")]).unique()
        problemas = (
            pl.concat([problemas, nuevos])
            .sort(["fila", "posicion"], maintain_order=True)
            .head(ajustes.max_filas_excel)
        )

    for hechas, columna in enumerate(pedidas):
        if progreso is not None:
            progreso("revisando", hechas, len(pedidas))
        parte = _revisar_columna(datos.get_column(columna.nombre), columna, hoy, fila_cabecera + 1)
        agregar(parte, columna.nombre)
    if comparacion is not None:
        if progreso is not None:
            progreso("comparando", 0, datos.height)
        informar = (
            (lambda fila: progreso("comparando", fila, datos.height))
            if progreso is not None
            else (lambda _: None)
        )
        agregar(_comparar(datos, comparacion, hoy, avisos, informar), comparacion.curp)

    if progreso is not None and pedidas:
        progreso("revisando", len(pedidas), len(pedidas))
    contados = pl.concat(cuentas).group_by("columna", "motivo", "nivel", maintain_order=True).sum()
    total = int(contados.get_column("cuantos").sum())
    if total > problemas.height:
        avisos.append(
            f"Se encontraron {total} problemas y sólo se muestran los {problemas.height} "
            "primeros, por orden de fila, también en las descargas. Quizá alguna columna "
            "tenga elegida una revisión que no es la suya."
        )
    return ResultadoRevision(
        problemas=problemas.drop("posicion"),
        cuentas=contados,
        filas_con_problema=con_problema.len(),
        fila_cabecera=fila_cabecera,
        filas=datos.height,
        columnas=[columna.nombre for columna in pedidas],
        avisos=avisos,
    )


# --- Lo que se propone -----------------------------------------------------------------

_MUESTRA = 1_000
_PARTE_QUE_CUMPLE = 0.8
# Con el nombre a favor basta con menos: la columna puede venir muy mal capturada.
_PARTE_PARECIDA = 0.2
_DESDE = dt.date(1900, 1, 1)
# Con una de éstas, la columna habla de otra cosa («Tipo de teléfono», «Lugar de nacimiento»).
_DE_OTRA_COSA = frozenset(
    (
        *("NOMBRE", "TIPO", "DESCRIPCION", "ESTATUS", "OBSERVACIONES", "LUGAR", "ENTIDAD"),
        *("ESTADO", "MUNICIPIO", "PAIS", "COMPANIA", "HORA"),
    )
)
_DE_OTRA_PERSONA = frozenset(("TUTOR", "TUTORA", "PADRE", "MADRE", "CONYUGE", "RESPONSABLE"))
_TELEFONO = frozenset(("TELEFONO", "TELEFONOS", "TEL", "CELULAR", "CEL", "MOVIL"))
_CORREOS = frozenset(("CORREO", "CORREOS", "EMAIL", "MAIL"))
_FUTURAS = frozenset(("VIGENCIA", "VENCIMIENTO", "CADUCIDAD", "VENCE"))
_FECHAS = frozenset(("FECHA", "NACIMIENTO")) | _FUTURAS
_DEL_NOMBRE = frozenset(
    (
        *("NOMBRE", "NOMBRES", "S", "COMPLETO", "PILA", "DE", "DEL", "LA", "PERSONA"),
        *("ALUMNO", "ALUMNA", "BENEFICIARIO", "BENEFICIARIA", "EMPLEADO", "TRABAJADOR"),
    )
)


def _palabras(nombre: str) -> frozenset[str]:
    """Las del nombre de una columna; unas siglas con puntos cuentan como una."""
    sin_acentos = "".join(
        letra
        for letra in unicodedata.normalize("NFD", nombre.upper())
        if unicodedata.category(letra) != "Mn"
    )
    palabras = re.findall(r"[A-Z0-9]+", sin_acentos)
    if len(palabras) > 1 and all(len(palabra) == 1 for palabra in palabras):
        return frozenset({"".join(palabras)})
    return frozenset(palabras)


def _con_forma(
    muestra: list[str], juzgar: Callable[[str], bool], parte: float = _PARTE_QUE_CUMPLE
) -> bool:
    return bool(muestra) and sum(map(juzgar, muestra)) >= parte * len(muestra)


def _parecen_fechas(serie: pl.Series, muestra: list[str]) -> bool:
    if not muestra:
        return True
    legibles = fechas_de(serie).is_not_null().sum()
    return legibles + sum(map(_ano_corto, muestra)) >= len(muestra) / 2


def _proponer_revision(serie: pl.Series, palabras: frozenset[str]) -> TipoRevision | None:
    con_dato = serie.filter(~sin_dato(serie)).head(_MUESTRA)
    muestra = a_texto(con_dato).str.strip_chars().str.to_uppercase().to_list()
    # «Estatus CURP» o «Tiene RFC» hablan de la clave, pero no la llevan.
    if _con_forma(muestra, lambda v: _PARECE_CLAVE.match(v) is not None, _PARTE_PARECIDA) or (
        not muestra and not palabras & _DE_OTRA_COSA
    ):
        if "CURP" in palabras:
            return "curp"
        if "RFC" in palabras:
            return "rfc"
    if not palabras & _DE_OTRA_COSA:
        if palabras & _CORREOS:
            return "correo"
        if palabras & _TELEFONO:
            return "telefono"
        if "CP" in palabras or palabras >= {"CODIGO", "POSTAL"}:
            return "cp"
        if palabras & _FECHAS and _parecen_fechas(con_dato, muestra):
            return "fecha"
    if serie.dtype == pl.Date or isinstance(serie.dtype, pl.Datetime):
        return "fecha"
    if serie.dtype != pl.String:
        return None
    formas: tuple[tuple[TipoRevision, Callable[[str], bool]], ...] = (
        (
            "curp",
            lambda v: not {"curp_longitud", "curp_estructura"} & set(motivos_curp(v, _DESDE)),
        ),
        ("rfc", lambda v: not {"rfc_longitud", "rfc_estructura"} & set(motivos_rfc(v))),
        ("correo", lambda v: not _correo(v)),
    )
    return next((tipo for tipo, juzgar in formas if _con_forma(muestra, juzgar)), None)


def _lleva_los_apellidos(serie: pl.Series) -> bool:
    """Si la mayoría de los nombres son de tres palabras o más. Con menos, los apellidos
    van en otra parte y la CURP no cuadraría con casi ninguna fila buena."""
    muestra = a_texto(serie.filter(~sin_dato(serie)).head(_MUESTRA)).to_list()
    return _con_forma(muestra, lambda valor: len(valor.split()) >= 3, parte=0.5)


def _proponer_comparacion(
    datos: pl.DataFrame,
    columnas: list[ColumnaARevisar],
    palabras: Mapping[str, frozenset[str]],
) -> Comparacion | None:
    propias = [c for c in columnas if not palabras[c.nombre] & _DE_OTRA_PERSONA]

    def primera(cumple: Callable[[ColumnaARevisar, frozenset[str]], bool]) -> str | None:
        return next((c.nombre for c in propias if cumple(c, palabras[c.nombre])), None)

    curp = primera(lambda c, _: c.revision == "curp")
    if curp is None:
        return None
    nombre = primera(lambda _, p: bool(p & {"NOMBRE", "NOMBRES"}) and p <= _DEL_NOMBRE)
    paterno = primera(lambda _, p: "PATERNO" in p or p >= {"PRIMER", "APELLIDO"})
    materno = primera(lambda _, p: "MATERNO" in p or p >= {"SEGUNDO", "APELLIDO"})
    if paterno is None or materno is None:
        paterno, materno = primera(lambda _, p: p == {"APELLIDOS"}), None
    if nombre is None or (paterno is None and not _lleva_los_apellidos(datos.get_column(nombre))):
        nombre = paterno = materno = None
    comparacion = Comparacion(
        curp=curp,
        nacimiento=primera(
            lambda c, p: c.revision == "fecha" and bool(p & {"NACIMIENTO", "NAC", "FECNAC"})
        ),
        sexo=primera(lambda _, p: bool(p & {"SEXO", "GENERO"})),
        rfc=primera(lambda c, _: c.revision == "rfc"),
        nombre=nombre,
        paterno=paterno,
        materno=materno,
    )
    return comparacion if len(comparacion.columnas()) > 1 else None


def proponer(datos: pl.DataFrame) -> tuple[list[ColumnaARevisar], Comparacion | None]:
    """Qué revisar en cada columna, por su nombre y, si no dice nada, por su contenido.

    Un teléfono, un código postal o una fecha no se proponen por el contenido: un número de
    10 dígitos puede ser cualquier cosa. «Obligatoria» no se propone nunca.
    """
    palabras = {nombre: _palabras(nombre) for nombre in datos.columns}
    columnas: list[ColumnaARevisar] = []
    propuestas = 0
    for serie in datos.get_columns():
        revision = None
        if propuestas < ajustes.max_columnas_revision:
            revision = _proponer_revision(serie, palabras[serie.name])
        propuestas += revision is not None
        columnas.append(
            ColumnaARevisar(
                serie.name,
                revision=revision,
                # Dos hermanos llevan la misma CURP de su tutor.
                sin_repetir=revision == "curp" and not palabras[serie.name] & _DE_OTRA_PERSONA,
                desde=_DESDE if revision == "fecha" else None,
                permitir_futuras=revision == "fecha" and bool(palabras[serie.name] & _FUTURAS),
            )
        )
    return columnas, _proponer_comparacion(datos, columnas, palabras)


# --- El informe -------------------------------------------------------------------------

NIVELES: Mapping[Nivel, str] = MappingProxyType({"error": "ERROR", "confirmar": "POR CONFIRMAR"})
# Lo mismo que ``explicar``, sin hablar de una celda: para contar por motivo.
TITULOS: Mapping[str, str] = MappingProxyType(
    {
        "curp_longitud": "CURP sin 18 caracteres",
        "curp_estructura": "CURP mal formada",
        "curp_fecha": "CURP con una fecha que no existe",
        "curp_futura": "CURP con una fecha futura",
        "curp_entidad": "CURP con una entidad que no existe",
        "curp_entidad_desconocida": "CURP sin entidad de nacimiento",
        "curp_homonimia": "CURP con un penúltimo carácter raro",
        "curp_digito": "CURP cuyo último número no cuadra",
        "rfc_longitud": "RFC sin 12 o 13 caracteres",
        "rfc_estructura": "RFC mal formado",
        "rfc_fecha": "RFC con una fecha que no existe",
        "rfc_generico": "RFC genérico",
        "rfc_separadores": "RFC con guiones o espacios",
        "rfc_digito": "RFC cuyo último carácter no cuadra",
        "fecha_ilegible": "Fecha que no existe o no se entiende",
        "fecha_futura": "Fecha futura",
        "fecha_fuera": "Fecha fuera del rango",
        "fecha_ano_corto": "Fecha con el año incompleto",
        "correo": "Correo mal formado",
        "telefono": "Teléfono que no es de 10 dígitos",
        "telefono_varios": "Varios teléfonos en una celda",
        "telefono_extension": "Teléfono con extensión",
        "telefono_iguales": "Teléfono con el mismo dígito repetido",
        "cp": "Código postal que no es válido",
        "cp_corto": "Código postal de 4 dígitos",
        "vacia": "Falta un dato obligatorio",
        "repetida": "Valor repetido",
        "no_es_nacimiento": "La CURP no coincide con la fecha de nacimiento",
        "no_es_sexo": "La CURP no coincide con el sexo",
        "no_es_rfc": "La CURP y el RFC no parecen de la misma persona",
        "no_es_nombre": "La CURP no coincide con el nombre",
    }
)


def valores_de(datos: pl.DataFrame, problemas: pl.DataFrame) -> pl.Series:
    """El valor de la celda de cada problema, como se lee; nulo si está vacía."""
    numerados = problemas.select("fila", "columna").with_row_index("orden")
    partes = [
        grupo.select(
            "orden",
            texto_para_mostrar(datos.get_column(str(columna)))
            .gather(grupo.get_column("fila"))
            .cast(pl.String)
            .alias("valor"),
        )
        for (columna,), grupo in numerados.group_by("columna")
    ]
    if not partes:
        return pl.Series("valor", [], dtype=pl.String)
    return pl.concat(partes).sort("orden").get_column("valor").replace("", None)


def tablas_del_informe(
    datos: pl.DataFrame, resultado: ResultadoRevision, max_filas: int, en_la_copia: bool = False
) -> list[tuple[str, pl.DataFrame]]:
    """Las hojas «Problemas» (los ``max_filas`` primeros) y «Resumen de la revisión»."""
    problemas = resultado.problemas.head(max_filas)
    tabla = problemas.select(
        (pl.col("fila").cast(pl.Int64) + resultado.primera_fila).alias("FILA"),
        pl.col("columna").alias("COLUMNA"),
        valores_de(datos, problemas).alias("VALOR"),
        pl.col("nivel").replace_strict(NIVELES, return_dtype=pl.String).alias("NIVEL"),
        pl.Series(
            "MOTIVO",
            [
                explicar(motivo, detalle, otra)
                for motivo, detalle, otra in problemas.select(
                    "motivo", "detalle", "otra_columna"
                ).iter_rows()
            ],
            dtype=pl.String,
        ),
        pl.col("otra_columna").alias("OTRA_COLUMNA"),
    )
    lineas = [
        ("Filas revisadas", str(resultado.filas)),
        ("Filas con algún problema", str(resultado.filas_con_problema)),
        ("Errores", str(resultado.errores)),
        ("Por confirmar", str(resultado.total - resultado.errores)),
    ]
    lineas += [
        (f"{columna}: {TITULOS[motivo]}", str(cuantos))
        for columna, motivo, cuantos in resultado.cuentas.select(
            "columna", "motivo", "cuantos"
        ).iter_rows()
    ]
    lineas += [("Aviso", aviso) for aviso in resultado.avisos]
    if resultado.total > problemas.height:
        consejo = (
            "Descargue «Sólo la lista» para verlos."
            if en_la_copia
            else "Corrija éstos y vuelva a revisar el archivo."
        )
        lineas.append(
            (
                "Aviso",
                f"Hay {resultado.total - problemas.height} problemas más que no caben en la hoja "
                f"«Problemas». {consejo}",
            )
        )
    resumen = pl.DataFrame(lineas, schema=["CONCEPTO", "VALOR"], orient="row")
    return [("Problemas", tabla), ("Resumen de la revisión", resumen)]

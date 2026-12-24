"""Construcción y escritura del archivo resultado.

El cruce sólo produce una tabla ligera de índices; aquí se materializan las
columnas que el usuario eligió de cada archivo. Gracias a eso, cambiar la
selección de columnas no obliga a repetir la comparación difusa.

Protección contra inyección de fórmulas: toda celda **de texto** que empiece por
``=``, ``+``, ``-``, ``@``, tabulador o retorno de carro se prefija con un
apóstrofo, salvo que sea un número con signo (``-1234.56``), que es un dato
legítimo y frecuente.
"""

from __future__ import annotations

import codecs
import io
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import polars as pl
import xlsxwriter

from errores import ArchivoCorrupto, ColumnaInexistente, ConfiguracionInvalida, DemasiadasFilas
from servicios.cruce_fuzzy import ESTADO_CRUZADO, ESTADO_SIN_CRUCE
from servicios.lectura_archivos import BYTES_MUESTRA, filas_de_csv, sanear_cabeceras

try:  # el escritor de Rust (backend/rust/cruce_xlsx); sin él se escribe con xlsxwriter
    import cruce_xlsx as _modulo_rust

    _cruce_xlsx: ModuleType | None = _modulo_rust
except ImportError:
    _cruce_xlsx = None

logger = logging.getLogger(__name__)
_MOTIVOS_AVISADOS: set[str] = set()

COLUMNA_PUNTUACION = "PUNTUACION"
COLUMNA_ESTADO = "ESTADO"
COLUMNA_VALOR_B = "VALOR_COMPARADO_B"
COLUMNAS_FINALES = (COLUMNA_PUNTUACION, COLUMNA_ESTADO, COLUMNA_VALOR_B)
# Sólo si alguien decidió algo a mano: sin decisiones el archivo es el de siempre, y una
# columna del usuario con este nombre lo conserva.
COLUMNA_REVISION = "REVISION"
# Sólo al comparar varios datos: el parecido de cada uno y cuántos se compararon.
PREFIJO_PARECIDO = "PARECIDO_"
COLUMNA_COMPARADOS = "DATOS_COMPARADOS"

_CARACTERES_PELIGROSOS = ("=", "+", "-", "@", "\t", "\r")
_PATRON_PELIGROSO = r"^[=@\t\r]"
_PATRON_SIGNO = r"^[+-]"
_PATRON_NUMERO = r"^[+-]?\d+([.,]\d+)*$"
_NUMERO = re.compile(_PATRON_NUMERO)


# ---------------------------------------------------------------------------
# Nombres de columna
# ---------------------------------------------------------------------------


def resolver_nombres(
    columnas_a: list[str],
    columnas_b: list[str],
    con_revision: bool = False,
    otras_finales: Sequence[str] = (),
) -> tuple[dict[str, str], dict[str, str]]:
    """Prefija con ``A_``/``B_`` las columnas que colisionan.

    Se prefijan las que aparecen en ambos archivos y las que chocarían con las
    columnas finales del resultado. Si aun así quedara un nombre repetido
    (por ejemplo, A tiene ``X`` y ``A_X`` y B tiene ``X``), se desambigua con un
    sufijo numérico.
    """
    comunes = set(columnas_a) & set(columnas_b)
    reservadas = (
        set(COLUMNAS_FINALES) | set(otras_finales) | ({COLUMNA_REVISION} if con_revision else set())
    )

    def prefijar(nombre: str, prefijo: str) -> str:
        return f"{prefijo}{nombre}" if nombre in comunes or nombre in reservadas else nombre

    propuestos = [prefijar(nombre, "A_") for nombre in columnas_a]
    propuestos += [prefijar(nombre, "B_") for nombre in columnas_b]
    finales, _ = sanear_cabeceras(propuestos)

    corte = len(columnas_a)
    mapa_a = dict(zip(columnas_a, finales[:corte], strict=True))
    mapa_b = dict(zip(columnas_b, finales[corte:], strict=True))
    return mapa_a, mapa_b


def _verificar_columnas(marco: pl.DataFrame, columnas: list[str], etiqueta: str) -> None:
    faltantes = [nombre for nombre in columnas if nombre not in marco.columns]
    if faltantes:
        raise ColumnaInexistente(
            f"Estas columnas ya no existen en el {etiqueta}: " + ", ".join(faltantes)
        )


# ---------------------------------------------------------------------------
# Filtrado de la tabla de cruce
# ---------------------------------------------------------------------------


# Cuánto por encima del umbral se considera todavía «dudoso»: un cruce con 86
# cuando el umbral es 85 merece una mirada; uno con 100, no.
MARGEN_DUDOSO = 10
FILTRO_DUDOSO = "DUDOSO"


def filtrar_tabla(
    tabla: pl.DataFrame,
    estado: str | None = None,
    limite: int | None = None,
    desplazamiento: int = 0,
    umbral: int = 0,
) -> pl.DataFrame:
    """Filtra por estado y pagina la tabla del cruce.

    «Dudoso» son los cruzados que pasaron el umbral por poco, de menos a más
    parecidos: los primeros que conviene revisar.
    """
    if estado in (ESTADO_CRUZADO, ESTADO_SIN_CRUCE):
        tabla = tabla.filter(pl.col("estado") == estado)
    elif estado == FILTRO_DUDOSO:
        tabla = tabla.filter(
            (pl.col("estado") == ESTADO_CRUZADO)
            & (pl.col("puntuacion") < min(umbral + MARGEN_DUDOSO, 100))
        ).sort("puntuacion", maintain_order=True)
    if desplazamiento:
        tabla = tabla.slice(desplazamiento)
    if limite is not None:
        tabla = tabla.head(limite)
    return tabla


# ---------------------------------------------------------------------------
# Construcción del resultado
# ---------------------------------------------------------------------------


def construir_resultado(
    marco_a: pl.DataFrame,
    marco_b: pl.DataFrame,
    tabla: pl.DataFrame,
    columnas_a: list[str],
    columnas_b: list[str],
    con_revision: bool = False,
    nombres_datos: Sequence[str] = (),
) -> pl.DataFrame:
    """Materializa el archivo resultado a partir de la tabla de índices.

    ``nombres_datos``, si se compararon varios, añade el parecido de cada uno (vacío si
    faltó) y cuántos se compararon.
    ``con_revision`` añade al final lo decidido a mano (``revision`` de la tabla).
    """
    _verificar_columnas(marco_a, columnas_a, "Archivo A")
    _verificar_columnas(marco_b, columnas_b, "Archivo B")

    parecidos = [f"{PREFIJO_PARECIDO}{nombre}" for nombre in nombres_datos]
    if parecidos:
        parecidos.append(COLUMNA_COMPARADOS)
    mapa_a, mapa_b = resolver_nombres(columnas_a, columnas_b, con_revision, parecidos)
    piezas: list[pl.DataFrame] = []

    if columnas_a:
        indices_a = tabla.get_column("indice_a").cast(pl.UInt32)
        seleccion_a = marco_a.select(
            [pl.col(nombre).gather(indices_a).alias(mapa_a[nombre]) for nombre in columnas_a]
        )
        piezas.append(seleccion_a)

    if columnas_b:
        indices_b = tabla.get_column("indice_b")
        hay_cruce = indices_b.is_not_null()
        seguros = indices_b.fill_null(0).cast(pl.UInt32)
        if marco_b.height == 0:
            seleccion_b = pl.DataFrame(
                {mapa_b[nombre]: [None] * tabla.height for nombre in columnas_b}
            )
        else:
            seleccion_b = marco_b.select(
                [
                    pl.when(pl.Series(hay_cruce))
                    .then(pl.col(nombre).gather(seguros))
                    .otherwise(None)
                    .alias(mapa_b[nombre])
                    for nombre in columnas_b
                ]
            )
        piezas.append(seleccion_b)

    finales = tabla.select(
        pl.col("puntuacion").cast(pl.UInt8).alias(COLUMNA_PUNTUACION),
        pl.col("estado").alias(COLUMNA_ESTADO),
        pl.col("valor_comparado_b").alias(COLUMNA_VALOR_B),
    )
    piezas.append(finales)
    if nombres_datos:
        total = len(nombres_datos)
        piezas.append(
            tabla.select(
                *(pl.col(f"parecido_{i}").alias(parecidos[i]) for i in range(total)),
                pl.when(pl.col("comparados").is_not_null())
                .then(pl.format(f"{{}} de {total}", pl.col("comparados")))
                .alias(COLUMNA_COMPARADOS),
            )
        )
    if con_revision:
        piezas.append(tabla.select(pl.col("revision").alias(COLUMNA_REVISION)))
    resultado = piezas[0]
    for pieza in piezas[1:]:
        resultado = resultado.hstack(pieza)
    return resultado


# ---------------------------------------------------------------------------
# Protección contra inyección de fórmulas
# ---------------------------------------------------------------------------


def escapar_formula(valor: Any) -> Any:
    """Neutraliza una celda de texto que una hoja de cálculo interpretaría."""
    if not isinstance(valor, str) or not valor:
        return valor
    if valor[0] not in _CARACTERES_PELIGROSOS:
        return valor
    if valor[0] in "+-" and _NUMERO.match(valor):
        return valor
    return "'" + valor


def escapar_formulas(marco: pl.DataFrame) -> pl.DataFrame:
    """Aplica el escape a todas las columnas de texto, de forma vectorizada."""
    columnas_texto = [
        nombre
        for nombre, tipo in zip(marco.columns, marco.dtypes, strict=True)
        if tipo == pl.String
    ]
    if not columnas_texto:
        return marco
    return marco.with_columns(
        [
            pl.when(
                pl.col(nombre).str.contains(_PATRON_PELIGROSO)
                | (
                    pl.col(nombre).str.contains(_PATRON_SIGNO)
                    & ~pl.col(nombre).str.contains(_PATRON_NUMERO)
                )
            )
            .then(pl.lit("'") + pl.col(nombre))
            .otherwise(pl.col(nombre))
            .alias(nombre)
            for nombre in columnas_texto
        ]
    )


# ---------------------------------------------------------------------------
# Escritura
# ---------------------------------------------------------------------------


def escribir_csv(marco: pl.DataFrame, ruta: Path, delimitador: str = ",") -> Path:
    """Escribe el resultado como CSV UTF-8 con BOM (para que Excel lo abra bien)."""
    seguro = escapar_formulas(marco)
    seguro.write_csv(ruta, separator=delimitador, include_bom=True)
    return ruta


def escribir_csv_limpio(
    ruta_origen: Path,
    codificacion: str,
    delimitador: str,
    columnas_sesion: list[str],
    limpias: pl.DataFrame,
    destino: Path,
    *,
    fila_cabecera: int = 1,
) -> None:
    """Reescribe el CSV original con las columnas limpias.

    Se vuelve a leer el archivo **todo como texto y sin cabecera** para que lo que
    no se limpia salga tal cual (ceros a la izquierda incluidos), y se sustituyen
    por posición las columnas de ``limpias``. Se conservan la codificación, el
    delimitador, la marca de orden de bytes (BOM) de UTF-8 y, byte a byte, lo que
    haya encima de la fila de los nombres (``fila_cabecera``). Lo que **sí se
    normaliza** en la tabla: las líneas vacías salen como una fila de
    campos vacíos (el lector también las cuenta como fila); el final de línea es
    uno solo (CRLF o LF, el de la fila de los nombres) y siempre
    hay salto al final; y las comillas sólo aparecen donde hacen falta. Antes de
    escribir se comprueba que las cabeceras saneadas y el número de filas
    coinciden con los de la sesión.
    """
    contenido = ruta_origen.read_bytes()
    tenia_bom = contenido.startswith(codecs.BOM_UTF8)
    if tenia_bom:
        contenido = contenido[len(codecs.BOM_UTF8) :]
    encima, encima_texto = b"", ""
    es_utf8 = codificacion.lower().replace("_", "-") in ("utf-8", "utf-8-sig", "utf8")
    try:
        if es_utf8:
            # UTF-8 se valida por trozos y polars lee los bytes tal cual: no hace
            # falta una copia decodificada del archivo entero ni volver a codificarla.
            _comprobar_utf8(contenido)
            principio = contenido[:BYTES_MUESTRA].decode("utf-8", errors="replace")
            corte = _donde_empieza(principio, delimitador, fila_cabecera)
            encima = principio[:corte].encode()
            contenido = contenido[len(encima) :]
            final_linea = _final_de_linea(contenido)
            entrada = contenido
        else:
            texto = contenido.decode(codificacion)
            del contenido
            corte = _donde_empieza(texto[:BYTES_MUESTRA], delimitador, fila_cabecera)
            encima_texto, texto = texto[:corte], texto[corte:]
            final_linea = "\r\n" if "\r\n" in texto[: texto.find("\n") + 1] else "\n"
            entrada = texto.encode("utf-8")
            del texto
    except UnicodeDecodeError as error:
        raise ArchivoCorrupto(
            "No se pudo leer el archivo CSV con la codificación detectada. "
            "Vuelva a subirlo o guárdelo en UTF-8."
        ) from error

    try:
        crudo = pl.read_csv(
            io.BytesIO(entrada),
            separator=delimitador,
            has_header=False,
            infer_schema=False,
            quote_char='"',
        )
    except pl.exceptions.ComputeError as error:
        raise ArchivoCorrupto(
            "El archivo ya no coincide con el que se leyó al subirlo, así que no se "
            "escribió nada. Vuelva a subirlo."
        ) from error
    del entrada
    contenido = b""

    cabecera = [valor or "" for valor in crudo.row(0)]
    # El lector deja fuera las columnas del final sin nombre ni datos: salen como venían.
    propias = len(columnas_sesion)
    if (
        crudo.height - 1 != limpias.height
        or sanear_cabeceras(cabecera)[0][:propias] != columnas_sesion
        or any(cabecera[propias:])
    ):
        raise ConfiguracionInvalida(
            "El archivo ya no coincide con el que se revisó (cambió el número de filas "
            "o las columnas), así que no se escribió nada. Vuelva a subirlo."
        )

    seguras = escapar_formulas(limpias)
    columnas = []
    for posicion, nombre_crudo in enumerate(crudo.columns):
        valores = crudo[nombre_crudo]
        nombre = columnas_sesion[posicion] if posicion < propias else ""
        if nombre in seguras.columns:
            # Sólo se escapa lo que la limpieza cambió: lo que ya venía empezando
            # por «=», «+» o «-» no lo introdujimos nosotros, y escaparlo cambiaría
            # celdas que la vista previa no anunció.
            originales = valores.slice(1)
            limpia = limpias[nombre].cast(pl.String)
            cambio = limpia.ne_missing(originales)
            nuevas = pl.select(
                pl.when(cambio).then(seguras[nombre].cast(pl.String)).otherwise(limpia)
            ).to_series()
            valores = pl.concat([valores.head(1), nuevas])
        columnas.append(valores.alias(nombre_crudo))
    marco = pl.DataFrame(columnas)
    del columnas, crudo, seguras
    marca = codecs.BOM_UTF8 if tenia_bom else b""
    if es_utf8:
        # Directo al archivo: ni el texto de salida ni su versión en bytes en memoria.
        with destino.open("wb") as salida:
            salida.write(marca + encima)
            marco.write_csv(
                salida, separator=delimitador, include_header=False, line_terminator=final_linea
            )
        return
    escrito = marco.write_csv(
        separator=delimitador, include_header=False, line_terminator=final_linea
    )
    del marco
    try:
        octetos = (encima_texto + escrito).encode(codificacion)
    except UnicodeEncodeError as error:
        raise ConfiguracionInvalida(
            f"Algún carácter del resultado no se puede guardar en la codificación del "
            f"archivo original ({codificacion}). Guarde el original en UTF-8 y vuelva a "
            "subirlo."
        ) from error
    destino.write_bytes(marca + octetos)


def _donde_empieza(texto: str, delimitador: str, fila: int) -> int:
    """En qué carácter empieza esa fila, con las filas como las cuenta el lector."""
    if fila == 1:
        return 0
    _, inicios = filas_de_csv(texto, delimitador, fila)
    if len(inicios) < fila:
        raise ConfiguracionInvalida(
            "El archivo ya no coincide con el que se revisó (no tiene la fila de los nombres "
            "de las columnas), así que no se escribió nada. Vuelva a subirlo."
        )
    return inicios[fila - 1]


def _comprobar_utf8(contenido: bytes, trozo: int = 1 << 20) -> None:
    """Lanza ``UnicodeDecodeError`` si no es UTF-8 válido, sin decodificarlo entero."""
    decodificador = codecs.getincrementaldecoder("utf-8")()
    vista = memoryview(contenido)
    for inicio in range(0, len(contenido), trozo):
        decodificador.decode(vista[inicio : inicio + trozo])
    decodificador.decode(b"", final=True)


def _final_de_linea(contenido: bytes) -> str:
    """CRLF si la primera línea termina así; si no, LF."""
    salto = contenido.find(b"\n")
    return "\r\n" if salto > 0 and contenido[salto - 1 : salto] == b"\r" else "\n"


@dataclass(frozen=True)
class HojaPreparada:
    """Una hoja lista para escribir: datos ya escapados, sombreado y anchos de columna."""

    nombre: str
    datos: pl.DataFrame
    sombreado: pl.Series | None
    anchos: list[float]


def _preparar_hoja(
    nombre: str, marco: pl.DataFrame, columna_grupo: str | None = None
) -> HojaPreparada:
    """Escapa las fórmulas y calcula sombreado y anchos; lo común a los dos escritores."""
    seguro = escapar_formulas(marco)
    nulas = [
        columna
        for columna, tipo in zip(seguro.columns, seguro.dtypes, strict=True)
        if tipo == pl.Null
    ]
    if nulas:
        # arrow-rs rechaza el búfer de nulos de polars: una columna vacía es texto vacío.
        seguro = seguro.with_columns(pl.col(nulas).cast(pl.String))
    anchos = [float(min(max(len(columna) + 4, 12), 45)) for columna in seguro.columns]
    return HojaPreparada(nombre, seguro, _filas_sombreadas(seguro, columna_grupo), anchos)


def _escribir_con_rust(ruta: Path, hojas: list[HojaPreparada]) -> None:
    """Escribe el libro con el módulo de Rust (``backend/rust/cruce_xlsx``)."""
    assert _cruce_xlsx is not None
    _cruce_xlsx.escribir_libro(
        str(ruta), [(h.nombre, h.datos, h.sombreado, h.anchos) for h in hojas]
    )


def _escribir_con_xlsxwriter(ruta: Path, hojas: list[HojaPreparada]) -> None:
    """El escritor de respaldo, en modo de memoria constante."""
    libro = xlsxwriter.Workbook(
        str(ruta),
        {
            "constant_memory": True,  # escribe fila a fila sin acumular en memoria
            "strings_to_formulas": False,  # ninguna cadena se convierte en fórmula
            "strings_to_urls": False,
            "default_date_format": "yyyy-mm-dd",
        },
    )
    try:
        for preparada in hojas:
            _escribir_hoja_xlsxwriter(libro, preparada)
    finally:
        libro.close()


def _escribir_hoja_xlsxwriter(libro: Any, preparada: HojaPreparada) -> None:
    """Una hoja con cabecera en negrita, fila fija, autofiltro y fórmulas escapadas."""
    seguro = preparada.datos
    hoja = libro.add_worksheet(preparada.nombre)
    formato_cabecera = libro.add_format({"bold": True, "bg_color": "#EEF2F7", "border": 1})
    hoja.freeze_panes(1, 0)
    if seguro.width:
        hoja.autofilter(0, 0, max(seguro.height, 1), seguro.width - 1)
        for posicion, ancho in enumerate(preparada.anchos):
            hoja.set_column(posicion, posicion, ancho)
    hoja.write_row(0, 0, seguro.columns, formato_cabecera)
    sombreadas = (
        preparada.sombreado.to_list()
        if preparada.sombreado is not None
        else [False] * seguro.height
    )
    # Un formato explícito sustituye a «default_date_format»: las fechas de
    # las filas sombreadas necesitan el suyo con fondo, o saldrían como
    # número (43831).
    formato_grupo = libro.add_format({"bg_color": "#F2F2F2"})
    formato_grupo_fecha = libro.add_format({"bg_color": "#F2F2F2", "num_format": "yyyy-mm-dd"})
    formatos_grupo = [
        formato_grupo_fecha if tipo in (pl.Date, pl.Datetime) else formato_grupo
        for tipo in seguro.dtypes
    ]
    for numero, (fila, sombra) in enumerate(
        zip(seguro.iter_rows(), sombreadas, strict=True), start=1
    ):
        if sombra:
            for posicion, valor in enumerate(fila):
                hoja.write(numero, posicion, valor, formatos_grupo[posicion])
        else:
            hoja.write_row(numero, 0, fila)


def _avisar_una_vez(motivo: str) -> None:
    """Deja en el registro del servidor, una vez por proceso y motivo, que se usó el respaldo.

    Sólo el motivo, sin valores ni nombres de columna (regla 4 de seguridad).
    """
    if motivo in _MOTIVOS_AVISADOS:
        return
    _MOTIVOS_AVISADOS.add(motivo)
    logger.warning("escritor xlsx de respaldo: %s", motivo)


def _motivo_no_admitido(modulo: ModuleType, error: Exception) -> str:
    """El motivo para el registro: el tipo o la clase de valor, que el crate da sin datos."""
    if isinstance(error, modulo.TipoNoAdmitido):
        # El nombre del tipo Arrow no lleva datos (los anidados ocultan sus campos).
        return f"tipo no admitido: {error}"
    if isinstance(error, modulo.ValorNoAdmitido):
        # La clase de valor que pone el crate («decimal no finito»…), nunca el valor.
        return f"valor no admitido: {error}"
    return "contenido no admitido"


def _escribir_hojas(ruta: Path, hojas: list[HojaPreparada]) -> None:
    """Rust si está instalado y admite el contenido; si no, xlsxwriter."""
    modulo = _cruce_xlsx
    if modulo is None:
        _avisar_una_vez("no instalado")
    else:
        try:
            _escribir_con_rust(ruta, hojas)
            return
        except modulo.NoAdmitido as error:
            _avisar_una_vez(_motivo_no_admitido(modulo, error))
    _escribir_con_xlsxwriter(ruta, hojas)


def escribir_xlsx(
    marco: pl.DataFrame,
    ruta: Path,
    nombre_hoja: str = "Resultado",
    max_filas: int = 1_048_575,
    columna_grupo: str | None = None,
) -> Path:
    """Escribe el resultado como .xlsx (con Rust; xlsxwriter de respaldo).

    Con ``columna_grupo``, las filas de un grupo sí y otro no llevan un fondo
    gris muy claro, para ver dónde acaba cada grupo. La alternancia va por
    cambio de valor, no por la paridad del número: con un filtro, los números
    que quedan no son seguidos.
    """
    if marco.height > max_filas:
        raise DemasiadasFilas(
            f"El resultado tiene {marco.height:,} filas y Excel admite como máximo "
            f"{max_filas:,}. Descargue el resultado en formato CSV.".replace(",", " ")
        )
    _escribir_hojas(ruta, [_preparar_hoja(nombre_hoja, marco, columna_grupo)])
    return ruta


def escribir_libro_xlsx(
    hojas: list[tuple[str, pl.DataFrame]], ruta: Path, max_filas: int = 1_048_575
) -> Path:
    """Un libro de varias hojas, cada una con el formato de ``escribir_xlsx``.

    Los topes se comprueban todos antes de crear el archivo: un libro a medias
    no debe quedar en el disco.
    """
    for nombre, marco in hojas:
        if marco.height > max_filas:
            raise DemasiadasFilas(
                f"La hoja «{nombre}» tendría {marco.height:,} filas y Excel admite como "
                f"máximo {max_filas:,}.".replace(",", " ")
            )
    _escribir_hojas(ruta, [_preparar_hoja(nombre, marco) for nombre, marco in hojas])
    return ruta


def _filas_sombreadas(marco: pl.DataFrame, columna_grupo: str | None) -> pl.Series | None:
    """Verdadero en las filas del primer grupo, el tercero, el quinto…; ``None`` sin grupo."""
    if columna_grupo is None or columna_grupo not in marco.columns:
        return None
    grupo = pl.col(columna_grupo)
    cambio = (grupo != grupo.shift()).fill_null(True).cast(pl.Int64)
    return marco.select(
        (grupo.is_not_null() & (cambio.cum_sum() % 2 == 1)).alias("sombra")
    ).get_column("sombra")


def escribir(
    marco: pl.DataFrame,
    ruta: Path,
    formato: str = "xlsx",
    max_filas: int = 1_048_575,
    columna_grupo: str | None = None,
) -> Path:
    """Escribe el resultado en el formato solicitado (el CSV no lleva fondos)."""
    if formato == "csv":
        return escribir_csv(marco, ruta)
    return escribir_xlsx(marco, ruta, max_filas=max_filas, columna_grupo=columna_grupo)

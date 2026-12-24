"""Lectura de archivos tabulares (CSV y Excel) con detección automática.

Decisiones relevantes:

* El **formato se determina por el contenido real** del archivo (firma binaria),
  no por la extensión. Si ambos se contradicen se rechaza el archivo.
* Los CSV se leen **íntegramente como texto**. Es deliberado: preserva los ceros
  a la izquierda de folios, claves y CURP, que se perderían si polars infiriera
  tipos numéricos.
* Los Excel conservan los tipos nativos que entrega calamine; la conversión a
  texto se hace sólo sobre la columna que se compara (véase
  ``normalizacion.a_texto``).
"""

from __future__ import annotations

import codecs
import csv
import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import fastexcel
import polars as pl

from config import ajustes
from errores import (
    ArchivoCorrupto,
    ArchivoDemasiadoGrande,
    ArchivoVacio,
    ColumnaInexistente,
    DemasiadasColumnas,
    FormatoNoSoportado,
    HojaDemasiadoGrande,
    HojaInexistente,
)

FORMATO_CSV = "csv"
FORMATO_EXCEL = "excel"

_FIRMA_ZIP = b"PK\x03\x04"  # xlsx (es un zip)
_FIRMA_OLE2 = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # xls (formato antiguo)
_CODIFICACIONES = ("utf-8", "cp1252", "latin-1")
_DELIMITADORES = (",", ";", "\t", "|")
_BYTES_MUESTRA = 256 * 1024


@dataclass(frozen=True)
class ResultadoLectura:
    """Datos leídos y metadatos de cómo se interpretó el archivo."""

    datos: pl.DataFrame
    formato: str
    codificacion: str | None = None
    delimitador: str | None = None
    hojas: tuple[str, ...] = ()
    hoja_activa: str | None = None
    columnas_renombradas: tuple[tuple[str, str], ...] = ()
    avisos: tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# Detección
# ---------------------------------------------------------------------------


def detectar_formato(ruta: Path) -> str:
    """Determina el formato leyendo la firma binaria del archivo."""
    with ruta.open("rb") as fichero:
        cabecera = fichero.read(8)
    if not cabecera:
        raise ArchivoVacio("El archivo está vacío.")
    if cabecera.startswith(_FIRMA_ZIP) or cabecera.startswith(_FIRMA_OLE2):
        return FORMATO_EXCEL
    return FORMATO_CSV


def verificar_coherencia_extension(ruta: Path, formato: str) -> None:
    """Rechaza los archivos cuyo contenido no corresponde a su extensión."""
    extension = ruta.suffix.lower()
    if extension not in (".csv", ".xlsx", ".xls"):
        raise FormatoNoSoportado(
            "Sólo se admiten archivos .csv, .xlsx y .xls.",
            detalle=f"extensión recibida: {extension or 'sin extensión'}",
        )
    esperado = FORMATO_EXCEL if extension in (".xlsx", ".xls") else FORMATO_CSV
    if esperado != formato:
        legible = {
            FORMATO_EXCEL: "una hoja de cálculo",
            FORMATO_CSV: "un texto delimitado",
        }
        raise FormatoNoSoportado(
            "El contenido del archivo no corresponde a su extensión: la extensión "
            f"dice '{extension}' pero el contenido es {legible[formato]}. "
            "Vuelva a guardarlo en el formato correcto."
        )


def detectar_codificacion(muestra: bytes) -> str:
    """Devuelve la primera codificación con la que la muestra decodifica bien.

    Las marcas de orden de bytes se comprueban aparte porque ``utf-8-sig``
    también decodifica correctamente un archivo sin BOM, y entonces nunca se
    llegaría a distinguir uno de otro.
    """
    if muestra.startswith(codecs.BOM_UTF16_LE) or muestra.startswith(codecs.BOM_UTF16_BE):
        return "utf-16"
    if muestra.startswith(codecs.BOM_UTF8):
        return "utf-8-sig"
    for codificacion in _CODIFICACIONES:
        try:
            muestra.decode(codificacion)
        except UnicodeDecodeError:
            continue
        return codificacion
    return "latin-1"  # nunca falla; último recurso


def detectar_delimitador(texto: str) -> str:
    """Elige el delimitador que produce más columnas de forma consistente."""
    lineas = texto.splitlines()
    if len(lineas) > 1:
        lineas = lineas[:-1]  # la última línea de la muestra puede estar cortada
    lineas = [linea for linea in lineas if linea.strip()][:50]
    if not lineas:
        return ","

    mejor_delimitador = ","
    mejor_puntuacion = (0, 0)
    for candidato in _DELIMITADORES:
        try:
            filas = [fila for fila in csv.reader(lineas, delimiter=candidato) if fila]
        except csv.Error:
            continue
        if not filas:
            continue
        conteos = [len(fila) for fila in filas]
        campos = conteos[0]
        if campos < 2:
            continue
        consistente = 1 if len(set(conteos)) == 1 else 0
        puntuacion = (consistente, campos)
        if puntuacion > mejor_puntuacion:
            mejor_puntuacion = puntuacion
            mejor_delimitador = candidato
    return mejor_delimitador


# ---------------------------------------------------------------------------
# Cabeceras
# ---------------------------------------------------------------------------


def sanear_cabeceras(nombres: list[str]) -> tuple[list[str], list[tuple[str, str]]]:
    """Devuelve nombres únicos y no vacíos, junto con los cambios aplicados.

    Un nombre repetido recibe el primer sufijo libre desde ``_2``. Se recuerda por
    nombre el siguiente sufijo que probar (``siguiente``): empezar siempre desde
    ``_2`` costaba unas N²/2 vueltas con N columnas iguales, y una cabecera
    ``a,a,a,…`` de 256 KB ocupaba un hilo durante horas. El resultado es el mismo:
    ``usados`` sólo crece, así que los sufijos ya descartados siguen ocupados.
    """
    finales: list[str] = []
    renombradas: list[tuple[str, str]] = []
    usados: set[str] = set()
    siguiente: dict[str, int] = {}

    for posicion, original in enumerate(nombres, start=1):
        limpio = (original or "").strip()
        if not limpio or limpio.startswith("__UNNAMED__"):
            limpio = f"columna_{posicion}"
        candidato = limpio
        if candidato in usados:
            sufijo = siguiente.get(limpio, 2)
            candidato = f"{limpio}_{sufijo}"
            while candidato in usados:
                sufijo += 1
                candidato = f"{limpio}_{sufijo}"
            siguiente[limpio] = sufijo + 1
        usados.add(candidato)
        if candidato != (original or ""):
            renombradas.append((original or "", candidato))
        finales.append(candidato)
    return finales, renombradas


# Lo que fastexcel pone en lugar del nombre real: un sufijo a los repetidos
# («NOMBRE_1»), «__UNNAMED__n» a las vacías, a los verdadero o falso y a las fechas,
# y un número sin «.0» («2026» por 2026.0). Sólo entonces se vuelve a leer la
# cabecera: aunque se pida una fila, fastexcel analiza la hoja entera otra vez, y
# eso era casi la mitad de lo que tardaba subir un .xlsx.
_NOMBRE_DUDOSO = re.compile(r"_\d+$|__UNNAMED__")


def _nombres_dudosos(nombres: list[str]) -> bool:
    for nombre in nombres:
        if _NOMBRE_DUDOSO.search(nombre):
            return True
        try:
            float(nombre)
        except ValueError:
            continue
        return True
    return False


def _aplicar_cabeceras(
    marco: pl.DataFrame, nombres_reales: list[str] | None = None
) -> tuple[pl.DataFrame, tuple[tuple[str, str], ...]]:
    """Aplica nuestro saneado de cabeceras al marco.

    ``nombres_reales`` son los nombres tal cual aparecen en el archivo. Se pasan
    porque polars y fastexcel deshacen los duplicados con convenciones distintas
    (``NOMBRE_duplicated_0`` y ``NOMBRE_1``); partiendo del original aplicamos
    una única convención propia, ``NOMBRE_2``.
    """
    origen = (
        nombres_reales
        if nombres_reales is not None and len(nombres_reales) == marco.width
        else list(marco.columns)
    )
    finales, renombradas = sanear_cabeceras(origen)
    if finales != list(marco.columns):
        marco.columns = finales
    return marco, tuple(renombradas)


def _avisos_por_renombrado(renombradas: tuple[tuple[str, str], ...]) -> tuple[str, ...]:
    if not renombradas:
        return ()
    detalle = ", ".join(
        f"'{original or '(sin nombre)'}' -> '{nuevo}'" for original, nuevo in renombradas[:5]
    )
    resto = "" if len(renombradas) <= 5 else f" y {len(renombradas) - 5} mas"
    return (
        f"Se renombraron {len(renombradas)} columnas con nombre repetido o vacío: "
        f"{detalle}{resto}.",
    )


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------


def _convertir_a_utf8(origen: Path, codificacion: str) -> io.BytesIO:
    """Recodifica el archivo a UTF-8 en memoria, por bloques de 1 MB."""
    decodificador = codecs.getincrementaldecoder(codificacion)()
    destino = io.BytesIO()
    with origen.open("rb") as fichero:
        while bloque := fichero.read(1 << 20):
            destino.write(decodificador.decode(bloque).encode("utf-8"))
    destino.write(decodificador.decode(b"", True).encode("utf-8"))
    destino.seek(0)
    return destino


def leer_csv(
    ruta: Path, codificacion: str | None = None, delimitador: str | None = None
) -> ResultadoLectura:
    """Lee un CSV detectando codificación y delimitador si no se indican."""
    with ruta.open("rb") as fichero:
        muestra = fichero.read(_BYTES_MUESTRA)
    if not muestra.strip():
        raise ArchivoVacio("El archivo está vacío o sólo contiene espacios.")

    codificacion = codificacion or detectar_codificacion(muestra)
    texto_muestra = muestra.decode(codificacion, errors="replace")
    delimitador = delimitador or detectar_delimitador(texto_muestra)
    # Antes de que polars lea nada: con miles de columnas, la lectura y todo lo que
    # viene después (describir, renombrar) se comen la memoria y la CPU del servidor.
    reales = _comprobar_cabecera_csv(
        texto_muestra, delimitador, entera=len(muestra) < _BYTES_MUESTRA
    )

    origen: Any = ruta if codificacion == "utf-8" else _convertir_a_utf8(ruta, codificacion)
    opciones: dict[str, Any] = {
        "separator": delimitador,
        "infer_schema_length": 0,  # todo como texto: preserva ceros a la izquierda
        "has_header": True,
        "empty_string_is_null": True,
        "truncate_ragged_lines": False,
    }

    try:
        marco = pl.read_csv(origen, **opciones)
    except pl.exceptions.ComputeError as error:
        raise ArchivoCorrupto(
            "No se pudo interpretar el archivo CSV. Es posible que el delimitador "
            f"detectado ('{delimitador}') no sea el correcto o que alguna fila "
            "tenga más campos que la cabecera.",
            detalle=str(error)[:300],
        ) from error

    _comprobar_columnas(marco.width)
    marco, renombradas = _aplicar_cabeceras(marco, reales)
    _validar_contenido(marco)
    return ResultadoLectura(
        datos=marco,
        formato=FORMATO_CSV,
        codificacion=codificacion,
        delimitador=delimitador,
        columnas_renombradas=renombradas,
        avisos=_avisos_por_renombrado(renombradas),
    )


# Referencias de celda en el XML de una hoja. La forma que escriben Excel y openpyxl
# («<c r="B12"») se busca por su principio literal, que es rápido; un trozo con otra
# forma (un prefijo de espacio de nombres, «r» detrás de otro atributo, celdas sin
# «r») se revisa con la búsqueda general, más lenta pero completa.
_CELDA_HABITUAL = re.compile(rb'<c r="([A-Z]{1,3})([0-9]{1,8})"')
_REFERENCIA = re.compile(rb'\br="([A-Za-z]{0,3})([0-9]{1,8})"')
_TROZO_HOJA = 4 * 1024 * 1024
_MAX_BYTES_ESTRUCTURA = 16 * 1024 * 1024


def _columna(letras: bytes) -> int:
    numero = 0
    for letra in letras.upper():
        numero = numero * 26 + letra - 64
    return numero


def _la_mayor(valores: list[bytes]) -> bytes:
    """La mayor referencia (números o letras de columna) sin convertir cada una: primero
    la más larga, y entre ésas la mayor."""
    largo = max(map(len, valores))
    return max(valor for valor in valores if len(valor) == largo)


def _parte_de_la_hoja(paquete: zipfile.ZipFile, hoja: str) -> str | None:
    """La parte del zip de la hoja ``hoja`` (como la buscan Excel y openpyxl)."""
    from xml.etree import ElementTree

    principal = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    relaciones = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    paquete_rel = "http://schemas.openxmlformats.org/package/2006/relationships"
    for nombre in ("xl/workbook.xml", "xl/_rels/workbook.xml.rels"):
        if paquete.getinfo(nombre).file_size > _MAX_BYTES_ESTRUCTURA:
            return None
    libro = ElementTree.fromstring(paquete.read("xl/workbook.xml"))
    rels = ElementTree.fromstring(paquete.read("xl/_rels/workbook.xml.rels"))
    destino_de = {
        r.get("Id"): r.get("Target", "") for r in rels.iter(f"{{{paquete_rel}}}Relationship")
    }
    for elemento in libro.iter(f"{{{principal}}}sheet"):
        if elemento.get("name") == hoja:
            destino = destino_de.get(elemento.get(f"{{{relaciones}}}id"), "")
            if not destino:
                return None
            return destino.lstrip("/") if destino.startswith("/") else f"xl/{destino}"
    return None


def _comprobar_area_xlsx(ruta: Path, hoja: str) -> None:
    """Rechaza una hoja que llega demasiado lejos antes de dársela al lector.

    calamine reserva la hoja entera, de la primera a la última fila y columna con algo,
    unos 32 bytes por celda, y si no puede, Rust aborta el proceso: un .xlsx de unos KB
    con una celda en XFD1048576 pedía 512 GB y tumbaba el servidor de todos (visto el
    9-11-2026). Aquí se recorre el XML de la hoja en flujo, sin cargarlo, y se toma la
    mayor fila y la mayor columna de las referencias. Lo que no es un zip de Excel, o no
    se entiende, lo dirá después el lector."""
    try:
        with zipfile.ZipFile(ruta) as paquete:
            parte = _parte_de_la_hoja(paquete, hoja)
            if parte is None or parte not in paquete.namelist():
                return
            fila_maxima = 0
            letras_maximas = b""
            cola = b""
            with paquete.open(parte) as datos:
                while True:
                    trozo = datos.read(_TROZO_HOJA)
                    if not trozo:
                        break
                    texto = cola + trozo
                    corte = texto.rfind(b"<")
                    if corte <= 0:
                        corte = len(texto)
                    bloque, cola = texto[:corte], texto[corte:]
                    habitual = bloque.count(b"<c ") == bloque.count(b'<c r="') and (
                        b":c " not in bloque
                    )
                    patron = _CELDA_HABITUAL if habitual else _REFERENCIA
                    referencias = patron.findall(bloque)
                    if not referencias:
                        continue
                    fila_maxima = max(fila_maxima, int(_la_mayor([f for _, f in referencias])))
                    letras = _la_mayor(list({c.upper() for c, _ in referencias if c}) or [b"A"])
                    if (len(letras), letras) > (len(letras_maximas), letras_maximas):
                        letras_maximas = letras
    except (OSError, KeyError, ValueError, zipfile.BadZipFile, SyntaxError):
        return
    columnas = _columna(letras_maximas) if letras_maximas else 1
    area = fila_maxima * columnas
    if area > ajustes.max_area_hoja_excel:
        raise HojaDemasiadoGrande(
            f"La hoja «{hoja}» llega hasta la fila {fila_maxima:,} y la columna "
            f"{letras_maximas.decode()} ({area:,} celdas contando las vacías de en medio), y "
            f"se admiten como máximo {ajustes.max_area_hoja_excel:,}. Suele pasar cuando hay "
            "algo escrito muy lejos de los datos (un espacio o un formato en la última fila o "
            "columna de Excel): borre las filas y columnas sobrantes y vuelva a subirlo.".replace(
                ",", " "
            )
        )


def _comprobar_columnas(columnas: int) -> None:
    maximo = ajustes.max_columnas_archivo
    if columnas > maximo:
        raise DemasiadasColumnas(
            f"El archivo tiene {columnas:,} columnas y se admiten como máximo "
            f"{maximo:,}. Quite las columnas que no necesite y vuelva a subirlo.".replace(",", " ")
        )


def _comprobar_cabecera_csv(texto_muestra: str, delimitador: str, entera: bool) -> list[str] | None:
    """Cuenta las columnas de la cabecera y devuelve sus nombres tal cual.

    Los nombres, como los escribe el archivo (respetando comillas y saltos internos):
    polars deshace los repetidos a su manera y aquí se aplica la nuestra.

    ``entera`` dice si la muestra es el archivo completo. Si no lo es y la primera
    fila no termina dentro de la muestra (256 KB), se rechaza: no se pueden contar
    sus columnas sin leerla entera, y ningún archivo real tiene una cabecera así.
    """
    flujo = io.StringIO(texto_muestra)
    try:
        cabecera = next(csv.reader(flujo, delimiter=delimitador))
    except StopIteration:
        return None
    except csv.Error as error:
        # Un campo de la cabecera de más de 128 KB (el límite del módulo csv).
        raise DemasiadasColumnas(
            "La primera fila del archivo (la de los nombres de las columnas) es demasiado "
            "larga para ser una cabecera. Compruebe que el archivo es el correcto y que "
            "la primera fila tiene los nombres de las columnas."
        ) from error
    leido = texto_muestra[: flujo.tell()]
    if not entera and not leido.endswith(("\n", "\r")):
        raise DemasiadasColumnas(
            "La primera fila del archivo (la de los nombres de las columnas) ocupa más de "
            f"{_BYTES_MUESTRA // 1024} KB: tiene demasiadas columnas o no es una cabecera. "
            "Compruebe que el archivo es el correcto y quite las columnas que no necesite."
        )
    _comprobar_columnas(len(cabecera))
    return cabecera


# ---------------------------------------------------------------------------
# Excel
# ---------------------------------------------------------------------------


def verificar_expansion_razonable(ruta: Path, maximo: int) -> None:
    """Rechaza los .xlsx que se expandirían hasta agotar la memoria.

    Un .xlsx es un zip, así que el límite de tamaño de subida no acota lo que
    ocupa una vez descomprimido. El directorio central del zip declara los
    tamaños reales, y leerlo no cuesta nada: no hay que descomprimir para
    saberlo.
    """
    if not zipfile.is_zipfile(ruta):
        return  # .xls antiguo: no es un zip
    try:
        with zipfile.ZipFile(ruta) as comprimido:
            expandido = sum(entrada.file_size for entrada in comprimido.infolist())
    except zipfile.BadZipFile as error:
        raise ArchivoCorrupto("El archivo de Excel está dañado y no se pudo abrir.") from error
    if expandido > maximo:
        raise ArchivoDemasiadoGrande(
            "El contenido del archivo, una vez descomprimido, supera "
            f"{maximo // (1024 * 1024)} MB y no se puede procesar con seguridad."
        )


def _abrir_libro(ruta: Path) -> Any:
    verificar_expansion_razonable(ruta, ajustes.max_bytes_descomprimido)
    try:
        return fastexcel.read_excel(str(ruta))
    except Exception as error:
        raise ArchivoCorrupto(
            "No se pudo abrir el libro de Excel. Puede estar dañado o protegido con contraseña.",
            detalle=str(error)[:300],
        ) from error


def listar_hojas(ruta: Path) -> tuple[str, ...]:
    """Devuelve los nombres de las hojas de un libro de Excel."""
    return tuple(_abrir_libro(ruta).sheet_names)


def leer_excel(ruta: Path, hoja: str | None = None) -> ResultadoLectura:
    """Lee una hoja de un libro de Excel (la primera si no se indica ninguna)."""
    libro = _abrir_libro(ruta)
    hojas = tuple(libro.sheet_names)
    if not hojas:
        raise ArchivoVacio("El libro de Excel no contiene ninguna hoja.")
    if hoja is not None and hoja not in hojas:
        raise HojaInexistente(
            f"La hoja '{hoja}' no existe en el libro.",
            detalle="hojas disponibles: " + ", ".join(hojas),
        )
    hoja_activa = hoja or hojas[0]
    _comprobar_area_xlsx(ruta, hoja_activa)

    try:
        # Con la muestra de 1 000 filas de fastexcel, un dato de otro tipo más abajo (un
        # «8300O» entre números) se perdía sin avisar. Mirarlas todas cuesta lo mismo.
        marco = libro.load_sheet(hoja_activa, schema_sample_rows=None).to_polars()
        nombres_reales = list(marco.columns)
        if _nombres_dudosos(nombres_reales):
            # Los nombres reales de la cabecera se leen aparte (una sola fila) para
            # no heredar el renombrado automático de fastexcel ni perder los tipos
            # nativos de la hoja, que sí se conservan en la lectura normal.
            cabeceras = libro.load_sheet(hoja_activa, header_row=None, n_rows=1).to_polars()
            nombres_reales = ["" if valor is None else str(valor) for valor in cabeceras.row(0)]
    except Exception as error:
        raise ArchivoCorrupto(
            f"No se pudo leer la hoja '{hoja_activa}'.", detalle=str(error)[:300]
        ) from error

    # Excel no admite más de 16 384 columnas, pero así el mensaje es el mismo que en
    # un CSV y el tope, el del ajuste.
    _comprobar_columnas(marco.width)
    marco, renombradas = _aplicar_cabeceras(marco, nombres_reales)
    _validar_contenido(marco)
    return ResultadoLectura(
        datos=marco,
        formato=FORMATO_EXCEL,
        hojas=hojas,
        hoja_activa=hoja_activa,
        columnas_renombradas=renombradas,
        avisos=_avisos_por_renombrado(renombradas),
    )


def hay_filas_vacias_arriba(ruta: Path, hoja: str | None) -> bool:
    """Si la primera fila de la hoja (o línea del CSV) está vacía.

    Los lectores se saltan esas filas, y entonces la cabecera no está en la fila 1: quien
    señale filas por su número tiene que saberlo."""
    if detectar_formato(ruta) == FORMATO_CSV:
        with ruta.open("rb") as fichero:
            muestra = fichero.read(_BYTES_MUESTRA)
        texto = muestra.decode(detectar_codificacion(muestra), errors="replace")
        return texto.lstrip("\ufeff").startswith(("\r", "\n"))
    libro = _abrir_libro(ruta)
    try:
        primera = libro.load_sheet(
            hoja or libro.sheet_names[0], header_row=None, skip_rows=0, n_rows=1, dtypes="string"
        ).to_polars()
    except Exception as error:
        raise ArchivoCorrupto(
            "No se pudo leer la primera fila de la hoja.", detalle=str(error)[:300]
        ) from error
    return primera.is_empty() or all(valor is None for valor in primera.row(0))


# ---------------------------------------------------------------------------
# Entrada única
# ---------------------------------------------------------------------------


def leer_archivo(
    ruta: Path, hoja: str | None = None, validar_extension: bool = True
) -> ResultadoLectura:
    """Lee un archivo tabular detectando su formato por el contenido."""
    if not ruta.exists() or ruta.stat().st_size == 0:
        raise ArchivoVacio("El archivo está vacío.")
    formato = detectar_formato(ruta)
    if validar_extension:
        verificar_coherencia_extension(ruta, formato)
    if formato == FORMATO_EXCEL:
        return leer_excel(ruta, hoja)
    return leer_csv(ruta)


def _validar_contenido(marco: pl.DataFrame) -> None:
    if marco.width == 0:
        raise ArchivoCorrupto("No se detectó ninguna columna en el archivo.")
    if marco.height == 0:
        raise ArchivoVacio("El archivo tiene cabecera pero ninguna fila de datos.")


# ---------------------------------------------------------------------------
# Presentación y persistencia
# ---------------------------------------------------------------------------


def vista_previa(marco: pl.DataFrame, filas: int = 5) -> dict[str, Any]:
    """Primeras filas como listas de texto, listas para serializar a JSON."""
    recorte = marco.head(filas)
    return {
        "columnas": list(recorte.columns),
        "filas": [
            [None if valor is None else str(valor) for valor in fila]
            for fila in recorte.iter_rows()
        ],
    }


# Por encima de estas filas, el recuento de valores distintos pasa a ser
# aproximado: sirve igual para proponer una columna clave y evita que subir un
# archivo grande se quede parado contando.
_FILAS_RECUENTO_EXACTO = 100_000


def describir_columnas(marco: pl.DataFrame, ejemplos: int = 3) -> list[dict[str, Any]]:
    """Metadatos por columna para el paso de selección.

    Incluye cuántos valores distintos tiene cada columna, que es lo que permite
    a la interfaz proponer una columna clave razonable y, sobre todo, avisar
    cuando la elegida no identifica cada fila.
    """
    exacto = marco.height <= _FILAS_RECUENTO_EXACTO
    descripcion: list[dict[str, Any]] = []
    for nombre in marco.columns:
        serie = marco.get_column(nombre)
        muestras = serie.drop_nulls().cast(pl.String, strict=False).head(ejemplos).to_list()
        distintos = serie.n_unique() if exacto else serie.approx_n_unique()
        descripcion.append(
            {
                "nombre": nombre,
                "tipo": str(serie.dtype),
                "no_nulos": int(serie.len() - serie.null_count()),
                "unicos": int(distintos) if isinstance(distintos, int | float) else 0,
                "unicos_exactos": exacto,
                "ejemplos": [valor for valor in muestras if valor is not None],
            }
        )
    return descripcion


def perfil_columna(marco: pl.DataFrame, nombre: str, ejemplos: int = 10) -> dict[str, Any]:
    """Perfil de una columna concreta: nulos, únicos, longitud media y ejemplos."""
    if nombre not in marco.columns:
        raise ColumnaInexistente(f"La columna '{nombre}' no existe en el archivo.")
    serie = marco.get_column(nombre).cast(pl.String, strict=False).drop_nulls()
    no_vacios = serie.filter(serie.str.strip_chars() != "")
    media = no_vacios.str.len_chars().mean() if len(no_vacios) else None
    longitud_media = float(media) if isinstance(media, int | float) else 0.0
    total = marco.height
    return {
        "nombre": nombre,
        "tipo": str(marco.get_column(nombre).dtype),
        "total": total,
        "no_nulos": len(no_vacios),
        "vacios": int(total - len(no_vacios)),
        "unicos": int(no_vacios.n_unique()),
        "longitud_media": round(longitud_media, 1),
        "ejemplos": no_vacios.unique(maintain_order=True).head(ejemplos).to_list(),
    }


def guardar_parquet(marco: pl.DataFrame, ruta: Path) -> None:
    """Persiste el marco para reutilizarlo entre peticiones sin volver a parsear."""
    marco.write_parquet(ruta, compression="zstd")


def leer_parquet(ruta: Path) -> pl.DataFrame:
    """Recupera un marco previamente guardado en la sesión."""
    if not ruta.exists():
        raise ArchivoCorrupto("Los datos de la sesión ya no están disponibles.")
    return pl.read_parquet(ruta)

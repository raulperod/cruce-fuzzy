"""Escritura del archivo base conservando su formato.

El archivo base se vuelve a repartir, así que no puede perder su aspecto:
colores de cabecera, anchos de columna, formatos de fecha, autofiltro,
validaciones y reglas de formato condicional. Por eso **no se regenera** con
xlsxwriter, sino que se abre el libro original con openpyxl y se escriben
**sólo las celdas que cambian**.

Verificado sobre un libro real de trabajo: de 396 celdas, las 394 no tocadas
quedaron idénticas, y se conservaron negrita y color de cabecera, anchos,
formato de fecha, autofiltro, formato condicional y la configuración de
impresión. Lo único que se pierde es ``printerSettings.bin``, un bloque binario
con la impresora física; nada visible.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import unicodedata
import warnings
from collections.abc import Callable, Sequence
from copy import copy
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

import polars as pl

from config import ajustes
from errores import ArchivoCorrupto, ConfiguracionInvalida
from modelos.reglas import OpcionesReglas
from servicios.comentarios_hilo import leer_hilos, restaurar_hilos
from servicios.consolidacion import Cambio, GrupoSeparado
from servicios.imagenes import copiar_imagenes
from servicios.lectura_archivos import sanear_cabeceras
from servicios.vinculos_externos import leer_vinculos, restaurar_vinculos

registro = logging.getLogger("cruce_fuzzy.escritura_base")


def _abrir_libro(ruta: Path) -> Any:
    """Abre el libro con openpyxl sin los avisos de que descarta la extensión
    «x14»: lo que importa de ella lo recuperan `_validaciones_x14` y
    `_formatos_x14`.

    Con los vínculos a otros libros (``keep_links=True``): una fórmula como
    ``[1]Hoja1!A1`` apunta al libro externo número 1, y sin él Excel no abre el
    archivo, ni reparándolo (comprobado con Excel de escritorio el 8-11-2026). Del 7
    al 8-11 se quitaban, para que la copia no llevara la ruta del otro libro ni sus
    valores en caché, y las copias de libros con vínculos salían rotas. La copia los
    lleva igual que el original que se subió.

    Las imágenes, como dice ``servicios/imagenes.py``, que al importarse cambia cómo las
    lee openpyxl."""
    from openpyxl import load_workbook

    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Data Validation extension is not supported")
        warnings.filterwarnings(
            "ignore", message="Conditional Formatting extension is not supported"
        )
        return load_workbook(ruta, keep_links=True)


def _escribir_dato(celda: Any, valor: Any) -> None:
    """Escribe un dato que viene de un archivo de la persona usuaria.

    openpyxl da tipo fórmula a cualquier texto que empiece por «=» y tipo error
    a «#N/A»: un dato así se convertiría en algo que Excel calcula. Un texto se
    guarda siempre como texto, tal cual (regla de seguridad 7)."""
    celda.value = valor
    if isinstance(valor, str):
        celda.data_type = "s"


def _cabeceras_de_la_hoja(hoja: Any, fila_cabecera: int) -> list[str]:
    return [
        "" if celda.value is None else str(celda.value)
        for celda in next(hoja.iter_rows(min_row=fila_cabecera, max_row=fila_cabecera))
    ]


def verificar_correspondencia(
    hoja: Any,
    columnas_base: list[str],
    de_que: str = "del archivo base",
    *,
    fila_cabecera: int = 1,
) -> list[str]:
    """Comprueba que la hoja es la que se leyó, columna por columna.

    Si no coincide, escribir por posición pondría los datos en la columna
    equivocada. Ante la duda no se escribe: se avisa. ``de_que`` nombra el
    archivo en el mensaje («de la versión nueva», al comparar), y ``fila_cabecera`` es
    la fila donde se leyeron los nombres: los datos empiezan en la siguiente.
    """
    cabeceras, _ = sanear_cabeceras(_cabeceras_de_la_hoja(hoja, fila_cabecera))
    if len(cabeceras) < len(columnas_base):
        raise ConfiguracionInvalida(
            f"La hoja {de_que} tiene menos columnas de las que se leyeron. "
            "No se escribe nada para no descuadrar los datos."
        )
    descuadradas = [
        f"posición {posicion + 1}: se esperaba '{esperada}' y hay '{cabeceras[posicion]}'"
        for posicion, esperada in enumerate(columnas_base)
        if cabeceras[posicion] != esperada
    ]
    if descuadradas:
        raise ConfiguracionInvalida(
            f"Las cabeceras {de_que} no coinciden con las que se leyeron. "
            "No se escribe nada para no descuadrar los datos.",
            detalle="; ".join(descuadradas[:3]),
        )
    return cabeceras


def escribir_base_actualizada(
    ruta_origen: Path,
    hoja_activa: str,
    columnas_base: list[str],
    cambios: list[Cambio],
    destino: Path,
    *,
    fila_cabecera: int = 1,
) -> Path:
    """Copia el libro original a ``destino`` con los cambios aplicados."""
    try:
        import openpyxl  # noqa: F401  (sólo para avisar si falta)
    except ImportError as error:  # pragma: no cover - dependencia declarada
        raise ArchivoCorrupto(
            "Falta la biblioteca openpyxl para conservar el formato del archivo base."
        ) from error

    if ruta_origen.suffix.lower() != ".xlsx":
        raise ConfiguracionInvalida(
            "Para conservar el formato, el archivo base debe ser .xlsx. "
            "Vuelva a guardarlo en ese formato o descargue el resultado sin formato."
        )

    try:
        libro = _abrir_libro(ruta_origen)
    except Exception as error:
        raise ArchivoCorrupto(
            "No se pudo abrir el archivo base para escribir los cambios.",
            detalle=str(error)[:300],
        ) from error

    if hoja_activa not in libro.sheetnames:
        raise ConfiguracionInvalida(f"La hoja '{hoja_activa}' ya no está en el archivo base.")
    hoja = libro[hoja_activa]
    verificar_correspondencia(hoja, columnas_base, fila_cabecera=fila_cabecera)

    posicion_de = {nombre: indice + 1 for indice, nombre in enumerate(columnas_base)}
    escritas = 0
    for cambio in cambios:
        columna = posicion_de.get(cambio.columna)
        if columna is None:
            continue
        _escribir_dato(
            hoja.cell(row=cambio.fila_base + fila_cabecera + 1, column=columna),
            cambio.valor_crudo,
        )
        escritas += 1

    _restaurar_x14(libro, ruta_origen)

    try:
        libro.save(destino)
    finally:
        libro.close()
    restaurar_hilos(leer_hilos(ruta_origen), destino)
    restaurar_vinculos(leer_vinculos(ruta_origen), destino)

    registro.info("base actualizada: %d celdas escritas conservando el formato", escritas)
    return destino


@dataclass(frozen=True)
class ResultadoEscrituraLimpieza:
    """Qué pasó con cada cambio pedido. Los que no se escriben se cuentan en
    vez de fallar: el resto de la limpieza sigue siendo válido."""

    escritas: int
    con_formula: int
    no_coinciden: int


def escribir_limpieza(
    ruta_origen: Path,
    hoja_activa: str,
    columnas_base: list[str],
    cambios: pl.DataFrame,
    destino: Path,
    progreso: Callable[[str, int, int], None] | None = None,
    *,
    fila_cabecera: int = 1,
) -> ResultadoEscrituraLimpieza:
    """Copia el libro a ``destino`` con las celdas limpiadas, y nada más.

    ``cambios`` es ``ResultadoLimpieza.cambios``: ``fila`` (índice 0 de la fila
    de datos), ``columna``, ``antes`` y ``despues`` (nulo = la celda queda
    vacía). Una celda con fórmula no se toca, y tampoco una que ya no contiene
    el texto ``antes`` (o que es un número): sería escribir sobre algo que la
    limpieza no vio. ``progreso`` puede lanzar ``TareaCancelada``; no se traga.

    Fases, como las demás copias con formato: «abriendo» mientras openpyxl
    carga el libro (con un libro grande es lo que más tarda, y no tiene cuenta
    que dar), «escribiendo» con las celdas revisadas, y «guardando» al final.
    """
    if ruta_origen.suffix.lower() != ".xlsx":
        raise ConfiguracionInvalida(
            "Para conservar el formato, el archivo debe ser .xlsx. "
            "Vuelva a guardarlo en ese formato o descargue el resultado sin formato."
        )

    total = cambios.height
    if progreso is not None:
        progreso("abriendo", 0, 1)
    try:
        libro = _abrir_libro(ruta_origen)
    except Exception as error:
        raise ArchivoCorrupto(
            "No se pudo abrir el archivo para escribir la limpieza.",
            detalle=str(error)[:300],
        ) from error

    try:
        if hoja_activa not in libro.sheetnames:
            raise ConfiguracionInvalida(f"La hoja '{hoja_activa}' ya no está en el archivo.")
        hoja = libro[hoja_activa]
        verificar_correspondencia(hoja, columnas_base, "del archivo", fila_cabecera=fila_cabecera)
        if progreso is not None:
            progreso("escribiendo", 0, total)

        posicion_de = {nombre: indice + 1 for indice, nombre in enumerate(columnas_base)}
        # Una sola vez: en openpyxl, `max_row` recorre todas las celdas de la
        # hoja en cada consulta. Dentro del bucle hacía la escritura cuadrática
        # (80 000 filas: 5 000 celdas en 35 s). El bucle no añade filas, así
        # que no cambia.
        ultima_fila = hoja.max_row
        escritas = con_formula = no_coinciden = 0
        for hechas, (fila, columna, antes, despues) in enumerate(
            cambios.select("fila", "columna", "antes", "despues").iter_rows(), start=1
        ):
            posicion = posicion_de.get(str(columna))
            numero_fila = int(fila) + fila_cabecera + 1
            if posicion is None or numero_fila > ultima_fila:
                # Fuera de la hoja: `hoja.cell` crearía una celda vacía y
                # ampliaría su dimensión.
                no_coinciden += 1
            else:
                celda = hoja.cell(row=numero_fila, column=posicion)
                if celda.data_type == "f":
                    con_formula += 1
                elif not isinstance(celda.value, str) or not (
                    celda.value == antes or (antes == "" and not celda.value.strip())
                ):
                    # Una celda de sólo blancos llega al lector como texto vacío:
                    # es la misma celda que el motor propone vaciar.
                    no_coinciden += 1
                else:
                    _escribir_dato(celda, despues)
                    escritas += 1
            if (
                progreso is not None
                and hechas % ajustes.intervalo_progreso_limpieza == 0
                and hechas < total
            ):
                progreso("escribiendo", hechas, total)

        if progreso is not None:
            progreso("escribiendo", total, total)
            progreso("guardando", total, total)
        _restaurar_x14(libro, ruta_origen)
        libro.save(destino)
    finally:
        libro.close()
    restaurar_hilos(leer_hilos(ruta_origen), destino)
    restaurar_vinculos(leer_vinculos(ruta_origen), destino)

    registro.info(
        "limpieza escrita: %d celdas, %d con fórmula y %d que no coincidían",
        escritas,
        con_formula,
        no_coinciden,
    )
    return ResultadoEscrituraLimpieza(escritas, con_formula, no_coinciden)


def _restaurar_x14(
    libro: Any, ruta_origen: Path, ajustar: Callable[[str, str], str] | None = None
) -> None:
    """openpyxl descarta al abrir lo que Excel guarda en la extensión «x14»:
    las listas que toman sus opciones de otra hoja y el formato condicional
    que compara con otra hoja. Se devuelven a todas las hojas antes de
    guardar, o el archivo los perdería.

    ``ajustar(título de hoja, rango) -> rango`` permite cambiar sus rangos al
    devolverlos (al unir, se alargan hasta la nueva última fila)."""
    for hoja_libro in libro.worksheets:
        # Una sola lectura del XML de cada hoja para las dos cosas: con una hoja
        # grande, analizarla es lo que cuesta.
        hoja_xml = _xml_de_hoja(ruta_origen, hoja_libro.title)
        for validacion in _validaciones_x14(hoja_xml):
            if ajustar is not None:
                validacion.sqref = ajustar(hoja_libro.title, str(validacion.sqref))
            hoja_libro.add_data_validation(validacion)
        for rango, regla in _formatos_x14(hoja_xml):
            if ajustar is not None:
                rango = ajustar(hoja_libro.title, rango)
            hoja_libro.conditional_formatting.add(rango, regla)


def _alargar_rangos(
    sqref: str, ultima_original: int, nueva_ultima: int, primera_de_datos: int = 2
) -> str:
    """Alarga hasta ``nueva_ultima`` los rangos que cubrían todos los datos.

    Un rango que empieza en la cabecera o en la primera fila de datos y llega
    al menos hasta la última fila de datos (``C2:C100`` con datos hasta la 4)
    se pensó para «toda la columna»: al añadir filas debajo tiene que
    seguirlas. Los demás, y los que ya llegaban más lejos, quedan igual.
    """
    from openpyxl.utils import get_column_letter
    from openpyxl.utils.cell import range_boundaries

    alargados = []
    for rango in sqref.split():
        min_col, min_row, max_col, max_row = range_boundaries(rango)
        if (
            min_row is not None
            and max_row is not None
            and min_row <= primera_de_datos
            and max_row >= ultima_original
            and nueva_ultima > max_row
        ):
            rango = (
                f"{get_column_letter(min_col or 1)}{min_row}:"
                f"{get_column_letter(max_col or min_col or 1)}{nueva_ultima}"
            )
        alargados.append(rango)
    return " ".join(alargados)


def escribir_union_con_formato(
    ruta_primero: Path,
    hoja_activa: str,
    columnas_primero: list[str],
    filas_primero: int,
    resultado: Any,
    destino: Path,
    progreso: Callable[[str, int, int], None] | None = None,
    *,
    fila_cabecera: int = 1,
) -> Path:
    """Copia del primer libro con las filas de los demás archivos debajo.

    ``resultado`` es el ``union.ResultadoUnion``: sus primeras
    ``filas_primero`` filas son las del primer archivo, que ya están en el
    libro (sólo se les escribe la columna de origen). Las demás se escriben
    debajo con el formato de la primera fila de datos de su columna; las
    columnas que sólo traen otros archivos van a la derecha. Nunca se escribe
    sobre ``ruta_primero``.
    """
    from openpyxl.formatting.formatting import ConditionalFormattingList

    from servicios.generacion_salida import escapar_formulas

    def informar(fase: str, hechas: int, total: int) -> None:
        if progreso is not None:
            progreso(fase, hechas, total)

    if ruta_primero.suffix.lower() != ".xlsx":
        raise ConfiguracionInvalida(
            "Para conservar el formato, ponga primero un libro de Excel (.xlsx)."
        )
    informar("abriendo", 0, 1)
    try:
        libro = _abrir_libro(ruta_primero)
    except Exception as error:
        raise ArchivoCorrupto(
            "No se pudo abrir el primer archivo para unir conservando su formato.",
            detalle=str(error)[:300],
        ) from error
    if hoja_activa not in libro.sheetnames:
        raise ConfiguracionInvalida(f"La hoja '{hoja_activa}' ya no está en el primer archivo.")
    hoja = libro[hoja_activa]
    cabeceras = verificar_correspondencia(
        hoja, columnas_primero, de_que="del primer archivo", fila_cabecera=fila_cabecera
    )

    primera = fila_cabecera + 1

    # Dónde va cada columna del resultado: las del primero en su sitio, las
    # demás (y la de origen) a continuación de las cabeceras que hay.
    posicion: dict[str, int] = {}
    # Un título más ancho que la tabla también da celdas vacías a la derecha de los nombres.
    ancho = len(columnas_primero) if fila_cabecera > 1 else len(cabeceras)
    siguiente = ancho + 1
    for columna in resultado.plan.columnas:
        propia = columna.origenes.get(0)
        if propia is not None and propia in columnas_primero:
            posicion[columna.nombre] = columnas_primero.index(propia) + 1
        else:
            posicion[columna.nombre] = siguiente
            siguiente += 1
    if resultado.nombre_origen is not None:
        posicion[resultado.nombre_origen] = siguiente
        siguiente += 1

    estilos = EstilosCopiados()
    ultima_cabecera = hoja.cell(row=fila_cabecera, column=max(len(columnas_primero), 1))
    for nombre, numero in posicion.items():
        if numero > ancho:
            celda = hoja.cell(row=fila_cabecera, column=numero)
            _copiar_celda(ultima_cabecera, celda, estilos)
            _escribir_dato(celda, nombre)

    # El estilo de la primera fila de datos de cada columna del primero.
    modelos = {
        numero: hoja.cell(row=primera, column=numero)
        for numero in posicion.values()
        if numero <= ancho and filas_primero > 0
    }

    datos = escapar_formulas(resultado.datos)
    if resultado.nombre_origen is not None:
        columna_origen = posicion[resultado.nombre_origen]
        for fila in range(filas_primero):
            celda = hoja.cell(row=fila + primera, column=columna_origen)
            _escribir_dato(celda, resultado.nombres[0])

    # Dónde empieza cada archivo, para informar del progreso al llegar a él.
    inicios: dict[int, int] = {}
    acumulado = 0
    for numero_archivo, filas in enumerate(resultado.filas_por_archivo):
        inicios.setdefault(acumulado, numero_archivo)
        acumulado += filas
    total_archivos = len(resultado.filas_por_archivo)

    # Un bucle por fila nueva: openpyxl no tiene otra forma de escribir celdas.
    orden = [(posicion[nombre], nombre) for nombre in datos.columns if nombre in posicion]
    nuevas = datos.slice(filas_primero).select([nombre for _, nombre in orden])
    for desplazamiento, valores in enumerate(nuevas.iter_rows()):
        indice = filas_primero + desplazamiento
        if indice in inicios:
            informar("escribiendo", inicios[indice], total_archivos)
        numero_fila = indice + primera
        for (numero, _), valor in zip(orden, valores, strict=True):
            celda = hoja.cell(row=numero_fila, column=numero)
            modelo = modelos.get(numero)
            if modelo is not None:
                _copiar_celda(modelo, celda, estilos)
            elif isinstance(valor, dt.date):
                celda.number_format = "yyyy-mm-dd"
            _escribir_dato(celda, valor)

    # Lo que cubría todos los datos del primero sigue cubriéndolos todos.
    ultima_original = filas_primero + fila_cabecera
    nueva_ultima = datos.height + fila_cabecera

    def alargar(sqref: str) -> str:
        return _alargar_rangos(sqref, ultima_original, nueva_ultima, primera)

    for validacion in hoja.data_validations.dataValidation:
        validacion.sqref = alargar(str(validacion.sqref))
    formatos = [(alargar(str(f.sqref)), list(f.rules)) for f in hoja.conditional_formatting]
    hoja.conditional_formatting = ConditionalFormattingList()
    for rango, reglas in formatos:
        for regla in reglas:
            hoja.conditional_formatting.add(rango, regla)
    if hoja.auto_filter.ref:
        hoja.auto_filter.ref = alargar(hoja.auto_filter.ref)
    for tabla in hoja.tables.values():
        tabla.ref = alargar(tabla.ref)
        if tabla.autoFilter is not None and tabla.autoFilter.ref:
            tabla.autoFilter.ref = alargar(tabla.autoFilter.ref)

    informar("guardando", total_archivos, total_archivos)
    _restaurar_x14(
        libro,
        ruta_primero,
        ajustar=lambda titulo, sqref: alargar(sqref) if titulo == hoja_activa else sqref,
    )
    try:
        libro.save(destino)
    finally:
        libro.close()
    restaurar_hilos(leer_hilos(ruta_primero), destino)
    restaurar_vinculos(leer_vinculos(ruta_primero), destino)
    registro.info(
        "unión con formato: %d filas nuevas, %d columnas nuevas",
        datos.height - filas_primero,
        siguiente - ancho - 1,
    )
    return destino


_COLOR_ERROR = "F8B4B4"
_COLOR_POR_CONFIRMAR = "FFE699"
_COLOR_CAMBIO = "FFF2CC"
_COLOR_ANADIDA = "E2F0D9"


def _texto_comentario(tipo: str, antes: str) -> str:
    if tipo == "relleno" or antes == "":
        return "Antes: (vacía)"
    if tipo == "borrado":
        return f"Antes: {antes} (ahora vacía)"
    return f"Antes: {antes}"


def escribir_version_marcada(
    ruta_origen: Path,
    hoja_activa: str,
    columnas: list[str],
    cambios: pl.DataFrame,
    filas_anadidas: list[int],
    quitadas: int,
    destino: Path,
    max_comentarios: int,
    progreso: Callable[[str, int, int], None] | None = None,
    *,
    fila_cabecera: int = 1,
) -> Path:
    """Copia de la versión nueva con los cambios marcados, conservando su formato.

    ``cambios`` es la tabla de ``comparacion.comparar_versiones`` (columna con
    el nombre de la nueva, fila_nueva desde 0). Nunca se escribe sobre
    ``ruta_origen``: la copia va a ``destino``, y sólo después de comprobar que
    las cabeceras son las que se leyeron (se marca por posición).

    Con un libro grande tarda (100 000 filas: unos 17 s, casi todo abrir y
    guardar con openpyxl), así que informa de su fase: se lanza en segundo
    plano y la interfaz muestra una barra.
    """
    from openpyxl.comments import Comment

    def informar(fase: str, hechas: int) -> None:
        if progreso is not None:
            progreso(fase, hechas, 3)

    from openpyxl.styles import PatternFill

    if ruta_origen.suffix.lower() != ".xlsx":
        raise ConfiguracionInvalida(
            "La versión nueva no es un libro de Excel (.xlsx): sólo se puede generar el informe."
        )
    informar("abriendo", 0)
    try:
        libro = _abrir_libro(ruta_origen)
    except Exception as error:
        raise ArchivoCorrupto(
            "No se pudo abrir la versión nueva para marcar los cambios.",
            detalle=str(error)[:300],
        ) from error
    if hoja_activa not in libro.sheetnames:
        raise ConfiguracionInvalida(f"La hoja '{hoja_activa}' ya no está en la versión nueva.")
    hoja = libro[hoja_activa]
    verificar_correspondencia(
        hoja, columnas, de_que="de la versión nueva", fila_cabecera=fila_cabecera
    )

    informar("marcando", 1)
    relleno_cambio = PatternFill("solid", fgColor=_COLOR_CAMBIO)
    relleno_anadida = PatternFill("solid", fgColor=_COLOR_ANADIDA)
    posicion_de = {nombre: indice + 1 for indice, nombre in enumerate(columnas)}
    con_comentarios = cambios.height <= max_comentarios

    # Un bucle por celda cambiada, no por fila del archivo: openpyxl no tiene
    # otra forma de dar formato a una celda.
    for fila in filas_anadidas:
        for columna in range(1, len(columnas) + 1):
            hoja.cell(row=fila + fila_cabecera + 1, column=columna).fill = relleno_anadida
    for fila_nueva, columna, tipo, antes in cambios.select(
        "fila_nueva", "columna", "tipo", "antes"
    ).iter_rows():
        posicion = posicion_de.get(columna)
        if posicion is None:
            continue
        celda = hoja.cell(row=fila_nueva + fila_cabecera + 1, column=posicion)
        celda.fill = relleno_cambio
        if con_comentarios:
            celda.comment = Comment(_texto_comentario(tipo, antes or ""), "CruceFuzzy")

    nombre_leyenda = "Leyenda" if "Leyenda" not in libro.sheetnames else "Leyenda (CruceFuzzy)"
    leyenda = libro.create_sheet(nombre_leyenda)
    leyenda.column_dimensions["B"].width = 90
    leyenda.append(["", "Qué significa cada color"])
    leyenda.append(["", "Celda cambiada respecto a la versión original."])
    leyenda["A2"].fill = relleno_cambio
    leyenda.append(["", "Fila que no estaba en la versión original (añadida)."])
    leyenda["A3"].fill = relleno_anadida
    leyenda.append([])
    if con_comentarios:
        leyenda.append(["", "Cada celda cambiada lleva un comentario con su valor anterior."])
    else:
        leyenda.append(
            [
                "",
                f"Hay {cambios.height} celdas cambiadas: para que el archivo se abra con "
                "agilidad no llevan comentarios. Los valores anteriores están en el informe "
                "(hoja «Cambios»).",
            ]
        )
    if quitadas:
        leyenda.append(
            [
                "",
                f"{quitadas} filas de la versión original no están en esta: véalas en el "
                "informe (hoja «Quitadas»).",
            ]
        )

    informar("guardando", 2)
    _restaurar_x14(libro, ruta_origen)
    try:
        libro.save(destino)
    finally:
        libro.close()
    restaurar_hilos(leer_hilos(ruta_origen), destino)
    restaurar_vinculos(leer_vinculos(ruta_origen), destino)
    registro.info(
        "versión marcada: %d celdas y %d filas añadidas", cambios.height, len(filas_anadidas)
    )
    return destino


def _nombre_libre(libro: Any, nombre: str) -> str:
    """El nombre de una hoja nueva, numerado si el libro ya tiene una así (Excel no
    distingue mayúsculas)."""
    ocupados = {hoja.casefold() for hoja in libro.sheetnames}
    libre, numero = nombre, 2
    while libre.casefold() in ocupados:
        libre, numero = f"{nombre} ({numero})", numero + 1
    return libre


def escribir_revision_marcada(
    ruta_origen: Path,
    hoja_activa: str,
    columnas: list[str],
    problemas: pl.DataFrame,
    tablas: list[tuple[str, pl.DataFrame]],
    destino: Path,
    max_comentarios: int,
    *,
    fila_cabecera: int = 1,
) -> Path:
    """Copia del libro con las celdas que tienen algún problema en color, y las hojas de
    ``tablas`` al final. No cambia ningún valor.

    ``problemas`` es la de ``revision_archivo.revisar``, y se marca por posición: por eso
    se comprueban antes las cabeceras. Una celda con un error y algo por confirmar va en
    rojo. Un comentario que ya hubiera se respeta.
    """
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE, MergedCell
    from openpyxl.comments import Comment
    from openpyxl.styles import Font, PatternFill

    from servicios.revision_archivo import explicar

    def limpio(valor: Any) -> Any:
        # openpyxl rechaza los caracteres de control, y su error lleva el dato al registro.
        return ILLEGAL_CHARACTERS_RE.sub("", valor) if isinstance(valor, str) else valor

    try:
        libro = _abrir_libro(ruta_origen)
    except Exception as error:
        raise ArchivoCorrupto(
            "No se pudo abrir el archivo para marcar los problemas.", detalle=str(error)[:300]
        ) from error
    if hoja_activa not in libro.sheetnames:
        raise ConfiguracionInvalida(f"La hoja «{hoja_activa}» ya no está en el archivo.")
    hoja = libro[hoja_activa]
    verificar_correspondencia(hoja, columnas, de_que="del archivo", fila_cabecera=fila_cabecera)

    posicion_de = {nombre: indice for indice, nombre in enumerate(columnas, start=1)}
    con_error: dict[tuple[int, int], bool] = {}
    # Sólo si van a ponerse: con cientos de miles, los textos ocupan más que el libro.
    con_comentarios = problemas.select("fila", "columna").n_unique() <= max_comentarios
    motivos: dict[tuple[int, int], list[str]] = {}
    for fila, columna, otra, nivel, motivo, detalle in problemas.iter_rows():
        celda = (fila + fila_cabecera + 1, posicion_de[columna])
        if con_comentarios:
            motivos.setdefault(celda, []).append(explicar(motivo, detalle, otra))
        marcadas = [celda] if otra is None else [celda, (celda[0], posicion_de[otra])]
        for marcada in marcadas:
            con_error[marcada] = con_error.get(marcada, False) or nivel == "error"

    rojo = PatternFill("solid", fgColor=_COLOR_ERROR)
    amarillo = PatternFill("solid", fgColor=_COLOR_POR_CONFIRMAR)
    for (fila, columna), es_error in con_error.items():
        celda_excel = hoja.cell(row=fila, column=columna)
        celda_excel.fill = rojo if es_error else amarillo
        textos = motivos.get((fila, columna))
        # Una celda de dentro de una combinación no admite comentario.
        if textos and not isinstance(celda_excel, MergedCell) and celda_excel.comment is None:
            celda_excel.comment = Comment(limpio("\n".join(textos)), "CruceFuzzy")

    for nombre, tabla in tablas:
        nueva = libro.create_sheet(_nombre_libre(libro, nombre))
        nueva.append(tabla.columns)
        for cabecera in nueva[1]:
            cabecera.font = Font(bold=True)
        nueva.freeze_panes = "A2"
        for numero, valores in enumerate(tabla.iter_rows(), start=2):
            for posicion, valor in enumerate(valores, start=1):
                if valor is not None:
                    _escribir_dato(nueva.cell(row=numero, column=posicion), limpio(valor))

    _restaurar_x14(libro, ruta_origen)
    try:
        libro.save(destino)
    finally:
        libro.close()
    restaurar_hilos(leer_hilos(ruta_origen), destino)
    restaurar_vinculos(leer_vinculos(ruta_origen), destino)
    registro.info("revisión marcada: %d celdas", len(con_error))
    return destino


@dataclass(frozen=True)
class ArchivoGenerado:
    """Uno de los archivos que produce ``separar_por_columna``."""

    ruta: tuple[str, ...]
    filas: int
    archivo_temporal: Path


def _mover_celda(titulo: str, nueva_fila: dict[int, int], hoja: str, celda: str) -> str | None:
    """Dónde queda al separar una celda de la hoja ``titulo`` del original, o
    ``None`` si su fila no está en este archivo."""
    from openpyxl.utils.cell import coordinate_from_string

    if hoja != titulo:
        return None
    columna, fila = coordinate_from_string(celda)
    destino = nueva_fila.get(fila)
    return None if destino is None else f"{columna}{destino}"


# Los índices de estilo que `_copiar_celda` toca (los demás campos de ``_style``,
# como ``quotePrefix``, se quedan como estaban en la celda de destino).
_CAMPOS_ESTILO = ("fontId", "fillId", "borderId", "numFmtId", "protectionId", "alignmentId")


class EstilosCopiados(dict[tuple[int, ...], tuple[int, ...]]):
    """Lo que dio copiar cada estilo del origen en **un** libro de destino.

    Copiar fuente, relleno, borde, alineación y protección cuesta unos 150 µs por
    celda (openpyxl los serializa y los busca en su lista); casi todas las celdas
    de una columna comparten estilo, así que la primera se copia como siempre y las
    demás reciben los mismos índices (5 µs). Una por libro de destino y por libro de
    origen: los índices de otro libro no valen."""


def _copiar_celda(origen: Any, destino: Any, estilos: EstilosCopiados | None = None) -> None:
    destino.value = origen.value
    if isinstance(origen.value, str):
        # Con su tipo: un texto que empieza por «=» sigue siendo texto y una
        # fórmula sigue siendo fórmula (asignar el valor solo los confundiría).
        destino.data_type = origen.data_type
    if not origen.has_style:
        return
    clave = tuple(origen._style) if estilos is not None else ()
    indices = estilos.get(clave) if estilos is not None else None
    if indices is not None:
        if destino._style is None:
            # Como hacen los descriptores de openpyxl la primera vez que se pone un estilo.
            from openpyxl.styles.cell_style import StyleArray

            destino._style = StyleArray()
        estilo = destino._style
        for campo, valor in zip(_CAMPOS_ESTILO, indices, strict=True):
            setattr(estilo, campo, valor)
        return
    destino.font = copy(origen.font)
    destino.fill = copy(origen.fill)
    destino.border = copy(origen.border)
    destino.alignment = copy(origen.alignment)
    destino.protection = copy(origen.protection)
    destino.number_format = origen.number_format
    if estilos is not None:
        estilos[clave] = tuple(getattr(destino._style, campo) for campo in _CAMPOS_ESTILO)


def _copiar_nota(origen: Any, destino: Any) -> None:
    """La nota de la celda, aparte de `_copiar_celda`: ésta también copia el
    estilo de una fila modelo a muchas (al unir), y ahí repetiría su nota.

    Los comentarios con hilo de Excel 365 llegan como la nota que Excel guarda
    junto a ellos (autor ``tc={id}``): se copia esa nota, y el hilo se vuelve a
    poner al guardar (``comentarios_hilo.restaurar_hilos``)."""
    from openpyxl.comments import Comment

    if origen.comment is None:
        return
    # Una nota nueva: openpyxl no deja que la misma pertenezca a dos celdas.
    nota = Comment(origen.comment.text, origen.comment.author)
    nota.width = origen.comment.width
    nota.height = origen.comment.height
    destino.comment = nota


def separar_por_columna(
    ruta_origen: Path,
    hoja_activa: str,
    columnas_base: list[str],
    total_filas: int,
    grupos: list[GrupoSeparado],
    directorio_salida: Path,
    informar_progreso: Callable[[str, int, int], None] | None = None,
    reglas: OpcionesReglas | None = None,
    *,
    fila_cabecera: int = 1,
) -> list[ArchivoGenerado]:
    """Genera un archivo .xlsx por grupo, conservando el formato del original.

    El libro original se abre **una sola vez** y cada fila se lee **una sola
    vez**: para cada grupo se arma un libro nuevo copiando el valor y el
    estilo de sus celdas (fuente, relleno, formato de número...), en vez de
    partir de una copia completa y borrar las filas que sobran.

    La primera versión hacía justo eso —``load_workbook`` y ``delete_rows``
    fila por fila, una vez por grupo— y con archivos reales de unos pocos
    miles de filas y unas setenta columnas distintas se quedaba colgada: cada
    ``delete_rows`` desplaza todas las filas siguientes, así que es O(filas)
    por llamada, y llamarlo una vez por fila que sobra en cada grupo es
    O(grupos × filas²). Copiar sólo lo que hace falta es O(filas × columnas)
    en total, sin importar cuántos grupos salgan.

    Los anchos de columna y los paneles inmovilizados se conservan tal cual;
    el autofiltro se recalcula sobre el nuevo número de filas si el original
    tenía uno. Las listas desplegables (validación de datos) y el formato
    condicional se trasladan a las filas de cada grupo (`_remapear_rango`):
    quien rellena su parte necesita las mismas opciones que en el original. Las
    listas que tomaban sus opciones de un rango de celdas las toman de una hoja
    oculta «Listas», porque cada archivo sólo tiene una hoja. Lo que no se
    conserva son las celdas combinadas de los datos.

    Con los nombres más abajo de la fila 1, cada archivo lleva también las filas de
    encima (un título, un corte), con sus altos y sus celdas combinadas. Las imágenes
    ancladas hasta los nombres van a todos los archivos; las de los datos, a ninguno.

    Devuelve un ``ArchivoGenerado`` por grupo, cada uno en su propio archivo
    temporal dentro de ``directorio_salida``; quien llama decide cómo
    organizarlos (por ejemplo, en carpetas según el primer valor de la ruta).
    Si se pasa ``informar_progreso``, se llama tras escribir cada archivo.

    Con ``reglas``, cada archivo lleva además las reglas de captura sobre sus propias
    filas (y la protección, si se pidió). El plan se calcula por grupo, con el nombre
    de hoja de listas libre en el libro de ese grupo: ``aplicar_reglas`` lo vuelve a
    calcular y ambos tienen que coincidir. Sin ``reglas`` el resultado es el de siempre.
    """
    try:
        from openpyxl import Workbook
        from openpyxl.utils import get_column_letter
    except ImportError as error:  # pragma: no cover - dependencia declarada
        raise ArchivoCorrupto(
            "Falta la biblioteca openpyxl para conservar el formato del archivo base."
        ) from error

    if ruta_origen.suffix.lower() != ".xlsx":
        raise ConfiguracionInvalida("Para conservar el formato, el archivo base debe ser .xlsx.")

    proteccion = None
    if reglas is not None:
        # Importación local: escritura_reglas importa este módulo.
        from servicios.escritura_reglas import Proteccion, posiciones_de_captura

        if reglas.proteger:
            assert reglas.contrasena is not None
            proteccion = Proteccion(
                reglas.contrasena.get_secret_value(),
                posiciones_de_captura(columnas_base, reglas.columnas_captura),
            )

    try:
        libro_origen = _abrir_libro(ruta_origen)
    except Exception as error:
        raise ArchivoCorrupto(
            "No se pudo abrir el archivo base para separarlo por columna.",
            detalle=str(error)[:300],
        ) from error

    try:
        if hoja_activa not in libro_origen.sheetnames:
            raise ConfiguracionInvalida(f"La hoja '{hoja_activa}' ya no está en el archivo base.")
        hoja_origen = libro_origen[hoja_activa]
        verificar_correspondencia(hoja_origen, columnas_base, fila_cabecera=fila_cabecera)
        primera = fila_cabecera + 1

        num_columnas = hoja_origen.max_column
        ultima_columna = get_column_letter(num_columnas)
        # Lo de encima y los nombres: igual en todos los archivos.
        filas_fijas = list(hoja_origen.iter_rows(max_row=fila_cabecera, max_col=num_columnas))
        altos, combinadas = {}, []
        if fila_cabecera > 1:
            altos = {
                numero: hoja_origen.row_dimensions[numero].height
                for numero in range(1, primera)
                if numero in hoja_origen.row_dimensions
            }
            combinadas = [
                str(rango)
                for rango in hoja_origen.merged_cells.ranges
                if rango.max_row <= fila_cabecera
            ]
        filas_datos = list(
            hoja_origen.iter_rows(
                min_row=primera,
                max_row=total_filas + fila_cabecera,
                max_col=num_columnas,
            )
        )
        anchos = {
            letra: dimension.width
            for letra, dimension in hoja_origen.column_dimensions.items()
            if dimension.width is not None
        }
        # worksheet.auto_filter siempre es un objeto (nunca None): lo que
        # indica si había autofiltro es su atributo .ref.
        rango_filtro_original = hoja_origen.auto_filter.ref
        preparadas = _preparar_validaciones(libro_origen, hoja_origen, ruta_origen)
        fin_datos_original = total_filas + fila_cabecera

        hilos = leer_hilos(ruta_origen)
        vinculos = leer_vinculos(ruta_origen)
        resultados: list[ArchivoGenerado] = []
        for indice, grupo in enumerate(grupos, start=1):
            libro = Workbook()
            # El tema y la paleta del original: los «colores del tema» de Excel se
            # guardan como «énfasis 1, 60 % más claro», no como un color, y con el
            # tema de openpyxl la misma celda salía de otro color (lo mismo con una
            # paleta de colores indexados cambiada, la de los libros antiguos).
            libro.loaded_theme = libro_origen.loaded_theme
            if libro_origen._colors:
                libro._colors = list(libro_origen._colors)
            hoja = libro.active
            hoja.title = hoja_origen.title
            for letra, ancho in anchos.items():
                hoja.column_dimensions[letra].width = ancho
            if hoja_origen.freeze_panes:
                hoja.freeze_panes = hoja_origen.freeze_panes

            estilos = EstilosCopiados()
            for numero, fila_fija in enumerate(filas_fijas, start=1):
                for columna, celda in enumerate(fila_fija, start=1):
                    _copiar_celda(celda, hoja.cell(row=numero, column=columna), estilos)
                    _copiar_nota(celda, hoja.cell(row=numero, column=columna))
            for numero, alto in altos.items():
                hoja.row_dimensions[numero].height = alto
            for rango in combinadas:
                hoja.merge_cells(rango)
            copiar_imagenes(hoja_origen, hoja, fila_cabecera)
            for fila_destino, fila_indice in enumerate(grupo.filas, start=primera):
                for columna, celda in enumerate(filas_datos[fila_indice], start=1):
                    _copiar_celda(celda, hoja.cell(row=fila_destino, column=columna), estilos)
                    _copiar_nota(celda, hoja.cell(row=fila_destino, column=columna))

            if rango_filtro_original:
                ultima_fila = len(grupo.filas) + fila_cabecera
                hoja.auto_filter.ref = f"A{fila_cabecera}:{ultima_columna}{ultima_fila}"
            _aplicar_validaciones(
                hoja, libro, preparadas, grupo.filas, fin_datos_original, fila_cabecera
            )
            if reglas is not None:
                from servicios.escritura_reglas import aplicar_reglas, nombre_hoja_listas
                from servicios.reglas_validacion import planificar

                plan = planificar(
                    reglas.reglas,
                    columnas_base,
                    nombre_hoja_listas(libro),
                    fila_cabecera=fila_cabecera,
                )
                aplicar_reglas(
                    libro,
                    hoja,
                    plan,
                    len(grupo.filas) + fila_cabecera,
                    proteccion,
                    fila_cabecera=fila_cabecera,
                )

            destino = directorio_salida / f"grupo_{indice:02d}.xlsx"
            try:
                libro.save(destino)
            finally:
                libro.close()
            # Los comentarios con hilo van con su fila, como las notas: la
            # cabecera y lo de encima a todos los archivos, cada fila de datos a la suya.
            nueva_fila = {
                fila_indice + primera: fila_destino
                for fila_destino, fila_indice in enumerate(grupo.filas, start=primera)
            }
            nueva_fila.update((fija, fija) for fija in range(1, primera))
            restaurar_hilos(hilos, destino, partial(_mover_celda, hoja_origen.title, nueva_fila))
            # Las fórmulas se copian tal cual: si usan otro libro ([1]Hoja1!A1), el
            # archivo nuevo necesita su vínculo o Excel no lo abre.
            restaurar_vinculos(vinculos, destino)
            resultados.append(ArchivoGenerado(grupo.ruta, len(grupo.filas), destino))
            if informar_progreso is not None:
                informar_progreso("generando", indice, len(grupos))
    finally:
        libro_origen.close()

    registro.info(
        "base separado en %d archivos; %d validaciones sin copiar",
        len(resultados),
        preparadas.descartadas,
    )
    return resultados


# Caracteres que Windows no admite en un nombre de archivo, más los de control.
_NO_VALIDOS_EN_WINDOWS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
# Nombres que Windows reserva para dispositivos, con o sin extensión.
_RESERVADOS_WINDOWS = re.compile(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\..*)?$", re.IGNORECASE)


def nombre_para_zip(valor: str, maximo: int) -> str:
    """Convierte el valor de una celda en un nombre de carpeta o archivo que se
    pueda descomprimir en Windows.

    A diferencia de `sanear_nombre`, no se queda con lo que va detrás de una
    barra: «Jurídico/Contencioso» es un valor, no una ruta, y debe seguir
    reconociéndose. Se recorta a `maximo` caracteres porque Windows no abre
    rutas de más de 260, y al descomprimir se suman varias de estas piezas.
    El valor completo sigue en la lista que muestra la interfaz.
    """
    texto = unicodedata.normalize("NFC", valor)
    texto = _NO_VALIDOS_EN_WINDOWS.sub("-", texto)
    texto = re.sub(r"\s+", " ", texto).strip()
    texto = texto[:maximo]
    # Windows quita en silencio los puntos y espacios finales, y entonces dos
    # nombres distintos dentro del .zip pueden acabar siendo el mismo.
    texto = texto.rstrip(" .-")
    if not texto or _RESERVADOS_WINDOWS.match(texto):
        texto = f"_{texto}" if texto else "archivo"
    return texto


# --- Validaciones y formato condicional al separar ---------------------------

# Hoja oculta de cada archivo separado donde se copian las opciones de las
# listas desplegables que en el original apuntaban a un rango de celdas.
_HOJA_LISTAS = "Listas"


def _remapear_rango(
    rango: Any,
    filas_grupo: Sequence[int],
    fin_datos_original: int,
    fin_datos_nuevo: int,
    fila_cabecera: int,
) -> list[tuple[int, int, int, int]]:
    """Traduce un rango del original a los rangos equivalentes del archivo de
    un grupo, que sólo tiene algunas de sus filas y en otro orden de posición.

    - La cabecera y las filas de encima siguen donde estaban.
    - Cada fila de datos del grupo que el rango cubría queda cubierta en su
      nueva posición; las consecutivas se juntan en un solo rango.
    - Lo que el rango cubría **por debajo de los datos** (el margen que se deja
      para añadir filas) se conserva con la misma holgura bajo los datos nuevos.

    Recorre sólo las filas del grupo, nunca el rango entero: una validación
    sobre toda la columna llega a la fila 1 048 576.
    """
    min_col, min_fila, max_col, max_fila = (
        rango.min_col,
        rango.min_row,
        rango.max_col,
        rango.max_row,
    )
    filas: list[tuple[int, int]] = []
    if min_fila <= fila_cabecera:
        filas.append((min_fila, min(max_fila, fila_cabecera)))
    for posicion, indice in enumerate(filas_grupo):
        if min_fila <= indice + fila_cabecera + 1 <= max_fila:
            nueva = posicion + fila_cabecera + 1
            if filas and filas[-1][1] == nueva - 1:
                filas[-1] = (filas[-1][0], nueva)
            else:
                filas.append((nueva, nueva))
    if max_fila > fin_datos_original:
        desplazamiento = fin_datos_nuevo - fin_datos_original
        inicio = max(min_fila, fin_datos_original + 1) + desplazamiento
        fin = max_fila + desplazamiento
        if filas and filas[-1][1] == inicio - 1:
            filas[-1] = (filas[-1][0], fin)
        else:
            filas.append((inicio, fin))
    return [(min_col, inicio, max_col, fin) for inicio, fin in filas]


def _texto_rangos(rangos: list[tuple[int, int, int, int]]) -> str:
    from openpyxl.utils import get_column_letter

    partes = []
    for min_col, inicio, max_col, fin in rangos:
        esquina = f"{get_column_letter(min_col)}{inicio}"
        final = f"{get_column_letter(max_col)}{fin}"
        partes.append(esquina if esquina == final else f"{esquina}:{final}")
    return " ".join(partes)


def _valores_de_referencia(libro: Any, hoja_origen: Any, formula: str) -> list[Any] | None:
    """Los valores a los que apunta la fórmula de una lista desplegable
    («=Catálogos!$A$2:$A$20», «=$H$2:$H$9» o un nombre definido), en orden.

    Devuelve ``None`` si no se puede resolver de forma segura —una fórmula
    como ``INDIRECTO``, un rango de varias columnas o celdas que son a su vez
    fórmulas—: entonces la validación no se copia, en vez de copiarla rota.
    """
    from openpyxl.utils.cell import range_boundaries

    referencia = formula.lstrip("=").strip()
    destinos: list[tuple[str, str]]
    nombre = libro.defined_names.get(referencia) or hoja_origen.defined_names.get(referencia)
    if nombre is not None:
        destinos = list(nombre.destinations)
    elif "!" in referencia:
        titulo, celdas = referencia.rsplit("!", 1)
        destinos = [(titulo.strip("'").replace("''", "'"), celdas)]
    else:
        destinos = [(hoja_origen.title, referencia)]
    if len(destinos) != 1 or destinos[0][0] not in libro.sheetnames:
        return None
    titulo, celdas = destinos[0]
    try:
        min_col, min_fila, max_col, max_fila = range_boundaries(celdas.replace("$", ""))
    except ValueError:
        return None
    if min_col != max_col and min_fila != max_fila:
        return None
    valores = [
        celda.value
        for fila in libro[titulo].iter_rows(
            min_row=min_fila, max_row=max_fila, min_col=min_col, max_col=max_col
        )
        for celda in fila
    ]
    if any(isinstance(valor, str) and valor.startswith("=") for valor in valores):
        return None
    return valores


@dataclass
class _Validaciones:
    """Lo que se copia de la hoja original a cada archivo separado, ya
    preparado una sola vez para no repetir el trabajo en cada grupo."""

    # (validación original, rangos originales, fórmula reescrita o None)
    validaciones: list[tuple[Any, list[Any], str | None]]
    # Columnas de la hoja «Listas»: valores de cada lista a copiar.
    listas: list[list[Any]]
    # (rangos originales, reglas) del formato condicional.
    formatos: list[tuple[list[Any], list[Any]]]
    descartadas: int
    # Nombre de la hoja oculta: «Listas», salvo que la hoja de datos ya se llame así.
    hoja_listas: str


def _preparar_validaciones(libro: Any, hoja_origen: Any, ruta_origen: Path) -> _Validaciones:
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.cell_range import MultiCellRange

    hoja_listas = _HOJA_LISTAS if hoja_origen.title != _HOJA_LISTAS else f"{_HOJA_LISTAS}_opciones"
    validaciones: list[tuple[Any, list[Any], str | None]] = []
    listas: list[list[Any]] = []
    columna_por_formula: dict[str, int] = {}
    descartadas = 0
    hoja_xml = _xml_de_hoja(ruta_origen, hoja_origen.title)
    todas = [
        *hoja_origen.data_validations.dataValidation,
        *_validaciones_x14(hoja_xml),
    ]
    for validacion in todas:
        formula = validacion.formula1
        reescrita: str | None = None
        es_referencia = (
            validacion.type == "list" and formula is not None and not formula.startswith('"')
        )
        if es_referencia:
            if formula not in columna_por_formula:
                valores = _valores_de_referencia(libro, hoja_origen, formula)
                if valores is None:
                    descartadas += 1
                    continue
                listas.append(valores)
                columna_por_formula[formula] = len(listas)
            columna = get_column_letter(columna_por_formula[formula])
            total = max(len(listas[columna_por_formula[formula] - 1]), 1)
            reescrita = f"={hoja_listas}!${columna}$1:${columna}${total}"
        validaciones.append((validacion, list(validacion.sqref.ranges), reescrita))

    formatos = [
        (list(formato.sqref.ranges), list(formato.rules))
        for formato in hoja_origen.conditional_formatting
    ]
    # Las de la extensión que comparan con otra hoja no sirven aquí: cada
    # archivo separado tiene sólo la hoja de datos, y quedarían rotas.
    for rango, regla in _formatos_x14(hoja_xml):
        if any("!" in formula for formula in regla.formula):
            descartadas += 1
            continue
        formatos.append((list(MultiCellRange(rango).ranges), [regla]))
    return _Validaciones(validaciones, listas, formatos, descartadas, hoja_listas)


def _aplicar_validaciones(
    hoja: Any,
    libro: Any,
    preparadas: _Validaciones,
    filas_grupo: Sequence[int],
    fin_datos_original: int,
    fila_cabecera: int,
) -> None:
    """Pone en el archivo de un grupo las listas desplegables y el formato
    condicional del original, sobre las filas que le tocan."""
    from openpyxl.worksheet.datavalidation import DataValidation

    fin_datos_nuevo = len(filas_grupo) + fila_cabecera

    def traducir(rangos: list[Any]) -> str:
        nuevos = []
        for rango in rangos:
            nuevos.extend(
                _remapear_rango(
                    rango, filas_grupo, fin_datos_original, fin_datos_nuevo, fila_cabecera
                )
            )
        return _texto_rangos(nuevos)

    if preparadas.listas:
        hoja_listas = libro.create_sheet(preparadas.hoja_listas)
        hoja_listas.sheet_state = "hidden"
        for columna, valores in enumerate(preparadas.listas, start=1):
            for fila, valor in enumerate(valores, start=1):
                _escribir_dato(hoja_listas.cell(row=fila, column=columna), valor)

    for original, rangos, reescrita in preparadas.validaciones:
        destino = traducir(rangos)
        if not destino:
            continue
        nueva = DataValidation(
            type=original.type,
            operator=original.operator,
            formula1=reescrita or original.formula1,
            formula2=original.formula2,
            allow_blank=original.allow_blank,
            showDropDown=original.showDropDown,
            showErrorMessage=original.showErrorMessage,
            showInputMessage=original.showInputMessage,
            errorStyle=original.errorStyle,
            errorTitle=original.errorTitle,
            error=original.error,
            promptTitle=original.promptTitle,
            prompt=original.prompt,
        )
        nueva.sqref = destino
        hoja.add_data_validation(nueva)

    for rangos, reglas in preparadas.formatos:
        destino = traducir(rangos)
        if not destino:
            continue
        for regla in reglas:
            hoja.conditional_formatting.add(destino, copy(regla))


# Espacios de nombres de la hoja de cálculo y de la extensión «x14» de Excel 2010.
_NS_HOJA = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_PAQUETE = "http://schemas.openxmlformats.org/package/2006/relationships"
_NS_X14 = "http://schemas.microsoft.com/office/spreadsheetml/2009/9/main"
_NS_XM = "http://schemas.microsoft.com/office/excel/2006/main"


def _xml_de_hoja(ruta_libro: Path, titulo_hoja: str) -> Any | None:
    """El XML de una hoja del libro, buscándola por su nombre (el archivo
    interno no se llama como la hoja: «xl/worksheets/sheet3.xml»)."""
    import zipfile
    from xml.etree import ElementTree

    try:
        with zipfile.ZipFile(ruta_libro) as paquete:
            libro = ElementTree.fromstring(paquete.read("xl/workbook.xml"))
            relaciones = ElementTree.fromstring(paquete.read("xl/_rels/workbook.xml.rels"))
            id_relacion = next(
                (
                    hoja.get(f"{{{_NS_REL}}}id")
                    for hoja in libro.iter(f"{{{_NS_HOJA}}}sheet")
                    if hoja.get("name") == titulo_hoja
                ),
                None,
            )
            destino = next(
                (
                    relacion.get("Target", "")
                    for relacion in relaciones.iter(f"{{{_NS_PAQUETE}}}Relationship")
                    if relacion.get("Id") == id_relacion
                ),
                None,
            )
            if not destino:
                return None
            ruta_hoja = destino.lstrip("/") if destino.startswith("/") else f"xl/{destino}"
            return _hoja_sin_celdas(paquete, ruta_hoja)
    except (KeyError, zipfile.BadZipFile, ElementTree.ParseError):
        return None


# Lo que se busca de la hoja (listas, formato «x14», validaciones) está fuera de
# <sheetData>, y las celdas son casi todo el archivo: con 2 millones, el árbol entero
# ocupaba 1,9 GB además del libro que openpyxl ya tenía abierto. Se lee por trozos y
# se analiza sólo lo de antes y lo de después de las celdas.
_TROZO_HOJA = 1 << 20
_APERTURA_DATOS = re.compile(rb"<((?:[A-Za-z_][\w.-]*:)?sheetData)[\s/>]")
_CIERRE_DATOS = re.compile(rb"</(?:[A-Za-z_][\w.-]*:)?sheetData\s*>")
# Lo que puede ocupar un cierre partido entre dos trozos («</prefijo:sheetData  >»).
_COLA_CIERRE = 256


def _hoja_sin_celdas(paquete: Any, ruta_hoja: str) -> Any:
    """El árbol de la hoja con ``<sheetData>`` vacío. Si el recorte no se puede
    analizar (una etiqueta parecida dentro de un comentario o de un CDATA), se lee
    con ``iterparse`` soltando cada fila: más lento, pero sin cargar las celdas."""
    from xml.etree import ElementTree

    with paquete.open(ruta_hoja) as parte:
        recortado = _recortar_celdas(parte)
    if recortado is not None:
        try:
            return ElementTree.fromstring(recortado)
        except ElementTree.ParseError:
            pass
    with paquete.open(ruta_hoja) as parte:
        return _hoja_por_partes(parte)


def _recortar_celdas(parte: Any) -> bytes | None:
    """Los bytes de la hoja con ``<sheetData/>`` en lugar de las celdas; ``None``
    si no aparece la etiqueta o no se cierra."""
    leido = bytearray()
    while True:
        apertura = _APERTURA_DATOS.search(leido)
        if apertura is not None:
            break
        trozo = parte.read(_TROZO_HOJA)
        if not trozo:
            return None
        leido += trozo
    fin_etiqueta = leido.find(b">", apertura.start())
    while fin_etiqueta < 0:
        trozo = parte.read(_TROZO_HOJA)
        if not trozo:
            return None
        leido += trozo
        fin_etiqueta = leido.find(b">", apertura.start())
    if leido[fin_etiqueta - 1 : fin_etiqueta] == b"/":
        # Ya vacío: no hay celdas que saltarse.
        return bytes(leido) + parte.read()
    vacio = b"<" + apertura.group(1) + b"/>"
    antes = bytes(leido[: apertura.start()])
    pendiente = bytes(leido[fin_etiqueta + 1 :])
    del leido
    while True:
        cierre = _CIERRE_DATOS.search(pendiente)
        if cierre is not None:
            return antes + vacio + pendiente[cierre.end() :] + parte.read()
        trozo = parte.read(_TROZO_HOJA)
        if not trozo:
            return None
        pendiente = pendiente[-_COLA_CIERRE:] + trozo


def _hoja_por_partes(parte: Any) -> Any:
    from xml.etree import ElementTree

    fila = f"{{{_NS_HOJA}}}row"
    datos = f"{{{_NS_HOJA}}}sheetData"
    raiz = None
    celdas = None
    for evento, nodo in ElementTree.iterparse(parte, events=("start", "end")):
        if raiz is None:
            raiz = nodo
        if evento == "start" and nodo.tag == datos:
            celdas = nodo
        elif evento == "end" and nodo.tag == fila and celdas is not None:
            celdas.clear()
    return raiz


def _validaciones_x14(hoja_xml: Any | None) -> list[Any]:
    """Las listas desplegables que Excel guarda en la extensión «x14» de la hoja.

    Excel guarda ahí las validaciones cuya fórmula apunta **a otra hoja** (la
    lista de opciones típica: «=Catálogos!$A$2:$A$20»), y openpyxl no las lee:
    las descarta con un aviso. Sin esto, al separar se perdían justo las listas
    más habituales. Se leen del XML de la hoja y se devuelven como
    validaciones normales de openpyxl, que Excel acepta igual.

    ``hoja_xml`` es el de `_xml_de_hoja` (``None``: ninguna), leído una sola vez
    para esto y para `_formatos_x14`.
    """
    from openpyxl.worksheet.datavalidation import DataValidation

    if hoja_xml is None:
        return []

    encontradas = []
    for nodo in hoja_xml.iter(f"{{{_NS_X14}}}dataValidation"):
        rango = nodo.findtext(f"{{{_NS_XM}}}sqref")
        if not rango:
            continue
        formula1 = nodo.findtext(f"{{{_NS_X14}}}formula1/{{{_NS_XM}}}f")
        formula2 = nodo.findtext(f"{{{_NS_X14}}}formula2/{{{_NS_XM}}}f")
        encontradas.append(
            DataValidation(
                type=nodo.get("type"),
                operator=nodo.get("operator"),
                formula1=formula1,
                formula2=formula2,
                allow_blank=_booleano(nodo.get("allowBlank")),
                showDropDown=_booleano(nodo.get("showDropDown")),
                showErrorMessage=_booleano(nodo.get("showErrorMessage")),
                showInputMessage=_booleano(nodo.get("showInputMessage")),
                errorStyle=nodo.get("errorStyle"),
                errorTitle=nodo.get("errorTitle"),
                error=nodo.get("error"),
                promptTitle=nodo.get("promptTitle"),
                prompt=nodo.get("prompt"),
                sqref=rango,
            )
        )
    return encontradas


def _booleano(valor: str | None) -> bool | None:
    return None if valor is None else valor in ("1", "true")


def _formatos_x14(hoja_xml: Any | None) -> list[tuple[str, Any]]:
    """Las reglas de formato condicional que Excel guarda en la extensión «x14»
    —sobre todo las que comparan con celdas de **otra hoja**—, que openpyxl
    también descarta al abrir. Se devuelven como (rango, regla) normales.

    Sólo se recuperan las de tipo fórmula y «valor de celda», que son las que
    llevan ahí su formato (``x14:dxf``). Las barras de datos y los iconos
    guardan en la extensión sólo detalles; su regla principal openpyxl ya la
    conserva. ``hoja_xml``, como en `_validaciones_x14`.
    """
    from openpyxl.formatting.rule import Rule
    from openpyxl.styles.differential import DifferentialStyle

    if hoja_xml is None:
        return []
    encontradas: list[tuple[str, Any]] = []
    for bloque in hoja_xml.iter(f"{{{_NS_X14}}}conditionalFormatting"):
        rango = bloque.findtext(f"{{{_NS_XM}}}sqref")
        if not rango:
            continue
        for nodo in bloque.findall(f"{{{_NS_X14}}}cfRule"):
            if nodo.get("type") not in ("expression", "cellIs"):
                continue
            estilo = nodo.find(f"{{{_NS_X14}}}dxf")
            regla = Rule(
                type=nodo.get("type"),
                operator=nodo.get("operator"),
                formula=[f.text or "" for f in nodo.findall(f"{{{_NS_XM}}}f")],
                stopIfTrue=_booleano(nodo.get("stopIfTrue")),
                dxf=DifferentialStyle.from_tree(estilo) if estilo is not None else None,
            )
            encontradas.append((rango, regla))
    return encontradas

"""El peso de un trabajo: en qué cola espera (spec de las dos colas de tareas, §4).

Ligero es lo que tarda menos de unos 2 s en la PC de desarrollo. Cada ruta calcula
la cifra de su trabajo con lo que ya tiene a mano (sin leer datos del Parquet) y la
pasa a la función de su clase. Una cifra que no se pudo calcular (``None``) cuenta
como **pesado**: lo prudente si no se sabe.

Los umbrales se leen de ``ajustes`` en cada llamada, para poder cambiarlos (y
probarlos) sin reimportar nada.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from config import ajustes
from errores import DemasiadasCeldas
from servicios.tareas import Peso

if TYPE_CHECKING:
    from servicios.sesiones import ArchivoSesion

LIGERO: Peso = "ligero"
"""Para lo que es siempre ligero: comparar, unir sólo los datos, las salidas ``.csv``."""

PESADO: Peso = "pesado"


def _por_debajo(cifra: int | None, umbral: int) -> Peso:
    if cifra is None or cifra >= umbral:
        return PESADO
    return LIGERO


def peso_por_comparaciones(comparaciones: int | None) -> Peso:
    """Cruce (únicos de A × únicos de B) y duplicados (n·(n−1)/2)."""
    return _por_debajo(comparaciones, ajustes.ligero_max_comparaciones)


def peso_xlsx(celdas: int | None) -> Peso:
    """Una descarga ``.xlsx`` de datos: filas × columnas de la salida."""
    return _por_debajo(celdas, ajustes.ligero_max_celdas_xlsx)


def peso_openpyxl(celdas: int | None) -> Peso:
    """Lo que se escribe con openpyxl celda a celda: filas × columnas del libro."""
    return _por_debajo(celdas, ajustes.ligero_max_celdas_openpyxl)


def es_exclusiva(celdas: int | None) -> bool:
    """Una copia con openpyxl tan grande que no puede correr junto a otra (spec §5.2).

    Sin cifra (``None``) también es exclusiva, como en el peso: lo que no se estima
    se trata como grande, y una copia con openpyxl de tamaño desconocido es justo la
    que podría agotar la memoria.
    """
    return celdas is None or celdas > ajustes.celdas_exclusiva_openpyxl


def comprobar_tope_openpyxl(celdas: int | None, sujeto: str, accion: str, alternativa: str) -> None:
    """Rechaza (``DemasiadasCeldas``, 400) una copia con openpyxl de más de
    ``ajustes.max_celdas_formato`` celdas.

    openpyxl guarda cada celda en memoria (medido: unos 2,9 GB para una copia de
    2 000 000 de celdas), y una sola copia enorme podría pasar del tope de memoria
    del servicio y tumbarlo con el trabajo de todas las personas. Cada ruta llama a
    esto **antes** de ``lanzar_trabajo``: el rechazo no deja apunte ni tarea.

    El mensaje es ``«{sujeto} tiene N celdas y el máximo para {accion} es M.
    {alternativa}»``, con espacios como separador de miles. Sin cifra (``None``) no
    se rechaza: no hay nada que decir en el mensaje, y la tarea ya va a la pesada y
    como exclusiva.
    """
    if celdas is None or celdas <= ajustes.max_celdas_formato:
        return
    raise DemasiadasCeldas(
        f"{sujeto} tiene {_miles(celdas)} celdas y el máximo para {accion} es "
        f"{_miles(ajustes.max_celdas_formato)}. {alternativa}"
    )


def _miles(cifra: int) -> str:
    return f"{cifra:,}".replace(",", " ")


def peso_descarga(formato: str, celdas: int | None) -> Peso:
    """Una descarga generada: en ``.csv``, siempre ligera; en ``.xlsx``, según sus celdas."""
    return LIGERO if formato == "csv" else peso_xlsx(celdas)


def celdas_del_archivo(archivo: ArchivoSesion) -> int | None:
    """Filas × columnas de un archivo de la sesión, con lo que se guardó al leerlo.

    Sin columnas descritas (un archivo sin leer del todo), ``None``: pesado.
    """
    if not archivo.columnas:
        return None
    return archivo.filas * len(archivo.columnas)


# Las partes que se leen para saber qué hojas tiene el libro ([Content_Types].xml,
# el libro y sus relaciones) pesan unos KB. Por encima de esto no se analizan: un
# libro así no es normal, y analizarlo costaría memoria en la propia petición.
_MAX_BYTES_ESTRUCTURA = 16 * 1024 * 1024


@dataclass(frozen=True)
class EstimacionLibro:
    """Cuántas celdas cargará openpyxl al abrir un libro, por lo que ocupan sus hojas.

    ``total``: todas las hojas; ``otras_hojas``: las que no son la que se leyó (para
    decir en el mensaje si son ellas las que pasan del tope). ``estructura_excesiva``:
    el libro tiene unas partes de estructura tan grandes que no se analizan, y la copia
    se rechaza sin más.
    """

    total: int
    otras_hojas: int
    estructura_excesiva: bool = False


def estimar_libro(ruta: Path, hoja_leida: str | None) -> EstimacionLibro | None:
    """Una cota de las celdas de **todas** las hojas de un ``.xlsx``, sin descomprimir.

    La lectura sólo describe la hoja elegida (filas × columnas del Parquet), pero
    openpyxl, al abrir el libro para copiarlo, carga cada celda de cada hoja: un libro
    con una primera hoja pequeña y otras enormes pasaba el tope de celdas y podía
    agotar la memoria del servicio. Aquí se suma el tamaño descomprimido que el
    directorio central del zip declara para la parte de cada hoja, y se divide entre
    ``ajustes.bytes_minimos_por_celda``. Es una cota superior de lo que openpyxl leerá
    (salvo hojas escritas con menos bytes por celda de los medidos): ``zipfile`` no
    entrega más bytes que el tamaño declarado (corta ahí, y el CRC falla).

    Las hojas se buscan como lo hace openpyxl (``[Content_Types].xml``, el libro y sus
    relaciones), con su propio código, y cada ``<sheet>`` cuenta aunque dos apunten a
    la misma parte: openpyxl la leería dos veces. ``None`` si no es un zip (``.csv``,
    ``.xls``) o no se puede leer (la copia fallará al abrirlo, con su mensaje).
    """
    if not zipfile.is_zipfile(ruta):
        return None
    try:
        with zipfile.ZipFile(ruta) as paquete:
            return _estimar(paquete, hoja_leida)
    except (zipfile.BadZipFile, OSError):
        return None


def _estimar(paquete: zipfile.ZipFile, hoja_leida: str | None) -> EstimacionLibro | None:
    from openpyxl.packaging.manifest import Manifest
    from openpyxl.packaging.relationship import get_rels_path
    from openpyxl.reader.excel import _find_workbook_part
    from openpyxl.reader.workbook import WorkbookParser
    from openpyxl.xml.constants import ARC_CONTENT_TYPES
    from openpyxl.xml.functions import fromstring

    tamanos = {entrada.filename: entrada.file_size for entrada in paquete.infolist()}

    def excesiva(parte: str) -> bool:
        return tamanos.get(parte, 0) > _MAX_BYTES_ESTRUCTURA

    if excesiva(ARC_CONTENT_TYPES):
        return EstimacionLibro(0, 0, estructura_excesiva=True)
    try:
        manifiesto = Manifest.from_tree(fromstring(paquete.read(ARC_CONTENT_TYPES)))
        parte_libro = _find_workbook_part(manifiesto).PartName[1:]
        if excesiva(parte_libro) or excesiva(get_rels_path(parte_libro)):
            return EstimacionLibro(0, 0, estructura_excesiva=True)
        analizador = WorkbookParser(paquete, parte_libro, keep_links=False)
        analizador.parse()
        hojas = [(hoja.name, relacion.target) for hoja, relacion in analizador.find_sheets()]
    except Exception:
        # Lo que openpyxl no entienda, tampoco lo abrirá: la copia fallará con su
        # mensaje. Mientras, la cota más prudente: todo lo que hay en el zip.
        total = sum(tamanos.values()) // ajustes.bytes_minimos_por_celda
        return EstimacionLibro(total, total)

    total = otras = 0
    leida_vista = False
    for nombre, parte in hojas:
        if parte not in tamanos:
            continue  # openpyxl también la salta
        celdas = tamanos[parte] // ajustes.bytes_minimos_por_celda
        total += celdas
        if nombre == hoja_leida and not leida_vista:
            leida_vista = True
        else:
            otras += celdas
    return EstimacionLibro(total, otras)


@dataclass(frozen=True)
class CeldasDeCopia:
    """Lo que cuenta para una copia con openpyxl: la hoja leída y el libro entero.

    ``hoja``: filas × columnas de lo que se escribe (``None``: sin describir).
    ``libro``: la estimación de todo lo que openpyxl cargará (``None``: no es un
    ``.xlsx``).
    """

    hoja: int | None
    libro: EstimacionLibro | None = None

    @property
    def cifra(self) -> int | None:
        """La mayor de las dos, para el peso y la marca de exclusiva. Sin la de la
        hoja, ``None`` (pesada y exclusiva), como hasta ahora."""
        if self.hoja is None:
            return None
        return max(self.hoja, self.libro.total if self.libro is not None else 0)


def celdas_de_la_copia(archivo: ArchivoSesion, ruta: Path) -> CeldasDeCopia:
    """Las celdas de la copia con openpyxl de un archivo de la sesión (``ruta``, su
    original): las de la hoja leída y la estimación del libro entero.

    Sólo un ``.xlsx`` se abre entero con openpyxl: un ``.csv`` o un ``.xls`` se
    copian pasándolos antes a un libro sólo con los datos, sin estimación."""
    libro = estimar_libro(ruta, archivo.hoja_activa) if archivo.extension == ".xlsx" else None
    return CeldasDeCopia(celdas_del_archivo(archivo), libro)


def comprobar_tope_copia(celdas: CeldasDeCopia, sujeto: str, accion: str, alternativa: str) -> None:
    """``comprobar_tope_openpyxl`` con la hoja leída y, además, con el libro entero.

    Si es el libro el que pasa del tope, el mensaje lo dice: «otras hojas muy
    grandes» si son ellas la mayor parte, para que se quiten antes de volver a
    subirlo.
    """
    comprobar_tope_openpyxl(celdas.hoja, sujeto, accion, alternativa)
    libro = celdas.libro
    if libro is None:
        return
    maximo = _miles(ajustes.max_celdas_formato)
    if libro.estructura_excesiva:
        raise DemasiadasCeldas(
            f"{sujeto} tiene una estructura demasiado grande para {accion} con seguridad. "
            f"Vuelva a guardarlo con Excel quitando las hojas que no necesite. {alternativa}"
        )
    if libro.total <= ajustes.max_celdas_formato:
        return
    if libro.otras_hojas * 2 > libro.total:
        raise DemasiadasCeldas(
            f"{sujeto} tiene otras hojas muy grandes: para {accion} hay que abrir el libro "
            f"entero, que por lo que ocupa tiene unas {_miles(libro.total)} celdas, y el "
            f"máximo es {maximo}. Quite del libro las hojas que no necesite y vuelva a "
            f"subirlo. {alternativa}"
        )
    raise DemasiadasCeldas(
        f"{sujeto} ocupa demasiado: para {accion} hay que abrir el libro entero, que por "
        f"lo que ocupa tiene unas {_miles(libro.total)} celdas, y el máximo es {maximo}. "
        f"{alternativa}"
    )

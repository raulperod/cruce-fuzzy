"""Los dibujos de un libro en sus copias con formato.

openpyxl conserva las gráficas y, con Pillow, las imágenes; las formas y los cuadros de
texto se pierden. Aquí se leen las imágenes sin transformarlas (salen los mismos bytes) y
sin que una que no se entienda impida la copia, y se mira en el XML si algo se va a perder,
para avisarlo.

Sólo se abren PNG, JPEG y GIF: los demás formatos de Pillow son lectores que un libro no
necesita y que ampliarían lo que puede atacar un archivo preparado.
"""

from __future__ import annotations

import io
import logging
import posixpath
import warnings
import zipfile
import zlib
from copy import deepcopy
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import openpyxl.reader.excel as lector_excel
from openpyxl.chart.chartspace import ChartSpace
from openpyxl.chart.reader import read_chart
from openpyxl.drawing.image import Image
from openpyxl.drawing.spreadsheet_drawing import SpreadsheetDrawing
from openpyxl.packaging.relationship import get_dependents, get_rel, get_rels_path
from PIL import Image as Pillow

registro = logging.getLogger("cruce_fuzzy.imagenes")

AVISO_DIBUJOS = "Este libro tiene dibujos que la copia no conserva."

_FORMATOS = ("PNG", "JPEG", "GIF")
# De sobra para un logotipo o una foto a toda página; sólo se mira lo que declara.
_MAX_PIXELES = 50_000_000
_XDR = "{http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


# Lo que puede dar una imagen que falta, que no se admite o cuya entrada del zip está dañada
# o en una forma que ``zipfile`` no lee.
_ILEGIBLE = (
    ValueError,
    KeyError,
    AttributeError,
    zipfile.BadZipFile,
    zlib.error,
    EOFError,
    OSError,
    RuntimeError,
)


class Imagen(Image):
    """Una imagen con sus bytes tal como estaban en el libro.

    La de openpyxl guarda el archivo abierto y lo cierra al escribirlo, así que no se
    podía guardar dos veces (al separar, una vez por archivo)."""

    def __init__(self, datos: bytes) -> None:
        self.datos = datos
        self.format, self.width, self.height = _medir(datos)

    def _data(self) -> bytes:
        return self.datos


def _medir(datos: bytes) -> tuple[str, int, int]:
    """Formato y tamaño, leyendo sólo el principio. ``ValueError`` si no se admite."""
    try:
        with warnings.catch_warnings():
            # Pillow avisa de un tamaño grande y falla con uno enorme; aquí decide el tope.
            warnings.simplefilter("ignore", Pillow.DecompressionBombWarning)
            with Pillow.open(io.BytesIO(datos), formats=_FORMATOS) as abierta:
                ancho, alto = abierta.size
                formato = abierta.format
    except Exception as error:  # Un archivo dañado puede dar casi cualquiera.
        raise ValueError("imagen que no se puede leer") from error
    if ancho * alto > _MAX_PIXELES:
        raise ValueError("imagen con un tamaño declarado excesivo")
    # Las fotos de algunos teléfonos son un JPEG con otra imagen detrás («MPO»).
    return ("png" if formato == "PNG" else "gif" if formato == "GIF" else "jpeg"), ancho, alto


def _leer_dibujos(paquete: zipfile.ZipFile, parte: str) -> tuple[list[Any], list[Any]]:
    """Las gráficas y las imágenes de un dibujo. Sustituye a ``find_images`` de openpyxl,
    que falla con una imagen que falta en el paquete o con un tamaño excesivo."""
    dibujo_xml = ElementTree.fromstring(paquete.read(parte))
    try:
        dibujo = SpreadsheetDrawing.from_tree(dibujo_xml)
    except TypeError:
        return [], []
    relaciones = get_rels_path(parte)
    if relaciones not in paquete.namelist():
        return [], []
    partes = get_dependents(paquete, relaciones)

    graficas = []
    for relacion in dibujo._chart_rels:
        try:
            espacio = get_rel(paquete, partes, relacion.id, ChartSpace)
        except TypeError:
            continue
        grafica = read_chart(espacio)
        grafica.anchor = relacion.anchor
        graficas.append(grafica)

    imagenes = []
    for ancla in (*dibujo.absoluteAnchor, *dibujo.oneCellAnchor, *dibujo.twoCellAnchor):
        if ancla.pic is None:
            continue
        try:
            marco = ancla.pic.blipFill.blip
            imagen = Imagen(paquete.read(partes.get(marco.embed).target))
            # Citan otras partes del dibujo original que la copia no lleva: con ellas,
            # Excel pide reparar el libro.
            marco.link = None
            ancla.pic.nvPicPr.cNvPr.hlinkClick = None
            ancla.pic.nvPicPr.cNvPr.hlinkHover = None
        except _ILEGIBLE:
            registro.info("una imagen del libro no se conserva en la copia")
            continue
        imagen.anchor = ancla
        imagenes.append(imagen)
    return graficas, imagenes


# openpyxl no ofrece otra forma de elegir cómo se leen las imágenes.
lector_excel.find_images = _leer_dibujos


def copiar_imagenes(origen: Any, destino: Any, ultima_fila: int) -> None:
    """Pone en ``destino`` las imágenes de ``origen`` ancladas hasta ``ultima_fila``."""
    for imagen in origen._images:
        if _fila(imagen.anchor) <= ultima_fila:
            copia = Imagen(imagen.datos)
            copia.anchor = deepcopy(imagen.anchor)
            destino.add_image(copia)


def _fila(ancla: Any) -> int:
    """La fila (desde 1) donde empieza; una sin celda va fija arriba de la hoja."""
    desde = getattr(ancla, "_from", None)
    return 1 if desde is None else int(desde.row) + 1


# --- Lo que se pierde --------------------------------------------------------------------


def dibujos_que_se_pierden(
    ruta: Path, hoja: str | None = None, ultima_fila: int | None = None
) -> bool:
    """Si alguna hoja del libro (o sólo ``hoja``) tiene dibujos que la copia no lleva.

    Con ``ultima_fila``, como al separar: sólo van las imágenes ancladas hasta esa fila."""
    if ruta.suffix.lower() != ".xlsx":
        return False
    try:
        with zipfile.ZipFile(ruta) as paquete:
            return any(
                _se_pierde_algo(paquete, parte, ultima_fila) for parte in _dibujos_de(paquete, hoja)
            )
    except (zipfile.BadZipFile, ElementTree.ParseError, KeyError, OSError):
        return False


def aviso_de_dibujos(
    ruta: Path, hoja: str | None = None, ultima_fila: int | None = None
) -> str | None:
    return AVISO_DIBUJOS if dibujos_que_se_pierden(ruta, hoja, ultima_fila) else None


def _relaciones(paquete: zipfile.ZipFile, parte: str) -> dict[str, tuple[str, str]]:
    """Las relaciones internas de una parte: identificador → (clase, destino)."""
    nombre = get_rels_path(parte).lstrip("/")
    if nombre not in paquete.namelist():
        return {}
    carpeta = posixpath.dirname(parte)
    salida = {}
    for relacion in ElementTree.fromstring(paquete.read(nombre)):
        if relacion.get("TargetMode") != "External":
            destino = posixpath.normpath(posixpath.join("/" + carpeta, relacion.get("Target", "")))
            clase = relacion.get("Type", "").rsplit("/", 1)[-1]
            salida[relacion.get("Id", "")] = (clase, destino.lstrip("/"))
    return salida


def _dibujos_de(paquete: zipfile.ZipFile, hoja: str | None) -> list[str]:
    libro = ElementTree.fromstring(paquete.read("xl/workbook.xml"))
    del_libro = _relaciones(paquete, "xl/workbook.xml")
    dibujos = []
    for nodo in libro.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}sheet"):
        if hoja is not None and nodo.get("name") != hoja:
            continue
        _, parte = del_libro.get(nodo.get(f"{_R}id", ""), ("", ""))
        if parte:
            suyas = _relaciones(paquete, parte).values()
            dibujos += [destino for clase, destino in suyas if clase == "drawing"]
    return dibujos


def _se_pierde_algo(paquete: zipfile.ZipFile, parte: str, ultima_fila: int | None) -> bool:
    relaciones = _relaciones(paquete, parte)
    for ancla in ElementTree.fromstring(paquete.read(parte)):
        imagen, grafica = ancla.find(f"{_XDR}pic"), ancla.find(f"{_XDR}graphicFrame")
        if imagen is not None:
            marco = imagen.find(f"{_XDR}blipFill/{_A}blip")
            citada = "" if marco is None else marco.get(f"{_R}embed", "")
            try:
                _medir(paquete.read(relaciones[citada][1]))
            except _ILEGIBLE:
                return True
            fila = ancla.findtext(f"{_XDR}from/{_XDR}row") or "0"
            if ultima_fila is not None and int(fila) + 1 > ultima_fila:
                return True
        elif grafica is None or ultima_fila is not None:
            # Formas, cuadros de texto, grupos… y, al separar, las gráficas.
            return True
    return False

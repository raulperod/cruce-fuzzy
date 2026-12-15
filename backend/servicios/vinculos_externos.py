"""Los vínculos a otros libros, que openpyxl no sabe guardar como los escribe Excel 365.

Una fórmula como ``[1]Hoja1!$A$1`` apunta al libro externo número 1 de la lista
``<externalReferences>`` del libro. Excel 365 guarda la parte de cada uno
(``xl/externalLinks/externalLink1.xml``) con dos relaciones: la ruta relativa
(``rId1``, la que usa ``<externalBook r:id>``) y la absoluta, dentro de una extensión
de 2021 (``xxl21:alternateUrls``). openpyxl descarta la extensión y, al guardar, se
queda sólo con la segunda relación: ``r:id="rId1"`` apunta a algo que no existe, y
Excel de escritorio **no abre el archivo, ni reparándolo** (comprobado el 8-11-2026).
Y al separar, cada archivo es un libro nuevo sin ninguna lista de libros externos,
con las fórmulas copiadas tal cual: lo mismo.

Aquí se leen del original la parte de cada vínculo y sus relaciones, y después de que
openpyxl guarde se ponen en la salida tal cual venían: en las copias del mismo libro,
en lugar de las que escribió openpyxl; en un libro nuevo (separar), añadiendo la lista
al libro. Sólo se copian relaciones hacia fuera del paquete (``TargetMode="External"``):
una que apunte a otra parte del libro no se lleva, y entonces el libro sale como lo
guardó openpyxl.

La copia lleva así lo mismo que el original que se subió: la ruta del otro libro y los
valores que Excel guardó de él (CLAUDE.md, «Decisiones ya tomadas»).
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree

registro = logging.getLogger("cruce_fuzzy.vinculos_externos")

_NS_HOJA = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_PAQUETE = "http://schemas.openxmlformats.org/package/2006/relationships"
_TIPO_REL_VINCULO = f"{_NS_REL}/externalLink"
_CONTENIDO_VINCULO = "application/vnd.openxmlformats-officedocument.spreadsheetml.externalLink+xml"

# Tope de lo que se lee de los vínculos (la parte guarda los valores en caché del otro
# libro). Por encima, el libro sale como lo guarda openpyxl.
MAX_BYTES_VINCULOS = 32 * 1024 * 1024


@dataclass
class _Vinculo:
    parte: bytes
    relaciones: bytes | None


@dataclass
class VinculosDelLibro:
    """La parte de cada libro externo del original y sus relaciones, en el orden de
    ``<externalReferences>`` (el que numera las fórmulas: ``[1]``, ``[2]``…)."""

    vinculos: list[_Vinculo] = field(default_factory=list)


def _parte(base: str, destino: str) -> str:
    if destino.startswith("/"):
        return destino.lstrip("/")
    partes: list[str] = base.split("/") if base else []
    for trozo in destino.split("/"):
        if trozo == "..":
            if partes:
                partes.pop()
        elif trozo and trozo != ".":
            partes.append(trozo)
    return "/".join(partes)


def _rels_de(parte: str) -> str:
    carpeta, _, nombre = parte.rpartition("/")
    return f"{carpeta}/_rels/{nombre}.rels"


def _partes_de_los_vinculos(paquete: zipfile.ZipFile) -> list[str]:
    """La parte de cada ``<externalReference>`` del libro, en su orden."""
    libro = ElementTree.fromstring(paquete.read("xl/workbook.xml"))
    destinos: dict[str, str] = {}
    if "xl/_rels/workbook.xml.rels" in paquete.namelist():
        relaciones = ElementTree.fromstring(paquete.read("xl/_rels/workbook.xml.rels"))
        destinos = {
            r.get("Id", ""): _parte("xl", r.get("Target", ""))
            for r in relaciones.iter(f"{{{_NS_PAQUETE}}}Relationship")
        }
    partes = []
    for referencia in libro.iter(f"{{{_NS_HOJA}}}externalReference"):
        identificador = referencia.get(f"{{{_NS_REL}}}id", "")
        if identificador not in destinos:
            raise KeyError("vínculo sin relación")
        partes.append(destinos[identificador])
    return partes


def leer_vinculos(ruta_libro: Path) -> VinculosDelLibro | None:
    """Los vínculos a otros libros del original, o ``None`` si no tiene (o no se pueden
    leer, o alguno no es como se espera: entonces el libro sale como lo guarda openpyxl)."""
    try:
        with zipfile.ZipFile(ruta_libro) as paquete:
            partes = _partes_de_los_vinculos(paquete)
            if not partes:
                return None
            nombres = set(paquete.namelist())
            total = 0
            vinculos = VinculosDelLibro()
            for parte in partes:
                rels = _rels_de(parte)
                total += paquete.getinfo(parte).file_size
                if rels in nombres:
                    total += paquete.getinfo(rels).file_size
                if total > MAX_BYTES_VINCULOS:
                    registro.warning(
                        "vínculos a otros libros de más de %d MB: el libro sale como lo "
                        "guarda openpyxl",
                        MAX_BYTES_VINCULOS // (1024 * 1024),
                    )
                    return None
                relaciones = paquete.read(rels) if rels in nombres else None
                if relaciones is not None and not _solo_hacia_fuera(relaciones):
                    registro.warning(
                        "un vínculo a otro libro apunta dentro del paquete: no se restaura"
                    )
                    return None
                vinculos.vinculos.append(_Vinculo(paquete.read(parte), relaciones))
            return vinculos
    except (OSError, KeyError, ValueError, zipfile.BadZipFile, ElementTree.ParseError):
        return None


def _solo_hacia_fuera(relaciones: bytes) -> bool:
    raiz = ElementTree.fromstring(relaciones)
    return all(
        r.get("TargetMode") == "External" for r in raiz.iter(f"{{{_NS_PAQUETE}}}Relationship")
    )


def restaurar_vinculos(vinculos: VinculosDelLibro | None, ruta_salida: Path) -> int:
    """Pone en ``ruta_salida`` (ya guardado por openpyxl) los vínculos del original.
    Devuelve cuántos puso.

    Si algo falla, ``ruta_salida`` se queda como la guardó openpyxl y se sigue, como con
    los comentarios con hilo: perder la operación entera por esto sería peor."""
    if vinculos is None or not vinculos.vinculos:
        return 0
    try:
        return _restaurar(vinculos, ruta_salida)
    except (OSError, KeyError, ValueError, zipfile.BadZipFile, ElementTree.ParseError):
        registro.warning("no se pudieron restaurar los vínculos a otros libros de un libro")
        return 0


def _restaurar(vinculos: VinculosDelLibro, ruta_salida: Path) -> int:
    # Sólo se leen las partes que cambian (en un libro nuevo, el libro, sus relaciones y
    # los tipos); las demás, con la hoja grande, se copian en flujo al escribir.
    with zipfile.ZipFile(ruta_salida) as paquete:
        orden = paquete.namelist()
        en_la_salida = _partes_de_los_vinculos(paquete)
        partes: dict[str, bytes] = {}
        if not en_la_salida:
            for nombre in ("xl/workbook.xml", "xl/_rels/workbook.xml.rels", "[Content_Types].xml"):
                partes[nombre] = paquete.read(nombre)

    if len(en_la_salida) == len(vinculos.vinculos):
        # Una copia del mismo libro: openpyxl ya puso la lista y las partes; se cambia
        # su contenido por el del original.
        for parte, vinculo in zip(en_la_salida, vinculos.vinculos, strict=True):
            partes[parte] = vinculo.parte
            _poner_relaciones(partes, orden, _rels_de(parte), vinculo.relaciones)
    elif not en_la_salida:
        # Un libro nuevo (separar): se añaden la lista, las partes y sus relaciones.
        _anadir(partes, orden, vinculos)
    else:
        registro.warning("la copia no tiene los mismos vínculos que el original: no se tocan")
        return 0

    temporal = ruta_salida.with_name(ruta_salida.name + ".vinculos")
    try:
        with (
            zipfile.ZipFile(ruta_salida) as original,
            zipfile.ZipFile(temporal, "w", zipfile.ZIP_DEFLATED) as salida,
        ):
            for nombre in orden:
                if nombre in partes:
                    salida.writestr(nombre, partes[nombre])
                else:
                    with original.open(nombre) as entrada, salida.open(nombre, "w") as destino:
                        shutil.copyfileobj(entrada, destino, 1024 * 1024)
        os.replace(temporal, ruta_salida)
    finally:
        temporal.unlink(missing_ok=True)
    return len(vinculos.vinculos)


def _poner_relaciones(
    partes: dict[str, bytes], orden: list[str], nombre: str, relaciones: bytes | None
) -> None:
    if relaciones is None:
        partes.pop(nombre, None)
        if nombre in orden:
            orden.remove(nombre)
        return
    if nombre not in orden:
        orden.append(nombre)
    partes[nombre] = relaciones


def _anadir(partes: dict[str, bytes], orden: list[str], vinculos: VinculosDelLibro) -> None:
    libro = partes["xl/workbook.xml"].decode("utf-8")
    rels_libro = "xl/_rels/workbook.xml.rels"
    rels = partes[rels_libro].decode("utf-8")
    tipos = partes["[Content_Types].xml"].decode("utf-8")
    if "</sheets>" not in libro or "</Relationships>" not in rels or "</Types>" not in tipos:
        raise ValueError("libro sin la forma que escribe openpyxl")

    usados = set(re.findall(r'\bId="([^"]+)"', rels))
    referencias = []
    nuevas_rels = []
    nuevos_tipos = []
    numero = 0
    for vinculo in vinculos.vinculos:
        numero += 1
        while f"xl/externalLinks/externalLink{numero}.xml" in orden:
            numero += 1
        parte = f"xl/externalLinks/externalLink{numero}.xml"
        identificador = f"rIdVinculo{numero}"
        while identificador in usados:
            identificador += "x"
        usados.add(identificador)
        orden.append(parte)
        partes[parte] = vinculo.parte
        _poner_relaciones(partes, orden, _rels_de(parte), vinculo.relaciones)
        referencias.append(f'<externalReference xmlns:r="{_NS_REL}" r:id="{identificador}"/>')
        nuevas_rels.append(
            f'<Relationship Id="{identificador}" Type="{_TIPO_REL_VINCULO}" '
            f'Target="externalLinks/externalLink{numero}.xml"/>'
        )
        nuevos_tipos.append(f'<Override PartName="/{parte}" ContentType="{_CONTENIDO_VINCULO}"/>')

    lista = "<externalReferences>" + "".join(referencias) + "</externalReferences>"
    partes["xl/workbook.xml"] = libro.replace("</sheets>", "</sheets>" + lista, 1).encode()
    partes[rels_libro] = rels.replace(
        "</Relationships>", "".join(nuevas_rels) + "</Relationships>", 1
    ).encode()
    partes["[Content_Types].xml"] = tipos.replace(
        "</Types>", "".join(nuevos_tipos) + "</Types>", 1
    ).encode()

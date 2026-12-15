"""Los comentarios con hilo de Excel 365, que openpyxl descarta.

Excel guarda cada comentario moderno («comentario encadenado», con sus
respuestas) dos veces: en una parte propia (``xl/threadedComments/…``) y como
una nota clásica para las versiones antiguas, cuyo autor es ``tc={id}`` y cuyo
texto empieza por «[Comentario encadenado] Su versión de Excel…». openpyxl sólo
entiende la nota: al guardar desaparece el comentario moderno y queda la nota
con ese aviso. Con miles de comentarios en un libro real, cada copia que hacía
la aplicación (consolidar, separar, limpiar, unir, la copia marcada) los
convertía todos en notas.

Aquí se leen del libro original y, después de que openpyxl guarde, se vuelven a
poner en el archivo de salida. Sólo se pone un comentario donde la nota de esa
celda en la salida es la suya (autor ``tc={id}``): así nunca queda un comentario
moderno sobre una nota distinta (la que pone la copia marcada con el valor
anterior, por ejemplo), y si una celda se movió, se pone donde está ahora.

Se trabaja con el texto del XML y no con un árbol: reescribir el árbol cambiaría
los prefijos de los espacios de nombres, y Excel es exigente con ellos.
"""

from __future__ import annotations

import logging
import re
import shutil
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree

registro = logging.getLogger("cruce_fuzzy.comentarios_hilo")

_NS_HOJA = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_PAQUETE = "http://schemas.openxmlformats.org/package/2006/relationships"

# Los que escribe Excel; se usan si el original no dice otros.
_TIPO_REL_HILO = "http://schemas.microsoft.com/office/2017/10/relationships/threadedComment"
_TIPO_REL_PERSONA = "http://schemas.microsoft.com/office/2017/10/relationships/person"
_CONTENIDO_HILO = "application/vnd.ms-excel.threadedcomments+xml"
_CONTENIDO_PERSONA = "application/vnd.ms-excel.person+xml"
_PARTE_PERSONAS = "xl/persons/person.xml"

# Tope de lo que se lee de las partes de comentarios con hilo y de personas. Excel
# guarda unos cientos de bytes por comentario: el libro real de 13 939 comentarios
# no llega a 10 MB. Por encima, el libro se trata como si no tuviera comentarios con
# hilo (quedan las notas de openpyxl): leerlas costaría memoria en el hilo de la copia.
MAX_BYTES_PARTE_HILOS = 32 * 1024 * 1024

_APERTURA = "<threadedComment"
_CIERRE = "</threadedComment>"
_ATRIBUTO = re.compile(r"""\b(ref|id|parentId)=(["'])(.*?)\2""")
_REF = re.compile(r"""\bref=(["']).*?\1""")


@dataclass
class _Comentario:
    texto_xml: str
    ref: str
    identificador: str
    padre: str | None


@dataclass
class _HilosDeHoja:
    inicio: str  # declaración XML y etiqueta raíz, tal cual
    fin: str
    comentarios: list[_Comentario]


@dataclass
class HilosDelLibro:
    """Los comentarios con hilo de cada hoja del libro original, por su título."""

    hojas: dict[str, _HilosDeHoja] = field(default_factory=dict)
    personas: bytes | None = None


def _parte(base: str, destino: str) -> str:
    """La ruta dentro del paquete de un destino relativo a la carpeta ``base``."""
    if destino.startswith("/"):
        return destino.lstrip("/")
    partes = [p for p in base.split("/") if p]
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


def _relaciones(paquete: zipfile.ZipFile, ruta_rels: str) -> list[dict[str, str]]:
    if ruta_rels not in paquete.namelist():
        return []
    raiz = ElementTree.fromstring(paquete.read(ruta_rels))
    return [dict(r.attrib) for r in raiz.iter(f"{{{_NS_PAQUETE}}}Relationship")]


def _hojas(paquete: zipfile.ZipFile) -> dict[str, str]:
    """Título de cada hoja → su parte («xl/worksheets/sheet1.xml»)."""
    libro = ElementTree.fromstring(paquete.read("xl/workbook.xml"))
    destinos = {
        r["Id"]: _parte("xl", r.get("Target", ""))
        for r in _relaciones(paquete, "xl/_rels/workbook.xml.rels")
    }
    return {
        hoja.get("name", ""): destinos[id_rel]
        for hoja in libro.iter(f"{{{_NS_HOJA}}}sheet")
        if (id_rel := hoja.get(f"{{{_NS_REL}}}id")) in destinos
    }


def _destino_por_tipo(
    paquete: zipfile.ZipFile, parte: str, sufijo_tipo: str
) -> tuple[str, str] | None:
    """(parte de destino, tipo) de la relación de ``parte`` cuyo tipo acaba en el sufijo."""
    carpeta = parte.rpartition("/")[0]
    for relacion in _relaciones(paquete, _rels_de(parte)):
        tipo = relacion.get("Type", "")
        if tipo.endswith(sufijo_tipo):
            return _parte(carpeta, relacion.get("Target", "")), tipo
    return None


def _es_letra_de_palabra(caracter: str) -> bool:
    return caracter.isalnum() or caracter == "_"


def _elementos(xml: str) -> list[tuple[int, int]]:
    """(inicio, fin) de cada ``<threadedComment …/>`` o ``<threadedComment …>…
    </threadedComment>`` del texto, en orden y sin solaparse.

    Da lo mismo que la expresión regular que se usaba con ``finditer`` (la apertura
    sin más letras detrás, los atributos hasta el primer «>», y «/>» o el primer
    cierre), pero en tiempo lineal: con miles de aperturas sin cierre, la expresión
    recorría el resto del texto en cada una (con 20 000, minutos), en el hilo de la
    copia y sin poder cancelarse. Aquí la posición del siguiente «>» y la del
    siguiente cierre se recuerdan: nunca se busca dos veces el mismo tramo.
    """
    encontrados: list[tuple[int, int]] = []
    mayor_que = cierre = -2  # -2: sin buscar todavía; -1: no hay más
    posicion = 0
    while (inicio := xml.find(_APERTURA, posicion)) != -1:
        tras_nombre = inicio + len(_APERTURA)
        posicion = inicio + 1
        if tras_nombre < len(xml) and _es_letra_de_palabra(xml[tras_nombre]):
            continue  # «<threadedComments»: otro elemento
        if mayor_que == -2 or (mayor_que != -1 and mayor_que < tras_nombre):
            mayor_que = xml.find(">", tras_nombre)
        if mayor_que == -1:
            break  # sin «>», ninguna apertura posterior se cierra
        if xml[mayor_que - 1] == "/" and mayor_que - 1 >= tras_nombre:
            fin = mayor_que + 1
        else:
            if cierre == -2 or (cierre != -1 and cierre < mayor_que + 1):
                cierre = xml.find(_CIERRE, mayor_que + 1)
            if cierre == -1:
                continue  # éste no cierra; uno posterior con «/>» todavía puede valer
            fin = cierre + len(_CIERRE)
        encontrados.append((inicio, fin))
        posicion = fin
    return encontrados


def _demasiado_grande(paquete: zipfile.ZipFile, parte: str) -> bool:
    if paquete.getinfo(parte).file_size <= MAX_BYTES_PARTE_HILOS:
        return False
    # Sólo el hecho: ni el nombre del libro ni el de la parte.
    registro.warning(
        "comentarios con hilo de más de %d MB: el libro sale con las notas",
        MAX_BYTES_PARTE_HILOS // (1024 * 1024),
    )
    return True


def leer_hilos(ruta_libro: Path) -> HilosDelLibro | None:
    """Los comentarios con hilo del libro, o ``None`` si no tiene (o no se
    pueden leer: entonces el libro sale como hasta ahora, con las notas)."""
    try:
        with zipfile.ZipFile(ruta_libro) as paquete:
            hilos = HilosDelLibro()
            for titulo, parte_hoja in _hojas(paquete).items():
                encontrado = _destino_por_tipo(paquete, parte_hoja, "/threadedComment")
                if encontrado is None or encontrado[0] not in paquete.namelist():
                    continue
                if _demasiado_grande(paquete, encontrado[0]):
                    return None
                xml = paquete.read(encontrado[0]).decode("utf-8")
                elementos = _elementos(xml)
                if not elementos:
                    continue
                comentarios = []
                for inicio, fin in elementos:
                    texto = xml[inicio:fin]
                    etiqueta = texto[: texto.index(">") + 1]
                    atributos = {nombre: valor for nombre, _, valor in _ATRIBUTO.findall(etiqueta)}
                    if "ref" not in atributos or "id" not in atributos:
                        continue
                    comentarios.append(
                        _Comentario(
                            texto, atributos["ref"], atributos["id"], atributos.get("parentId")
                        )
                    )
                hilos.hojas[titulo] = _HilosDeHoja(
                    xml[: elementos[0][0]], xml[elementos[-1][1] :], comentarios
                )
            if not hilos.hojas:
                return None
            personas = _destino_por_tipo(paquete, "xl/workbook.xml", "/person")
            if personas is not None and personas[0] in paquete.namelist():
                if _demasiado_grande(paquete, personas[0]):
                    return None
                hilos.personas = paquete.read(personas[0])
            return hilos
    except (KeyError, ValueError, UnicodeDecodeError, zipfile.BadZipFile, ElementTree.ParseError):
        return None


def _autores_de_las_notas(paquete: zipfile.ZipFile, parte_hoja: str) -> dict[str, str]:
    """Celda → autor de su nota clásica, en el libro que guardó openpyxl."""
    encontrado = _destino_por_tipo(paquete, parte_hoja, "/comments")
    if encontrado is None or encontrado[0] not in paquete.namelist():
        return {}
    raiz = ElementTree.fromstring(paquete.read(encontrado[0]))
    autores = [a.text or "" for a in raiz.iter(f"{{{_NS_HOJA}}}author")]
    resultado = {}
    for nota in raiz.iter(f"{{{_NS_HOJA}}}comment"):
        indice = int(nota.get("authorId", "-1"))
        if 0 <= indice < len(autores):
            resultado[nota.get("ref", "")] = autores[indice]
    return resultado


def _con_ref(comentario: _Comentario, ref: str) -> str:
    etiqueta_fin = comentario.texto_xml.index(">") + 1
    etiqueta = _REF.sub(f'ref="{ref}"', comentario.texto_xml[:etiqueta_fin], count=1)
    return etiqueta + comentario.texto_xml[etiqueta_fin:]


def _id_libre(existentes: set[str], base: str) -> str:
    numero = 1
    while f"{base}{numero}" in existentes:
        numero += 1
    return f"{base}{numero}"


def restaurar_hilos(
    hilos: HilosDelLibro | None,
    ruta_salida: Path,
    mover: Callable[[str, str], str | None] | None = None,
) -> int:
    """Vuelve a poner en ``ruta_salida`` (ya guardado por openpyxl) los
    comentarios con hilo del original. Devuelve cuántos puso.

    ``mover(título de hoja, celda) -> celda`` da dónde está ahora la celda de
    un comentario, o ``None`` si esa celda no está en la salida (al separar,
    las filas de otros grupos). Sin ``mover``, cada celda sigue en su sitio.
    Un comentario va con sus respuestas, y sólo si la nota de su nueva celda
    es la suya (autor ``tc={id}``).

    Si algo falla, ``ruta_salida`` se queda como la guardó openpyxl (válida,
    con las notas) y se sigue: lo mismo que con un original que no se puede
    leer. Perder la operación entera por esto sería peor que perder el hilo."""
    if hilos is None:
        return 0
    try:
        return _restaurar(hilos, ruta_salida, mover)
    except (OSError, KeyError, ValueError, zipfile.BadZipFile, ElementTree.ParseError):
        registro.warning("no se pudieron restaurar los comentarios con hilo de un libro")
        return 0


def _restaurar(
    hilos: HilosDelLibro,
    ruta_salida: Path,
    mover: Callable[[str, str], str | None] | None,
) -> int:
    # Sólo se leen las partes que cambian (las relaciones de las hojas con comentarios,
    # los tipos y las del libro); las demás, con la hoja grande, se copian en flujo al
    # escribir. Antes se leían todas descomprimidas a la vez, unos 300 MB más con un
    # libro de 2 millones de celdas.
    with zipfile.ZipFile(ruta_salida) as paquete:
        orden = paquete.namelist()
        existentes = set(orden)
        hojas_salida = _hojas(paquete)
        autores_por_hoja = {
            titulo: _autores_de_las_notas(paquete, hojas_salida[titulo])
            for titulo in hilos.hojas
            if titulo in hojas_salida
        }
        cambiadas: dict[str, bytes] = {}

        def parte(nombre: str) -> bytes:
            if nombre not in cambiadas:
                cambiadas[nombre] = paquete.read(nombre)
            return cambiadas[nombre]

        puestos, nuevas = _poner_hilos(
            hilos, mover, autores_por_hoja, hojas_salida, existentes, parte, cambiadas
        )
    if not puestos:
        return 0

    temporal = ruta_salida.with_name(ruta_salida.name + ".hilos")
    try:
        with (
            zipfile.ZipFile(ruta_salida) as original,
            zipfile.ZipFile(temporal, "w", zipfile.ZIP_DEFLATED) as paquete,
        ):
            for nombre in orden:
                if nombre in cambiadas:
                    paquete.writestr(nombre, cambiadas[nombre])
                else:
                    # En flujo: la hoja grande no se descomprime entera en memoria.
                    with original.open(nombre) as entrada, paquete.open(nombre, "w") as salida:
                        shutil.copyfileobj(entrada, salida, 1024 * 1024)
            for nombre, contenido in nuevas.items():
                paquete.writestr(nombre, contenido)
        temporal.replace(ruta_salida)
    finally:
        temporal.unlink(missing_ok=True)
    # En «debug»: al separar se llama una vez por archivo generado.
    registro.debug("comentarios con hilo restaurados: %d", puestos)
    return puestos


def _poner_hilos(
    hilos: HilosDelLibro,
    mover: Callable[[str, str], str | None] | None,
    autores_por_hoja: dict[str, dict[str, str]],
    hojas_salida: dict[str, str],
    existentes: set[str],
    parte: Callable[[str], bytes],
    cambiadas: dict[str, bytes],
) -> tuple[int, dict[str, bytes]]:
    """Prepara los comentarios: las partes nuevas (las devuelve) y los cambios en las
    que ya había (en ``cambiadas``, leídas con ``parte``). Devuelve cuántos puso."""
    nuevas: dict[str, bytes] = {}
    puestos = 0
    for titulo, autores in autores_por_hoja.items():
        if not autores:
            continue
        hoja = hilos.hojas[titulo]
        # Primero dónde queda cada comentario; después, sus respuestas con él
        # (en dos pasadas: el orden del XML no garantiza el padre antes).
        nueva_celda: dict[str, str] = {}
        for comentario in hoja.comentarios:
            if comentario.padre is None:
                destino = mover(titulo, comentario.ref) if mover else comentario.ref
                if destino is not None and autores.get(destino, "").lower() == (
                    f"tc={comentario.identificador}".lower()
                ):
                    nueva_celda[comentario.identificador] = destino
        textos = [
            _con_ref(comentario, nueva_celda[comentario.padre or comentario.identificador])
            for comentario in hoja.comentarios
            if (comentario.padre or comentario.identificador) in nueva_celda
        ]
        if not textos:
            continue

        numero = 1
        while f"xl/threadedComments/threadedComment{numero}.xml" in existentes or (
            f"xl/threadedComments/threadedComment{numero}.xml" in nuevas
        ):
            numero += 1
        parte_hilos = f"xl/threadedComments/threadedComment{numero}.xml"
        nuevas[parte_hilos] = (hoja.inicio + "".join(textos) + hoja.fin).encode("utf-8")

        ruta_rels = _rels_de(hojas_salida[titulo])
        rels = parte(ruta_rels).decode("utf-8")
        id_rel = _id_libre(set(re.findall(r'\bId="([^"]+)"', rels)), "rIdHilos")
        cambiadas[ruta_rels] = rels.replace(
            "</Relationships>",
            f'<Relationship Id="{id_rel}" Type="{_TIPO_REL_HILO}" '
            f'Target="../threadedComments/threadedComment{numero}.xml"/></Relationships>',
        ).encode("utf-8")
        tipos = parte("[Content_Types].xml").decode("utf-8")
        cambiadas["[Content_Types].xml"] = tipos.replace(
            "</Types>",
            f'<Override PartName="/{parte_hilos}" ContentType="{_CONTENIDO_HILO}"/></Types>',
        ).encode("utf-8")
        puestos += len(textos)

    if not puestos:
        return 0, nuevas

    if hilos.personas is not None and _PARTE_PERSONAS not in existentes:
        nuevas[_PARTE_PERSONAS] = hilos.personas
        rels = parte("xl/_rels/workbook.xml.rels").decode("utf-8")
        id_rel = _id_libre(set(re.findall(r'\bId="([^"]+)"', rels)), "rIdPersonas")
        cambiadas["xl/_rels/workbook.xml.rels"] = rels.replace(
            "</Relationships>",
            f'<Relationship Id="{id_rel}" Type="{_TIPO_REL_PERSONA}" '
            'Target="persons/person.xml"/></Relationships>',
        ).encode("utf-8")
        tipos = parte("[Content_Types].xml").decode("utf-8")
        cambiadas["[Content_Types].xml"] = tipos.replace(
            "</Types>",
            f'<Override PartName="/{_PARTE_PERSONAS}" ContentType="{_CONTENIDO_PERSONA}"/></Types>',
        ).encode("utf-8")

    return puestos, nuevas

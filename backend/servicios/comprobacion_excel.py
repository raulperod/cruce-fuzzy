"""Lo que se comprueba de un ``.xlsx`` antes de dárselo al lector (calamine, en Rust).

El lector reserva memoria según lo que el libro dice de sí mismo y, si no la consigue,
Rust **aborta el proceso entero**: el servidor de todos, sin excepción que atrapar. Aquí
se miden esas cifras leyendo el zip y su XML en flujo, con dos reglas:

* se mira **lo mismo que mirará el lector**: busca las partes sin distinguir mayúsculas,
  en la carpeta que digan las relaciones y sin atender al espacio de nombres;
* lo que no se entiende, o se puede entender de dos formas, **se rechaza**. Dejarlo pasar
  «porque ya lo dirá el lector» es lo que permitía tumbar el servidor (25-12-2026).
"""

from __future__ import annotations

import copy
import re
import zipfile
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import IO
from xml.parsers import expat

from config import ajustes
from errores import ArchivoCorrupto, ArchivoDemasiadoGrande, HojaDemasiadoGrande

_FIRMA_ZIP = b"PK\x03\x04"
_FIN_DEL_ZIP = b"PK\x05\x06"
_TROZO = 1024 * 1024
_TROZO_HOJA = 4 * 1024 * 1024
_MAX_BYTES_ESTRUCTURA = 16 * 1024 * 1024

# Referencias de celda en el XML de una hoja. La forma que escriben Excel y openpyxl
# («<c r="B12"») se busca por su principio literal, que es rápido. Si algo del trozo tiene
# otra forma (un prefijo, comillas simples, «r» detrás de otro atributo o repetida, celdas
# sin «r»), la hoja se recorre entera con un analizador de XML: más lento, pero exacto.
_CELDA_HABITUAL = re.compile(rb'<c r="([A-Z]{1,3})([0-9]{1,8})"')
_CELDA = re.compile(rb"<(?:[^\s<>/:]*:)?c[\s/>]")
_ATRIBUTO_R = re.compile(rb"[\s\"']r\s*=")
# La primera celda con contenido: una con sólo formato («<c r="A1" s="3"/>») no cuenta.
_CELDA_CON_DATO = re.compile(rb'<c r="[A-Z]{1,3}([0-9]{1,8})"[^>]*>\s*<(?:v|is|f)\b')
_REFERENCIA_CELDA = re.compile(r"([A-Za-z]{1,3})([0-9]{1,8})")
_REFERENCIA_FILA = re.compile(r"[0-9]{1,8}")

# ``RuntimeError``: una parte con contraseña o, por ``NotImplementedError``, un modo de
# compresión que Python no conoce.
_ERRORES_ZIP = (OSError, ValueError, RuntimeError, EOFError, zipfile.BadZipFile, zlib.error)

Atributos = dict[str, str]


def _no_comprobable(detalle: str | None = None) -> ArchivoCorrupto:
    return ArchivoCorrupto(
        "El archivo de Excel está dañado o tiene algo fuera de lo normal que no se pudo "
        "comprobar. Ábralo con Excel, guárdelo como «Libro de Excel (*.xlsx)» y vuelva a "
        "subirlo.",
        detalle=detalle,
    )


# --- El zip -------------------------------------------------------------------


def es_zip(ruta: Path) -> bool:
    """Por la firma del principio, como ``detectar_formato``. Un ``.xls`` antiguo no lo es."""
    with ruta.open("rb") as archivo:
        return archivo.read(len(_FIRMA_ZIP)) == _FIRMA_ZIP


def _partes(paquete: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    """Cada parte por su nombre como lo busca el lector: en minúsculas y con «/»."""
    if _FIN_DEL_ZIP in paquete.comment:  # dos finales: cada lector podría creer a uno
        raise _no_comprobable()
    partes: dict[str, zipfile.ZipInfo] = {}
    for entrada in paquete.infolist():
        nombre = entrada.filename.replace("\\", "/").lower()
        if nombre in partes:
            raise _no_comprobable()
        partes[nombre] = entrada
    return partes


def _medir(paquete: zipfile.ZipFile, entrada: zipfile.ZipInfo) -> None:
    """Descomprime la parte, sin guardarla, y la rechaza si trae más de lo que declara.

    ``zipfile`` corta en el tamaño declarado; el lector no. Con una copia de la entrada
    que declara un byte más, y sin su CRC, se ve si hay algo detrás."""
    sin_corte = copy.copy(entrada)
    sin_corte.file_size = entrada.file_size + 1
    sin_corte.CRC = None  # type: ignore[assignment]  # sin CRC no se comprueba
    leidos = 0
    with paquete.open(sin_corte) as datos:
        while trozo := datos.read(_TROZO):
            leidos += len(trozo)
    if leidos > entrada.file_size:
        raise _no_comprobable()


def verificar_expansion_razonable(ruta: Path, maximo: int) -> None:
    """Rechaza los .xlsx que se expandirían hasta agotar la memoria.

    Un .xlsx es un zip, así que el límite de tamaño de subida no acota lo que ocupa una
    vez descomprimido. Primero se suma lo que declara el directorio central, que no
    cuesta nada, y después se mide que ninguna parte traiga más de lo declarado.
    """
    if not es_zip(ruta):
        return  # .xls antiguo: no es un zip
    try:
        with zipfile.ZipFile(ruta) as paquete:
            entradas = paquete.infolist()
            if sum(entrada.file_size for entrada in entradas) > maximo:
                raise ArchivoDemasiadoGrande(
                    "El contenido del archivo, una vez descomprimido, supera "
                    f"{maximo // (1024 * 1024)} MB y no se puede procesar con seguridad."
                )
            for entrada in entradas:
                _medir(paquete, entrada)
    except _ERRORES_ZIP as error:
        raise ArchivoCorrupto("El archivo de Excel está dañado y no se pudo abrir.") from error


# --- El XML -------------------------------------------------------------------


class _Basta(Exception):
    """Ya se encontró lo que se buscaba: no hace falta leer el resto."""


def _local(nombre: str) -> str:
    return nombre.rpartition(":")[2]


def _recorrer(
    datos: IO[bytes],
    al_abrir: Callable[[str, Atributos], None],
    al_cerrar: Callable[[str], None] | None = None,
) -> None:
    """Pasa el XML en flujo, con los nombres sin su prefijo."""
    analizador = expat.ParserCreate()
    analizador.StartElementHandler = lambda nombre, atributos: al_abrir(_local(nombre), atributos)
    if al_cerrar is not None:
        analizador.EndElementHandler = lambda nombre: al_cerrar(_local(nombre))
    try:
        while trozo := datos.read(_TROZO):
            analizador.Parse(trozo, False)
        analizador.Parse(b"", True)
    except _Basta:
        return


def _relaciones(paquete: zipfile.ZipFile, entrada: zipfile.ZipInfo) -> list[Atributos]:
    if entrada.file_size > _MAX_BYTES_ESTRUCTURA:
        raise _no_comprobable()
    encontradas: list[Atributos] = []

    def al_abrir(nombre: str, atributos: Atributos) -> None:
        if nombre == "Relationship":
            encontradas.append(atributos)

    with paquete.open(entrada) as datos:
        _recorrer(datos, al_abrir)
    return encontradas


def _carpeta_del_libro(paquete: zipfile.ZipFile, partes: dict[str, zipfile.ZipInfo]) -> str:
    """Dónde está el libro («xl/», casi siempre), según las relaciones del paquete."""
    destinos = [
        relacion.get("Target", "")
        for relacion in _relaciones(paquete, partes["_rels/.rels"])
        if relacion.get("Type", "").endswith("/relationships/officeDocument")
    ]
    if len(destinos) != 1:
        raise _no_comprobable()
    carpeta, barra, _ = destinos[0].rpartition("/")
    return (carpeta + barra).removeprefix("/")


def _comprobar_textos(paquete: zipfile.ZipFile, entrada: zipfile.ZipInfo) -> None:
    """El lector reserva sitio para ``uniqueCount`` textos nada más abrir el libro.

    Hay programas que ponen ahí otra cuenta, así que no se compara con los que
    hay de verdad, sólo con un tope (la memoria reservada y sin usar no se ocupa)."""
    declarados = 0

    def al_abrir(nombre: str, atributos: Atributos) -> None:
        nonlocal declarados
        if nombre == "sst":
            cifras: list[str] = re.findall(r"[0-9]+", atributos.get("uniqueCount", ""))
            # Con más de 18 cifras no hace falta saber cuánto es.
            declarados = max((int(c) if len(c) < 19 else 10**18 for c in cifras), default=0)
            raise _Basta

    with paquete.open(entrada) as datos:
        _recorrer(datos, al_abrir)
    if declarados > ajustes.max_textos_libro_excel:
        raise ArchivoDemasiadoGrande(
            "El libro de Excel dice tener más textos distintos de los que se pueden procesar "
            "con seguridad. Ábralo con Excel, guárdelo de nuevo y vuelva a subirlo."
        )


def comprobar_libro(ruta: Path) -> None:
    """Lo que hay que saber de un libro antes de abrirlo: lo que ocupa y sus textos."""
    verificar_expansion_razonable(ruta, ajustes.max_bytes_descomprimido)
    if not es_zip(ruta):
        return
    try:
        with zipfile.ZipFile(ruta) as paquete:
            partes = _partes(paquete)
            textos = partes.get(f"{_carpeta_del_libro(paquete, partes)}sharedstrings.xml".lower())
            if textos is not None:
                _comprobar_textos(paquete, textos)
    except (*_ERRORES_ZIP, KeyError, expat.ExpatError) as error:
        raise _no_comprobable(str(error)[:300]) from error


# --- El área de una hoja --------------------------------------------------------


def _parte_de_la_hoja(
    paquete: zipfile.ZipFile, hojas: tuple[str, ...], hoja: str
) -> zipfile.ZipInfo:
    """La parte del zip de la hoja ``hoja``. ``hojas`` son las que vio el lector: si aquí
    no salen las mismas, no se está mirando lo mismo que él."""
    partes = _partes(paquete)
    carpeta = _carpeta_del_libro(paquete, partes)
    destino_de: dict[str, str] = {}
    for relacion in _relaciones(paquete, partes[f"{carpeta}_rels/workbook.xml.rels".lower()]):
        identificador = relacion.get("Id", "")
        if identificador in destino_de:
            raise _no_comprobable()
        destino_de[identificador] = relacion.get("Target", "")

    encontradas: list[tuple[str, list[str]]] = []

    def al_abrir(nombre: str, atributos: Atributos) -> None:
        if nombre == "sheet":
            identificadores = [v for clave, v in atributos.items() if _local(clave) == "id"]
            encontradas.append((atributos.get("name", ""), identificadores))

    libro = partes[f"{carpeta}workbook.xml".lower()]
    if libro.file_size > _MAX_BYTES_ESTRUCTURA:
        raise _no_comprobable()
    with paquete.open(libro) as datos:
        _recorrer(datos, al_abrir)
    if tuple(nombre for nombre, _ in encontradas) != hojas:
        raise _no_comprobable()
    _, identificadores = encontradas[hojas.index(hoja)]
    if len(identificadores) != 1:
        raise _no_comprobable()
    destino = destino_de[identificadores[0]]
    parte = destino.removeprefix("/") if destino.startswith("/") else carpeta + destino
    return partes[parte.lower()]


def _columna(letras: str) -> int:
    numero = 0
    for letra in letras.upper():
        numero = numero * 26 + ord(letra) - 64
    return numero


def _letras(columna: int) -> str:
    letras = ""
    while columna:
        columna, resto = divmod(columna - 1, 26)
        letras = chr(65 + resto) + letras
    return letras


def _la_mayor(valores: list[bytes]) -> bytes:
    """La mayor referencia (números o letras de columna) sin convertir cada una: primero
    la más larga, y entre ésas la mayor."""
    largo = max(map(len, valores))
    return max(valor for valor in valores if len(valor) == largo)


def _todo_habitual(bloque: bytes, habituales: int) -> bool:
    """Si no hay más celdas que las ``habituales``, y con una sola «r» por celda y por
    fila: con otra detrás, cada lector podría quedarse con una distinta.

    Primero se cuenta con búsquedas literales, que pueden contar de más pero no de menos;
    las expresiones, varias veces más lentas, sólo si la cuenta no cuadra."""
    if b"\0" in bloque:  # otra codificación
        return False
    if (bloque.count(b"<c") != habituales or b":c" in bloque) and (
        len(_CELDA.findall(bloque)) != habituales
    ):
        return False
    esperadas = habituales + bloque.count(b'<row r="')
    separado = any(blanco in bloque for blanco in (b" =", b"\t=", b"\n=", b"\r=", b"\x0c="))
    if bloque.count(b"r=") == esperadas and not separado:
        return True
    return len(_ATRIBUTO_R.findall(bloque)) == esperadas


def _extremos_habituales(datos: IO[bytes]) -> tuple[int, int, int | None] | None:
    """La última fila, la última columna y la primera fila con dato, si **todas** las
    celdas tienen la forma habitual; ``None`` si alguna no."""
    fila_maxima = columna_maxima = 0
    primera: int | None = None
    cola = b""
    while trozo := datos.read(_TROZO_HOJA):
        texto = cola + trozo
        corte = texto.rfind(b"<")
        if corte <= 0:
            corte = len(texto)
        bloque, cola = texto[:corte], texto[corte:]
        referencias = _CELDA_HABITUAL.findall(bloque)
        if not _todo_habitual(bloque, len(referencias)):
            return None
        if not referencias:
            continue
        if primera is None:
            con_dato = _CELDA_CON_DATO.search(bloque)
            primera = int(con_dato[1]) if con_dato else None
        fila_maxima = max(fila_maxima, int(_la_mayor([f for _, f in referencias])))
        letras = _la_mayor(list({c for c, _ in referencias}))
        columna_maxima = max(columna_maxima, _columna(letras.decode()))
    # La cola es lo que va tras el último «<»: el cierre de la hoja, nunca una celda entera.
    return None if _CELDA.search(cola) else (fila_maxima, columna_maxima, primera)


def _extremos_exactos(datos: IO[bytes]) -> tuple[int, int]:
    """La última fila y la última columna, colocando cada celda como el lector: la que no
    dice dónde está va en la fila en curso, detrás de la anterior."""
    fila = 1
    columna = 1
    fila_maxima = columna_maxima = 0

    def al_abrir(nombre: str, atributos: Atributos) -> None:
        nonlocal fila, columna, fila_maxima, columna_maxima
        referencia = atributos.get("r")
        if nombre == "row" and referencia is not None:
            if not _REFERENCIA_FILA.fullmatch(referencia):
                raise _no_comprobable()
            fila = int(referencia)
        elif nombre == "c":
            suya = fila
            if referencia is not None:
                partida = _REFERENCIA_CELDA.fullmatch(referencia)
                if partida is None:
                    raise _no_comprobable()
                columna, suya = _columna(partida[1]), int(partida[2])
            fila_maxima = max(fila_maxima, suya)
            columna_maxima = max(columna_maxima, columna)
            columna += 1

    def al_cerrar(nombre: str) -> None:
        nonlocal fila, columna
        if nombre == "row":
            fila += 1
            columna = 1

    _recorrer(datos, al_abrir, al_cerrar)
    return fila_maxima, columna_maxima


def comprobar_area(ruta: Path, hojas: tuple[str, ...], hoja: str) -> int | None:
    """Rechaza una hoja que llega demasiado lejos antes de dársela al lector.

    calamine reserva la hoja entera, de la primera a la última fila y columna con algo,
    unos 32 bytes por celda: un .xlsx de unos KB con una celda en XFD1048576 pedía 512 GB
    y tumbaba el servidor de todos (visto el 9-11-2026).

    Devuelve de paso la primera fila con algún dato, o ``None`` si no se sabe: así un libro
    normal no hay que leerlo otra vez para saber que la cabecera está en la fila 1."""
    if not es_zip(ruta):
        return None  # .xls antiguo: como mucho 65 536 × 256
    primera: int | None = None
    try:
        with zipfile.ZipFile(ruta) as paquete:
            parte = _parte_de_la_hoja(paquete, hojas, hoja)
            with paquete.open(parte) as datos:
                extremos = _extremos_habituales(datos)
            if extremos is not None:
                fila, columna, primera = extremos
            else:
                with paquete.open(parte) as datos:
                    fila, columna = _extremos_exactos(datos)
    except (*_ERRORES_ZIP, KeyError, expat.ExpatError) as error:
        raise _no_comprobable(str(error)[:300]) from error
    area = fila * columna
    if area > ajustes.max_area_hoja_excel:
        raise HojaDemasiadoGrande(
            f"La hoja «{hoja}» llega hasta la fila {fila:,} y la columna "
            f"{_letras(columna)} ({area:,} celdas contando las vacías de en medio), y "
            f"se admiten como máximo {ajustes.max_area_hoja_excel:,}. Suele pasar cuando hay "
            "algo escrito muy lejos de los datos (un espacio o un formato en la última fila o "
            "columna de Excel): borre las filas y columnas sobrantes y vuelva a subirlo.".replace(
                ",", " "
            )
        )
    return primera

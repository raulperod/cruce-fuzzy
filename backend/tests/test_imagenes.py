"""Los logotipos de un libro en sus copias con formato."""

from __future__ import annotations

import io
import re
import struct
import zipfile
import zlib
from pathlib import Path
from typing import Any

import pytest
from openpyxl import load_workbook
from openpyxl.drawing.image import Image
from PIL import Image as Pillow

from servicios.consolidacion import GrupoSeparado
from servicios.escritura_base import _abrir_libro, separar_por_columna
from servicios.escritura_reglas import escribir_con_reglas
from servicios.imagenes import dibujos_que_se_pierden
from tests.test_escritura_cabecera import COLUMNAS, _limpiar, _marcar_version, _opciones, _unir
from tests.test_escritura_cabecera import libro as libro_con_titulo


def imagen(formato: str = "PNG", tamano: tuple[int, int] = (40, 20)) -> bytes:
    datos = io.BytesIO()
    Pillow.new("RGB", tamano, (30, 90, 160)).save(datos, format=formato)
    return datos.getvalue()


def con_imagenes(ruta: Path, **celdas: bytes) -> Path:
    """El libro con título, con una imagen anclada en cada celda (con su tamaño en ella)."""
    libro_con_titulo(ruta, 3)
    documento = load_workbook(ruta)
    for celda, datos in celdas.items():
        nueva = Image(io.BytesIO(datos))
        nueva.width, nueva.height = 111, 55
        documento["Datos"].add_image(nueva, celda)
    documento.save(ruta)
    return ruta


def cambiar(ruta: Path, parte: str, cambio: Any) -> None:
    """Reescribe una parte del zip con ``cambio(bytes)``."""
    with zipfile.ZipFile(ruta) as paquete:
        partes = {nombre: paquete.read(nombre) for nombre in paquete.namelist()}
    assert parte in partes, list(partes)
    partes[parte] = cambio(partes[parte])
    with zipfile.ZipFile(ruta, "w") as paquete:
        for nombre, datos in partes.items():
            paquete.writestr(nombre, datos)


def medios(ruta: Path) -> list[bytes]:
    with zipfile.ZipFile(ruta) as paquete:
        return [paquete.read(n) for n in sorted(paquete.namelist()) if "/media/" in n]


def anclas(ruta: Path) -> list[tuple[int, int, int, int]]:
    """Fila y columna (desde 1) y tamaño de cada imagen."""
    puestas = []
    for puesta in load_workbook(ruta)["Datos"]._images:
        desde, medida = puesta.anchor._from, puesta.anchor.ext
        puestas.append((desde.row + 1, desde.col + 1, medida.width, medida.height))
    return puestas


def _reglas(origen: Path, destino: Path, fila: int) -> None:
    escribir_con_reglas(origen, "Datos", COLUMNAS, 3, _opciones(), destino, fila_cabecera=fila)


def _separar(origen: Path, carpeta: Path) -> list[Path]:
    carpeta.mkdir()
    grupos = [GrupoSeparado(("NORTE",), (0, 2)), GrupoSeparado(("SUR",), (1,))]
    generados = separar_por_columna(origen, "Datos", COLUMNAS, 3, grupos, carpeta, fila_cabecera=4)
    return [generado.archivo_temporal for generado in generados]


@pytest.mark.parametrize("formato", ["PNG", "JPEG", "GIF"])
@pytest.mark.parametrize("escritor", [_limpiar, _marcar_version, _reglas, _unir])
def test_la_copia_lleva_la_misma_imagen(tmp_path: Path, escritor: Any, formato: str) -> None:
    logo = imagen(formato)
    origen = con_imagenes(tmp_path / "a.xlsx", B1=logo, C6=imagen(tamano=(9, 9)))
    assert dibujos_que_se_pierden(origen) is False
    destino = tmp_path / "b.xlsx"
    escritor(origen, destino, 4)
    assert medios(destino) == [logo, imagen(tamano=(9, 9))]
    assert anclas(destino) == anclas(origen)


def test_separar_lleva_lo_de_encima_y_no_lo_de_los_datos(tmp_path: Path) -> None:
    logo = imagen()
    origen = con_imagenes(tmp_path / "a.xlsx", B1=logo, C6=imagen(tamano=(9, 9)))
    for ruta in _separar(origen, tmp_path / "salida"):
        assert medios(ruta) == [logo]
        assert anclas(ruta) == anclas(origen)[:1]
    # Al separar, la de los datos no va: también se avisa.
    assert dibujos_que_se_pierden(origen, "Datos", 4) is True
    solo_logo = con_imagenes(tmp_path / "c.xlsx", B1=logo)
    assert dibujos_que_se_pierden(solo_logo, "Datos", 4) is False


def _png_enorme() -> bytes:
    """Un PNG de unos bytes que dice medir 60 000 × 60 000."""

    def trozo(tipo: bytes, datos: bytes) -> bytes:
        cuerpo = tipo + datos
        return struct.pack(">I", len(datos)) + cuerpo + struct.pack(">I", zlib.crc32(cuerpo))

    medidas = struct.pack(">IIBBBBB", 60_000, 60_000, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n" + trozo(b"IHDR", medidas) + trozo(b"IDAT", b"") + trozo(b"IEND", b"")
    )


@pytest.mark.parametrize(
    "mala",
    [imagen("BMP"), imagen("TIFF"), b"no es una imagen", b"", imagen()[:20], _png_enorme()],
    ids=["bmp", "tiff", "texto", "vacia", "cortada", "enorme"],
)
def test_una_imagen_que_no_se_admite_no_impide_la_copia(tmp_path: Path, mala: bytes) -> None:
    logo = imagen()
    origen = con_imagenes(tmp_path / "a.xlsx", B1=imagen(tamano=(9, 9)), A1=logo)
    cambiar(origen, "xl/media/image1.png", lambda _: mala)
    assert dibujos_que_se_pierden(origen) is True
    destino = tmp_path / "b.xlsx"
    _limpiar(origen, destino, 4)
    assert medios(destino) == [logo]
    for ruta in _separar(origen, tmp_path / "salida"):
        assert medios(ruta) == [logo]


def test_una_imagen_danada_dentro_del_paquete_no_impide_la_copia(tmp_path: Path) -> None:
    """El archivo se abre y sus datos están bien, pero leer la imagen del zip falla."""
    logo = imagen()
    origen = con_imagenes(tmp_path / "a.xlsx", B1=logo)
    with zipfile.ZipFile(origen) as paquete:
        entrada = paquete.getinfo("xl/media/image1.png")
        cabecera = entrada.header_offset
    contenido = bytearray(origen.read_bytes())
    largo_nombre, largo_extra = struct.unpack("<HH", contenido[cabecera + 26 : cabecera + 30])
    datos = cabecera + 30 + largo_nombre + largo_extra
    for posicion in range(datos + 10, datos + entrada.compress_size):
        contenido[posicion] ^= 0xFF
    origen.write_bytes(contenido)
    assert dibujos_que_se_pierden(origen) is True
    _limpiar(origen, tmp_path / "b.xlsx", 4)
    assert medios(tmp_path / "b.xlsx") == []


def test_una_imagen_que_falta_o_que_esta_fuera_del_libro(tmp_path: Path) -> None:
    origen = con_imagenes(tmp_path / "a.xlsx", B1=imagen())
    rels = "xl/drawings/_rels/drawing1.xml.rels"
    cambiar(origen, rels, lambda x: x.replace(b"image1.png", b"otra.png"))
    assert dibujos_que_se_pierden(origen) is True
    _limpiar(origen, tmp_path / "b.xlsx", 4)
    assert medios(tmp_path / "b.xlsx") == []
    # Con un identificador que no existe, tampoco.
    cambiar(origen, rels, lambda x: x.replace(b'Id="rId1"', b'Id="rId9"'))
    _limpiar(origen, tmp_path / "c.xlsx", 4)
    assert medios(tmp_path / "c.xlsx") == []


def test_un_enlace_en_la_imagen_no_deja_el_libro_roto(tmp_path: Path) -> None:
    """La copia no lleva la dirección del enlace: si lo citara, Excel pediría repararla."""
    origen = con_imagenes(tmp_path / "a.xlsx", B1=imagen())
    ns = b"http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    dibujo = "xl/drawings/drawing1.xml"
    with zipfile.ZipFile(origen) as paquete:
        assert b'descr="Picture"' in paquete.read(dibujo)

    def enlazar(xml: bytes) -> bytes:
        nuevo, veces = re.subn(
            rb'<((?:\w+:)?)cNvPr ([^>]*descr="Picture"[^>]*?)\s*/>',
            lambda m: (
                b"<"
                + m[1]
                + b"cNvPr "
                + m[2]
                + b'><a:hlinkClick xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
                + b' xmlns:r="'
                + ns
                + b'" r:id="rId7"/></'
                + m[1]
                + b"cNvPr>"
            ),
            xml,
        )
        assert veces == 1
        return nuevo

    cambiar(origen, dibujo, enlazar)
    destino = tmp_path / "b.xlsx"
    _limpiar(origen, destino, 4)
    with zipfile.ZipFile(destino) as paquete:
        assert b"rId7" not in paquete.read(dibujo)
    assert medios(destino) == [imagen()]


FORMA = (
    b'<xdr:twoCellAnchor xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"'
    b' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
    b"<xdr:from><xdr:col>3</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>0</xdr:row>"
    b"<xdr:rowOff>0</xdr:rowOff></xdr:from>"
    b"<xdr:to><xdr:col>5</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>2</xdr:row>"
    b"<xdr:rowOff>0</xdr:rowOff></xdr:to>"
    b'<xdr:sp macro="" textlink=""><xdr:nvSpPr><xdr:cNvPr id="9" name="Cuadro 1"/>'
    b'<xdr:cNvSpPr txBox="1"/></xdr:nvSpPr><xdr:spPr/>'
    b"<xdr:txBody><a:bodyPr/><a:p><a:r><a:t>Aviso</a:t></a:r></a:p></xdr:txBody></xdr:sp>"
    b"<xdr:clientData/></xdr:twoCellAnchor>"
)


def test_un_cuadro_de_texto_se_avisa_y_el_logotipo_se_conserva(tmp_path: Path) -> None:
    logo = imagen()
    origen = con_imagenes(tmp_path / "a.xlsx", B1=logo)
    cierre = b"</wsDr>"
    cambiar(origen, "xl/drawings/drawing1.xml", lambda x: x.replace(cierre, FORMA + cierre))
    assert dibujos_que_se_pierden(origen) is True
    assert dibujos_que_se_pierden(origen, "Datos", 4) is True
    _limpiar(origen, tmp_path / "b.xlsx", 4)
    assert medios(tmp_path / "b.xlsx") == [logo]


def test_sin_dibujos_no_se_avisa(tmp_path: Path) -> None:
    origen = libro_con_titulo(tmp_path / "a.xlsx", 3)
    assert dibujos_que_se_pierden(origen) is False
    # Lo que no es un libro de Excel tampoco.
    (tmp_path / "a.csv").write_text("A,B\n1,2\n", encoding="utf-8")
    assert dibujos_que_se_pierden(tmp_path / "a.csv") is False


def test_una_grafica_sigue_en_la_copia_y_no_en_los_separados(tmp_path: Path) -> None:
    from openpyxl.chart import BarChart, Reference

    origen = libro_con_titulo(tmp_path / "a.xlsx", 3)
    documento = load_workbook(origen)
    grafica = BarChart()
    grafica.add_data(Reference(documento["Datos"], min_col=1, min_row=5, max_row=7))
    documento["Datos"].add_chart(grafica, "H1")
    documento.save(origen)
    assert dibujos_que_se_pierden(origen) is False
    assert dibujos_que_se_pierden(origen, "Datos", 4) is True
    _limpiar(origen, tmp_path / "b.xlsx", 4)
    assert len(load_workbook(tmp_path / "b.xlsx")["Datos"]._charts) == 1


def test_las_imagenes_de_otra_hoja(tmp_path: Path) -> None:
    origen = libro_con_titulo(tmp_path / "a.xlsx", 3)
    documento = load_workbook(origen)
    documento.create_sheet("Otra").add_image(Image(io.BytesIO(imagen())), "A1")
    documento.save(origen)
    cambiar(origen, "xl/media/image1.png", lambda _: b"x")
    assert dibujos_que_se_pierden(origen) is True
    assert dibujos_que_se_pierden(origen, "Datos", 4) is False


def test_abrir_dos_veces_y_guardar_dos_veces(tmp_path: Path) -> None:
    """openpyxl cierra la imagen al guardar: la segunda copia fallaba."""
    documento = _abrir_libro(con_imagenes(tmp_path / "a.xlsx", B1=imagen()))
    for nombre in ("b.xlsx", "c.xlsx"):
        documento.save(tmp_path / nombre)
        assert medios(tmp_path / nombre) == [imagen()]

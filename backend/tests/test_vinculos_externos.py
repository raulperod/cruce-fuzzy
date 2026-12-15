"""Los vínculos a otros libros en las copias con openpyxl (`servicios/vinculos_externos.py`).

El libro de prueba lleva el vínculo tal como lo escribe Excel 365 (visto en un libro
hecho con Excel de escritorio el 8-11-2026): la parte con la extensión de 2021
(``xxl21:alternateUrls``) y dos relaciones, la relativa (``rId1``, la que usa
``<externalBook>``) y la absoluta. openpyxl se queda sólo con la segunda y deja
``r:id="rId1"`` colgando: Excel no abre la copia, ni reparándola.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from servicios import vinculos_externos
from servicios.consolidacion import GrupoSeparado
from servicios.escritura_base import escribir_base_actualizada, separar_por_columna
from servicios.vinculos_externos import leer_vinculos, restaurar_vinculos

_PRINCIPAL = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_RELACIONES = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PARTE = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
    f'<externalLink xmlns="{_PRINCIPAL}" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'mc:Ignorable="x14 xxl21" '
    'xmlns:x14="http://schemas.microsoft.com/office/spreadsheetml/2009/9/main" '
    'xmlns:xxl21="http://schemas.microsoft.com/office/spreadsheetml/2021/extlinks2021">'
    f'<externalBook xmlns:r="{_RELACIONES}" r:id="rId1"><xxl21:alternateUrls>'
    '<xxl21:absoluteUrl r:id="rId2"/></xxl21:alternateUrls>'
    '<sheetNames><sheetName val="Hoja1"/></sheetNames><sheetDataSet><sheetData sheetId="0">'
    '<row r="1"><cell r="A1"><v>42</v></cell></row></sheetData></sheetDataSet>'
    "</externalBook></externalLink>"
).encode()
_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    f'<Relationship Id="rId2" Type="{_RELACIONES}/externalLinkPath" '
    'Target="file:///\\\\servidor\\compartida\\otro.xlsx" TargetMode="External"/>'
    f'<Relationship Id="rId1" Type="{_RELACIONES}/externalLinkPath" Target="otro.xlsx" '
    'TargetMode="External"/></Relationships>'
).encode()
_COLUMNAS = ["NOMBRE", "VALOR", "VINCULO"]


def _libro_con_vinculo(ruta: Path, relaciones: bytes = _RELS) -> Path:
    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.title = "Datos"
    hoja.append(_COLUMNAS)
    hoja.append(["Ana", 10, "=[1]Hoja1!$A$1"])
    hoja.append(["Luis", 20, "=[1]Hoja1!$A$1*2"])
    libro.save(ruta)
    with zipfile.ZipFile(ruta) as paquete:
        partes = {nombre: paquete.read(nombre) for nombre in paquete.namelist()}
    partes["xl/externalLinks/externalLink1.xml"] = _PARTE
    partes["xl/externalLinks/_rels/externalLink1.xml.rels"] = relaciones
    partes["xl/workbook.xml"] = partes["xl/workbook.xml"].replace(
        b"</sheets>",
        b'</sheets><externalReferences><externalReference r:id="rIdVinculo"/></externalReferences>',
    )
    partes["xl/_rels/workbook.xml.rels"] = partes["xl/_rels/workbook.xml.rels"].replace(
        b"</Relationships>",
        f'<Relationship Id="rIdVinculo" Type="{_RELACIONES}/externalLink" '
        'Target="externalLinks/externalLink1.xml"/></Relationships>'.encode(),
    )
    partes["[Content_Types].xml"] = partes["[Content_Types].xml"].replace(
        b"</Types>",
        b'<Override PartName="/xl/externalLinks/externalLink1.xml" ContentType="'
        b'application/vnd.openxmlformats-officedocument.spreadsheetml.externalLink+xml"/>'
        b"</Types>",
    )
    with zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED) as paquete:
        for nombre, contenido in partes.items():
            paquete.writestr(nombre, contenido)
    return ruta


def _vinculo_de(ruta: Path) -> tuple[bytes, bytes]:
    """La parte y las relaciones del único libro externo, siguiendo la lista del libro."""
    with zipfile.ZipFile(ruta) as paquete:
        (parte,) = vinculos_externos._partes_de_los_vinculos(paquete)
        assert parte in paquete.namelist()
        tipos = paquete.read("[Content_Types].xml").decode()
        assert f'PartName="/{parte}"' in tipos
        return paquete.read(parte), paquete.read(vinculos_externos._rels_de(parte))


def test_openpyxl_solo_deja_el_vinculo_roto(tmp_path: Path) -> None:
    """La falla, sin el arreglo: la relación rId1 que usa el vínculo desaparece."""
    origen = _libro_con_vinculo(tmp_path / "origen.xlsx")
    load_workbook(origen, keep_links=True).save(tmp_path / "openpyxl.xlsx")
    _, relaciones = _vinculo_de(tmp_path / "openpyxl.xlsx")
    assert b'Id="rId1"' not in relaciones


def test_la_copia_lleva_el_vinculo_del_original(tmp_path: Path) -> None:
    origen = _libro_con_vinculo(tmp_path / "origen.xlsx")
    copia = escribir_base_actualizada(origen, "Datos", _COLUMNAS, [], tmp_path / "copia.xlsx")
    assert _vinculo_de(copia) == (_PARTE, _RELS)
    hoja = load_workbook(copia)["Datos"]
    assert (hoja["C2"].value, hoja["C3"].value) == ("=[1]Hoja1!$A$1", "=[1]Hoja1!$A$1*2")


def test_separar_anade_el_vinculo_a_cada_archivo(tmp_path: Path) -> None:
    """Cada archivo separado es un libro nuevo, sin lista de libros externos, con las
    fórmulas copiadas tal cual: necesita el vínculo."""
    origen = _libro_con_vinculo(tmp_path / "origen.xlsx")
    salida = tmp_path / "salida"
    salida.mkdir()
    grupos = [GrupoSeparado(ruta=("Ana",), filas=(0,)), GrupoSeparado(ruta=("Luis",), filas=(1,))]
    generados = separar_por_columna(origen, "Datos", _COLUMNAS, 2, grupos, salida)
    for generado in generados:
        assert _vinculo_de(generado.archivo_temporal) == (_PARTE, _RELS)
        # Y sigue siendo un libro que openpyxl entiende, con su fórmula.
        assert load_workbook(generado.archivo_temporal)["Datos"]["C2"].value.startswith("=[1]")


def test_sin_vinculos_no_se_toca_nada(tmp_path: Path) -> None:
    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.append(["A"])
    libro.save(tmp_path / "sin.xlsx")
    assert leer_vinculos(tmp_path / "sin.xlsx") is None
    antes = (tmp_path / "sin.xlsx").read_bytes()
    assert restaurar_vinculos(None, tmp_path / "sin.xlsx") == 0
    assert (tmp_path / "sin.xlsx").read_bytes() == antes


def test_un_vinculo_que_apunta_dentro_del_paquete_no_se_lleva(tmp_path: Path) -> None:
    """Sólo se copian relaciones hacia fuera: una que apuntara a otra parte del libro
    (un archivo hecho a mano) no se lleva a la copia."""
    hacia_dentro = _RELS.replace(
        b'Target="otro.xlsx" TargetMode="External"', b'Target="../worksheets/sheet1.xml"'
    )
    origen = _libro_con_vinculo(tmp_path / "origen.xlsx", hacia_dentro)
    assert leer_vinculos(origen) is None


def test_vinculos_demasiado_grandes_no_se_leen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    origen = _libro_con_vinculo(tmp_path / "origen.xlsx")
    monkeypatch.setattr(vinculos_externos, "MAX_BYTES_VINCULOS", 100)
    assert leer_vinculos(origen) is None


def test_una_falla_al_restaurar_deja_la_copia_como_la_guardo_openpyxl(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    origen = _libro_con_vinculo(tmp_path / "origen.xlsx")
    vinculos = leer_vinculos(origen)
    load_workbook(origen, keep_links=True).save(tmp_path / "copia.xlsx")
    antes = (tmp_path / "copia.xlsx").read_bytes()

    def falla(*argumentos: object) -> int:
        raise OSError("disco lleno")

    monkeypatch.setattr(vinculos_externos, "_restaurar", falla)
    assert restaurar_vinculos(vinculos, tmp_path / "copia.xlsx") == 0
    assert (tmp_path / "copia.xlsx").read_bytes() == antes
    assert not list(tmp_path.glob("*.vinculos"))

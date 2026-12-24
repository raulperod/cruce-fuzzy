"""Los archivos de «Revisar un archivo»: la copia marcada y las hojas del informe."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.worksheet.datavalidation import DataValidation

from errores import ErrorAplicacion
from servicios.escritura_base import escribir_revision_marcada
from servicios.revision_archivo import (
    ColumnaARevisar,
    Comparacion,
    ResultadoRevision,
    revisar,
    tablas_del_informe,
)
from tests.test_claves_oficiales import BUENA

HOY = dt.date(2026, 12, 23)
CABECERA = ["CURP", "SEXO", "RFC", "NOTA"]
FILAS = [
    [BUENA, "H", "GODE561231GR8", "bien"],
    [BUENA, "MUJER", "GODE561231GR7", "=1+1"],
    ["MAL", "H", None, None],
]
COLUMNAS = [
    ColumnaARevisar("CURP", revision="curp"),
    ColumnaARevisar("RFC", revision="rfc", obligatoria=True),
    ColumnaARevisar("NOTA", obligatoria=True),
]
ROJO, AMARILLO = "F8B4B4", "FFE699"


def resultado(datos: pl.DataFrame) -> ResultadoRevision:
    return revisar(datos, COLUMNAS, Comparacion(curp="CURP", sexo="SEXO"), HOY)


@pytest.fixture
def datos() -> pl.DataFrame:
    return pl.DataFrame(FILAS, schema=dict.fromkeys(CABECERA, pl.String), orient="row")


@pytest.fixture
def libro(tmp_path: Path) -> Path:
    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.title = "Datos"
    hoja.append(CABECERA)
    for fila in FILAS:
        hoja.append(fila)
    hoja["E2"] = "=LEN(A2)"
    hoja["C3"].comment = Comment("de la persona", "Ana")
    hoja.column_dimensions["A"].width = 33
    validacion = DataValidation(type="list", formula1='"H,M"')
    validacion.add("B2:B4")
    hoja.add_data_validation(validacion)
    libro.create_sheet("Problemas")["A1"] = "la mía"
    ruta = tmp_path / "padron.xlsx"
    libro.save(ruta)
    return ruta


def marcar(datos: pl.DataFrame, ruta: Path, destino: Path, **opciones: Any) -> Any:
    revision = resultado(datos)
    parametros = {"max_comentarios": 100, **opciones}
    escribir_revision_marcada(
        ruta,
        "Datos",
        [*CABECERA],
        revision.problemas,
        tablas_del_informe(datos, revision, 1000, en_la_copia=True),
        destino,
        **parametros,
    )
    return load_workbook(destino)


def color(celda: Any) -> str | None:
    return celda.fill.fgColor.rgb[-6:] if celda.fill.fill_type else None


def test_copia_marcada(datos: pl.DataFrame, libro: Path, tmp_path: Path) -> None:
    antes = libro.read_bytes()
    copia = marcar(datos, libro, tmp_path / "copia.xlsx")
    hoja = copia["Datos"]
    # La CURP que no coincide con el sexo marca las dos celdas; el dígito del RFC, en amarillo.
    assert [[color(c) for c in fila] for fila in hoja["A2:D4"]] == [
        [None, None, None, None],
        [ROJO, ROJO, AMARILLO, None],
        [ROJO, None, ROJO, ROJO],
    ]
    assert "18 caracteres" in hoja["A4"].comment.text
    assert hoja["C3"].comment.text == "de la persona"
    # Nada más cambia.
    assert hoja["E2"].value == "=LEN(A2)"
    assert hoja["D3"].value == "=1+1"
    assert hoja.column_dimensions["A"].width == 33
    assert hoja.data_validations.dataValidation[0].sqref.ranges
    assert copia.sheetnames == ["Datos", "Problemas", "Problemas (2)", "Resumen de la revisión"]
    assert copia["Problemas"]["A1"].value == "la mía"
    assert libro.read_bytes() == antes


def test_rojo_si_hay_de_los_dos(tmp_path: Path) -> None:
    datos = pl.DataFrame({"RFC": ["GODE561231GR7", "GODE561231GR7"]})
    revision = revisar(datos, [ColumnaARevisar("RFC", revision="rfc", sin_repetir=True)], None, HOY)
    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    for fila in (["RFC"], *datos.rows()):
        hoja.append(list(fila))
    libro.save(tmp_path / "a.xlsx")
    escribir_revision_marcada(
        tmp_path / "a.xlsx",
        hoja.title,
        ["RFC"],
        revision.problemas,
        tablas_del_informe(datos, revision, 1000, en_la_copia=True),
        tmp_path / "b.xlsx",
        max_comentarios=100,
    )
    celda = load_workbook(tmp_path / "b.xlsx").worksheets[0]["A2"]
    assert color(celda) == ROJO
    assert "no cuadra" in celda.comment.text and "fila 3" in celda.comment.text


def test_con_demasiadas_celdas_solo_color(datos: pl.DataFrame, libro: Path, tmp_path: Path) -> None:
    hoja = marcar(datos, libro, tmp_path / "copia.xlsx", max_comentarios=2)["Datos"]
    assert color(hoja["A4"]) == ROJO
    assert hoja["A4"].comment is None


def test_celda_combinada(datos: pl.DataFrame, libro: Path, tmp_path: Path) -> None:
    """Las de dentro de una combinación no admiten comentario."""
    original = load_workbook(libro)
    original["Datos"].merge_cells("C4:D4")
    original.save(libro)
    hoja = marcar(datos, libro, tmp_path / "copia.xlsx")["Datos"]
    assert color(hoja["C4"]) == ROJO


def test_cabeceras_que_no_corresponden(datos: pl.DataFrame, libro: Path, tmp_path: Path) -> None:
    original = load_workbook(libro)
    original["Datos"]["A1"] = "OTRA"
    original.save(libro)
    with pytest.raises(ErrorAplicacion):
        marcar(datos, libro, tmp_path / "copia.xlsx")
    assert not (tmp_path / "copia.xlsx").exists()


def test_tablas_del_informe(datos: pl.DataFrame) -> None:
    (_, problemas), (_, resumen) = tablas_del_informe(datos, resultado(datos), 1000)
    assert problemas.columns == ["FILA", "COLUMNA", "VALOR", "NIVEL", "MOTIVO", "OTRA_COLUMNA"]
    assert [fila[:4] for fila in problemas.rows()] == [
        (3, "CURP", BUENA, "ERROR"),
        (3, "RFC", "GODE561231GR7", "POR CONFIRMAR"),
        (4, "CURP", "MAL", "ERROR"),
        (4, "RFC", None, "ERROR"),
        (4, "NOTA", None, "ERROR"),
    ]
    assert problemas.get_column("OTRA_COLUMNA").to_list() == ["SEXO", None, None, None, None]
    cifras = dict(resumen.rows())
    assert cifras["Filas revisadas"] == "3"
    assert cifras["Filas con algún problema"] == "2"
    assert (cifras["Errores"], cifras["Por confirmar"]) == ("4", "1")


def test_el_recorte_se_dice(datos: pl.DataFrame) -> None:
    (_, problemas), (_, resumen) = tablas_del_informe(datos, resultado(datos), 2)
    assert problemas.height == 2
    avisos = [valor for _, valor in resumen.rows() if "3 problemas más" in valor]
    assert len(avisos) == 1 and "Sólo la lista" not in avisos[0]
    _, (_, resumen) = tablas_del_informe(datos, resultado(datos), 0, en_la_copia=True)
    assert any("Sólo la lista" in valor for _, valor in resumen.rows())


def test_los_avisos_van_en_el_resumen() -> None:
    datos = pl.DataFrame({"CURP": [BUENA], "SEXO": ["M"]})
    revision = revisar(datos, COLUMNAS[:1], Comparacion(curp="CURP", sexo="SEXO"), HOY)
    _, (_, resumen) = tablas_del_informe(datos, revision, 10)
    assert any("«M»" in valor for _, valor in resumen.rows())

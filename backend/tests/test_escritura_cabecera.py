"""Copias con formato de un libro con un título encima de la tabla.

Cada escritor se prueba dos veces con el mismo libro, con los nombres en la fila 1 y en
la 4: de la tabla para abajo tiene que salir lo mismo, tres filas más abajo, y lo de
encima tal como estaba."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Font, PatternFill, Protection
from openpyxl.worksheet.datavalidation import DataValidation

from errores import ConfiguracionInvalida
from modelos.reglas import OpcionesReglas
from servicios.consolidacion import GrupoSeparado
from servicios.escritura_base import (
    escribir_limpieza,
    escribir_revision_marcada,
    escribir_union_con_formato,
    escribir_version_marcada,
    separar_por_columna,
)
from servicios.escritura_reglas import contar_validaciones_previas, escribir_con_reglas
from servicios.lectura_archivos import leer_excel
from servicios.revision_archivo import ColumnaARevisar, revisar, tablas_del_informe
from tests.test_comentarios_hilo import HILOS, hilos_de, libro_con_hilos
from tests.test_escritura_base import _cambios, _cambios_limpieza, _union

COLUMNAS = ["AREA", "ESTATUS", "RESPONSABLE"]
FILAS = [["NORTE", "Abierto", "ana"], ["SUR", "Cerrado", "eva"], ["NORTE", "Abierto", None]]
ARRIBA = 3


def bajar(texto: str, cuanto: int) -> str:
    """Una referencia o una fórmula con sus filas ``cuanto`` más abajo."""
    return re.sub(
        r"(?<![!$\w])(\$?[A-Z]{1,2})(\d+)\b", lambda m: f"{m[1]}{int(m[2]) + cuanto}", texto
    )


def libro(ruta: Path, arriba: int) -> Path:
    """La tabla con ``arriba`` filas encima: título combinado, un total y una vacía."""
    documento = Workbook()
    hoja = documento.active
    assert hoja is not None
    hoja.title = "Datos"
    for numero, fila in enumerate([COLUMNAS, *FILAS], start=arriba + 1):
        for columna, valor in enumerate(fila, start=1):
            celda = hoja.cell(row=numero, column=columna, value=valor)
            if numero == arriba + 1:
                celda.font = Font(bold=True)
            if numero == arriba + 2:
                celda.fill = PatternFill("solid", fgColor="FFF2CC")
    hoja.cell(row=arriba + 1, column=1).comment = Comment("del encabezado", "Ana")
    hoja.cell(row=arriba + 3, column=1).comment = Comment("del SUR", "Ana")
    hoja.freeze_panes = f"A{arriba + 2}"
    hoja.auto_filter.ref = bajar("A1:C4", arriba)
    lista = DataValidation(type="list", formula1='"Abierto,Cerrado"')
    lista.add(bajar("B2:B4", arriba))
    entera = DataValidation(type="list", formula1='"ana,eva"')
    entera.add(bajar("C1:C100", arriba))
    hoja.add_data_validation(lista)
    hoja.add_data_validation(entera)
    regla = FormulaRule(formula=[bajar('$B2="Cerrado"', arriba)], font=Font(italic=True))
    hoja.conditional_formatting.add(bajar("A2:C4", arriba), regla)
    if arriba:
        hoja["A1"] = "PADRÓN 2026"
        hoja["A1"].font = Font(size=18, bold=True)
        hoja["A1"].comment = Comment("del título", "Ana")
        hoja.merge_cells("A1:C1")
        hoja["A2"] = "Total"
        hoja["B2"] = f"=COUNTA(A{arriba + 2}:A{arriba + 4})"
        hoja["B2"].fill = PatternFill("solid", fgColor="DDEBF7")
        hoja["C2"].protection = Protection(locked=False)
        hoja.row_dimensions[1].height = 41
        opcion = DataValidation(type="list", formula1='"Sí,No"')
        opcion.add("C2")
        hoja.add_data_validation(opcion)
    documento.save(ruta)
    return ruta


def _celda(celda: Any) -> tuple[Any, ...]:
    return (
        celda.value,
        celda.data_type,
        celda.font.b,
        celda.font.sz,
        celda.fill.fgColor.rgb if celda.fill.fill_type else None,
        celda.comment.text if celda.comment else None,
        celda.protection.locked,
    )


def encima(hoja: Any) -> dict[str, Any]:
    """Todo lo que hay por encima de la tabla."""
    return {
        "celdas": [[_celda(c) for c in f] for f in hoja.iter_rows(1, ARRIBA, 1, 3)],
        "combinadas": [str(r) for r in hoja.merged_cells.ranges],
        "alto": hoja.row_dimensions[1].height,
        "listas": [
            str(v.sqref) for v in hoja.data_validations.dataValidation if "Sí" in v.formula1
        ],
    }


def tabla(hoja: Any, arriba: int) -> dict[str, Any]:
    """La tabla y lo que la acompaña, con las filas que tendría si empezara en la 1."""
    formatos = [
        (bajar(str(c.sqref), -arriba), [bajar(f, -arriba) for f in r.formula])
        for c in hoja.conditional_formatting
        for r in c.rules
    ]
    return {
        "celdas": [[_celda(c) for c in f] for f in hoja.iter_rows(min_row=arriba + 1)],
        "listas": sorted(
            (bajar(str(v.sqref), -arriba), bajar(str(v.formula1), -arriba))
            for v in hoja.data_validations.dataValidation
            if "Sí" not in v.formula1
        ),
        "formatos": sorted(formatos),
        "filtro": bajar(hoja.auto_filter.ref, -arriba),
        "paneles": bajar(hoja.freeze_panes, -arriba),
    }


Escritor = Callable[[Path, Path, int], Any]


def _limpiar(origen: Path, destino: Path, fila: int) -> None:
    cambios = _cambios_limpieza((0, "RESPONSABLE", "ana", "Ana"), (1, "ESTATUS", "Cerrado", None))
    escrito = escribir_limpieza(origen, "Datos", COLUMNAS, cambios, destino, fila_cabecera=fila)
    assert (escrito.escritas, escrito.no_coinciden) == (2, 0)


def _marcar_version(origen: Path, destino: Path, fila: int) -> None:
    cambios = _cambios((1, "ESTATUS", "cambiado", "Abierto", "Cerrado"))
    escribir_version_marcada(
        origen, "Datos", COLUMNAS, cambios, [2], 0, destino, 100, fila_cabecera=fila
    )


def _marcar_revision(origen: Path, destino: Path, fila: int) -> None:
    import datetime as dt

    datos = pl.DataFrame(FILAS, schema=dict.fromkeys(COLUMNAS, pl.String), orient="row")
    columnas = [ColumnaARevisar("RESPONSABLE", None, obligatoria=True)]
    revision = revisar(datos, columnas, None, dt.date(2026, 12, 24), fila_cabecera=fila)
    tablas = tablas_del_informe(datos, revision, 1000, en_la_copia=True)
    escribir_revision_marcada(
        origen, "Datos", COLUMNAS, revision.problemas, tablas, destino, 100, fila_cabecera=fila
    )
    problemas = load_workbook(destino)["Problemas"]
    assert [f[0] for f in problemas.iter_rows(min_row=2, values_only=True)] == [fila + 3]


def _opciones(**mas: Any) -> OpcionesReglas:
    reglas = [
        {"clase": "valores", "columna": "ESTATUS", "tipo": "lista", "valores": ["Uno", "Dos"]},
        {
            "clase": "dependencia",
            "columna": "RESPONSABLE",
            "efecto": "obligatoria_si",
            "condiciones": [{"columna": "ESTATUS", "operador": "igual_a", "valor": "Uno"}],
        },
    ]
    return OpcionesReglas.model_validate({"reglas": reglas, **mas})


def _poner_reglas(origen: Path, destino: Path, fila: int) -> None:
    escribir_con_reglas(origen, "Datos", COLUMNAS, 3, _opciones(), destino, fila_cabecera=fila)


def _unir(origen: Path, destino: Path, fila: int) -> None:
    primero = pl.DataFrame(FILAS, schema=dict.fromkeys(COLUMNAS, pl.String), orient="row")
    otro = pl.DataFrame({"AREA": ["OESTE", "ESTE"], "OBS": ["nota", None]})
    escribir_union_con_formato(
        origen, "Datos", COLUMNAS, 3, _union(primero, otro), destino, fila_cabecera=fila
    )


ESCRITORES = [_limpiar, _marcar_version, _marcar_revision, _poner_reglas, _unir]


@pytest.mark.parametrize("escritor", ESCRITORES)
def test_igual_con_titulo_que_sin_el(tmp_path: Path, escritor: Escritor) -> None:
    salidas = []
    for arriba in (0, ARRIBA):
        origen = libro(tmp_path / f"origen{arriba}.xlsx", arriba)
        antes = encima(load_workbook(origen)["Datos"])
        destino = tmp_path / f"copia{arriba}.xlsx"
        escritor(origen, destino, arriba + 1)
        hoja = load_workbook(destino)["Datos"]
        if arriba:
            assert encima(hoja) == antes
        salidas.append(tabla(hoja, arriba))
    assert salidas[0] == salidas[1]


@pytest.mark.parametrize("escritor", ESCRITORES)
def test_con_los_nombres_en_otra_fila_no_se_escribe(tmp_path: Path, escritor: Escritor) -> None:
    origen = libro(tmp_path / "origen.xlsx", ARRIBA)
    destino = tmp_path / "copia.xlsx"
    for fila in (1, 3, 5):
        with pytest.raises(ConfiguracionInvalida):
            escritor(origen, destino, fila)
        assert not destino.exists()


def test_las_reglas_sustituyen_solo_en_los_datos(tmp_path: Path) -> None:
    origen = libro(tmp_path / "origen.xlsx", ARRIBA)
    documento = load_workbook(origen)
    lista = DataValidation(type="list", formula1='"x,y"')
    lista.add("B1:B100")
    documento["Datos"].data_validations.dataValidation = [lista]
    documento.save(origen)
    assert contar_validaciones_previas(origen, "Datos", [2], 7, fila_cabecera=4) == 1
    assert contar_validaciones_previas(origen, "Datos", [1], 7, fila_cabecera=4) == 0
    destino = tmp_path / "copia.xlsx"
    _poner_reglas(origen, destino, 4)
    rangos = [str(v.sqref) for v in load_workbook(destino)["Datos"].data_validations.dataValidation]
    assert sorted(rangos) == ["B1:B4 B8:B100", "B5:B7"]


def test_con_proteccion_lo_de_encima_queda_bloqueado(tmp_path: Path) -> None:
    origen, destino = libro(tmp_path / "origen.xlsx", ARRIBA), tmp_path / "copia.xlsx"
    opciones = _opciones(proteger=True, contrasena="secreta-1", columnas_captura=["AREA"])
    escribir_con_reglas(origen, "Datos", COLUMNAS, 3, opciones, destino, fila_cabecera=4)
    hoja = load_workbook(destino)["Datos"]
    assert all(c.protection.locked for f in hoja.iter_rows(1, 4, 1, 3) for c in f)
    assert not any(c.protection.locked for f in hoja.iter_rows(5, 7, 1, 3) for c in f)


# --- Separar -----------------------------------------------------------------------------


def _separar(origen: Path, carpeta: Path, fila: int, **mas: Any) -> list[Path]:
    carpeta.mkdir()
    grupos = [GrupoSeparado(("NORTE",), (0, 2)), GrupoSeparado(("SUR",), (1,))]
    generados = separar_por_columna(
        origen, "Datos", COLUMNAS, 3, grupos, carpeta, fila_cabecera=fila, **mas
    )
    return [generado.archivo_temporal for generado in generados]


@pytest.mark.parametrize("con_reglas", [False, True])
def test_separar_igual_con_titulo_que_sin_el(tmp_path: Path, con_reglas: bool) -> None:
    mas = {}
    if con_reglas:
        mas = {"reglas": _opciones(proteger=True, contrasena="secreta-1")}
    salidas = []
    for arriba in (0, ARRIBA):
        origen = libro(tmp_path / f"origen{arriba}.xlsx", arriba)
        rutas = _separar(origen, tmp_path / f"salida{arriba}", arriba + 1, **mas)
        hojas = [load_workbook(ruta)["Datos"] for ruta in rutas]
        if arriba:
            antes = encima(load_workbook(origen)["Datos"])
            if con_reglas:  # Protegida: también lo que venía desbloqueado.
                antes["celdas"] = [[(*c[:-1], True) for c in f] for f in antes["celdas"]]
            assert [encima(hoja) for hoja in hojas] == [antes, antes]
            assert leer_excel(rutas[0], "Datos").fila_cabecera == 4
        salidas.append([tabla(hoja, arriba) for hoja in hojas])
    assert salidas[0] == salidas[1]


def test_separar_no_copia_una_combinacion_que_entra_en_los_datos(tmp_path: Path) -> None:
    """Sus filas de datos pueden quedar en otro archivo."""
    origen = libro(tmp_path / "origen.xlsx", ARRIBA)
    documento = load_workbook(origen)
    documento["Datos"].merge_cells("E3:E6")
    documento["Datos"].merge_cells("D2:E2")
    documento.save(origen)
    for ruta in _separar(origen, tmp_path / "salida", 4):
        combinadas = {str(r) for r in load_workbook(ruta)["Datos"].merged_cells.ranges}
        assert combinadas == {"A1:C1", "D2:E2"}


def test_separar_lleva_los_hilos_del_titulo_y_de_su_fila(tmp_path: Path) -> None:
    from tests.test_escritura_base import COLUMNAS_DATOS

    # `libro_con_hilos` es una tabla desde la fila 1: aquí los nombres son su fila 2.
    hilos = [(c, i, p, t) for c, i, p, t in HILOS]
    origen = libro_con_hilos(tmp_path / "origen.xlsx", hilos)
    nombres = [str(c.value or "") for c in load_workbook(origen)["Datos"][2]]
    assert len(nombres) == len(COLUMNAS_DATOS)
    from servicios.lectura_archivos import sanear_cabeceras

    nombres, _ = sanear_cabeceras(nombres)
    salida = tmp_path / "salida"
    salida.mkdir()
    (generado,) = separar_por_columna(
        origen, "Datos", nombres, 2, [GrupoSeparado(("x",), (1,))], salida, fila_cabecera=2
    )
    # El de A1, en su sitio; el de la fila 4, en la 3; el de la 3 no es de este archivo.
    assert set(hilos_de(generado.archivo_temporal)) == {"A1", "C3"}


def test_separar_con_los_nombres_en_otra_fila(tmp_path: Path) -> None:
    origen = libro(tmp_path / "origen.xlsx", ARRIBA)
    with pytest.raises(ConfiguracionInvalida):
        _separar(origen, tmp_path / "salida", 1)
    assert not list((tmp_path / "salida").iterdir())


def test_unir_con_un_titulo_mas_ancho_que_la_tabla(tmp_path: Path) -> None:
    """Las columnas nuevas van pegadas a la tabla, no a la derecha del título."""
    origen = libro(tmp_path / "origen.xlsx", ARRIBA)
    documento = load_workbook(origen)
    documento["Datos"]["H2"] = "Hoja 1 de 3"
    documento["Datos"].merge_cells("A3:J3")
    documento.save(origen)
    _unir(origen, tmp_path / "copia.xlsx", ARRIBA + 1)
    hoja = load_workbook(tmp_path / "copia.xlsx")["Datos"]
    nombres = [celda.value for celda in hoja[ARRIBA + 1]]
    assert None not in nombres[: len(COLUMNAS) + 1]
    assert not any(nombres[len(COLUMNAS) + 2 :])
    assert leer_excel(tmp_path / "copia.xlsx").columnas_renombradas == ()

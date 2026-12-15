"""Pruebas de la escritura del archivo base conservando su formato."""

from __future__ import annotations

import datetime as dt
import time
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.workbook import Workbook

from errores import ConfiguracionInvalida
from servicios import escritura_base
from servicios.consolidacion import (
    Aportacion,
    GrupoSeparado,
    ParejaColumnas,
    agrupar_por_columnas,
    calcular_informe,
    seleccionar,
)
from servicios.escritura_base import (
    _abrir_libro,
    _xml_de_hoja,
    escribir_base_actualizada,
    escribir_union_con_formato,
    escribir_version_marcada,
    nombre_para_zip,
    separar_por_columna,
    verificar_correspondencia,
)

CABECERAS = ["id_key", "nombre", "id_puesta", "fecha"]


def crear_base_con_formato(ruta: Path) -> Path:
    """Un libro con todo lo que no se puede perder al reescribirlo."""
    libro = Workbook()
    hoja = libro.active
    hoja.title = "Folios"

    formato = Font(bold=True, color="FFFFFFFF")
    relleno = PatternFill("solid", fgColor="FF621132")
    for posicion, cabecera in enumerate(CABECERAS, start=1):
        celda = hoja.cell(row=1, column=posicion, value=cabecera)
        celda.font = formato
        celda.fill = relleno
        hoja.column_dimensions[get_column_letter(posicion)].width = 24.5

    for numero, (clave, nombre, fecha) in enumerate(
        [
            ("SO/001", "JUAN PEREZ", dt.datetime(2026, 9, 1)),
            ("SO/002", "ANA LOPEZ", dt.datetime(2026, 9, 2)),
            ("SO/003", "LUIS RUIZ", dt.datetime(2026, 9, 3)),
        ],
        start=2,
    ):
        hoja.cell(row=numero, column=1, value=clave)
        hoja.cell(row=numero, column=2, value=nombre)
        celda = hoja.cell(row=numero, column=4, value=fecha)
        celda.number_format = "yyyy-mm-dd"

    hoja.auto_filter.ref = "A1:D4"
    hoja.freeze_panes = "A2"
    libro.save(ruta)
    return ruta


@pytest.fixture
def base_excel(tmp_path: Path) -> Path:
    return crear_base_con_formato(tmp_path / "base.xlsx")


BASE = pl.DataFrame(
    {
        "id_key": ["SO/001", "SO/002", "SO/003"],
        "nombre": ["JUAN PEREZ", "ANA LOPEZ", "LUIS RUIZ"],
        "id_puesta": [None, None, None],
        "fecha": [dt.datetime(2026, 9, 1), dt.datetime(2026, 9, 2), dt.datetime(2026, 9, 3)],
    },
    schema_overrides={"id_puesta": pl.String},
)


def cambios_de_prueba() -> list:
    devuelto = Aportacion(
        nombre="equipo1.xlsx",
        datos=pl.DataFrame({"CLAVE": ["SO/002"], "PUESTA": ["PUE-2"]}),
        columna_clave="CLAVE",
    )
    informe = calcular_informe(
        BASE, "id_key", [devuelto], [ParejaColumnas(destino="id_puesta", origen="PUESTA")]
    )
    return seleccionar(informe.cambios, set())


def test_conserva_el_formato_al_escribir(base_excel: Path, tmp_path: Path) -> None:
    destino = tmp_path / "actualizado.xlsx"
    escribir_base_actualizada(base_excel, "Folios", CABECERAS, cambios_de_prueba(), destino)

    original = load_workbook(base_excel)["Folios"]
    nuevo = load_workbook(destino)["Folios"]

    cabecera_original = original.cell(row=1, column=1)
    cabecera_nueva = nuevo.cell(row=1, column=1)
    assert cabecera_nueva.font.b == cabecera_original.font.b is True
    assert cabecera_nueva.fill.fgColor.rgb == cabecera_original.fill.fgColor.rgb
    assert nuevo.column_dimensions["A"].width == original.column_dimensions["A"].width
    assert nuevo.auto_filter.ref == original.auto_filter.ref
    assert nuevo.freeze_panes == original.freeze_panes
    assert nuevo.cell(row=2, column=4).number_format == "yyyy-mm-dd"
    assert isinstance(nuevo.cell(row=2, column=4).value, dt.datetime)


def test_actualizar_no_convierte_texto_en_formula(base_excel: Path, tmp_path: Path) -> None:
    """Un valor devuelto que empieza por «=» (o es «#N/A») es un texto: escrito
    tal cual, openpyxl lo convertiría en fórmula viva (o en celda de error)."""
    devuelto = Aportacion(
        nombre="equipo1.xlsx",
        datos=pl.DataFrame({"CLAVE": ["SO/001", "SO/002"], "PUESTA": ["#N/A", "=1+1"]}),
        columna_clave="CLAVE",
    )
    informe = calcular_informe(
        BASE, "id_key", [devuelto], [ParejaColumnas(destino="id_puesta", origen="PUESTA")]
    )
    destino = tmp_path / "actualizado.xlsx"
    escribir_base_actualizada(
        base_excel, "Folios", CABECERAS, seleccionar(informe.cambios, set()), destino
    )

    hoja = load_workbook(destino)["Folios"]
    assert (hoja["C2"].value, hoja["C2"].data_type) == ("#N/A", "s")
    assert (hoja["C3"].value, hoja["C3"].data_type) == ("=1+1", "s")


def test_escribe_solo_la_celda_que_cambia(base_excel: Path, tmp_path: Path) -> None:
    destino = tmp_path / "actualizado.xlsx"
    escribir_base_actualizada(base_excel, "Folios", CABECERAS, cambios_de_prueba(), destino)

    original = load_workbook(base_excel)["Folios"]
    nuevo = load_workbook(destino)["Folios"]

    # La fila 3 de la hoja es la fila 1 de los datos (SO/002).
    assert nuevo.cell(row=3, column=3).value == "PUE-2"
    distintas = [
        (f, c)
        for f in range(1, original.max_row + 1)
        for c in range(1, original.max_column + 1)
        if original.cell(row=f, column=c).value != nuevo.cell(row=f, column=c).value
    ]
    assert distintas == [(3, 3)]


def test_rechaza_si_las_cabeceras_no_coinciden(base_excel: Path, tmp_path: Path) -> None:
    """Escribir por posición con las cabeceras cambiadas metería datos donde no van."""
    with pytest.raises(ConfiguracionInvalida) as error:
        escribir_base_actualizada(
            base_excel,
            "Folios",
            ["id_key", "OTRA_COSA", "id_puesta", "fecha"],
            cambios_de_prueba(),
            tmp_path / "no_deberia_existir.xlsx",
        )
    assert "no coinciden" in error.value.mensaje
    assert not (tmp_path / "no_deberia_existir.xlsx").exists()


def test_rechaza_una_hoja_que_ya_no_esta(base_excel: Path, tmp_path: Path) -> None:
    with pytest.raises(ConfiguracionInvalida):
        escribir_base_actualizada(
            base_excel, "Inventada", CABECERAS, cambios_de_prueba(), tmp_path / "x.xlsx"
        )


def test_rechaza_un_base_que_no_sea_xlsx(tmp_path: Path) -> None:
    ruta = tmp_path / "base.csv"
    ruta.write_text("id_key,nombre\nSO/001,JUAN\n", encoding="utf-8")
    with pytest.raises(ConfiguracionInvalida) as error:
        escribir_base_actualizada(ruta, "Folios", CABECERAS, [], tmp_path / "x.xlsx")
    assert ".xlsx" in error.value.mensaje


def test_verificar_correspondencia_acepta_la_hoja_correcta(base_excel: Path) -> None:
    hoja = load_workbook(base_excel)["Folios"]
    assert verificar_correspondencia(hoja, CABECERAS) == CABECERAS


def test_sin_cambios_produce_una_copia_identica(base_excel: Path, tmp_path: Path) -> None:
    destino = tmp_path / "copia.xlsx"
    escribir_base_actualizada(base_excel, "Folios", CABECERAS, [], destino)

    original = load_workbook(base_excel)["Folios"]
    copia = load_workbook(destino)["Folios"]
    assert [[c.value for c in f] for f in original.iter_rows()] == [
        [c.value for c in f] for f in copia.iter_rows()
    ]


# --- Separar por columna -----------------------------------------------------


def test_separar_conserva_el_tema_y_la_paleta_del_original(
    base_excel: Path, tmp_path: Path
) -> None:
    """Los «colores del tema» de Excel se guardan como «énfasis 1, 60 % más claro»,
    no como un color: cada archivo separado es un libro nuevo y, con el tema de
    openpyxl en vez del del original, la misma celda salía de otro color. Lo mismo
    con una paleta de colores indexados cambiada (libros antiguos)."""
    import re
    import zipfile

    libro = load_workbook(base_excel)
    paleta = ["00000000", "00FFFFFF", "00123456"] + ["00ABCDEF"] * 61
    libro._colors = paleta  # type: ignore[attr-defined]
    libro.save(base_excel)
    with zipfile.ZipFile(base_excel) as z:
        partes = {n: z.read(n) for n in z.namelist()}
    tema = re.sub(
        rb"(<a:accent1>\s*<a:srgbClr val=\")[0-9A-F]{6}",
        rb"\g<1>156082",
        partes["xl/theme/theme1.xml"],
    )
    assert tema != partes["xl/theme/theme1.xml"]
    partes["xl/theme/theme1.xml"] = tema
    with zipfile.ZipFile(base_excel, "w", zipfile.ZIP_DEFLATED) as z:
        for nombre, datos in partes.items():
            z.writestr(nombre, datos)

    grupos = [
        GrupoSeparado(ruta=("PAR",), filas=(0, 2)),
        GrupoSeparado(ruta=("IMPAR",), filas=(1,)),
    ]
    directorio = tmp_path / "salida"
    directorio.mkdir()
    for resultado in separar_por_columna(base_excel, "Folios", CABECERAS, 3, grupos, directorio):
        with zipfile.ZipFile(resultado.archivo_temporal) as z:
            assert z.read("xl/theme/theme1.xml") == tema
        assert load_workbook(resultado.archivo_temporal)._colors == paleta  # type: ignore[attr-defined]


def test_separa_en_un_archivo_por_grupo_conservando_el_formato(
    base_excel: Path, tmp_path: Path
) -> None:
    # Las filas 0 (SO/001) y 2 (SO/003) van juntas; la 1 (SO/002) sola.
    grupos = [
        GrupoSeparado(ruta=("PAR",), filas=(0, 2)),
        GrupoSeparado(ruta=("IMPAR",), filas=(1,)),
    ]
    directorio = tmp_path / "salida"
    directorio.mkdir()
    resultados = separar_por_columna(base_excel, "Folios", CABECERAS, 3, grupos, directorio)

    assert [(r.ruta, r.filas) for r in resultados] == [(("PAR",), 2), (("IMPAR",), 1)]

    original = load_workbook(base_excel)["Folios"]
    archivo_par = load_workbook(resultados[0].archivo_temporal)["Folios"]
    assert archivo_par.max_row == 3  # cabecera + 2 filas
    assert [archivo_par.cell(row=r, column=1).value for r in (1, 2, 3)] == [
        "id_key",
        "SO/001",
        "SO/003",
    ]
    # El formato de cabecera y el ancho de columna se conservan en cada trozo.
    assert archivo_par.cell(row=1, column=1).font.b is True
    assert (
        archivo_par.cell(row=1, column=1).fill.fgColor.rgb
        == original.cell(row=1, column=1).fill.fgColor.rgb
    )
    assert archivo_par.column_dimensions["A"].width == original.column_dimensions["A"].width

    archivo_impar = load_workbook(resultados[1].archivo_temporal)["Folios"]
    assert archivo_impar.max_row == 2  # cabecera + 1 fila
    assert archivo_impar.cell(row=2, column=1).value == "SO/002"

    # El autofiltro se recalcula sobre las filas de cada trozo, no se deja el
    # rango original (que ya no correspondería a nada).
    assert archivo_par.auto_filter.ref == "A1:D3"
    assert archivo_impar.auto_filter.ref == "A1:D2"
    assert archivo_par.freeze_panes == original.freeze_panes == "A2"


def test_separa_por_dos_columnas_conserva_la_ruta_completa(
    base_excel: Path, tmp_path: Path
) -> None:
    """La escritura no sabe de carpetas: sólo lleva la ruta de cada grupo tal
    cual, para que quien la use decida cómo organizarla."""
    grupos = [
        GrupoSeparado(ruta=("Norte", "Activo"), filas=(0,)),
        GrupoSeparado(ruta=("Sur", "Activo"), filas=(1, 2)),
    ]
    directorio = tmp_path / "salida"
    directorio.mkdir()
    resultados = separar_por_columna(base_excel, "Folios", CABECERAS, 3, grupos, directorio)

    assert [r.ruta for r in resultados] == [("Norte", "Activo"), ("Sur", "Activo")]
    assert [r.filas for r in resultados] == [1, 2]


def test_separar_no_convierte_texto_en_formula(base_excel: Path, tmp_path: Path) -> None:
    """Un texto que empieza por «=» sigue siendo texto en cada archivo; una
    fórmula de verdad sigue siendo fórmula."""
    libro = load_workbook(base_excel)
    hoja = libro["Folios"]
    hoja["B2"] = "=1+1"
    hoja["B2"].data_type = "s"
    hoja["C2"] = "=LEN(A2)"
    libro.save(base_excel)

    directorio = tmp_path / "salida"
    directorio.mkdir()
    (resultado,) = separar_por_columna(
        base_excel, "Folios", CABECERAS, 3, [GrupoSeparado(ruta=("TODO",), filas=(0,))], directorio
    )

    salida = load_workbook(resultado.archivo_temporal).active
    assert salida is not None
    assert (salida["B2"].value, salida["B2"].data_type) == ("=1+1", "s")
    assert (salida["C2"].value, salida["C2"].data_type) == ("=LEN(A2)", "f")


def test_separar_conserva_las_notas(base_excel: Path, tmp_path: Path) -> None:
    """Las de la cabecera (instrucciones para quien rellena) van a todos los
    archivos; las de una celda de datos, con su fila a donde quede."""
    from openpyxl.comments import Comment

    libro = load_workbook(base_excel)
    hoja = libro["Folios"]
    hoja["A1"].comment = Comment("Escriba el folio completo", "Coordinación")
    hoja["B3"].comment = Comment("Revisar el nombre", "Jurídico")
    libro.save(base_excel)

    grupos = [
        GrupoSeparado(ruta=("PAR",), filas=(0, 2)),
        GrupoSeparado(ruta=("IMPAR",), filas=(1,)),
    ]
    directorio = tmp_path / "salida"
    directorio.mkdir()
    resultados = separar_por_columna(base_excel, "Folios", CABECERAS, 3, grupos, directorio)

    def notas(ruta: Path) -> dict[str, tuple[str, str]]:
        hoja = load_workbook(ruta).active
        assert hoja is not None
        return {
            celda.coordinate: (celda.comment.text, celda.comment.author)
            for fila in hoja.iter_rows()
            for celda in fila
            if celda.comment is not None
        }

    cabecera = ("Escriba el folio completo", "Coordinación")
    assert notas(resultados[0].archivo_temporal) == {"A1": cabecera}
    # La fila 3 del original (índice 1) es la primera de datos del segundo.
    assert notas(resultados[1].archivo_temporal) == {
        "A1": cabecera,
        "B2": ("Revisar el nombre", "Jurídico"),
    }


def test_separar_informa_el_progreso_por_grupo(base_excel: Path, tmp_path: Path) -> None:
    grupos = [
        GrupoSeparado(ruta=("PAR",), filas=(0, 2)),
        GrupoSeparado(ruta=("IMPAR",), filas=(1,)),
    ]
    directorio = tmp_path / "salida"
    directorio.mkdir()
    avisos: list[tuple[str, int, int]] = []
    separar_por_columna(
        base_excel,
        "Folios",
        CABECERAS,
        3,
        grupos,
        directorio,
        informar_progreso=lambda fase, hechas, total: avisos.append((fase, hechas, total)),
    )

    assert avisos == [("generando", 1, 2), ("generando", 2, 2)]


def test_separar_muchos_grupos_y_filas_no_se_cuelga(tmp_path: Path) -> None:
    """Reproduce el caso real que colgaba la primera versión de esta función:
    unos pocos miles de filas repartidas en varias decenas de valores
    distintos. Esa versión abría el libro y borraba fila a fila una vez por
    grupo (O(grupos × filas²)); con este tamaño tardaba minutos."""
    filas = 3000
    num_grupos = 77

    libro = Workbook()
    hoja = libro.active
    hoja.title = "Datos"
    hoja.append(["FOLIO", "GRUPO"])
    folios = [f"EXP-{indice:05d}" for indice in range(filas)]
    valores_grupo = [f"G{indice % num_grupos:02d}" for indice in range(filas)]
    for folio, valor in zip(folios, valores_grupo, strict=True):
        hoja.append([folio, valor])
    ruta = tmp_path / "grande.xlsx"
    libro.save(ruta)

    base = pl.DataFrame({"FOLIO": folios, "GRUPO": valores_grupo})
    grupos = agrupar_por_columnas(base, ["GRUPO"])
    assert len(grupos) == num_grupos

    directorio = tmp_path / "salida"
    directorio.mkdir()
    inicio = time.perf_counter()
    resultados = separar_por_columna(ruta, "Datos", ["FOLIO", "GRUPO"], filas, grupos, directorio)
    duracion = time.perf_counter() - inicio

    assert len(resultados) == num_grupos
    assert sum(r.filas for r in resultados) == filas
    assert duracion < 10, f"separar_por_columna tardó {duracion:.1f}s: ¿se volvió a colgar?"


def test_separar_rechaza_un_base_que_no_sea_xlsx(tmp_path: Path) -> None:
    ruta = tmp_path / "base.csv"
    ruta.write_text("id_key,nombre\nSO/001,JUAN\n", encoding="utf-8")
    with pytest.raises(ConfiguracionInvalida) as error:
        separar_por_columna(ruta, "Folios", CABECERAS, 1, [GrupoSeparado(("X",), (0,))], tmp_path)
    assert ".xlsx" in error.value.mensaje


def test_separar_rechaza_cabeceras_descuadradas(base_excel: Path, tmp_path: Path) -> None:
    with pytest.raises(ConfiguracionInvalida) as error:
        separar_por_columna(
            base_excel,
            "Folios",
            ["id_key", "OTRA_COSA", "id_puesta", "fecha"],
            3,
            [GrupoSeparado(("X",), (0, 1, 2))],
            tmp_path,
        )
    assert "no coinciden" in error.value.mensaje


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("Jurídico/Contencioso", "Jurídico-Contencioso"),
        ("Jurídico\\Contencioso", "Jurídico-Contencioso"),
        ('A<B>C:D"E|F?G*H', "A-B-C-D-E-F-G-H"),
        ("  Norte   y   Sur  ", "Norte y Sur"),
        ("Termina en punto.", "Termina en punto"),
        ("CON", "_CON"),
        ("", "archivo"),
        ("x" * 50, "x" * 30),
    ],
)
def test_nombre_para_zip_es_valido_en_windows(valor: str, esperado: str) -> None:
    assert nombre_para_zip(valor, 30) == esperado


# --- Validaciones y formato condicional al separar ---------------------------


def libro_con_validaciones(ruta: Path) -> Path:
    """Tres filas (NORTE, SUR, NORTE) con una lista desplegable escrita a mano,
    otra que toma sus opciones de otra hoja y un formato condicional."""
    from openpyxl.formatting.rule import CellIsRule
    from openpyxl.worksheet.datavalidation import DataValidation

    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.title = "Datos"
    hoja.append(["AREA", "ESTATUS", "RESPONSABLE"])
    for area in ["NORTE", "SUR", "NORTE"]:
        hoja.append([area, "En trámite", ""])
    catalogo = libro.create_sheet("Catálogos")
    for nombre in ["Ana", "Luis", "Marta"]:
        catalogo.append([nombre])

    estatus = DataValidation(type="list", formula1='"En trámite,Concluido"', allow_blank=True)
    hoja.add_data_validation(estatus)
    estatus.add("B2:B1000")
    responsable = DataValidation(type="list", formula1="='Catálogos'!$A$1:$A$3")
    hoja.add_data_validation(responsable)
    responsable.add("C2:C4")
    indirecta = DataValidation(type="list", formula1='=INDIRECT("X")')
    hoja.add_data_validation(indirecta)
    indirecta.add("A2:A4")
    hoja.conditional_formatting.add(
        "B2:B1000",
        CellIsRule(
            operator="equal", formula=['"Concluido"'], fill=PatternFill("solid", bgColor="FFC7CE")
        ),
    )
    libro.save(ruta)
    return ruta


def test_separar_conserva_las_listas_desplegables_y_el_formato_condicional(
    tmp_path: Path,
) -> None:
    origen = libro_con_validaciones(tmp_path / "origen.xlsx")
    grupos = [
        GrupoSeparado(ruta=("NORTE",), filas=[0, 2]),
        GrupoSeparado(ruta=("SUR",), filas=[1]),
    ]
    generados = separar_por_columna(
        origen, "Datos", ["AREA", "ESTATUS", "RESPONSABLE"], 3, grupos, tmp_path
    )
    libro = load_workbook(generados[0].archivo_temporal)
    hoja = libro["Datos"]
    por_formula = {v.formula1: str(v.sqref) for v in hoja.data_validations.dataValidation}

    # La lista escrita a mano cubre las dos filas del grupo y el margen que el
    # original dejaba debajo, desplazado porque hay una fila menos.
    assert por_formula['"En trámite,Concluido"'] == "B2:B999"
    # La que tomaba sus opciones de otra hoja las toma de la hoja oculta.
    assert por_formula["=Listas!$A$1:$A$3"] == "C2:C3"
    listas = libro["Listas"]
    assert listas.sheet_state == "hidden"
    assert [listas.cell(row=f, column=1).value for f in (1, 2, 3)] == ["Ana", "Luis", "Marta"]
    # Una fórmula que no se puede resolver no se copia rota.
    assert len(por_formula) == 2

    formatos = list(hoja.conditional_formatting)
    assert [str(f.sqref) for f in formatos] == ["B2:B999"]
    assert formatos[0].rules[0].dxf.fill.bgColor.rgb == "00FFC7CE"

    # El grupo de una sola fila tiene la suya en la fila 2.
    sur = load_workbook(generados[1].archivo_temporal)["Datos"]
    assert {str(v.sqref) for v in sur.data_validations.dataValidation} == {"B2:B998", "C2"}


def test_separar_no_convierte_en_error_una_opcion_de_lista(tmp_path: Path) -> None:
    """Una opción de la lista que es el texto «#N/A» (o «#REF!») sigue siendo texto
    en la hoja oculta «Listas»: openpyxl la guardaría como error."""
    origen = libro_con_validaciones(tmp_path / "origen.xlsx")
    libro = load_workbook(origen)
    catalogo = libro["Catálogos"]
    for fila, texto in ((1, "#N/A"), (2, "#REF!")):
        catalogo.cell(row=fila, column=1).value = texto
        catalogo.cell(row=fila, column=1).data_type = "s"
    libro.save(origen)
    grupos = [GrupoSeparado(ruta=("NORTE",), filas=[0, 2])]
    generados = separar_por_columna(
        origen, "Datos", ["AREA", "ESTATUS", "RESPONSABLE"], 3, grupos, tmp_path
    )
    listas = load_workbook(generados[0].archivo_temporal)["Listas"]
    assert [
        (listas.cell(row=f, column=1).value, listas.cell(row=f, column=1).data_type) for f in (1, 2)
    ] == [("#N/A", "s"), ("#REF!", "s")]


def test_una_validacion_de_una_sola_fila_solo_va_al_grupo_que_la_tiene(
    tmp_path: Path,
) -> None:
    from openpyxl.worksheet.datavalidation import DataValidation

    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.title = "Datos"
    hoja.append(["AREA", "ESTATUS"])
    for area in ["NORTE", "SUR", "NORTE"]:
        hoja.append([area, ""])
    validacion = DataValidation(type="whole", operator="between", formula1="1", formula2="9")
    hoja.add_data_validation(validacion)
    validacion.add("B4")
    libro.save(tmp_path / "origen.xlsx")

    grupos = [
        GrupoSeparado(ruta=("NORTE",), filas=[0, 2]),
        GrupoSeparado(ruta=("SUR",), filas=[1]),
    ]
    generados = separar_por_columna(
        tmp_path / "origen.xlsx", "Datos", ["AREA", "ESTATUS"], 3, grupos, tmp_path
    )
    norte = load_workbook(generados[0].archivo_temporal)["Datos"]
    sur = load_workbook(generados[1].archivo_temporal)["Datos"]
    # B4 era la tercera fila de datos: en NORTE es la segunda, o sea B3.
    assert [str(v.sqref) for v in norte.data_validations.dataValidation] == ["B3"]
    assert sur.data_validations.dataValidation == []


# --- Lo que Excel guarda en la extensión «x14» -------------------------------

# Así guarda Excel una lista desplegable que toma sus opciones de otra hoja y
# un formato condicional que compara con otra hoja: en la extensión «x14», que
# openpyxl descarta al abrir. Un libro hecho con openpyxl no tiene esto, por
# eso se inyecta en el XML tal y como lo escribe Excel.
_EXTENSION_X14 = (
    '<extLst><ext uri="{CCE6A557-97BC-4b89-ADB6-D9C93CAAB3DF}" '
    'xmlns:x14="http://schemas.microsoft.com/office/spreadsheetml/2009/9/main">'
    '<x14:dataValidations count="1" xmlns:xm="http://schemas.microsoft.com/office/excel/2006/main">'
    '<x14:dataValidation type="list" allowBlank="1" showErrorMessage="1">'
    "<x14:formula1><xm:f>Catalogos!$A$1:$A$3</xm:f></x14:formula1>"
    "<xm:sqref>C2:C100</xm:sqref></x14:dataValidation></x14:dataValidations></ext>"
    '<ext uri="{78C0D931-6437-407d-A8EE-F0AAD7539E65}" '
    'xmlns:x14="http://schemas.microsoft.com/office/spreadsheetml/2009/9/main">'
    "<x14:conditionalFormattings>"
    '<x14:conditionalFormatting xmlns:xm="http://schemas.microsoft.com/office/excel/2006/main">'
    '<x14:cfRule type="expression" priority="1" id="{00000000-0000-0000-0000-000000000001}">'
    "<xm:f>C2=Catalogos!$A$1</xm:f>"
    '<x14:dxf><fill><patternFill><bgColor rgb="FFFFC7CE"/></patternFill></fill></x14:dxf>'
    "</x14:cfRule><xm:sqref>C2:C100</xm:sqref></x14:conditionalFormatting>"
    "</x14:conditionalFormattings></ext></extLst>"
)


def libro_como_excel(ruta: Path) -> Path:
    import zipfile

    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.title = "Datos"
    hoja.append(["AREA", "ESTATUS", "RESPONSABLE"])
    for area in ["NORTE", "SUR", "NORTE"]:
        hoja.append([area, "En trámite", ""])
    catalogo = libro.create_sheet("Catalogos")
    for nombre in ["Ana", "Luis", "Marta"]:
        catalogo.append([nombre])
    provisional = ruta.with_suffix(".tmp.xlsx")
    libro.save(provisional)

    with zipfile.ZipFile(provisional) as origen, zipfile.ZipFile(ruta, "w") as destino:
        for entrada in origen.infolist():
            contenido = origen.read(entrada.filename)
            if entrada.filename == "xl/worksheets/sheet1.xml":
                contenido = contenido.replace(
                    b"</worksheet>", _EXTENSION_X14.encode() + b"</worksheet>"
                )
            destino.writestr(entrada, contenido)
    provisional.unlink()
    return ruta


def test_separar_recupera_las_listas_de_otra_hoja_que_guarda_excel(tmp_path: Path) -> None:
    """La falla real: al separar un libro hecho en Excel se perdían las listas
    desplegables con las opciones en otra hoja, porque openpyxl no las lee."""
    origen = libro_como_excel(tmp_path / "origen.xlsx")
    grupos = [
        GrupoSeparado(ruta=("NORTE",), filas=(0, 2)),
        GrupoSeparado(ruta=("SUR",), filas=(1,)),
    ]
    generados = separar_por_columna(
        origen, "Datos", ["AREA", "ESTATUS", "RESPONSABLE"], 3, grupos, tmp_path
    )
    libro = load_workbook(generados[0].archivo_temporal)
    hoja = libro["Datos"]
    assert [(v.formula1, str(v.sqref)) for v in hoja.data_validations.dataValidation] == [
        ("=Listas!$A$1:$A$3", "C2:C99")
    ]
    assert [libro["Listas"].cell(row=f, column=1).value for f in (1, 2, 3)] == [
        "Ana",
        "Luis",
        "Marta",
    ]
    # El formato que compara con otra hoja quedaría roto sin ella: no se copia.
    assert list(hoja.conditional_formatting) == []


def test_actualizar_el_base_conserva_lo_que_guarda_excel_en_la_extension(
    tmp_path: Path,
) -> None:
    """Consolidar abre y guarda el libro entero con openpyxl: sin recuperar la
    extensión, el archivo actualizado perdía esas listas y ese formato."""
    origen = libro_como_excel(tmp_path / "origen.xlsx")
    destino = escribir_base_actualizada(
        origen, "Datos", ["AREA", "ESTATUS", "RESPONSABLE"], [], tmp_path / "actualizado.xlsx"
    )
    hoja = load_workbook(destino)["Datos"]
    assert [(v.formula1, str(v.sqref)) for v in hoja.data_validations.dataValidation] == [
        ("Catalogos!$A$1:$A$3", "C2:C100")
    ]
    formatos = list(hoja.conditional_formatting)
    assert [str(f.sqref) for f in formatos] == ["C2:C100"]
    regla = formatos[0].rules[0]
    assert regla.formula == ["C2=Catalogos!$A$1"]
    assert regla.dxf.fill.bgColor.rgb == "FFFFC7CE"


_NS_HOJA = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


def _con_hoja(origen: Path, ruta: Path, contenido: bytes) -> Path:
    """Una copia de ``origen`` cuya primera hoja es ``contenido`` tal cual."""
    import zipfile

    with zipfile.ZipFile(origen) as entrada, zipfile.ZipFile(ruta, "w") as salida:
        for parte in entrada.infolist():
            datos = entrada.read(parte.filename)
            if parte.filename == "xl/worksheets/sheet1.xml":
                datos = contenido
            salida.writestr(parte, datos)
    return ruta


def _entera_sin_filas(ruta: Path) -> bytes:
    """Lo que daba antes `_xml_de_hoja` (el árbol entero), sin las filas."""
    import zipfile
    from xml.etree import ElementTree

    with zipfile.ZipFile(ruta) as paquete:
        raiz = ElementTree.fromstring(paquete.read("xl/worksheets/sheet1.xml"))
    for datos in raiz.iter(f"{{{_NS_HOJA}}}sheetData"):
        datos.clear()
    return ElementTree.tostring(raiz)


_HOJA_CON_PREFIJO = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    b'<x:worksheet xmlns:x="' + _NS_HOJA.encode() + b'"><x:sheetPr/>'
    b'<x:sheetData><x:row r="1"><x:c r="A1" t="inlineStr"><x:is><x:t>AREA</x:t></x:is>'
    b"</x:c></x:row></x:sheetData  >"
    b'<x:dataValidations count="1"><x:dataValidation type="list" sqref="C2:C9">'
    b'<x:formula1>"a,b"</x:formula1></x:dataValidation></x:dataValidations></x:worksheet>'
)
# Un comentario con la etiqueta delante: el recorte no se puede analizar y se lee
# por partes.
_HOJA_CON_COMENTARIO = _HOJA_CON_PREFIJO.replace(
    b"<x:sheetPr/>", b"<!-- <sheetData> --><x:sheetPr/>"
)
_HOJA_VACIA = (
    b'<worksheet xmlns="' + _NS_HOJA.encode() + b'"><sheetData/>'
    b'<dataValidations count="1"><dataValidation type="whole" sqref="A2:A9">'
    b"<formula1>1</formula1></dataValidation></dataValidations></worksheet>"
)


@pytest.mark.parametrize("trozo", [7, 1 << 20])
@pytest.mark.parametrize("caso", ["excel", "prefijo", "comentario", "vacia"])
def test_xml_de_hoja_no_carga_las_celdas_y_da_lo_mismo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caso: str, trozo: int
) -> None:
    """El árbol de la hoja entera, con 2 millones de celdas, ocupaba 1,9 GB además del
    libro de openpyxl. Ahora no trae las filas y lo demás queda igual, también con la
    etiqueta partida entre dos trozos (trozos de 7 bytes)."""
    monkeypatch.setattr(escritura_base, "_TROZO_HOJA", trozo)
    ruta = libro_como_excel(tmp_path / "excel.xlsx")
    contenidos = {
        "prefijo": _HOJA_CON_PREFIJO,
        "comentario": _HOJA_CON_COMENTARIO,
        "vacia": _HOJA_VACIA,
    }
    if caso in contenidos:
        ruta = _con_hoja(ruta, tmp_path / f"{caso}.xlsx", contenidos[caso])
    from xml.etree import ElementTree

    xml = _xml_de_hoja(ruta, "Datos")
    assert xml is not None
    datos = list(xml.iter(f"{{{_NS_HOJA}}}sheetData"))
    assert len(datos) == 1
    assert list(datos[0]) == []
    assert ElementTree.tostring(xml) == _entera_sin_filas(ruta)


def test_xml_de_hoja_sin_cierre_de_las_celdas_se_lee_por_partes(tmp_path: Path) -> None:
    roto = _HOJA_CON_PREFIJO.replace(b"</x:sheetData  >", b"")
    ruta = _con_hoja(libro_como_excel(tmp_path / "excel.xlsx"), tmp_path / "roto.xlsx", roto)
    # Sin el cierre el XML no es válido: no hay árbol, como antes.
    assert _xml_de_hoja(ruta, "Datos") is None


# --- Versión nueva marcada («Comparar dos versiones») ---------------------------

COLUMNAS_DATOS = ["AREA", "ESTATUS", "RESPONSABLE"]


def _cambios(*filas: tuple[int, str, str, str, str]) -> pl.DataFrame:
    """(fila_nueva, columna, tipo, antes, despues)"""
    return pl.DataFrame(
        {
            "clave": [str(f[0]) for f in filas],
            "fila_original": [f[0] for f in filas],
            "fila_nueva": [f[0] for f in filas],
            "columna": [f[1] for f in filas],
            "tipo": [f[2] for f in filas],
            "antes": [f[3] for f in filas],
            "despues": [f[4] for f in filas],
        },
        schema={
            "clave": pl.String,
            "fila_original": pl.Int64,
            "fila_nueva": pl.Int64,
            "columna": pl.String,
            "tipo": pl.String,
            "antes": pl.String,
            "despues": pl.String,
        },
    )


def _relleno(celda: object) -> str | None:
    relleno = celda.fill  # type: ignore[attr-defined]
    return str(relleno.fgColor.rgb)[-6:] if relleno.fill_type == "solid" else None


def test_marcado_celda_y_comentario(tmp_path: Path) -> None:
    origen = libro_como_excel(tmp_path / "nueva.xlsx")
    destino = escribir_version_marcada(
        origen,
        "Datos",
        COLUMNAS_DATOS,
        _cambios(
            (1, "ESTATUS", "modificado", "Pendiente", "En trámite"),
            (0, "RESPONSABLE", "relleno", "", "x"),
            (2, "AREA", "borrado", "OESTE", ""),
        ),
        [],
        0,
        tmp_path / "marcado.xlsx",
        max_comentarios=100,
    )
    hoja = load_workbook(destino)["Datos"]
    assert _relleno(hoja["B3"]) == "FFF2CC"
    assert hoja["B3"].comment.text == "Antes: Pendiente"
    assert hoja["B3"].value == "En trámite"
    assert hoja["C2"].comment.text == "Antes: (vacía)"
    assert hoja["A4"].comment.text == "Antes: OESTE (ahora vacía)"
    assert _relleno(hoja["A2"]) is None
    assert hoja["A2"].comment is None


def test_marcado_fila_anadida(tmp_path: Path) -> None:
    origen = libro_como_excel(tmp_path / "nueva.xlsx")
    destino = escribir_version_marcada(
        origen, "Datos", COLUMNAS_DATOS, _cambios(), [1], 0, tmp_path / "m.xlsx", 100
    )
    hoja = load_workbook(destino)["Datos"]
    assert [_relleno(hoja.cell(row=3, column=c)) for c in (1, 2, 3)] == ["E2F0D9"] * 3
    assert _relleno(hoja["A2"]) is None


def test_marcado_leyenda(tmp_path: Path) -> None:
    origen = libro_como_excel(tmp_path / "nueva.xlsx")
    destino = escribir_version_marcada(
        origen, "Datos", COLUMNAS_DATOS, _cambios(), [], 4, tmp_path / "m.xlsx", 100
    )
    libro = load_workbook(destino)
    assert libro.sheetnames[-1] == "Leyenda"
    textos = " ".join(
        str(c.value) for fila in libro["Leyenda"].iter_rows() for c in fila if c.value
    )
    assert "4 filas de la versión original" in textos


def test_marcado_tope_comentarios(tmp_path: Path) -> None:
    origen = libro_como_excel(tmp_path / "nueva.xlsx")
    destino = escribir_version_marcada(
        origen,
        "Datos",
        COLUMNAS_DATOS,
        _cambios((0, "AREA", "modificado", "a", "b"), (1, "AREA", "modificado", "c", "d")),
        [],
        0,
        tmp_path / "m.xlsx",
        max_comentarios=1,
    )
    libro = load_workbook(destino)
    assert libro["Datos"]["A2"].comment is None
    assert _relleno(libro["Datos"]["A2"]) == "FFF2CC"
    textos = " ".join(
        str(c.value) for fila in libro["Leyenda"].iter_rows() for c in fila if c.value
    )
    assert "comentarios" in textos


def test_marcado_conserva_formato_y_listas(tmp_path: Path) -> None:
    origen = libro_como_excel(tmp_path / "nueva.xlsx")
    antes = origen.read_bytes()
    destino = escribir_version_marcada(
        origen,
        "Datos",
        COLUMNAS_DATOS,
        _cambios((0, "AREA", "modificado", "a", "b")),
        [],
        0,
        tmp_path / "m.xlsx",
        100,
    )
    hoja = load_workbook(destino)["Datos"]
    assert [(v.formula1, str(v.sqref)) for v in hoja.data_validations.dataValidation] == [
        ("Catalogos!$A$1:$A$3", "C2:C100")
    ]
    assert [str(f.sqref) for f in hoja.conditional_formatting] == ["C2:C100"]
    assert origen.read_bytes() == antes


def test_marcado_rechaza_cabeceras_distintas(tmp_path: Path) -> None:
    origen = libro_como_excel(tmp_path / "nueva.xlsx")
    destino = tmp_path / "m.xlsx"
    with pytest.raises(ConfiguracionInvalida, match="la versión nueva"):
        escribir_version_marcada(
            origen, "Datos", ["AREA", "OTRA", "RESPONSABLE"], _cambios(), [], 0, destino, 100
        )
    assert not destino.exists()


def test_marcado_rechaza_csv(tmp_path: Path) -> None:
    origen = tmp_path / "nueva.csv"
    origen.write_text("AREA\nNORTE\n", encoding="utf-8")
    with pytest.raises(ConfiguracionInvalida, match="no es un libro de Excel"):
        escribir_version_marcada(
            origen, "Datos", ["AREA"], _cambios(), [], 0, tmp_path / "m.xlsx", 100
        )


def test_marcado_informa_del_progreso(tmp_path: Path) -> None:
    origen = libro_como_excel(tmp_path / "nueva.xlsx")
    fases: list[str] = []
    escribir_version_marcada(
        origen,
        "Datos",
        COLUMNAS_DATOS,
        _cambios(),
        [],
        0,
        tmp_path / "m.xlsx",
        100,
        progreso=lambda fase, hechas, total: fases.append(fase),
    )
    assert fases == ["abriendo", "marcando", "guardando"]


# --- Unir varios archivos con el formato del primero ------------------------------


def _union(*marcos: pl.DataFrame, nombres: list[str] | None = None) -> Any:
    from servicios.union import planificar, tipos_utiles, unir

    nombres = nombres or [f"parte{i + 1}.xlsx" for i in range(len(marcos))]
    plan = planificar(
        [(n, m.columns, tipos_utiles(m)) for n, m in zip(nombres, marcos, strict=True)]
    )
    return unir(list(marcos), nombres, plan)


PRIMERO = pl.DataFrame(
    {"AREA": ["NORTE", "SUR", "NORTE"], "ESTATUS": ["En trámite"] * 3, "RESPONSABLE": [""] * 3}
)


def libro_con_estilo(ruta: Path) -> Path:
    """Como el de Excel pero con cabecera en negrita y blanca sobre azul, y la
    primera fila de datos con relleno y formato de número propios."""
    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.title = "Datos"
    hoja.append(["AREA", "ESTATUS", "RESPONSABLE"])
    for area in ["NORTE", "SUR", "NORTE"]:
        hoja.append([area, "En trámite", ""])
    for celda in hoja[1]:
        celda.font = Font(bold=True, color="FFFFFF")
        celda.fill = PatternFill("solid", fgColor="1F4E79")
    for celda in hoja[2]:
        celda.fill = PatternFill("solid", fgColor="FFF2CC")
        celda.font = Font(italic=True)
    libro.save(ruta)
    return ruta


def test_union_formato_filas_nuevas(tmp_path: Path) -> None:
    origen = libro_con_estilo(tmp_path / "primero.xlsx")
    resultado = _union(
        PRIMERO, pl.DataFrame({"AREA": ["OESTE"], "ESTATUS": ["Listo"], "RESPONSABLE": ["Ana"]})
    )
    destino = escribir_union_con_formato(
        origen, "Datos", COLUMNAS_DATOS, 3, resultado, tmp_path / "unido.xlsx"
    )
    hoja = load_workbook(destino)["Datos"]
    assert [hoja.cell(row=5, column=c).value for c in (1, 2, 3)] == ["OESTE", "Listo", "Ana"]
    # El formato de la primera fila de datos de su columna.
    assert hoja["A5"].font.i is True
    assert hoja["A5"].fill.fgColor.rgb == hoja["A2"].fill.fgColor.rgb == "00FFF2CC"


def test_union_formato_columna_nueva_y_archivo(tmp_path: Path) -> None:
    origen = libro_con_estilo(tmp_path / "primero.xlsx")
    resultado = _union(PRIMERO, pl.DataFrame({"AREA": ["OESTE"], "OBS": ["nota"]}))
    hoja = load_workbook(
        escribir_union_con_formato(
            origen, "Datos", COLUMNAS_DATOS, 3, resultado, tmp_path / "unido.xlsx"
        )
    )["Datos"]
    assert hoja["D1"].value == "OBS"
    assert hoja["E1"].value == "ARCHIVO"
    assert hoja["D5"].value == "nota"
    assert [hoja.cell(row=f, column=5).value for f in (2, 3, 4, 5)] == [
        "parte1.xlsx",
        "parte1.xlsx",
        "parte1.xlsx",
        "parte2.xlsx",
    ]
    # La cabecera nueva lleva el estilo de la última que había.
    assert hoja["D1"].font.b is True
    assert hoja["D1"].fill.fgColor.rgb == hoja["C1"].fill.fgColor.rgb


def test_union_formato_nombre_de_columna_como_texto(tmp_path: Path) -> None:
    """El nombre de una columna nueva sale de un archivo de la persona usuaria:
    si empieza por «=», es un texto y no una fórmula."""
    origen = libro_con_estilo(tmp_path / "primero.xlsx")
    resultado = _union(PRIMERO, pl.DataFrame({"AREA": ["#N/A"], "=OBS": ["nota"]}))
    hoja = load_workbook(
        escribir_union_con_formato(
            origen, "Datos", COLUMNAS_DATOS, 3, resultado, tmp_path / "unido.xlsx"
        )
    )["Datos"]
    assert (hoja["D1"].value, hoja["D1"].data_type) == ("=OBS", "s")
    # Y un dato de los demás archivos que Excel tomaría por un error.
    assert (hoja["A5"].value, hoja["A5"].data_type) == ("#N/A", "s")


def test_union_formato_alarga_listas(tmp_path: Path) -> None:
    origen = libro_como_excel(tmp_path / "primero.xlsx")
    muchas = pl.DataFrame({"AREA": ["X"] * 200})
    hoja = load_workbook(
        escribir_union_con_formato(
            origen, "Datos", COLUMNAS_DATOS, 3, _union(PRIMERO, muchas), tmp_path / "u.xlsx"
        )
    )["Datos"]
    assert [str(v.sqref) for v in hoja.data_validations.dataValidation] == ["C2:C204"]
    assert [str(f.sqref) for f in hoja.conditional_formatting] == ["C2:C204"]

    pocas = pl.DataFrame({"AREA": ["X", "Y"]})
    hoja = load_workbook(
        escribir_union_con_formato(
            origen, "Datos", COLUMNAS_DATOS, 3, _union(PRIMERO, pocas), tmp_path / "u2.xlsx"
        )
    )["Datos"]
    assert [str(v.sqref) for v in hoja.data_validations.dataValidation] == ["C2:C100"]


def test_union_formato_otras_hojas_intactas(tmp_path: Path) -> None:
    origen = libro_como_excel(tmp_path / "primero.xlsx")
    libro = load_workbook(
        escribir_union_con_formato(
            origen,
            "Datos",
            COLUMNAS_DATOS,
            3,
            _union(PRIMERO, pl.DataFrame({"AREA": ["X"]})),
            tmp_path / "u.xlsx",
        )
    )
    assert [libro["Catalogos"].cell(row=f, column=1).value for f in (1, 2, 3)] == [
        "Ana",
        "Luis",
        "Marta",
    ]


def test_union_formato_escapa(tmp_path: Path) -> None:
    origen = libro_como_excel(tmp_path / "primero.xlsx")
    hoja = load_workbook(
        escribir_union_con_formato(
            origen,
            "Datos",
            COLUMNAS_DATOS,
            3,
            _union(PRIMERO, pl.DataFrame({"AREA": ["=SUMA(A1)"]})),
            tmp_path / "u.xlsx",
        )
    )["Datos"]
    assert hoja["A5"].value == "'=SUMA(A1)"


def test_union_formato_rechaza_cabeceras(tmp_path: Path) -> None:
    origen = libro_como_excel(tmp_path / "primero.xlsx")
    destino = tmp_path / "u.xlsx"
    with pytest.raises(ConfiguracionInvalida, match="del primer archivo"):
        escribir_union_con_formato(
            origen,
            "Datos",
            ["AREA", "OTRA", "RESPONSABLE"],
            3,
            _union(PRIMERO, pl.DataFrame({"AREA": ["X"]})),
            destino,
        )
    assert not destino.exists()


def test_union_formato_rechaza_csv(tmp_path: Path) -> None:
    origen = tmp_path / "primero.csv"
    origen.write_text("AREA\nNORTE\n", encoding="utf-8")
    with pytest.raises(ConfiguracionInvalida, match="ponga primero un libro de Excel"):
        escribir_union_con_formato(
            origen,
            "Datos",
            ["AREA"],
            1,
            _union(pl.DataFrame({"AREA": ["NORTE"]}), pl.DataFrame({"AREA": ["X"]})),
            tmp_path / "u.xlsx",
        )


def test_union_formato_original_intacto(tmp_path: Path) -> None:
    origen = libro_como_excel(tmp_path / "primero.xlsx")
    antes = origen.read_bytes()
    escribir_union_con_formato(
        origen,
        "Datos",
        COLUMNAS_DATOS,
        3,
        _union(PRIMERO, pl.DataFrame({"AREA": ["X"]})),
        tmp_path / "u.xlsx",
    )
    assert origen.read_bytes() == antes


def test_alargar_rangos() -> None:
    from servicios.escritura_base import _alargar_rangos

    assert _alargar_rangos("C2:C100 E5:E9", 4, 150) == "C2:C150 E5:E9"
    assert _alargar_rangos("A1:F4", 4, 10) == "A1:F10"
    assert _alargar_rangos("C2:C100", 4, 50) == "C2:C100"


# --- Limpiar columnas: escribir sólo las celdas limpiadas ------------------------


def _cambios_limpieza(*filas: tuple[int, str, str, str | None]) -> pl.DataFrame:
    columnas = sorted({f[1] for f in filas}) or ["AREA"]
    return pl.DataFrame(
        {
            "fila": [f[0] for f in filas],
            "columna": [f[1] for f in filas],
            "antes": [f[2] for f in filas],
            "despues": [f[3] for f in filas],
        },
        schema={
            "fila": pl.UInt32,
            "columna": pl.Enum(columnas),
            "antes": pl.String,
            "despues": pl.String,
        },
    )


def _libro_para_limpiar(ruta: Path) -> Path:
    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.title = "Datos"
    hoja.append(["AREA", "ESTATUS", "RESPONSABLE"])
    hoja.append(["  norte ", "En trámite", ""])
    hoja.append(["SUR", "En trámite", ""])
    hoja.append(["  oeste", 7, ""])
    libro.save(ruta)
    return ruta


def _valores(hoja: Any) -> list[list[Any]]:
    return [[celda.value for celda in fila] for fila in hoja.iter_rows()]


@pytest.mark.parametrize("fabrica", [libro_con_estilo, libro_como_excel])
def test_limpieza_conserva_formato_y_solo_cambia_lo_limpiado(tmp_path: Path, fabrica: Any) -> None:
    from servicios.escritura_base import escribir_limpieza

    origen = fabrica(tmp_path / "origen.xlsx")
    esperado = _valores(_abrir_libro(origen)["Datos"])

    cambios = _cambios_limpieza((0, "AREA", "NORTE", "Norte"), (2, "AREA", "NORTE", "Norte"))
    destino = tmp_path / "limpio.xlsx"
    resultado = escribir_limpieza(origen, "Datos", COLUMNAS_DATOS, cambios, destino)

    assert (resultado.escritas, resultado.con_formula, resultado.no_coinciden) == (2, 0, 0)
    original = _abrir_libro(origen)["Datos"]
    nuevo = load_workbook(destino)["Datos"]
    esperado[1][0] = "Norte"
    esperado[3][0] = "Norte"
    assert _valores(nuevo) == esperado
    for coordenada in ("A2", "A4", "B2"):
        assert nuevo[coordenada].font.i == original[coordenada].font.i
        assert nuevo[coordenada].fill.fgColor.rgb == original[coordenada].fill.fgColor.rgb
    if fabrica is libro_como_excel:
        assert [str(v.sqref) for v in nuevo.data_validations.dataValidation] == ["C2:C100"]
        assert [str(f.sqref) for f in nuevo.conditional_formatting] == ["C2:C100"]
    # El original queda como estaba.
    assert _abrir_libro(origen)["Datos"]["A2"].value == "NORTE"


def test_limpieza_conserva_las_listas_desplegables(tmp_path: Path) -> None:
    from servicios.escritura_base import escribir_limpieza

    origen = libro_con_validaciones(tmp_path / "origen.xlsx")
    libro = load_workbook(origen)
    libro["Datos"]["A2"].value = " norte"
    libro.save(origen)
    escribir_limpieza(
        origen,
        "Datos",
        ["AREA", "ESTATUS", "RESPONSABLE"],
        _cambios_limpieza((0, "AREA", " norte", "NORTE")),
        tmp_path / "limpio.xlsx",
    )
    hoja = load_workbook(tmp_path / "limpio.xlsx")["Datos"]
    assert hoja["A2"].value == "NORTE"
    assert len(hoja.data_validations.dataValidation) == 3
    assert [str(f.sqref) for f in hoja.conditional_formatting] == ["B2:B1000"]


def test_limpieza_vacia_la_celda_si_despues_es_nulo(tmp_path: Path) -> None:
    from servicios.escritura_base import escribir_limpieza

    origen = _libro_para_limpiar(tmp_path / "origen.xlsx")
    resultado = escribir_limpieza(
        origen,
        "Datos",
        COLUMNAS_DATOS,
        _cambios_limpieza((0, "AREA", "  norte ", None)),
        tmp_path / "limpio.xlsx",
    )
    assert resultado.escritas == 1
    assert load_workbook(tmp_path / "limpio.xlsx")["Datos"]["A2"].value is None


def test_limpieza_no_toca_formulas(tmp_path: Path) -> None:
    from servicios.escritura_base import escribir_limpieza

    origen = _libro_para_limpiar(tmp_path / "origen.xlsx")
    libro = load_workbook(origen)
    libro["Datos"]["A2"].value = '="  a  "'
    libro.save(origen)
    resultado = escribir_limpieza(
        origen,
        "Datos",
        COLUMNAS_DATOS,
        _cambios_limpieza((0, "AREA", "  a  ", "A")),
        tmp_path / "limpio.xlsx",
    )
    assert resultado.con_formula == 1
    assert resultado.escritas == 0
    assert load_workbook(tmp_path / "limpio.xlsx")["Datos"]["A2"].value == '="  a  "'


def test_limpieza_vacia_una_celda_de_solo_blancos(tmp_path: Path) -> None:
    """El lector entrega «   » como texto vacío: la celda coincide y se vacía."""
    from servicios.escritura_base import escribir_limpieza

    origen = _libro_para_limpiar(tmp_path / "origen.xlsx")
    libro = load_workbook(origen)
    libro["Datos"]["A2"].value = "   "
    libro.save(origen)
    resultado = escribir_limpieza(
        origen,
        "Datos",
        COLUMNAS_DATOS,
        _cambios_limpieza((0, "AREA", "", None)),
        tmp_path / "limpio.xlsx",
    )
    assert (resultado.escritas, resultado.no_coinciden) == (1, 0)
    assert load_workbook(tmp_path / "limpio.xlsx")["Datos"]["A2"].value is None


def test_limpieza_escribe_como_texto_lo_que_parece_formula(tmp_path: Path) -> None:
    """openpyxl convierte en fórmula un texto que empieza por «=» y en error «#N/A»:
    lo limpiado se escribe siempre como texto, tal cual."""
    from servicios.escritura_base import escribir_limpieza

    origen = _libro_para_limpiar(tmp_path / "origen.xlsx")
    libro = load_workbook(origen)
    for coordenada, texto in (("A2", "  =1+1"), ("A3", "#N/A ")):
        celda = libro["Datos"][coordenada]
        celda.value = texto
        celda.data_type = "s"
    libro.save(origen)
    resultado = escribir_limpieza(
        origen,
        "Datos",
        COLUMNAS_DATOS,
        _cambios_limpieza((0, "AREA", "  =1+1", "=1+1"), (1, "AREA", "#N/A ", "#N/A")),
        tmp_path / "limpio.xlsx",
    )
    assert resultado.escritas == 2
    hoja = load_workbook(tmp_path / "limpio.xlsx")["Datos"]
    assert (hoja["A2"].value, hoja["A2"].data_type) == ("=1+1", "s")
    assert (hoja["A3"].value, hoja["A3"].data_type) == ("#N/A", "s")


def test_limpieza_no_toca_celdas_que_no_coinciden(tmp_path: Path) -> None:
    from servicios.escritura_base import escribir_limpieza

    origen = _libro_para_limpiar(tmp_path / "origen.xlsx")
    resultado = escribir_limpieza(
        origen,
        "Datos",
        COLUMNAS_DATOS,
        _cambios_limpieza(
            (0, "AREA", "otra cosa", "X"),  # el texto ya no es el que se leyó
            (2, "ESTATUS", "7", "SIETE"),  # la celda es un número, no un texto
        ),
        tmp_path / "limpio.xlsx",
    )
    assert resultado.no_coinciden == 2
    assert resultado.escritas == 0
    assert _valores(load_workbook(tmp_path / "limpio.xlsx")["Datos"]) == _valores(
        load_workbook(origen)["Datos"]
    )


def test_limpieza_aborta_si_las_cabeceras_no_cuadran(tmp_path: Path) -> None:
    from servicios.escritura_base import escribir_limpieza

    origen = _libro_para_limpiar(tmp_path / "origen.xlsx")
    destino = tmp_path / "limpio.xlsx"
    with pytest.raises(ConfiguracionInvalida, match="no coinciden"):
        escribir_limpieza(
            origen,
            "Datos",
            ["AREA", "OTRA", "RESPONSABLE"],
            _cambios_limpieza((0, "AREA", "  norte ", "NORTE")),
            destino,
        )
    assert not destino.exists()


def test_limpieza_rechaza_lo_que_no_sea_xlsx(tmp_path: Path) -> None:
    from servicios.escritura_base import escribir_limpieza

    origen = tmp_path / "origen.csv"
    origen.write_text("AREA\nnorte\n", encoding="utf-8")
    with pytest.raises(ConfiguracionInvalida, match=r"\.xlsx"):
        escribir_limpieza(origen, "Datos", ["AREA"], _cambios_limpieza(), tmp_path / "l.xlsx")


def test_limpieza_en_una_hoja_que_no_es_la_primera(tmp_path: Path) -> None:
    from servicios.escritura_base import escribir_limpieza

    libro = Workbook()
    primera = libro.active
    assert primera is not None
    primera.title = "Otra"
    primera.append(["AREA", "ESTATUS", "RESPONSABLE"])
    primera.append(["  intacta ", "x", "y"])
    segunda = libro.create_sheet("Datos")
    segunda.append(["AREA", "ESTATUS", "RESPONSABLE"])
    segunda.append(["  norte ", "x", "y"])
    origen = tmp_path / "origen.xlsx"
    libro.save(origen)

    resultado = escribir_limpieza(
        origen,
        "Datos",
        COLUMNAS_DATOS,
        _cambios_limpieza((0, "AREA", "  norte ", "NORTE")),
        tmp_path / "limpio.xlsx",
    )
    assert resultado.escritas == 1
    salida = load_workbook(tmp_path / "limpio.xlsx")
    assert salida["Datos"]["A2"].value == "NORTE"
    assert _valores(salida["Otra"]) == _valores(load_workbook(origen)["Otra"])


def test_limpieza_informa_el_progreso(tmp_path: Path) -> None:
    from servicios.escritura_base import escribir_limpieza

    origen = _libro_para_limpiar(tmp_path / "origen.xlsx")
    avisos: list[tuple[str, int, int]] = []
    escribir_limpieza(
        origen,
        "Datos",
        COLUMNAS_DATOS,
        _cambios_limpieza((0, "AREA", "  norte ", "NORTE"), (2, "AREA", "  oeste", "OESTE")),
        tmp_path / "limpio.xlsx",
        progreso=lambda fase, hechas, total: avisos.append((fase, hechas, total)),
    )
    assert [fase for fase, _, _ in avisos] == [
        "abriendo",
        "escribiendo",
        "escribiendo",
        "guardando",
    ]
    # Abrir no tiene cuenta que dar; escribir cuenta las celdas desde 0.
    assert avisos[0] == ("abriendo", 0, 1)
    assert avisos[1] == ("escribiendo", 0, 2)
    assert avisos[-1] == ("guardando", 2, 2)


def test_limpieza_avisa_tambien_entre_el_inicio_y_el_final(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from config import ajustes
    from servicios.escritura_base import escribir_limpieza

    monkeypatch.setattr(ajustes, "intervalo_progreso_limpieza", 1)
    origen = _libro_para_limpiar(tmp_path / "origen.xlsx")
    avisos: list[int] = []
    escribir_limpieza(
        origen,
        "Datos",
        COLUMNAS_DATOS,
        _cambios_limpieza((0, "AREA", "  norte ", "NORTE"), (2, "AREA", "  oeste", "OESTE")),
        tmp_path / "limpio.xlsx",
        progreso=lambda fase, hechas, total: (
            avisos.append(hechas) if fase == "escribiendo" else None
        ),
    )
    assert avisos == [0, 1, 2]


def test_limpieza_no_recorre_la_hoja_en_cada_celda(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`max_row` de openpyxl recorre todas las celdas de la hoja en cada
    consulta. Consultado una vez por cambio, la escritura era cuadrática: con
    80 000 filas, 5 000 celdas tardaban 35 s y el archivo entero, media hora."""
    from openpyxl.worksheet.worksheet import Worksheet

    from servicios.escritura_base import escribir_limpieza

    real = Worksheet.max_row
    consultas = 0

    def contar(hoja: Worksheet) -> int:
        nonlocal consultas
        consultas += 1
        return int(real.fget(hoja))  # type: ignore[attr-defined]

    origen = _libro_para_limpiar(tmp_path / "origen.xlsx")
    monkeypatch.setattr(Worksheet, "max_row", property(contar))

    def consultas_con(*cambios: tuple[int, str, str, str | None]) -> int:
        nonlocal consultas
        consultas = 0
        escribir_limpieza(
            origen, "Datos", COLUMNAS_DATOS, _cambios_limpieza(*cambios), tmp_path / "l.xlsx"
        )
        return consultas

    una = consultas_con((0, "AREA", "  norte ", "NORTE"))
    tres = consultas_con(
        (0, "AREA", "  norte ", "NORTE"),
        (1, "AREA", "sur", "SUR"),
        (2, "AREA", "  oeste", "OESTE"),
    )
    # Las mismas consultas con un cambio que con tres: no depende de cuántos.
    assert tres == una


def test_limpieza_no_crea_celdas_fuera_de_la_hoja(tmp_path: Path) -> None:
    from servicios.escritura_base import escribir_limpieza

    origen = _libro_para_limpiar(tmp_path / "origen.xlsx")
    filas_antes = load_workbook(origen)["Datos"].max_row
    resultado = escribir_limpieza(
        origen,
        "Datos",
        COLUMNAS_DATOS,
        _cambios_limpieza((50, "AREA", "  x ", "X")),
        tmp_path / "limpio.xlsx",
    )
    assert (resultado.escritas, resultado.no_coinciden) == (0, 1)
    assert load_workbook(tmp_path / "limpio.xlsx")["Datos"].max_row == filas_antes


def test_limpieza_cancelada_justo_antes_de_guardar_no_deja_archivo(tmp_path: Path) -> None:
    from errores import TareaCancelada
    from servicios.escritura_base import escribir_limpieza

    origen = _libro_para_limpiar(tmp_path / "origen.xlsx")

    def cancelar_al_final(fase: str, hechas: int, total: int) -> None:
        if fase == "guardando":
            raise TareaCancelada("Cancelado.")

    destino = tmp_path / "limpio.xlsx"
    with pytest.raises(TareaCancelada):
        escribir_limpieza(
            origen,
            "Datos",
            COLUMNAS_DATOS,
            _cambios_limpieza((0, "AREA", "  norte ", "NORTE")),
            destino,
            progreso=cancelar_al_final,
        )
    assert not destino.exists()


def test_limpieza_no_traga_la_cancelacion(tmp_path: Path) -> None:
    from errores import TareaCancelada
    from servicios.escritura_base import escribir_limpieza

    origen = _libro_para_limpiar(tmp_path / "origen.xlsx")

    def cancelar(fase: str, hechas: int, total: int) -> None:
        raise TareaCancelada("Cancelado.")

    destino = tmp_path / "limpio.xlsx"
    with pytest.raises(TareaCancelada):
        escribir_limpieza(
            origen,
            "Datos",
            COLUMNAS_DATOS,
            _cambios_limpieza((0, "AREA", "  norte ", "NORTE")),
            destino,
            progreso=cancelar,
        )
    assert not destino.exists()


# --- Reglas de captura al separar --------------------------------------------


def _reglas_de_prueba(columna: str = "nombre", **extra: Any) -> Any:
    from modelos.reglas import OpcionesReglas

    return OpcionesReglas.model_validate(
        {
            "reglas": [
                {"clase": "valores", "columna": columna, "tipo": "lista", "valores": ["A", "B"]}
            ],
            **extra,
        }
    )


def test_separar_con_reglas(base_excel: Path, tmp_path: Path) -> None:
    grupos = [GrupoSeparado(ruta=("X",), filas=[0, 2]), GrupoSeparado(ruta=("Y",), filas=[1])]
    resultados = separar_por_columna(
        base_excel, "Folios", CABECERAS, 3, grupos, tmp_path, reglas=_reglas_de_prueba()
    )
    for resultado, esperado in zip(resultados, ["B2:B3", "B2"], strict=True):
        libro = load_workbook(resultado.archivo_temporal)
        validaciones = libro["Folios"].data_validations.dataValidation
        assert [str(v.sqref) for v in validaciones] == [esperado]
        assert libro["Reglas_listas"].sheet_state == "hidden"


def test_grupo_de_una_fila(base_excel: Path, tmp_path: Path) -> None:
    (resultado,) = separar_por_columna(
        base_excel,
        "Folios",
        CABECERAS,
        3,
        [GrupoSeparado(ruta=("Y",), filas=[1])],
        tmp_path,
        reglas=_reglas_de_prueba(),
    )
    hoja = load_workbook(resultado.archivo_temporal)["Folios"]
    (validacion,) = hoja.data_validations.dataValidation
    assert str(validacion.sqref) == "B2"


def test_separar_con_reglas_y_listas_del_original(tmp_path: Path) -> None:
    origen = libro_con_validaciones(tmp_path / "origen.xlsx")
    resultados = separar_por_columna(
        origen,
        "Datos",
        ["AREA", "ESTATUS", "RESPONSABLE"],
        3,
        [GrupoSeparado(ruta=("NORTE",), filas=[0, 2])],
        tmp_path,
        reglas=_reglas_de_prueba("AREA"),
    )
    libro = load_workbook(resultados[0].archivo_temporal)
    assert {"Listas", "Reglas_listas"} <= set(libro.sheetnames)
    hoja = libro["Datos"]
    por_rango = {str(v.sqref): v.formula1 for v in hoja.data_validations.dataValidation}
    # La lista de la regla apunta a su hoja, la del original sigue en la suya.
    assert "Reglas_listas" in por_rango["A2:A3"]
    assert por_rango["C2:C3"] == "=Listas!$A$1:$A$3"


def test_separar_protegido(base_excel: Path, tmp_path: Path) -> None:
    grupos = [GrupoSeparado(ruta=("X",), filas=[0, 2]), GrupoSeparado(ruta=("Y",), filas=[1])]
    resultados = separar_por_columna(
        base_excel,
        "Folios",
        CABECERAS,
        3,
        grupos,
        tmp_path,
        reglas=_reglas_de_prueba(
            proteger=True, contrasena="secreta-1", columnas_captura=["id_puesta"]
        ),
    )
    for resultado in resultados:
        hoja = load_workbook(resultado.archivo_temporal)["Folios"]
        assert hoja.protection.sheet is True
        assert hoja["B2"].protection.locked is False
        assert hoja["C2"].protection.locked is False
        assert hoja["A2"].protection.locked is True


# --- Vínculos a otros libros -------------------------------------------------------

_DESTINO_VINCULO = "file:///\\\\servidor\\compartida\\nomina_secreta.xlsx"


def libro_con_vinculo_externo(ruta: Path) -> Path:
    """`libro_con_estilo` con un vínculo a otro libro como lo guarda Excel: la parte
    ``xl/externalLinks/externalLink1.xml`` (con los valores en caché), su relación
    hacia una ruta de red y una hoja «Calculos» con una fórmula que la usa."""
    import zipfile

    libro_con_estilo(ruta)
    libro = load_workbook(ruta)
    libro.create_sheet("Calculos")["A1"] = "=[1]Hoja1!A1"
    libro.save(ruta)
    with zipfile.ZipFile(ruta) as paquete:
        partes = {nombre: paquete.read(nombre) for nombre in paquete.namelist()}
    principal = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    relaciones = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    partes["xl/externalLinks/externalLink1.xml"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<externalLink xmlns="{principal}" xmlns:r="{relaciones}">'
        '<externalBook r:id="rId1"><sheetNames><sheetName val="Hoja1"/></sheetNames>'
        '<sheetDataSet><sheetData sheetId="0"><row r="1"><cell r="A1"><v>5</v></cell>'
        "</row></sheetData></sheetDataSet></externalBook></externalLink>"
    ).encode()
    partes["xl/externalLinks/_rels/externalLink1.xml.rels"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{relaciones}/externalLinkPath" '
        f'Target="{_DESTINO_VINCULO}" TargetMode="External"/></Relationships>'
    ).encode()
    partes["xl/workbook.xml"] = (
        partes["xl/workbook.xml"]
        .decode()
        .replace(
            "</sheets>",
            '</sheets><externalReferences><externalReference r:id="rIdVinculo"/>'
            "</externalReferences>",
        )
        .encode()
    )
    partes["xl/_rels/workbook.xml.rels"] = (
        partes["xl/_rels/workbook.xml.rels"]
        .decode()
        .replace(
            "</Relationships>",
            f'<Relationship Id="rIdVinculo" Type="{relaciones}/externalLink" '
            'Target="externalLinks/externalLink1.xml"/></Relationships>',
        )
        .encode()
    )
    partes["[Content_Types].xml"] = (
        partes["[Content_Types].xml"]
        .decode()
        .replace(
            "</Types>",
            '<Override PartName="/xl/externalLinks/externalLink1.xml" ContentType="'
            'application/vnd.openxmlformats-officedocument.spreadsheetml.externalLink+xml"/>'
            "</Types>",
        )
        .encode()
    )
    with zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED) as paquete:
        for nombre, contenido in partes.items():
            paquete.writestr(nombre, contenido)
    return ruta


def _con_su_vinculo(ruta: Path) -> None:
    import zipfile

    with zipfile.ZipFile(ruta) as paquete:
        assert "xl/externalLinks/externalLink1.xml" in paquete.namelist()
        assert b"externalReference" in paquete.read("xl/workbook.xml")
        assert b"nomina_secreta" in paquete.read("xl/externalLinks/_rels/externalLink1.xml.rels")
    # La fórmula sigue apuntando al libro externo número 1, que sigue en la copia.
    assert load_workbook(ruta)["Calculos"]["A1"].value == "=[1]Hoja1!A1"


def test_el_vinculo_externo_estaba_en_el_original(tmp_path: Path) -> None:
    """La prueba construye de verdad el vínculo: openpyxl lo conserva si se le deja."""
    import zipfile

    origen = libro_con_vinculo_externo(tmp_path / "origen.xlsx")
    libro = load_workbook(origen, keep_links=True)
    assert len(libro._external_links) == 1
    libro.save(tmp_path / "con_vinculo.xlsx")
    with zipfile.ZipFile(tmp_path / "con_vinculo.xlsx") as paquete:
        assert "xl/externalLinks/externalLink1.xml" in paquete.namelist()


def test_las_copias_conservan_los_vinculos_a_otros_libros(tmp_path: Path) -> None:
    """Del 7 al 8-11-2026 las copias se abrían con ``keep_links=False``: la fórmula
    ``[1]Hoja1!A1`` quedaba apuntando a un libro externo que ya no estaba en el
    archivo, y Excel de escritorio no lo abría, ni reparándolo. Ahora la copia lleva
    el vínculo como el original."""
    from servicios.escritura_base import escribir_limpieza

    origen = libro_con_vinculo_externo(tmp_path / "origen.xlsx")

    actualizado = escribir_base_actualizada(
        origen, "Datos", COLUMNAS_DATOS, [], tmp_path / "actualizado.xlsx"
    )
    _con_su_vinculo(actualizado)

    limpio = tmp_path / "limpio.xlsx"
    escribir_limpieza(
        origen,
        "Datos",
        COLUMNAS_DATOS,
        _cambios_limpieza((0, "ESTATUS", "En trámite", "EN TRÁMITE")),
        limpio,
    )
    _con_su_vinculo(limpio)
    assert load_workbook(limpio)["Datos"]["B2"].value == "EN TRÁMITE"

    unido = escribir_union_con_formato(
        origen, "Datos", COLUMNAS_DATOS, 3, _union(PRIMERO), tmp_path / "unido.xlsx"
    )
    _con_su_vinculo(unido)


# --- La caché de estilos al copiar celdas ---------------------------------------


class _SinCache(escritura_base.EstilosCopiados):
    """Lo de antes: cada celda copia su estilo entero."""

    def get(self, clave: Any, defecto: Any = None) -> Any:
        return None

    def __setitem__(self, clave: Any, valor: Any) -> None:
        pass


def _libro_de_estilos(ruta: Path) -> Path:
    """Varios estilos repetidos por columna, uno distinto en cada fila de la última
    columna y una celda con «quotePrefix» (que `_copiar_celda` no copia)."""
    from openpyxl.styles import Alignment, Border, Protection, Side

    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.title = "Datos"
    hoja.append(["AREA", "ESTATUS", "RESPONSABLE"])
    borde = Border(left=Side("thin"), bottom=Side("double"))
    for numero in range(30):
        hoja.append([["NORTE", "SUR", "ESTE"][numero % 3], f"E{numero}", numero])
        hoja.cell(row=numero + 2, column=1).border = borde
        hoja.cell(row=numero + 2, column=1).alignment = Alignment(horizontal="center")
        hoja.cell(row=numero + 2, column=2).fill = PatternFill("solid", fgColor="FFF2CC")
        hoja.cell(row=numero + 2, column=2).protection = Protection(locked=False)
        hoja.cell(row=numero + 2, column=3).font = Font(size=8 + numero % 7)
        hoja.cell(row=numero + 2, column=3).number_format = "0.00" if numero % 2 else "0"
    for celda in hoja[1]:
        celda.font = Font(bold=True)
    hoja["B5"].quotePrefix = True
    libro.save(ruta)
    return ruta


def _partes(ruta: Path) -> dict[str, bytes]:
    import zipfile

    with zipfile.ZipFile(ruta) as paquete:
        return {
            nombre: paquete.read(nombre)
            for nombre in paquete.namelist()
            if not nombre.startswith("docProps/")
        }


def test_la_cache_de_estilos_da_los_mismos_archivos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Copiar el estilo celda a celda costaba unos 150 µs por celda (×28 frente a la
    caché); los archivos de Separar y de Unir con formato tienen que salir iguales."""
    origen = _libro_de_estilos(tmp_path / "estilos.xlsx")
    columnas = ["AREA", "ESTATUS", "RESPONSABLE"]
    grupos = [
        GrupoSeparado(ruta=("NORTE",), filas=tuple(range(0, 30, 3))),
        GrupoSeparado(ruta=("SUR",), filas=tuple(range(1, 30, 3))),
    ]
    otros = pl.DataFrame(
        {
            "AREA": ["OESTE"] * 40,
            "ESTATUS": ["x"] * 40,
            "RESPONSABLE": ["Ana"] * 40,
            "OBS": ["n"] * 40,
        }
    )
    primero = pl.DataFrame(
        {
            "AREA": [["NORTE", "SUR", "ESTE"][n % 3] for n in range(30)],
            "ESTATUS": [f"E{n}" for n in range(30)],
            "RESPONSABLE": [str(n) for n in range(30)],
        }
    )

    def generar(carpeta: Path) -> list[dict[str, bytes]]:
        carpeta.mkdir()
        separados = separar_por_columna(origen, "Datos", columnas, 30, grupos, carpeta)
        unido = escribir_union_con_formato(
            origen, "Datos", columnas, 30, _union(primero, otros), carpeta / "unido.xlsx"
        )
        return [_partes(g.archivo_temporal) for g in separados] + [_partes(unido)]

    con_cache = generar(tmp_path / "con")
    monkeypatch.setattr(escritura_base, "EstilosCopiados", _SinCache)
    assert generar(tmp_path / "sin") == con_cache

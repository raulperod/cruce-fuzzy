"""Pruebas del ensamblado y la escritura del archivo resultado."""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path

import fastexcel
import openpyxl
import polars as pl
import pytest

from errores import ArchivoCorrupto, ColumnaInexistente, ConfiguracionInvalida, DemasiadasFilas
from servicios import generacion_salida as salida
from servicios.cruce_fuzzy import ESTADO_CRUZADO, ESTADO_SIN_CRUCE, ejecutar_cruce
from servicios.cruce_varios import ejecutar_cruce_varios
from servicios.lectura_archivos import leer_csv

MARCO_A = pl.DataFrame(
    {
        "NOMBRE": ["JOSE PEREZ", "MARIA GONZALEZ"],
        "CLAVE": ["007", "042"],
        "MUNICIPIO": ["Cuauhtémoc", "Coyoacán"],
    }
)
MARCO_B = pl.DataFrame(
    {
        "NOMBRE": ["jose perez"],
        "EXPEDIENTE": ["EXP-1"],
    }
)


def cruzar() -> pl.DataFrame:
    return ejecutar_cruce(MARCO_A.get_column("NOMBRE"), MARCO_B.get_column("NOMBRE")).tabla


# --- Nombres de columna -----------------------------------------------------


def test_prefijo_solo_en_columnas_repetidas() -> None:
    mapa_a, mapa_b = salida.resolver_nombres(["NOMBRE", "CLAVE"], ["NOMBRE", "EXPEDIENTE"])
    assert mapa_a == {"NOMBRE": "A_NOMBRE", "CLAVE": "CLAVE"}
    assert mapa_b == {"NOMBRE": "B_NOMBRE", "EXPEDIENTE": "EXPEDIENTE"}


def test_prefijo_en_nombres_reservados() -> None:
    mapa_a, mapa_b = salida.resolver_nombres(["ESTADO"], ["PUNTUACION"])
    assert mapa_a == {"ESTADO": "A_ESTADO"}
    assert mapa_b == {"PUNTUACION": "B_PUNTUACION"}


def test_colision_secundaria_se_desambigua() -> None:
    mapa_a, mapa_b = salida.resolver_nombres(["NOMBRE", "A_NOMBRE"], ["NOMBRE"])
    assert mapa_a == {"NOMBRE": "A_NOMBRE", "A_NOMBRE": "A_NOMBRE_2"}
    assert mapa_b == {"NOMBRE": "B_NOMBRE"}


# --- Construcción del resultado ---------------------------------------------


def test_construir_resultado_completo() -> None:
    resultado = salida.construir_resultado(
        MARCO_A, MARCO_B, cruzar(), ["NOMBRE", "CLAVE"], ["NOMBRE", "EXPEDIENTE"]
    )

    assert resultado.columns == [
        "A_NOMBRE",
        "CLAVE",
        "B_NOMBRE",
        "EXPEDIENTE",
        "PUNTUACION",
        "ESTADO",
        "VALOR_COMPARADO_B",
    ]
    assert resultado.row(0) == (
        "JOSE PEREZ",
        "007",
        "jose perez",
        "EXP-1",
        100,
        ESTADO_CRUZADO,
        "jose perez",
    )
    # La fila sin cruce deja vacías las columnas del Archivo B.
    assert resultado.row(1) == ("MARIA GONZALEZ", "042", None, None, 0, ESTADO_SIN_CRUCE, "")


def test_construir_resultado_sin_columnas_de_b() -> None:
    resultado = salida.construir_resultado(MARCO_A, MARCO_B, cruzar(), ["NOMBRE"], [])
    assert resultado.columns == ["NOMBRE", "PUNTUACION", "ESTADO", "VALOR_COMPARADO_B"]


def test_columna_inexistente() -> None:
    with pytest.raises(ColumnaInexistente):
        salida.construir_resultado(MARCO_A, MARCO_B, cruzar(), ["NO_EXISTE"], [])


def test_filtrar_por_estado() -> None:
    tabla = cruzar()
    assert salida.filtrar_tabla(tabla, estado=ESTADO_CRUZADO).height == 1
    assert salida.filtrar_tabla(tabla, estado=ESTADO_SIN_CRUCE).height == 1
    assert salida.filtrar_tabla(tabla).height == 2
    assert salida.filtrar_tabla(tabla, limite=1).height == 1
    assert salida.filtrar_tabla(tabla, desplazamiento=1).height == 1


# --- Inyección de fórmulas --------------------------------------------------


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        ("=1+1", "'=1+1"),
        ("=SUMA(A1:A9)", "'=SUMA(A1:A9)"),
        ("@import", "'@import"),
        ("\tvalor", "'\tvalor"),
        ("\rvalor", "'\rvalor"),
        ("+34 600 123 456", "'+34 600 123 456"),
        ("-CLAVE", "'-CLAVE"),
        ("-5", "-5"),  # un número negativo es un dato legítimo
        ("-1234.56", "-1234.56"),
        ("+42", "+42"),
        ("JOSE PEREZ", "JOSE PEREZ"),
        ("", ""),
    ],
)
def test_escapar_formula(entrada: str, esperado: str) -> None:
    assert salida.escapar_formula(entrada) == esperado


def test_escapar_formulas_vectorizado_coincide_con_el_escalar() -> None:
    valores = ["=1+1", "-5", "-CLAVE", "@x", "normal", None, "+3,14"]
    marco = pl.DataFrame({"texto": valores, "numero": [1, 2, 3, 4, 5, 6, 7]})

    escapado = salida.escapar_formulas(marco)
    assert escapado["texto"].to_list() == [salida.escapar_formula(valor) for valor in valores]
    assert escapado["numero"].to_list() == [1, 2, 3, 4, 5, 6, 7]  # no se toca lo no textual


# --- Escritura --------------------------------------------------------------


def test_escribir_csv(carpeta: Path) -> None:
    marco = pl.DataFrame({"NOMBRE": ["=1+1", "Ana"], "PUNTUACION": [100, 0]})
    ruta = salida.escribir_csv(marco, carpeta / "resultado.csv")

    crudo = ruta.read_bytes()
    assert crudo.startswith(b"\xef\xbb\xbf")  # BOM para que Excel respete los acentos
    texto = crudo.decode("utf-8-sig")
    assert "'=1+1" in texto
    assert texto.splitlines()[0] == "NOMBRE,PUNTUACION"


def test_escribir_xlsx(carpeta: Path) -> None:
    marco = pl.DataFrame(
        {"NOMBRE": ["=SUMA(A1)", "Ana Muñoz"], "ESTADO": [ESTADO_CRUZADO, ESTADO_SIN_CRUCE]}
    )
    ruta = salida.escribir_xlsx(marco, carpeta / "resultado.xlsx")

    releido = fastexcel.read_excel(str(ruta)).load_sheet("Resultado").to_polars()
    assert releido.columns == ["NOMBRE", "ESTADO"]
    assert releido.row(0)[0] == "'=SUMA(A1)"  # se guardó como texto, no como fórmula
    assert releido.row(1)[0] == "Ana Muñoz"


def test_xlsx_rechaza_demasiadas_filas(carpeta: Path) -> None:
    marco = pl.DataFrame({"N": list(range(5))})
    with pytest.raises(DemasiadasFilas) as error:
        salida.escribir_xlsx(marco, carpeta / "resultado.xlsx", max_filas=2)
    assert "CSV" in error.value.mensaje


def test_escribir_elige_formato(carpeta: Path) -> None:
    marco = pl.DataFrame({"N": [1]})
    assert salida.escribir(marco, carpeta / "r.csv", "csv").exists()
    assert salida.escribir(marco, carpeta / "r.xlsx", "xlsx").exists()


def _rellenos(ruta: Path) -> list[str | None]:
    """Color de fondo de la primera celda de cada fila de datos (None si no tiene)."""
    from openpyxl import load_workbook

    hoja = load_workbook(ruta).active
    assert hoja is not None
    colores: list[str | None] = []
    for fila in hoja.iter_rows(min_row=2, max_col=1):
        relleno = fila[0].fill
        color = relleno.fgColor.rgb if relleno.fill_type == "solid" else None
        colores.append(str(color)[-6:] if color else None)
    return colores


def test_xlsx_sombrea_grupos_alternos(carpeta: Path) -> None:
    marco = pl.DataFrame({"GRUPO": [1, 1, 3, 3, None], "NOMBRE": ["a", "b", "c", "d", "e"]})
    ruta = salida.escribir_xlsx(marco, carpeta / "grupos.xlsx", columna_grupo="GRUPO")
    assert _rellenos(ruta) == ["F2F2F2", "F2F2F2", None, None, None]


def test_xlsx_sin_columna_grupo_no_sombrea(carpeta: Path) -> None:
    marco = pl.DataFrame({"GRUPO": [1, 1, 3], "NOMBRE": ["a", "b", "c"]})
    ruta = salida.escribir_xlsx(marco, carpeta / "sin.xlsx")
    assert _rellenos(ruta) == [None, None, None]


def test_csv_ignora_columna_grupo(carpeta: Path) -> None:
    marco = pl.DataFrame({"GRUPO": [1, 2], "NOMBRE": ["a", "b"]})
    ruta = salida.escribir(marco, carpeta / "g.csv", "csv", columna_grupo="GRUPO")
    assert pl.read_csv(ruta).height == 2


def test_xlsx_sombreado_conserva_formato_de_fecha(carpeta: Path) -> None:
    """El fondo de grupo no puede quitarle a una fecha su formato: saldría como
    un número (43831) justo en los grupos sombreados."""
    import datetime as dt

    from openpyxl import load_workbook

    marco = pl.DataFrame(
        {
            "GRUPO": [1, 2],
            "FECHA": [dt.date(2020, 1, 1), dt.date(2020, 1, 1)],
            "MOMENTO": [dt.datetime(2020, 1, 1, 8), dt.datetime(2020, 1, 1, 8)],
        }
    )
    ruta = salida.escribir_xlsx(marco, carpeta / "fechas.xlsx", columna_grupo="GRUPO")
    hoja = load_workbook(ruta).active
    assert hoja is not None
    for fila in (2, 3):
        assert hoja.cell(row=fila, column=2).number_format == "yyyy-mm-dd"
        assert hoja.cell(row=fila, column=3).number_format == "yyyy-mm-dd"
    assert hoja.cell(row=2, column=2).fill.fill_type == "solid"


def test_libro_varias_hojas(carpeta: Path) -> None:
    from openpyxl import load_workbook

    ruta = salida.escribir_libro_xlsx(
        [
            ("Resumen", pl.DataFrame({"DATO": ["Filas"], "VALOR": ["3"]})),
            ("Cambios", pl.DataFrame({"CLAVE": ["1", "2"], "ANTES": ["a", "b"]})),
        ],
        carpeta / "libro.xlsx",
    )
    libro = load_workbook(ruta)
    assert libro.sheetnames == ["Resumen", "Cambios"]
    cambios = libro["Cambios"]
    assert [celda.value for celda in cambios[1]] == ["CLAVE", "ANTES"]
    assert cambios.max_row == 3
    assert cambios.freeze_panes == "A2"


def test_libro_escapa_formulas(carpeta: Path) -> None:
    from openpyxl import load_workbook

    ruta = salida.escribir_libro_xlsx(
        [("Cambios", pl.DataFrame({"DESPUES": ["=SUMA(A1)"]}))], carpeta / "f.xlsx"
    )
    assert load_workbook(ruta)["Cambios"]["A2"].value == "'=SUMA(A1)"


def test_libro_tope_por_hoja(carpeta: Path) -> None:
    ruta = carpeta / "tope.xlsx"
    with pytest.raises(DemasiadasFilas, match="Añadidas"):
        salida.escribir_libro_xlsx(
            [
                ("Resumen", pl.DataFrame({"A": [1]})),
                ("Añadidas", pl.DataFrame({"A": [1, 2, 3]})),
            ],
            ruta,
            max_filas=2,
        )
    assert not ruta.exists()


# ---------------------------------------------------------------------------
# Limpiar columnas: reescritura del CSV
# ---------------------------------------------------------------------------


def _csv_limpio(
    carpeta: Path,
    contenido: bytes,
    codificacion: str,
    delimitador: str,
    columnas_sesion: list[str],
    limpias: pl.DataFrame,
    fila_cabecera: int = 1,
) -> bytes:
    origen = carpeta / "origen.csv"
    origen.write_bytes(contenido)
    destino = carpeta / "destino.csv"
    salida.escribir_csv_limpio(
        origen,
        codificacion,
        delimitador,
        columnas_sesion,
        limpias,
        destino,
        fila_cabecera=fila_cabecera,
    )
    assert origen.read_bytes() == contenido  # el original no se toca
    return destino.read_bytes()


def test_csv_limpio_conserva_delimitador_codificacion_y_cabecera(tmp_path: Path) -> None:
    original = "NOMBRE;NOMBRE;CIUDAD\r\nJosé;Peña;  mérida \r\nAna;Ruiz;león\r\n".encode("cp1252")
    limpias = pl.DataFrame({"CIUDAD": ["MERIDA", "LEON"]})
    resultado = _csv_limpio(
        tmp_path, original, "cp1252", ";", ["NOMBRE", "NOMBRE_2", "CIUDAD"], limpias
    )
    assert resultado.decode("cp1252") == (
        "NOMBRE;NOMBRE;CIUDAD\r\nJosé;Peña;MERIDA\r\nAna;Ruiz;LEON\r\n"
    )


def test_csv_limpio_conserva_final_de_linea_unix(tmp_path: Path) -> None:
    original = b"A,B\nx, y \n"
    resultado = _csv_limpio(
        tmp_path, original, "utf-8", ",", ["A", "B"], pl.DataFrame({"B": ["Y"]})
    )
    assert resultado == b"A,B\nx,Y\n"


def test_csv_limpio_con_comillas_delimitador_y_saltos(tmp_path: Path) -> None:
    original = 'ID,NOMBRE,NOTA\n1,"Ruiz; Ana, la",ok\n2,"Pérez\nLópez","dice ""hola"""\n'.encode()
    limpias = pl.DataFrame({"NOMBRE": ["RUIZ; ANA, LA", "PEREZ\nLOPEZ"]})
    resultado = _csv_limpio(tmp_path, original, "utf-8", ",", ["ID", "NOMBRE", "NOTA"], limpias)
    ruta = tmp_path / "vuelta.csv"
    ruta.write_bytes(resultado)
    vuelta = pl.read_csv(ruta, infer_schema=False)
    assert vuelta.shape == (2, 3)
    assert vuelta["NOMBRE"].to_list() == ["RUIZ; ANA, LA", "PEREZ\nLOPEZ"]
    assert vuelta["NOTA"].to_list() == ["ok", 'dice "hola"']


def test_csv_limpio_conserva_el_bom(tmp_path: Path) -> None:
    original = b"\xef\xbb\xbfNOMBRE,CIUDAD\n1,  x\n"
    resultado = _csv_limpio(
        tmp_path, original, "utf-8-sig", ",", ["NOMBRE", "CIUDAD"], pl.DataFrame({"CIUDAD": ["X"]})
    )
    assert resultado.startswith(b"\xef\xbb\xbfNOMBRE,CIUDAD")
    assert resultado.count(b"\xef\xbb\xbf") == 1


def test_csv_limpio_sin_bom_no_lo_anade(tmp_path: Path) -> None:
    resultado = _csv_limpio(
        tmp_path, b"A,B\n1,x \n", "utf-8", ",", ["A", "B"], pl.DataFrame({"B": ["X"]})
    )
    assert not resultado.startswith(b"\xef\xbb\xbf")


def test_csv_limpio_escapa_formulas(tmp_path: Path) -> None:
    resultado = _csv_limpio(
        tmp_path, b"A,B\n1,x\n", "utf-8", ",", ["A", "B"], pl.DataFrame({"B": ["=SUMA(1)"]})
    )
    assert resultado == b"A,B\n1,'=SUMA(1)\n"


def test_csv_limpio_solo_escapa_lo_que_la_limpieza_cambio(tmp_path: Path) -> None:
    """Lo que ya venía empezando por «=», «+» o «-» no lo introdujo la limpieza: sale
    tal cual, como anunció la vista previa. Lo que la limpieza deja así, se escapa."""
    original = b"A,B\n1,=A1\n2,-\n3,+52 55 1234\n4,- sin dato -\n5,  =1+1\n"
    limpias = pl.DataFrame({"B": ["=A1", "-", "+52 55 1234", "- sin dato -", "=1+1"]})
    resultado = _csv_limpio(tmp_path, original, "utf-8", ",", ["A", "B"], limpias)
    assert resultado == b"A,B\n1,=A1\n2,-\n3,+52 55 1234\n4,- sin dato -\n5,'=1+1\n"


def test_csv_limpio_conserva_vacios(tmp_path: Path) -> None:
    resultado = _csv_limpio(
        tmp_path, b"A,B,C\n1,,x\n,y,\n", "utf-8", ",", ["A", "B", "C"],
        pl.DataFrame({"B": [None, "Y"]}),
    )  # fmt: skip
    assert resultado == b"A,B,C\n1,,x\n,Y,\n"


def test_csv_limpio_aborta_si_no_cuadra(tmp_path: Path) -> None:
    original = b"A,B\n1,x\n2,y\n"
    with pytest.raises(ConfiguracionInvalida):
        _csv_limpio(tmp_path, original, "utf-8", ",", ["A", "B"], pl.DataFrame({"B": ["X"]}))
    with pytest.raises(ConfiguracionInvalida):
        _csv_limpio(tmp_path, original, "utf-8", ",", ["A", "Z"], pl.DataFrame({"Z": ["X", "Y"]}))
    assert not (tmp_path / "destino.csv").exists()


def test_csv_limpio_no_representable_sugiere_utf8(tmp_path: Path) -> None:
    with pytest.raises(ConfiguracionInvalida, match="UTF-8"):
        _csv_limpio(tmp_path, b"A,B\n1,x\n", "cp1252", ",", ["A", "B"], pl.DataFrame({"B": ["漢"]}))


def test_csv_limpio_utf16_conserva_codificacion(tmp_path: Path) -> None:
    original = "A\tB\r\n1\t x \r\n".encode("utf-16")
    resultado = _csv_limpio(
        tmp_path, original, "utf-16", "\t", ["A", "B"], pl.DataFrame({"B": ["X"]})
    )
    assert resultado.decode("utf-16") == "A\tB\r\n1\tX\r\n"


@pytest.mark.parametrize("encabezado", [b"\n", b"\r\n\r\n\n"])
def test_csv_limpio_con_lineas_vacias_antes_de_la_cabecera(
    tmp_path: Path, encabezado: bytes
) -> None:
    original = encabezado + b"A,B\n1, x \n"
    ruta = tmp_path / "origen.csv"
    ruta.write_bytes(original)
    sesion = leer_csv(ruta)
    assert sesion.datos.shape == (1, 2)  # el lector real lo acepta
    resultado = _csv_limpio(
        tmp_path,
        original,
        "utf-8",
        ",",
        list(sesion.datos.columns),
        pl.DataFrame({"B": ["X"]}),
        fila_cabecera=sesion.fila_cabecera,
    )
    assert resultado == encabezado + b"A,B\n1,X\n"
    ruta.write_bytes(resultado)
    assert leer_csv(ruta).datos.rows() == [("1", "X")]


def test_csv_limpio_con_lineas_vacias_intermedias_sigue_cuadrando(tmp_path: Path) -> None:
    original = b"A,B\n1, x \n\n2, y \n"
    ruta = tmp_path / "origen.csv"
    ruta.write_bytes(original)
    sesion = leer_csv(ruta)
    assert sesion.datos.height == 3  # el lector cuenta la vacía como fila
    resultado = _csv_limpio(
        tmp_path,
        original,
        "utf-8",
        ",",
        list(sesion.datos.columns),
        pl.DataFrame({"B": ["X", None, "Y"]}),
    )
    assert resultado == b"A,B\n1,X\n,\n2,Y\n"
    ruta.write_bytes(resultado)
    assert leer_csv(ruta).datos.height == 3


def test_csv_limpio_con_bom_y_lineas_vacias_antes_de_la_cabecera(tmp_path: Path) -> None:
    """El BOM va primero y después las líneas vacías: todo se conserva."""
    original = b"\xef\xbb\xbf\r\n\r\nNOMBRE,CIUDAD\r\n1,  x\r\n"
    resultado = _csv_limpio(
        tmp_path,
        original,
        "utf-8-sig",
        ",",
        ["NOMBRE", "CIUDAD"],
        pl.DataFrame({"CIUDAD": ["X"]}),
        fila_cabecera=3,
    )
    assert resultado == b"\xef\xbb\xbf\r\n\r\nNOMBRE,CIUDAD\r\n1,X\r\n"


@pytest.mark.parametrize(
    ("original", "esperado"),
    [
        (b"\r\n\nA,B\nx, y \n", b"\r\n\nA,B\nx,Y\n"),
        (b"\n\r\nA,B\r\nx, y \r\n", b"\n\r\nA,B\r\nx,Y\r\n"),
    ],
)
def test_csv_limpio_el_final_de_linea_es_el_de_la_primera_linea_con_datos(
    tmp_path: Path, original: bytes, esperado: bytes
) -> None:
    resultado = _csv_limpio(
        tmp_path, original, "utf-8", ",", ["A", "B"], pl.DataFrame({"B": ["Y"]}), fila_cabecera=3
    )
    assert resultado == esperado


@pytest.mark.parametrize(
    ("contenido", "codificacion"),
    [
        (b"A,B\nx,\xe9\n", "utf-8"),
        (b"A,B\nx,\xff\xfe\xfd\n", "utf-8-sig"),
        (b"A,B\nx,\x81\n", "cp1252"),
    ],
)
def test_csv_limpio_que_no_se_puede_decodificar_da_archivo_corrupto(
    tmp_path: Path, contenido: bytes, codificacion: str
) -> None:
    origen = tmp_path / "origen.csv"
    origen.write_bytes(contenido)
    destino = tmp_path / "destino.csv"
    with pytest.raises(ArchivoCorrupto) as error:
        salida.escribir_csv_limpio(
            origen, codificacion, ",", ["A", "B"], pl.DataFrame({"B": ["Y"]}), destino
        )
    assert "codificación" in error.value.mensaje
    assert not destino.exists()


# --- Escritor de Rust frente al de respaldo (xlsxwriter) ----------------------


def _iguales(a: object, b: object) -> bool:
    """Igualdad de lo leído: decimales a 1 ULP y entero igual a decimal si valen lo mismo."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, int | float) and isinstance(b, int | float):
        return a == b or math.isclose(a, b, rel_tol=2**-52, abs_tol=0.0)
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_iguales(a[k], b[k]) for k in a)
    if isinstance(a, list | tuple) and isinstance(b, list | tuple):
        return len(a) == len(b) and all(_iguales(x, y) for x, y in zip(a, b, strict=True))
    return a == b


def _leer_todo(ruta: Path) -> dict[str, dict[str, object]]:
    """Por hoja: valores, tipos, formato de cabecera, paneles, filtro, anchos y rellenos."""
    libro = openpyxl.load_workbook(ruta)
    resultado: dict[str, dict[str, object]] = {}
    for hoja in libro.worksheets:
        celdas = []
        for fila in hoja.iter_rows():
            for celda in fila:
                if celda.row == 1:
                    formato: object = (
                        celda.font.b,
                        celda.fill.fgColor.rgb,
                        celda.border.left.style,
                        celda.border.top.style,
                    )
                else:
                    formato = (celda.fill.fgColor.rgb, celda.number_format)
                celdas.append((celda.coordinate, celda.value, celda.data_type, formato))
        resultado[hoja.title] = {
            "celdas": celdas,
            "paneles": hoja.freeze_panes,
            "filtro": hoja.auto_filter.ref,
            "anchos": {
                letra: round(dim.width, 2) for letra, dim in sorted(hoja.column_dimensions.items())
            },
            "dimensiones": hoja.dimensions,
        }
    return resultado


def _comparar_libros(a: Path, b: Path) -> None:
    libro_a, libro_b = _leer_todo(a), _leer_todo(b)
    assert libro_a.keys() == libro_b.keys()
    for nombre in libro_a:
        assert _iguales(libro_a[nombre], libro_b[nombre]), nombre


def _rust_o_saltar() -> None:
    if salida._cruce_xlsx is None:
        pytest.skip("cruce_xlsx no está instalado: construir_rust.ps1")


@pytest.fixture
def escritores(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., tuple[Path, Path]]:
    """Escribe el mismo caso con Rust y, forzado, con xlsxwriter; devuelve las dos rutas."""
    _rust_o_saltar()
    modulo = salida._cruce_xlsx

    def escribir_los_dos(
        hojas: list[tuple[str, pl.DataFrame]], columna_grupo: str | None = None
    ) -> tuple[Path, Path]:
        rust, respaldo = tmp_path / "rust.xlsx", tmp_path / "respaldo.xlsx"
        for ruta, motor in ((rust, modulo), (respaldo, None)):
            monkeypatch.setattr(salida, "_cruce_xlsx", motor)
            preparadas = [salida._preparar_hoja(n, m, columna_grupo) for n, m in hojas]
            salida._escribir_hojas(ruta, preparadas)
        return rust, respaldo

    return escribir_los_dos


def _caso_tipos() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "ENTERO": [1, None, -3, 2**40],
            "SIN_SIGNO": pl.Series([1, 2, None, 255], dtype=pl.UInt8),
            "DECIMAL": [1.5, None, -0.1, 1e300],
            "LOGICO": [True, False, None, True],
            "TEXTO": ["a", None, "", "ñandú"],
            "FECHA": [date(2026, 1, 5), None, date(1999, 12, 31), date(2000, 2, 29)],
            "MOMENTO": [datetime(2026, 1, 5, 13, 30, 5), None, datetime(1999, 12, 31), None],
        }
    )


def _caso_textos_raros() -> pl.DataFrame:
    return pl.DataFrame(
        {"TEXTO": ["\x0b", "_x0041_", "😀", "=1+1", "#N/A", "+1", "-1", "-1.5", "@x", "\tz"]}
    )


def _caso_grupo() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "GRUPO": ["a", "a", None, "b", "b", "b", None, "c"],
            "VALOR": [1, 2, 3, None, 5, 6, 7, 8],
            "TEXTO": ["x", None, "", "y", "z", "w", "v", "u"],
            "FECHA": [date(2026, 1, d) for d in range(1, 9)],
            "MOMENTO": [datetime(2026, 1, d, 8) for d in range(1, 9)],
        }
    )


def _caso_varios_trozos() -> pl.DataFrame:
    trozos = [
        pl.DataFrame({"GRUPO": ["a", "a", "b"], "V": [1, 2, 3]}),
        pl.DataFrame({"GRUPO": ["b", "b", "c"], "V": [4, 5, 6]}),
        pl.DataFrame({"GRUPO": ["c", "d", "d"], "V": [7, 8, 9]}),
    ]
    marco = pl.concat(trozos, rechunk=False)
    assert marco.n_chunks() > 1
    return marco


def _caso_sin_filas() -> pl.DataFrame:
    return pl.DataFrame(schema={"A": pl.Int64, "B": pl.String})


def _caso_columna_nula() -> pl.DataFrame:
    return pl.DataFrame({"A": [None, None], "B": [1, 2]})


@pytest.mark.parametrize(
    ("construir", "grupo"),
    [
        pytest.param(_caso_tipos, None, id="tipos"),
        pytest.param(_caso_tipos, "TEXTO", id="tipos_grupo_texto"),
        pytest.param(_caso_tipos, "FECHA", id="tipos_grupo_fecha"),
        pytest.param(_caso_textos_raros, None, id="textos_raros"),
        pytest.param(_caso_textos_raros, "TEXTO", id="textos_raros_sombreados"),
        pytest.param(_caso_grupo, "GRUPO", id="grupo_con_nulos"),
        pytest.param(_caso_varios_trozos, "GRUPO", id="varios_trozos"),
        pytest.param(_caso_sin_filas, None, id="sin_filas"),
        pytest.param(_caso_sin_filas, "A", id="sin_filas_con_grupo"),
        pytest.param(_caso_columna_nula, None, id="columna_nula"),
        pytest.param(_caso_columna_nula, "A", id="columna_nula_grupo"),
        pytest.param(pl.DataFrame, None, id="sin_columnas"),
    ],
)
def test_rust_y_xlsxwriter_dan_el_mismo_libro(
    escritores: Callable[..., tuple[Path, Path]],
    construir: Callable[[], pl.DataFrame],
    grupo: str | None,
) -> None:
    rust, respaldo = escritores([("Hoja", construir())], grupo)
    _comparar_libros(rust, respaldo)


def test_rust_y_xlsxwriter_cortan_igual_un_texto_largo(
    escritores: Callable[..., tuple[Path, Path]],
) -> None:
    rust, respaldo = escritores([("Hoja", pl.DataFrame({"T": ["a" * 40_000]}))], None)
    for ruta in (rust, respaldo):
        valor = openpyxl.load_workbook(ruta).active["A2"].value
        assert valor == "a" * 32_767


def test_rust_conserva_la_fila_tras_un_texto_largo(tmp_path: Path) -> None:
    _rust_o_saltar()
    ruta = tmp_path / "largo.xlsx"
    salida.escribir_xlsx(pl.DataFrame({"T": ["a" * 40_000], "U": ["despues"]}), ruta)
    hoja = openpyxl.load_workbook(ruta).active
    assert hoja["A2"].value == "a" * 32_767
    assert hoja["B2"].value == "despues"


def test_libro_de_varias_hojas_igual_por_las_dos_vias(
    escritores: Callable[..., tuple[Path, Path]],
) -> None:
    rust, respaldo = escritores(
        [("Uno", _caso_tipos()), ("Dos", _caso_textos_raros()), ("Tres", _caso_sin_filas())]
    )
    _comparar_libros(rust, respaldo)


def test_escribir_libro_xlsx_pasa_por_el_escritor(tmp_path: Path) -> None:
    ruta = salida.escribir_libro_xlsx(
        [("Uno", _caso_tipos()), ("Dos", _caso_grupo())], tmp_path / "l.xlsx"
    )
    assert [h.title for h in openpyxl.load_workbook(ruta).worksheets] == ["Uno", "Dos"]


def test_sin_modulo_escribe_con_xlsxwriter_y_avisa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(salida, "_cruce_xlsx", None)
    monkeypatch.setattr(salida, "_MOTIVOS_AVISADOS", set())
    marco = pl.DataFrame({"SECRETA": ["valor-privado"]})
    with caplog.at_level(logging.WARNING, logger=salida.logger.name):
        salida.escribir_xlsx(marco, tmp_path / "a.xlsx")
        salida.escribir_xlsx(marco, tmp_path / "b.xlsx")
    assert (tmp_path / "a.xlsx").exists()
    assert [r.getMessage() for r in caplog.records] == ["escritor xlsx de respaldo: no instalado"]
    assert "SECRETA" not in caplog.text
    assert "valor-privado" not in caplog.text


def test_tipo_no_admitido_cae_al_respaldo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _rust_o_saltar()
    monkeypatch.setattr(salida, "_MOTIVOS_AVISADOS", set())
    marco = pl.DataFrame({"D": pl.Series([timedelta(seconds=5)], dtype=pl.Duration)})
    with caplog.at_level(logging.WARNING, logger=salida.logger.name):
        salida.escribir_xlsx(marco, tmp_path / "d.xlsx")
    assert (tmp_path / "d.xlsx").exists()
    assert "escritor xlsx de respaldo: tipo no admitido: duration[µs]" in caplog.text


def test_decimal_no_finito_hace_lo_de_hoy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _rust_o_saltar()
    marco = pl.DataFrame({"X": [float("nan")]})
    modulo = salida._cruce_xlsx
    monkeypatch.setattr(salida, "_cruce_xlsx", None)
    with pytest.raises(Exception) as esperado:
        salida.escribir_xlsx(marco, tmp_path / "sin.xlsx")
    monkeypatch.setattr(salida, "_cruce_xlsx", modulo)
    with pytest.raises(type(esperado.value)):
        salida.escribir_xlsx(marco, tmp_path / "con.xlsx")


def test_error_a_mitad_no_deja_archivo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _rust_o_saltar()
    llamadas: list[str] = []
    original = salida._escribir_con_xlsxwriter

    def espia(ruta: Path, hojas: list[salida.HojaPreparada]) -> None:
        llamadas.append("respaldo")
        original(ruta, hojas)

    monkeypatch.setattr(salida, "_escribir_con_xlsxwriter", espia)
    ruta = tmp_path / "no_existe" / "a.xlsx"
    with pytest.raises(OSError):
        salida.escribir_xlsx(pl.DataFrame({"A": [1]}), ruta)
    assert not ruta.exists()
    assert not ruta.with_name("a.xlsx.parcial").exists()
    assert llamadas == []


def test_el_libro_de_rust_lo_abre_openpyxl_para_reglas(tmp_path: Path) -> None:
    _rust_o_saltar()
    ruta = tmp_path / "r.xlsx"
    salida.escribir_xlsx(_caso_grupo(), ruta, columna_grupo="GRUPO")
    openpyxl.load_workbook(ruta).save(tmp_path / "copia.xlsx")
    assert (tmp_path / "copia.xlsx").exists()


@pytest.mark.parametrize("salto", ["\r\n", "\n"])
@pytest.mark.parametrize("codificacion", ["utf-8", "utf-8-sig", "cp1252", "utf-16"])
def test_csv_limpio_deja_igual_lo_de_encima(tmp_path: Path, codificacion: str, salto: str) -> None:
    """Título, línea vacía y una celda con un salto dentro: los mismos bytes."""
    encima = f'PADRÓN; 2026{salto}{salto}"Corte:{salto}enero";"=1+1"{salto}  {salto}'
    tabla = f"CLAVE;NOMBRE;CIUDAD;{salto}1; josé ;León;{salto}2;ana;Mérida;{salto}"
    origen, destino = tmp_path / "a.csv", tmp_path / "b.csv"
    origen.write_bytes((encima + tabla).encode(codificacion))
    leido = leer_csv(origen)
    assert leido.fila_cabecera == 5
    salida.escribir_csv_limpio(
        origen,
        codificacion,
        ";",
        leido.datos.columns,
        pl.DataFrame({"NOMBRE": ["JOSÉ", "ANA"]}),
        destino,
        fila_cabecera=5,
    )
    esperado = encima + tabla.replace(" josé ", "JOSÉ").replace("ana", "ANA")
    assert destino.read_bytes() == esperado.encode(codificacion)


def test_csv_limpio_con_los_nombres_en_otra_fila_no_escribe(tmp_path: Path) -> None:
    origen, destino = tmp_path / "a.csv", tmp_path / "b.csv"
    origen.write_text("PADRÓN\n\nA,B,C\n1,x,y\n", encoding="utf-8")
    for fila in (1, 2, 4, 9):
        with pytest.raises((ConfiguracionInvalida, ArchivoCorrupto)):
            salida.escribir_csv_limpio(
                origen,
                "utf-8",
                ",",
                ["A", "B", "C"],
                pl.DataFrame({"B": ["X"]}),
                destino,
                fila_cabecera=fila,
            )
        assert not destino.exists()


# --- Con varios datos ---------------------------------------------------------


def test_construir_resultado_con_varios_datos() -> None:
    a = pl.DataFrame(
        {
            "NOMBRE": ["ANA RUIZ", "LUIS GIL", "ROSA"],
            "=1+1": ["CENTRO", None, "SUR"],
            "DATOS_COMPARADOS": ["x", "y", "z"],
        }
    )
    b = pl.DataFrame(
        {"NOMBRE": ["ANA RUIZ", "LUIS GIL"], "PARECIDO_NOMBRE": ["1", "2"], "ZONA": ["CENTRO"] * 2}
    )
    tabla = ejecutar_cruce_varios(
        [a["NOMBRE"], a["=1+1"].fill_null("")], [b["NOMBRE"], b["ZONA"]], [4, 2]
    ).tabla
    resultado = salida.construir_resultado(
        a,
        b,
        tabla.with_columns(pl.lit(None, dtype=pl.String).alias("revision")),
        ["DATOS_COMPARADOS"],
        ["PARECIDO_NOMBRE"],
        con_revision=True,
        nombres_datos=["NOMBRE", "=1+1"],
    )
    assert resultado.columns == [
        "A_DATOS_COMPARADOS",
        "B_PARECIDO_NOMBRE",
        "PUNTUACION",
        "ESTADO",
        "VALOR_COMPARADO_B",
        "PARECIDO_NOMBRE",
        "PARECIDO_=1+1",
        "DATOS_COMPARADOS",
        "REVISION",
    ]
    assert resultado.select(pl.nth(5, 6, 7)).rows() == [
        (100, 100, "2 de 2"),
        (100, None, "1 de 2"),
        (None, None, None),
    ]

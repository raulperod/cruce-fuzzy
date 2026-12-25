"""Pruebas de lectura de CSV y Excel."""

from __future__ import annotations

import codecs
import datetime as dt
from pathlib import Path
from typing import Any

import fastexcel
import pytest

from config import ajustes
from errores import (
    ArchivoCorrupto,
    ArchivoDemasiadoGrande,
    ArchivoVacio,
    ColumnaInexistente,
    ConfiguracionInvalida,
    DemasiadasColumnas,
    FormatoNoSoportado,
    HojaDemasiadoGrande,
    HojaInexistente,
)
from servicios import lectura_archivos as lectura
from servicios.comprobacion_excel import verificar_expansion_razonable
from tests.conftest import con_titulo, crear_xlsx, escribir_csv

FILAS = [
    ["NOMBRE", "CLAVE", "MUNICIPIO"],
    ["José Pérez Muñoz", "007", "Cuauhtémoc"],
    ["María-José Núñez", "042", "Álvaro Obregón"],
]


# --- CSV: codificaciones ---------------------------------------------------


def test_csv_utf8_con_acentos(carpeta: Path) -> None:
    ruta = escribir_csv(carpeta / "a.csv", FILAS)
    resultado = lectura.leer_archivo(ruta)

    assert resultado.codificacion == "utf-8"
    assert resultado.delimitador == ","
    assert resultado.datos.height == 2
    assert resultado.datos.columns == ["NOMBRE", "CLAVE", "MUNICIPIO"]
    assert resultado.datos.row(0)[0] == "José Pérez Muñoz"


def test_csv_utf8_con_bom(carpeta: Path) -> None:
    ruta = escribir_csv(carpeta / "a.csv", FILAS, bom=codecs.BOM_UTF8)
    resultado = lectura.leer_archivo(ruta)

    assert resultado.codificacion == "utf-8-sig"
    assert resultado.datos.columns[0] == "NOMBRE"  # el BOM no contamina la cabecera


def test_csv_cp1252(carpeta: Path) -> None:
    ruta = escribir_csv(carpeta / "a.csv", FILAS, codificacion="cp1252")
    resultado = lectura.leer_archivo(ruta)

    assert resultado.codificacion == "cp1252"
    assert resultado.datos.row(0)[0] == "José Pérez Muñoz"


def test_csv_latin1_con_byte_invalido_en_cp1252(carpeta: Path) -> None:
    # 0x81 no existe en cp1252 pero sí en latin-1: obliga a caer al último recurso.
    ruta = carpeta / "a.csv"
    ruta.write_bytes(b"NOMBRE,CLAVE\nJOS\xc9 \x81,007\n")
    resultado = lectura.leer_archivo(ruta)

    assert resultado.codificacion == "latin-1"
    assert resultado.datos.row(0)[0].startswith("JOSÉ")


# --- CSV: delimitadores -----------------------------------------------------


@pytest.mark.parametrize("delimitador", [",", ";", "\t", "|"])
def test_csv_delimitadores(carpeta: Path, delimitador: str) -> None:
    ruta = escribir_csv(carpeta / "a.csv", FILAS, delimitador=delimitador)
    resultado = lectura.leer_archivo(ruta)

    assert resultado.delimitador == delimitador
    assert resultado.datos.columns == ["NOMBRE", "CLAVE", "MUNICIPIO"]
    assert resultado.datos.height == 2


def test_csv_campo_entrecomillado_con_coma(carpeta: Path) -> None:
    filas = [["NOMBRE", "DOMICILIO"], ["Ana", "Calle 5, num 3"], ["Luis", "Av. Juárez, 12"]]
    ruta = escribir_csv(carpeta / "a.csv", filas, delimitador=";")
    resultado = lectura.leer_archivo(ruta)

    assert resultado.delimitador == ";"
    assert resultado.datos.row(0)[1] == "Calle 5, num 3"


def test_csv_conserva_ceros_a_la_izquierda(carpeta: Path) -> None:
    ruta = escribir_csv(carpeta / "a.csv", FILAS)
    resultado = lectura.leer_archivo(ruta)

    assert resultado.datos.row(0)[1] == "007"


# --- CSV: errores y cabeceras ----------------------------------------------


def test_csv_vacio(carpeta: Path) -> None:
    ruta = carpeta / "a.csv"
    ruta.write_bytes(b"")
    with pytest.raises(ArchivoVacio):
        lectura.leer_archivo(ruta)


def test_csv_solo_cabecera(carpeta: Path) -> None:
    ruta = escribir_csv(carpeta / "a.csv", [FILAS[0]])
    with pytest.raises(ArchivoVacio) as error:
        lectura.leer_archivo(ruta)
    assert "ninguna fila" in error.value.mensaje


def test_csv_cabeceras_duplicadas_se_renombran(carpeta: Path) -> None:
    filas = [["NOMBRE", "NOMBRE", "CLAVE"], ["Ana", "Ana María", "1"]]
    ruta = escribir_csv(carpeta / "a.csv", filas)
    resultado = lectura.leer_archivo(ruta)

    assert resultado.datos.columns == ["NOMBRE", "NOMBRE_2", "CLAVE"]
    assert resultado.datos.row(0) == ("Ana", "Ana María", "1")
    assert resultado.avisos and "renombraron" in resultado.avisos[0]


def test_cabecera_vacia_recibe_nombre(carpeta: Path) -> None:
    finales, renombradas = lectura.sanear_cabeceras(["NOMBRE", "  ", "NOMBRE"])
    assert finales == ["NOMBRE", "columna_2", "NOMBRE_2"]
    assert len(renombradas) == 2


def test_extension_no_coincide_con_contenido(carpeta: Path) -> None:
    origen = crear_xlsx(carpeta / "libro.xlsx", {"Hoja1": FILAS})
    disfrazado = carpeta / "disfrazado.csv"
    disfrazado.write_bytes(origen.read_bytes())

    with pytest.raises(FormatoNoSoportado) as error:
        lectura.leer_archivo(disfrazado)
    assert "no corresponde a su extensión" in error.value.mensaje


def test_extension_no_admitida(carpeta: Path) -> None:
    ruta = carpeta / "datos.txt"
    ruta.write_text("NOMBRE,CLAVE\nAna,1\n", encoding="utf-8")
    with pytest.raises(FormatoNoSoportado):
        lectura.leer_archivo(ruta)


# --- Excel ------------------------------------------------------------------


def test_excel_varias_hojas(carpeta: Path) -> None:
    ruta = crear_xlsx(
        carpeta / "libro.xlsx",
        {"Padrón": FILAS, "Bajas": [["CLAVE", "MOTIVO"], ["007", "Duplicado"]]},
    )

    primera = lectura.leer_archivo(ruta)
    assert primera.hojas == ("Padrón", "Bajas")
    assert primera.hoja_activa == "Padrón"
    assert primera.datos.height == 2

    segunda = lectura.leer_archivo(ruta, hoja="Bajas")
    assert segunda.hoja_activa == "Bajas"
    assert segunda.datos.columns == ["CLAVE", "MOTIVO"]


def test_excel_listar_hojas(carpeta: Path) -> None:
    ruta = crear_xlsx(carpeta / "libro.xlsx", {"Uno": FILAS, "Dos": FILAS})
    assert lectura.listar_hojas(ruta) == ("Uno", "Dos")


def test_excel_hoja_inexistente(carpeta: Path) -> None:
    ruta = crear_xlsx(carpeta / "libro.xlsx", {"Hoja1": FILAS})
    with pytest.raises(HojaInexistente) as error:
        lectura.leer_archivo(ruta, hoja="Inventada")
    assert "no existe" in error.value.mensaje


def test_excel_cabeceras_duplicadas(carpeta: Path) -> None:
    filas = [["NOMBRE", "NOMBRE"], ["Ana", "Ana María"]]
    ruta = crear_xlsx(carpeta / "libro.xlsx", {"Hoja1": filas})
    resultado = lectura.leer_archivo(ruta)

    # Misma convención que en CSV, no la de fastexcel ("NOMBRE_1").
    assert resultado.datos.columns == ["NOMBRE", "NOMBRE_2"]
    assert resultado.datos.row(0) == ("Ana", "Ana María")


def test_excel_conserva_tipos_nativos(carpeta: Path) -> None:
    filas = [["CLAVE", "IMPORTE"], ["007", 1234.5]]
    ruta = crear_xlsx(carpeta / "libro.xlsx", {"Hoja1": filas})
    resultado = lectura.leer_archivo(ruta)

    assert resultado.datos.row(0) == ("007", 1234.5)


def test_excel_corrupto(carpeta: Path) -> None:
    ruta = carpeta / "roto.xlsx"
    ruta.write_bytes(b"PK\x03\x04" + b"basura sin estructura" * 10)
    with pytest.raises(ArchivoCorrupto):
        lectura.leer_archivo(ruta)


# --- Presentación -----------------------------------------------------------


def test_vista_previa_y_columnas(carpeta: Path) -> None:
    ruta = escribir_csv(carpeta / "a.csv", FILAS)
    marco = lectura.leer_archivo(ruta).datos

    previa = lectura.vista_previa(marco, filas=1)
    assert previa["columnas"] == ["NOMBRE", "CLAVE", "MUNICIPIO"]
    assert previa["filas"] == [["José Pérez Muñoz", "007", "Cuauhtémoc"]]

    columnas = lectura.describir_columnas(marco)
    assert columnas[0]["nombre"] == "NOMBRE"
    assert columnas[0]["no_nulos"] == 2


def test_perfil_columna(carpeta: Path) -> None:
    filas = [["NOMBRE"], ["Ana"], ["Ana"], [""], ["Luis"]]
    ruta = escribir_csv(carpeta / "a.csv", filas)
    marco = lectura.leer_archivo(ruta).datos

    perfil = lectura.perfil_columna(marco, "NOMBRE")
    assert perfil["total"] == 4
    assert perfil["no_nulos"] == 3
    assert perfil["vacios"] == 1
    assert perfil["unicos"] == 2
    assert perfil["ejemplos"] == ["Ana", "Luis"]


def test_perfil_columna_inexistente(carpeta: Path) -> None:
    ruta = escribir_csv(carpeta / "a.csv", FILAS)
    marco = lectura.leer_archivo(ruta).datos
    with pytest.raises(ColumnaInexistente):
        lectura.perfil_columna(marco, "NO_EXISTE")


def test_parquet_ida_y_vuelta(carpeta: Path) -> None:
    ruta = escribir_csv(carpeta / "a.csv", FILAS)
    marco = lectura.leer_archivo(ruta).datos
    destino = carpeta / "a.parquet"

    lectura.guardar_parquet(marco, destino)
    assert lectura.leer_parquet(destino).equals(marco)


def test_rechaza_un_xlsx_que_se_expande_demasiado(carpeta: Path) -> None:
    """Un .xlsx es un zip: el límite de subida no acota lo que ocupa expandido."""
    import zipfile

    ruta = carpeta / "bomba.xlsx"
    with zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED) as comprimido:
        comprimido.writestr("relleno.bin", b"\0" * (2 * 1024 * 1024))

    # Cabe de sobra con el tope real, pero no con uno de 1 MB.
    verificar_expansion_razonable(ruta, maximo=1_073_741_824)
    with pytest.raises(ArchivoDemasiadoGrande) as error:
        verificar_expansion_razonable(ruta, maximo=1024 * 1024)
    assert "descomprimido" in error.value.mensaje


def test_la_expansion_no_afecta_a_los_csv(carpeta: Path) -> None:
    ruta = escribir_csv(carpeta / "a.csv", FILAS)
    verificar_expansion_razonable(ruta, maximo=1)  # no es un zip: no aplica


# --- Cabeceras repetidas: coste lineal ----------------------------------------


def _sanear_como_antes(nombres: list[str]) -> tuple[list[str], list[tuple[str, str]]]:
    """El algoritmo de antes, copiado tal cual como referencia: probaba los sufijos
    desde ``_2`` para cada repetido (unas N²/2 vueltas con N nombres iguales)."""
    finales: list[str] = []
    renombradas: list[tuple[str, str]] = []
    usados: set[str] = set()
    for posicion, original in enumerate(nombres, start=1):
        limpio = (original or "").strip()
        if not limpio or limpio.startswith("__UNNAMED__"):
            limpio = f"columna_{posicion}"
        candidato = limpio
        sufijo = 1
        while candidato in usados:
            sufijo += 1
            candidato = f"{limpio}_{sufijo}"
        usados.add(candidato)
        if candidato != (original or ""):
            renombradas.append((original or "", candidato))
        finales.append(candidato)
    return finales, renombradas


@pytest.mark.parametrize(
    "nombres",
    [
        ["a", "a", "a"],
        ["a", "a_2", "a", "a"],
        ["a", "a", "a_2", "a", "a_3", "a"],
        ["a_2", "a", "a", "a_2", "a_2"],
        ["a", "a", "a_2", "a_2", "a_2_2", "a_2"],
        [" a ", "a", "", "  ", "columna_3", "__UNNAMED__1", "columna_6", "a"],
        ["columna_2", "", "", "columna_2"],
        ["x", "y", "x", "y", "x_2", "y_3", "x", "y"],
        ["a"] * 20 + ["a_5", "a_25", "a"] + ["a"] * 10,
    ],
)
def test_sanear_cabeceras_da_lo_mismo_que_antes(nombres: list[str]) -> None:
    """Mismos nombres finales y mismas parejas renombradas, también cuando ya hay una
    columna «a_2» antes o después de las repetidas."""
    assert lectura.sanear_cabeceras(nombres) == _sanear_como_antes(nombres)


def test_sanear_cabeceras_da_lo_mismo_que_antes_al_azar() -> None:
    import random

    generador = random.Random(1234)
    piezas = ["a", "a_2", "a_3", "a_2_2", "b", "b_2", "", " ", "columna_4", "a_10"]
    for _ in range(300):
        nombres = [generador.choice(piezas) for _ in range(generador.randint(1, 40))]
        assert lectura.sanear_cabeceras(nombres) == _sanear_como_antes(nombres)


def test_sanear_cabeceras_repetidas_es_lineal() -> None:
    """Con 50 000 nombres iguales el algoritmo de antes daba unos 1 250 millones de
    vueltas; una cabecera «a,a,a,…» de 256 KB ocupaba un hilo durante horas."""
    import time

    inicio = time.perf_counter()
    finales, renombradas = lectura.sanear_cabeceras(["a"] * 50_000)
    assert time.perf_counter() - inicio < 2
    assert finales[:3] == ["a", "a_2", "a_3"]
    assert finales[-1] == "a_50000"
    assert len(set(finales)) == 50_000
    assert len(renombradas) == 49_999


# --- Tope de columnas ---------------------------------------------------------


def _csv_ancho(ruta: Path, columnas: int) -> Path:
    cabecera = [f"c{numero}" for numero in range(columnas)]
    return escribir_csv(ruta, [cabecera, ["1"] * columnas])


def test_csv_con_demasiadas_columnas(carpeta: Path) -> None:
    ruta = _csv_ancho(carpeta / "ancho.csv", ajustes.max_columnas_archivo + 1)
    with pytest.raises(DemasiadasColumnas) as error:
        lectura.leer_archivo(ruta)
    assert error.value.codigo == "DEMASIADAS_COLUMNAS"
    assert "16 385 columnas" in error.value.mensaje
    assert "16 384" in error.value.mensaje


def test_csv_en_el_tope_de_columnas_se_lee(carpeta: Path) -> None:
    ruta = _csv_ancho(carpeta / "ancho.csv", ajustes.max_columnas_archivo)
    assert lectura.leer_archivo(ruta).datos.width == 16_384


def test_el_tope_de_columnas_se_mira_antes_de_leer(
    carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Se cuenta la cabecera de la muestra: polars no llega a leer el archivo."""
    monkeypatch.setattr(ajustes, "max_columnas_archivo", 3)

    def no_debe_leer(*_: object, **__: object) -> None:
        raise AssertionError("se leyó el CSV entero antes de comprobar las columnas")

    monkeypatch.setattr(lectura.pl, "read_csv", no_debe_leer)
    with pytest.raises(DemasiadasColumnas, match="4 columnas"):
        lectura.leer_archivo(_csv_ancho(carpeta / "ancho.csv", 4))


def test_csv_con_la_cabecera_mas_larga_que_la_muestra(
    carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Una primera fila de más de 256 KB no se puede contar sin leerla entera: se
    rechaza aunque el tope de columnas fuera mucho mayor."""
    monkeypatch.setattr(ajustes, "max_columnas_archivo", 1_000_000)
    ruta = carpeta / "a.csv"
    ruta.write_bytes(b",".join([b"a"] * 150_000) + b"\n" + b",".join([b"1"] * 150_000) + b"\n")
    with pytest.raises(DemasiadasColumnas, match="256 KB"):
        lectura.leer_archivo(ruta)


def test_csv_con_un_campo_de_cabecera_enorme(carpeta: Path) -> None:
    """Un solo nombre de 200 KB pasa del límite de campo del módulo csv."""
    ruta = carpeta / "a.csv"
    ruta.write_bytes(b"x" * 200_000 + b",b\n1,2\n")
    with pytest.raises(DemasiadasColumnas, match="demasiado larga"):
        lectura.leer_archivo(ruta)


def test_cabecera_que_termina_justo_al_final_de_la_muestra_se_lee(carpeta: Path) -> None:
    """La primera fila termina en el último byte de la muestra y el archivo sigue: cabe."""
    nombres = [f"columna_larga_{numero:06d}" for numero in range(12_000)]
    cabecera = ",".join(nombres)
    relleno = lectura.BYTES_MUESTRA - 1 - len(cabecera)
    nombres[-1] += "x" * relleno
    linea = (",".join(nombres) + "\n").encode()
    assert len(linea) == lectura.BYTES_MUESTRA
    ruta = carpeta / "a.csv"
    ruta.write_bytes(linea + b",".join([b"1"] * 12_000) + b"\n")
    resultado = lectura.leer_archivo(ruta)
    assert resultado.datos.width == 12_000
    assert resultado.datos.height == 1


def test_csv_pequeno_con_la_cabecera_sin_salto_no_es_demasiado_ancho(carpeta: Path) -> None:
    """Si la muestra es el archivo entero, la cabecera no necesita salto de línea: un
    archivo de una sola línea sigue siendo «sin filas», no «demasiadas columnas»."""
    ruta = carpeta / "a.csv"
    ruta.write_bytes(b"A,B")
    with pytest.raises(ArchivoVacio):
        lectura.leer_archivo(ruta)


def test_excel_con_demasiadas_columnas(carpeta: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Excel ya no admite más de 16 384, pero el tope y el mensaje son los del ajuste."""
    monkeypatch.setattr(ajustes, "max_columnas_archivo", 2)
    ruta = crear_xlsx(carpeta / "a.xlsx", {"Hoja1": FILAS})
    with pytest.raises(DemasiadasColumnas, match="3 columnas"):
        lectura.leer_archivo(ruta)


# --- Una sola lectura del .xlsx cuando la cabecera no tiene nada raro --------------

_CABECERAS_RARAS: list[list[Any]] = [
    ["Nombre", "Folio", "CURP"],
    ["Nombre", " Folio ", "  "],
    ["Nombre", "Nombre", "Nombre"],
    ["Nombre", None, "Folio"],
    ["x_1", "x", "x_2"],
    [2026, 2026.5, "2026"],
    [True, False, "true"],
    [dt.datetime(2026, 1, 2), dt.date(2026, 3, 4), dt.time(12, 30)],
    ["1e3", "nan", "inf"],
    ["__UNNAMED__0", "dato", "Línea\nnueva"],
    ["#N/A", "=SUMA(A1)", "Ñandú"],
]


@pytest.mark.parametrize("cabecera", _CABECERAS_RARAS)
def test_una_sola_lectura_da_lo_mismo_que_dos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cabecera: list[Any]
) -> None:
    """Leer la cabecera aparte analizaba la hoja entera otra vez (casi la mitad de lo
    que tardaba subir un .xlsx). Ahora sólo se hace si un nombre parece cambiado por
    fastexcel, y el resultado tiene que ser el de leerla siempre."""
    from openpyxl import Workbook

    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    for columna, valor in enumerate(cabecera, start=1):
        hoja.cell(row=1, column=columna, value=valor)
        hoja.cell(row=2, column=columna, value=f"v{columna}")
        hoja.cell(row=3, column=columna, value=columna)
    ruta = tmp_path / "cabecera.xlsx"
    libro.save(ruta)

    una = lectura.leer_excel(ruta)
    monkeypatch.setattr(lectura, "_nombres_dudosos", lambda nombres: True)
    dos = lectura.leer_excel(ruta)
    assert una.datos.columns == dos.datos.columns
    assert una.datos.equals(dos.datos)
    assert una.columnas_renombradas == dos.columnas_renombradas
    assert una.avisos == dos.avisos


def test_una_cabecera_normal_lee_la_hoja_una_vez(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ruta = crear_xlsx(tmp_path / "normal.xlsx", {"Datos": [["Nombre", "Folio"], ["Ana", "1"]]})
    lecturas: list[Any] = []
    original = fastexcel.ExcelReader.load_sheet

    def contar(self: Any, *argumentos: Any, **opciones: Any) -> Any:
        lecturas.append(opciones)
        return original(self, *argumentos, **opciones)

    monkeypatch.setattr(fastexcel.ExcelReader, "load_sheet", contar)
    assert lectura.leer_excel(ruta).datos.columns == ["Nombre", "Folio"]
    assert len(lecturas) == 1


# --- La hoja que llega demasiado lejos ---------------------------------------------

_NS_HOJA = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'


def _libro_con_hoja(ruta: Path, hoja_xml: str) -> Path:
    """Un .xlsx de openpyxl cuya primera hoja es ``hoja_xml`` tal cual."""
    import zipfile

    from openpyxl import Workbook

    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.title = "Datos"
    hoja.append(["A"])
    hoja.append(["x"])
    provisional = ruta.with_suffix(".tmp.xlsx")
    libro.save(provisional)
    with zipfile.ZipFile(provisional) as origen, zipfile.ZipFile(ruta, "w") as destino:
        for parte in origen.infolist():
            datos = origen.read(parte.filename)
            if parte.filename == "xl/worksheets/sheet1.xml":
                datos = hoja_xml.encode()
            destino.writestr(parte.filename, datos)
    provisional.unlink()
    return ruta


_ESQUINAS = {
    # Como lo escriben Excel y openpyxl.
    "habitual": f'<worksheet {_NS_HOJA}><sheetData><row r="1"><c r="A1" t="inlineStr"><is>'
    '<t>A</t></is></c></row><row r="1048576"><c r="XFD1048576" t="inlineStr"><is><t>z</t>'
    "</is></c></row></sheetData></worksheet>",
    # Con prefijo de espacio de nombres.
    "prefijo": '<x:worksheet xmlns:x="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    '<x:sheetData><x:row r="1"><x:c r="A1" t="inlineStr"><x:is><x:t>A</x:t></x:is></x:c>'
    '</x:row><x:row r="1048576"><x:c r="XFD1048576" t="inlineStr"><x:is><x:t>z</x:t></x:is>'
    "</x:c></x:row></x:sheetData></x:worksheet>",
    # Con la referencia detrás de otro atributo.
    "r_detras": f'<worksheet {_NS_HOJA}><sheetData><row r="1"><c t="inlineStr" r="A1"><is>'
    '<t>A</t></is></c></row><row r="1048576"><c t="inlineStr" r="XFD1048576"><is><t>z</t>'
    "</is></c></row></sheetData></worksheet>",
    # Celdas sin referencia: la fila la dice «<row r=…>» y la columna, la celda de antes.
    "sin_referencia": f'<worksheet {_NS_HOJA}><sheetData><row r="1"><c r="A1"><v>1</v></c>'
    '<c r="XFD1"><v>1</v></c></row><row r="1048576"><c><v>1</v></c></row></sheetData>'
    "</worksheet>",
    "comillas_simples": f"<worksheet {_NS_HOJA}><sheetData><row r='1'><c r='A1'><v>1</v></c>"
    "</row><row r='1048576'><c r='XFD1048576'><v>1</v></c></row></sheetData></worksheet>",
    "espacios": f'<worksheet {_NS_HOJA}><sheetData><row r="1"><c r="A1"><v>1</v></c></row>'
    '<row r="1048576"><c\n r = "XFD1048576"><v>1</v></c></row></sheetData></worksheet>',
}


@pytest.mark.parametrize("caso", list(_ESQUINAS))
def test_una_hoja_que_llega_demasiado_lejos_se_rechaza_sin_leerla(
    tmp_path: Path, caso: str
) -> None:
    """Un .xlsx de unos KB con una celda en XFD1048576 hacía pedir 512 GB al lector
    (calamine) y Rust abortaba el proceso entero, sin excepción: el servidor de todos.
    Se rechaza antes de leerlo. En un proceso aparte: si la comprobación fallara,
    caería ése y no la suite."""
    salida = _leer_aparte(_libro_con_hoja(tmp_path / f"{caso}.xlsx", _ESQUINAS[caso]))
    assert salida.startswith("HOJA_DEMASIADO_GRANDE"), salida
    assert "fila 1 048 576 y la columna XFD" in salida
    assert "Datos" in salida


def _leer_aparte(ruta: Path) -> str:
    """Lee el archivo en otro proceso, que es el que caería, y devuelve el código y el
    mensaje del error de la aplicación, o «LEIDO»."""
    import os
    import subprocess
    import sys

    programa = (
        "import sys; from pathlib import Path\n"
        "from errores import ErrorAplicacion\n"
        "from servicios.lectura_archivos import leer_archivo\n"
        "try:\n"
        "    leer_archivo(Path(sys.argv[1]))\n"
        "    print('LEIDO')\n"
        "except ErrorAplicacion as error:\n"
        "    print(error.codigo, error.mensaje)\n"
    )
    resultado = subprocess.run(
        [sys.executable, "-c", programa, str(ruta)],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        timeout=120,
        check=False,
    )
    assert resultado.returncode == 0, resultado.stderr[-500:]
    return resultado.stdout


# --- Lo que un libro dice de sí mismo no se cree ------------------------------------

_HOJA_1 = "xl/worksheets/sheet1.xml"
_HOJA_NORMAL = (
    f'<worksheet {_NS_HOJA}><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>A</t></is></c>'
    '</row><row r="2"><c r="A2" t="inlineStr"><is><t>x</t></is></c></row></sheetData></worksheet>'
)


def _partes_del_libro(tmp_path: Path, hoja_xml: str) -> dict[str, bytes]:
    import zipfile

    with zipfile.ZipFile(_libro_con_hoja(tmp_path / "partes.xlsx", hoja_xml)) as paquete:
        return {nombre: paquete.read(nombre) for nombre in paquete.namelist()}


def _guardar_partes(ruta: Path, partes: list[tuple[str, bytes]]) -> Path:
    import warnings
    import zipfile

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # el nombre repetido es a propósito
        with zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED) as destino:
            for nombre, datos in partes:
                destino.writestr(nombre, datos)
    return ruta


def _estricto(partes: dict[str, bytes]) -> dict[str, bytes]:
    """Como lo guarda Excel con «Libro de Excel Open XML estricto»: otros espacios de nombres."""
    cambios = (
        (
            b"http://schemas.openxmlformats.org/spreadsheetml/2006/main",
            b"http://purl.oclc.org/ooxml/spreadsheetml/main",
        ),
        (
            b"http://schemas.openxmlformats.org/officeDocument/2006/relationships",
            b"http://purl.oclc.org/ooxml/officeDocument/relationships",
        ),
    )
    nuevas = {}
    for nombre, datos in partes.items():
        for antes, ahora in cambios:
            datos = datos.replace(antes, ahora)
        nuevas[nombre] = datos
    return nuevas


def _en_otra_carpeta(partes: dict[str, bytes]) -> dict[str, bytes]:
    """El libro en «libro/», como permite el formato; sólo lo dicen las relaciones."""
    return {
        nombre.replace("xl/", "libro/"): datos.replace(b'"/xl/', b'"/libro/').replace(
            b'"xl/', b'"libro/'
        )
        for nombre, datos in partes.items()
    }


def _otras_mayusculas(partes: dict[str, bytes]) -> dict[str, bytes]:
    return {
        nombre.replace("worksheets/sheet1", "Worksheets/Sheet1"): datos
        for nombre, datos in partes.items()
    }


_DISPOSICIONES = {
    "estricto": _estricto,
    "otra_carpeta": _en_otra_carpeta,
    "otras_mayusculas": _otras_mayusculas,
}


@pytest.mark.parametrize("caso", list(_DISPOSICIONES))
def test_la_hoja_lejana_se_ve_este_donde_este(tmp_path: Path, caso: str) -> None:
    """Si no se encontraba la hoja dentro del libro se dejaba pasar, y el lector, que sí
    la encuentra, tumbaba el proceso."""
    partes = _DISPOSICIONES[caso](_partes_del_libro(tmp_path, _ESQUINAS["habitual"]))
    salida = _leer_aparte(_guardar_partes(tmp_path / "lejos.xlsx", list(partes.items())))
    assert salida.startswith("HOJA_DEMASIADO_GRANDE"), salida


@pytest.mark.parametrize("caso", list(_DISPOSICIONES))
def test_esos_libros_con_datos_normales_se_leen(tmp_path: Path, caso: str) -> None:
    partes = _DISPOSICIONES[caso](_partes_del_libro(tmp_path, _HOJA_NORMAL))
    ruta = _guardar_partes(tmp_path / "normal.xlsx", list(partes.items()))
    assert lectura.leer_archivo(ruta).datos["A"].to_list() == ["x"]


def test_celdas_sin_referencia_y_con_prefijo_se_leen(tmp_path: Path) -> None:
    sin_referencia = _HOJA_NORMAL.replace(' r="A1"', "").replace(' r="A2"', "")
    ruta = _libro_con_hoja(tmp_path / "sin.xlsx", sin_referencia)
    assert lectura.leer_archivo(ruta).datos["A"].to_list() == ["x"]


def _textos(cuantos: str) -> bytes:
    return f'<sst {_NS_HOJA} uniqueCount="{cuantos}"><si><t>A</t></si></sst>'.encode()


def test_los_textos_declarados_no_reservan_memoria_sin_limite(tmp_path: Path) -> None:
    """El lector reserva sitio para ``uniqueCount`` textos al abrir el libro, antes de
    mirar ninguna hoja: 20 000 millones son 480 GB, en un archivo de unos KB."""
    partes = _partes_del_libro(tmp_path, _HOJA_NORMAL)
    partes["xl/sharedStrings.xml"] = _textos("20000000000")
    salida = _leer_aparte(_guardar_partes(tmp_path / "textos.xlsx", list(partes.items())))
    assert salida.startswith("ARCHIVO_DEMASIADO_GRANDE"), salida


def test_un_recuento_de_textos_equivocado_pero_posible_se_lee(tmp_path: Path) -> None:
    """Hay programas que escriben ahí el total de celdas: no es motivo para rechazarlo."""
    partes = _partes_del_libro(tmp_path, _HOJA_NORMAL)
    partes["xl/sharedStrings.xml"] = _textos("900000")
    ruta = _guardar_partes(tmp_path / "textos.xlsx", list(partes.items()))
    assert lectura.leer_archivo(ruta).datos["A"].to_list() == ["x"]


def test_el_tamano_descomprimido_se_mide_no_se_cree(tmp_path: Path) -> None:
    """El zip declara 100 bytes y trae 3 MB: el lector los descomprime todos, así que el
    tope de lo expandido no servía con un tamaño falso (y su CRC, el de esos 100 bytes)."""
    import struct
    import zipfile
    import zlib

    datos = b"<sst>" + b" " * 3_000_000
    ruta = _guardar_partes(tmp_path / "mentira.xlsx", [("xl/sharedStrings.xml", datos)])
    contenido = bytearray(ruta.read_bytes())
    central = contenido.index(b"PK\x01\x02")
    struct.pack_into("<I", contenido, central + 16, zlib.crc32(datos[:100]))
    struct.pack_into("<I", contenido, central + 24, 100)
    ruta.write_bytes(contenido)
    with zipfile.ZipFile(ruta) as paquete:  # Python se lo cree
        assert len(paquete.read("xl/sharedStrings.xml")) == 100

    with pytest.raises(ArchivoCorrupto, match="no se pudo comprobar"):
        verificar_expansion_razonable(ruta, maximo=1_073_741_824)


def test_lo_ambiguo_se_rechaza(tmp_path: Path) -> None:
    """Lo que dos lectores pueden entender distinto: ante la duda no se lee."""
    partes = _partes_del_libro(tmp_path, _HOJA_NORMAL)
    normales = list(partes.items())
    repetida = [*normales, (_HOJA_1.upper(), partes[_HOJA_1])]
    dos_referencias = _HOJA_NORMAL.replace('r="A2"', 'r="A2" r="B2"')
    relaciones = partes["xl/_rels/workbook.xml.rels"]
    corte = relaciones.index(b"<Relationship ")
    fin = relaciones.index(b">", corte) + 1
    doble = relaciones[:fin] + relaciones[corte:fin] + relaciones[fin:]
    casos = {
        "parte_repetida": repetida,
        "dos_referencias": list((partes | {_HOJA_1: dos_referencias.encode()}).items()),
        "dos_referencias_con_blanco": [
            (n, d.replace(b' r="B2"', b' r\x0c="B2"'))
            for n, d in (partes | {_HOJA_1: dos_referencias.encode()}).items()
        ],
        "relacion_repetida": list((partes | {"xl/_rels/workbook.xml.rels": doble}).items()),
        "sin_hoja": [(n, d) for n, d in normales if n != _HOJA_1],
    }
    for caso, contenido in casos.items():
        ruta = _guardar_partes(tmp_path / f"{caso}.xlsx", contenido)
        with pytest.raises(ArchivoCorrupto, match="no se pudo comprobar"):
            lectura.leer_archivo(ruta)


def test_el_area_de_la_hoja_sale_del_ajuste(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La última fila con algo por la última columna con algo, contra
    ``max_area_hoja_excel``: en el tope se lee, por encima no."""
    ruta = crear_xlsx(
        tmp_path / "pequeno.xlsx", {"Datos": [["A", "B"], ["1", "2"], ["3", "4"], ["5", "6"]]}
    )
    monkeypatch.setattr(ajustes, "max_area_hoja_excel", 8)  # 4 filas × 2 columnas
    assert lectura.leer_archivo(ruta).datos.height == 3
    monkeypatch.setattr(ajustes, "max_area_hoja_excel", 7)
    with pytest.raises(HojaDemasiadoGrande):
        lectura.leer_archivo(ruta)


def test_un_dato_de_otro_tipo_despues_de_mil_filas_no_se_pierde(tmp_path: Path) -> None:
    """fastexcel decidía el tipo con las 1 000 primeras filas: lo de después que no
    encajaba desaparecía, sin avisar, en todos los trabajos."""
    filas: list[list[object]] = [["CP", "FOLIO"], *[[83000, n] for n in range(1500)]]
    filas[1200][0] = "8300O"
    datos = lectura.leer_excel(crear_xlsx(tmp_path / "largo.xlsx", {"Hoja": filas})).datos
    assert datos["CP"][1199] == "8300O"
    assert datos["CP"][0] == "83000"
    assert datos["FOLIO"].dtype.is_numeric()


# --- La fila de los nombres de columna -------------------------------------------------

_T = ["ID", "NOMBRE", "CORREO", "ALTA"]
_D = ["1", "Ana", "a@ejemplo.mx", "01/02/2020"]
_N: list[str | None] = [None] * 4
_TITULO = ["PADRÓN 2026", None, None, None]
_TEXTOS = [["a1", "Ana", "Norte", "Mañana"], ["a2", "Eva", "Sur", "Tarde"]]


@pytest.mark.parametrize(
    ("filas", "esperada"),
    [
        ([_T, _D, _D], 1),
        ([_TITULO, _T, _D], 2),
        ([_N, _N, _T, _D], 3),
        ([_TITULO, ["Corte: enero", None, None, None], _N, _T, _D], 4),
        ([["DATOS", None, "CONTACTO", None], _T, _D], 2),
        # Una cabecera con un hueco sigue siendo la cabecera.
        ([["ID", None, "CORREO", "ALTA"], _D, _D], 1),
        # Con una o dos columnas no se distingue de un dato: nunca sola.
        ([["ID", None], ["ana", "x"], ["luis", "y"]], 1),
        ([["TÍTULO"], ["ana"], ["luis"]], 1),
        # Ante la duda, la primera con algo.
        ([_TITULO, _D, _D], 1),
        ([_TITULO, ["A", "A", "B", "C"], _D], 1),
        ([_TITULO, ["CONCEPTO", "2024", "2025", "2026"], ["a", "b", "c", "d"], _D], 1),
        ([_TITULO, _T], 1),
        # Nombres en dos pisos: el de abajo no llega a casi completo, y saltárselo
        # tomaría el primer dato por nombres.
        ([["CLAVE", "DATOS", None, None], [None, "NOMBRE", "ZONA", "TURNO"], *_TEXTOS], 1),
        # Sólo las primeras columnas tienen nombre.
        ([["CLAVE", "NOMBRE", None, None], *_TEXTOS], 1),
        ([_N, _TITULO, _D], 2),
        ([_N, _N], 1),
        ([], 1),
    ],
)
def test_la_fila_propuesta(filas: list[list[str | None]], esperada: int) -> None:
    assert lectura.proponer_cabecera(filas) == esperada


_TABLA: list[list[Any]] = [
    ["ID", "NOMBRE", "ALTA", "CP"],
    [1, "Ana", "01/02/2020", "01000"],
    [2, "Luis", "03/04/2021", "83000"],
]


def _libro_o_csv(ruta: Path, filas: list[list[Any]], extension: str) -> Path:
    if extension == "xlsx":
        return crear_xlsx(ruta / "t.xlsx", {"Hoja": filas})
    return escribir_csv(ruta / "t.csv", [[str(v) for v in fila] for fila in filas])


@pytest.mark.parametrize("extension", ["xlsx", "csv"])
@pytest.mark.parametrize("arriba", [1, 3, 29])
def test_con_titulo_se_lee_la_misma_tabla(tmp_path: Path, extension: str, arriba: int) -> None:
    normal = lectura.leer_archivo(_libro_o_csv(tmp_path, _TABLA, extension))
    assert (normal.fila_cabecera, normal.avisos) == (1, ())
    leida = lectura.leer_archivo(_libro_o_csv(tmp_path, con_titulo(_TABLA, arriba), extension))
    assert leida.fila_cabecera == arriba + 1
    assert leida.datos.equals(normal.datos)
    assert leida.datos.schema == normal.datos.schema
    assert leida.avisos == (
        f"Los nombres de las columnas se tomaron de la fila {arriba + 1}. Si no es ésa, cámbiela.",
    )


@pytest.mark.parametrize("extension", ["xlsx", "csv"])
def test_solo_filas_vacias_encima(tmp_path: Path, extension: str) -> None:
    leida = lectura.leer_archivo(_libro_o_csv(tmp_path, [[], [], *_TABLA], extension))
    assert leida.fila_cabecera == 3
    assert leida.datos.columns == _TABLA[0]
    assert leida.datos.height == 2


@pytest.mark.parametrize("extension", ["xlsx", "csv"])
def test_la_fila_pedida_se_respeta(tmp_path: Path, extension: str) -> None:
    ruta = _libro_o_csv(tmp_path, con_titulo(_TABLA), extension)
    pedida = lectura.leer_archivo(ruta, fila_cabecera=5)
    assert (pedida.fila_cabecera, pedida.datos.height) == (5, 1)
    assert not any("se tomaron" in aviso for aviso in pedida.avisos)
    for imposible, texto in ((2, "vacía"), (6, "debajo"), (7, "no tiene"), (31, "30"), (0, "30")):
        with pytest.raises(ConfiguracionInvalida, match=texto):
            lectura.leer_archivo(ruta, fila_cabecera=imposible)


def test_lo_que_sobresale_del_titulo_no_son_columnas(tmp_path: Path) -> None:
    filas = [["PADRÓN", None, None, None, None, "Hoja 1 de 3"], *_TABLA]
    leida = lectura.leer_archivo(crear_xlsx(tmp_path / "a.xlsx", {"H": filas}))
    assert leida.datos.columns == _TABLA[0]


@pytest.mark.parametrize("codificacion", ["utf-8", "utf-8-sig", "cp1252"])
@pytest.mark.parametrize("salto", ["\n", "\r\n"])
def test_csv_con_titulos_dificiles(tmp_path: Path, codificacion: str, salto: str) -> None:
    ruta = tmp_path / "a.csv"
    # Una celda con un salto dentro es una fila, como en Excel.
    lineas = ['"Dirección, de\nPadrones"', "", "Corte, enero", "ID;AÑO;C", "1;a;x", "", "2;b;y", ""]
    ruta.write_bytes(salto.join(lineas).encode(codificacion))
    leida = lectura.leer_archivo(ruta)
    assert (leida.fila_cabecera, leida.delimitador) == (4, ";")
    assert leida.datos.columns == ["ID", "AÑO", "C"]
    assert leida.datos["ID"].to_list() == ["1", None, "2"]


def test_un_libro_normal_se_lee_una_sola_vez(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    veces = []
    original = lectura._abrir_libro

    class Espia:
        def __init__(self, libro: Any) -> None:
            self.libro, self.sheet_names = libro, libro.sheet_names

        def load_sheet(self, *a: Any, **k: Any) -> Any:
            veces.append(k)
            return self.libro.load_sheet(*a, **k)

    monkeypatch.setattr(lectura, "_abrir_libro", lambda ruta: Espia(original(ruta)))
    lectura.leer_archivo(crear_xlsx(tmp_path / "a.xlsx", {"H": _TABLA}))
    assert len(veces) == 1


@pytest.mark.parametrize("extension", ["xlsx", "csv"])
def test_primeras_filas(tmp_path: Path, extension: str) -> None:
    ruta = _libro_o_csv(tmp_path, [[], ["TÍTULO"], *_TABLA], extension)
    filas = lectura.primeras_filas(ruta, None, 4)
    assert filas[0] == [None] * len(filas[0])
    assert [fila[0] for fila in filas] == [None, "TÍTULO", "ID", "1"]


@pytest.mark.parametrize(
    ("contenido", "fila", "columnas"),
    [
        ("PADRÓN\n\nCLAVE,CIUDAD\nA1,Norte\n", 3, ["CLAVE", "CIUDAD"]),
        ("PADRÓN\nCLAVE,CIUDAD\nA1,Norte\n", 2, ["CLAVE", "CIUDAD"]),
        ("PADRÓN, 2026\n\nA,B,C\n1,x,y\n", 3, ["A", "B", "C"]),
    ],
)
def test_csv_que_no_se_puede_leer_desde_el_titulo(
    tmp_path: Path, contenido: str, fila: int, columnas: list[str]
) -> None:
    """Con menos campos que la tabla, el título no puede ser la cabecera: la subida se
    rechazaba y no había forma de elegir otra fila."""
    ruta = tmp_path / "a.csv"
    ruta.write_text(contenido, encoding="utf-8")
    leido = lectura.leer_csv(ruta)
    assert (leido.fila_cabecera, leido.datos.columns) == (fila, columnas)
    assert leido.avisos[0].startswith(f"Los nombres de las columnas se tomaron de la fila {fila}.")


@pytest.mark.parametrize(
    "contenido", ["A,B\nAna,León,x\nEva,Sur,y\n", "PADRÓN\n\n1,2\n3,4\n", "A,B\n1,2\n1,2,3\n"]
)
def test_csv_con_una_fila_de_mas_campos_se_sigue_rechazando(tmp_path: Path, contenido: str) -> None:
    ruta = tmp_path / "a.csv"
    ruta.write_text(contenido, encoding="utf-8")
    with pytest.raises(ArchivoCorrupto):
        lectura.leer_csv(ruta)


@pytest.mark.parametrize(
    ("contenido", "delimitador", "filas"),
    [
        # Las filas omiten la última columna: «;» y «,» empatan en las de datos.
        ("nombre;domicilio;nota\nAna;Centro, Norte\nEva;Centro, Sur\nLuis;Centro, Este\n", ";", 3),
        ("nombre;monto;nota\nAna;1,50\nEva;2,75\nLuis;3,10\n", ";", 3),
        # Unas la llevan y otras no: «,» da los mismos campos en más filas.
        ("n;m;p;o\nAna;1,5\nEva;2,7\nLuis;3,1;x\nRosa;4,2;y\nJuan;5,0\n", ";", 5),
        # Alguna fila sin ningún delimitador.
        ("nombre;monto;nota\nAna;1,50\nEva\nLuis;3,10\nRosa;4,20\n", ";", 4),
    ],
)
def test_csv_normal_con_filas_cortas_no_cambia_de_delimitador(
    tmp_path: Path, contenido: str, delimitador: str, filas: int
) -> None:
    ruta = tmp_path / "a.csv"
    # La última línea de la muestra no se mira: podría estar cortada.
    ruta.write_text(contenido, encoding="utf-8")
    leido = lectura.leer_csv(ruta)
    assert (leido.delimitador, leido.fila_cabecera) == (delimitador, 1)
    assert leido.datos.height == filas
    assert leido.avisos == ()


@pytest.mark.parametrize("vacia", ["", ",,"])
def test_csv_con_una_fila_mala_a_media_tabla_se_rechaza(tmp_path: Path, vacia: str) -> None:
    """Una fila vacía entre los datos no convierte lo de encima en título: se perdían
    todas las filas anteriores a la mala."""
    lineas = ["CLAVE,NOMBRE,DOMICILIO", "A1,Ana,Norte", vacia, "A2,Eva,Sur"]
    lineas += ["A3,Luis,Calle Cinco, Centro", "A4,Rosa,Sur", ""]
    # Y con una línea vacía detrás de cada una, como las deja algún programa.
    dobles = [linea for par in zip(lineas, [""] * len(lineas), strict=True) for linea in par]
    ruta = tmp_path / "a.csv"
    for contenido in (lineas, dobles):
        ruta.write_text("\n".join(contenido), encoding="utf-8")
        with pytest.raises(ArchivoCorrupto):
            lectura.leer_csv(ruta)

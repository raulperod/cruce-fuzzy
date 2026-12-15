"""Pruebas de las estimaciones del peso de un trabajo (``servicios/peso.py``)."""

from __future__ import annotations

import re
import struct
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest
import xlsxwriter
from openpyxl import Workbook, load_workbook

from config import ajustes
from errores import DemasiadasCeldas
from servicios import peso
from servicios.peso import (
    LIGERO,
    CeldasDeCopia,
    EstimacionLibro,
    comprobar_tope_copia,
    es_exclusiva,
    estimar_libro,
    peso_descarga,
    peso_openpyxl,
    peso_por_comparaciones,
    peso_xlsx,
)
from servicios.tareas import Peso


def test_los_umbrales_de_la_spec() -> None:
    assert ajustes.ligero_max_comparaciones == 50_000_000
    assert ajustes.ligero_max_celdas_xlsx == 500_000
    assert ajustes.ligero_max_celdas_openpyxl == 100_000


@pytest.mark.parametrize(
    ("funcion", "umbral"),
    [
        (peso_por_comparaciones, 50_000_000),
        (peso_xlsx, 500_000),
        (peso_openpyxl, 100_000),
    ],
)
def test_por_debajo_ligero_en_el_umbral_pesado(
    funcion: Callable[[int | None], Peso], umbral: int
) -> None:
    assert funcion(umbral - 1) == "ligero"
    assert funcion(umbral) == "pesado"
    assert funcion(0) == "ligero"


@pytest.mark.parametrize("funcion", [peso_por_comparaciones, peso_xlsx, peso_openpyxl])
def test_sin_cifra_es_pesado(funcion: Callable[[int | None], Peso]) -> None:
    assert funcion(None) == "pesado"


def test_los_umbrales_se_leen_en_cada_llamada(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ajustes, "ligero_max_comparaciones", 1)
    monkeypatch.setattr(ajustes, "ligero_max_celdas_xlsx", 1)
    monkeypatch.setattr(ajustes, "ligero_max_celdas_openpyxl", 1)
    assert peso_por_comparaciones(1) == "pesado"
    assert peso_xlsx(1) == "pesado"
    assert peso_openpyxl(1) == "pesado"
    assert peso_openpyxl(0) == "ligero"


def test_descarga_csv_siempre_ligera_y_xlsx_por_celdas() -> None:
    assert peso_descarga("csv", 10**12) == "ligero"
    assert peso_descarga("csv", None) == "ligero"
    assert peso_descarga("xlsx", 499_999) == "ligero"
    assert peso_descarga("xlsx", 500_000) == "pesado"
    assert peso_descarga("xlsx", None) == "pesado"
    assert LIGERO == "ligero"


def test_celdas_del_archivo() -> None:
    from servicios.peso import celdas_del_archivo
    from servicios.sesiones import ArchivoSesion

    def archivo(filas: int, columnas: int) -> ArchivoSesion:
        return ArchivoSesion(
            ranura="a",
            nombre_mostrado="x.xlsx",
            formato="xlsx",
            tamano_bytes=1,
            filas=filas,
            columnas=[{"nombre": f"C{i}"} for i in range(columnas)],
            vista_previa={},
        )

    assert celdas_del_archivo(archivo(1_000, 7)) == 7_000
    assert celdas_del_archivo(archivo(0, 3)) == 0
    # Sin columnas descritas no se sabe: pesado.
    assert celdas_del_archivo(archivo(10, 0)) is None
    assert peso_openpyxl(celdas_del_archivo(archivo(10, 0))) == "pesado"


def test_exclusiva_a_partir_del_umbral(monkeypatch: pytest.MonkeyPatch) -> None:
    assert ajustes.celdas_exclusiva_openpyxl == 1_000_000
    assert not es_exclusiva(999_999)
    assert es_exclusiva(1_000_001)
    # En el umbral exacto: «más de» un millón (spec §5.2).
    assert not es_exclusiva(1_000_000)
    # Sin cifra cuenta como exclusiva: lo que no se estima es pesado.
    assert es_exclusiva(None)
    monkeypatch.setattr(ajustes, "celdas_exclusiva_openpyxl", 5)
    assert es_exclusiva(6)
    assert not es_exclusiva(5)


def test_tope_de_celdas_openpyxl(monkeypatch: pytest.MonkeyPatch) -> None:
    from errores import ConfiguracionInvalida, DemasiadasCeldas
    from servicios.peso import comprobar_tope_openpyxl

    assert ajustes.max_celdas_formato == 2_000_000
    # En el tope y sin cifra, pasa.
    comprobar_tope_openpyxl(2_000_000, "El archivo", "copiarlo", "Haga otra cosa.")
    comprobar_tope_openpyxl(None, "El archivo", "copiarlo", "Haga otra cosa.")
    with pytest.raises(DemasiadasCeldas) as error:
        comprobar_tope_openpyxl(2_500_001, "El archivo", "copiarlo", "Divídalo, por favor.")
    # Espacios como separador de miles; las comas del texto se conservan.
    assert str(error.value.mensaje) == (
        "El archivo tiene 2 500 001 celdas y el máximo para copiarlo es 2 000 000. "
        "Divídalo, por favor."
    )
    # Es una configuración inválida (400), con su propio código para la interfaz.
    assert isinstance(error.value, ConfiguracionInvalida)
    assert error.value.codigo == "DEMASIADAS_CELDAS"
    assert error.value.estado_http == 400


# --- El libro entero: openpyxl carga todas las hojas ---------------------------------


def _libro_con_otra_hoja(ruta: Path, filas: int = 200, columnas: int = 20) -> Path:
    libro = Workbook()
    datos = libro.active
    assert datos is not None
    datos.title = "Datos"
    for fila in range(5):
        datos.append([f"x{fila}", fila, "y", "z"])
    grande = libro.create_sheet("Grande")
    for fila in range(filas):
        grande.append([(fila + columna) % 10 for columna in range(columnas)])
    libro.save(ruta)
    return ruta


def _celdas_que_carga_openpyxl(ruta: Path) -> int:
    libro = load_workbook(ruta)
    return sum(len(hoja._cells) for hoja in libro.worksheets)


def test_estimar_libro_cuenta_todas_las_hojas(tmp_path: Path) -> None:
    """La lectura sólo describe la hoja elegida (20 celdas); la estimación ve también
    la otra (4 000), y dice cuánto es de las que no se leyeron."""
    ruta = _libro_con_otra_hoja(tmp_path / "libro.xlsx")
    estimada = estimar_libro(ruta, "Datos")
    assert estimada is not None
    assert estimada.total >= _celdas_que_carga_openpyxl(ruta) >= 4_000
    assert estimada.otras_hojas * 2 > estimada.total
    # Leída la grande, las otras son la pequeña.
    otra = estimar_libro(ruta, "Grande")
    assert otra is not None and otra.total == estimada.total
    assert otra.otras_hojas * 2 < otra.total


@pytest.mark.parametrize("vacias_con_formato", [False, True])
def test_la_estimacion_no_se_queda_corta(tmp_path: Path, vacias_con_formato: bool) -> None:
    """Los dos casos más densos medidos (números de una cifra como los escribe Excel,
    y celdas vacías con formato): la estimación no da menos celdas de las que
    openpyxl carga de verdad."""
    ruta = tmp_path / "denso.xlsx"
    libro = xlsxwriter.Workbook(str(ruta))
    hoja = libro.add_worksheet("Datos")
    formato = libro.add_format({"border": 1})
    for fila in range(300):
        for columna in range(40):
            if vacias_con_formato:
                hoja.write_blank(fila, columna, None, formato)
            else:
                hoja.write_number(fila, columna, (fila + columna) % 10)
    libro.close()
    estimada = estimar_libro(ruta, "Datos")
    assert estimada is not None
    assert estimada.total >= _celdas_que_carga_openpyxl(ruta) == 12_000


def test_dos_hojas_sobre_la_misma_parte_cuentan_dos_veces(tmp_path: Path) -> None:
    """openpyxl lee una parte tantas veces como hojas la nombren: la estimación también
    (con las partes sumadas una vez, un libro así pasaría el tope con la mitad)."""
    sencillo = _libro_con_otra_hoja(tmp_path / "sencillo.xlsx")
    doble = tmp_path / "doble.xlsx"
    with zipfile.ZipFile(sencillo) as origen, zipfile.ZipFile(doble, "w") as destino:
        for entrada in origen.infolist():
            contenido = origen.read(entrada.filename)
            if entrada.filename == "xl/workbook.xml":
                contenido = contenido.replace(
                    b"</sheets>", b'<sheet name="Copia" sheetId="9" r:id="rIdCopia"/></sheets>'
                )
            elif entrada.filename == "xl/_rels/workbook.xml.rels":
                tipo = re.search(rb'Type="([^"]*/worksheet)"', contenido)
                assert tipo is not None
                contenido = contenido.replace(
                    b"</Relationships>",
                    b'<Relationship Id="rIdCopia" Type="' + tipo.group(1) + b'" '
                    b'Target="/xl/worksheets/sheet2.xml"/></Relationships>',
                )
            destino.writestr(entrada, contenido)
    assert load_workbook(doble).sheetnames == ["Datos", "Grande", "Copia"]
    una = estimar_libro(sencillo, "Datos")
    dos = estimar_libro(doble, "Datos")
    assert una is not None and dos is not None
    assert dos.total >= _celdas_que_carga_openpyxl(doble) >= 8_000
    assert dos.total > una.total * 1.9


def test_zipfile_no_entrega_mas_que_el_tamano_declarado(tmp_path: Path) -> None:
    """La estimación se fía del tamaño que declara el directorio central del zip:
    ``zipfile`` corta la lectura ahí, y el contenido de más hace fallar el CRC."""
    ruta = tmp_path / "mentiroso.zip"
    with zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED) as paquete:
        paquete.writestr("xl/worksheets/sheet1.xml", b"<c/>" * 100_000)
    contenido = bytearray(ruta.read_bytes())
    central = contenido.rindex(b"PK\x01\x02")
    struct.pack_into("<I", contenido, central + 24, 1_000)  # tamaño descomprimido
    ruta.write_bytes(bytes(contenido))
    leidos = 0
    with zipfile.ZipFile(ruta) as paquete:
        assert paquete.getinfo("xl/worksheets/sheet1.xml").file_size == 1_000
        with paquete.open("xl/worksheets/sheet1.xml") as parte, pytest.raises(zipfile.BadZipFile):
            while trozo := parte.read(100):
                leidos += len(trozo)
    assert leidos <= 1_000


def test_estimar_libro_sin_zip_o_danado(tmp_path: Path) -> None:
    csv = tmp_path / "datos.csv"
    csv.write_text("a,b\n1,2\n", encoding="utf-8")
    assert estimar_libro(csv, None) is None
    roto = tmp_path / "roto.xlsx"
    roto.write_bytes(b"PK\x03\x04 esto no es un zip")
    assert estimar_libro(roto, None) is None


def test_estructura_demasiado_grande(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Un libro cuyas partes de estructura pasan del tope no se analiza: se rechaza."""
    ruta = _libro_con_otra_hoja(tmp_path / "libro.xlsx")
    monkeypatch.setattr(peso, "_MAX_BYTES_ESTRUCTURA", 10)
    estimada = estimar_libro(ruta, "Datos")
    assert estimada is not None and estimada.estructura_excesiva
    with pytest.raises(DemasiadasCeldas, match="estructura demasiado grande"):
        comprobar_tope_copia(CeldasDeCopia(20, estimada), "El archivo", "copiarlo", "Otra cosa.")


def test_la_cifra_de_la_copia_es_la_mayor() -> None:
    assert CeldasDeCopia(20, EstimacionLibro(5_000, 4_900)).cifra == 5_000
    assert CeldasDeCopia(9_000, EstimacionLibro(5_000, 0)).cifra == 9_000
    assert CeldasDeCopia(20).cifra == 20
    # Sin la de la hoja, sin cifra (pesada y exclusiva), como hasta ahora.
    assert CeldasDeCopia(None, EstimacionLibro(5_000, 0)).cifra is None


def test_tope_de_la_copia_con_el_libro_entero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ajustes, "max_celdas_formato", 1_000)
    textos = ("El archivo", "limpiarlo", "Descárguelo sólo con los datos.")
    comprobar_tope_copia(CeldasDeCopia(1_000, EstimacionLibro(1_000, 0)), *textos)
    comprobar_tope_copia(CeldasDeCopia(1_000), *textos)
    with pytest.raises(DemasiadasCeldas, match="1 001 celdas"):
        comprobar_tope_copia(CeldasDeCopia(1_001, EstimacionLibro(10, 0)), *textos)
    with pytest.raises(DemasiadasCeldas) as otras:
        comprobar_tope_copia(CeldasDeCopia(20, EstimacionLibro(5_000, 4_990)), *textos)
    assert otras.value.codigo == "DEMASIADAS_CELDAS"
    assert "otras hojas muy grandes" in otras.value.mensaje
    assert "unas 5 000 celdas" in otras.value.mensaje
    assert "Quite del libro las hojas que no necesite" in otras.value.mensaje
    assert otras.value.mensaje.endswith("Descárguelo sólo con los datos.")
    # Si lo que pesa es la propia hoja (por ejemplo, celdas vacías con formato que la
    # lectura no cuenta), no se habla de otras hojas.
    with pytest.raises(DemasiadasCeldas) as propia:
        comprobar_tope_copia(CeldasDeCopia(20, EstimacionLibro(5_000, 0)), *textos)
    assert "otras hojas" not in propia.value.mensaje
    assert "ocupa demasiado" in propia.value.mensaje

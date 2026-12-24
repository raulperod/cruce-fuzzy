"""Motor de «Comparar dos versiones», sin levantar la aplicación."""

from __future__ import annotations

import datetime as dt
from typing import Any

import polars as pl
import pytest

from errores import ConfiguracionInvalida, TareaCancelada
from servicios.comparacion import (
    INCIDENCIA_CLAVE_REPETIDA_NUEVA,
    INCIDENCIA_CLAVE_REPETIDA_ORIGINAL,
    ORIGEN_NUEVA,
    ORIGEN_ORIGINAL,
    TIPO_BORRADO,
    TIPO_MODIFICADO,
    TIPO_RELLENO,
    ConfiguracionComparacion,
    ResultadoComparacion,
    columnas_de,
    comparar_versiones,
    tabla_filas,
)
from servicios.consolidacion import INCIDENCIA_CLAVE_VACIA, OpcionesClave

ORIGINAL = [
    ["FOLIO", "NOMBRE", "ESTATUS"],
    ["1", "Ana", "Pendiente"],
    ["2", "Luis", "Pendiente"],
    ["3", "Eva", "Concluido"],
]


def marco(filas: list[list[Any]]) -> pl.DataFrame:
    cabecera, *datos = filas
    return pl.DataFrame(
        {nombre: [fila[i] for fila in datos] for i, nombre in enumerate(cabecera)},
        strict=False,
    )


def comparar(
    original: list[list[Any]] | pl.DataFrame,
    nueva: list[list[Any]] | pl.DataFrame,
    clave: str = "FOLIO",
    **config: Any,
) -> ResultadoComparacion:
    a = original if isinstance(original, pl.DataFrame) else marco(original)
    b = nueva if isinstance(nueva, pl.DataFrame) else marco(nueva)
    return comparar_versiones(
        a,
        b,
        ConfiguracionComparacion(
            columna_clave_original=clave,
            columna_clave_nueva=clave,
            opciones_clave=config.pop("opciones_clave", OpcionesClave()),
            columnas_excluidas=frozenset(config.pop("columnas_excluidas", ())),
        ),
        **config,
    )


def cambios(resultado: ResultadoComparacion) -> list[tuple[Any, ...]]:
    return [
        (fila["clave"], fila["columna"], fila["tipo"], fila["antes"], fila["despues"])
        for fila in resultado.cambios.iter_rows(named=True)
    ]


def test_identicas_sin_cambios() -> None:
    resultado = comparar(ORIGINAL, ORIGINAL)
    assert resultado.cambios.height == 0
    assert resultado.filas_anadidas == [] and resultado.filas_quitadas == []
    assert resultado.estadisticas.emparejadas == 3
    assert resultado.estadisticas.celdas_cambiadas == 0


def test_tres_tipos_de_cambio() -> None:
    original = [["FOLIO", "A", "B", "C"], ["1", "", "y", "a  b"]]
    nueva = [["FOLIO", "A", "B", "C"], ["1", "x", "", "a  c"]]
    assert cambios(comparar(original, nueva)) == [
        ("1", "A", TIPO_RELLENO, "", "x"),
        ("1", "B", TIPO_BORRADO, "y", ""),
        ("1", "C", TIPO_MODIFICADO, "a  b", "a  c"),
    ]
    estadisticas = comparar(original, nueva).estadisticas
    assert (estadisticas.rellenos, estadisticas.borrados, estadisticas.modificados) == (1, 1, 1)
    assert estadisticas.filas_con_cambios == 1


def test_anadidas_y_quitadas() -> None:
    nueva = [ORIGINAL[0], ORIGINAL[1], ORIGINAL[3], ["9", "Sol", "Nuevo"], ["8", "Paz", "Nuevo"]]
    resultado = comparar(ORIGINAL, nueva)
    assert resultado.filas_anadidas == [2, 3]
    assert resultado.filas_quitadas == [1]
    assert resultado.estadisticas.anadidas == 2
    assert resultado.estadisticas.quitadas == 1


def test_clave_con_opciones() -> None:
    original = [["FOLIO", "N"], [" 007 ", "a"], ["abc", "b"]]
    nueva = [["FOLIO", "N"], ["007", "a"], ["ABC", "b"]]
    resultado = comparar(original, nueva)
    assert resultado.estadisticas.emparejadas == 2
    assert resultado.cambios.height == 0


def test_clave_numero_contra_texto() -> None:
    original = pl.DataFrame({"FOLIO": [7], "N": ["a"]})
    nueva = pl.DataFrame({"FOLIO": ["007"], "N": ["a"]})
    con_ceros = comparar(
        original, nueva, opciones_clave=OpcionesClave(ignorar_ceros_izquierda=True)
    )
    assert con_ceros.estadisticas.emparejadas == 1
    sin_ceros = comparar(original, nueva)
    assert (sin_ceros.estadisticas.anadidas, sin_ceros.estadisticas.quitadas) == (1, 1)


def test_fecha_no_es_cambio() -> None:
    original = pl.DataFrame({"FOLIO": ["1"], "FECHA": [dt.date(2026, 9, 1)]})
    nueva = pl.DataFrame({"FOLIO": ["1"], "FECHA": ["01/09/2026"]})
    assert comparar(original, nueva).cambios.height == 0


def test_entero_flotante_no_es_cambio() -> None:
    original = pl.DataFrame({"FOLIO": ["1"], "N": [5.0]})
    nueva = pl.DataFrame({"FOLIO": ["1"], "N": ["5"]})
    assert comparar(original, nueva).cambios.height == 0


def test_espacios_extremos_no_son_cambio() -> None:
    assert (
        comparar([["FOLIO", "N"], ["1", "Ana "]], [["FOLIO", "N"], ["1", "Ana"]]).cambios.height
        == 0
    )


def test_claves_vacias_y_repetidas() -> None:
    original = [["FOLIO", "N"], ["1", "a"], ["1", "b"], ["", "c"], ["2", "d"]]
    nueva = [["FOLIO", "N"], ["2", "x"], ["3", "y"], ["3", "z"], ["1", "q"]]
    resultado = comparar(original, nueva)
    tipos = {(i.tipo, i.origen) for i in resultado.incidencias}
    assert (INCIDENCIA_CLAVE_REPETIDA_ORIGINAL, ORIGEN_ORIGINAL) in tipos
    assert (INCIDENCIA_CLAVE_VACIA, ORIGEN_ORIGINAL) in tipos
    assert (INCIDENCIA_CLAVE_REPETIDA_NUEVA, ORIGEN_NUEVA) in tipos
    # El 1 (repetido en la original) no cuenta como quitado ni, aunque esté una
    # vez en la nueva, como añadido: no se sabe con cuál de los dos emparejarlo.
    # El 3 (repetido en la nueva) tampoco cuenta como añadido.
    assert resultado.filas_quitadas == []
    assert resultado.filas_anadidas == []
    assert cambios(resultado) == [("2", "N", TIPO_MODIFICADO, "d", "x")]


def test_clave_inservible() -> None:
    original = [["FOLIO", "N"], ["1", "a"], ["2", "b"]]
    nueva = [["FOLIO", "N"], ["X", "a"], ["X", "b"]]
    with pytest.raises(ConfiguracionInvalida, match="mismo valor en todas las filas"):
        comparar(original, nueva)


def test_columnas_de() -> None:
    columnas = columnas_de(["NOMBRE", "Fecha Nac"], ["nombre", "FECHA_NAC", "NUEVA"])
    assert columnas.comunes == [("NOMBRE", "nombre"), ("Fecha Nac", "FECHA_NAC")]
    assert columnas.solo_nueva == ["NUEVA"]
    assert columnas.solo_original == []
    choque = columnas_de(["A", "a"], ["A"])
    assert choque.chocan == ["A"]
    assert choque.comunes == []


def test_excluidas() -> None:
    nueva = [ORIGINAL[0], ["1", "Ana", "Concluido"], ORIGINAL[2], ORIGINAL[3]]
    resultado = comparar(ORIGINAL, nueva, columnas_excluidas={"ESTATUS"})
    assert resultado.cambios.height == 0
    assert ("ESTATUS", "ESTATUS") not in resultado.comparadas


def test_orden_de_cambios() -> None:
    original = [["FOLIO", "A", "B"], ["1", "a", "b"], ["2", "a", "b"]]
    nueva = [["FOLIO", "B", "A"], ["2", "x", "x"], ["1", "y", "y"]]
    assert [(c[0], c[1]) for c in cambios(comparar(original, nueva))] == [
        ("2", "B"),
        ("2", "A"),
        ("1", "B"),
        ("1", "A"),
    ]


def test_cambios_por_columna() -> None:
    original = [["FOLIO", "A", "B"], ["1", "a", "b"], ["2", "a", "b"]]
    nueva = [["FOLIO", "A", "B"], ["1", "a", "x"], ["2", "a", "y"]]
    estadisticas = comparar(original, nueva).estadisticas
    assert estadisticas.cambios_por_columna == [("B", 2)]
    nueva2 = [["FOLIO", "A", "B"], ["1", "z", "x"], ["2", "a", "y"]]
    assert comparar(original, nueva2).estadisticas.cambios_por_columna == [("B", 2), ("A", 1)]


def test_cancelar() -> None:
    def progreso(fase: str, hechas: int, total: int) -> None:
        if fase == "comparando":
            raise TareaCancelada("cancelada")

    with pytest.raises(TareaCancelada):
        comparar(ORIGINAL, ORIGINAL, progreso=progreso)


def test_fecha_en_columna_mixta_no_es_cambio() -> None:
    original = pl.DataFrame(
        {"FOLIO": ["1", "2"], "F": [dt.datetime(2026, 10, 1), dt.datetime(2026, 10, 6)]}
    )
    nueva = pl.DataFrame({"FOLIO": ["1", "2"], "F": ["2026-10-01 00:00:00", "06/10/2026"]})
    assert comparar(original, nueva).cambios.height == 0


def test_proponer_clave_prefiere_un_folio_casi_unico() -> None:
    """Con un folio repetido una vez en la devuelta, NOMBRE es única por
    casualidad; la clave evidente sigue siendo el folio."""
    from servicios.comparacion import proponer_clave

    def describir(nombre: str, unicos: int, filas: int) -> dict[str, Any]:
        return {"nombre": nombre, "unicos": unicos, "no_nulos": filas}

    columnas = columnas_de(["FOLIO", "NOMBRE", "AREA"], ["FOLIO", "NOMBRE", "AREA"])
    original = [describir("FOLIO", 15, 15), describir("NOMBRE", 15, 15), describir("AREA", 2, 15)]
    nueva = [describir("FOLIO", 15, 16), describir("NOMBRE", 16, 16), describir("AREA", 2, 16)]
    assert proponer_clave(columnas, original, nueva, 15, 16) == ("FOLIO", "FOLIO")
    # Sin un nombre de clave, gana la que identifica cada fila.
    columnas = columnas_de(["CODIGO", "NOMBRE"], ["CODIGO", "NOMBRE"])
    original = [describir("CODIGO", 10, 15), describir("NOMBRE", 15, 15)]
    nueva = [describir("CODIGO", 10, 15), describir("NOMBRE", 15, 15)]
    assert proponer_clave(columnas, original, nueva, 15, 15) == ("NOMBRE", "NOMBRE")


def test_fechas_se_muestran_sin_microsegundos() -> None:
    original = pl.DataFrame({"FOLIO": ["1"], "F": [dt.datetime(2026, 3, 1)]})
    nueva = pl.DataFrame({"FOLIO": ["1"], "F": [dt.datetime(2026, 3, 2, 8, 30)]})
    assert cambios(comparar(original, nueva)) == [
        ("1", "F", TIPO_MODIFICADO, "2026-03-01", "2026-03-02 08:30:00")
    ]


def test_clave_repetida_en_la_otra_version_se_informa() -> None:
    """La fila de la nueva cuya clave está repetida en la original queda fuera:
    no puede desaparecer sin aviso, o las cifras no cuadran."""
    from servicios.comparacion import INCIDENCIA_CLAVE_REPETIDA_EN_LA_OTRA

    original = [["FOLIO", "N"], ["1", "a"], ["1", "b"], ["2", "c"]]
    nueva = [["FOLIO", "N"], ["1", "a"], ["2", "c"], ["3", "d"]]
    resultado = comparar(original, nueva)
    otra = [i for i in resultado.incidencias if i.tipo == INCIDENCIA_CLAVE_REPETIDA_EN_LA_OTRA]
    assert [(i.origen, i.cantidad) for i in otra] == [(ORIGEN_NUEVA, 1)]
    assert [(d.fila, d.clave) for d in otra[0].detalles] == [(0, "1")]
    datos = resultado.estadisticas
    assert datos.emparejadas + datos.anadidas + otra[0].cantidad == datos.filas_nueva


def test_filas_con_el_nombre_y_su_dup_ocupados() -> None:
    """Pasa al comparar otra vez un informe descargado de aquí."""
    datos = pl.DataFrame({"FILA_NUEVA": ["a"], "FILA_NUEVA_DUP": ["b"]})
    tabla = tabla_filas(datos, [0], "FILA_NUEVA")
    assert tabla.columns == ["FILA_NUEVA_DUP_DUP", "FILA_NUEVA", "FILA_NUEVA_DUP"]
    assert tabla.row(0) == (2, "a", "b")

"""Motor de «Unir varios archivos», sin levantar la aplicación."""

from __future__ import annotations

import datetime as dt
from typing import Any

import polars as pl
import pytest

from errores import TareaCancelada
from servicios.union import PlanUnion, ResultadoUnion, planificar, tipos_utiles, unir


def juntar(
    *marcos: pl.DataFrame, con_origen: bool = True, **extra: Any
) -> tuple[PlanUnion, ResultadoUnion]:
    nombres = [f"parte{i + 1}.xlsx" for i in range(len(marcos))]
    plan = planificar(
        [(n, m.columns, tipos_utiles(m)) for n, m in zip(nombres, marcos, strict=True)]
    )
    return plan, unir(list(marcos), nombres, plan, con_origen=con_origen, **extra)


def test_empareja_por_forma() -> None:
    plan, _ = juntar(
        pl.DataFrame({"NOMBRE": ["a"], "Fecha_Nac": ["x"]}),
        pl.DataFrame({"nombre": ["b"], "FECHA NAC": ["y"]}),
    )
    assert [c.nombre for c in plan.columnas] == ["NOMBRE", "Fecha_Nac"]
    assert plan.columnas[1].origenes == {0: "Fecha_Nac", 1: "FECHA NAC"}


def test_orden_de_columnas() -> None:
    plan, _ = juntar(
        pl.DataFrame({"A": [1], "B": [1]}),
        pl.DataFrame({"C": [1], "A": [1]}),
        pl.DataFrame({"D": [1], "B": [1]}),
    )
    assert [c.nombre for c in plan.columnas] == ["A", "B", "C", "D"]


def test_orden_distinto_por_nombre() -> None:
    _, resultado = juntar(
        pl.DataFrame({"A": ["a1"], "B": ["b1"]}), pl.DataFrame({"B": ["b2"], "A": ["a2"]})
    )
    assert resultado.datos.get_column("A").to_list() == ["a1", "a2"]
    assert resultado.datos.get_column("B").to_list() == ["b1", "b2"]


def test_faltan_vacias() -> None:
    plan, resultado = juntar(
        pl.DataFrame({"A": ["a1"]}), pl.DataFrame({"A": ["a2"], "OBS": ["nota"]})
    )
    assert plan.faltan == {"OBS": [0]}
    assert resultado.datos.get_column("OBS").to_list() == [None, "nota"]


def test_chocan_en_un_archivo() -> None:
    plan, resultado = juntar(
        pl.DataFrame({"Nombre": ["a"], "NOMBRE": ["b"]}), pl.DataFrame({"Nombre": ["c"]})
    )
    assert plan.chocan == [(0, ["Nombre", "NOMBRE"])]
    assert [c.nombre for c in plan.columnas] == ["Nombre", "NOMBRE"]
    assert resultado.datos.get_column("Nombre").to_list() == ["a", "c"]
    assert resultado.datos.get_column("NOMBRE").to_list() == ["b", None]


@pytest.mark.parametrize(
    ("valores_1", "valores_2", "tipo", "texto"),
    [
        (pl.Series([1], dtype=pl.Int64), pl.Series([2], dtype=pl.Int64), pl.Int64, False),
        (pl.Series([1], dtype=pl.Int64), pl.Series([2.5]), pl.Float64, False),
        (
            pl.Series([dt.date(2026, 1, 1)]),
            pl.Series([dt.datetime(2026, 1, 2, 8)]),
            pl.Datetime,
            False,
        ),
        (pl.Series([dt.date(2026, 1, 1)]), pl.Series(["mañana"]), pl.String, True),
    ],
)
def test_tipos(valores_1: pl.Series, valores_2: pl.Series, tipo: Any, texto: bool) -> None:
    plan, resultado = juntar(pl.DataFrame({"V": valores_1}), pl.DataFrame({"V": valores_2}))
    columna = plan.columnas[0]
    assert columna.convertida_a_texto is texto
    assert resultado.datos.get_column("V").dtype == tipo or isinstance(
        resultado.datos.get_column("V").dtype, tipo
    )
    if texto:
        assert columna.motivo == "en parte2.xlsx es texto"


def test_columna_vacia_no_fuerza_texto() -> None:
    plan, resultado = juntar(
        pl.DataFrame({"F": [dt.date(2026, 1, 1)]}),
        pl.DataFrame({"F": pl.Series([None], dtype=pl.String)}),
    )
    assert not plan.columnas[0].convertida_a_texto
    assert resultado.datos.get_column("F").dtype == pl.Date


def test_texto_de_fechas_sin_microsegundos() -> None:
    _, resultado = juntar(
        pl.DataFrame({"F": [dt.date(2026, 10, 1)]}), pl.DataFrame({"F": ["06/10/2026"]})
    )
    assert resultado.datos.get_column("F").to_list() == ["2026-10-01", "06/10/2026"]


def test_columna_origen() -> None:
    _, resultado = juntar(pl.DataFrame({"A": [1, 2]}), pl.DataFrame({"A": [3]}))
    assert resultado.nombre_origen == "ARCHIVO"
    assert resultado.datos.columns[-1] == "ARCHIVO"
    assert resultado.datos.get_column("ARCHIVO").to_list() == [
        "parte1.xlsx",
        "parte1.xlsx",
        "parte2.xlsx",
    ]
    _, choque = juntar(pl.DataFrame({"ARCHIVO": ["x"]}), pl.DataFrame({"ARCHIVO": ["y"]}))
    assert choque.nombre_origen == "ARCHIVO_DUP"
    assert choque.datos.columns == ["ARCHIVO", "ARCHIVO_DUP"]
    _, sin = juntar(pl.DataFrame({"A": [1]}), pl.DataFrame({"A": [2]}), con_origen=False)
    assert sin.nombre_origen is None
    assert sin.datos.columns == ["A"]


def test_archivo_sin_filas() -> None:
    _, resultado = juntar(
        pl.DataFrame({"A": pl.Series([], dtype=pl.String)}), pl.DataFrame({"A": ["x"]})
    )
    assert resultado.filas_por_archivo == [0, 1]
    assert resultado.datos.height == 1


def test_cancelar() -> None:
    def progreso(fase: str, hechas: int, total: int) -> None:
        raise TareaCancelada("cancelada")

    with pytest.raises(TareaCancelada):
        juntar(pl.DataFrame({"A": [1]}), pl.DataFrame({"A": [2]}), progreso=progreso)


@pytest.mark.parametrize(
    ("valores", "palabra"),
    [
        (pl.Series([True, False]), "verdadero o falso"),
        (pl.Series([dt.time(8, 30), dt.time(9)]), "hora"),
    ],
)
def test_mezcla_dentro_de_texto_no_falla(valores: pl.Series, palabra: str) -> None:
    """Revisión final: Boolean + texto (VERDADERO/FALSO de Excel frente a «SI»
    de un CSV) hacía fallar el plan con StopIteration: las dos eran «texto»."""
    plan, resultado = juntar(pl.DataFrame({"V": ["SI", "NO"]}), pl.DataFrame({"V": valores}))
    columna = plan.columnas[0]
    assert columna.convertida_a_texto
    assert columna.motivo == f"en parte2.xlsx es {palabra}"
    assert resultado.datos.get_column("V").dtype == pl.String


def test_nombres_solo_de_signos_no_se_mezclan() -> None:
    plan, _ = juntar(pl.DataFrame({"#": [1]}), pl.DataFrame({"-": [2]}))
    assert [c.nombre for c in plan.columnas] == ["#", "-"]


def test_nombre_exacto_antes_que_la_forma() -> None:
    """«Nombre» del tercer archivo va con el «Nombre» del primero, no con el
    «nombre» que creó el segundo."""
    plan, _ = juntar(
        pl.DataFrame({"Nombre": ["a"], "NOMBRE": ["b"]}),
        pl.DataFrame({"nombre": ["c"]}),
        pl.DataFrame({"Nombre": ["d"]}),
    )
    por_nombre = {c.nombre: c.origenes for c in plan.columnas}
    assert por_nombre["Nombre"] == {0: "Nombre", 2: "Nombre"}


def test_origen_con_archivo_y_archivo_dup() -> None:
    _, resultado = juntar(
        pl.DataFrame({"ARCHIVO": ["x"], "Archivo_dup": ["y"]}), pl.DataFrame({"ARCHIVO": ["z"]})
    )
    assert resultado.nombre_origen == "ARCHIVO_2"
    assert resultado.datos.columns[-1] == "ARCHIVO_2"

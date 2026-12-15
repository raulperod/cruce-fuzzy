"""Motor de «Limpiar columnas», sin levantar la aplicación."""

from __future__ import annotations

import polars as pl
import pytest

from errores import ConfiguracionInvalida
from servicios.limpieza import (
    ColumnaALimpiar,
    OpcionesLimpieza,
    ResultadoLimpieza,
    limpiar,
    motivo_no_limpiable,
)


def limpiar_una(valores: list[str | None], **opciones: object) -> ResultadoLimpieza:
    datos = pl.DataFrame({"X": valores}, schema={"X": pl.String})
    return limpiar(datos, [ColumnaALimpiar("X", OpcionesLimpieza(**opciones))])  # type: ignore[arg-type]


def despues(resultado: ResultadoLimpieza) -> list[str | None]:
    return resultado.limpias["X"].to_list()


def test_espacios() -> None:
    resultado = limpiar_una(["  Ana  ", "Ana Ruiz", "Ana\tRuiz", "Ana\nRuiz", "Ana   Ruiz"])
    assert despues(resultado) == ["Ana", "Ana Ruiz", "Ana Ruiz", "Ana Ruiz", "Ana Ruiz"]


def test_espacio_duro_cuenta_como_espacio() -> None:
    assert despues(limpiar_una(["Ana  Ruiz "])) == ["Ana Ruiz"]


def test_solo_blancos_queda_vacia() -> None:
    resultado = limpiar_una(["   ", " "])
    assert despues(resultado) == [None, None]
    assert resultado.columnas[0].quedan_vacias == 2
    assert resultado.cambios["despues"].to_list() == [None, None]


def test_quitar_acentos_conservando_enie() -> None:
    resultado = limpiar_una(
        ["José Núñez", "Pingüino", "NÚÑEZ"], espacios=False, quitar_acentos=True
    )
    assert despues(resultado) == ["Jose Nuñez", "Pinguino", "NUÑEZ"]


def test_quitar_acentos_sin_conservar_enie() -> None:
    resultado = limpiar_una(
        ["José Núñez", "NÚÑEZ"], espacios=False, quitar_acentos=True, conservar_enie=False
    )
    assert despues(resultado) == ["Jose Nunez", "NUNEZ"]


def test_mayusculas_y_minusculas() -> None:
    assert despues(limpiar_una(["José"], mayusculas="mayusculas")) == ["JOSÉ"]
    assert despues(limpiar_una(["José"], mayusculas="minusculas")) == ["josé"]


def test_titulo_con_particulas() -> None:
    resultado = limpiar_una(
        ["JUAN DE LA CRUZ", "DE LA O", "MARÍA-JOSÉ Y LUIS"], mayusculas="titulo"
    )
    assert despues(resultado) == ["Juan de la Cruz", "De la O", "María-José y Luis"]


def test_titulo_sin_espacios_conserva_los_dobles() -> None:
    resultado = limpiar_una(["juan  de la cruz"], espacios=False, mayusculas="titulo")
    assert despues(resultado) == ["Juan  de la Cruz"]


def test_titulo_no_pone_mayuscula_tras_un_numero() -> None:
    resultado = limpiar_una(["CALLE 5TA NORTE", "1ER PISO"], mayusculas="titulo")
    assert despues(resultado) == ["Calle 5ta Norte", "1er Piso"]


def test_titulo_primera_palabra_aunque_empiece_por_espacio() -> None:
    """Sin limpiar espacios, los del principio son palabras vacías: la primera
    palabra de verdad es «de», y lleva mayúscula."""
    resultado = limpiar_una(["  de la o"], espacios=False, mayusculas="titulo")
    assert despues(resultado) == ["  De la O"]


def test_titulo_reconoce_particulas_tras_un_espacio_duro() -> None:
    """El espacio duro separa palabras para el Título, y se conserva tal cual."""
    resultado = limpiar_una(["ANA DE LA CRUZ"], espacios=False, mayusculas="titulo")
    assert despues(resultado) == ["Ana de la Cruz"]


def test_orden_espacios_acentos_mayusculas() -> None:
    resultado = limpiar_una(
        [" josé  pérez "], mayusculas="titulo", quitar_acentos=True, conservar_enie=True
    )
    assert despues(resultado) == ["Jose Perez"]


def test_solo_salen_las_que_cambian() -> None:
    resultado = limpiar_una(["ANA", "ana", None], espacios=False, mayusculas="mayusculas")
    cambios = resultado.cambios
    assert cambios.height == 1
    fila = cambios.row(0, named=True)
    assert (fila["fila"], fila["columna"], fila["antes"], fila["despues"]) == (
        1,
        "X",
        "ana",
        "ANA",
    )
    assert cambios.schema["fila"] == pl.UInt32
    assert despues(resultado) == ["ANA", "ANA", None]


def test_resumen_y_ejemplos() -> None:
    valores: list[str | None] = ["a", "b", "a", "c", "d", "e", "f", "b", "OK", None]
    resultado = limpiar_una(valores, espacios=False, mayusculas="mayusculas")
    resumen = resultado.columnas[0]
    assert resumen.nombre == "X"
    assert resumen.cambian == 8
    assert resumen.quedan_vacias == 0
    assert resumen.ejemplos == [("a", "A"), ("b", "B"), ("c", "C"), ("d", "D")]


def test_columna_no_limpiable() -> None:
    assert motivo_no_limpiable(pl.String) is None
    assert motivo_no_limpiable(pl.Int64) == "es de números"
    assert motivo_no_limpiable(pl.Float64) == "es de números"
    assert motivo_no_limpiable(pl.Date) == "es de fechas"
    assert motivo_no_limpiable(pl.Datetime("us")) == "es de fechas"
    assert motivo_no_limpiable(pl.Boolean) == "es de verdadero o falso"
    assert motivo_no_limpiable(pl.Null) == "no tiene texto"
    assert motivo_no_limpiable(pl.List(pl.String)) == "no es texto"
    datos = pl.DataFrame({"Edad": [1, 2]})
    with pytest.raises(ConfiguracionInvalida) as error:
        limpiar(datos, [ColumnaALimpiar("Edad", OpcionesLimpieza())])
    assert "Edad" in error.value.mensaje
    assert "es de números" in error.value.mensaje


def test_columna_mezclada_no_cambia_numeros_ni_fechas() -> None:
    resultado = limpiar_una(["  a ", "123", "2026-10-01 00:00:00"], mayusculas="titulo")
    assert resultado.cambios["fila"].to_list() == [0]
    assert despues(resultado) == ["A", "123", "2026-10-01 00:00:00"]


def test_rechaza_repetida_inexistente_y_sin_limpieza() -> None:
    datos = pl.DataFrame({"A": ["x"], "B": ["y"]})
    normal = OpcionesLimpieza()
    with pytest.raises(ConfiguracionInvalida):
        limpiar(datos, [ColumnaALimpiar("A", normal), ColumnaALimpiar("A", normal)])
    with pytest.raises(ConfiguracionInvalida):
        limpiar(datos, [ColumnaALimpiar("Z", normal)])
    nada = OpcionesLimpieza(espacios=False)
    assert not nada.hace_algo
    with pytest.raises(ConfiguracionInvalida):
        limpiar(datos, [ColumnaALimpiar("A", nada)])
    with pytest.raises(ConfiguracionInvalida):
        limpiar(datos, [])


def test_varias_columnas_cada_una_a_su_modo() -> None:
    datos = pl.DataFrame({"A": ["ana ", "Luis"], "N": [1, 2], "B": ["MARÍA", "pepe"]})
    resultado = limpiar(
        datos,
        [
            ColumnaALimpiar("B", OpcionesLimpieza(espacios=False, mayusculas="minusculas")),
            ColumnaALimpiar("A", OpcionesLimpieza()),
        ],
    )
    assert resultado.limpias.columns == ["A", "B"]
    assert resultado.limpias["A"].to_list() == ["ana", "Luis"]
    assert resultado.limpias["B"].to_list() == ["maría", "pepe"]
    por_columna = {c: resultado.cambios.filter(pl.col("columna") == c).height for c in ["A", "B"]}
    assert por_columna == {"A": 1, "B": 1}
    assert [r.nombre for r in resultado.columnas] == ["B", "A"]
    assert resultado.cambios.schema["columna"] == pl.Enum(["B", "A"])


def test_verdadero_o_falso_de_excel_no_cambia() -> None:
    """Un booleano de Excel llega como «true»/«false»: con ``desde_excel`` no es un cambio."""
    datos = pl.DataFrame({"X": ["true", "false", "hola  mundo", "True"]}, schema={"X": pl.String})
    columnas = [ColumnaALimpiar("X", OpcionesLimpieza(mayusculas="mayusculas"))]
    resultado = limpiar(datos, columnas, desde_excel=True)
    assert resultado.limpias["X"].to_list() == ["true", "false", "HOLA MUNDO", "TRUE"]
    assert resultado.cambios["antes"].to_list() == ["hola  mundo", "True"]
    assert resultado.columnas[0].cambian == 2


def test_verdadero_o_falso_en_un_csv_es_un_texto_mas() -> None:
    resultado = limpiar_una(["true", "false"], mayusculas="mayusculas")
    assert despues(resultado) == ["TRUE", "FALSE"]
    assert resultado.columnas[0].cambian == 2

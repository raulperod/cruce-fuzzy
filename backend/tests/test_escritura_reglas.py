"""Escribir las reglas de captura en una copia del libro."""

from __future__ import annotations

from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.datavalidation import DataValidation

from errores import ConfiguracionInvalida
from modelos.reglas import OpcionesReglas, ReglaDependencia, ReglaValores
from servicios.escritura_reglas import (
    Proteccion,
    contar_validaciones_previas,
    escribir_con_reglas,
    nombre_hoja_listas,
)
from tests.test_comentarios_hilo import HILOS, hilos_de, libro_con_hilos
from tests.test_escritura_base import COLUMNAS_DATOS, libro_como_excel, libro_con_estilo


def _lista(columna: str, valores: list[str]) -> ReglaValores:
    return ReglaValores(clase="valores", columna=columna, tipo="lista", valores=valores)


def _entero(columna: str) -> ReglaValores:
    return ReglaValores(
        clase="valores", columna=columna, tipo="entero", operador="mayor_que", valor_1="0"
    )


def _opciones(*reglas: ReglaValores | ReglaDependencia, **resto: object) -> OpcionesReglas:
    return OpcionesReglas.model_validate({"reglas": list(reglas), **resto})


def _escribir(
    tmp_path: Path, origen: Path, opciones: OpcionesReglas, columnas: list[str] | None = None
) -> Path:
    destino = tmp_path / "con_reglas.xlsx"
    escribir_con_reglas(origen, "Datos", columnas or COLUMNAS_DATOS, 3, opciones, destino)
    return destino


def _validaciones(hoja: object) -> dict[str, DataValidation]:
    return {str(v.sqref): v for v in hoja.data_validations.dataValidation}  # type: ignore[attr-defined]


def test_sin_filas_de_datos(tmp_path: Path) -> None:
    origen = libro_con_estilo(tmp_path / "origen.xlsx")
    destino = tmp_path / "con_reglas.xlsx"
    with pytest.raises(ConfiguracionInvalida, match="no tiene filas de datos"):
        escribir_con_reglas(
            origen, "Datos", COLUMNAS_DATOS, 0, _opciones(_entero("ESTATUS")), destino
        )
    assert not destino.exists()


def test_la_contrasena_no_sale_en_el_repr() -> None:
    assert "secreta" not in repr(Proteccion("secreta", frozenset({1})))


def test_valida_y_colorea(tmp_path: Path) -> None:
    origen = libro_con_estilo(tmp_path / "origen.xlsx")
    destino = _escribir(tmp_path, origen, _opciones(_entero("ESTATUS")))
    hoja = load_workbook(destino)["Datos"]
    validaciones = _validaciones(hoja)
    assert list(validaciones) == ["B2:B4"]
    v = validaciones["B2:B4"]
    assert (v.type, v.operator, v.formula1) == ("whole", "greaterThan", "0")
    assert v.showErrorMessage is True and v.errorStyle == "stop" and v.allow_blank is True
    formatos = {str(c.sqref): c.rules for c in hoja.conditional_formatting}
    assert list(formatos) == ["B2:B4"]
    (regla,) = formatos["B2:B4"]
    assert regla.stopIfTrue is True and regla.type == "expression"
    assert regla.dxf.fill.bgColor.rgb == "FFFF9999"


def test_dependencia_no_permite_blancos(tmp_path: Path) -> None:
    origen = libro_con_estilo(tmp_path / "origen.xlsx")
    regla = ReglaDependencia.model_validate(
        {
            "clase": "dependencia",
            "columna": "RESPONSABLE",
            "efecto": "solo_si",
            "condiciones": [{"columna": "AREA", "operador": "igual_a", "valor": "NORTE"}],
        }
    )
    hoja = load_workbook(_escribir(tmp_path, origen, _opciones(regla)))["Datos"]
    v = _validaciones(hoja)["C2:C4"]
    assert v.type == "custom" and v.allow_blank is False
    reglas = [r for c in hoja.conditional_formatting for r in c.rules]
    assert [r.priority for r in reglas] == [1, 2]
    assert [r.dxf.fill.bgColor.rgb for r in reglas] == ["FFFF9999", "FFD9D9D9"]


def test_lista_con_comas_llega_entera(tmp_path: Path) -> None:
    origen = libro_con_estilo(tmp_path / "origen.xlsx")
    destino = _escribir(tmp_path, origen, _opciones(_lista("ESTATUS", ["SI, señor", "NO"])))
    libro = load_workbook(destino)
    assert libro["Reglas_listas"]["A1"].value == "SI, señor"
    assert libro["Reglas_listas"]["A2"].value == "NO"
    v = _validaciones(libro["Datos"])["B2:B4"]
    assert v.type == "list" and v.formula1 == "'Reglas_listas'!$A$1:$A$2"


def test_opciones_que_parecen_formula_quedan_como_texto(tmp_path: Path) -> None:
    """Revisión del 7-11-2026: una opción «=WEBSERVICE(…)» (de una configuración compartida,
    por ejemplo) no debe convertirse en fórmula en la hoja de listas del archivo que se
    reparte, ni «#N/A» en un error. Se guardan como texto (``_escribir_dato``)."""
    origen = libro_con_estilo(tmp_path / "origen.xlsx")
    opciones = ['=WEBSERVICE("http://ejemplo")', "#N/A", "+1", "@SUMA(A1)"]
    libro = load_workbook(_escribir(tmp_path, origen, _opciones(_lista("ESTATUS", opciones))))
    listas = libro["Reglas_listas"]
    for fila, opcion in enumerate(opciones, start=1):
        celda = listas.cell(row=fila, column=1)
        assert (celda.value, celda.data_type) == (opcion, "s")


def test_hoja_de_listas_oculta(tmp_path: Path) -> None:
    origen = libro_con_estilo(tmp_path / "origen.xlsx")
    libro = load_workbook(_escribir(tmp_path, origen, _opciones(_lista("ESTATUS", ["A"]))))
    assert libro["Reglas_listas"].sheet_state == "hidden"


def test_hoja_de_listas_no_pisa_una_existente(tmp_path: Path) -> None:
    origen = libro_con_estilo(tmp_path / "origen.xlsx")
    previo = load_workbook(origen)
    previo.create_sheet("Reglas_listas")["A1"] = "mío"
    previo.save(origen)
    libro = load_workbook(_escribir(tmp_path, origen, _opciones(_lista("ESTATUS", ["A", "B"]))))
    assert libro["Reglas_listas"]["A1"].value == "mío"
    assert libro["Reglas_listas2"]["B1"].value is None
    assert libro["Reglas_listas2"]["A2"].value == "B"
    assert _validaciones(libro["Datos"])["B2:B4"].formula1 == "'Reglas_listas2'!$A$1:$A$2"
    assert nombre_hoja_listas(previo) == "Reglas_listas2"


def test_sustituye_validacion_previa_y_conserva_otras(tmp_path: Path) -> None:
    origen = libro_con_estilo(tmp_path / "origen.xlsx")
    previo = load_workbook(origen)
    hoja = previo["Datos"]
    for sqref in ("B2:B100", "A2:A4", "A2:A4 B3"):
        v = DataValidation(type="whole", operator="greaterThan", formula1="5", sqref=sqref)
        hoja.add_data_validation(v)
    previo.save(origen)
    assert contar_validaciones_previas(origen, "Datos", [2], 4) == 2

    destino = tmp_path / "salida.xlsx"
    resultado = escribir_con_reglas(
        origen, "Datos", COLUMNAS_DATOS, 3, _opciones(_entero("ESTATUS")), destino
    )
    assert resultado.sustituidas == 2
    hoja_final = load_workbook(destino)["Datos"]
    sqrefs = sorted(str(v.sqref) for v in hoja_final.data_validations.dataValidation)
    # Se quita sólo lo que cae en B2:B4; A2:A4 y lo que queda de B2:B100 se conservan.
    assert sqrefs == ["A2:A4", "A2:A4", "B2:B4", "B5:B100"]


def test_conserva_x14_y_comentarios(tmp_path: Path) -> None:
    origen = libro_como_excel(tmp_path / "origen.xlsx")
    destino = _escribir(tmp_path, origen, _opciones(_entero("AREA")))
    hoja = load_workbook(destino)["Datos"]
    validaciones = _validaciones(hoja)
    # La lista «x14» de C2:C100 sigue ahí: la regla es de otra columna.
    assert validaciones["C2:C100"].formula1 == "Catalogos!$A$1:$A$3"
    assert "A2:A4" in validaciones

    con_hilos = libro_con_hilos(tmp_path / "hilos.xlsx")
    salida = tmp_path / "hilos_reglas.xlsx"
    escribir_con_reglas(con_hilos, "Datos", COLUMNAS_DATOS, 3, _opciones(_entero("AREA")), salida)
    assert hilos_de(salida) == hilos_de(con_hilos)
    assert len(HILOS) == 4


def test_reemplaza_la_validacion_x14_de_la_columna(tmp_path: Path) -> None:
    origen = libro_como_excel(tmp_path / "origen.xlsx")
    assert contar_validaciones_previas(origen, "Datos", [3], 4) == 1
    destino = tmp_path / "salida.xlsx"
    resultado = escribir_con_reglas(
        origen, "Datos", COLUMNAS_DATOS, 3, _opciones(_entero("RESPONSABLE")), destino
    )
    assert resultado.sustituidas == 1
    validaciones = _validaciones(load_workbook(destino)["Datos"])
    assert sorted(validaciones) == ["C2:C4", "C5:C100"]
    assert validaciones["C2:C4"].type == "whole"


def test_formato_condicional_por_delante(tmp_path: Path) -> None:
    origen = libro_como_excel(tmp_path / "origen.xlsx")
    destino = _escribir(tmp_path, origen, _opciones(_entero("RESPONSABLE")))
    hoja = load_workbook(destino)["Datos"]
    reglas = sorted(
        (r.priority, str(c.sqref), r.formula) for c in hoja.conditional_formatting for r in c.rules
    )
    prioridades = [p for p, _, _ in reglas]
    assert prioridades == list(range(1, len(prioridades) + 1))
    # La nueva (el error) va primera; la «x14» que ya había, detrás.
    assert reglas[0][1] == "C2:C4"
    assert reglas[-1] == (prioridades[-1], "C2:C100", ["C2=Catalogos!$A$1"])


def _dependencia_con(**presentacion: str) -> ReglaDependencia:
    return ReglaDependencia.model_validate(
        {
            "clase": "dependencia",
            "columna": "RESPONSABLE",
            "efecto": "solo_si",
            "condiciones": [{"columna": "AREA", "operador": "igual_a", "valor": "NORTE"}],
            "presentacion": presentacion,
        }
    )


def _reglas_por_prioridad(hoja: object) -> list[object]:
    return sorted(
        (r for c in hoja.conditional_formatting for r in c.rules),  # type: ignore[attr-defined]
        key=lambda r: r.priority,
    )


def test_sin_tramas_el_formato_es_el_de_siempre(tmp_path: Path) -> None:
    origen = libro_con_estilo(tmp_path / "origen.xlsx")
    hoja = load_workbook(_escribir(tmp_path, origen, _opciones(_dependencia_con())))["Datos"]
    reglas = _reglas_por_prioridad(hoja)
    assert len(reglas) == 2
    for regla, fondo in zip(reglas, ("FFFF9999", "FFD9D9D9"), strict=True):
        relleno = regla.dxf.fill  # type: ignore[attr-defined]
        assert relleno.fill_type == "solid"
        assert (relleno.fgColor.rgb, relleno.bgColor.rgb) == (fondo, fondo)
    assert not any(r.formula[0].startswith("LEN(") for r in reglas)  # type: ignore[attr-defined]


def test_trama_en_el_error(tmp_path: Path) -> None:
    origen = libro_con_estilo(tmp_path / "origen.xlsx")
    regla = _dependencia_con(trama_error="diagonal_sube_fina", color_trama_error="#00FF00")
    hoja = load_workbook(_escribir(tmp_path, origen, _opciones(regla)))["Datos"]
    relleno = _reglas_por_prioridad(hoja)[0].dxf.fill  # type: ignore[attr-defined]
    assert relleno.fill_type == "lightUp"
    assert (relleno.fgColor.rgb, relleno.bgColor.rgb) == ("FF00FF00", "FFFF9999")


def test_marca_de_pendiente_al_final(tmp_path: Path) -> None:
    origen = libro_con_estilo(tmp_path / "origen.xlsx")
    regla = _dependencia_con(trama_pendiente="gris_12")
    hoja = load_workbook(_escribir(tmp_path, origen, _opciones(regla)))["Datos"]
    reglas = _reglas_por_prioridad(hoja)
    assert len(reglas) == 3
    assert all(r.stopIfTrue for r in reglas)  # type: ignore[attr-defined]
    error, bloqueada, pendiente = reglas
    assert error.formula[0].startswith("OR(")  # type: ignore[attr-defined]
    assert bloqueada.formula[0].startswith("NOT(")  # type: ignore[attr-defined]
    assert pendiente.formula == ["LEN(C2)=0"]  # type: ignore[attr-defined]
    relleno = pendiente.dxf.fill  # type: ignore[attr-defined]
    assert relleno.fill_type == "gray125"
    assert (relleno.fgColor.rgb, relleno.bgColor.rgb) == ("FFA6A6A6", "FFFFFFFF")


def test_bloqueada_tapa_a_la_pendiente(tmp_path: Path) -> None:
    origen = libro_con_estilo(tmp_path / "origen.xlsx")
    regla = _dependencia_con(trama_pendiente="gris_12", trama_bloqueada="gris_25")
    hoja = load_workbook(_escribir(tmp_path, origen, _opciones(regla)))["Datos"]
    _, bloqueada, pendiente = _reglas_por_prioridad(hoja)
    assert bloqueada.priority < pendiente.priority  # type: ignore[attr-defined]
    assert bloqueada.stopIfTrue and pendiente.stopIfTrue  # type: ignore[attr-defined]
    assert bloqueada.dxf.fill.fill_type == "lightGray"  # type: ignore[attr-defined]


def test_tramas_por_delante_del_formato_previo(tmp_path: Path) -> None:
    origen = libro_como_excel(tmp_path / "origen.xlsx")
    regla = _dependencia_con(trama_pendiente="gris_12")
    hoja = load_workbook(_escribir(tmp_path, origen, _opciones(regla)))["Datos"]
    reglas = sorted(
        (r.priority, str(c.sqref), r.formula) for c in hoja.conditional_formatting for r in c.rules
    )
    prioridades = [p for p, _, _ in reglas]
    assert prioridades == list(range(1, len(prioridades) + 1))
    assert [f for _, _, f in reglas[:3]][2] == ["LEN(C2)=0"]
    assert reglas[-1] == (prioridades[-1], "C2:C100", ["C2=Catalogos!$A$1"])


def test_desbloqueo_y_proteccion(tmp_path: Path) -> None:
    origen = libro_con_estilo(tmp_path / "origen.xlsx")
    opciones = _opciones(
        _entero("ESTATUS"), proteger=True, contrasena="clave", columnas_captura=["RESPONSABLE"]
    )
    libro = load_workbook(_escribir(tmp_path, origen, opciones))
    hoja = libro["Datos"]
    assert hoja["B2"].protection.locked is False
    assert hoja["C4"].protection.locked is False
    assert hoja["A1"].protection.locked is True
    assert hoja["B1"].protection.locked is True
    assert hoja["A2"].protection.locked is True
    assert hoja["B2"].fill.fgColor.rgb.endswith("FFF2CC")  # el resto del estilo se conserva
    assert hoja.protection.sheet is True and hoja.protection.hashValue
    assert libro.security.lockStructure is True


def test_proteger_bloquea_lo_que_el_original_tenia_desbloqueado(tmp_path: Path) -> None:
    # Con la hoja protegida sólo se escribe donde hay reglas o captura: lo que el
    # original dejara desbloqueado (una celda, una columna o una fila enteras, también
    # por debajo de los datos) vuelve a quedar bloqueado.
    from openpyxl.styles import Protection

    origen = libro_con_estilo(tmp_path / "origen.xlsx")
    libro = load_workbook(origen)
    hoja = libro["Datos"]
    hoja["A3"].protection = Protection(locked=False)
    hoja.column_dimensions["A"].protection = Protection(locked=False)
    hoja.column_dimensions["E"].protection = Protection(locked=False)
    hoja.row_dimensions[20].protection = Protection(locked=False)
    libro.save(origen)
    opciones = _opciones(_entero("ESTATUS"), proteger=True, contrasena="clave")
    salida = load_workbook(_escribir(tmp_path, origen, opciones))["Datos"]
    assert salida["A3"].protection.locked is True
    assert salida["B2"].protection.locked is False
    for letra in ("A", "E"):
        assert salida.column_dimensions[letra].protection.locked is True, letra
    assert salida.row_dimensions[20].protection.locked is True


def test_sin_proteccion_no_toca_el_bloqueo(tmp_path: Path) -> None:
    origen = libro_con_estilo(tmp_path / "origen.xlsx")
    hoja = load_workbook(_escribir(tmp_path, origen, _opciones(_entero("ESTATUS"))))["Datos"]
    assert not hoja.protection.sheet


def test_cabecera_repetida_por_posicion(tmp_path: Path) -> None:
    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.title = "Datos"
    hoja.append(["X", "X"])
    hoja.append([1, 2])
    origen = tmp_path / "repetida.xlsx"
    libro.save(origen)
    destino = tmp_path / "salida.xlsx"
    escribir_con_reglas(origen, "Datos", ["X", "X_2"], 1, _opciones(_entero("X_2")), destino)
    assert list(_validaciones(load_workbook(destino)["Datos"])) == ["B2"]


def test_aborta_si_cabeceras_no_cuadran(tmp_path: Path) -> None:
    origen = libro_con_estilo(tmp_path / "origen.xlsx")
    destino = tmp_path / "salida.xlsx"
    with pytest.raises(ConfiguracionInvalida):
        escribir_con_reglas(
            origen, "Datos", ["AREA", "OTRA", "RESPONSABLE"], 3, _opciones(_entero("AREA")), destino
        )
    assert not destino.exists()


def test_columna_de_captura_desconocida(tmp_path: Path) -> None:
    origen = libro_con_estilo(tmp_path / "origen.xlsx")
    opciones = _opciones(
        _entero("ESTATUS"), proteger=True, contrasena="clave", columnas_captura=["NO_EXISTE"]
    )
    with pytest.raises(ConfiguracionInvalida):
        _escribir(tmp_path, origen, opciones)

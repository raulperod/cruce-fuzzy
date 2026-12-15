"""Modelo de las reglas de validación de datos y sus límites."""

from __future__ import annotations

from typing import get_args

import pytest
from pydantic import ValidationError

from errores import ConfiguracionInvalida
from modelos.reglas import (
    Condicion,
    OpcionesReglas,
    Presentacion,
    ReglaDependencia,
    ReglaValores,
    Trama,
    validar_opciones_reglas,
)
from servicios.reglas_validacion import (
    TRAMAS_EXCEL,
    ColumnaPlan,
    PlanReglas,
    RellenoPlan,
    planificar,
)


def _valores(**cambios: object) -> ReglaValores:
    datos: dict[str, object] = {"clase": "valores", "columna": "A", "tipo": "lista"}
    datos.update(cambios)
    return ReglaValores.model_validate(datos)


def _dependencia(**cambios: object) -> ReglaDependencia:
    datos: dict[str, object] = {
        "clase": "dependencia",
        "columna": "B",
        "efecto": "solo_si",
        "condiciones": [{"columna": "A", "operador": "no_vacia"}],
    }
    datos.update(cambios)
    return ReglaDependencia.model_validate(datos)


def test_lista_exige_valores_sin_repetir() -> None:
    with pytest.raises(ValidationError):
        _valores(valores=["SI", "SI"])
    with pytest.raises(ValidationError):
        _valores()
    assert _valores(valores=["SI", "NO"]).valores == ["SI", "NO"]


def test_valores_solo_con_lista() -> None:
    with pytest.raises(ValidationError):
        _valores(tipo="entero", operador="mayor_que", valor_1="1", valores=["a"])


def test_tipo_numerico_exige_operador_y_valor() -> None:
    with pytest.raises(ValidationError):
        _valores(tipo="entero", valor_1="1")
    with pytest.raises(ValidationError):
        _valores(tipo="entero", operador="mayor_que")


def test_valor_2_solo_con_entre() -> None:
    with pytest.raises(ValidationError):
        _valores(tipo="entero", operador="mayor_que", valor_1="1", valor_2="2")
    with pytest.raises(ValidationError):
        _valores(tipo="entero", operador="entre", valor_1="1")


def test_texto_invalido_para_el_tipo() -> None:
    with pytest.raises(ValidationError):
        _valores(tipo="entero", operador="igual_a", valor_1="abc")
    with pytest.raises(ValidationError):
        _valores(tipo="fecha", operador="igual_a", valor_1="01/01/2026")
    with pytest.raises(ValidationError):
        _valores(tipo="hora", operador="igual_a", valor_1="25:00")


def test_entre_exige_minimo_menor_o_igual() -> None:
    with pytest.raises(ValidationError):
        _valores(tipo="entero", operador="entre", valor_1="10", valor_2="5")
    assert _valores(tipo="entero", operador="entre", valor_1="5", valor_2="5")


def test_fecha_a_numero_de_serie() -> None:
    regla = _valores(tipo="fecha", operador="igual_a", valor_1="2026-01-01")
    assert regla.limites_excel() == (46023.0, None)


def test_hora_a_fraccion() -> None:
    regla = _valores(tipo="hora", operador="igual_a", valor_1="18:00")
    assert regla.limites_excel() == (0.75, None)


def test_limites_entre() -> None:
    regla = _valores(tipo="decimal", operador="entre", valor_1="1.5", valor_2="2.5")
    assert regla.limites_excel() == (1.5, 2.5)


def test_condicion_igual_exige_valor() -> None:
    with pytest.raises(ValidationError):
        Condicion(columna="A", operador="igual_a")
    with pytest.raises(ValidationError):
        Condicion(columna="A", operador="distinto_de")
    assert Condicion(columna="A", operador="igual_a", valor="x").valor == "x"


def test_condicion_vacia_no_lleva_valor() -> None:
    with pytest.raises(ValidationError):
        Condicion(columna="A", operador="vacia", valor="x")
    with pytest.raises(ValidationError):
        Condicion(columna="A", operador="no_vacia", valor="x")


def test_color_mal_escrito() -> None:
    with pytest.raises(ValidationError):
        Presentacion(color_bloqueada="rojo")
    with pytest.raises(ValidationError):
        Presentacion(color_error="#FFF")
    assert Presentacion().color_bloqueada == "#D9D9D9"
    with pytest.raises(ValidationError):
        Presentacion(color_trama_pendiente="gris")


def test_presentacion_con_tramas_por_defecto() -> None:
    p = Presentacion()
    assert (p.trama_error, p.color_trama_error) == ("solida", "#C00000")
    assert (p.trama_bloqueada, p.color_trama_bloqueada) == ("solida", "#7F7F7F")
    assert (p.trama_pendiente, p.color_trama_pendiente, p.color_pendiente) == (
        "ninguna",
        "#A6A6A6",
        "#FFFFFF",
    )


def _motivo_de(datos: dict[str, object]) -> str:
    with pytest.raises(ConfiguracionInvalida) as error:
        validar_opciones_reglas(datos)
    return error.value.mensaje


def test_trama_desconocida_se_rechaza_sin_repetirla() -> None:
    regla = {"clase": "valores", "columna": "A", "tipo": "lista", "valores": ["SI"]}
    mensaje = _motivo_de({"reglas": [{**regla, "presentacion": {"trama_error": "rayitas"}}]})
    assert "La trama de la celda con error no es válida." in mensaje
    assert "rayitas" not in mensaje
    # La pendiente admite «ninguna»; las otras dos, no.
    mensaje = _motivo_de({"reglas": [{**regla, "presentacion": {"trama_error": "ninguna"}}]})
    assert "no es válida" in mensaje
    # Un campo masculino sigue diciendo «válido».
    dependencia = {
        "clase": "dependencia",
        "columna": "B",
        "efecto": "otro",
        "condiciones": [{"columna": "A", "operador": "no_vacia"}],
    }
    assert "El efecto no es válido." in _motivo_de({"reglas": [dependencia]})


def test_proteger_exige_contrasena() -> None:
    regla = _valores(valores=["a"]).model_dump()
    with pytest.raises(ValidationError):
        OpcionesReglas.model_validate({"reglas": [regla], "proteger": True})
    ok = OpcionesReglas.model_validate({"reglas": [regla], "proteger": True, "contrasena": "x"})
    assert ok.contrasena is not None and ok.contrasena.get_secret_value() == "x"


def test_contrasena_sin_proteger_se_rechaza() -> None:
    regla = _valores(valores=["a"]).model_dump()
    with pytest.raises(ValidationError):
        OpcionesReglas.model_validate({"reglas": [regla], "contrasena": "x"})


def test_tope_de_condiciones() -> None:
    condicion = {"columna": "A", "operador": "no_vacia"}
    assert _dependencia(condiciones=[condicion] * 10)
    with pytest.raises(ValidationError):
        _dependencia(condiciones=[condicion] * 11)
    with pytest.raises(ValidationError):
        _dependencia(condiciones=[])


def test_reglas_discriminadas_y_topes() -> None:
    lista = {"clase": "valores", "columna": "A", "tipo": "lista", "valores": ["a"]}
    dep = {
        "clase": "dependencia",
        "columna": "B",
        "efecto": "no_si",
        "condiciones": [{"columna": "A", "operador": "vacia"}],
    }
    opciones = OpcionesReglas.model_validate({"reglas": [lista, dep]})
    assert isinstance(opciones.reglas[0], ReglaValores)
    assert isinstance(opciones.reglas[1], ReglaDependencia)
    with pytest.raises(ValidationError):
        OpcionesReglas.model_validate({"reglas": []})
    with pytest.raises(ValidationError):
        OpcionesReglas.model_validate({"reglas": [lista] * 201})


def test_tope_de_valores_de_lista() -> None:
    assert _valores(valores=[str(i) for i in range(500)])
    with pytest.raises(ValidationError):
        _valores(valores=[str(i) for i in range(501)])


# ---------------------------------------------------------------------------
# Planificador: de las reglas a fórmulas de Excel
# ---------------------------------------------------------------------------

CABECERAS = ["A", "B", "C"]
HOJA = "Reglas_listas"


def _plan(*reglas: ReglaValores | ReglaDependencia, hoja: str = HOJA) -> PlanReglas:
    return planificar(list(reglas), CABECERAS, hoja)


def _col(plan: PlanReglas, letra: str) -> ColumnaPlan:
    return next(c for c in plan.columnas if c.letra == letra)


def _formula1(plan: PlanReglas, letra: str) -> str:
    validacion = _col(plan, letra).validacion
    assert validacion is not None
    return validacion.formula1


def _si(columna: str = "A", valor: str = "SI") -> dict[str, object]:
    return {"columna": columna, "operador": "igual_a", "valor": valor}


def test_condicion_igual() -> None:
    plan = _plan(_dependencia(columna="B", condiciones=[_si()]))
    assert _formula1(plan, "B") == 'AND($A2&""="SI")'


def test_condicion_compara_como_texto() -> None:
    plan = _plan(_dependencia(columna="B", condiciones=[_si(valor="5")]))
    assert _formula1(plan, "B") == 'AND($A2&""="5")'


def test_los_cuatro_operadores() -> None:
    condiciones = [
        _si(),
        {"columna": "A", "operador": "distinto_de", "valor": "x"},
        {"columna": "A", "operador": "vacia"},
        {"columna": "C", "operador": "no_vacia"},
    ]
    plan = _plan(_dependencia(columna="B", condiciones=condiciones))
    assert _formula1(plan, "B") == 'AND($A2&""="SI",$A2&""<>"x",$A2="",$C2<>"")'


def test_combinar_todas_y_alguna() -> None:
    condiciones = [_si("A"), _si("C", "NO")]
    todas = _plan(_dependencia(columna="B", condiciones=condiciones))
    alguna = _plan(_dependencia(columna="B", condiciones=condiciones, combinar="alguna"))
    assert _formula1(todas, "B") == 'AND($A2&""="SI",$C2&""="NO")'
    assert _formula1(alguna, "B") == 'OR($A2&""="SI",$C2&""="NO")'


def test_solo_si_y_no_si_juntos() -> None:
    plan = _plan(
        _dependencia(columna="B", efecto="solo_si", condiciones=[_si("A")]),
        _dependencia(columna="B", efecto="no_si", condiciones=[_si("C", "NO")]),
    )
    esperada = 'AND(AND($A2&""="SI"),NOT(OR(AND($C2&""="NO"))))'
    columna = _col(plan, "B")
    assert columna.validacion is not None
    assert columna.validacion.tipo == "custom"
    assert columna.validacion.formula1 == esperada
    assert columna.formula_bloqueada == f"NOT({esperada})"
    assert columna.formula_error == f'OR(AND(NOT({esperada}),B2<>""))'


def test_lista_sin_dependencia() -> None:
    plan = _plan(_valores(columna="B", valores=["SI", "NO"]))
    columna = _col(plan, "B")
    assert columna.validacion is not None
    assert columna.validacion.tipo == "list"
    assert columna.validacion.formula1 == "'Reglas_listas'!$A$1:$A$2"
    assert columna.validacion.permitir_blancos is True
    assert plan.listas == [["SI", "NO"]]
    assert columna.formula_bloqueada is None
    assert columna.formula_error == (
        'OR(AND(B2<>"",SUMPRODUCT(--(\'Reglas_listas\'!$A$1:$A$2&""=B2&""))=0))'
    )


def test_segunda_lista_va_en_la_segunda_columna() -> None:
    plan = _plan(
        _valores(columna="A", valores=["x"]), _valores(columna="B", valores=["p", "q", "r"])
    )
    assert _formula1(plan, "B") == "'Reglas_listas'!$B$1:$B$3"
    assert plan.listas == [["x"], ["p", "q", "r"]]


def test_nombre_de_hoja_con_comilla() -> None:
    plan = _plan(_valores(columna="B", valores=["a"]), hoja="Mi'hoja")
    assert _formula1(plan, "B") == "'Mi''hoja'!$A$1:$A$1"


def test_lista_con_dependencia() -> None:
    plan = _plan(
        _valores(columna="B", valores=["SI", "NO"]),
        _dependencia(columna="B", condiciones=[_si("A")]),
    )
    validacion = _col(plan, "B").validacion
    assert validacion is not None
    assert validacion.tipo == "list"
    assert validacion.formula1 == (
        "IF(AND($A2&\"\"=\"SI\"),'Reglas_listas'!$A$1:$A$2,'Reglas_listas'!$XFD$1)"
    )
    assert validacion.permitir_blancos is False


def test_entero_con_dependencia_es_personalizada() -> None:
    plan = _plan(
        _valores(columna="B", tipo="entero", operador="mayor_que", valor_1="3"),
        _dependencia(columna="B", condiciones=[_si("A")]),
    )
    validacion = _col(plan, "B").validacion
    assert validacion is not None
    assert validacion.tipo == "custom"
    assert "ISNUMBER(B2)" in validacion.formula1
    assert "B2=INT(B2)" in validacion.formula1
    assert validacion.formula1.endswith("B2>3)")
    assert validacion.permitir_blancos is False
    assert "NOT(IF(ISNUMBER(B2),AND(B2=INT(B2),B2>3),FALSE))" in (
        _col(plan, "B").formula_error or ""
    )


def test_formula_error_de_entero_no_falla_con_texto() -> None:
    plan = _plan(_valores(columna="B", tipo="entero", operador="mayor_que", valor_1="3"))
    assert _col(plan, "B").formula_error == (
        'OR(AND(B2<>"",NOT(IF(ISNUMBER(B2),AND(B2=INT(B2),B2>3),FALSE))))'
    )


def test_lista_con_valor_que_parece_criterio() -> None:
    plan = _plan(_valores(columna="B", valores=["<18", ">65", "*"]))
    assert _col(plan, "B").formula_error == (
        'OR(AND(B2<>"",SUMPRODUCT(--(\'Reglas_listas\'!$A$1:$A$3&""=B2&""))=0))'
    )


def test_fecha_sin_dependencia_es_nativa() -> None:
    plan = _plan(_valores(columna="B", tipo="fecha", operador="mayor_que", valor_1="2026-01-01"))
    validacion = _col(plan, "B").validacion
    assert validacion is not None
    assert (validacion.tipo, validacion.operador, validacion.formula1) == (
        "date",
        "greaterThan",
        "46023",
    )
    assert validacion.formula2 is None
    assert validacion.permitir_blancos is True


def test_entre_decimal_y_hora_nativos() -> None:
    plan = _plan(
        _valores(columna="A", tipo="decimal", operador="entre", valor_1="1.5", valor_2="2.5"),
        _valores(columna="B", tipo="hora", operador="menor_o_igual", valor_1="18:00"),
    )
    a = _col(plan, "A").validacion
    b = _col(plan, "B").validacion
    assert a is not None and b is not None
    assert (a.tipo, a.operador, a.formula1, a.formula2) == ("decimal", "between", "1.5", "2.5")
    assert (b.tipo, b.operador, b.formula1) == ("time", "lessThanOrEqual", "0.75")


def test_obligatoria_solo_color() -> None:
    plan = _plan(_dependencia(columna="B", efecto="obligatoria_si", condiciones=[_si("A")]))
    columna = _col(plan, "B")
    assert columna.validacion is None
    assert columna.formula_bloqueada is None
    assert columna.formula_error is not None and 'B2=""' in columna.formula_error
    assert any("obligatoria" in aviso.lower() and "«B»" in aviso for aviso in plan.avisos)


def test_valor_con_comillas_y_comas() -> None:
    plan = _plan(_dependencia(columna="B", condiciones=[_si("A", '"A", B')]))
    assert '$A2&""="""A"", B"' in _formula1(plan, "B")


def test_rellenos_por_defecto_son_los_de_hoy() -> None:
    columna = _col(_plan(_valores(columna="B", valores=["SI"])), "B")
    assert columna.relleno_error == RellenoPlan("solid", "C00000", "FF9999")
    assert columna.relleno_bloqueada == RellenoPlan("solid", "7F7F7F", "D9D9D9")
    assert columna.relleno_pendiente is None
    assert columna.formula_pendiente is None


def test_rellenos_en_mayuscula() -> None:
    presentacion = Presentacion(
        color_error="#ff0000",
        color_bloqueada="#aabbcc",
        trama_error="diagonal_sube_fina",
        color_trama_error="#00ff00",
    )
    plan = _plan(_dependencia(columna="B", condiciones=[_si()], presentacion=presentacion))
    assert _col(plan, "B").relleno_error == RellenoPlan("lightUp", "00FF00", "FF0000")
    assert _col(plan, "B").relleno_bloqueada.color_fondo == "AABBCC"


def test_marca_de_pendiente() -> None:
    presentacion = Presentacion(trama_pendiente="gris_12")
    columna = _col(_plan(_valores(columna="B", valores=["SI"], presentacion=presentacion)), "B")
    assert columna.formula_pendiente == "LEN(B2)=0"
    assert columna.relleno_pendiente == RellenoPlan("gray125", "A6A6A6", "FFFFFF")


def test_pendiente_en_columna_solo_obligatoria() -> None:
    plan = _plan(
        _dependencia(
            columna="C",
            efecto="obligatoria_si",
            condiciones=[_si("A")],
            presentacion=Presentacion(trama_pendiente="gris_25"),
        )
    )
    # Con «obligatoria si», la celda sólo está pendiente cuando es obligatoria: las
    # opcionales no llevan la marca (y la obligatoria vacía la tapa el error).
    columna = _col(plan, "C")
    assert columna.formula_pendiente is not None
    assert columna.formula_pendiente.startswith("AND(LEN(C2)=0,OR(")
    assert columna.formula_error is not None
    condicion = columna.formula_pendiente.removeprefix("AND(LEN(C2)=0,").removesuffix(")")
    assert condicion in columna.formula_error


def test_pendiente_es_la_de_la_primera_regla() -> None:
    plan = _plan(
        _valores(columna="B", valores=["SI"]),
        _dependencia(
            columna="B", condiciones=[_si()], presentacion=Presentacion(trama_pendiente="gris_12")
        ),
    )
    assert _col(plan, "B").formula_pendiente is None


def test_tabla_de_tramas_completa() -> None:
    assert set(TRAMAS_EXCEL) == set(get_args(Trama))
    assert TRAMAS_EXCEL["gris_12"] == "gray125"
    assert TRAMAS_EXCEL["enrejado_fino"] == "lightTrellis"
    assert len(set(TRAMAS_EXCEL.values())) == 18


def test_indice_letra_y_conteos() -> None:
    plan = _plan(
        _valores(columna="C", valores=["x"]),
        _dependencia(columna="C", condiciones=[_si("A")]),
        _dependencia(columna="B", condiciones=[_si("A")]),
    )
    assert [(c.indice, c.letra) for c in plan.columnas] == [(2, "B"), (3, "C")]
    assert plan.reglas == 3
    assert plan.columnas_con_reglas == 2


def test_columna_inexistente() -> None:
    with pytest.raises(ConfiguracionInvalida, match="Zeta"):
        _plan(_valores(columna="Zeta", valores=["x"]))
    with pytest.raises(ConfiguracionInvalida, match="Zeta"):
        _plan(_dependencia(columna="B", condiciones=[_si("Zeta")]))


def test_depende_de_si_misma() -> None:
    with pytest.raises(ConfiguracionInvalida, match="misma"):
        _plan(_dependencia(columna="B", condiciones=[_si("B")]))


def test_dos_reglas_de_valores() -> None:
    with pytest.raises(ConfiguracionInvalida, match="más de una regla de valores"):
        _plan(_valores(columna="B", valores=["x"]), _valores(columna="B", valores=["y"]))


@pytest.mark.parametrize("invisible", ["\x0b", "\x01", "\x1f", "\x00", "￾", "\ud800"])
@pytest.mark.parametrize(
    "regla",
    [
        lambda x: {"clase": "valores", "columna": "B", "tipo": "lista", "valores": [f"SI{x}"]},
        lambda x: {
            "clase": "dependencia",
            "columna": "B",
            "efecto": "solo_si",
            "condiciones": [{"columna": "A", "operador": "igual_a", "valor": f"x{x}"}],
        },
        lambda x: {
            "clase": "valores",
            "columna": "B",
            "tipo": "lista",
            "valores": ["SI"],
            "presentacion": {"mensaje_error": f"Elija{x} una opción"},
        },
    ],
    ids=["opcion", "condicion", "mensaje"],
)
def test_texto_con_un_caracter_que_excel_no_admite(regla: object, invisible: str) -> None:
    """Revisión del 7-11-2026: un carácter de control (pegar desde Word mete «\\x0b» por
    un salto de línea) hacía fallar la tarea con un error interno que llevaba la opción
    al registro del servidor, o dejaba un XML que Excel pide reparar. Se rechaza al
    pedirlo, con el campo y qué hacer, y sin repetir el texto."""
    with pytest.raises(ConfiguracionInvalida, match="no admite") as error:
        validar_opciones_reglas({"reglas": [regla(invisible)]})  # type: ignore[operator]
    assert invisible not in error.value.mensaje
    assert "Elija" not in error.value.mensaje and "SI" not in error.value.mensaje


def test_saltos_de_linea_y_tabulador_si_valen_en_los_mensajes() -> None:
    validar_opciones_reglas(
        {
            "reglas": [
                {
                    "clase": "valores",
                    "columna": "B",
                    "tipo": "lista",
                    "valores": ["SI"],
                    "presentacion": {"mensaje_ayuda": "Primera línea\r\nSegunda\tlínea"},
                }
            ]
        }
    )


def test_la_longitud_se_cuenta_como_excel() -> None:
    """Excel cuenta en UTF-16: un emoji son dos. 120 emojis caben en los 225 caracteres de
    Python del mensaje de error, pero son 240 para Excel."""
    regla = {
        "clase": "valores",
        "columna": "B",
        "tipo": "lista",
        "valores": ["SI"],
        "presentacion": {"mensaje_error": "😀" * 120},
    }
    with pytest.raises(ConfiguracionInvalida, match=r"mensaje de error.*225"):
        validar_opciones_reglas({"reglas": [regla]})
    regla["presentacion"] = {"mensaje_error": "😀" * 112}  # 224 para Excel: cabe
    validar_opciones_reglas({"reglas": [regla]})


def test_formula_demasiado_larga() -> None:
    condiciones = [_si("A", "x" * 40) for _ in range(8)]
    with pytest.raises(ConfiguracionInvalida, match=r"«B».*255"):
        _plan(_dependencia(columna="B", condiciones=condiciones))


def test_mensaje_de_la_primera_regla() -> None:
    propia = Presentacion(titulo_error="Valor", mensaje_error="Elija SI o NO")
    otra = Presentacion(mensaje_error="Otro mensaje")
    plan = _plan(
        _dependencia(columna="B", condiciones=[_si("A")], presentacion=otra),
        _valores(columna="B", valores=["SI", "NO"], presentacion=propia),
    )
    validacion = _col(plan, "B").validacion
    assert validacion is not None
    assert (validacion.titulo_error, validacion.mensaje_error) == ("Valor", "Elija SI o NO")
    assert len(plan.avisos) == 1
    assert "«B»" in plan.avisos[0]


def test_mensaje_por_defecto() -> None:
    condiciones = [_si("A"), _si("C", "NO")]
    plan = _plan(_dependencia(columna="B", condiciones=condiciones))
    validacion = _col(plan, "B").validacion
    assert validacion is not None
    assert validacion.mensaje_error == (
        'Esta columna sólo se puede llenar si "A" es "SI" y "C" es "NO".'
    )
    alguna = _plan(_dependencia(columna="B", condiciones=condiciones, combinar="alguna"))
    validacion_alguna = _col(alguna, "B").validacion
    assert validacion_alguna is not None
    assert validacion_alguna.mensaje_error.endswith('"A" es "SI" o "C" es "NO".')
    assert plan.avisos == []


def test_mensaje_por_defecto_de_lista_con_dependencia() -> None:
    # Con la lista y un «sólo si», el aviso tiene que decir las dos cosas: si no,
    # quien escribe una opción válida con «A» vacía no entiende el rechazo.
    plan = _plan(
        _dependencia(columna="B", condiciones=[_si("A")]),
        _valores(columna="B", valores=["X", "Y"]),
    )
    validacion = _col(plan, "B").validacion
    assert validacion is not None
    assert validacion.mensaje_error == (
        'Escriba una de las opciones de la lista. Esta columna sólo se puede llenar si "A" es "SI".'
    )
    no_si = _plan(
        _valores(columna="B", tipo="entero", operador="mayor_que", valor_1="0"),
        _dependencia(columna="B", efecto="no_si", condiciones=[_si("C", "NO")]),
    )
    validacion_no_si = _col(no_si, "B").validacion
    assert validacion_no_si is not None
    assert validacion_no_si.mensaje_error == (
        'Escriba un número entero mayor que 0. Esta columna no se puede llenar si "C" es "NO".'
    )
    # «obligatoria_si» no valida: no entra en el mensaje.
    obligatoria = _plan(
        _valores(columna="B", valores=["X"]),
        _dependencia(columna="B", efecto="obligatoria_si", condiciones=[_si("A")]),
    )
    validacion_obligatoria = _col(obligatoria, "B").validacion
    assert validacion_obligatoria is not None
    assert validacion_obligatoria.mensaje_error == "Escriba una de las opciones de la lista."


def test_mensaje_por_defecto_largo_se_corta_entre_palabras() -> None:
    # Nombres largos de columna: el texto pasa de 225 aunque la fórmula quepa.
    larga = "COLUMNA CON UN NOMBRE MUY LARGO PARA LA CONDICION " + "X" * 30
    condiciones = [
        Condicion(columna=larga, operador="igual_a", valor=valor)
        for valor in ("UNO", "DOS", "TRES")
    ]
    regla = _dependencia(columna="B", condiciones=condiciones)
    plan = planificar([regla], [larga, "B", "C"], HOJA)
    validacion = _col(plan, "B").validacion
    assert validacion is not None
    mensaje = validacion.mensaje_error
    completo = "Esta columna sólo se puede llenar si " + " y ".join(
        f'"{larga}" es "{valor}"' for valor in ("UNO", "DOS", "TRES")
    )
    assert len(completo) > 225
    assert len(mensaje) <= 225
    assert mensaje.endswith("…")
    cortado = mensaje.removesuffix("…")
    assert completo.startswith(cortado)
    # Nunca a mitad de palabra: en el texto completo, tras lo cortado viene un espacio.
    assert not cortado.endswith(" ")
    assert completo[len(cortado)] == " "


def test_fecha_fuera_de_lo_que_admite_excel() -> None:
    # Excel cuenta las fechas desde 1900: una anterior daría un número de serie negativo.
    for fecha in ("0001-01-01", "1899-12-31"):
        with pytest.raises(ValidationError, match="entre 1900-01-01 y 9999-12-31"):
            _valores(tipo="fecha", operador="igual_a", valor_1=fecha)
    assert _valores(tipo="fecha", operador="igual_a", valor_1="1900-01-01")
    assert _valores(tipo="fecha", operador="igual_a", valor_1="9999-12-31")

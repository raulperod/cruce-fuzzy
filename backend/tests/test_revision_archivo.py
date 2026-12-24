"""«Revisar un archivo»: las revisiones por columna, la CURP contra su fila y la propuesta."""

from __future__ import annotations

import datetime as dt
import time
from collections.abc import Sequence
from typing import Any

import polars as pl
import pytest

from config import ajustes
from errores import ColumnaInexistente, ConfiguracionInvalida, TareaCancelada
from servicios.revision_archivo import (
    NIVEL_DE,
    TITULOS,
    ColumnaARevisar,
    Comparacion,
    ResultadoRevision,
    explicar,
    proponer,
    revisar,
    validar,
)
from tests.test_claves_oficiales import BUENA, con_digito, curp_de

HOY = dt.date(2026, 12, 23)
DESDE = dt.date(1900, 1, 1)


def por_fila(resultado: ResultadoRevision) -> list[list[str]]:
    motivos: list[list[str]] = [[] for _ in range(resultado.filas)]
    for fila, motivo in resultado.problemas.select("fila", "motivo").iter_rows():
        motivos[fila].append(motivo)
    return motivos


def motivos(valores: Any, **opciones: Any) -> list[list[str]]:
    datos = pl.DataFrame({"C": valores})
    return por_fila(revisar(datos, [ColumnaARevisar("C", **opciones)], None, HOY))


# --- Por columna -------------------------------------------------------------


def test_fechas() -> None:
    valores = [
        "31/02/2020",
        "03/25/2020",
        "24/12/2026",
        "23/12/2026",
        "01/01/1899",
        "05/03/21",
        "31/02/21",
        "99-03-05",
        "ayer",
        "S/D",
        None,
    ]
    assert motivos(valores, revision="fecha", desde=DESDE) == [
        ["fecha_ilegible"],
        ["fecha_ilegible"],
        ["fecha_futura"],
        [],
        ["fecha_fuera"],
        ["fecha_ano_corto"],
        ["fecha_ilegible"],
        ["fecha_ano_corto"],
        ["fecha_ilegible"],
        [],
        [],
    ]


def test_rango_incluido() -> None:
    valores = ["01/01/2020", "31/12/2020", "31/12/2019", "2021-01-01 00:00:00"]
    rango = {"desde": dt.date(2020, 1, 1), "hasta": dt.date(2020, 12, 31)}
    assert motivos(valores, revision="fecha", **rango) == [[], [], ["fecha_fuera"], ["fecha_fuera"]]


@pytest.mark.parametrize("tipo", [pl.Date, pl.Datetime("us")])
def test_fecha_de_excel_vale(tipo: Any) -> None:
    serie = pl.Series([dt.datetime(2020, 2, 1), None, dt.datetime(2030, 1, 1)]).cast(tipo)
    assert motivos(serie, revision="fecha", desde=DESDE) == [[], [], ["fecha_futura"]]


def test_futuras_permitidas() -> None:
    assert motivos(["24/12/2030"], revision="fecha", permitir_futuras=True) == [[]]


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("6621234567", []),
        ("662-123-45-67", []),
        ("(662) 123 4567", []),
        ("+52 662 123 4567", []),
        ("5216621234567", []),
        ("662.123.4567", []),
        ("662123456", ["telefono"]),
        ("66212345678", ["telefono"]),
        ("casa", ["telefono"]),
        ("6621234567 / 6627654321", ["telefono_varios"]),
        ("6621234567, 6627654321", ["telefono_varios"]),
        ("6621234567 6627654321", ["telefono_varios"]),
        ("6621234567 ext. 12", ["telefono_extension"]),
        ("662-123-4567 Ext12", ["telefono_extension"]),
        ("662–123—4567", []),
        ("0000000000", ["telefono_iguales"]),
    ],
)
def test_telefonos(valor: str, esperado: list[str]) -> None:
    assert motivos([valor], revision="telefono") == [esperado]


def test_telefono_como_numero() -> None:
    assert motivos([6621234567, None, 662], revision="telefono") == [[], [], ["telefono"]]


def test_codigo_postal() -> None:
    valores = ["83000", "01000", "1000", "830000", "8300A", "00000", "0000"]
    esperados = [[], [], ["cp_corto"], ["cp"], ["cp"], ["cp"], ["cp"]]
    assert motivos(valores, revision="cp") == esperados
    # Excel los guarda como número, y al leerlos pueden venir con decimales.
    assert motivos([83000, 1000], revision="cp") == [[], ["cp_corto"]]
    assert motivos([83000.0, 1000.0, None], revision="cp") == [[], ["cp_corto"], []]


@pytest.mark.parametrize(
    ("valor", "vale"),
    [
        ("ana@ejemplo.mx", True),
        ("ANA.RUIZ+1@sub.ejemplo.com.mx", True),
        ("ana@ejemplo", False),
        ("ana ruiz@ejemplo.mx", False),
        ("ana@@ejemplo.mx", False),
        ("ana@ejemplo.mx, luis@ejemplo.mx", False),
        ("@ejemplo.mx", False),
        ("ana@ejemplo..mx", False),
        ("ana@.mx", False),
        ("ejemplo.mx", False),
    ],
)
def test_correos(valor: str, vale: bool) -> None:
    assert motivos([valor], revision="correo") == [[] if vale else ["correo"]]


def test_claves() -> None:
    assert motivos([BUENA, f" {BUENA.lower()} ", BUENA[:-1]], revision="curp") == [
        [],
        [],
        ["curp_longitud"],
    ]
    assert motivos(["gode561231gr8", "GODE561231GR7"], revision="rfc") == [[], ["rfc_digito"]]


def test_obligatoria_cuenta_los_rellenos() -> None:
    valores = ["", None, "S/D", "-", "a"]
    assert motivos(valores, obligatoria=True) == [["vacia"]] * 4 + [[]]
    assert motivos(valores, revision="curp")[:4] == [[], [], [], []]


def test_repetidas() -> None:
    datos = pl.DataFrame({"C": ["a1", " A1 ", "b", None, None, "S/D", "S/D"]})
    resultado = revisar(datos, [ColumnaARevisar("C", sin_repetir=True)], None, HOY)
    assert por_fila(resultado) == [["repetida"], ["repetida"], [], [], [], [], []]
    # Las filas, como se ven en Excel.
    assert resultado.problemas.get_column("detalle").to_list() == ["3", "2"]


def test_muchas_repetidas() -> None:
    datos = pl.DataFrame({"C": ["a"] * 25})
    detalles = revisar(
        datos, [ColumnaARevisar("C", sin_repetir=True)], None, HOY
    ).problemas.get_column("detalle")
    assert detalles[0] == ", ".join(map(str, range(3, 23))) + " y 4 más"
    assert detalles[24] == ", ".join(map(str, range(2, 22))) + " y 4 más"


def test_orden_y_varios_en_una_celda() -> None:
    datos = pl.DataFrame({"A": ["x", "x"], "B": ["", ""]})
    resultado = revisar(
        datos,
        [
            ColumnaARevisar("B", obligatoria=True),
            ColumnaARevisar("A", revision="curp", sin_repetir=True),
        ],
        None,
        HOY,
    )
    assert resultado.problemas.select("fila", "columna", "motivo").rows() == [
        (fila, columna, motivo)
        for fila in (0, 1)
        for columna, motivo in (("A", "curp_longitud"), ("A", "repetida"), ("B", "vacia"))
    ]


def test_sin_problemas() -> None:
    resultado = revisar(
        pl.DataFrame({"C": ["a"]}), [ColumnaARevisar("C", obligatoria=True)], None, HOY
    )
    assert resultado.problemas.is_empty()
    assert resultado.problemas.columns == [
        "fila",
        "columna",
        "otra_columna",
        "nivel",
        "motivo",
        "detalle",
    ]


def test_archivo_sin_filas() -> None:
    datos = pl.DataFrame({"C": []}, schema={"C": pl.String})
    columnas = [ColumnaARevisar("C", revision="fecha", obligatoria=True, sin_repetir=True)]
    assert revisar(datos, columnas, None, HOY).problemas.is_empty()


@pytest.mark.parametrize(
    ("columnas", "comparacion", "error"),
    [
        ([], None, ConfiguracionInvalida),
        ([ColumnaARevisar("A")], None, ConfiguracionInvalida),
        ([ColumnaARevisar("A", obligatoria=True)] * 2, None, ConfiguracionInvalida),
        ([ColumnaARevisar("Z", obligatoria=True)], None, ColumnaInexistente),
        (
            [
                ColumnaARevisar(
                    "A", revision="fecha", desde=dt.date(2021, 1, 1), hasta=dt.date(2020, 1, 1)
                )
            ],
            None,
            ConfiguracionInvalida,
        ),
        ([], Comparacion(curp="A"), ConfiguracionInvalida),
        ([], Comparacion(curp="A", sexo="A"), ConfiguracionInvalida),
        ([], Comparacion(curp="A", paterno="B"), ConfiguracionInvalida),
        ([], Comparacion(curp="A", sexo="Z"), ColumnaInexistente),
        (
            [ColumnaARevisar(f"C{n}", obligatoria=True) for n in range(51)],
            None,
            ConfiguracionInvalida,
        ),
    ],
)
def test_peticiones_no_validas(
    columnas: list[ColumnaARevisar], comparacion: Comparacion | None, error: type[Exception]
) -> None:
    existentes = ["A", "B", *[f"C{n}" for n in range(51)]]
    with pytest.raises(error):
        validar(columnas, comparacion, existentes)


def test_peticion_valida() -> None:
    validar([], Comparacion(curp="A", sexo="B"), ["A", "B"])
    validar([ColumnaARevisar("A", sin_repetir=True)], None, ["A"])


def test_cada_motivo_tiene_su_texto() -> None:
    assert set(TITULOS) == set(NIVEL_DE)
    for motivo in NIVEL_DE:
        texto = explicar(motivo, "3", "OTRA")
        assert texto.endswith(".") and "{" not in texto, motivo


def test_cancelar() -> None:
    def progreso(*_: Any) -> None:
        raise TareaCancelada("se canceló")

    with pytest.raises(TareaCancelada):
        revisar(
            pl.DataFrame({"C": ["a"]}),
            [ColumnaARevisar("C", obligatoria=True)],
            None,
            HOY,
            progreso=progreso,
        )


# --- La CURP contra la fila ----------------------------------------------------


def contra(curps: Sequence[str | None], **otras: Any) -> list[list[str]]:
    """Compara con cada columna de ``otras``, que se llaman como su papel."""
    return por_fila(comparado(curps, **otras))


def comparado(curps: Sequence[str | None], **otras: Any) -> ResultadoRevision:
    datos = pl.DataFrame({"CURP": curps, **otras})
    return revisar(datos, [], Comparacion(curp="CURP", **{nombre: nombre for nombre in otras}), HOY)


def test_nacimiento() -> None:
    de_2001 = con_digito("BOXW010820HNERXNA")
    assert contra(
        [BUENA, BUENA, BUENA, de_2001, de_2001],
        nacimiento=["20/08/1931", "21/08/1931", "no sé", "20/08/2001", "20/08/1901"],
    ) == [[], ["no_es_nacimiento"], [], [], ["no_es_nacimiento"]]


def test_nacimiento_de_excel() -> None:
    fechas = [dt.date(1931, 8, 20), dt.date(1931, 8, 2)]
    assert contra([BUENA] * 2, nacimiento=fechas) == [[], ["no_es_nacimiento"]]


HOMBRE, MUJER = BUENA, con_digito("BOXW310820MNERXN0")


def test_sexo_con_palabras() -> None:
    assert contra(
        [HOMBRE, HOMBRE, MUJER, MUJER, HOMBRE],
        sexo=["Hombre", "MUJER", "femenino", "Masculino", "otro"],
    ) == [[], ["no_es_sexo"], [], ["no_es_sexo"], []]


def test_la_m_es_mujer_si_hay_h() -> None:
    assert contra([HOMBRE, MUJER, HOMBRE], sexo=["H", "M", "m"]) == [[], [], ["no_es_sexo"]]


def test_la_m_es_masculino_si_hay_f() -> None:
    assert contra([MUJER, HOMBRE, MUJER], sexo=["F", "M", "M"]) == [[], [], ["no_es_sexo"]]


@pytest.mark.parametrize("valores", [["M", "M", "M"], ["H", "F", "M"]])
def test_la_m_no_se_compara_si_no_se_sabe(valores: list[str]) -> None:
    resultado = comparado([HOMBRE, MUJER, HOMBRE], sexo=valores)
    assert resultado.problemas.is_empty()
    assert len(resultado.avisos) == 1 and "«M»" in resultado.avisos[0]


def test_sexo_x_no_se_compara() -> None:
    assert contra([con_digito("BOXW310820XNERXN0")], sexo=["H"]) == [[]]


def test_rfc_contra_curp() -> None:
    curp = curp_de("PEGLRRC")  # 1980-01-01
    assert contra(
        [curp] * 5 + [curp_de("XARALDL")],
        rfc=[
            "PEGL800101AB1",
            "PEGL-800101-AB1",
            "RUGL800101AB1",
            "ABC800101AB1",  # de empresa
            "mal",
            "ÑARA800101AB1",  # la CURP escribe X donde el RFC escribe Ñ
        ],
    ) == [[], [], ["no_es_rfc"], [], [], []]


def test_nombre_en_tres_columnas() -> None:
    assert contra(
        [curp_de("PEGLRRC")] * 3 + [curp_de("GAXJRXL")],
        nombre=["Lucero", "Ana", "S/D", "Julio"],
        paterno=["Pérez", "Pérez", "Pérez", "Garduño"],
        materno=["García", "García", "García", None],
    ) == [[], ["no_es_nombre"], [], []]


def test_nombre_y_apellidos_en_dos_columnas() -> None:
    assert contra(
        [curp_de("PEGLRRC")] * 2,
        nombre=["Lucero", "Ana"],
        paterno=["Pérez García", "Pérez García"],
    ) == [[], ["no_es_nombre"]]


def test_nombre_junto() -> None:
    assert contra(
        [curp_de("PEGLRRC")] * 3, nombre=["PEREZ GARCIA LUCERO", "ANA RUIZ MORA", "ANA"]
    ) == [[], ["no_es_nombre"], []]


def test_solo_se_comparan_las_curp_sin_errores() -> None:
    mal_digito = BUENA[:-1] + "8"
    assert contra(
        [BUENA[:-1], None, "S/D", mal_digito, "BOXW311320HNERXN09"], sexo=["MUJER"] * 5
    ) == [[], [], [], ["no_es_sexo"], []]


def test_el_problema_dice_la_otra_columna() -> None:
    (fila,) = comparado([HOMBRE], sexo=["MUJER"]).problemas.iter_rows(named=True)
    assert (fila["columna"], fila["otra_columna"], fila["nivel"]) == ("CURP", "sexo", "error")
    assert "«sexo»" in explicar(fila["motivo"], fila["detalle"], fila["otra_columna"])


# --- La propuesta --------------------------------------------------------------


def propuesta(**columnas: Any) -> dict[str, ColumnaARevisar]:
    return {c.nombre: c for c in proponer(pl.DataFrame(columnas))[0]}


@pytest.mark.parametrize(
    ("nombre", "valor", "revision"),
    [
        ("CURP", None, "curp"),
        ("curp_alumno", BUENA[:-1], "curp"),
        ("R.F.C.", "GODE-561231", "rfc"),
        # Hablan de la clave, pero no la llevan.
        ("ESTATUS CURP", BUENA, "curp"),
        ("ESTATUS CURP", "VALIDADA", None),
        ("TIENE RFC", "SI", None),
        ("CURP", "PENDIENTE", None),
        ("Fecha de Nacimiento", "01/02/2020", "fecha"),
        ("FECHA ALTA", "05/03/21", "fecha"),
        ("FECHA ALTA", None, "fecha"),
        ("Teléfono", "x", "telefono"),
        ("Celular", "x", "telefono"),
        ("C.P.", "x", "cp"),
        ("Código Postal", "x", "cp"),
        ("Correo electrónico", "x", "correo"),
        ("E-mail", "x", "correo"),
        ("Descripción", "x", None),
        ("Tel_responsable_nombre", "x", None),
        ("CPU", "x", None),
        ("Fechado por", "x", None),
        ("Lugar de nacimiento", "SONORA", None),
        ("Vigencia", "VIGENTE", None),
        ("FOLIO", "6621234567", None),
        ("CLAVE", BUENA, "curp"),
        ("CLAVE", "GODE561231GR8", "rfc"),
        ("CONTACTO", "ana@ejemplo.mx", "correo"),
    ],
)
def test_revision_propuesta(nombre: str, valor: str | None, revision: str | None) -> None:
    columnas, _ = proponer(pl.DataFrame({nombre: [valor]}, schema={nombre: pl.String}))
    assert [(c.nombre, c.revision) for c in columnas] == [(nombre, revision)]


def test_por_el_contenido_hace_falta_el_80_por_ciento() -> None:
    assert propuesta(CLAVE=[BUENA] * 8 + ["x"] * 2)["CLAVE"].revision == "curp"
    assert propuesta(CLAVE=[BUENA] * 79 + ["x"] * 21)["CLAVE"].revision is None


def test_opciones_propuestas() -> None:
    columnas = propuesta(
        CURP=[BUENA], RFC=["GODE561231GR8"], ALTA=[dt.date(2020, 1, 1)], VIGENCIA=["01/01/2030"]
    )
    assert columnas["CURP"].sin_repetir and not columnas["RFC"].sin_repetir
    assert columnas["ALTA"] == ColumnaARevisar("ALTA", revision="fecha", desde=DESDE)
    assert columnas["VIGENCIA"].permitir_futuras
    assert not any(c.obligatoria for c in columnas.values())


def test_comparacion_propuesta() -> None:
    nombres = [
        "CURP TUTOR",
        "CURP",
        "NOMBRE(S)",
        "PRIMER APELLIDO",
        "SEGUNDO APELLIDO",
        "SEXO",
        "R.F.C.",
        "FECHA DE ALTA",
        "FECHA DE NACIMIENTO",
        "NOMBRE DE LA ESCUELA",
    ]
    claves = {"CURP TUTOR": BUENA, "CURP": BUENA, "R.F.C.": "GODE561231GR8"}
    datos = pl.DataFrame({nombre: [claves.get(nombre, "01/02/2020")] for nombre in nombres})
    assert proponer(datos)[1] == Comparacion(
        curp="CURP",
        nacimiento="FECHA DE NACIMIENTO",
        sexo="SEXO",
        rfc="R.F.C.",
        nombre="NOMBRE(S)",
        paterno="PRIMER APELLIDO",
        materno="SEGUNDO APELLIDO",
    )


def test_comparacion_con_el_nombre_completo() -> None:
    datos = pl.DataFrame({"CURP": [BUENA], "Nombre completo": ["ANA RUIZ MORA"]})
    assert proponer(datos)[1] == Comparacion(curp="CURP", nombre="Nombre completo")


@pytest.mark.parametrize(
    "columnas",
    [
        # Sólo el nombre de pila, o un solo apellido: no cuadraría casi ninguna fila buena.
        {"NOMBRE": ["ANA MARIA"], "AP1": ["RUIZ"], "AP2": ["MORA"]},
        {"NOMBRE": ["ANA"], "APELLIDO PATERNO": ["RUIZ"]},
        {"NOMBRE": ["ANA"], "APELLIDO": ["RUIZ"]},
    ],
)
def test_sin_los_dos_apellidos_no_se_propone_el_nombre(columnas: dict[str, list[str]]) -> None:
    assert proponer(pl.DataFrame({"CURP": [BUENA], **columnas}))[1] is None


def test_apellidos_juntos_se_proponen() -> None:
    datos = pl.DataFrame({"CURP": [BUENA], "NOMBRE": ["ANA"], "APELLIDOS": ["RUIZ MORA"]})
    assert proponer(datos)[1] == Comparacion(curp="CURP", nombre="NOMBRE", paterno="APELLIDOS")


@pytest.mark.parametrize("nombres", [["CURP"], ["CURP", "FOLIO"], ["SEXO", "NOMBRE"]])
def test_sin_nada_que_comparar(nombres: list[str]) -> None:
    assert proponer(pl.DataFrame({nombre: ["x"] for nombre in nombres}))[1] is None


def test_se_proponen_cincuenta_como_mucho() -> None:
    datos = pl.DataFrame({f"CORREO {n}": ["x"] for n in range(60)})
    assert [c.revision for c in proponer(datos)[0]] == ["correo"] * 50 + [None] * 10


def test_lo_propuesto_se_puede_revisar() -> None:
    datos = pl.DataFrame({"CURP": [BUENA], "SEXO": ["H"], "FOLIO": [1], "FECHA": ["01/01/2020"]})
    columnas, comparacion = proponer(datos)
    pedidas = [c for c in columnas if c.revision or c.sin_repetir]
    validar(pedidas, comparacion, datos.columns)
    assert revisar(datos, pedidas, comparacion, HOY).problemas.is_empty()


def test_la_curp_de_otra_persona_se_puede_repetir() -> None:
    """Dos hermanos llevan la misma CURP de su tutor."""
    columnas = propuesta(CURP=[BUENA], **{"CURP DEL TUTOR": [BUENA]})
    assert columnas["CURP"].sin_repetir
    assert columnas["CURP DEL TUTOR"].revision == "curp"
    assert not columnas["CURP DEL TUTOR"].sin_repetir


@pytest.mark.parametrize("trozo", ["1", "1 ", " ", ",", "-", "1/", "ext ", "a@", "."])
@pytest.mark.parametrize("revision", ["telefono", "correo", "fecha", "cp", "curp", "rfc"])
def test_una_celda_enorme_no_bloquea(trozo: str, revision: Any) -> None:
    """Una expresión regular cuadrática paraba el servidor medio minuto por celda."""
    inicio = time.perf_counter()
    motivos(["x" + trozo * (32_000 // len(trozo)) + "x"], revision=revision)
    assert time.perf_counter() - inicio < 1


def test_se_guardan_los_primeros_y_se_cuentan_todos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ajustes, "max_filas_excel", 4)
    datos = pl.DataFrame({"A": ["a"] * 5, "B": ["", "x", "", "", ""], "C": ["a"] * 5})
    columnas = [
        ColumnaARevisar("C", sin_repetir=True),
        ColumnaARevisar("A", revision="rfc"),
        ColumnaARevisar("B", obligatoria=True),
    ]
    resultado = revisar(datos, columnas, None, HOY)
    # Los de las primeras filas, no los de la primera columna que se revisó.
    assert resultado.problemas.select("fila", "columna").rows() == [
        (0, "A"),
        (0, "B"),
        (0, "C"),
        (1, "A"),
    ]
    assert (resultado.total, resultado.filas_con_problema) == (14, 5)
    assert sorted(resultado.cuentas.select("columna", "motivo", "cuantos").rows()) == [
        ("A", "rfc_longitud", 5),
        ("B", "vacia", 4),
        ("C", "repetida", 5),
    ]
    assert any("14 problemas" in aviso for aviso in resultado.avisos)

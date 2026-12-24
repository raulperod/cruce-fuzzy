"""Abreviaturas equivalentes: «FCO. HDEZ.» se compara como «FRANCISCO HERNANDEZ»."""

from __future__ import annotations

import polars as pl
import pytest

from errores import ConfiguracionInvalida
from servicios.abreviaturas import CLASES, comprobar, palabras_de
from servicios.cruce_fuzzy import ConfiguracionCruce, ejecutar_cruce, preparar_candidatos_b
from servicios.duplicados import ConfiguracionDuplicados, buscar_duplicados
from servicios.normalizacion import OpcionesNormalizacion, normalizar_serie, normalizar_texto
from servicios.revision_cruce import buscar_candidatos, puntuar_parejas

SI = OpcionesNormalizacion(abreviaturas=True)


def con(*propias: tuple[str, str], **opciones: bool) -> OpcionesNormalizacion:
    return OpcionesNormalizacion(abreviaturas=True, equivalencias=propias, **opciones)


@pytest.mark.parametrize(
    ("abreviado", "completo"),
    [
        ("FCO. HDEZ. GLEZ.", "Francisco Hernández González"),
        ("Ma. Guadalupe López", "MARÍA GUADALUPE LOPEZ"),
        ("Ma.Guadalupe López", "MARÍA GUADALUPE LOPEZ"),
        ("Mª Elena Soto", "Maria Elena Soto"),
        ("Gpe Rdz Mtz", "Guadalupe Rodríguez Martínez"),
        ("Hdez Hdez Ma", "Hernández Hernández María"),
        ("Av. Juárez 12, Col. Centro", "Avenida Juárez 12 Colonia Centro"),
        ("Blvd. Morelos, Fracc. Las Lomas", "Boulevard Morelos Fraccionamiento Las Lomas"),
        ("Esc. Sec. Tec. No. 3", "Escuela Secundaria Técnica Número 3"),
        ("Esc. Prim. Nº3 Gral. Obregón", "Escuela Primaria Número 3 General Obregón"),
        ("Lote N° 3", "Lote Núm. 3"),
        ("M.ª Elena Soto", "María Elena Soto"),
        ("No. 3 No.4 (Nº 5)", "Número 3 Número 4 (Número 5)"),
    ],
)
def test_la_abreviatura_se_compara_como_la_palabra(abreviado: str, completo: str) -> None:
    assert normalizar_texto(abreviado, SI) == normalizar_texto(completo, SI)
    # Con la limpieza que sea: se reconoce aunque no se quiten acentos ni signos.
    suelta = con(minusculas=False, quitar_acentos=False)
    assert normalizar_texto(abreviado, suelta) == normalizar_texto(completo, suelta)
    assert normalizar_texto(abreviado) != normalizar_texto(completo)


def test_sin_quitar_la_puntuacion_tambien_se_reconoce() -> None:
    opciones = con(minusculas=False, quitar_acentos=False, quitar_puntuacion=False)
    assert normalizar_texto("FCO. Hdez. Ruiz", opciones) == "francisco hernandez Ruiz"
    assert normalizar_texto("Francisco HERNÁNDEZ Ruiz", opciones) == "francisco hernandez Ruiz"


@pytest.mark.parametrize(
    "texto",
    [
        "mario macias",
        "j perez",
        "c 5 de mayo",
        "calle 4 n 120",
        "no aplica",
        "no3",
        "ave maria",
        "secretos colima",
        "",
        "a  b",
    ],
)
def test_lo_que_no_es_una_abreviatura_se_queda(texto: str) -> None:
    opciones = con(colapsar_espacios=False)
    assert normalizar_texto(texto, opciones) == texto


def test_apagadas_no_cambian_nada() -> None:
    apagada = OpcionesNormalizacion(equivalencias=(("sep", "Secretaría"),))
    assert normalizar_texto("MA. DE LA SEP", apagada) == "ma de la sep"


def test_las_propias_mandan() -> None:
    propias = con(("SEP", "Secretaría de Educación Pública"), ("Col.", "Colegio"), ("sec", "sec"))
    assert normalizar_texto("S.E.P. y SEP", propias) == "s e p y secretaria de educacion publica"
    assert normalizar_texto("Col. México", propias) == "colegio mexico"
    assert normalizar_texto("Sec. 5 Ma.", propias) == "sec 5 maria"
    # Un significado escrito con otra abreviatura.
    assert normalizar_texto("X1", con(("x1", "Esc. Prim."))) == "escuela primaria"
    # «no» propia: deja de ser «número».
    assert normalizar_texto("No. 3", con(("No", "Noroeste"))) == "noroeste 3"


@pytest.mark.parametrize(
    ("propias", "uno", "otro"),
    [
        # Lo que da la lista también pasa por las propias.
        ([("Profesor", "Maestro")], "Prof. Juan", "Profesor Juan"),
        ([("Francisco", "Paco")], "Fco. Ruiz", "Paco Ruiz"),
        ([("SEP", "Sría. de Ed. Pública"), ("Ed", "Educación")], "SEP", "Sría. de Ed. Pública"),
        ([("ESC3", "Escuela No. 3")], "ESC3", "Esc. Número 3"),
        # En círculo: las dos son la misma, sin dar vueltas.
        ([("Pepe", "José"), ("José", "Pepe")], "Pepe Ruiz", "José Ruiz"),
        ([("N", "Norte")], "Calle 4 N 120", "Calle 4 Norte 120"),
        ([("Nº", "Noroeste")], "Nº 3", "Noroeste 3"),
        ([("N°", "Noroeste")], "N° 3", "Noroeste 3"),
    ],
)
def test_las_propias_se_combinan(propias: list[tuple[str, str]], uno: str, otro: str) -> None:
    for opciones in (con(*propias), con(*propias, minusculas=False, quitar_acentos=False)):
        assert normalizar_texto(uno, opciones) == normalizar_texto(otro, opciones)


def test_la_n_propia_no_quita_el_numero() -> None:
    assert normalizar_texto("N° 3 N 4", con(("N", "Norte"))) == "numero 3 norte 4"


def test_un_significado_largo_sin_pasar_a_minusculas() -> None:
    opciones = con(("SEP", "Secretaría de Educación Pública"), minusculas=False)
    largo = "SECRETARÍA DE EDUCACIÓN PÚBLICA"
    assert normalizar_texto("SEP", opciones) == normalizar_texto(largo, opciones)


def test_encadenar_demasiadas_se_rechaza() -> None:
    """Cada una lleva dos veces la siguiente: completas serían 2¹⁰⁰ palabras."""
    cadena = tuple((f"x{i}", f"x{i + 1} x{i + 1}") for i in range(100))
    with pytest.raises(ConfiguracionInvalida, match="demasiadas"):
        comprobar(cadena)


@pytest.mark.parametrize(
    ("propias", "dice"),
    [
        ((("a b", "algo"),), "una sola palabra"),
        ((("...", "algo"),), "una sola palabra"),
        ((("x", "--"),), "Falta el significado de la abreviatura «x»"),
        ((("", "Sección"),), "Falta la abreviatura de «Sección»"),
        ((("Sec.", "Sección"), ("SEC", "Secretaría")), "dos veces"),
    ],
)
def test_las_que_no_valen(propias: tuple[tuple[str, str], ...], dice: str) -> None:
    with pytest.raises(ConfiguracionInvalida, match=dice):
        comprobar(propias)


def test_repetida_con_el_mismo_significado_vale() -> None:
    comprobar((("Sec.", "Sección"), ("sec", "SECCION")))


def test_la_lista_incluida_no_se_contradice() -> None:
    """Cada abreviatura, una palabra, una vez y nunca el significado de otra: con ella dos
    palabras distintas y completas se tomarían por la misma."""
    vistas: dict[str, str] = {}
    significados = set()
    for _, pares in CLASES:
        for significado, abreviaturas in pares:
            assert len(palabras_de(significado)) == 1, significado
            significados.add(palabras_de(significado)[0])
            for abreviatura in abreviaturas:
                assert palabras_de(abreviatura) == [abreviatura]
                assert abreviatura not in vistas, abreviatura
                vistas[abreviatura] = significado
    assert not significados & set(vistas)


def test_una_serie_con_vacios() -> None:
    serie = pl.Series("x", ["Ma. Ruiz", None, "", "ma ruiz"])
    assert normalizar_serie(serie, SI).to_list() == ["maria ruiz", "", "", "maria ruiz"]
    assert normalizar_serie(pl.Series("x", [], dtype=pl.String), SI).to_list() == []


# --- En los trabajos ---------------------------------------------------------------------

A = pl.Series(["FCO. HDEZ. GLEZ.", "Otra persona"])
B = pl.Series(["María Secretos", "Francisco Hernández González"])


def test_al_cruzar() -> None:
    config = ConfiguracionCruce(umbral=95, normalizacion=SI)
    tabla = ejecutar_cruce(A, B, config).tabla
    assert tabla["puntuacion"].to_list() == [100, 0]
    # Lo que se enseña y se descarga es lo que venía.
    assert tabla["valor_comparado_b"].to_list()[0] == "Francisco Hernández González"
    assert ejecutar_cruce(A, B, ConfiguracionCruce(umbral=95)).tabla["puntuacion"][0] == 0
    assert puntuar_parejas(A[:1], B[1:], config).tolist() == [100]


@pytest.mark.parametrize(
    ("busqueda", "filas"),
    [("hdez", [1]), ("hernandez", [1]), ("sec", [0]), ("ma", [0]), ("fran", [1]), ("zz", [])],
)
def test_el_buscador_encuentra_lo_que_se_va_escribiendo(busqueda: str, filas: list[int]) -> None:
    """«sec» es el principio de «Secretos», no sólo «Secundaria»."""
    config = ConfiguracionCruce(normalizacion=SI)
    parejas, _ = buscar_candidatos(
        "x", preparar_candidatos_b(B, config), config, busqueda=busqueda, limite=5
    )
    assert [fila for fila, _ in parejas] == filas


@pytest.mark.parametrize(
    "busqueda", ["No. 3", "no 3", "Nº 3", "Sec. Tec. No. 3", "tec 3", "numero 3"]
)
def test_el_buscador_encuentra_un_numero(busqueda: str) -> None:
    config = ConfiguracionCruce(normalizacion=SI)
    escuelas = preparar_candidatos_b(pl.Series(["Esc. Sec. Tec. No. 3", "Esc. Prim. 8"]), config)
    parejas, _ = buscar_candidatos("x", escuelas, config, busqueda=busqueda, limite=5)
    assert [fila for fila, _ in parejas] == [0]


def test_el_buscador_sin_pasar_a_minusculas() -> None:
    config = ConfiguracionCruce(normalizacion=con(minusculas=False))
    preparado = preparar_candidatos_b(pl.Series(["FRANCISCO RUIZ"]), config)
    for busqueda in ("FRANC", "RUI"):
        assert buscar_candidatos("x", preparado, config, busqueda=busqueda, limite=5)[0]


def test_en_duplicados() -> None:
    serie = pl.Series(["GPE. RDZ. SOTO", "Guadalupe Rodríguez Soto", "Ana Paz"])
    con_ellas = buscar_duplicados(serie, None, ConfiguracionDuplicados(normalizacion=SI))
    sin_ellas = buscar_duplicados(serie, None, ConfiguracionDuplicados())
    assert (con_ellas.estadisticas.grupos, sin_ellas.estadisticas.grupos) == (1, 0)

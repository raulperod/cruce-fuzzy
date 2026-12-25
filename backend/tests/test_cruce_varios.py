"""Pruebas del cruce por varios datos, cada uno con su importancia."""

from __future__ import annotations

import random
from collections.abc import Sequence
from typing import Any

import numpy as np
import polars as pl
import pytest
from rapidfuzz import process

from config import ajustes
from errores import ConfiguracionInvalida
from servicios import cruce_varios
from servicios.cruce_fuzzy import ALGORITMOS, ConfiguracionCruce
from servicios.cruce_varios import (
    PESO_PRINCIPAL,
    PESOS,
    Importancia,
    ejecutar_cruce_varios,
    mejores_candidatos_varios,
    preparar_varios_b,
    prever_varios,
    puntuar_parejas_varios,
    unir_textos,
)

Fila = tuple[str | None, ...]


def series(filas: Sequence[Fila]) -> list[pl.Series]:
    """Un dato por posición, leído como lo leen las rutas."""
    return [
        unir_textos([pl.Series(list(columna), dtype=pl.String)], principal=dato == 0)
        for dato, columna in enumerate(zip(*filas, strict=True))
    ]


def cruzar(
    a: Sequence[Fila],
    b: Sequence[Fila],
    importancias: Sequence[Importancia] = ("media",),
    exactas: tuple[list[str | None], list[str | None]] | None = None,
    **opciones: Any,
) -> pl.DataFrame:
    """Una tupla por fila, el principal primero."""
    pesos = [PESO_PRINCIPAL, *(PESOS[importancia] for importancia in importancias)]
    otras: dict[str, Any] = (
        {"exacta_a": pl.Series(exactas[0]), "exacta_b": pl.Series(exactas[1])} if exactas else {}
    )
    config = ConfiguracionCruce(**opciones)
    return ejecutar_cruce_varios(series(a), series(b), pesos, config, **otras).tabla


def test_entre_homonimos_gana_el_domicilio_parecido() -> None:
    tabla = cruzar(
        [("Ana Ruiz", "Calle Roble 10")],
        [("Ana Ruiz", "Av. Hidalgo 900"), ("Ana Ruiz", "C. Roble 10")],
    )
    assert tabla["indice_b"].to_list() == [1]
    assert tabla["valor_comparado_b"].to_list() == ["Ana Ruiz"]


def test_el_total_es_la_media_con_pesos_hacia_abajo() -> None:
    parecidos = puntuar_parejas_varios(
        series([("abcde", "abcd")]), series([("abcde", "abxy")]), [4, 2], ConfiguracionCruce()
    )
    assert parecidos.por_dato[1].tolist() == [50]
    assert parecidos.total.tolist() == [83]


def test_lo_que_falta_no_cuenta_y_se_dice() -> None:
    tabla = cruzar([("Ana Ruiz", None)], [("Ana Ruiz", "Calle Roble 10")])
    fila = tabla.select("puntuacion", "parecido_0", "parecido_1", "comparados").row(0)
    assert fila == (100, 100, None, 1)


def test_sin_pareja_no_hay_parecidos() -> None:
    tabla = cruzar([("Ana Ruiz", "Centro")], [("Pedro Gil", "Centro")])
    fila = tabla.select("puntuacion", "parecido_0", "parecido_1", "comparados").row(0)
    assert fila == (0, None, None, None)


def test_sin_principal_no_hay_pareja() -> None:
    for a, b in ((("", "Centro"), ("", "Centro")), (("", "Centro"), ("Ana", "Centro"))):
        assert cruzar([a], [b], umbral=0)["estado"].to_list() == ["SIN_CRUCE"]


def test_dos_sd_no_son_un_parecido() -> None:
    assert cruzar([("Ana Ruiz", "S/D")], [("Ana Ruiz", "S/D")])["comparados"].to_list() == [1]


def test_a_igual_total_gana_la_de_mas_datos_y_despues_la_primera() -> None:
    b = [("Ana Ruiz", None), ("Ana Ruiz", "Centro"), ("Ana Ruiz", "Centro")]
    assert cruzar([("Ana Ruiz", "Centro")], b)["indice_b"].to_list() == [1]


def test_solo_el_principal_no_llega_por_redondeo() -> None:
    a, b = [("HCJJAAFJDCEAC", None)], [("HCJJAAFIDCEAD", "Centro")]
    assert cruzar(a, b)["estado"].to_list() == ["SIN_CRUCE"]
    parecidos = puntuar_parejas_varios(series(a), series(b), [4, 2], ConfiguracionCruce())
    assert parecidos.total.tolist() == parecidos.por_dato[0].tolist() == [84]


@pytest.mark.parametrize("en_bloque_desde", [1, 100_000])
def test_el_corte_no_pierde_un_principal_que_se_redondea_hacia_arriba(
    en_bloque_desde: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "celdas_minimas_matriz", en_bloque_desde)
    # El principal da 77,8, que cuenta como 78: con el domicilio igual son 85 justos.
    tabla = cruzar([("ADDABCCDB", "Centro")], [("ADDACCCEB", "Centro")])
    assert tabla["puntuacion"].to_list() == [85]


def test_uno_a_uno_atiende_antes_a_la_de_mas_datos() -> None:
    a = [("Ana Ruiz", None), ("Ana Ruiz", "Centro")]
    tabla = cruzar(a, [("Ana Ruiz", "Centro")], permitir_multiples=False)
    assert tabla["indice_b"].to_list() == [None, 0]


def test_exacta_dentro_de_cada_dato() -> None:
    tabla = cruzar(
        [("Ana Ruiz", "Centro"), ("Ana Ruiz", "Centro")],
        [("Ana Ruiz", "Centro"), ("Ana Ruiz", "Norte 5")],
        importancias=("baja",),
        umbral=80,
        exactas=(["2", None], ["1", "2"]),
    )
    assert tabla["indice_b"].to_list() == [1, None]


def test_exacta_pide_las_dos() -> None:
    uno = series([("Ana", "Centro")])
    with pytest.raises(ConfiguracionInvalida):
        ejecutar_cruce_varios(uno, uno, [4, 2], exacta_a=pl.Series(["1"]))


def test_unir_textos() -> None:
    partes = [
        pl.Series(["RUIZ", "RUIZ", "N/A", None]),
        pl.Series(["GIL", None, "s/d", ""]),
        pl.Series([1.0, 2.0, None, None]),
    ]
    assert unir_textos(partes, principal=True).to_list() == ["RUIZ GIL 1", "RUIZ 2", "", ""]
    assert unir_textos(partes[:1], principal=False).to_list() == ["RUIZ", "RUIZ", "", ""]
    # Un principal de una sola columna es el de siempre: ni una copia.
    assert unir_textos(partes[:1], principal=True) is partes[0]


# --- Contra una versión sencilla que compara todo con todo --------------------


def _parecido(a: str, b: str, algoritmo: str, corte: int | None = None) -> int:
    escala = ALGORITMOS[algoritmo]
    return int(process.cdist([a], [b], scorer=escala, score_cutoff=corte, dtype=np.uint8)[0, 0])


def _referencia(
    a: list[Fila],
    b: list[Fila],
    pesos: list[int],
    umbral: int,
    exactas: tuple[list[str | None], list[str | None]] | None,
    multiples: bool,
    algoritmo: str,
) -> list[tuple[Any, ...]]:
    """(fila de B, total, parecidos…, comparados) por fila de A, según la especificación."""
    memoria: dict[tuple[Any, ...], tuple[int, list[int | None], int] | None] = {}

    def pareja(fila_a: Fila, fila_b: Fila) -> tuple[int, list[int | None], int] | None:
        clave = (fila_a, fila_b)
        if clave not in memoria:
            memoria[clave] = calcular(fila_a, fila_b)
        return memoria[clave]

    def calcular(fila_a: Fila, fila_b: Fila) -> tuple[int, list[int | None], int] | None:
        if not fila_a[0] or not fila_b[0]:
            return None
        parecidos = [
            _parecido(x.lower(), y.lower(), algoritmo) if x and y else None
            for x, y in zip(fila_a, fila_b, strict=True)
        ]
        presentes = [(s, p) for s, p in zip(parecidos, pesos, strict=True) if s is not None]
        total = sum(s * p for s, p in presentes) // sum(p for _, p in presentes)
        if len(presentes) == 1:
            total = _parecido(fila_a[0].lower(), fila_b[0].lower(), algoritmo, umbral)
        return (total, parecidos, len(presentes)) if total >= umbral else None

    candidatas = []
    for fila, fila_a in enumerate(a):
        mejor = None
        for otra, fila_b in enumerate(b):
            if exactas and (not exactas[0][fila] or exactas[0][fila] != exactas[1][otra]):
                continue
            puntos = pareja(fila_a, fila_b)
            if puntos and (mejor is None or (puntos[0], puntos[2]) > (mejor[1][0], mejor[1][2])):
                mejor = (otra, puntos)
        candidatas.append(mejor)

    libres: dict[Any, list[int]] = {}
    for otra, fila_b in enumerate(b):
        clave = (tuple((x or "").lower() for x in fila_b), exactas[1][otra] if exactas else None)
        libres.setdefault(clave, []).append(otra)

    salida: list[tuple[Any, ...]] = [(None, 0, *[None] * len(pesos), None)] * len(a)
    con_pareja = [(fila, mejor) for fila, mejor in enumerate(candidatas) if mejor]
    for fila, (otra, (total, parecidos, cuantos)) in sorted(
        con_pareja, key=lambda par: (-par[1][1][0], -par[1][1][2], par[0])
    ):
        if not multiples:
            iguales = libres[
                (
                    tuple((x or "").lower() for x in b[otra]),
                    exactas[1][otra] if exactas else None,
                )
            ]
            if not iguales:
                continue
            otra = iguales.pop(0)
        salida[fila] = (otra, total, *parecidos, cuantos)
    return salida


def _al_azar(semilla: int, filas: int = 45) -> tuple[list[Fila], list[Fila], list[int]]:
    azar = random.Random(semilla)
    palabras = ["ANA", "ANNA", "LUIS", "LUISA", "RUIZ", "RUIS", "GIL", "GILL"]
    otros = ["CENTRO", "CENTRAL", "NORTE", "NORTE 5", "SUR", "ROBLE 10", "ROBLES 1"]
    cuantos = 1 + semilla % 3

    def lado() -> list[Fila]:
        return [
            (
                "" if azar.random() < 0.1 else " ".join(azar.choices(palabras, k=2)),
                *("" if azar.random() < 0.25 else azar.choice(otros) for _ in range(cuantos)),
            )
            for _ in range(filas)
        ]

    pesos = [PESO_PRINCIPAL, *(azar.choice((1, 2, 3)) for _ in range(cuantos))]
    return lado(), lado(), pesos


COLUMNAS = ["indice_b", "puntuacion"]


def _comparar(
    semilla: int, umbral: int, exacta: str, multiples: bool, algoritmo: str = "token_sort_ratio"
) -> None:
    a, b, pesos = _al_azar(semilla)
    azar = random.Random(semilla + 100)
    exactas = None
    if exacta != "sin":
        distintos = 3 if exacta == "pocas" else 40

        def datos() -> list[str | None]:
            return [None if azar.random() < 0.1 else str(azar.randrange(distintos)) for _ in a]

        exactas = (datos(), datos())
    config = ConfiguracionCruce(
        umbral=umbral, permitir_multiples=multiples, algoritmo=algoritmo, tamano_bloque=7
    )
    otras: dict[str, Any] = (
        {"exacta_a": pl.Series(exactas[0]), "exacta_b": pl.Series(exactas[1])} if exactas else {}
    )
    tabla = ejecutar_cruce_varios(series(a), series(b), pesos, config, **otras).tabla
    columnas = [*COLUMNAS, *(f"parecido_{i}" for i in range(len(pesos))), "comparados"]
    esperado = _referencia(a, b, pesos, umbral, exactas, multiples, algoritmo)
    # Sólo las filas distintas: comparar las listas enteras tarda minutos en explicarse.
    obtenido = tabla.select(columnas).rows()
    distintas = [
        (i, x, y) for i, (x, y) in enumerate(zip(obtenido, esperado, strict=True)) if x != y
    ]
    assert not distintas, f"fila, obtenido, esperado: {distintas[0]}"


@pytest.mark.parametrize("multiples", [True, False])
@pytest.mark.parametrize("exacta", ["sin", "pocas", "muchas"])
@pytest.mark.parametrize("umbral", [0, 40, 85, 100])
@pytest.mark.parametrize("semilla", range(6))
def test_da_lo_mismo_que_la_referencia(
    semilla: int, umbral: int, exacta: str, multiples: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "max_parejas_por_tanda", 50)
    monkeypatch.setattr(ajustes, "max_celdas_tabla_dato", 0 if semilla % 2 else 10_000)
    # Siempre con matrices enteras, según convenga, o nunca.
    monkeypatch.setattr(cruce_varios, "_PARTE_EN_MATRICES", (-1, 0.05, 2)[semilla % 3])
    # Grupos exactos por los dos caminos: en bloque y enumerando sus parejas.
    monkeypatch.setattr(ajustes, "celdas_minimas_matriz", 100 if semilla % 2 else 100_000)
    _comparar(semilla, umbral, exacta, multiples)


@pytest.mark.parametrize("algoritmo", ALGORITMOS)
def test_cada_algoritmo_da_lo_mismo_que_la_referencia(algoritmo: str) -> None:
    _comparar(2, 70, "sin", True, algoritmo)


# --- Límites -------------------------------------------------------------------


@pytest.mark.parametrize("umbral", [0, 85])
def test_las_tandas_no_pasan_del_tope(umbral: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cruce_varios, "_PARTE_EN_MATRICES", 2)
    monkeypatch.setattr(ajustes, "max_parejas_por_tanda", 1_000)
    tamanos: list[int] = []
    original = cruce_varios._Comparador.completar

    def espia(self: Any, x: np.ndarray, y: np.ndarray, principal: np.ndarray) -> Any:
        tamanos.append(len(x))
        return original(self, x, y, principal)

    monkeypatch.setattr(cruce_varios._Comparador, "completar", espia)
    filas: list[Fila] = [("Ana Ruiz", f"Calle {i}") for i in range(300)]
    tabla = cruzar(filas, filas, umbral=umbral)
    assert tabla["indice_b"].to_list() == list(range(300))
    assert sum(tamanos) == 90_000
    assert max(tamanos) <= 1_000


@pytest.mark.parametrize("folio", [True, False])
def test_se_cancela_entre_tandas(folio: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    class Parada(Exception):
        pass

    monkeypatch.setattr(ajustes, "max_parejas_por_tanda", 5)
    avisos = 0

    def progreso(fase: str, hechas: int, total: int) -> None:
        nonlocal avisos
        assert hechas <= total
        if fase == "comparando":
            avisos += 1
            if avisos == 2:
                raise Parada

    lado = series([(f"NOMBRE {i}", "Centro") for i in range(40)])
    datos = pl.Series([str(i) for i in range(40)])
    otras: dict[str, Any] = {"exacta_a": datos, "exacta_b": datos} if folio else {}
    with pytest.raises(Parada):
        ejecutar_cruce_varios(
            lado, lado, [4, 2], ConfiguracionCruce(tamano_bloque=4), progreso, **otras
        )


def test_no_informa_por_cada_grupo() -> None:
    avisos: list[tuple[int, int]] = []

    def progreso(fase: str, hechas: int, total: int) -> None:
        if fase == "comparando":
            avisos.append((hechas, total))

    lado = series([(f"NOMBRE {i}", "Centro") for i in range(5_000)])
    folios = pl.Series([str(i) for i in range(5_000)])
    resultado = ejecutar_cruce_varios(
        lado, lado, [4, 2], progreso=progreso, exacta_a=folios, exacta_b=folios
    )
    assert resultado.estadisticas.cruzadas == 5_000
    assert len(avisos) <= 10
    assert avisos[-1] == (5_000, 5_000)


def test_archivo_b_sin_filas() -> None:
    vacio = [pl.Series([], dtype=pl.String)] * 2
    tabla = ejecutar_cruce_varios(series([("Ana", "Centro")]), vacio, [4, 2]).tabla
    assert tabla["estado"].to_list() == ["SIN_CRUCE"]


def test_prever_varios(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ajustes, "celdas_minimas_matriz", 1)
    a, b, _ = _al_azar(3, filas=200)
    lado_a, lado_b = series(a)[:2], series(b)[:2]
    alto, _ = prever_varios(lado_a, lado_b, [4, 2], ConfiguracionCruce(umbral=100))
    bajo, comunes = prever_varios(lado_a, lado_b, [4, 2], ConfiguracionCruce(umbral=50))
    assert 0 < alto < bajo
    assert comunes == 0
    unos, otros = pl.Series(["1"] * 200), pl.Series(["2"] * 200)
    config = ConfiguracionCruce()
    assert prever_varios(lado_a, lado_b, [4, 2], config, unos, otros) == (0, 0)
    con_dato, comunes = prever_varios(lado_a, lado_b, [4, 2], config, unos, unos)
    assert con_dato > 0 and comunes == 1


def test_si_pasan_casi_todas_no_se_comparan_una_a_una(monkeypatch: pytest.MonkeyPatch) -> None:
    # Con el umbral bajo, el domicilio de cada pareja por separado tardaba decenas de veces
    # más que la matriz de los dos domicilios.
    a, b, _ = _al_azar(3, 120)
    esperada = _comparar_tabla(a, b)
    monkeypatch.setattr(ajustes, "max_celdas_tabla_dato", 0)
    monkeypatch.setattr(ajustes, "celdas_minimas_matriz", 1)
    sueltas = []
    original = process.cpdist

    def espia(x: Any, y: Any, **opciones: Any) -> Any:
        sueltas.append(len(x))
        return original(x, y, **opciones)

    monkeypatch.setattr(process, "cpdist", espia)
    assert _comparar_tabla(a, b).equals(esperada)
    assert sum(sueltas) < 1_000


def test_las_matrices_tampoco_pasan_del_tope(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ajustes, "max_parejas_por_tanda", 1_000)
    monkeypatch.setattr(ajustes, "max_celdas_tabla_dato", 3_000)
    tamanos = []
    original = cruce_varios._mejor_por_matrices

    def espia(*args: Any) -> Any:
        for parejas in original(*args):
            tamanos.append(len(parejas[0]) * len(args[2].codigos))
            yield parejas

    monkeypatch.setattr(cruce_varios, "_mejor_por_matrices", espia)
    lado = [(f"ANA RUIZ {i}", f"CALLE {i}") for i in range(100)]
    assert cruzar(lado, lado, umbral=0)["indice_b"].to_list() == list(range(100))
    assert sum(tamanos) == 10_000 and max(tamanos) == 1_000


@pytest.mark.parametrize("parte", [-1, 2])
def test_una_que_no_llega_por_redondeo_no_tapa_a_la_que_si(
    parte: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cruce_varios, "_PARTE_EN_MATRICES", parte)
    monkeypatch.setattr(ajustes, "celdas_minimas_matriz", 1)
    # La primera da 79,5, que redondeado empata con los 80 justos de la segunda.
    b = [("A" * 33 + "B" * 10, None), ("A" * 32 + "B" * 8, None)]
    assert cruzar([("A" * 40, "Centro")], b, umbral=80)["indice_b"].to_list() == [1]


def _comparar_tabla(a: Sequence[Fila], b: Sequence[Fila]) -> pl.DataFrame:
    return cruzar(a, b, ("media",) * (len(a[0]) - 1), umbral=30)


def test_sin_principal_se_dice_lo_que_si_esta() -> None:
    parecidos = puntuar_parejas_varios(
        series([(None, "Calle Roble 10")]),
        series([("Ana Ruiz", "Calle Roble 10")]),
        [4, 2],
        ConfiguracionCruce(),
    )
    assert parecidos.de(0) == [None, 100]
    assert parecidos.total.tolist() == [0]
    assert parecidos.comparados.tolist() == [1]


def test_una_sin_principal_no_es_candidata() -> None:
    b = preparar_varios_b(series([(None, "Centro")]), ConfiguracionCruce())
    a = series([("Ana Ruiz", "Centro")])
    assert mejores_candidatos_varios(a, b, [4, 2], ConfiguracionCruce()) == [None]


def test_los_datos_exactos_en_comun_cuentan_aunque_falte_el_principal() -> None:
    a, b = series([("Ana", "Centro"), (None, "Sur")]), series([("Ana", "Centro")])
    exacta_a, exacta_b = pl.Series(["1", "2"]), pl.Series(["2"])
    assert prever_varios(a, b, [4, 2], ConfiguracionCruce(), exacta_a, exacta_b) == (0, 1)

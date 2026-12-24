"""Motor de «Encontrar duplicados», sin levantar la aplicación."""

from __future__ import annotations

import datetime as dt
import time
from typing import Any

import numpy as np
import polars as pl
import pytest
from rapidfuzz import fuzz

from errores import ColumnaSinDatos, ConfiguracionInvalida, TareaCancelada
from servicios.cruce_fuzzy import ALGORITMOS
from servicios.duplicados import (
    ConfiguracionDuplicados,
    ResultadoDuplicados,
    _celdas_no_nulas,
    buscar_duplicados,
    componentes,
    construir_salida,
    estimar_comparaciones,
    filas_ordenadas,
)

JOSE = ["José Pérez López", "Ana Ruiz", "JOSE PEREZ LOPEZ", "Jose Peres Lopez"]


def buscar(
    valores: list[Any], exactos: list[Any] | pl.Series | None = None, **config: Any
) -> ResultadoDuplicados:
    serie = pl.Series("NOMBRE", valores, dtype=pl.String)
    exacta = None
    if isinstance(exactos, pl.Series):
        exacta = exactos
    elif exactos is not None:
        exacta = pl.Series("EXACTA", exactos, dtype=pl.String)
    return buscar_duplicados(serie, exacta, ConfiguracionDuplicados(**config))


def grupos(resultado: ResultadoDuplicados) -> list[int | None]:
    return resultado.tabla.get_column("grupo").to_list()


def test_exactos_y_escritos_distinto_mismo_grupo() -> None:
    resultado = buscar(JOSE)
    assert grupos(resultado) == [1, None, 1, 1]
    assert resultado.tabla.get_column("parecido").to_list()[0] == 100


def test_numeracion_por_primera_aparicion() -> None:
    valores = ["Beatriz Soto", "Arturo Vega", "BEATRIZ SOTO", "Arturo Vega"]
    primero = buscar(valores)
    assert grupos(primero) == [1, 2, 1, 2]
    assert primero.tabla.equals(buscar(valores).tabla)


def test_exacta_separa_homonimos() -> None:
    resultado = buscar(
        ["Juan Lopez", "Juan Lopez", "Juan Lopez"],
        ["1990-01-01", "1985-05-05", " 1990-01-01 "],
    )
    assert grupos(resultado) == [1, None, 1]


def test_exacta_sin_distinguir_mayusculas() -> None:
    assert grupos(buscar(["Ana Ruiz", "Ana Ruiz"], ["SONORA", "sonora"])) == [1, 1]


def test_exacta_con_fechas() -> None:
    fechas = pl.Series(
        "FECHA", [dt.date(1990, 1, 1), dt.date(1985, 5, 5), dt.date(1990, 1, 1)], dtype=pl.Date
    )
    assert grupos(buscar(["Juan Lopez"] * 3, fechas)) == [1, None, 1]


@pytest.mark.parametrize("relleno", ["S/D", "N/A", "-", "00/00/0000"])
def test_exacta_un_relleno_es_sin_dato(relleno: str) -> None:
    """«S/D» en dos filas no es el mismo dato: juntaba a dos homónimos en un grupo."""
    resultado = buscar(["Juan Lopez"] * 4, [relleno, relleno, "1990-01-01", "1990-01-01"])
    assert grupos(resultado) == [None, None, 1, 1]
    assert resultado.estadisticas.filas_sin_dato == 2


def test_exacta_con_fechas_escritas_en_varios_formatos() -> None:
    fechas = ["05/03/1980", "1980-03-05", "S/D", "03/05/1980"]
    assert grupos(buscar(["Juan Lopez"] * 4, fechas)) == [1, 1, None, None]


def test_cadena_marcada_revisar() -> None:
    a, b, c = "abcdefghijklmnopqrst", "abcdefghijklmnopqrxy", "abcdefghijklmnopwxyz"
    assert fuzz.ratio(a, b) >= 90 and fuzz.ratio(b, c) >= 90 and fuzz.ratio(a, c) < 90
    resultado = buscar([a, b, c], algoritmo="ratio", umbral=90)
    assert grupos(resultado) == [1, 1, 1]
    assert resultado.tabla.get_column("revisar").to_list() == [True, True, True]
    assert resultado.estadisticas.grupos_revisar == 1


def test_grupo_que_se_parece_entero_no_se_marca() -> None:
    resultado = buscar(["Jose Perez Lopez", "Jose Peres Lopez", "José Pérez López"])
    assert grupos(resultado) == [1, 1, 1]
    assert not any(resultado.tabla.get_column("revisar").to_list())
    assert resultado.estadisticas.grupos_revisar == 0


def test_vacios_sin_grupo_y_contados() -> None:
    resultado = buscar(["Ana Ruiz", None, "  ", "Ana Ruiz"])
    assert resultado.estadisticas.filas_sin_dato == 2
    assert grupos(resultado) == [1, None, None, 1]

    con_exacta = buscar(["Ana Ruiz"] * 4, [None, "x", "x", "x"])
    assert con_exacta.estadisticas.filas_sin_dato == 1
    assert grupos(con_exacta) == [None, 1, 1, 1]


def test_columna_toda_vacia() -> None:
    resultado = buscar([None, ""])
    assert resultado.estadisticas.grupos == 0
    assert resultado.estadisticas.filas_sin_dato == 2


def test_una_fila() -> None:
    assert buscar(["Ana"]).estadisticas.grupos == 0


def test_sin_filas_es_error() -> None:
    with pytest.raises(ColumnaSinDatos):
        buscar([])


def test_nunca_consigo_misma() -> None:
    resultado = buscar(["Beatriz Soto", "Arturo Vega", "Juan Lopez"])
    assert resultado.estadisticas.grupos == 0
    assert resultado.tabla.get_column("parecido").null_count() == 3


def test_grupo_grande_marcado() -> None:
    resultado = buscar(["Ana Ruiz"] * 60, max_filas_grupo=50)
    assert set(grupos(resultado)) == {1}
    assert all(resultado.tabla.get_column("revisar").to_list())
    assert resultado.estadisticas.grupos_grandes == 1
    assert resultado.estadisticas.mayor_grupo == 60


def test_umbral_100_solo_identicos_tras_limpiar() -> None:
    assert grupos(buscar(["Pérez", "PEREZ", "Peres"], umbral=100)) == [1, 1, None]


@pytest.mark.parametrize("algoritmo", list(ALGORITMOS))
def test_cinco_algoritmos(algoritmo: str) -> None:
    resultado = buscar(JOSE, algoritmo=algoritmo, umbral=80)
    assert grupos(resultado)[0] == grupos(resultado)[3] == 1


def test_cancelar() -> None:
    def progreso(fase: str, hechas: int, total: int) -> None:
        if fase == "comparando":
            raise TareaCancelada("cancelada")

    with pytest.raises(TareaCancelada):
        buscar_duplicados(pl.Series(JOSE), None, ConfiguracionDuplicados(), progreso)


def test_componentes_cadena_larga() -> None:
    orden = np.random.default_rng(3).permutation(1000)
    origen = np.arange(1000, dtype=np.int64)[orden]
    etiquetas = componentes(1001, origen, origen + 1)
    assert set(etiquetas.tolist()) == {0}


def test_componentes_sin_parejas() -> None:
    vacio = np.empty(0, dtype=np.int64)
    assert componentes(3, vacio, vacio).tolist() == [0, 1, 2]


def test_estadisticas() -> None:
    estadisticas = buscar(JOSE).estadisticas
    assert estadisticas.filas == 4
    assert estadisticas.filas_en_grupos == 3
    assert estadisticas.grupos == 1
    assert estimar_comparaciones(4) == 6


@pytest.mark.parametrize("forma", [(3, 5), (4, 8), (7, 13), (1, 1)])
def test_celdas_no_nulas_igual_que_nonzero(forma: tuple[int, int]) -> None:
    matriz = np.random.default_rng(5).integers(0, 3, size=forma).astype(np.uint8)
    matriz[matriz == 1] = 0
    filas, columnas = _celdas_no_nulas(matriz)
    esperadas = np.nonzero(matriz)
    assert sorted(zip(filas.tolist(), columnas.tolist(), strict=True)) == sorted(
        zip(esperadas[0].tolist(), esperadas[1].tolist(), strict=True)
    )


TABLA = pl.DataFrame(
    {
        "fila": pl.Series([0, 1, 2, 3, 4], dtype=pl.UInt32),
        "grupo": pl.Series([2, None, 1, 2, 1], dtype=pl.Int64),
        "parecido": pl.Series([95, None, 100, 95, 100], dtype=pl.UInt8),
        "revisar": [True, False, False, True, False],
    }
)


def test_filas_ordenadas() -> None:
    todas = filas_ordenadas(TABLA, solo_duplicados=False)
    assert todas.get_column("fila").to_list() == [2, 4, 0, 3, 1]
    solo = filas_ordenadas(TABLA, solo_duplicados=True)
    assert solo.get_column("fila").to_list() == [2, 4, 0, 3]
    revisar = filas_ordenadas(TABLA, solo_duplicados=True, solo_revisar=True)
    assert revisar.get_column("fila").to_list() == [0, 3]


def test_construir_salida_columnas_y_fila_original() -> None:
    filas = filas_ordenadas(TABLA, solo_duplicados=False)
    originales = pl.DataFrame({"NOMBRE": ["c", "e", "a", "d", "b"]})
    marco = construir_salida(originales, filas)
    assert marco.columns == ["GRUPO", "PARECIDO", "REVISAR", "FILA_ORIGINAL", "NOMBRE"]
    assert marco.get_column("FILA_ORIGINAL").to_list() == [4, 6, 2, 5, 3]
    assert marco.get_column("REVISAR").to_list() == [None, None, "sí", "sí", None]
    assert marco.get_column("GRUPO").to_list() == [1, 1, 2, 2, None]


def test_construir_salida_colision() -> None:
    filas = filas_ordenadas(TABLA, solo_duplicados=True)
    originales = pl.DataFrame({"GRUPO": ["x", "y", "z", "w"], "REVISAR": ["1", "2", "3", "4"]})
    marco = construir_salida(originales, filas)
    assert marco.columns[:4] == ["GRUPO_DUP", "PARECIDO", "REVISAR_DUP", "FILA_ORIGINAL"]
    assert marco.get_column("GRUPO").to_list() == ["x", "y", "z", "w"]


def _componentes_de_referencia(total: int, origen: np.ndarray, destino: np.ndarray) -> list[int]:
    padre = list(range(total))

    def raiz(nodo: int) -> int:
        while padre[nodo] != nodo:
            padre[nodo] = padre[padre[nodo]]
            nodo = padre[nodo]
        return nodo

    for a, b in zip(origen.tolist(), destino.tolist(), strict=True):
        ra, rb = raiz(a), raiz(b)
        padre[max(ra, rb)] = min(ra, rb)
    return [raiz(nodo) for nodo in range(total)]


def test_componentes_cadena_barajada_es_rapida() -> None:
    """Una cadena cuyos índices no siguen su orden: antes necesitaba una vuelta
    por cada pocos nodos (40 000 vueltas con 100 000 nodos)."""
    total = 100_000
    orden = np.random.default_rng(1).permutation(total).astype(np.int64)
    inicio = time.perf_counter()
    etiquetas = componentes(total, orden[:-1], orden[1:])
    assert time.perf_counter() - inicio < 2
    assert set(etiquetas.tolist()) == {0}


def test_componentes_igual_que_referencia() -> None:
    azar = np.random.default_rng(2)
    for _ in range(50):
        total = int(azar.integers(1, 60))
        parejas = int(azar.integers(0, 80))
        origen = azar.integers(0, total, parejas).astype(np.int64)
        destino = azar.integers(0, total, parejas).astype(np.int64)
        assert componentes(total, origen, destino).tolist() == _componentes_de_referencia(
            total, origen, destino
        )


def test_memoria_acotada_con_umbral_bajo() -> None:
    """Con el umbral mínimo (50) aquí pasan todas las parejas: no pueden
    guardarse todas hasta el final (4,5 millones, unos 76 MB), sólo las de
    cada bloque."""
    import tracemalloc

    valores = [f"persona {numero:05d}" for numero in range(3_000)]
    tracemalloc.start()
    resultado = buscar(valores, umbral=50, tamano_bloque=100, max_filas_grupo=50)
    _, pico = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert resultado.estadisticas.grupos == 1
    assert pico < 40_000_000


def test_revisar_no_redondea_hacia_arriba() -> None:
    """A y C se parecen 87,5: por debajo de 88, aunque como entero se lea 88."""
    a, b, c = "abcdefghijklmnop", "abcdefghijklmnoX", "abcdefghijklmnYX"
    assert fuzz.ratio(a, c) == 87.5
    resultado = buscar([a, b, c], algoritmo="ratio", umbral=88)
    assert grupos(resultado) == [1, 1, 1]
    assert resultado.estadisticas.grupos_revisar == 1


def test_umbral_por_debajo_del_minimo() -> None:
    """Por debajo de 50 casi todo se parece a todo: el resultado no sirve y la
    memoria se dispara. El motor lo rechaza aunque la API ya lo impida."""
    with pytest.raises(ConfiguracionInvalida, match="entre 50 y 100"):
        buscar(JOSE, umbral=49)
    assert buscar(JOSE, umbral=50).estadisticas.grupos >= 1


def test_el_cruce_y_duplicados_comparten_el_valor_por_defecto_de_los_hilos() -> None:
    """Un solo valor por defecto, público, para los dos motores: duplicados no tira de
    un nombre privado de ``cruce_fuzzy``."""
    import inspect

    import servicios.cruce_fuzzy as cruce
    import servicios.duplicados as duplicados

    assert cruce.todos_los_nucleos() == -1
    assert not hasattr(cruce, "_todos_los_nucleos")
    for funcion in (cruce.ejecutar_cruce, duplicados.buscar_duplicados):
        defecto = inspect.signature(funcion).parameters["hilos_por_bloque"].default
        assert defecto is cruce.todos_los_nucleos


def test_duplicados_pide_los_hilos_en_cada_bloque_y_respeta_las_matrices_pequenas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``hilos_por_bloque`` manda en las matrices grandes; las pequeñas siguen en un hilo."""
    import servicios.duplicados as modulo
    from config import ajustes

    valores = [f"NOMBRE NUMERO {numero}" for numero in range(12)]
    recibidos: list[int] = []
    cdist_original = modulo.process.cdist

    def cdist_que_anota(*argumentos: Any, **nombrados: Any) -> Any:
        recibidos.append(int(nombrados["workers"]))
        return cdist_original(*argumentos, **nombrados)

    monkeypatch.setattr(modulo.process, "cdist", cdist_que_anota)
    serie = pl.Series("NOMBRE", valores, dtype=pl.String)
    config = ConfiguracionDuplicados(tamano_bloque=5)

    # Por defecto, todos los núcleos (-1) cuando la matriz compensa.
    monkeypatch.setattr(ajustes, "celdas_minimas_paralelo", 1)
    por_defecto = buscar_duplicados(serie, None, config)
    # Tres bloques de comparación y la revisión del grupo de 12 (cuatro llamadas).
    assert recibidos == [-1, -1, -1, -1]

    # Con la función, uno por bloque, consultada al empezar cada uno.
    recibidos.clear()
    pedidos = iter([3, 2, 4, 5])
    con_hilos = buscar_duplicados(serie, None, config, hilos_por_bloque=lambda: next(pedidos))
    assert recibidos == [3, 2, 4, 5]
    assert con_hilos.tabla.equals(por_defecto.tabla)

    # Una matriz por debajo del mínimo sigue en un solo hilo, pida lo que pida la función.
    recibidos.clear()
    monkeypatch.setattr(ajustes, "celdas_minimas_paralelo", 10**9)
    buscar_duplicados(serie, None, config, hilos_por_bloque=lambda: 8)
    assert recibidos == [1, 1, 1, 1]

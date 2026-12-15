"""Pruebas del cruce difuso."""

from __future__ import annotations

import polars as pl
import pytest

from errores import ColumnaSinDatos, ConfiguracionInvalida
from servicios.cruce_fuzzy import (
    ESTADO_CRUZADO,
    ESTADO_SIN_CRUCE,
    ConfiguracionCruce,
    ejecutar_cruce,
    estimar_segundos,
    mejores_candidatos,
)


def serie(nombre: str, valores: list[str]) -> pl.Series:
    return pl.Series(nombre, valores, dtype=pl.String)


def test_coincidencia_exacta() -> None:
    a = serie("a", ["JOSE PEREZ", "ANA LOPEZ"])
    b = serie("b", ["ana lopez", "jose perez"])

    resultado = ejecutar_cruce(a, b)
    tabla = resultado.tabla

    assert tabla["estado"].to_list() == [ESTADO_CRUZADO, ESTADO_CRUZADO]
    assert tabla["puntuacion"].to_list() == [100, 100]
    assert tabla["indice_b"].to_list() == [1, 0]
    assert tabla["valor_comparado_b"].to_list() == ["jose perez", "ana lopez"]
    assert resultado.estadisticas.cruzadas == 2
    assert resultado.estadisticas.porcentaje_cruce == 100.0


def test_acentos_y_puntuacion_no_impiden_el_cruce() -> None:
    a = serie("a", ["José Pérez-Muñoz"])
    b = serie("b", ["JOSE PEREZ MUNOZ"])

    tabla = ejecutar_cruce(a, b).tabla
    assert tabla["puntuacion"][0] == 100


def test_orden_de_palabras_con_token_sort() -> None:
    a = serie("a", ["PEREZ JOSE"])
    b = serie("b", ["JOSE PEREZ"])

    assert ejecutar_cruce(a, b).tabla["puntuacion"][0] == 100
    # Con "ratio" el orden sí importa y no debería alcanzar el umbral.
    estricto = ejecutar_cruce(a, b, ConfiguracionCruce(algoritmo="ratio"))
    assert estricto.tabla["estado"][0] == ESTADO_SIN_CRUCE


def test_por_debajo_del_umbral_queda_sin_cruce() -> None:
    a = serie("a", ["JOSE PEREZ"])
    b = serie("b", ["MARIA GONZALEZ"])

    tabla = ejecutar_cruce(a, b, ConfiguracionCruce(umbral=85)).tabla
    assert tabla["estado"][0] == ESTADO_SIN_CRUCE
    assert tabla["puntuacion"][0] == 0
    assert tabla["indice_b"][0] is None
    assert tabla["valor_comparado_b"][0] == ""


def test_umbral_mas_bajo_permite_el_cruce() -> None:
    a = serie("a", ["JOSE PEREZ GARCIA"])
    b = serie("b", ["JOSE PERES GARSIA"])

    estricto = ejecutar_cruce(a, b, ConfiguracionCruce(umbral=95))
    assert estricto.tabla["estado"][0] == ESTADO_SIN_CRUCE
    laxo = ejecutar_cruce(a, b, ConfiguracionCruce(umbral=80))
    assert laxo.tabla["estado"][0] == ESTADO_CRUZADO


def test_empate_elige_la_primera_aparicion() -> None:
    a = serie("a", ["JOSE PEREZ"])
    b = serie("b", ["OTRO NOMBRE", "jose perez", "JOSE PEREZ"])

    tabla = ejecutar_cruce(a, b).tabla
    assert tabla["indice_b"][0] == 1  # empate a 100: gana el índice menor


def test_duplicados_en_b_devuelven_la_primera_fila() -> None:
    a = serie("a", ["ANA LOPEZ", "ANA LOPEZ"])
    b = serie("b", ["ANA LOPEZ", "ANA LOPEZ", "ANA LOPEZ"])

    tabla = ejecutar_cruce(a, b).tabla
    assert tabla["indice_b"].to_list() == [0, 0]


def test_asignacion_uno_a_uno() -> None:
    a = serie("a", ["ANA LOPEZ", "ANA LOPEZ", "ANA LOPEZ"])
    b = serie("b", ["ANA LOPEZ", "ANA LOPEZ"])

    resultado = ejecutar_cruce(a, b, ConfiguracionCruce(permitir_multiples=False))
    tabla = resultado.tabla

    assert tabla["indice_b"].to_list() == [0, 1, None]
    assert tabla["estado"].to_list() == [ESTADO_CRUZADO, ESTADO_CRUZADO, ESTADO_SIN_CRUCE]
    assert resultado.estadisticas.desplazadas_uno_a_uno == 1
    assert resultado.estadisticas.cruzadas == 2


def test_uno_a_uno_prioriza_la_puntuacion_mas_alta() -> None:
    # La segunda fila coincide exactamente; debe quedarse con la única fila de B.
    a = serie("a", ["ANA LOPES", "ANA LOPEZ"])
    b = serie("b", ["ANA LOPEZ"])

    tabla = ejecutar_cruce(a, b, ConfiguracionCruce(permitir_multiples=False, umbral=80)).tabla
    assert tabla["estado"].to_list() == [ESTADO_SIN_CRUCE, ESTADO_CRUZADO]
    assert tabla["indice_b"].to_list() == [None, 0]


def test_valores_vacios_no_cruzan() -> None:
    a = serie("a", ["", "   ", "ANA LOPEZ"])
    b = serie("b", ["ANA LOPEZ", ""])

    resultado = ejecutar_cruce(a, b)
    assert resultado.tabla["estado"].to_list() == [
        ESTADO_SIN_CRUCE,
        ESTADO_SIN_CRUCE,
        ESTADO_CRUZADO,
    ]
    assert resultado.estadisticas.vacios_a == 2
    assert resultado.estadisticas.vacios_b == 1


def test_archivo_b_sin_valores_utiles() -> None:
    a = serie("a", ["ANA LOPEZ"])
    b = serie("b", ["", ""])

    resultado = ejecutar_cruce(a, b)
    assert resultado.tabla["estado"].to_list() == [ESTADO_SIN_CRUCE]
    assert resultado.estadisticas.cruzadas == 0


def test_columna_a_vacia() -> None:
    with pytest.raises(ColumnaSinDatos):
        ejecutar_cruce(serie("a", []), serie("b", ["ANA"]))


def test_estadisticas_de_deduplicacion() -> None:
    a = serie("a", ["ANA", "ANA", "ana", "LUIS"])
    b = serie("b", ["ANA", "LUIS", "LUIS"])

    estadisticas = ejecutar_cruce(a, b).estadisticas
    assert estadisticas.filas_a == 4
    assert estadisticas.unicos_a == 3  # "ANA", "ana", "LUIS" antes de normalizar
    assert estadisticas.unicos_normalizados_a == 2  # "ana", "luis" después
    assert estadisticas.unicos_normalizados_b == 2
    assert estadisticas.comparaciones == 4  # 2 x 2, no 4 x 3
    assert estadisticas.segundos_total > 0


def test_callback_de_progreso() -> None:
    llamadas: list[tuple[str, int, int]] = []
    a = serie("a", [f"NOMBRE {numero}" for numero in range(10)])
    b = serie("b", [f"NOMBRE {numero}" for numero in range(10)])

    ejecutar_cruce(
        a, b, ConfiguracionCruce(tamano_bloque=3), progreso=lambda *datos: llamadas.append(datos)
    )

    fases = {fase for fase, _, _ in llamadas}
    assert {"preparando", "comparando", "resolviendo"} <= fases
    comparaciones = [hechas for fase, hechas, _ in llamadas if fase == "comparando"]
    assert comparaciones == [3, 6, 9, 10]


def test_columna_numerica_se_compara_como_texto() -> None:
    a = pl.Series("a", [1234.0, 5678.0])
    b = pl.Series("b", ["1234", "5678"])

    tabla = ejecutar_cruce(a, b).tabla
    assert tabla["estado"].to_list() == [ESTADO_CRUZADO, ESTADO_CRUZADO]


@pytest.mark.parametrize(
    "config",
    [
        ConfiguracionCruce(umbral=101),
        ConfiguracionCruce(umbral=-1),
        ConfiguracionCruce(algoritmo="inventado"),
        ConfiguracionCruce(tamano_bloque=0),
    ],
)
def test_configuracion_invalida(config: ConfiguracionCruce) -> None:
    with pytest.raises(ConfiguracionInvalida):
        ejecutar_cruce(serie("a", ["ANA"]), serie("b", ["ANA"]), config)


@pytest.mark.parametrize(
    "algoritmo", ["ratio", "partial_ratio", "token_sort_ratio", "token_set_ratio", "WRatio"]
)
def test_todos_los_algoritmos_funcionan(algoritmo: str) -> None:
    a = serie("a", ["JOSE PEREZ"])
    b = serie("b", ["JOSE PEREZ"])
    tabla = ejecutar_cruce(a, b, ConfiguracionCruce(algoritmo=algoritmo)).tabla
    assert tabla["puntuacion"][0] == 100


def test_estimacion_de_tiempo() -> None:
    # Sólo es una regla de tres sobre el rendimiento medido: crece con el
    # producto de los únicos y nunca es negativa.
    assert estimar_segundos(0, 0) == 0
    assert estimar_segundos(100_000, 100_000) > estimar_segundos(50_000, 50_000)
    assert 30 < estimar_segundos(100_000, 100_000) < 300


def test_mejores_candidatos_por_debajo_del_umbral() -> None:
    """Lo más parecido de B aunque no llegue al umbral; nada para los vacíos."""
    candidatos = mejores_candidatos(
        serie("a", ["Luis Ramírez Ortiz", ""]),
        serie("b", ["ANA RUIZ", "LUIS RAMOS ORTIZ", "LUIS RAMOS ORTIZ"]),
        ConfiguracionCruce(umbral=95),
    )
    assert candidatos[1] is None
    assert candidatos[0] is not None
    fila_b, puntuacion = candidatos[0]
    assert fila_b == 1  # la primera aparición del valor repetido
    assert 60 < puntuacion < 95


def test_hilos_por_bloque_se_consulta_en_cada_bloque_sin_cambiar_el_resultado(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Los hilos de cada bloque se piden al empezarlo, y no cambian el resultado.

    Lo usa la medición de la concurrencia (``benchmark.py --concurrencia``) para
    probar cuántos núcleos da a cada cruce. Sin indicarlo, ``-1``: todos.
    """
    import servicios.cruce_fuzzy as modulo

    a = serie("a", [f"NOMBRE {numero}" for numero in range(10)])
    b = serie("b", [f"NOMBRE {numero}" for numero in range(10)])
    config = ConfiguracionCruce(tamano_bloque=3)
    recibidos: list[int] = []
    cdist_original = modulo.process.cdist

    def cdist_que_anota(*argumentos: object, **nombrados: object) -> object:
        recibidos.append(int(nombrados["workers"]))
        return cdist_original(*argumentos, **nombrados)

    monkeypatch.setattr(modulo.process, "cdist", cdist_que_anota)
    por_defecto = ejecutar_cruce(a, b, config)
    assert recibidos == [-1, -1, -1, -1]

    recibidos.clear()
    pedidos = iter([2, 1, 3, 1])
    con_hilos = ejecutar_cruce(a, b, config, hilos_por_bloque=lambda: next(pedidos))
    assert recibidos == [2, 1, 3, 1]
    assert con_hilos.tabla.equals(por_defecto.tabla)


def test_hilos_para_un_bloque_reparte_los_nucleos_entre_los_pesados_en_marcha(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cada cruce usa ``núcleos // pesados en marcha`` (al menos 1), pedido en cada bloque."""
    import os

    from servicios.tareas import hilos_para_un_bloque, registro_tareas

    nucleos = os.cpu_count() or 1
    for pesados, esperados in [
        (0, nucleos),
        (1, nucleos),
        (2, max(1, nucleos // 2)),
        (3, max(1, nucleos // 3)),
        (nucleos * 4, 1),
    ]:
        monkeypatch.setattr(registro_tareas, "pesados_en_marcha", lambda p=pesados: p)
        assert hilos_para_un_bloque() == esperados


def test_el_cruce_recibe_los_hilos_que_dice_el_planificador(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Con 2 pesados en marcha, el ``workers`` de ``cdist`` es ``núcleos // 2``;
    con 1, todos los núcleos. El resultado no cambia."""
    import os

    import servicios.cruce_fuzzy as modulo
    from servicios.tareas import hilos_para_un_bloque, registro_tareas

    nucleos = os.cpu_count() or 1
    a = serie("a", [f"NOMBRE {numero}" for numero in range(10)])
    b = serie("b", [f"NOMBRE {numero}" for numero in range(10)])
    config = ConfiguracionCruce(tamano_bloque=3)
    recibidos: list[int] = []
    cdist_original = modulo.process.cdist

    def cdist_que_anota(*argumentos: object, **nombrados: object) -> object:
        recibidos.append(int(nombrados["workers"]))  # type: ignore[call-overload]
        return cdist_original(*argumentos, **nombrados)  # type: ignore[arg-type]

    monkeypatch.setattr(modulo.process, "cdist", cdist_que_anota)
    monkeypatch.setattr(registro_tareas, "pesados_en_marcha", lambda: 2)
    con_dos = ejecutar_cruce(a, b, config, hilos_por_bloque=hilos_para_un_bloque)
    assert recibidos == [max(1, nucleos // 2)] * 4

    recibidos.clear()
    monkeypatch.setattr(registro_tareas, "pesados_en_marcha", lambda: 1)
    con_uno = ejecutar_cruce(a, b, config, hilos_por_bloque=hilos_para_un_bloque)
    assert recibidos == [nucleos] * 4
    assert con_uno.tabla.equals(con_dos.tabla)


def test_pesados_en_marcha_cuenta_solo_la_cola_pesada() -> None:
    from servicios.tareas import RegistroTareas

    registro = RegistroTareas(2, 1)
    assert registro.pesados_en_marcha() == 0
    with registro._condicion:
        registro._en_marcha[("pesado", "ana")] = 2
        registro._en_marcha[("pesado", "luis")] = 1
        registro._en_marcha[("ligero", "ana")] = 1
    assert registro.pesados_en_marcha() == 3

"""Pruebas del planificador de dos colas (``servicios/tareas.py``).

Cada prueba usa su propio ``RegistroTareas`` y lo cierra al final. Los trabajos
esperan a un ``threading.Event``: nada de ``sleep`` largos para «dar tiempo».
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from errores import ServidorOcupado
from servicios import tareas as modulo_tareas
from servicios.sesiones import Sesion
from servicios.tareas import (
    ESTADO_COMPLETADO,
    ESTADO_EJECUTANDO,
    ESTADO_ERROR,
    ESTADO_PENDIENTE,
    Peso,
    RegistroTareas,
    Tarea,
)

Informar = Callable[[str, int, int], None]


def _sesion(identificador: str = "x", propietario: str | None = None) -> Sesion:
    return Sesion(
        identificador=identificador,
        directorio=Path(),
        creada=0.0,
        ultimo_acceso=0.0,
        propietario=propietario,
    )


def _esperar(condicion: Callable[[], bool], segundos: float = 5.0) -> bool:
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.005)
    return condicion()


class _Banco:
    """Trabajos que avisan al empezar y esperan a que la prueba los suelte."""

    def __init__(self) -> None:
        self.empezados: list[str] = []
        self._cerrojo = threading.Lock()
        self.soltar: dict[str, threading.Event] = {}

    def trabajo(self, nombre: str) -> Callable[[Informar], str]:
        soltar = threading.Event()
        self.soltar[nombre] = soltar

        def funcion(informar: Informar) -> str:
            with self._cerrojo:
                self.empezados.append(nombre)
            # Pregunta al informador para que cerrar o cancelar lo paren.
            while not soltar.wait(0.01):
                informar("trabajando", 0, 1)
            return nombre

        return funcion

    def empezado(self, nombre: str) -> bool:
        with self._cerrojo:
            return nombre in self.empezados

    def soltar_todos(self) -> None:
        for evento in self.soltar.values():
            evento.set()


@pytest.fixture
def banco() -> Iterator[_Banco]:
    instancia = _Banco()
    yield instancia
    instancia.soltar_todos()


def _lanzar(
    registro: RegistroTareas,
    banco: _Banco,
    nombre: str,
    dueno: str,
    peso: Peso = "pesado",
    al_terminar: Callable[[str, Any], None] | None = None,
    exclusiva: bool = False,
) -> Tarea:
    return registro.lanzar(
        _sesion(),
        banco.trabajo(nombre),
        nombre,
        al_terminar,
        dueno=dueno,
        peso=peso,
        exclusiva=exclusiva,
    )


def test_turnos_justos_entre_personas(banco: _Banco) -> None:
    registro = RegistroTareas(hilos_pesados=2, hilos_ligeros=1)
    try:
        for numero in range(5):
            _lanzar(registro, banco, f"ana{numero}", "ana")
        assert _esperar(lambda: len(banco.empezados) == 2)
        _lanzar(registro, banco, "luis0", "luis")
        # Cada hilo apunta su nombre por su cuenta: el orden entre ana0 y ana1 no
        # está garantizado, sólo que luis0 aún no ha empezado.
        assert sorted(banco.empezados) == ["ana0", "ana1"]
        banco.soltar["ana0"].set()
        assert _esperar(lambda: len(banco.empezados) == 3)
        assert banco.empezados[2] == "luis0"
    finally:
        banco.soltar_todos()
        registro.cerrar()


def test_una_persona_sola_usa_los_dos_hilos(banco: _Banco) -> None:
    registro = RegistroTareas(hilos_pesados=2, hilos_ligeros=1)
    try:
        primera = _lanzar(registro, banco, "ana0", "ana")
        segunda = _lanzar(registro, banco, "ana1", "ana")
        assert _esperar(
            lambda: primera.estado == ESTADO_EJECUTANDO and segunda.estado == ESTADO_EJECUTANDO
        )
    finally:
        banco.soltar_todos()
        registro.cerrar()


def test_orden_de_lanzamiento_dentro_de_una_persona(banco: _Banco) -> None:
    registro = RegistroTareas(hilos_pesados=1, hilos_ligeros=1)
    try:
        for numero in range(4):
            _lanzar(registro, banco, f"ana{numero}", "ana")
        for numero in range(4):
            assert _esperar(lambda numero=numero: banco.empezado(f"ana{numero}"))  # type: ignore[misc]
            banco.soltar[f"ana{numero}"].set()
        assert banco.empezados == ["ana0", "ana1", "ana2", "ana3"]
    finally:
        banco.soltar_todos()
        registro.cerrar()


def test_ligero_no_espera_a_los_pesados(banco: _Banco) -> None:
    registro = RegistroTareas(hilos_pesados=2, hilos_ligeros=1)
    try:
        _lanzar(registro, banco, "p0", "ana")
        _lanzar(registro, banco, "p1", "luis")
        assert _esperar(lambda: len(banco.empezados) == 2)
        ligero = _lanzar(registro, banco, "l0", "ana", "ligero")
        assert _esperar(lambda: ligero.estado == ESTADO_EJECUTANDO, segundos=1.0)
    finally:
        banco.soltar_todos()
        registro.cerrar()


def test_un_pesado_nunca_entra_en_el_hilo_ligero(banco: _Banco) -> None:
    registro = RegistroTareas(hilos_pesados=2, hilos_ligeros=1)
    try:
        _lanzar(registro, banco, "p0", "ana")
        _lanzar(registro, banco, "p1", "ana")
        assert _esperar(lambda: len(banco.empezados) == 2)
        tercera = _lanzar(registro, banco, "p2", "luis")
        # Un ligero lanzado después sí empieza: el hilo ligero estaba libre y
        # despierto, y aun así no tomó el pesado.
        ligero = _lanzar(registro, banco, "l0", "luis", "ligero")
        assert _esperar(lambda: ligero.estado == ESTADO_EJECUTANDO)
        assert tercera.estado == ESTADO_PENDIENTE
        assert not banco.empezado("p2")
    finally:
        banco.soltar_todos()
        registro.cerrar()


def test_un_ligero_usa_un_hilo_pesado_libre(banco: _Banco) -> None:
    registro = RegistroTareas(hilos_pesados=2, hilos_ligeros=1)
    try:
        primero = _lanzar(registro, banco, "l0", "ana", "ligero")
        segundo = _lanzar(registro, banco, "l1", "ana", "ligero")
        assert _esperar(
            lambda: primero.estado == ESTADO_EJECUTANDO and segundo.estado == ESTADO_EJECUTANDO
        )
    finally:
        banco.soltar_todos()
        registro.cerrar()


class _Grave(BaseException):
    """Una excepción que no es ``Exception``: el envoltorio tiene que cubrirla también."""


def _cuentas(registro: RegistroTareas) -> dict[tuple[Peso, str], int]:
    with registro._condicion:
        return dict(registro._en_marcha)


def test_un_fallo_no_deja_al_dueno_sin_turno(banco: _Banco) -> None:
    registro = RegistroTareas(hilos_pesados=1, hilos_ligeros=1)

    def falla(_informar: Informar) -> None:
        raise RuntimeError("fallo")

    def falla_grave(_informar: Informar) -> None:
        raise _Grave()

    try:
        bloqueo = _lanzar(registro, banco, "bloqueo", "luis")
        assert _esperar(lambda: banco.empezado("bloqueo"))
        fallida = registro.lanzar(_sesion(), falla, "falla", dueno="ana")
        grave = registro.lanzar(_sesion(), falla_grave, "grave", dueno="ana")
        cancelada = _lanzar(registro, banco, "cancelada", "ana")
        cancelada.cancelada = True  # cancelada mientras espera en cola
        banco.soltar["bloqueo"].set()
        assert _esperar(lambda: fallida.estado == ESTADO_ERROR)
        assert _esperar(lambda: grave.estado == ESTADO_ERROR)
        assert _esperar(lambda: cancelada.estado == ESTADO_ERROR)
        assert cancelada.codigo_error == "TAREA_CANCELADA"
        assert not banco.empezado("cancelada")
        assert bloqueo.estado == ESTADO_COMPLETADO

        # Con un hilo libre y nadie más en cola, los dos siguientes de Ana corren.
        siguiente = _lanzar(registro, banco, "siguiente", "ana")
        assert _esperar(lambda: siguiente.estado == ESTADO_EJECUTANDO)
        banco.soltar["siguiente"].set()
        assert _esperar(lambda: siguiente.estado == ESTADO_COMPLETADO)
        otra = _lanzar(registro, banco, "otra", "ana", "ligero")
        banco.soltar["otra"].set()
        assert _esperar(lambda: otra.estado == ESTADO_COMPLETADO)
        # Con Ana sola en cola se la elegiría igual: lo que prueba que ninguna falla
        # dejó su cuenta alta es que, terminado todo, no quede nadie «en marcha».
        assert _esperar(lambda: _cuentas(registro) == {})
    finally:
        banco.soltar_todos()
        registro.cerrar()


def test_una_base_exception_deja_la_tarea_en_error() -> None:
    """Sin esto la tarea se quedaba «ejecutando» para siempre y la interfaz sondeaba sin fin."""
    registro = RegistroTareas(hilos_pesados=1, hilos_ligeros=1)
    avisos: list[tuple[str, Any]] = []

    def falla_grave(_informar: Informar) -> None:
        raise _Grave()

    try:
        tarea = registro.lanzar(
            _sesion(),
            falla_grave,
            "grave",
            lambda resultado, valor: avisos.append((resultado, valor)),
            dueno="ana",
        )
        assert _esperar(lambda: tarea.estado == ESTADO_ERROR and bool(avisos))
        assert tarea.codigo_error == "ERROR_INTERNO"
        assert tarea.terminada is not None
        assert avisos == [("fallo", "ERROR_INTERNO")]
        # El hilo sigue vivo y atiende al siguiente.
        despues = registro.lanzar(_sesion(), lambda _informar: "bien", "despues", dueno="ana")
        assert _esperar(lambda: despues.estado == ESTADO_COMPLETADO)
        assert _esperar(lambda: _cuentas(registro) == {})
    finally:
        registro.cerrar()


def test_lanzar_mientras_se_cierra_se_rechaza() -> None:
    registro = RegistroTareas(hilos_pesados=1, hilos_ligeros=1)
    soltar = threading.Event()

    def terco(_informar: Informar) -> None:
        # No pregunta al informador: cerrar tiene que esperarlo.
        soltar.wait(5)

    lento = registro.lanzar(_sesion(), terco, "terco", dueno="ana")
    assert _esperar(lambda: lento.estado == ESTADO_EJECUTANDO)
    cierre = threading.Thread(target=registro.cerrar, kwargs={"plazo": 5.0})
    cierre.start()
    try:
        assert _esperar(lambda: registro._cerrando)
        sesion = _sesion()
        with pytest.raises(ServidorOcupado) as error:
            registro.lanzar(sesion, lambda _informar: None, "a mitad", dueno="ana")
        assert "deteniendo" in error.value.mensaje
        assert sesion.tareas == {}  # no queda una tarea pendiente que nadie ejecutará
    finally:
        soltar.set()
        cierre.join(10)
    assert not cierre.is_alive()
    assert not registro._cerrando
    # Cerrado del todo, lanzar vuelve a crear hilos.
    try:
        despues = registro.lanzar(_sesion(), lambda _informar: "bien", "despues", dueno="ana")
        assert _esperar(lambda: despues.estado == ESTADO_COMPLETADO)
    finally:
        registro.cerrar()


def test_cerrar_con_trabajos_en_las_dos_colas(banco: _Banco) -> None:
    registro = RegistroTareas(hilos_pesados=2, hilos_ligeros=1)
    avisos: list[tuple[str, str]] = []

    def avisar(nombre: str) -> Callable[[str, Any], None]:
        return lambda resultado, _valor: avisos.append((nombre, resultado))

    corriendo = [
        _lanzar(registro, banco, nombre, dueno, peso, avisar(nombre))
        for nombre, dueno, peso in (("p0", "ana", "pesado"), ("p1", "luis", "pesado"))
    ]
    corriendo.append(_lanzar(registro, banco, "l0", "ana", "ligero", avisar("l0")))
    assert _esperar(lambda: len(banco.empezados) == 3)
    # Ya no queda ningún hilo libre: estos esperan en sus colas.
    en_cola = [
        _lanzar(registro, banco, f"cola{numero}", dueno, peso, avisar(f"cola{numero}"))
        for numero, (dueno, peso) in enumerate(
            [("ana", "pesado"), ("luis", "ligero"), ("eva", "pesado"), ("eva", "ligero")]
        )
    ]

    inicio = time.monotonic()
    registro.cerrar()
    assert time.monotonic() - inicio < 5

    assert sorted(nombre for nombre, _ in avisos) == ["l0", "p0", "p1"]
    assert all(tarea.terminada is not None for tarea in corriendo)
    assert all(tarea.estado == ESTADO_PENDIENTE for tarea in en_cola)
    assert len(banco.empezados) == 3
    # Tras cerrar, el registro vuelve a admitir trabajo (los hilos se recrean).
    otra = _lanzar(registro, banco, "despues", "ana")
    banco.soltar["despues"].set()
    try:
        assert _esperar(lambda: otra.estado == ESTADO_COMPLETADO)
        assert all(tarea.estado == ESTADO_PENDIENTE for tarea in en_cola)
    finally:
        registro.cerrar()


def test_cerrar_cabe_en_el_plazo_de_la_unidad() -> None:
    """``main.py`` cierra las tareas y después la cola de apuntes: los dos plazos
    juntos, por debajo del ``TimeoutStopSec=90`` de la unidad de systemd."""
    from servicios import actividad

    assert modulo_tareas.SEGUNDOS_CERRAR_TAREAS + actividad.SEGUNDOS_CERRAR_COLA < 90


def test_cada_trabajo_se_ejecuta_una_sola_vez() -> None:
    registro = RegistroTareas(hilos_pesados=2, hilos_ligeros=1)
    contadores = [0] * 200
    cerrojo = threading.Lock()
    pesos: tuple[Peso, Peso] = ("pesado", "ligero")

    def trabajo(numero: int) -> Callable[[Informar], None]:
        def funcion(_informar: Informar) -> None:
            with cerrojo:
                contadores[numero] += 1

        return funcion

    try:
        tareas = [
            registro.lanzar(
                _sesion(),
                trabajo(numero),
                "corto",
                dueno=("ana", "luis", "eva")[numero % 3],
                peso=pesos[(numero // 3) % 2],
            )
            for numero in range(200)
        ]
        assert _esperar(lambda: all(tarea.estado == ESTADO_COMPLETADO for tarea in tareas))
    finally:
        registro.cerrar()
    assert contadores == [1] * 200


def test_con_el_control_apagado_cada_sesion_es_un_dueno(
    banco: _Banco, monkeypatch: pytest.MonkeyPatch
) -> None:
    from config import ajustes
    from rutas import dependencias

    monkeypatch.setattr(ajustes, "autenticacion_activada", False)
    registro = RegistroTareas(hilos_pesados=2, hilos_ligeros=1)
    monkeypatch.setattr(dependencias, "registro_tareas", registro)
    apuntador = dependencias.Apuntador("", "")
    pestana_a = _sesion("sesion-a")
    pestana_b = _sesion("sesion-b")

    def lanzar(sesion: Sesion, nombre: str) -> Tarea:
        return dependencias.lanzar_trabajo(
            apuntador, sesion, banco.trabajo(nombre), nombre, trabajo="cruzar", detalle={}
        )

    try:
        for numero in range(4):
            lanzar(pestana_a, f"a{numero}")
        assert _esperar(lambda: len(banco.empezados) == 2)
        lanzar(pestana_b, "b0")
        banco.soltar["a0"].set()
        assert _esperar(lambda: len(banco.empezados) == 3)
        assert banco.empezados[2] == "b0"
    finally:
        banco.soltar_todos()
        registro.cerrar()


def test_ligero_lento_queda_en_el_registro(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(modulo_tareas, "SEGUNDOS_LIGERO_LENTO", 0.05)
    registro = RegistroTareas(hilos_pesados=1, hilos_ligeros=1)

    def lento(_informar: Informar) -> str:
        time.sleep(0.1)
        return "DATO-SECRETO"

    def pesado_lento(_informar: Informar) -> None:
        time.sleep(0.1)

    caplog.set_level(logging.WARNING, logger="cruce_fuzzy.tareas")
    try:
        ligero = registro.lanzar(_sesion(), lento, "vista ligera", dueno="ana", peso="ligero")
        pesado = registro.lanzar(_sesion(), pesado_lento, "cruce", dueno="ana")
        assert _esperar(lambda: ligero.estado == ESTADO_COMPLETADO)
        assert _esperar(lambda: pesado.estado == ESTADO_COMPLETADO)
    finally:
        registro.cerrar()
    lentos = [r for r in caplog.records if "trabajo ligero lento" in r.getMessage()]
    assert len(lentos) == 1
    mensaje = lentos[0].getMessage()
    assert "vista ligera" in mensaje
    assert lentos[0].args is not None and isinstance(lentos[0].args[1], float)
    assert "DATO-SECRETO" not in caplog.text
    assert "ana" not in caplog.text


def test_ligero_lento_lleva_su_cifra(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """La spec §4: el aviso lleva la etiqueta, la cifra con que se estimó y los segundos."""
    monkeypatch.setattr(modulo_tareas, "SEGUNDOS_LIGERO_LENTO", 0.05)
    registro = RegistroTareas(hilos_pesados=1, hilos_ligeros=1)

    def lento(_informar: Informar) -> None:
        time.sleep(0.1)

    caplog.set_level(logging.WARNING, logger="cruce_fuzzy.tareas")
    try:
        con_cifra = registro.lanzar(
            _sesion(), lento, "cruce", dueno="ana", peso="ligero", cifra=123_456
        )
        sin_cifra = registro.lanzar(_sesion(), lento, "comparación", dueno="ana", peso="ligero")
        assert _esperar(lambda: con_cifra.estado == ESTADO_COMPLETADO)
        assert _esperar(lambda: sin_cifra.estado == ESTADO_COMPLETADO)
    finally:
        registro.cerrar()
    mensajes = [r.getMessage() for r in caplog.records if "ligero lento" in r.getMessage()]
    assert len(mensajes) == 2
    assert any("cruce" in m and "cifra 123456" in m for m in mensajes)
    assert any("comparación" in m and "sin cifra" in m for m in mensajes)


# --- Las exclusivas: dos copias grandes con openpyxl nunca a la vez (spec §5.2) ---


def test_dos_exclusivas_nunca_a_la_vez(banco: _Banco) -> None:
    registro = RegistroTareas(hilos_pesados=2, hilos_ligeros=1)
    try:
        primera = _lanzar(registro, banco, "x0", "ana", exclusiva=True)
        assert _esperar(lambda: primera.estado == ESTADO_EJECUTANDO)
        segunda = _lanzar(registro, banco, "x1", "luis", exclusiva=True)
        # Un pesado normal lanzado después sí entra en el hilo libre: la exclusiva que
        # espera no bloquea la cola.
        normal = _lanzar(registro, banco, "n0", "luis")
        assert _esperar(lambda: normal.estado == ESTADO_EJECUTANDO)
        assert segunda.estado == ESTADO_PENDIENTE
        assert not banco.empezado("x1")
        # Al terminar la primera, la segunda entra.
        banco.soltar["x0"].set()
        assert _esperar(lambda: segunda.estado == ESTADO_EJECUTANDO)
    finally:
        banco.soltar_todos()
        registro.cerrar()


def test_una_exclusiva_y_un_pesado_normal_si_corren_juntos(banco: _Banco) -> None:
    registro = RegistroTareas(hilos_pesados=2, hilos_ligeros=1)
    try:
        normal = _lanzar(registro, banco, "n0", "ana")
        exclusiva = _lanzar(registro, banco, "x0", "luis", exclusiva=True)
        assert _esperar(
            lambda: normal.estado == ESTADO_EJECUTANDO and exclusiva.estado == ESTADO_EJECUTANDO
        )
    finally:
        banco.soltar_todos()
        registro.cerrar()


def test_una_exclusiva_que_falla_libera_el_turno(banco: _Banco) -> None:
    registro = RegistroTareas(hilos_pesados=2, hilos_ligeros=1)

    def falla(_informar: Informar) -> None:
        raise RuntimeError("fallo de prueba")

    try:
        caida = registro.lanzar(_sesion(), falla, "caida", dueno="ana", exclusiva=True)
        assert _esperar(lambda: caida.estado == ESTADO_ERROR)
        siguiente = _lanzar(registro, banco, "x1", "ana", exclusiva=True)
        assert _esperar(lambda: siguiente.estado == ESTADO_EJECUTANDO)
    finally:
        banco.soltar_todos()
        registro.cerrar()


def test_entre_exclusivas_entra_la_mas_antigua(banco: _Banco) -> None:
    """X1 en marcha; X2 y luego X3, de dueños sin trabajos en marcha: al acabar X1
    entra X2, y X3 sigue esperando aunque quede un hilo libre."""
    registro = RegistroTareas(hilos_pesados=2, hilos_ligeros=1)
    try:
        primera = _lanzar(registro, banco, "x1", "ana", exclusiva=True)
        assert _esperar(lambda: primera.estado == ESTADO_EJECUTANDO)
        segunda = _lanzar(registro, banco, "x2", "luis", exclusiva=True)
        tercera = _lanzar(registro, banco, "x3", "eva", exclusiva=True)
        time.sleep(0.05)
        assert segunda.estado == ESTADO_PENDIENTE
        assert tercera.estado == ESTADO_PENDIENTE
        banco.soltar["x1"].set()
        assert _esperar(lambda: segunda.estado == ESTADO_EJECUTANDO)
        time.sleep(0.05)
        assert tercera.estado == ESTADO_PENDIENTE
        assert not banco.empezado("x3")
        banco.soltar["x2"].set()
        assert _esperar(lambda: tercera.estado == ESTADO_EJECUTANDO)
    finally:
        banco.soltar_todos()
        registro.cerrar()


def test_al_acabar_una_exclusiva_la_siguiente_la_recoge_un_hilo_dormido(
    banco: _Banco,
) -> None:
    """El hilo que termina la exclusiva no puede ser quien recoja la siguiente: es de
    una generación ya cerrada y, al acabar, sale sin tomar nada. La siguiente tiene
    que recogerla un hilo de la generación nueva, que dormía porque la exclusiva
    vieja seguía en marcha (véase ``cerrar``)."""
    registro = RegistroTareas(hilos_pesados=1, hilos_ligeros=1)
    soltar_vieja = threading.Event()

    def terca(_informar: Informar) -> None:
        # No pregunta al informador: no se entera de que la cancelaron al cerrar.
        soltar_vieja.wait(10)

    try:
        vieja = registro.lanzar(_sesion(), terca, "vieja", dueno="ana", exclusiva=True)
        assert _esperar(lambda: vieja.estado == ESTADO_EJECUTANDO)
        registro.cerrar(plazo=0.05)
        assert vieja.estado == ESTADO_EJECUTANDO
        # Generación nueva: su hilo pesado arranca, ve la exclusiva vieja en marcha y
        # se duerme sin tomar la nueva.
        nueva = _lanzar(registro, banco, "x_nueva", "luis", exclusiva=True)
        time.sleep(0.05)
        assert nueva.estado == ESTADO_PENDIENTE
        soltar_vieja.set()
        assert _esperar(lambda: vieja.estado == ESTADO_COMPLETADO)
        assert _esperar(lambda: nueva.estado == ESTADO_EJECUTANDO)
    finally:
        soltar_vieja.set()
        banco.soltar_todos()
        registro.cerrar()


def test_en_la_misma_generacion_el_hilo_dormido_despierta(banco: _Banco) -> None:
    """Dentro de una misma generación: con una exclusiva en marcha y otra esperando, el
    otro hilo pesado se duerme (no puede tomarla). Al terminar la primera, la segunda
    entra, y el hilo que dormía despierta para lo siguiente que llegue, en vez de
    quedarse dormido con trabajo en la cola."""
    registro = RegistroTareas(hilos_pesados=2, hilos_ligeros=1)
    hilos: dict[str, str] = {}
    original = banco.trabajo

    def trabajo_que_apunta(nombre: str) -> Callable[[Informar], str]:
        funcion = original(nombre)

        def envuelta(informar: Informar) -> str:
            hilos[nombre] = threading.current_thread().name
            return funcion(informar)

        return envuelta

    banco.trabajo = trabajo_que_apunta  # type: ignore[method-assign]
    try:
        primera = _lanzar(registro, banco, "x0", "ana", exclusiva=True)
        assert _esperar(lambda: primera.estado == ESTADO_EJECUTANDO)
        segunda = _lanzar(registro, banco, "x1", "luis", exclusiva=True)
        time.sleep(0.05)
        assert segunda.estado == ESTADO_PENDIENTE
        banco.soltar["x0"].set()
        assert _esperar(lambda: segunda.estado == ESTADO_EJECUTANDO)
        # Con la segunda exclusiva en marcha, un pesado normal entra en el otro hilo.
        normal = _lanzar(registro, banco, "n0", "eva")
        assert _esperar(lambda: normal.estado == ESTADO_EJECUTANDO)
        assert segunda.estado == ESTADO_EJECUTANDO
        assert hilos["n0"] != hilos["x1"]
        assert hilos["n0"].startswith("cruce-pesado-")
    finally:
        banco.soltar_todos()
        registro.cerrar()

"""Las descargas que se generan en segundo plano, vistas desde las pruebas.

Las cinco (cruce, duplicados, unir, el informe de comparar y el base de
consolidar) siguen el mismo camino: ``POST <url>`` responde 202 con el
``id_tarea`` de la generación, ``GET <url>/{id}/progreso`` la sigue y
``GET <url>/{id}/resultado`` da el ``id_descarga`` de siempre.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient


def lanzar_descarga(cliente: TestClient, url: str, cuerpo: Any = None) -> str:
    """Pone en cola la generación y devuelve su identificador (202, nada más)."""
    respuesta = cliente.post(url, json=cuerpo)
    assert respuesta.status_code == 202, respuesta.text
    datos = respuesta.json()
    assert set(datos) == {"id_tarea", "estado"}, datos
    return str(datos["id_tarea"])


def esperar_descarga(cliente: TestClient, url: str, id_generacion: str) -> dict[str, Any]:
    """El progreso de la generación en cuanto termine, bien o mal."""
    for _ in range(400):
        respuesta = cliente.get(f"{url}/{id_generacion}/progreso")
        assert respuesta.status_code == 200, respuesta.text
        datos = respuesta.json()
        if datos["estado"] in ("completado", "error"):
            return dict(datos)
        time.sleep(0.025)
    raise AssertionError("la generación del archivo no terminó a tiempo")


def generar_descarga(cliente: TestClient, url: str, cuerpo: Any = None) -> dict[str, Any]:
    """Lanza, espera a que esté ``completado`` y devuelve el resultado (``RespuestaSalida``)."""
    id_generacion = lanzar_descarga(cliente, url, cuerpo)
    progreso = esperar_descarga(cliente, url, id_generacion)
    assert progreso["estado"] == "completado", progreso
    resultado = cliente.get(f"{url}/{id_generacion}/resultado")
    assert resultado.status_code == 200, resultado.text
    datos = dict(resultado.json())
    assert datos["id_descarga"] == id_generacion
    return datos


def generar_con_error(cliente: TestClient, url: str, cuerpo: Any = None) -> dict[str, Any]:
    """Lanza una generación que debe fallar y devuelve su progreso final."""
    id_generacion = lanzar_descarga(cliente, url, cuerpo)
    progreso = esperar_descarga(cliente, url, id_generacion)
    assert progreso["estado"] == "error", progreso
    progreso["resultado"] = cliente.get(f"{url}/{id_generacion}/resultado")
    return progreso


def capturar_en_cola(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Que la próxima tarea lanzada no se ejecute: se guarda para ejecutarla a mano.

    Así una prueba puede cambiar los archivos de la sesión «mientras la tarea espera
    en cola» y ejecutarla después (``capturado["trabajo"](lambda *_: None)``).
    """
    from servicios.tareas import registro_tareas

    capturado: dict[str, Any] = {}
    original = registro_tareas.lanzar

    def capturar(
        almacen: Any,
        funcion: Callable[..., Any],
        etiqueta: str = "tarea",
        al_terminar: Any = None,
        **opciones: Any,
    ) -> Any:
        capturado["trabajo"] = funcion
        return original(almacen, lambda informar: None, etiqueta, al_terminar, **opciones)

    monkeypatch.setattr(registro_tareas, "lanzar", capturar)
    return capturado


def capturar_pesos(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """El ``peso`` y la ``cifra`` de cada tarea lanzada, en orden; la tarea se lanza igual.

    Cada elemento es ``{"etiqueta", "peso", "cifra"}``. Sin indicarlo, ``lanzar``
    encola en la pesada (``peso`` ausente cuenta como ``"pesado"``).
    """
    from servicios.tareas import registro_tareas

    lanzadas: list[dict[str, Any]] = []
    original = registro_tareas.lanzar

    def capturar(
        almacen: Any,
        funcion: Callable[..., Any],
        etiqueta: str = "tarea",
        al_terminar: Any = None,
        **opciones: Any,
    ) -> Any:
        lanzadas.append(
            {
                "etiqueta": etiqueta,
                "peso": opciones.get("peso", "pesado"),
                "cifra": opciones.get("cifra"),
            }
        )
        return original(almacen, funcion, etiqueta, al_terminar, **opciones)

    monkeypatch.setattr(registro_tareas, "lanzar", capturar)
    return lanzadas


def capturar_apuntes(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """El ``tipo`` de cada apunte obligatorio (``Apuntador.apuntar``), en orden.

    El apunte se hace igual (con el control apagado, nada). Sirve para comprobar que
    un rechazo antes de lanzar no deja ``TRABAJO_LANZADO`` sin activar el control.
    """
    from rutas.dependencias import Apuntador

    tipos: list[str] = []
    original = Apuntador.apuntar

    def espiar(self: Apuntador, tipo: str, **opciones: Any) -> None:
        tipos.append(tipo)
        original(self, tipo, **opciones)

    monkeypatch.setattr(Apuntador, "apuntar", espiar)
    return tipos


def capturar_exclusivas(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """La marca ``exclusiva`` de cada tarea lanzada, en orden; la tarea se lanza igual.

    Cada elemento es ``{"etiqueta", "exclusiva", "cifra"}``. Aparte de ``capturar_pesos``
    para no tocar los diccionarios que comparan las pruebas del peso.
    """
    from servicios.tareas import registro_tareas

    lanzadas: list[dict[str, Any]] = []
    original = registro_tareas.lanzar

    def capturar(
        almacen: Any,
        funcion: Callable[..., Any],
        etiqueta: str = "tarea",
        al_terminar: Any = None,
        **opciones: Any,
    ) -> Any:
        lanzadas.append(
            {
                "etiqueta": etiqueta,
                "exclusiva": opciones.get("exclusiva", False),
                "cifra": opciones.get("cifra"),
            }
        )
        return original(almacen, funcion, etiqueta, al_terminar, **opciones)

    monkeypatch.setattr(registro_tareas, "lanzar", capturar)
    return lanzadas

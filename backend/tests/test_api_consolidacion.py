"""Pruebas de la API de consolidación, de extremo a extremo."""

from __future__ import annotations

import io
import threading
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from config import ajustes
from main import app
from servicios.sesiones import gestor
from tests.ayudantes_salida import (
    capturar_apuntes,
    capturar_en_cola,
    capturar_exclusivas,
    capturar_pesos,
    generar_descarga,
    lanzar_descarga,
)
from tests.conftest import anadir_hoja_grande, crear_xlsx
from tests.test_escritura_base import crear_base_con_formato


@pytest.fixture
def cliente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    # Con monkeypatch: al terminar, la raíz vuelve a la de antes y no se queda
    # apuntando a la carpeta temporal de esta prueba, ya borrada.
    monkeypatch.setattr(gestor, "raiz", tmp_path / "sesiones")
    with TestClient(app) as instancia:
        yield instancia


@pytest.fixture
def base(tmp_path: Path) -> Path:
    """Base con formato: id_key, nombre, id_puesta (vacía) y fecha."""
    return crear_base_con_formato(tmp_path / "base.xlsx")


def sesion_nueva(cliente: TestClient) -> str:
    return str(cliente.post("/api/sesion").json()["identificador"])


def subir(cliente: TestClient, sesion: str, ruta: Path, destino: str) -> Any:
    with ruta.open("rb") as fichero:
        return cliente.post(
            f"/api/sesion/{sesion}/consolidacion/{destino}",
            files={"archivo": (ruta.name, fichero)},
        )


def devuelto(ruta: Path, filas: list[list[Any]]) -> Path:
    return crear_xlsx(ruta, {"Hoja1": [["CLAVE", "PUESTA"], *filas]})


CONFIG = {
    "columna_clave_base": "id_key",
    "columna_clave_aportacion": "CLAVE",
    "parejas": [{"destino": "id_puesta", "origen": "PUESTA"}],
}


def preparar(cliente: TestClient, base: Path, tmp_path: Path, filas: list[list[Any]]) -> str:
    sesion = sesion_nueva(cliente)
    assert subir(cliente, sesion, base, "base").status_code == 200
    assert (
        subir(cliente, sesion, devuelto(tmp_path / "eq1.xlsx", filas), "aportaciones").status_code
        == 200
    )
    return sesion


# --- Carga ------------------------------------------------------------------


def test_cargar_base_y_aportaciones(cliente: TestClient, base: Path, tmp_path: Path) -> None:
    sesion = sesion_nueva(cliente)

    datos_base = subir(cliente, sesion, base, "base").json()
    assert datos_base["filas"] == 3
    assert [c["nombre"] for c in datos_base["columnas"]] == [
        "id_key",
        "nombre",
        "id_puesta",
        "fecha",
    ]

    subir(cliente, sesion, devuelto(tmp_path / "eq1.xlsx", [["SO/002", "PUE-2"]]), "aportaciones")
    estado = cliente.get(f"/api/sesion/{sesion}/consolidacion").json()
    assert estado["base"]["nombre_mostrado"] == "base.xlsx"
    assert len(estado["aportaciones"]) == 1
    assert estado["version"] == 0
    assert estado["hay_informe"] is False


def test_no_se_puede_aportar_sin_base(cliente: TestClient, tmp_path: Path) -> None:
    sesion = sesion_nueva(cliente)
    respuesta = subir(
        cliente, sesion, devuelto(tmp_path / "eq1.xlsx", [["SO/002", "X"]]), "aportaciones"
    )
    assert respuesta.status_code == 404
    assert "archivo base" in respuesta.json()["error"]["mensaje"]


def test_quitar_una_aportacion(cliente: TestClient, base: Path, tmp_path: Path) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/002", "PUE-2"]])
    estado = cliente.get(f"/api/sesion/{sesion}/consolidacion").json()
    ranura = estado["aportaciones"][0]["ranura"]

    assert (
        cliente.delete(f"/api/sesion/{sesion}/consolidacion/aportaciones/{ranura}").status_code
        == 204
    )
    assert cliente.get(f"/api/sesion/{sesion}/consolidacion").json()["aportaciones"] == []


def test_cargar_otra_base_borra_lo_anterior(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/002", "PUE-2"]])
    subir(cliente, sesion, base, "base")

    estado = cliente.get(f"/api/sesion/{sesion}/consolidacion").json()
    assert estado["aportaciones"] == []
    assert estado["version"] == 0


# --- Informe ----------------------------------------------------------------


def test_informe_y_paginacion(cliente: TestClient, base: Path, tmp_path: Path) -> None:
    sesion = preparar(
        cliente, base, tmp_path, [["SO/001", "PUE-1"], ["SO/002", "PUE-2"], ["SO/999", "PUE-X"]]
    )

    resumen = cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG).json()
    assert resumen["total_cambios"] == 2
    assert resumen["rellenos"] == 2
    assert resumen["conflictos"] == 0
    incidencia = next(i for i in resumen["incidencias"] if i["tipo"] == "SIN_CORRESPONDENCIA")
    assert incidencia["cantidad"] == 1
    # La fila 4 de Excel (cabecera + 2 filas antes) es "SO/999", que no existe en la base.
    assert incidencia["detalles"] == [{"fila_excel": 4, "clave": "SO/999"}]

    pagina = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/informe/pagina", json={"limite": 10}
    ).json()
    assert pagina["total"] == 2
    primero = pagina["cambios"][0]
    assert primero["clave"] == "SO/001"
    assert primero["columna"] == "id_puesta"
    assert primero["valor_actual"] == ""
    assert primero["valor_nuevo"] == "PUE-1"
    assert primero["fila_excel"] == 2  # la fila tal y como se ve en Excel


def test_clave_repetida_en_la_base_se_puede_aplicar_a_todas(
    cliente: TestClient, tmp_path: Path
) -> None:
    """La casilla del paso 3 llega hasta el motor: se puede pedir explícitamente
    que el dato devuelto se escriba en todas las filas con la clave repetida."""
    base_repetida = crear_xlsx(
        tmp_path / "base_rep.xlsx",
        {"Hoja1": [["FOLIO", "DATO"], ["A", None], ["A", None], ["B", None]]},
    )
    sesion = sesion_nueva(cliente)
    assert subir(cliente, sesion, base_repetida, "base").status_code == 200
    assert (
        subir(
            cliente,
            sesion,
            devuelto(tmp_path / "eq1.xlsx", [["A", "x"]]),
            "aportaciones",
        ).status_code
        == 200
    )

    config = {
        "columna_clave_base": "FOLIO",
        "columna_clave_aportacion": "CLAVE",
        "parejas": [{"destino": "DATO", "origen": "PUESTA"}],
        "aplicar_a_clave_repetida_base": True,
    }
    resumen = cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=config).json()
    assert resumen["total_cambios"] == 2  # las dos filas "A" reciben el mismo dato
    incidencia = next(i for i in resumen["incidencias"] if i["tipo"] == "CLAVE_DUPLICADA_BASE")
    assert "se escribirá el mismo dato" in incidencia["detalle"]


def test_filtrar_el_informe_por_tipo(cliente: TestClient, base: Path, tmp_path: Path) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)

    solo_modificaciones = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/informe/pagina", json={"tipo": "MODIFICACION"}
    ).json()
    assert solo_modificaciones["total"] == 0

    solo_rellenos = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/informe/pagina", json={"tipo": "RELLENO"}
    ).json()
    assert solo_rellenos["total"] == 1


def test_informe_sin_aportaciones(cliente: TestClient, base: Path) -> None:
    sesion = sesion_nueva(cliente)
    subir(cliente, sesion, base, "base")
    respuesta = cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    assert respuesta.status_code == 404


def test_pagina_sin_informe(cliente: TestClient, base: Path, tmp_path: Path) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    respuesta = cliente.post(f"/api/sesion/{sesion}/consolidacion/informe/pagina", json={})
    assert respuesta.status_code == 404


def test_columna_inexistente_en_el_informe(cliente: TestClient, base: Path, tmp_path: Path) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    peticion = {**CONFIG, "parejas": [{"destino": "no_existe", "origen": "PUESTA"}]}
    respuesta = cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=peticion)
    assert respuesta.status_code == 400
    assert respuesta.json()["error"]["codigo"] == "COLUMNA_INEXISTENTE"


# --- Aplicación y descarga --------------------------------------------------


def test_flujo_completo_con_exclusion_y_descarga(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"], ["SO/002", "PUE-2"]])
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    pagina = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/informe/pagina", json={"limite": 50}
    ).json()
    excluido = pagina["cambios"][0]["identificador"]

    resultado = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/aplicar", json={"exclusiones": [excluido]}
    ).json()
    assert resultado["aplicados"] == 1
    assert resultado["excluidos"] == 1
    assert resultado["version"] == 1

    # Tras aplicar, las aportaciones se consumen y queda la bitácora.
    estado = cliente.get(f"/api/sesion/{sesion}/consolidacion").json()
    assert estado["aportaciones"] == []
    assert estado["version"] == 1
    assert estado["bitacora"][0]["aplicados"] == 1
    assert estado["bitacora"][0]["aportaciones"] == ["eq1.xlsx"]

    salida = generar_descarga(
        cliente, f"/api/sesion/{sesion}/consolidacion/descarga", {"modo": "formato"}
    )
    assert salida["nombre_archivo"] == "base_actualizado_v1.xlsx"

    descarga = cliente.get(f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}")
    assert descarga.status_code == 200
    destino = tmp_path / "descargado.xlsx"
    destino.write_bytes(descarga.content)

    hoja = load_workbook(destino)["Folios"]
    assert hoja.cell(row=3, column=3).value == "PUE-2"  # SO/002 se rellenó
    assert hoja.cell(row=2, column=3).value is None  # SO/001 se excluyó
    # Y el formato del libro original sigue ahí.
    assert hoja.cell(row=1, column=1).font.b is True
    assert hoja.cell(row=1, column=1).fill.fgColor.rgb == "FF621132"
    assert hoja.auto_filter.ref == "A1:D4"


def test_las_estadisticas_de_columnas_se_refrescan_tras_aplicar(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    """id_puesta llega vacía en las tres filas del base; tras aplicar una fila
    deja de estarlo, y ese cambio debe reflejarse sin volver a subir el archivo."""
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})

    estado = cliente.get(f"/api/sesion/{sesion}/consolidacion").json()
    columna = next(c for c in estado["base"]["columnas"] if c["nombre"] == "id_puesta")
    assert columna["no_nulos"] == 1
    assert columna["unicos"] == 2  # "PUE-1" y el hueco de las otras dos filas


def test_dos_rondas_seguidas_sobre_la_misma_base(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    """Lo que se aplicó en la primera ronda sigue ahí en la segunda."""
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})

    segundo = devuelto(tmp_path / "eq2.xlsx", [["SO/003", "PUE-3"]])
    assert subir(cliente, sesion, segundo, "aportaciones").status_code == 200
    resumen = cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG).json()
    assert resumen["total_cambios"] == 1  # SO/001 ya está puesta, no vuelve a salir

    resultado = cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={}).json()
    assert resultado["version"] == 2

    salida = generar_descarga(
        cliente, f"/api/sesion/{sesion}/consolidacion/descarga", {"modo": "formato"}
    )
    destino = tmp_path / "final.xlsx"
    destino.write_bytes(
        cliente.get(f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}").content
    )

    hoja = load_workbook(destino)["Folios"]
    assert hoja.cell(row=2, column=3).value == "PUE-1"  # de la primera ronda
    assert hoja.cell(row=4, column=3).value == "PUE-3"  # de la segunda
    assert hoja.cell(row=1, column=1).fill.fgColor.rgb == "FF621132"


def test_un_devuelto_subido_mientras_se_aplica_queda_para_la_ronda_siguiente(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Aplicar va en un hilo y la sesión sigue aceptando subidas: un devuelto que llega
    a mitad no entró en el informe, así que ni se aparta ni se marca como aplicado."""
    import rutas.consolidacion as rutas_consolidacion

    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    tarde = devuelto(tmp_path / "eq2.xlsx", [["SO/003", "PUE-3"]])
    original = rutas_consolidacion._reescribir_base
    subidas: list[int] = []

    def con_subida(*args: Any, **kwargs: Any) -> None:
        # Desde el hilo de aplicar, mientras se escribe el libro.
        subidas.append(subir(cliente, sesion, tarde, "aportaciones").status_code)
        original(*args, **kwargs)

    monkeypatch.setattr(rutas_consolidacion, "_reescribir_base", con_subida)
    resultado = cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})
    assert resultado.status_code == 200, resultado.text
    assert subidas == [200]
    monkeypatch.setattr(rutas_consolidacion, "_reescribir_base", original)

    estado = cliente.get(f"/api/sesion/{sesion}/consolidacion").json()
    assert [a["nombre_mostrado"] for a in estado["aportaciones"]] == ["eq2.xlsx"]
    assert estado["bitacora"][0]["aportaciones"] == ["eq1.xlsx"]
    # Sigue entero para la ronda siguiente: sin el aviso de «ya se aplicó».
    resumen = cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG).json()
    assert resumen["total_cambios"] == 1
    otra = subir(
        cliente, sesion, devuelto(tmp_path / "eq2b.xlsx", [["SO/003", "PUE-3"]]), "aportaciones"
    )
    assert not any("ya se aplicó" in aviso for aviso in otra.json()["avisos"])


def test_quitar_un_devuelto_mientras_se_aplica_da_409(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Quitar un devuelto con un aplicar escribiendo daba un 500 (``KeyError``) y se
    perdía la copia para deshacer de la ronda anterior. Ahora se rechaza con 409, el
    aplicar termina bien y deshacer sigue funcionando."""
    import rutas.consolidacion as rutas_consolidacion

    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    assert cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={}).status_code == 200
    segunda = devuelto(tmp_path / "eq2.xlsx", [["SO/003", "PUE-3"]])
    assert subir(cliente, sesion, segunda, "aportaciones").status_code == 200
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    ranura = cliente.get(f"/api/sesion/{sesion}/consolidacion").json()["aportaciones"][0]["ranura"]

    original = rutas_consolidacion._guardar_copia_anterior
    quitadas: list[Any] = []

    def con_quitar(*args: Any, **kwargs: Any) -> None:
        # Desde el hilo de aplicar, justo antes de guardar la copia para deshacer.
        quitadas.append(cliente.delete(f"/api/sesion/{sesion}/consolidacion/aportaciones/{ranura}"))
        original(*args, **kwargs)

    monkeypatch.setattr(rutas_consolidacion, "_guardar_copia_anterior", con_quitar)
    resultado = cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})
    monkeypatch.setattr(rutas_consolidacion, "_guardar_copia_anterior", original)

    assert resultado.status_code == 200, resultado.text
    assert resultado.json()["version"] == 2
    assert quitadas[0].status_code == 409
    error = quitadas[0].json()["error"]
    assert error["codigo"] == "CONSOLIDACION_EN_CURSO"
    assert error["mensaje"] == (
        "Se está aplicando la consolidación; espere a que termine para quitar un archivo devuelto."
    )
    # Deshacer vuelve a la versión 1 con el devuelto de la segunda ronda.
    deshecho = cliente.post(f"/api/sesion/{sesion}/consolidacion/deshacer")
    assert deshecho.status_code == 200, deshecho.text
    estado = deshecho.json()
    assert estado["version"] == 1
    assert [a["nombre_mostrado"] for a in estado["aportaciones"]] == ["eq2.xlsx"]
    # Y, terminado el aplicar, quitarlo ya se puede.
    assert (
        cliente.delete(f"/api/sesion/{sesion}/consolidacion/aportaciones/{ranura}").status_code
        == 204
    )


def sin_lanzar(cliente: TestClient) -> TestClient:
    """Otro cliente de la misma aplicación que responde el 500 en vez de lanzar el error."""
    return TestClient(cliente.app, raise_server_exceptions=False)


def _durante_el_aplicar(
    cliente: TestClient, sesion: str, monkeypatch: pytest.MonkeyPatch, accion: Any
) -> tuple[Any, list[Any]]:
    """Aplica y, desde su hilo (antes de guardar la copia), lanza ``accion()``.

    Devuelve la respuesta del aplicar y lo que respondió ``accion``.
    """
    import rutas.consolidacion as rutas_consolidacion

    original = rutas_consolidacion._guardar_copia_anterior
    respuestas: list[Any] = []

    def con_accion(*args: Any, **kwargs: Any) -> None:
        respuestas.append(accion())
        original(*args, **kwargs)

    monkeypatch.setattr(rutas_consolidacion, "_guardar_copia_anterior", con_accion)
    resultado = cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})
    monkeypatch.setattr(rutas_consolidacion, "_guardar_copia_anterior", original)
    return resultado, respuestas


def _segunda_ronda(cliente: TestClient, base: Path, tmp_path: Path) -> str:
    """Ronda 1 aplicada (hay copia para deshacer) y la 2 con su informe calculado."""
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    assert cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={}).status_code == 200
    segunda = devuelto(tmp_path / "eq2.xlsx", [["SO/003", "PUE-3"]])
    assert subir(cliente, sesion, segunda, "aportaciones").status_code == 200
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    return sesion


def _sigue_funcionando(cliente: TestClient, sesion: str, version: int) -> None:
    """Sin un aplicar en curso: quitar, volver a calcular y aplicar responden."""
    estado = cliente.get(f"/api/sesion/{sesion}/consolidacion").json()
    assert estado["version"] == version
    url = f"/api/sesion/{sesion}/consolidacion"
    assert cliente.post(f"{url}/informe", json=CONFIG).status_code == 200
    resultado = cliente.post(f"{url}/aplicar", json={})
    assert resultado.status_code == 200, resultado.text
    assert resultado.json()["version"] == version + 1
    ranura = cliente.get(url).json()["aportaciones"]
    for aportacion in ranura:
        assert cliente.delete(f"{url}/aportaciones/{aportacion['ranura']}").status_code == 204


def test_deshacer_mientras_se_aplica_da_409(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion = _segunda_ronda(cliente, base, tmp_path)
    resultado, respuestas = _durante_el_aplicar(
        cliente,
        sesion,
        monkeypatch,
        lambda: cliente.post(f"/api/sesion/{sesion}/consolidacion/deshacer"),
    )
    assert resultado.status_code == 200, resultado.text
    assert respuestas[0].status_code == 409
    assert respuestas[0].json()["error"]["codigo"] == "CONSOLIDACION_EN_CURSO"
    assert cliente.get(f"/api/sesion/{sesion}/consolidacion").json()["version"] == 2
    deshecho = cliente.post(f"/api/sesion/{sesion}/consolidacion/deshacer")
    assert deshecho.status_code == 200
    assert deshecho.json()["version"] == 1


def test_subir_otro_base_mientras_se_aplica_da_409(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion = _segunda_ronda(cliente, base, tmp_path)
    resultado, respuestas = _durante_el_aplicar(
        cliente, sesion, monkeypatch, lambda: subir(cliente, sesion, base, "base")
    )
    assert resultado.status_code == 200, resultado.text
    assert respuestas[0].status_code == 409
    assert respuestas[0].json()["error"]["codigo"] == "CONSOLIDACION_EN_CURSO"
    estado = cliente.get(f"/api/sesion/{sesion}/consolidacion").json()
    assert estado["version"] == 2
    assert estado["se_puede_deshacer"] is True
    # Sin restos de la subida rechazada.
    carpeta = gestor.obtener(sesion).directorio
    assert list(carpeta.glob("subida_*")) == []


def test_cambiar_la_hoja_del_base_mientras_se_aplica_da_409(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cambiar de hoja reescribe el Parquet del base y descarta la copia para deshacer:
    a mitad de un aplicar mezclaba hojas o perdía la copia."""
    sesion = _segunda_ronda(cliente, base, tmp_path)
    resultado, respuestas = _durante_el_aplicar(
        cliente,
        sesion,
        monkeypatch,
        lambda: cliente.post(
            f"/api/sesion/{sesion}/consolidacion/base/hoja", json={"hoja": "Folios"}
        ),
    )
    assert resultado.status_code == 200, resultado.text
    assert respuestas[0].status_code == 409
    assert respuestas[0].json()["error"]["codigo"] == "CONSOLIDACION_EN_CURSO"
    estado = cliente.get(f"/api/sesion/{sesion}/consolidacion").json()
    assert estado["version"] == 2
    assert estado["se_puede_deshacer"] is True


def test_calcular_el_informe_mientras_se_aplica_da_409(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El informe lee el base: a mitad de un aplicar lo leería a medio escribir."""
    sesion = _segunda_ronda(cliente, base, tmp_path)
    resultado, respuestas = _durante_el_aplicar(
        cliente,
        sesion,
        monkeypatch,
        lambda: cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG),
    )
    assert resultado.status_code == 200, resultado.text
    assert respuestas[0].status_code == 409
    error = respuestas[0].json()["error"]
    assert error["codigo"] == "CONSOLIDACION_EN_CURSO"
    assert error["mensaje"].startswith("Se está aplicando la consolidación")


@pytest.mark.parametrize("que_cambia", ["informe", "base"])
def test_aplicar_no_escribe_si_el_base_o_el_informe_cambiaron_antes_de_empezar(
    cliente: TestClient,
    base: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    que_cambia: str,
) -> None:
    """Aplicar lee el base y el informe antes de tomar la marca. Si en esa ventana
    termina un deshacer o una carga de otro base, escribiría el informe de una versión
    sobre el base de otra: ahora acaba en ``RESULTADO_CADUCADO`` sin escribir."""
    import copy as copia_de

    import rutas.consolidacion as rutas_consolidacion

    sesion = _segunda_ronda(cliente, base, tmp_path)
    trabajo = gestor.obtener(sesion)
    original = rutas_consolidacion.seleccionar

    def con_cambio(*args: Any, **kwargs: Any) -> Any:
        # Lo que deja un deshacer: otro informe (aquí, uno nuevo) u otra descripción
        # del base (la de la copia).
        if que_cambia == "informe":
            trabajo.consolidacion.informe = copia_de.copy(trabajo.consolidacion.informe)
        else:
            trabajo.archivos["base"] = copia_de.copy(trabajo.archivos["base"])
        return original(*args, **kwargs)

    monkeypatch.setattr(rutas_consolidacion, "seleccionar", con_cambio)
    respuesta = cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})
    monkeypatch.setattr(rutas_consolidacion, "seleccionar", original)
    assert respuesta.status_code == 409, respuesta.text
    assert respuesta.json()["error"]["codigo"] == "RESULTADO_CADUCADO"
    assert trabajo.consolidacion.version == 1
    assert trabajo.consolidacion.en_curso is None


def _durante_la_carga_del_base(
    cliente: TestClient, sesion: str, base: Path, monkeypatch: pytest.MonkeyPatch, accion: Any
) -> tuple[Any, list[Any]]:
    """Sube otro base y, mientras se lee (en su hilo), lanza ``accion()``."""
    import rutas.archivos as rutas_archivos

    original = rutas_archivos.procesar_archivo
    respuestas: list[Any] = []

    def con_accion(*args: Any, **kwargs: Any) -> Any:
        respuestas.append(accion())
        return original(*args, **kwargs)

    monkeypatch.setattr(rutas_archivos, "procesar_archivo", con_accion)
    resultado = subir(cliente, sesion, base, "base")
    monkeypatch.setattr(rutas_archivos, "procesar_archivo", original)
    return resultado, respuestas


@pytest.mark.parametrize("accion", ["aplicar", "deshacer"])
def test_durante_la_carga_de_un_base_aplicar_y_deshacer_dan_409(
    cliente: TestClient,
    base: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    accion: str,
) -> None:
    sesion = _segunda_ronda(cliente, base, tmp_path)
    url = f"/api/sesion/{sesion}/consolidacion/{accion}"
    resultado, respuestas = _durante_la_carga_del_base(
        cliente,
        sesion,
        base,
        monkeypatch,
        lambda: cliente.post(url, json={}) if accion == "aplicar" else cliente.post(url),
    )
    assert resultado.status_code == 200, resultado.text
    assert respuestas[0].status_code == 409
    error = respuestas[0].json()["error"]
    assert error["codigo"] == "CONSOLIDACION_EN_CURSO"
    assert error["mensaje"] == ("Se está cargando otro archivo base; espere a que termine.")
    assert cliente.get(f"/api/sesion/{sesion}/consolidacion").json()["version"] == 0


def test_tras_un_deshacer_sin_apunte_se_puede_seguir(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from errores import ServidorOcupado
    from rutas.dependencias import Apuntador

    sesion = _segunda_ronda(cliente, base, tmp_path)
    original = Apuntador.apuntar

    def ocupada(self: Apuntador, tipo: str, **kwargs: Any) -> None:
        if tipo == "CONSOLIDAR_DESHACER":
            raise ServidorOcupado("El servidor está ocupado; vuelva a intentarlo.")
        original(self, tipo, **kwargs)

    monkeypatch.setattr(Apuntador, "apuntar", ocupada)
    assert cliente.post(f"/api/sesion/{sesion}/consolidacion/deshacer").status_code == 503
    monkeypatch.setattr(Apuntador, "apuntar", original)
    assert gestor.obtener(sesion).consolidacion.en_curso is None
    deshecho = cliente.post(f"/api/sesion/{sesion}/consolidacion/deshacer")
    assert deshecho.status_code == 200
    assert deshecho.json()["version"] == 0
    _sigue_funcionando(cliente, sesion, 0)


@pytest.mark.parametrize("fallo", ["sin_apunte", "no_guardado"])
def test_tras_una_carga_de_base_fallida_se_puede_seguir(
    cliente: TestClient,
    base: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fallo: str,
) -> None:
    import rutas.archivos as rutas_archivos
    from errores import ServidorOcupado
    from rutas.dependencias import Apuntador

    sesion = _segunda_ronda(cliente, base, tmp_path)
    if fallo == "sin_apunte":
        original_apuntar = Apuntador.apuntar

        def ocupada(self: Apuntador, tipo: str, **kwargs: Any) -> None:
            if tipo == "ARCHIVO_SUBIDO":
                raise ServidorOcupado("El servidor está ocupado; vuelva a intentarlo.")
            original_apuntar(self, tipo, **kwargs)

        monkeypatch.setattr(Apuntador, "apuntar", ocupada)
        esperado = 503
    else:
        original_replace = rutas_archivos.os.replace

        def falla(origen: Any, destino: Any) -> None:
            if Path(destino).name == "base.parquet" and Path(origen).name.startswith("subida_"):
                raise OSError(28, "No space left on device")
            original_replace(origen, destino)

        monkeypatch.setattr(rutas_archivos.os, "replace", falla)
        esperado = 500
    respuesta = subir(cliente, sesion, base, "base")
    assert respuesta.status_code == esperado, respuesta.text
    if fallo == "sin_apunte":
        monkeypatch.setattr(Apuntador, "apuntar", original_apuntar)
    else:
        monkeypatch.setattr(rutas_archivos.os, "replace", original_replace)
    assert gestor.obtener(sesion).consolidacion.en_curso is None
    # Sigue la ronda de antes, entera: se puede aplicar y quitar.
    _sigue_funcionando(cliente, sesion, 1)


def test_un_devuelto_que_llega_mientras_se_calcula_no_se_da_por_aplicado(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un devuelto subido mientras se calcula el informe no entra en él. Antes el
    informe se publicaba igual, y el aplicar siguiente apartaba ese devuelto como
    aplicado sin haber aplicado sus cambios. Ahora el informe no se publica (409) y hay
    que volver a calcularlo, ya con el devuelto."""
    import rutas.consolidacion as rutas_consolidacion

    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    url = f"/api/sesion/{sesion}/consolidacion"
    tarde = devuelto(tmp_path / "eq2.xlsx", [["SO/003", "PUE-3"]])
    original = rutas_consolidacion.calcular_informe
    subidas: list[int] = []

    def con_subida(*args: Any, **kwargs: Any) -> Any:
        if not subidas:  # desde el hilo del informe, ya leídos los devueltos
            subidas.append(subir(cliente, sesion, tarde, "aportaciones").status_code)
        return original(*args, **kwargs)

    monkeypatch.setattr(rutas_consolidacion, "calcular_informe", con_subida)
    respuesta = cliente.post(f"{url}/informe", json=CONFIG)
    monkeypatch.setattr(rutas_consolidacion, "calcular_informe", original)
    assert subidas == [200]
    assert respuesta.status_code == 409, respuesta.text
    assert respuesta.json()["error"]["codigo"] == "RESULTADO_CADUCADO"
    assert cliente.get(url).json()["hay_informe"] is False
    # Sin informe no se aplica nada; recalculado, entran los dos.
    assert cliente.post(f"{url}/aplicar", json={}).status_code == 404
    assert cliente.post(f"{url}/informe", json=CONFIG).json()["total_cambios"] == 2
    aplicado = cliente.post(f"{url}/aplicar", json={})
    assert aplicado.json()["aplicados"] == 2
    assert cliente.get(url).json()["bitacora"][0]["aportaciones"] == ["eq1.xlsx", "eq2.xlsx"]


def test_aplicar_aparta_solo_los_devueltos_que_leyo_el_informe(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    """Aplicar usa la lista de devueltos que leyó el informe, no la de ahora: un
    devuelto que estuviera en la ronda sin haber entrado en el informe no se da por
    aplicado y se queda para la ronda siguiente."""
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    url = f"/api/sesion/{sesion}/consolidacion"
    assert cliente.post(f"{url}/informe", json=CONFIG).status_code == 200
    trabajo = gestor.obtener(sesion)
    informe_de_antes = trabajo.consolidacion.informe
    otro = devuelto(tmp_path / "eq2.xlsx", [["SO/003", "PUE-3"]])
    assert subir(cliente, sesion, otro, "aportaciones").status_code == 200
    # Lo que dejaría una carrera: el devuelto nuevo en la ronda y el informe de antes.
    trabajo.consolidacion.informe = informe_de_antes
    aplicado = cliente.post(f"{url}/aplicar", json={})
    assert aplicado.status_code == 200, aplicado.text
    assert aplicado.json()["aplicados"] == 1
    estado = cliente.get(url).json()
    assert estado["bitacora"][0]["aportaciones"] == ["eq1.xlsx"]
    assert [a["nombre_mostrado"] for a in estado["aportaciones"]] == ["eq2.xlsx"]


def test_un_segundo_aplicar_a_la_vez_da_409(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion = _segunda_ronda(cliente, base, tmp_path)
    resultado, respuestas = _durante_el_aplicar(
        cliente,
        sesion,
        monkeypatch,
        lambda: cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={}),
    )
    assert resultado.status_code == 200, resultado.text
    assert respuestas[0].status_code == 409
    assert respuestas[0].json()["error"]["codigo"] == "CONSOLIDACION_EN_CURSO"
    assert cliente.get(f"/api/sesion/{sesion}/consolidacion").json()["version"] == 2


def test_tras_un_aplicar_sin_apunte_se_puede_seguir(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sin el primer apunte (503) no se escribe nada, y la marca de «aplicando» se suelta."""
    from errores import ServidorOcupado
    from rutas.dependencias import Apuntador

    sesion = _segunda_ronda(cliente, base, tmp_path)
    original = Apuntador.apuntar

    def ocupada(self: Apuntador, tipo: str, **kwargs: Any) -> None:
        if tipo == "CONSOLIDAR_APLICAR":
            raise ServidorOcupado("El servidor está ocupado; vuelva a intentarlo.")
        original(self, tipo, **kwargs)

    monkeypatch.setattr(Apuntador, "apuntar", ocupada)
    respuesta = cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})
    assert respuesta.status_code == 503
    monkeypatch.setattr(Apuntador, "apuntar", original)
    _sigue_funcionando(cliente, sesion, 1)


def test_tras_un_aplicar_que_falla_al_escribir_se_puede_seguir(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import rutas.consolidacion as rutas_consolidacion

    sesion = _segunda_ronda(cliente, base, tmp_path)
    original = rutas_consolidacion._reescribir_base

    def falla(*args: Any, **kwargs: Any) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(rutas_consolidacion, "_reescribir_base", falla)
    respuesta = sin_lanzar(cliente).post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})
    assert respuesta.status_code == 500
    monkeypatch.setattr(rutas_consolidacion, "_reescribir_base", original)
    _sigue_funcionando(cliente, sesion, 1)


def test_si_quien_espera_se_va_el_hilo_termina_y_suelta_la_marca(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La espera de la ruta se corta con el hilo ya en marcha: el hilo acaba de
    escribir y es él quien suelta la marca (la ruta no la suelta antes de tiempo)."""
    import threading

    import rutas.consolidacion as rutas_consolidacion

    sesion = _segunda_ronda(cliente, base, tmp_path)
    hilos: list[threading.Thread] = []
    en_marcha: list[bool] = []
    original = rutas_consolidacion._guardar_copia_anterior
    seguir = threading.Event()

    def espera(*args: Any, **kwargs: Any) -> None:
        seguir.wait(5)
        original(*args, **kwargs)

    async def se_va(funcion: Any) -> Any:
        hilo = threading.Thread(target=funcion)
        hilo.start()
        hilos.append(hilo)
        raise RuntimeError("quien esperaba se fue")

    a_hilo = rutas_consolidacion.asyncio.to_thread
    monkeypatch.setattr(rutas_consolidacion, "_guardar_copia_anterior", espera)
    monkeypatch.setattr(rutas_consolidacion.asyncio, "to_thread", se_va)
    respuesta = sin_lanzar(cliente).post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})
    monkeypatch.setattr(rutas_consolidacion.asyncio, "to_thread", a_hilo)
    monkeypatch.setattr(rutas_consolidacion, "_guardar_copia_anterior", original)
    assert respuesta.status_code == 500
    # El hilo sigue escribiendo: la marca sigue puesta.
    en_marcha.append(gestor.obtener(sesion).consolidacion.en_curso is not None)
    url = f"/api/sesion/{sesion}/consolidacion"
    ranura = cliente.get(url).json()["aportaciones"][0]["ranura"]
    assert cliente.delete(f"{url}/aportaciones/{ranura}").status_code == 409
    seguir.set()
    hilos[0].join(10)
    assert en_marcha == [True]
    assert cliente.get(url).json()["version"] == 2
    deshecho = cliente.post(f"{url}/deshacer")
    assert deshecho.status_code == 200
    _sigue_funcionando(cliente, sesion, 1)


def test_si_el_hilo_no_llega_a_empezar_la_marca_se_suelta_y_no_escribe(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La espera se corta antes de que el hilo empiece (la rama ``not empezado``): la
    ruta suelta la marca, y si el hilo llega a arrancar después no escribe nada."""
    import rutas.consolidacion as rutas_consolidacion

    sesion = _segunda_ronda(cliente, base, tmp_path)
    pendientes: list[Any] = []

    async def no_empieza(funcion: Any) -> Any:
        pendientes.append(funcion)
        raise RuntimeError("cancelada en la cola del ejecutor")

    a_hilo = rutas_consolidacion.asyncio.to_thread
    monkeypatch.setattr(rutas_consolidacion.asyncio, "to_thread", no_empieza)
    respuesta = sin_lanzar(cliente).post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})
    monkeypatch.setattr(rutas_consolidacion.asyncio, "to_thread", a_hilo)
    assert respuesta.status_code == 500
    assert gestor.obtener(sesion).consolidacion.en_curso is None
    # Si el hilo arranca tarde, no hace nada: nadie lo espera y ya se soltó la marca.
    from errores import TareaCancelada

    with pytest.raises(TareaCancelada):
        pendientes[0]()
    _sigue_funcionando(cliente, sesion, 1)


def test_conflicto_entre_dos_archivos(cliente: TestClient, base: Path, tmp_path: Path) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "VALOR-A"]])
    subir(cliente, sesion, devuelto(tmp_path / "eq2.xlsx", [["SO/001", "VALOR-B"]]), "aportaciones")

    resumen = cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG).json()
    assert resumen["conflictos"] == 1

    pagina = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/informe/pagina", json={"tipo": "CONFLICTO"}
    ).json()
    conflicto = pagina["cambios"][0]
    assert [a["valor"] for a in conflicto["alternativas"]] == ["VALOR-A", "VALOR-B"]

    # Sin resolverlo no hay nada que aplicar.
    sin_resolver = cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})
    assert sin_resolver.status_code == 400

    resuelto = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/aplicar",
        json={
            "conflictos_resueltos": [
                {"identificador": conflicto["identificador"], "origen": "eq2.xlsx"}
            ]
        },
    ).json()
    assert resuelto["aplicados"] == 1

    salida = generar_descarga(
        cliente, f"/api/sesion/{sesion}/consolidacion/descarga", {"modo": "formato"}
    )
    destino = tmp_path / "conflicto.xlsx"
    destino.write_bytes(
        cliente.get(f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}").content
    )
    assert load_workbook(destino)["Folios"].cell(row=2, column=3).value == "VALOR-B"


def test_descarga_sin_formato(cliente: TestClient, base: Path, tmp_path: Path) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})

    salida = generar_descarga(
        cliente, f"/api/sesion/{sesion}/consolidacion/descarga", {"modo": "datos"}
    )
    destino = tmp_path / "datos.xlsx"
    destino.write_bytes(
        cliente.get(f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}").content
    )

    hoja = load_workbook(destino)["Resultado"]
    assert hoja.cell(row=1, column=1).value == "id_key"
    assert hoja.cell(row=2, column=3).value == "PUE-1"


def test_aplicar_sin_nada_seleccionado(cliente: TestClient, base: Path, tmp_path: Path) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    pagina = cliente.post(f"/api/sesion/{sesion}/consolidacion/informe/pagina", json={}).json()

    respuesta = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/aplicar",
        json={"exclusiones": [c["identificador"] for c in pagina["cambios"]]},
    )
    assert respuesta.status_code == 400
    assert "ningún cambio" in respuesta.json()["error"]["mensaje"]


# --- Deshacer ----------------------------------------------------------------


def descargar_hoja(cliente: TestClient, sesion: str, destino: Path) -> Any:
    salida = generar_descarga(
        cliente, f"/api/sesion/{sesion}/consolidacion/descarga", {"modo": "formato"}
    )
    destino.write_bytes(
        cliente.get(f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}").content
    )
    return load_workbook(destino)["Folios"]


def test_deshacer_devuelve_el_base_y_los_devueltos(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})
    assert cliente.get(f"/api/sesion/{sesion}/consolidacion").json()["se_puede_deshacer"]

    estado = cliente.post(f"/api/sesion/{sesion}/consolidacion/deshacer").json()

    assert estado["version"] == 0
    assert estado["bitacora"] == []
    assert estado["se_puede_deshacer"] is False
    # Vuelve el archivo devuelto de esa ronda, para corregir y aplicar otra vez.
    assert [a["nombre_mostrado"] for a in estado["aportaciones"]] == ["eq1.xlsx"]
    columna = next(c for c in estado["base"]["columnas"] if c["nombre"] == "id_puesta")
    assert columna["no_nulos"] == 0

    hoja = descargar_hoja(cliente, sesion, tmp_path / "deshecho.xlsx")
    assert hoja.cell(row=2, column=3).value is None  # PUE-1 ya no está
    assert hoja.cell(row=1, column=1).fill.fgColor.rgb == "FF621132"  # y el formato sí

    # Se puede volver a aplicar sin subir nada.
    resumen = cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG).json()
    assert resumen["total_cambios"] == 1
    resultado = cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={}).json()
    assert resultado["version"] == 1


def test_deshacer_solo_la_ultima_actualizacion(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})
    subir(cliente, sesion, devuelto(tmp_path / "eq2.xlsx", [["SO/003", "PUE-3"]]), "aportaciones")
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})

    estado = cliente.post(f"/api/sesion/{sesion}/consolidacion/deshacer").json()
    assert estado["version"] == 1
    assert [a["nombre_mostrado"] for a in estado["aportaciones"]] == ["eq2.xlsx"]

    hoja = descargar_hoja(cliente, sesion, tmp_path / "v1.xlsx")
    assert hoja.cell(row=2, column=3).value == "PUE-1"  # la primera ronda sigue
    assert hoja.cell(row=4, column=3).value is None  # la segunda se deshizo

    # Sólo hay un nivel de deshacer.
    respuesta = cliente.post(f"/api/sesion/{sesion}/consolidacion/deshacer")
    assert respuesta.status_code == 404


def test_deshacer_sin_nada_aplicado(cliente: TestClient, base: Path, tmp_path: Path) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    respuesta = cliente.post(f"/api/sesion/{sesion}/consolidacion/deshacer")
    assert respuesta.status_code == 404
    assert "deshacer" in respuesta.json()["error"]["mensaje"]


def test_cargar_otra_base_descarta_el_deshacer(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})
    subir(cliente, sesion, base, "base")

    assert cliente.post(f"/api/sesion/{sesion}/consolidacion/deshacer").status_code == 404
    # Y la copia no se queda ocupando disco en la sesión.
    directorio = gestor.raiz / sesion
    assert not list(directorio.glob("anterior_*"))
    assert not list(directorio.glob("ap_*"))


# --- Rondas sucesivas ----------------------------------------------------------


def primera_ronda(cliente: TestClient, base: Path, tmp_path: Path) -> str:
    """Ronda 1: SO/001 se aplica y SO/002 se desmarca a propósito."""
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"], ["SO/002", "PUE-2"]])
    r = cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    assert r.status_code == 200, r.text
    r = cliente.post(f"/api/sesion/{sesion}/consolidacion/informe/pagina", json={})
    assert r.status_code == 200, r.text
    rechazado = next(c["identificador"] for c in r.json()["cambios"] if c["clave"] == "SO/002")
    r = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/aplicar", json={"exclusiones": [rechazado]}
    )
    assert r.status_code == 200, r.text
    return sesion


def test_la_segunda_ronda_senala_lo_ya_decidido(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    sesion = primera_ronda(cliente, base, tmp_path)
    segundo = devuelto(
        tmp_path / "eq2.xlsx", [["SO/001", "PUE-9"], ["SO/002", "PUE-2"], ["SO/003", "PUE-3"]]
    )
    r = subir(cliente, sesion, segundo, "aportaciones")
    assert r.status_code == 200, r.text
    r = cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    assert r.status_code == 200, r.text
    resumen = r.json()
    assert resumen["total_cambios"] == 3
    assert len(resumen["ya_decididos"]) == 2

    pagina = cliente.post(f"/api/sesion/{sesion}/consolidacion/informe/pagina", json={}).json()
    por_clave = {c["clave"]: c for c in pagina["cambios"]}
    assert por_clave["SO/001"]["decidido_en_version"] == 1
    assert por_clave["SO/001"]["decision_anterior"] == "aplicado"
    assert por_clave["SO/002"]["decision_anterior"] == "rechazado"
    assert por_clave["SO/003"]["decidido_en_version"] is None


def test_avisa_de_un_devuelto_repetido(cliente: TestClient, base: Path, tmp_path: Path) -> None:
    sesion = sesion_nueva(cliente)
    subir(cliente, sesion, base, "base")
    archivo = devuelto(tmp_path / "eq1.xlsx", [["SO/001", "PUE-1"]])
    assert subir(cliente, sesion, archivo, "aportaciones").json()["avisos"] == []

    # El mismo archivo dos veces en la misma ronda.
    avisos = subir(cliente, sesion, archivo, "aportaciones").json()["avisos"]
    assert any("idéntico" in aviso for aviso in avisos)

    # Y, una vez aplicado, en la ronda siguiente.
    estado = cliente.get(f"/api/sesion/{sesion}/consolidacion").json()
    cliente.delete(
        f"/api/sesion/{sesion}/consolidacion/aportaciones/{estado['aportaciones'][1]['ranura']}"
    )
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})
    avisos = subir(cliente, sesion, archivo, "aportaciones").json()["avisos"]
    assert any("ya se aplicó en la versión 1" in aviso for aviso in avisos)


def test_deshacer_devuelve_tambien_lo_decidido(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    sesion = primera_ronda(cliente, base, tmp_path)
    cliente.post(f"/api/sesion/{sesion}/consolidacion/deshacer")

    resumen = cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG).json()
    assert resumen["ya_decididos"] == []


def test_tope_de_aportaciones(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "max_aportaciones", 1)
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])

    respuesta = subir(
        cliente, sesion, devuelto(tmp_path / "eq2.xlsx", [["SO/002", "X"]]), "aportaciones"
    )
    assert respuesta.status_code == 400
    assert "no se pueden cargar más" in respuesta.json()["error"]["mensaje"].lower()


def test_distingue_lo_excluido_de_lo_no_decidido(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    """Descartar un cambio a mano y dejar un conflicto sin decidir no es lo mismo.

    Contarlos juntos hacía que la interfaz dijera «quedó fuera por su elección»
    de algo que el usuario no había elegido dejar fuera.
    """
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "VALOR-A"], ["SO/002", "OTRO"]])
    subir(cliente, sesion, devuelto(tmp_path / "eq2.xlsx", [["SO/001", "VALOR-B"]]), "aportaciones")

    resumen = cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG).json()
    assert resumen["conflictos"] == 1
    assert resumen["rellenos"] == 1

    # Se excluye a mano el relleno y NO se resuelve el conflicto: no queda nada.
    pagina = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/informe/pagina", json={"tipo": "RELLENO"}
    ).json()
    relleno = pagina["cambios"][0]["identificador"]
    vacio = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/aplicar", json={"exclusiones": [relleno]}
    )
    assert vacio.status_code == 400

    # Ahora se resuelve el conflicto pero se mantiene la exclusión del relleno.
    conflictos = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/informe/pagina", json={"tipo": "CONFLICTO"}
    ).json()["cambios"]
    hecho = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/aplicar",
        json={
            "exclusiones": [relleno],
            "conflictos_resueltos": [
                {"identificador": conflictos[0]["identificador"], "origen": "eq2.xlsx"}
            ],
        },
    ).json()

    assert hecho["aplicados"] == 1
    assert hecho["excluidos"] == 1  # el relleno, descartado a mano
    assert hecho["conflictos_sin_resolver"] == 0


def test_un_conflicto_sin_decidir_no_cuenta_como_exclusion(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "VALOR-A"], ["SO/002", "RELLENO-OK"]])
    subir(cliente, sesion, devuelto(tmp_path / "eq2.xlsx", [["SO/001", "VALOR-B"]]), "aportaciones")
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)

    hecho = cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={}).json()

    assert hecho["aplicados"] == 1  # sólo el relleno
    assert hecho["excluidos"] == 0  # nadie descartó nada a mano
    assert hecho["conflictos_sin_resolver"] == 1


# --- Separar por columna -----------------------------------------------------


def lanzar_separar(cliente: TestClient, sesion: str, columnas: list[str]) -> str:
    respuesta = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/separar", json={"columnas": columnas}
    )
    assert respuesta.status_code == 202, respuesta.json()
    return str(respuesta.json()["id_tarea"])


def esperar_separar(cliente: TestClient, sesion: str, id_tarea: str) -> dict[str, Any]:
    for _ in range(200):
        datos = cliente.get(
            f"/api/sesion/{sesion}/consolidacion/separar/{id_tarea}/progreso"
        ).json()
        if datos["estado"] in ("completado", "error"):
            return dict(datos)
        time.sleep(0.02)
    raise AssertionError("la separación por columna no terminó a tiempo")


def test_separar_por_columna_genera_un_zip_con_un_archivo_por_valor(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    sesion = preparar(
        cliente,
        base,
        tmp_path,
        [["SO/001", "NORTE"], ["SO/002", "SUR"], ["SO/003", "NORTE"]],
    )
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})

    id_tarea = lanzar_separar(cliente, sesion, ["id_puesta"])
    progreso = esperar_separar(cliente, sesion, id_tarea)
    assert progreso["estado"] == "completado"
    assert progreso["porcentaje"] == 100.0

    respuesta = cliente.get(f"/api/sesion/{sesion}/consolidacion/separar/{id_tarea}/resultado")
    assert respuesta.status_code == 200
    salida = respuesta.json()

    assert [(g["ruta"], g["filas"]) for g in salida["grupos"]] == [
        (["NORTE"], 2),
        (["SUR"], 1),
    ]
    assert salida["nombre_archivo"] == "base_separado.zip"

    descarga = cliente.get(f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}")
    assert descarga.status_code == 200
    assert descarga.headers["content-type"] in (
        "application/zip",
        "application/octet-stream",
    )

    with zipfile.ZipFile(io.BytesIO(descarga.content)) as paquete:
        nombres = sorted(paquete.namelist())
        assert nombres == [g["nombre_archivo"] for g in salida["grupos"]]

        norte = load_workbook(io.BytesIO(paquete.read(nombres[0])))["Folios"]
        assert [norte.cell(row=r, column=1).value for r in (2, 3)] == ["SO/001", "SO/003"]
        # El formato del libro original se conserva en cada trozo.
        assert norte.cell(row=1, column=1).font.b is True
        assert norte.cell(row=1, column=1).fill.fgColor.rgb == "FF621132"

        sur = load_workbook(io.BytesIO(paquete.read(nombres[1])))["Folios"]
        assert sur.cell(row=2, column=1).value == "SO/002"

    # Al pedirla se borró: una segunda vez sobre el mismo id ya no está.
    assert cliente.get(f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}").status_code == 404

    # Y pedir otra vez el resultado no ofrece una descarga que ya no existe.
    otra = cliente.get(f"/api/sesion/{sesion}/consolidacion/separar/{id_tarea}/resultado")
    assert otra.status_code == 404
    assert "Vuelva a generar" in otra.json()["error"]["mensaje"]


def test_separar_por_dos_columnas_crea_carpetas_en_el_zip(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    """La primera columna elegida ("id_puesta") es la carpeta; la segunda
    ("nombre", ya con valores propios) es el archivo dentro de ella."""
    sesion = preparar(
        cliente,
        base,
        tmp_path,
        [["SO/001", "A"], ["SO/002", "B"], ["SO/003", "A"]],
    )
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})

    id_tarea = lanzar_separar(cliente, sesion, ["id_puesta", "nombre"])
    progreso = esperar_separar(cliente, sesion, id_tarea)
    assert progreso["estado"] == "completado"

    salida = cliente.get(f"/api/sesion/{sesion}/consolidacion/separar/{id_tarea}/resultado").json()
    assert [(g["ruta"], g["filas"]) for g in salida["grupos"]] == [
        (["A", "JUAN PEREZ"], 1),
        (["A", "LUIS RUIZ"], 1),
        (["B", "ANA LOPEZ"], 1),
    ]

    descarga = cliente.get(f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}")
    with zipfile.ZipFile(io.BytesIO(descarga.content)) as paquete:
        nombres = sorted(paquete.namelist())
        assert nombres == [
            "01_A/01_JUAN PEREZ.xlsx",
            "01_A/02_LUIS RUIZ.xlsx",
            "02_B/01_ANA LOPEZ.xlsx",
        ]
        contenido = load_workbook(io.BytesIO(paquete.read("01_A/02_LUIS RUIZ.xlsx")))["Folios"]
        assert contenido.cell(row=2, column=1).value == "SO/003"


def test_separar_con_valores_largos_da_rutas_que_windows_puede_descomprimir(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    """Un valor de 150 caracteres daba rutas de más de 260 dentro del .zip, y
    Windows no lo descomprimía. Además, una barra no puede cortar el valor."""
    largo = "Dirección General de Asuntos Jurídicos/Contencioso " * 3
    sesion = preparar(
        cliente, base, tmp_path, [["SO/001", largo], ["SO/002", largo + "B"], ["SO/003", "X"]]
    )
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})

    id_tarea = lanzar_separar(cliente, sesion, ["id_puesta", "nombre"])
    assert esperar_separar(cliente, sesion, id_tarea)["estado"] == "completado"
    salida = cliente.get(f"/api/sesion/{sesion}/consolidacion/separar/{id_tarea}/resultado").json()
    # La interfaz sigue mostrando el valor completo.
    assert salida["grupos"][0]["ruta"][0] == largo

    descarga = cliente.get(f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}")
    with zipfile.ZipFile(io.BytesIO(descarga.content)) as paquete:
        nombres = paquete.namelist()
    # Dos valores que sólo difieren al final no se pisan.
    assert len(set(nombres)) == 3
    for nombre in nombres:
        carpeta, archivo = nombre.split("/")
        assert carpeta.startswith("0") and len(carpeta) <= 33
        assert len(archivo) <= 38
        assert not carpeta.endswith((" ", ".")) and not archivo[:-5].endswith((" ", "."))
    # El valor no se queda en lo que va detrás de la barra.
    assert nombres[0].split("/")[0].startswith("01_Dirección General de Asunto")


def test_previa_de_separar_dice_que_saldria_sin_generar_nada(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    sesion = preparar(
        cliente, base, tmp_path, [["SO/001", "NORTE"], ["SO/002", "SUR"], ["SO/003", "NORTE"]]
    )
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})

    respuesta = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/separar/previa", json={"columnas": ["id_puesta"]}
    )
    assert respuesta.status_code == 200
    assert respuesta.json()["grupos"] == [
        {"ruta": ["NORTE"], "filas": 2},
        {"ruta": ["SUR"], "filas": 1},
    ]
    # Una columna que no existe se rechaza igual que al separar de verdad.
    mal = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/separar/previa", json={"columnas": ["no_existe"]}
    )
    assert mal.status_code == 400


def test_separar_columna_inexistente(cliente: TestClient, base: Path, tmp_path: Path) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    respuesta = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/separar", json={"columnas": ["no_existe"]}
    )
    assert respuesta.status_code == 400
    assert respuesta.json()["error"]["codigo"] == "COLUMNA_INEXISTENTE"


def test_separar_rechaza_la_misma_columna_dos_veces(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    respuesta = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/separar",
        json={"columnas": ["id_puesta", "id_puesta"]},
    )
    assert respuesta.status_code == 400
    assert "distintas" in respuesta.json()["error"]["mensaje"]


def test_separar_rechaza_mas_de_dos_columnas(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    respuesta = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/separar",
        json={"columnas": ["id_key", "nombre", "id_puesta"]},
    )
    assert respuesta.status_code == 422


def test_separar_una_columna_con_un_solo_valor(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    """id_puesta llega vacía en las tres filas: separar por ella no serviría de nada.

    Esto sólo se sabe al leer los datos, así que el error llega por el
    sondeo de progreso, no de inmediato al lanzar la tarea."""
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    id_tarea = lanzar_separar(cliente, sesion, ["id_puesta"])
    progreso = esperar_separar(cliente, sesion, id_tarea)
    assert progreso["estado"] == "error"
    assert progreso["codigo_error"] == "CONFIGURACION_INVALIDA"

    respuesta = cliente.get(f"/api/sesion/{sesion}/consolidacion/separar/{id_tarea}/resultado")
    assert respuesta.status_code == 400


def test_separar_sin_base(cliente: TestClient) -> None:
    sesion = sesion_nueva(cliente)
    respuesta = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/separar", json={"columnas": ["id_puesta"]}
    )
    assert respuesta.status_code == 404


def test_separar_rechaza_un_base_que_no_sea_xlsx(cliente: TestClient, tmp_path: Path) -> None:
    sesion = sesion_nueva(cliente)
    base_csv = tmp_path / "base.csv"
    base_csv.write_text("FOLIO,AREA\nSO/001,NORTE\nSO/002,SUR\n", encoding="utf-8")
    assert subir(cliente, sesion, base_csv, "base").status_code == 200

    respuesta = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/separar", json={"columnas": ["AREA"]}
    )
    assert respuesta.status_code == 400
    assert respuesta.json()["error"]["codigo"] == "CONFIGURACION_INVALIDA"


def test_la_descarga_se_detiene_si_el_base_cambio_en_cola(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Aplicar mientras la descarga espera en cola cambia el base (y su versión): la
    descarga no sale con el nombre de una versión y el contenido de otra."""
    from errores import ResultadoCaducado

    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    capturado = capturar_en_cola(monkeypatch)
    lanzar_descarga(cliente, f"/api/sesion/{sesion}/consolidacion/descarga", {"modo": "formato"})
    assert cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={}).status_code == 200
    with pytest.raises(ResultadoCaducado, match="vuelva a descargar"):
        capturado["trabajo"](lambda *_: None)


def test_el_nombre_de_la_descarga_es_el_de_la_version_que_lleva(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un aplicar que llega entre que la ruta lee la versión y la generación toma su
    huella: antes el nombre decía «_v0» con el contenido de la versión 1. Versión y
    huella se toman ahora a la vez, dentro de la tarea."""
    import rutas.consolidacion as rutas_consolidacion

    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    original = rutas_consolidacion.lanzar_generacion

    def con_aplicar_en_medio(*args: Any, **kwargs: Any) -> Any:
        aplicado = cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})
        assert aplicado.status_code == 200, aplicado.text
        return original(*args, **kwargs)

    monkeypatch.setattr(rutas_consolidacion, "lanzar_generacion", con_aplicar_en_medio)
    salida = generar_descarga(
        cliente, f"/api/sesion/{sesion}/consolidacion/descarga", {"modo": "formato"}
    )
    assert salida["nombre_archivo"] == "base_actualizado_v1.xlsx"
    destino = tmp_path / "descargado.xlsx"
    destino.write_bytes(
        cliente.get(f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}").content
    )
    assert load_workbook(destino)["Folios"].cell(row=2, column=3).value == "PUE-1"


def test_la_descarga_se_detiene_si_el_base_cambia_mientras_se_genera(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un aplicar a mitad de la generación: el archivo podría llevar parte de cada
    versión, así que la generación acaba en ``RESULTADO_CADUCADO`` y no deja archivo."""
    import rutas.consolidacion as rutas_consolidacion
    from errores import ResultadoCaducado

    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    capturado = capturar_en_cola(monkeypatch)
    lanzar_descarga(cliente, f"/api/sesion/{sesion}/consolidacion/descarga", {"modo": "formato"})
    original = rutas_consolidacion.shutil.copy2
    hechos: list[int] = []

    def copia_con_aplicar(origen: Any, destino: Any) -> Any:
        if not hechos and Path(destino).name.startswith("resultado_"):
            hechos.append(1)
            monkeypatch.setattr(rutas_consolidacion.shutil, "copy2", original)
            aplicado = cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})
            assert aplicado.status_code == 200, aplicado.text
        return original(origen, destino)

    monkeypatch.setattr(rutas_consolidacion.shutil, "copy2", copia_con_aplicar)
    with pytest.raises(ResultadoCaducado, match="vuelva a descargar"):
        capturado["trabajo"](lambda *_: None)
    assert hechos == [1]
    assert list(gestor.obtener(sesion).directorio.glob("resultado_*")) == []


def test_calcular_el_informe_no_caduca_la_descarga_del_base(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Calcular el informe sólo lee el base: si coincide con la descarga (otra pestaña),
    la descarga no acaba en «el archivo base cambió»."""
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    capturado = capturar_en_cola(monkeypatch)
    lanzar_descarga(cliente, f"/api/sesion/{sesion}/consolidacion/descarga", {"modo": "formato"})
    trabajo = gestor.obtener(sesion)
    trabajo.consolidacion.en_curso = "informe"  # calculándose mientras se genera
    try:
        generado = capturado["trabajo"](lambda *_: None)
    finally:
        trabajo.consolidacion.en_curso = None
    assert generado.nombre == "base_actualizado_v0.xlsx"
    assert generado.ruta.exists()


def test_un_doble_fallo_al_cargar_el_base_quita_tambien_el_informe(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si la doble falla vacía la ranura del base, el informe de ese base tampoco
    sigue: la interfaz no puede ofrecer aplicar sin base."""
    import rutas.archivos as rutas_archivos

    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    url = f"/api/sesion/{sesion}/consolidacion"
    assert cliente.post(f"{url}/informe", json=CONFIG).status_code == 200
    original = rutas_archivos.os.replace

    def falla(origen: Any, destino: Any) -> None:
        nombre_destino, nombre_origen = Path(destino).name, Path(origen).name
        if nombre_destino == "base.xlsx" or nombre_origen.startswith("publicando_"):
            raise OSError(28, "No space left on device")
        original(origen, destino)

    monkeypatch.setattr(rutas_archivos.os, "replace", falla)
    respuesta = subir(cliente, sesion, base, "base")
    monkeypatch.setattr(rutas_archivos.os, "replace", original)
    assert respuesta.status_code == 500
    assert "vuelva a subirlo" in respuesta.json()["error"]["mensaje"].lower()
    assert "base" not in gestor.obtener(sesion).archivos
    assert cliente.get(url).json()["hay_informe"] is False


def test_la_descarga_sin_base(cliente: TestClient) -> None:
    sesion = sesion_nueva(cliente)
    respuesta = cliente.post(f"/api/sesion/{sesion}/consolidacion/descarga", json={})
    assert respuesta.status_code == 404
    assert gestor.obtener(sesion).tareas == {}


# --- Devueltos subidos mientras se cambia el base ------------------------------


class _ListaQueSeDetiene(list[str]):
    """La lista de devueltos de la ronda: la primera vez que se recorre después de
    ``armar``, toma lo que tiene y espera a que ``accion()`` (en otro hilo) termine
    antes de seguir. Así se fuerza el intercalado que antes perdía un devuelto: el
    hilo de aplicar leía la lista, una subida añadía uno y la reescritura lo borraba."""

    armada = False

    def armar(self, accion: Any) -> None:
        self.accion = accion
        self.respuestas: list[Any] = []
        self.terminada = threading.Event()
        self.hilo: threading.Thread | None = None
        self.armada = True

    def __iter__(self) -> Any:
        if not self.armada:
            return super().__iter__()
        self.armada = False
        foto = list(super().__iter__())

        def lanzar() -> None:
            try:
                self.respuestas.append(self.accion())
            finally:
                self.terminada.set()

        self.hilo = threading.Thread(target=lanzar)
        self.hilo.start()
        # Con el cerrojo, la subida no puede añadir hasta que se suelte: aquí se espera
        # poco y se sigue; sin él, añade ahora y la foto ya no la tiene.
        self.terminada.wait(1.5)
        return iter(foto)


def test_un_devuelto_subido_mientras_se_apartan_los_aplicados_no_se_pierde(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    """Aplicar aparta los devueltos de su ronda en su hilo, y la subida de otro añade
    desde el bucle de eventos. Sin el cerrojo, la reescritura de la lista borraba el
    recién subido: respondía 200 y desaparecía de la ronda."""
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    url = f"/api/sesion/{sesion}/consolidacion"
    assert cliente.post(f"{url}/informe", json=CONFIG).status_code == 200
    estado = gestor.obtener(sesion).consolidacion
    lista = _ListaQueSeDetiene(estado.aportaciones)
    estado.aportaciones = lista
    tarde = devuelto(tmp_path / "eq2.xlsx", [["SO/003", "PUE-3"]])
    lista.armar(lambda: subir(cliente, sesion, tarde, "aportaciones"))
    aplicado = cliente.post(f"{url}/aplicar", json={})
    assert lista.hilo is not None
    lista.hilo.join(10)
    assert aplicado.status_code == 200, aplicado.text
    assert [r.status_code for r in lista.respuestas] == [200]
    ronda = cliente.get(url).json()["aportaciones"]
    assert [a["nombre_mostrado"] for a in ronda] == ["eq2.xlsx"]


def _subida_durante(
    cliente: TestClient, sesion: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, que: str
) -> tuple[Any, list[Any]]:
    """Lanza ``que`` (deshacer, cargar otro base o cambiar su hoja) y, en mitad, sube un
    devuelto. Devuelve la respuesta de ``que`` y la de la subida."""
    import rutas.archivos as rutas_archivos
    import rutas.consolidacion as rutas_consolidacion

    url = f"/api/sesion/{sesion}/consolidacion"
    tarde = devuelto(tmp_path / "eq3.xlsx", [["SO/002", "PUE-2"]])
    subidas: list[Any] = []

    def con_subida(original: Any) -> Any:
        def envoltorio(*args: Any, **kwargs: Any) -> Any:
            if not subidas:
                subidas.append(None)
                subidas[0] = subir(cliente, sesion, tarde, "aportaciones")
            return original(*args, **kwargs)

        return envoltorio

    objetivo: Any
    if que == "deshacer":
        objetivo, nombre = rutas_consolidacion, "_restaurar_base_de_la_copia"
    elif que == "base":
        objetivo, nombre = rutas_archivos, "procesar_archivo"
    else:
        objetivo, nombre = rutas_consolidacion, "procesar_archivo"
    original = getattr(objetivo, nombre)
    monkeypatch.setattr(objetivo, nombre, con_subida(original))
    if que == "deshacer":
        respuesta = cliente.post(f"{url}/deshacer")
    elif que == "base":
        respuesta = subir(cliente, sesion, tmp_path / "base.xlsx", "base")
    else:
        respuesta = cliente.post(f"{url}/base/hoja", json={"hoja": "Folios"})
    monkeypatch.setattr(objetivo, nombre, original)
    return respuesta, subidas


@pytest.mark.parametrize(
    ("que", "mensaje"),
    [
        ("deshacer", "Se está deshaciendo la última actualización"),
        ("base", "Se está cargando otro archivo base"),
        ("hoja", "Se está cambiando la hoja del archivo base"),
    ],
)
def test_subir_un_devuelto_mientras_cambia_el_base_da_409(
    cliente: TestClient,
    base: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    que: str,
    mensaje: str,
) -> None:
    """Deshacer, cargar otro base o cambiar su hoja descartan los devueltos de la ronda:
    uno subido a la vez respondía 200 y luego desaparecía. Ahora, 409 con lo que está en
    curso, y no queda nada suyo en la sesión."""
    sesion = _segunda_ronda(cliente, base, tmp_path)
    respuesta, subidas = _subida_durante(cliente, sesion, tmp_path, monkeypatch, que)
    assert respuesta.status_code == 200, respuesta.text
    assert subidas[0].status_code == 409, subidas[0].text
    error = subidas[0].json()["error"]
    assert error["codigo"] == "CONSOLIDACION_EN_CURSO"
    assert error["mensaje"] == f"{mensaje}; espere a que termine para subir un archivo devuelto."
    trabajo = gestor.obtener(sesion)
    assert trabajo.consolidacion.en_curso is None
    assert all(info.nombre_mostrado != "eq3.xlsx" for info in trabajo.archivos.values())


def test_subir_un_devuelto_mientras_se_calcula_el_informe_se_admite(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    """Con el informe calculándose, la subida sigue admitida (el informe no se publica y
    hay que recalcularlo: ``test_un_devuelto_que_llega_mientras_se_calcula…``)."""
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    trabajo = gestor.obtener(sesion)
    trabajo.consolidacion.en_curso = "informe"
    try:
        otro = devuelto(tmp_path / "eq2.xlsx", [["SO/003", "PUE-3"]])
        assert subir(cliente, sesion, otro, "aportaciones").status_code == 200
    finally:
        trabajo.consolidacion.en_curso = None
    assert len(trabajo.consolidacion.aportaciones) == 2


# --- Separar con el base cambiando --------------------------------------------


def test_separar_se_detiene_si_el_base_cambio_en_cola(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un aplicar mientras la separación espera en cola: el .zip saldría del base de otra
    versión. Como las descargas generadas, ``RESULTADO_CADUCADO`` y sin .zip."""
    from errores import ResultadoCaducado

    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    capturado = capturar_en_cola(monkeypatch)
    lanzar_separar(cliente, sesion, ["nombre"])
    assert cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={}).status_code == 200
    with pytest.raises(ResultadoCaducado, match="vuelva a separarlo"):
        capturado["trabajo"](lambda *_: None)
    assert list(gestor.obtener(sesion).directorio.glob("resultado_*")) == []


def test_separar_se_detiene_si_el_base_cambia_mientras_se_separa(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un aplicar a mitad de la separación: el .zip podría llevar parte de cada versión.
    Acaba en ``RESULTADO_CADUCADO`` y no deja el .zip."""
    import rutas.consolidacion as rutas_consolidacion
    from errores import ResultadoCaducado

    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG)
    capturado = capturar_en_cola(monkeypatch)
    lanzar_separar(cliente, sesion, ["nombre"])
    original = rutas_consolidacion._empaquetar_zip
    hechos: list[int] = []

    def con_aplicar(*args: Any, **kwargs: Any) -> Any:
        hechos.append(1)
        aplicado = cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})
        assert aplicado.status_code == 200, aplicado.text
        return original(*args, **kwargs)

    monkeypatch.setattr(rutas_consolidacion, "_empaquetar_zip", con_aplicar)
    with pytest.raises(ResultadoCaducado, match="vuelva a separarlo"):
        capturado["trabajo"](lambda *_: None)
    assert hechos == [1]
    directorio = gestor.obtener(sesion).directorio
    assert list(directorio.glob("resultado_*")) == []
    assert list(directorio.glob("separar_*")) == []


def test_separar_con_el_base_quieto_sigue_saliendo(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con el base quieto (o sólo calculándose el informe, que lo lee), la separación sale."""
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    capturado = capturar_en_cola(monkeypatch)
    lanzar_separar(cliente, sesion, ["nombre"])
    trabajo = gestor.obtener(sesion)
    trabajo.consolidacion.en_curso = "informe"
    try:
        resultado = capturado["trabajo"](lambda *_: None)
    finally:
        trabajo.consolidacion.en_curso = None
    assert resultado.ruta_zip.exists()


@pytest.mark.parametrize("que", ["deshacer", "base", "hoja"])
def test_un_devuelto_rechazado_al_anadirlo_deja_su_apunte_de_fallo(
    cliente: TestClient,
    base: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    que: str,
) -> None:
    """Si la operación empieza después de apuntar la subida (la segunda comprobación),
    el devuelto no entra en la ronda: además del ``ARCHIVO_SUBIDO`` en bien, otro con
    ``resultado`` fallo y el código como motivo, como una subida que no se publica. Sin
    él, el registro diría que se subió un archivo que no llegó a quedarse."""
    import rutas.consolidacion as rutas_consolidacion
    from rutas.dependencias import Apuntador

    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    trabajo = gestor.obtener(sesion)
    apuntes: list[tuple[str, str, dict[str, Any]]] = []

    def apuntar(self: Apuntador, tipo: str, **kwargs: Any) -> None:
        apuntes.append((tipo, "bien", dict(kwargs.get("detalle") or {})))

    def apuntar_sin_fallar(self: Apuntador, tipo: str, **kwargs: Any) -> None:
        apuntes.append((tipo, kwargs.get("resultado", "bien"), dict(kwargs.get("detalle") or {})))

    original_huella = rutas_consolidacion._huella

    def huella_y_empieza(ruta: Path) -> str:
        trabajo.consolidacion.en_curso = que  # empieza tras el apunte, antes de añadir
        return original_huella(ruta)

    monkeypatch.setattr(Apuntador, "apuntar", apuntar)
    monkeypatch.setattr(Apuntador, "apuntar_sin_fallar", apuntar_sin_fallar)
    monkeypatch.setattr(rutas_consolidacion, "_huella", huella_y_empieza)
    try:
        otro = devuelto(tmp_path / "eq2.xlsx", [["SO/003", "PUE-3"]])
        respuesta = subir(cliente, sesion, otro, "aportaciones")
    finally:
        trabajo.consolidacion.en_curso = None
    assert respuesta.status_code == 409, respuesta.text
    assert respuesta.json()["error"]["codigo"] == "CONSOLIDACION_EN_CURSO"
    subidas = [(r, d) for tipo, r, d in apuntes if tipo == "ARCHIVO_SUBIDO"]
    assert [r for r, _ in subidas] == ["bien", "fallo"]
    assert subidas[1][1] == {
        "ranura": "devuelto",
        "archivo": "eq2.xlsx",
        "motivo": "CONSOLIDACION_EN_CURSO",
    }
    assert len(trabajo.consolidacion.aportaciones) == 1
    assert all(info.nombre_mostrado != "eq2.xlsx" for info in trabajo.archivos.values())


# --- Separar con reglas de captura -------------------------------------------

REGLA_NOMBRE = {
    "clase": "valores",
    "columna": "nombre",
    "tipo": "lista",
    "valores": ["JUAN PEREZ", "ANA LOPEZ"],
}


def test_separar_con_reglas_las_lleva_cada_archivo(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "NORTE"]])
    respuesta = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/separar",
        json={"columnas": ["fecha"], "reglas": {"reglas": [REGLA_NOMBRE]}},
    )
    assert respuesta.status_code == 202, respuesta.json()
    id_tarea = respuesta.json()["id_tarea"]
    assert esperar_separar(cliente, sesion, id_tarea)["estado"] == "completado"
    salida = cliente.get(f"/api/sesion/{sesion}/consolidacion/separar/{id_tarea}/resultado").json()
    descarga = cliente.get(f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}")
    with zipfile.ZipFile(io.BytesIO(descarga.content)) as paquete:
        assert len(paquete.namelist()) == 3
        for nombre in paquete.namelist():
            hoja = load_workbook(io.BytesIO(paquete.read(nombre)))["Folios"]
            assert [str(v.sqref) for v in hoja.data_validations.dataValidation] == ["B2"]


def test_separar_con_reglas_lleva_las_tramas(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "NORTE"]])
    regla = {**REGLA_NOMBRE, "presentacion": {"trama_pendiente": "gris_12"}}
    respuesta = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/separar",
        json={"columnas": ["fecha"], "reglas": {"reglas": [regla]}},
    )
    assert respuesta.status_code == 202, respuesta.json()
    id_tarea = respuesta.json()["id_tarea"]
    assert esperar_separar(cliente, sesion, id_tarea)["estado"] == "completado"
    salida = cliente.get(f"/api/sesion/{sesion}/consolidacion/separar/{id_tarea}/resultado").json()
    descarga = cliente.get(f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}")
    with zipfile.ZipFile(io.BytesIO(descarga.content)) as paquete:
        assert paquete.namelist()
        for nombre in paquete.namelist():
            hoja = load_workbook(io.BytesIO(paquete.read(nombre)))["Folios"]
            pendientes = [
                r
                for c in hoja.conditional_formatting
                for r in c.rules
                if r.formula == ["LEN(B2)=0"]
            ]
            assert [r.dxf.fill.fill_type for r in pendientes] == ["gray125"]


def test_separar_con_regla_invalida(cliente: TestClient, base: Path, tmp_path: Path) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "NORTE"]])
    antes = set(gestor.obtener(sesion).tareas)
    url = f"/api/sesion/{sesion}/consolidacion/separar"
    inexistente = {**REGLA_NOMBRE, "columna": "NO_EXISTE"}
    # Una columna que no existe la detecta el servidor; una regla mal formada, el
    # esquema, que da su motivo en español. Todo 400 y antes de encolar nada.
    for reglas, estado in (
        ({"reglas": [inexistente]}, 400),
        ({"reglas": [{**REGLA_NOMBRE, "valores": []}]}, 400),
        ({"reglas": [REGLA_NOMBRE], "columnas_captura": ["NO_EXISTE"]}, 400),
        ({"reglas": [REGLA_NOMBRE], "proteger": True}, 400),
    ):
        respuesta = cliente.post(url, json={"columnas": ["fecha"], "reglas": reglas})
        assert respuesta.status_code == estado, respuesta.text
        assert "codigo" in respuesta.json()["error"]
    assert set(gestor.obtener(sesion).tareas) == antes


def test_separar_previa_con_regla_invalida(cliente: TestClient, base: Path, tmp_path: Path) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "NORTE"]])
    url = f"/api/sesion/{sesion}/consolidacion/separar/previa"
    inexistente = {**REGLA_NOMBRE, "columna": "NO_EXISTE"}
    respuesta = cliente.post(url, json={"columnas": ["fecha"], "reglas": {"reglas": [inexistente]}})
    assert respuesta.status_code == 400, respuesta.text
    assert respuesta.json()["error"]["codigo"] == "CONFIGURACION_INVALIDA"


def test_separar_columnas_invalidas_con_regla_invalida_da_422(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    # El error de las columnas (422) no se pierde porque la regla también falle (400).
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "NORTE"]])
    secreto = "clave-que-no-debe-salir"
    reglas = {"reglas": [{**REGLA_NOMBRE, "valores": []}], "proteger": True, "contrasena": secreto}
    for direccion in ("separar", "separar/previa"):
        url = f"/api/sesion/{sesion}/consolidacion/{direccion}"
        respuesta = cliente.post(url, json={"columnas": [], "reglas": reglas})
        assert respuesta.status_code == 422, respuesta.text
        assert respuesta.json()["error"]["codigo"] == "DATOS_INVALIDOS"
        assert secreto not in respuesta.text


def test_separar_columnas_validas_con_regla_invalida_da_400_en_espanol(
    cliente: TestClient, base: Path, tmp_path: Path
) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "NORTE"]])
    secreto = "clave-que-no-debe-salir"
    reglas = {"reglas": [{**REGLA_NOMBRE, "valores": []}], "proteger": True, "contrasena": secreto}
    for direccion in ("separar", "separar/previa"):
        url = f"/api/sesion/{sesion}/consolidacion/{direccion}"
        respuesta = cliente.post(url, json={"columnas": ["fecha"], "reglas": reglas})
        assert respuesta.status_code == 400, respuesta.text
        error = respuesta.json()["error"]
        assert error["codigo"] == "CONFIGURACION_INVALIDA"
        assert error["mensaje"].startswith('Columna "nombre": ')
        assert secreto not in respuesta.text


def test_la_documentacion_describe_las_reglas_de_separar() -> None:
    # Se validan aparte (para no tapar el 422 de las columnas), pero la API las sigue
    # documentando con su forma, no como un objeto cualquiera.
    esquemas = app.openapi()["components"]["schemas"]
    reglas = esquemas["SolicitudSeparar"]["properties"]["reglas"]
    assert {"$ref": "#/components/schemas/OpcionesReglas"} in reglas["anyOf"]
    assert "reglas" in esquemas["OpcionesReglas"]["properties"]


# --- El peso: en qué cola espera cada trabajo (spec de las dos colas, §4) ------


def test_la_descarga_del_base_segun_sus_celdas(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    url = f"/api/sesion/{sesion}/consolidacion/descarga"
    pesos = capturar_pesos(monkeypatch)
    # El base: 3 filas × 4 columnas. Sólo los datos, como un .xlsx de datos.
    generar_descarga(cliente, url, {"modo": "datos"})
    assert pesos[-1] == {"etiqueta": "descarga de consolidar", "peso": "ligero", "cifra": 12}
    monkeypatch.setattr(ajustes, "ligero_max_celdas_xlsx", 12)
    generar_descarga(cliente, url, {"modo": "datos"})
    assert pesos[-1]["peso"] == "pesado"
    # Con formato es una copia del archivo (sin openpyxl): ligera aun con los umbrales a 0.
    monkeypatch.setattr(ajustes, "ligero_max_celdas_openpyxl", 0)
    monkeypatch.setattr(ajustes, "ligero_max_celdas_xlsx", 0)
    generar_descarga(cliente, url, {"modo": "formato"})
    assert pesos[-1] == {"etiqueta": "descarga de consolidar", "peso": "ligero", "cifra": 12}


def test_separar_segun_las_celdas_del_libro(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Sólo la hoja leída: el libro entero (que suma cada celda con su XML) se prueba
    # aparte, en test_peso.py y en las pruebas de «otras hojas».
    monkeypatch.setattr(ajustes, "bytes_minimos_por_celda", 10**9)
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    pesos = capturar_pesos(monkeypatch)
    id_tarea = lanzar_separar(cliente, sesion, ["nombre"])
    assert esperar_separar(cliente, sesion, id_tarea)["estado"] == "completado"
    assert pesos[-1] == {"etiqueta": "separar", "peso": "ligero", "cifra": 12}
    monkeypatch.setattr(ajustes, "ligero_max_celdas_openpyxl", 12)
    id_tarea = lanzar_separar(cliente, sesion, ["nombre"])
    assert esperar_separar(cliente, sesion, id_tarea)["estado"] == "completado"
    assert pesos[-1] == {"etiqueta": "separar", "peso": "pesado", "cifra": 12}


def test_sin_cifras_es_pesado(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un base cuyas celdas no se pueden estimar (sin columnas descritas) va a la pesada,
    sin lanzar un error."""
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    pesos = capturar_pesos(monkeypatch)
    info_base = gestor.obtener(sesion).archivo("base")
    columnas = info_base.columnas
    info_base.columnas = []
    try:
        lanzar_descarga(cliente, f"/api/sesion/{sesion}/consolidacion/descarga", {"modo": "datos"})
    finally:
        info_base.columnas = columnas
    assert pesos[-1] == {"etiqueta": "descarga de consolidar", "peso": "pesado", "cifra": None}


def test_separar_es_exclusiva_por_encima_del_umbral(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Sólo la hoja leída: el libro entero (que suma cada celda con su XML) se prueba
    # aparte, en test_peso.py y en las pruebas de «otras hojas».
    monkeypatch.setattr(ajustes, "bytes_minimos_por_celda", 10**9)
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    marcas = capturar_exclusivas(monkeypatch)
    # El base: 3 filas × 4 columnas = 12 celdas.
    monkeypatch.setattr(ajustes, "celdas_exclusiva_openpyxl", 12)
    id_tarea = lanzar_separar(cliente, sesion, ["nombre"])
    assert esperar_separar(cliente, sesion, id_tarea)["estado"] == "completado"
    assert marcas[-1]["exclusiva"] is False
    monkeypatch.setattr(ajustes, "celdas_exclusiva_openpyxl", 11)
    id_tarea = lanzar_separar(cliente, sesion, ["nombre"])
    assert esperar_separar(cliente, sesion, id_tarea)["estado"] == "completado"
    assert marcas[-1] == {"etiqueta": "separar", "exclusiva": True, "cifra": 12}


def test_la_descarga_de_consolidar_nunca_es_exclusiva(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con formato es una copia del archivo (sin openpyxl); los datos, polars."""
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    marcas = capturar_exclusivas(monkeypatch)
    monkeypatch.setattr(ajustes, "celdas_exclusiva_openpyxl", 0)
    url = f"/api/sesion/{sesion}/consolidacion/descarga"
    generar_descarga(cliente, url, {"modo": "formato"})
    generar_descarga(cliente, url, {"modo": "datos"})
    assert [marca["exclusiva"] for marca in marcas] == [False, False]


def test_separar_por_encima_del_tope_de_celdas(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Separar copia cada celda con openpyxl: por encima del tope se rechaza antes de
    apuntar y de encolar, y se pide dividir el archivo (separar sin formato no sirve)."""
    # Sólo la hoja leída: el libro entero (que suma cada celda con su XML) se prueba
    # aparte, en test_peso.py y en las pruebas de «otras hojas».
    monkeypatch.setattr(ajustes, "bytes_minimos_por_celda", 10**9)
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    apuntes = capturar_apuntes(monkeypatch)
    antes = set(gestor.obtener(sesion).tareas)
    # El base: 3 filas × 4 columnas = 12 celdas.
    monkeypatch.setattr(ajustes, "max_celdas_formato", 11)
    respuesta = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/separar", json={"columnas": ["nombre"]}
    )
    assert respuesta.status_code == 400, respuesta.text
    error = respuesta.json()["error"]
    assert error["codigo"] == "DEMASIADAS_CELDAS"
    assert "12 celdas" in error["mensaje"]
    assert "11" in error["mensaje"]
    assert "Divida" in error["mensaje"]
    assert "TRABAJO_LANZADO" not in apuntes
    assert set(gestor.obtener(sesion).tareas) == antes

    # Justo en el tope, se lanza.
    monkeypatch.setattr(ajustes, "max_celdas_formato", 12)
    id_tarea = lanzar_separar(cliente, sesion, ["nombre"])
    assert "TRABAJO_LANZADO" in apuntes
    assert esperar_separar(cliente, sesion, id_tarea)["estado"] == "completado"


def test_el_tope_de_separar_cuenta_las_otras_hojas_del_libro(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Separar abre el base entero con openpyxl: una hoja grande detrás de la de datos
    (12 celdas) cuenta para el tope, antes de apuntar y de encolar."""
    sesion = preparar(cliente, anadir_hoja_grande(base), tmp_path, [["SO/001", "PUE-1"]])
    apuntes = capturar_apuntes(monkeypatch)
    antes = set(gestor.obtener(sesion).tareas)
    monkeypatch.setattr(ajustes, "max_celdas_formato", 1_000)  # la otra: 4 000 celdas
    respuesta = cliente.post(
        f"/api/sesion/{sesion}/consolidacion/separar", json={"columnas": ["nombre"]}
    )
    assert respuesta.status_code == 400, respuesta.text
    error = respuesta.json()["error"]
    assert error["codigo"] == "DEMASIADAS_CELDAS"
    assert "otras hojas muy grandes" in error["mensaje"]
    assert "Divida" in error["mensaje"]
    assert "TRABAJO_LANZADO" not in apuntes
    assert set(gestor.obtener(sesion).tareas) == antes


def _rechazo_al_aplicar(cliente: TestClient, sesion: str, apuntes: list[str]) -> dict[str, Any]:
    """Aplica esperando el rechazo del tope, y comprueba que no pasó nada."""
    trabajo = gestor.obtener(sesion)
    ruta_base = trabajo.ruta_origen("base", ".xlsx")
    contenido = ruta_base.read_bytes()
    respuesta = cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})
    assert respuesta.status_code == 400, respuesta.text
    error = dict(respuesta.json()["error"])
    assert error["codigo"] == "DEMASIADAS_CELDAS"
    assert "CONSOLIDAR_APLICAR" not in apuntes
    assert ruta_base.read_bytes() == contenido
    assert trabajo.consolidacion.version == 0
    assert trabajo.consolidacion.copia_anterior is None
    assert trabajo.consolidacion.en_curso is None
    assert trabajo.consolidacion.informe is not None  # se puede reintentar
    return error


def test_aplicar_por_encima_del_tope_de_celdas(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Aplicar escribe en el .xlsx abriéndolo entero con openpyxl, dentro de la
    petición y sin las colas: no tenía ningún tope. Ahora el de las demás copias, con
    la hoja leída (12 celdas) y con el libro entero, antes de tomar la marca y de
    apuntar: rechazado, no hay apunte ni cambio y la marca queda libre."""
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    assert cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG).is_success
    apuntes = capturar_apuntes(monkeypatch)
    monkeypatch.setattr(ajustes, "max_celdas_formato", 11)
    error = _rechazo_al_aplicar(cliente, sesion, apuntes)
    assert "12 celdas" in error["mensaje"]
    assert ".csv" in error["mensaje"]

    # Justo en el tope (con la hoja sola: su XML no cuenta aquí), se aplica.
    monkeypatch.setattr(ajustes, "max_celdas_formato", 12)
    monkeypatch.setattr(ajustes, "bytes_minimos_por_celda", 10**9)
    respuesta = cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})
    assert respuesta.status_code == 200, respuesta.text
    assert "CONSOLIDAR_APLICAR" in apuntes


def test_aplicar_cuenta_las_otras_hojas_del_libro(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion = preparar(cliente, anadir_hoja_grande(base), tmp_path, [["SO/001", "PUE-1"]])
    assert cliente.post(f"/api/sesion/{sesion}/consolidacion/informe", json=CONFIG).is_success
    apuntes = capturar_apuntes(monkeypatch)
    monkeypatch.setattr(ajustes, "max_celdas_formato", 1_000)  # la otra: 4 000 celdas
    error = _rechazo_al_aplicar(cliente, sesion, apuntes)
    assert "otras hojas muy grandes" in error["mensaje"]
    assert "Quite del libro las hojas que no necesite" in error["mensaje"]

    monkeypatch.setattr(ajustes, "max_celdas_formato", 2_000_000)
    respuesta = cliente.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={})
    assert respuesta.status_code == 200, respuesta.text


# --- Devueltos que fallan no dejan nada -------------------------------------------


def _contenido(sesion: str) -> tuple[set[str], set[str], list[str]]:
    trabajo = gestor.obtener(sesion)
    return (
        {ruta.name for ruta in trabajo.directorio.iterdir()},
        set(trabajo.archivos),
        list(trabajo.consolidacion.aportaciones),
    )


@pytest.mark.parametrize("como", ["corrupto", "extension"])
def test_un_devuelto_danado_no_deja_nada_en_la_sesion(
    cliente: TestClient, base: Path, tmp_path: Path, como: str
) -> None:
    """Antes quedaban su original y a veces su Parquet en la carpeta de la sesión, sin
    contar para el tope de devueltos: repetirlo llenaba el disco común."""
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    antes = _contenido(sesion)
    if como == "corrupto":
        ruta = tmp_path / "roto.xlsx"
        ruta.write_bytes(b"PK\x03\x04" + b"basura sin estructura" * 10)
    else:  # un CSV con extensión de Excel
        ruta = tmp_path / "disfrazado.xlsx"
        ruta.write_bytes(b"CLAVE,PUESTA\nSO/002,X\n")
    respuesta = subir(cliente, sesion, ruta, "aportaciones")
    assert respuesta.status_code in (400, 415), respuesta.text
    assert _contenido(sesion) == antes


def test_un_devuelto_sin_apunte_no_deja_nada_en_la_sesion(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sin su apunte (base ocupada), 503: ni en la ronda, ni descrito, ni en el disco."""
    from errores import ServidorOcupado
    from rutas.dependencias import Apuntador

    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    antes = _contenido(sesion)

    def ocupada(*_: Any, **__: Any) -> None:
        raise ServidorOcupado("El servidor está ocupado; vuelva a intentarlo en unos segundos.")

    monkeypatch.setattr(Apuntador, "apuntar", ocupada)
    otro = devuelto(tmp_path / "eq2.xlsx", [["SO/002", "PUE-2"]])
    assert subir(cliente, sesion, otro, "aportaciones").status_code == 503
    assert _contenido(sesion) == antes


def test_el_tope_de_devueltos_se_vuelve_a_mirar_antes_de_anadir(
    cliente: TestClient, base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Varias subidas en paralelo pasaban todas la comprobación del principio. Se simula
    que otra entra mientras ésta calcula su huella: ya no cabe y no deja nada."""
    import rutas.consolidacion as rutas_consolidacion

    monkeypatch.setattr(ajustes, "max_aportaciones", 2)
    sesion = preparar(cliente, base, tmp_path, [["SO/001", "PUE-1"]])
    antes = _contenido(sesion)
    trabajo = gestor.obtener(sesion)
    original = rutas_consolidacion._huella

    def con_otra_a_la_vez(ruta: Path) -> str:
        trabajo.consolidacion.aportaciones.append(antes[2][0])  # «otra» que acaba de entrar
        return original(ruta)

    monkeypatch.setattr(rutas_consolidacion, "_huella", con_otra_a_la_vez)
    otro = devuelto(tmp_path / "eq2.xlsx", [["SO/002", "PUE-2"]])
    respuesta = subir(cliente, sesion, otro, "aportaciones")
    assert respuesta.status_code == 400
    assert "No se pueden cargar más de 2" in respuesta.json()["error"]["mensaje"]
    trabajo.consolidacion.aportaciones.pop()
    assert _contenido(sesion) == antes

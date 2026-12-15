"""API de «Encontrar duplicados», de extremo a extremo con ``TestClient``."""

from __future__ import annotations

import io
import logging
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from config import ajustes
from errores import ResultadoCaducado
from main import app
from servicios.sesiones import gestor
from servicios.tareas import ESTADO_EJECUTANDO, Tarea
from tests.ayudantes_salida import (
    capturar_en_cola,
    capturar_pesos,
    generar_con_error,
    generar_descarga,
    lanzar_descarga,
)
from tests.conftest import escribir_csv

FILAS = [
    ["NOMBRE", "FECHA", "NOTA"],
    ["José Pérez López", "1990-01-01", "=SUMA(A1)"],
    ["Ana Ruiz", "1980-02-02", ""],
    ["JOSE PEREZ LOPEZ", "1990-01-01", ""],
    ["Jose Peres Lopez", "1985-05-05", ""],
]

# A≈B y B≈C pero A≉C con «ratio»: un grupo que hay que revisar.
CADENA = [
    ["NOMBRE"],
    ["abcdefghijklmnopqrst"],
    ["abcdefghijklmnopqrxy"],
    ["abcdefghijklmnopwxyz"],
    ["zzzz yyyy"],
    ["Ana Ruiz"],
    ["ANA RUIZ"],
]


@pytest.fixture
def cliente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    # Con monkeypatch: al terminar, la raíz vuelve a la de antes y no se queda
    # apuntando a la carpeta temporal de esta prueba, ya borrada.
    monkeypatch.setattr(gestor, "raiz", tmp_path / "sesiones")
    with TestClient(app) as instancia:
        yield instancia


def crear_sesion(cliente: TestClient) -> str:
    respuesta = cliente.post("/api/sesion")
    assert respuesta.status_code == 201
    return str(respuesta.json()["identificador"])


def subir(cliente: TestClient, sesion: str, ruta: Path) -> None:
    with ruta.open("rb") as fichero:
        respuesta = cliente.post(
            f"/api/sesion/{sesion}/archivos/a", files={"archivo": (ruta.name, fichero)}
        )
    assert respuesta.status_code == 200, respuesta.text


def con_archivo(cliente: TestClient, tmp_path: Path, filas: list[list[str]]) -> str:
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, escribir_csv(tmp_path / "padron.csv", filas))
    return sesion


def esperar(cliente: TestClient, sesion: str, tarea: str) -> dict[str, Any]:
    for _ in range(200):
        datos = cliente.get(f"/api/sesion/{sesion}/duplicados/{tarea}/progreso").json()
        if datos["estado"] in ("completado", "error"):
            return dict(datos)
        time.sleep(0.05)
    raise AssertionError("la búsqueda no terminó a tiempo")


def buscar(cliente: TestClient, sesion: str, **solicitud: Any) -> str:
    respuesta = cliente.post(
        f"/api/sesion/{sesion}/duplicados", json={"columna": "NOMBRE", **solicitud}
    )
    assert respuesta.status_code == 202, respuesta.text
    tarea = str(respuesta.json()["id_tarea"])
    assert esperar(cliente, sesion, tarea)["estado"] == "completado"
    return tarea


def descargar(cliente: TestClient, sesion: str, tarea: str, **solicitud: Any) -> Any:
    datos = generar_descarga(cliente, f"/api/sesion/{sesion}/duplicados/{tarea}/salida", solicitud)
    archivo = cliente.get(f"/api/sesion/{sesion}/descargas/{datos['id_descarga']}")
    assert archivo.status_code == 200
    return datos, archivo


def test_recorrido_completo(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_archivo(cliente, tmp_path, FILAS)

    sin_exacta = buscar(cliente, sesion)
    resumen = cliente.get(f"/api/sesion/{sesion}/duplicados/{sin_exacta}/resumen").json()
    assert resumen["grupos"] == 1
    assert resumen["filas_en_grupos"] == 3
    assert resumen["umbral"] == 90
    assert resumen["columna_exacta"] is False

    con_exacta = buscar(cliente, sesion, columna_exacta="FECHA")
    resumen = cliente.get(f"/api/sesion/{sesion}/duplicados/{con_exacta}/resumen").json()
    assert resumen["grupos"] == 1
    assert resumen["filas_en_grupos"] == 2
    assert resumen["columna_exacta"] is True

    previa = cliente.post(
        f"/api/sesion/{sesion}/duplicados/{sin_exacta}/vista_previa", json={"filtro": "todos"}
    ).json()
    assert previa["columnas"][:4] == ["GRUPO", "PARECIDO", "REVISAR", "FILA_ORIGINAL"]
    assert previa["columnas"][4:] == ["NOMBRE", "FECHA", "NOTA"]
    assert previa["total"] == 3
    assert [fila[3] for fila in previa["filas"]] == ["2", "4", "5"]


def test_vista_previa_por_revisar(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_archivo(cliente, tmp_path, CADENA)
    tarea = buscar(cliente, sesion, algoritmo="ratio")
    resumen = cliente.get(f"/api/sesion/{sesion}/duplicados/{tarea}/resumen").json()
    assert resumen["grupos"] == 2
    assert resumen["grupos_revisar"] == 1

    previa = cliente.post(
        f"/api/sesion/{sesion}/duplicados/{tarea}/vista_previa", json={"filtro": "revisar"}
    ).json()
    assert previa["total"] == 3
    assert {fila[2] for fila in previa["filas"]} == {"sí"}


def test_descarga_xlsx_y_csv(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_archivo(cliente, tmp_path, FILAS)
    tarea = buscar(cliente, sesion)

    datos, archivo = descargar(cliente, sesion, tarea, formato="xlsx", filas="duplicados")
    assert datos["filas"] == 3
    assert datos["nombre_archivo"] == "padron_duplicados.xlsx"
    hoja = load_workbook(io.BytesIO(archivo.content)).active
    assert hoja is not None
    assert [celda.value for celda in hoja[1]][:4] == [
        "GRUPO",
        "PARECIDO",
        "REVISAR",
        "FILA_ORIGINAL",
    ]
    assert hoja.cell(row=2, column=7).value == "'=SUMA(A1)"
    assert hoja.cell(row=2, column=1).fill.fill_type == "solid"

    otra = cliente.get(f"/api/sesion/{sesion}/descargas/{datos['id_descarga']}")
    assert otra.status_code == 404

    datos, archivo = descargar(cliente, sesion, tarea, formato="csv", filas="todas")
    assert datos["filas"] == 4
    assert datos["nombre_archivo"] == "padron_duplicados.csv"
    assert archivo.content.decode("utf-8-sig").splitlines()[0].startswith("GRUPO,")


@pytest.mark.parametrize(
    ("solicitud", "estado", "codigo"),
    [
        ({"columna": "NO EXISTE"}, 400, "COLUMNA_INEXISTENTE"),
        ({"columna": "NOMBRE", "columna_exacta": "NO EXISTE"}, 400, "COLUMNA_INEXISTENTE"),
        ({"columna": "NOMBRE", "columna_exacta": "NOMBRE"}, 400, "CONFIGURACION_INVALIDA"),
        ({"columna": "NOMBRE", "umbral": 101}, 422, "DATOS_INVALIDOS"),
        ({"columna": "NOMBRE", "umbral": 49}, 422, "DATOS_INVALIDOS"),
        ({"columna": "NOMBRE", "umbral": "90"}, 422, "DATOS_INVALIDOS"),
        ({"columna": "NOMBRE", "algoritmo": "otro"}, 422, "DATOS_INVALIDOS"),
    ],
)
def test_errores(
    cliente: TestClient, tmp_path: Path, solicitud: dict[str, Any], estado: int, codigo: str
) -> None:
    sesion = con_archivo(cliente, tmp_path, FILAS)
    respuesta = cliente.post(f"/api/sesion/{sesion}/duplicados", json=solicitud)
    assert respuesta.status_code == estado
    error = respuesta.json()["error"]
    assert error["codigo"] == codigo
    assert error["mensaje"]


def test_exacta_igual_explica_el_motivo(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_archivo(cliente, tmp_path, FILAS)
    respuesta = cliente.post(
        f"/api/sesion/{sesion}/duplicados", json={"columna": "NOMBRE", "columna_exacta": "NOMBRE"}
    )
    assert "distinta" in respuesta.json()["error"]["mensaje"]


def test_sin_archivo(cliente: TestClient) -> None:
    sesion = crear_sesion(cliente)
    respuesta = cliente.post(f"/api/sesion/{sesion}/duplicados", json={"columna": "NOMBRE"})
    assert respuesta.status_code == 404
    assert "Todavía no se ha cargado" in respuesta.json()["error"]["mensaje"]


def test_sesion_invalida(cliente: TestClient) -> None:
    respuesta = cliente.post("/api/sesion/..%2F..%2Fetc/duplicados", json={"columna": "NOMBRE"})
    assert 400 <= respuesta.status_code < 500


def test_resumen_antes_de_terminar(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_archivo(cliente, tmp_path, FILAS)
    gestor.obtener(sesion).tareas["enmarcha"] = Tarea(
        identificador="enmarcha", estado=ESTADO_EJECUTANDO
    )
    respuesta = cliente.get(f"/api/sesion/{sesion}/duplicados/enmarcha/resumen")
    assert respuesta.status_code == 409


def test_cancelar(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_archivo(cliente, tmp_path, FILAS)
    tarea = buscar(cliente, sesion)
    assert cliente.delete(f"/api/sesion/{sesion}/duplicados/{tarea}").status_code == 204


def test_demasiadas_filas_excel(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion = con_archivo(cliente, tmp_path, FILAS)
    tarea = buscar(cliente, sesion)
    monkeypatch.setattr(ajustes, "max_filas_excel", 2)
    final = generar_con_error(
        cliente,
        f"/api/sesion/{sesion}/duplicados/{tarea}/salida",
        {"formato": "xlsx", "filas": "todas"},
    )
    assert final["codigo_error"] == "DEMASIADAS_FILAS"
    # El resultado da el mismo error, con su código, en vez de uno genérico.
    assert final["resultado"].json()["error"]["codigo"] == "DEMASIADAS_FILAS"
    assert list(gestor.obtener(sesion).directorio.glob("resultado_*")) == []


def test_la_salida_se_detiene_si_el_archivo_cambio_en_cola(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion = con_archivo(cliente, tmp_path, FILAS)
    tarea = buscar(cliente, sesion)
    capturado = capturar_en_cola(monkeypatch)
    lanzar_descarga(cliente, f"/api/sesion/{sesion}/duplicados/{tarea}/salida", {})
    subir(cliente, sesion, escribir_csv(tmp_path / "otro.csv", FILAS[:3]))
    with pytest.raises(ResultadoCaducado, match="vuelva a buscar"):
        capturado["trabajo"](lambda *_: None)


def test_registros_sin_datos(
    cliente: TestClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    sesion = con_archivo(cliente, tmp_path, FILAS)
    tarea = buscar(cliente, sesion, columna_exacta="FECHA")
    cliente.post(f"/api/sesion/{sesion}/duplicados/{tarea}/vista_previa", json={})
    descargar(cliente, sesion, tarea, formato="xlsx", filas="todas")
    texto = caplog.text
    for prohibido in ("NOMBRE", "FECHA", "José", "Pérez", "padron"):
        assert prohibido not in texto


# --- El peso: en qué cola espera cada trabajo (spec de las dos colas, §4) ------


def test_la_busqueda_pequena_es_ligera_y_por_encima_del_umbral_pesada(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pesos = capturar_pesos(monkeypatch)
    sesion = con_archivo(cliente, tmp_path, FILAS)
    buscar(cliente, sesion)
    # 4 únicos: 4 × 3 / 2 parejas.
    assert pesos[-1] == {"etiqueta": "duplicados", "peso": "ligero", "cifra": 6}

    monkeypatch.setattr(ajustes, "ligero_max_comparaciones", 1)
    buscar(cliente, sesion)
    assert pesos[-1] == {"etiqueta": "duplicados", "peso": "pesado", "cifra": 6}


def test_la_descarga_csv_es_ligera_y_xlsx_segun_sus_celdas(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion = con_archivo(cliente, tmp_path, FILAS)
    tarea = buscar(cliente, sesion)
    pesos = capturar_pesos(monkeypatch)
    # Todas: 4 filas × (3 del archivo + GRUPO, PARECIDO, REVISAR y FILA_ORIGINAL).
    descargar(cliente, sesion, tarea, formato="xlsx", filas="todas")
    assert pesos[-1] == {"etiqueta": "descarga de duplicados", "peso": "ligero", "cifra": 28}
    # Sólo las 3 en un grupo.
    descargar(cliente, sesion, tarea, formato="xlsx", filas="duplicados")
    assert pesos[-1]["cifra"] == 21

    monkeypatch.setattr(ajustes, "ligero_max_celdas_xlsx", 21)
    descargar(cliente, sesion, tarea, formato="xlsx", filas="duplicados")
    assert pesos[-1]["peso"] == "pesado"
    descargar(cliente, sesion, tarea, formato="csv", filas="duplicados")
    assert pesos[-1]["peso"] == "ligero"


def test_duplicados_usa_su_parte_de_los_nucleos(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La ruta pasa al motor los núcleos que tocan con los pesados en marcha (spec §5.2)."""
    import os

    import servicios.duplicados as modulo
    from servicios.tareas import registro_tareas

    recibidos: list[int] = []
    cdist_original = modulo.process.cdist

    def cdist_que_anota(*argumentos: Any, **nombrados: Any) -> Any:
        recibidos.append(int(nombrados["workers"]))
        return cdist_original(*argumentos, **nombrados)

    monkeypatch.setattr(modulo.process, "cdist", cdist_que_anota)
    monkeypatch.setattr(registro_tareas, "pesados_en_marcha", lambda: 2)
    monkeypatch.setattr(ajustes, "celdas_minimas_paralelo", 1)
    sesion = con_archivo(cliente, tmp_path, FILAS)
    buscar(cliente, sesion)
    assert recibidos
    assert set(recibidos) == {max(1, (os.cpu_count() or 1) // 2)}

"""API de «Comparar dos versiones», de extremo a extremo con ``TestClient``."""

from __future__ import annotations

import io
import logging
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from config import ajustes
from main import app
from servicios.sesiones import gestor
from servicios.tareas import ESTADO_EJECUTANDO, Tarea
from tests.ayudantes_salida import (
    capturar_apuntes,
    capturar_en_cola,
    capturar_exclusivas,
    capturar_pesos,
    generar_con_error,
    generar_descarga,
    lanzar_descarga,
)
from tests.conftest import anadir_hoja_grande, escribir_csv

ORIGINAL = [
    ["FOLIO", "NOMBRE", "ESTATUS"],
    ["1", "Ana", "=SUMA(A1)"],
    ["2", "Luis", ""],
    ["3", "Eva", "Concluido"],
    ["4", "Sol", "Pendiente"],
    ["5", "Paz", "Pendiente"],
    ["5", "Paz bis", "Pendiente"],
]
# 1: ESTATUS modificado (antes, algo que parece fórmula: va en la original, que
# es CSV, porque openpyxl guardaría una fórmula de verdad); 2: relleno; 3: borrado;
# 4: quitada; 6: añadida; 5: repetida en la original; OBS: columna nueva.
NUEVA = [
    ["FOLIO", "NOMBRE", "ESTATUS", "OBS"],
    ["1", "Ana", "Pendiente", ""],
    ["2", "Luis", "En proceso", ""],
    ["3", "Eva", "", "x"],
    ["5", "Paz", "Pendiente", ""],
    ["6", "Gil", "Pendiente", ""],
]


def crear_xlsx(ruta: Path, filas: list[list[str]]) -> Path:
    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.title = "Datos"
    for fila in filas:
        hoja.append(fila)
    libro.save(ruta)
    return ruta


@pytest.fixture
def cliente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    # Con monkeypatch: al terminar, la raíz vuelve a la de antes y no se queda
    # apuntando a la carpeta temporal de esta prueba, ya borrada.
    monkeypatch.setattr(gestor, "raiz", tmp_path / "sesiones")
    with TestClient(app) as instancia:
        yield instancia


def subir(cliente: TestClient, sesion: str, ranura: str, ruta: Path) -> None:
    with ruta.open("rb") as fichero:
        respuesta = cliente.post(
            f"/api/sesion/{sesion}/archivos/{ranura}", files={"archivo": (ruta.name, fichero)}
        )
    assert respuesta.status_code == 200, respuesta.text


def con_versiones(
    cliente: TestClient, tmp_path: Path, nueva_csv: bool = False, nueva: list[list[str]] = NUEVA
) -> str:
    sesion = str(cliente.post("/api/sesion").json()["identificador"])
    subir(cliente, sesion, "a", escribir_csv(tmp_path / "original.csv", ORIGINAL))
    ruta_nueva = (
        escribir_csv(tmp_path / "devuelto.csv", nueva)
        if nueva_csv
        else crear_xlsx(tmp_path / "devuelto.xlsx", nueva)
    )
    subir(cliente, sesion, "b", ruta_nueva)
    return sesion


def esperar(cliente: TestClient, ruta: str) -> dict[str, Any]:
    for _ in range(400):
        datos = cliente.get(ruta).json()
        if datos["estado"] in ("completado", "error"):
            return dict(datos)
        time.sleep(0.05)
    raise AssertionError("no terminó a tiempo")


def comparar(cliente: TestClient, sesion: str, **solicitud: Any) -> str:
    cuerpo = {"columna_clave_original": "FOLIO", "columna_clave_nueva": "FOLIO", **solicitud}
    respuesta = cliente.post(f"/api/sesion/{sesion}/comparacion", json=cuerpo)
    assert respuesta.status_code == 202, respuesta.text
    tarea = str(respuesta.json()["id_tarea"])
    progreso = esperar(cliente, f"/api/sesion/{sesion}/comparacion/{tarea}/progreso")
    assert progreso["estado"] == "completado", progreso
    return tarea


def descargar(cliente: TestClient, sesion: str, datos: dict[str, Any]) -> bytes:
    archivo = cliente.get(f"/api/sesion/{sesion}/descargas/{datos['id_descarga']}")
    assert archivo.status_code == 200
    otra = cliente.get(f"/api/sesion/{sesion}/descargas/{datos['id_descarga']}")
    assert otra.status_code == 404
    return archivo.content


def test_columnas_y_clave_propuesta(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_versiones(cliente, tmp_path)
    datos = cliente.get(f"/api/sesion/{sesion}/comparacion/columnas").json()
    assert [(c["original"], c["nueva"]) for c in datos["comunes"]] == [
        ("FOLIO", "FOLIO"),
        ("NOMBRE", "NOMBRE"),
        ("ESTATUS", "ESTATUS"),
    ]
    assert datos["solo_nueva"] == ["OBS"]
    assert datos["solo_original"] == []
    assert (datos["clave_original"], datos["clave_nueva"]) == ("NOMBRE", "NOMBRE")


def test_recorrido_completo(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_versiones(cliente, tmp_path)
    tarea = comparar(cliente, sesion)
    resumen = cliente.get(f"/api/sesion/{sesion}/comparacion/{tarea}/resumen").json()
    assert resumen["emparejadas"] == 3
    assert (resumen["anadidas"], resumen["quitadas"]) == (1, 1)
    assert (resumen["rellenos"], resumen["borrados"], resumen["modificados"]) == (1, 1, 1)
    assert resumen["celdas_cambiadas"] == 3
    assert resumen["cambios_por_columna"] == [{"columna": "ESTATUS", "cantidad": 3}]
    assert resumen["solo_nueva"] == ["OBS"]
    assert resumen["admite_marcado"] is True
    assert resumen["columnas_comparadas"] == 2
    # El folio 5, repetido en la original, deja fuera también su fila de la nueva.
    assert [(i["tipo"], i["origen"]) for i in resumen["incidencias"]] == [
        ("CLAVE_REPETIDA_ORIGINAL", "versión original"),
        ("CLAVE_REPETIDA_EN_LA_OTRA", "versión nueva"),
    ]


def test_vista_previa(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_versiones(cliente, tmp_path)
    tarea = comparar(cliente, sesion)
    ruta = f"/api/sesion/{sesion}/comparacion/{tarea}/vista_previa"
    cambios = cliente.post(ruta, json={"vista": "cambios"}).json()
    assert cambios["columnas"] == [
        "CLAVE",
        "COLUMNA",
        "TIPO",
        "ANTES",
        "DESPUES",
        "FILA_ORIGINAL",
        "FILA_NUEVA",
    ]
    assert cambios["total"] == 3
    assert [fila[0] for fila in cambios["filas"]] == ["1", "2", "3"]
    filtrada = cliente.post(ruta, json={"vista": "cambios", "columna": "NOMBRE"}).json()
    assert filtrada["total"] == 0
    anadidas = cliente.post(ruta, json={"vista": "anadidas"}).json()
    assert anadidas["columnas"][0] == "FILA_NUEVA"
    assert anadidas["filas"][0][:2] == ["6", "6"]
    quitadas = cliente.post(ruta, json={"vista": "quitadas"}).json()
    assert quitadas["filas"] == [["5", "4", "Sol", "Pendiente"]]


def test_informe_hojas(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_versiones(cliente, tmp_path)
    tarea = comparar(cliente, sesion)
    datos = generar_descarga(cliente, f"/api/sesion/{sesion}/comparacion/{tarea}/informe")
    assert datos["nombre_archivo"] == "devuelto_comparacion.xlsx"
    libro = load_workbook(io.BytesIO(descargar(cliente, sesion, datos)))
    assert libro.sheetnames == ["Resumen", "Cambios", "Añadidas", "Quitadas", "Incidencias"]
    cambios = libro["Cambios"]
    assert [c.value for c in cambios[1]] == [
        "CLAVE",
        "COLUMNA",
        "TIPO",
        "ANTES",
        "DESPUES",
        "FILA_ORIGINAL",
        "FILA_NUEVA",
    ]
    assert cambios["D2"].value == "'=SUMA(A1)"
    assert [c.value for c in libro["Incidencias"][2]][:3] == [
        "versión original",
        "clave repetida",
        "5",
    ]


def test_informe_sin_hojas_vacias(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_versiones(cliente, tmp_path, nueva_csv=True, nueva=ORIGINAL[:5])
    tarea = comparar(cliente, sesion)
    datos = generar_descarga(cliente, f"/api/sesion/{sesion}/comparacion/{tarea}/informe")
    libro = load_workbook(io.BytesIO(descargar(cliente, sesion, datos)))
    # Sin cambios, añadidas ni quitadas; la clave repetida de la original sí
    # deja su hoja de incidencias.
    assert libro.sheetnames == ["Resumen", "Incidencias"]


def test_marcado(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_versiones(cliente, tmp_path)
    tarea = comparar(cliente, sesion)
    lanzado = cliente.post(f"/api/sesion/{sesion}/comparacion/{tarea}/marcado")
    assert lanzado.status_code == 202, lanzado.text
    id_marcado = lanzado.json()["id_tarea"]
    progreso = esperar(cliente, f"/api/sesion/{sesion}/comparacion/marcado/{id_marcado}/progreso")
    assert progreso["estado"] == "completado", progreso
    datos = cliente.get(f"/api/sesion/{sesion}/comparacion/marcado/{id_marcado}/resultado").json()
    assert datos["nombre_archivo"] == "devuelto_marcado.xlsx"
    hoja = load_workbook(io.BytesIO(descargar(cliente, sesion, datos)))["Datos"]
    assert hoja["C2"].fill.fill_type == "solid"
    assert hoja["C2"].comment.text == "Antes: =SUMA(A1)"


def test_marcado_rechaza_csv(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_versiones(cliente, tmp_path, nueva_csv=True)
    tarea = comparar(cliente, sesion)
    resumen = cliente.get(f"/api/sesion/{sesion}/comparacion/{tarea}/resumen").json()
    assert resumen["admite_marcado"] is False
    respuesta = cliente.post(f"/api/sesion/{sesion}/comparacion/{tarea}/marcado")
    assert respuesta.status_code == 400
    assert respuesta.json()["error"]["codigo"] == "CONFIGURACION_INVALIDA"


@pytest.mark.parametrize(
    ("solicitud", "estado", "codigo"),
    [
        ({"columna_clave_original": "NO"}, 400, "COLUMNA_INEXISTENTE"),
        ({"columna_clave_nueva": "NO"}, 400, "COLUMNA_INEXISTENTE"),
        ({"columnas_excluidas": ["NO"]}, 400, "COLUMNA_INEXISTENTE"),
        ({"opciones_clave": {"ignorar_mayusculas": "quizá"}}, 422, "DATOS_INVALIDOS"),
    ],
)
def test_errores(
    cliente: TestClient, tmp_path: Path, solicitud: dict[str, Any], estado: int, codigo: str
) -> None:
    sesion = con_versiones(cliente, tmp_path)
    cuerpo = {"columna_clave_original": "FOLIO", "columna_clave_nueva": "FOLIO", **solicitud}
    respuesta = cliente.post(f"/api/sesion/{sesion}/comparacion", json=cuerpo)
    assert respuesta.status_code == estado
    assert respuesta.json()["error"]["codigo"] == codigo


def test_sin_version_nueva(cliente: TestClient, tmp_path: Path) -> None:
    sesion = str(cliente.post("/api/sesion").json()["identificador"])
    subir(cliente, sesion, "a", escribir_csv(tmp_path / "original.csv", ORIGINAL))
    respuesta = cliente.post(
        f"/api/sesion/{sesion}/comparacion",
        json={"columna_clave_original": "FOLIO", "columna_clave_nueva": "FOLIO"},
    )
    assert respuesta.status_code == 404


def test_resumen_antes_de_terminar(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_versiones(cliente, tmp_path)
    gestor.obtener(sesion).tareas["enmarcha"] = Tarea(
        identificador="enmarcha", estado=ESTADO_EJECUTANDO
    )
    respuesta = cliente.get(f"/api/sesion/{sesion}/comparacion/enmarcha/resumen")
    assert respuesta.status_code == 409


def test_demasiadas_filas(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion = con_versiones(cliente, tmp_path)
    tarea = comparar(cliente, sesion)
    monkeypatch.setattr(ajustes, "max_filas_excel", 1)
    final = generar_con_error(cliente, f"/api/sesion/{sesion}/comparacion/{tarea}/informe")
    assert final["codigo_error"] == "DEMASIADAS_FILAS"
    assert final["resultado"].json()["error"]["codigo"] == "DEMASIADAS_FILAS"


def test_registros_sin_datos(
    cliente: TestClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    sesion = con_versiones(cliente, tmp_path)
    tarea = comparar(cliente, sesion)
    cliente.post(f"/api/sesion/{sesion}/comparacion/{tarea}/vista_previa", json={})
    generar_descarga(cliente, f"/api/sesion/{sesion}/comparacion/{tarea}/informe")
    for prohibido in ("FOLIO", "NOMBRE", "ESTATUS", "Pendiente", "Luis", "devuelto", "SUMA"):
        assert prohibido not in caplog.text


def test_ids_de_otra_tarea(cliente: TestClient, tmp_path: Path) -> None:
    """Pedir el resumen con el id de una copia marcada, o el resultado del
    marcado con el de una comparación, no puede dar un error interno."""
    sesion = con_versiones(cliente, tmp_path)
    tarea = comparar(cliente, sesion)
    id_marcado = cliente.post(f"/api/sesion/{sesion}/comparacion/{tarea}/marcado").json()[
        "id_tarea"
    ]
    esperar(cliente, f"/api/sesion/{sesion}/comparacion/marcado/{id_marcado}/progreso")
    resumen = cliente.get(f"/api/sesion/{sesion}/comparacion/{id_marcado}/resumen")
    assert resumen.status_code == 404
    resultado = cliente.get(f"/api/sesion/{sesion}/comparacion/marcado/{tarea}/resultado")
    assert resultado.status_code == 404


def test_resultado_del_marcado_dos_veces(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_versiones(cliente, tmp_path)
    tarea = comparar(cliente, sesion)
    id_marcado = cliente.post(f"/api/sesion/{sesion}/comparacion/{tarea}/marcado").json()[
        "id_tarea"
    ]
    esperar(cliente, f"/api/sesion/{sesion}/comparacion/marcado/{id_marcado}/progreso")
    ruta = f"/api/sesion/{sesion}/comparacion/marcado/{id_marcado}/resultado"
    descargar(cliente, sesion, cliente.get(ruta).json())
    otra = cliente.get(ruta)
    assert otra.status_code == 404
    assert "Vuelva a generar" in otra.json()["error"]["mensaje"]


def test_version_resubida_invalida_el_resultado(cliente: TestClient, tmp_path: Path) -> None:
    """Con otra versión nueva subida, el resultado anterior marcaría y contaría
    filas que ya no son las mismas: se pide comparar otra vez."""
    sesion = con_versiones(cliente, tmp_path)
    tarea = comparar(cliente, sesion)
    subir(cliente, sesion, "b", crear_xlsx(tmp_path / "otra.xlsx", NUEVA[:3]))
    for ruta in ("resumen", "informe", "marcado"):
        metodo = cliente.get if ruta == "resumen" else cliente.post
        respuesta = metodo(f"/api/sesion/{sesion}/comparacion/{tarea}/{ruta}")
        assert respuesta.status_code == 409, ruta
        assert "vuelva a comparar" in respuesta.json()["error"]["mensaje"].lower()


def test_el_informe_se_detiene_si_las_versiones_cambiaron_en_cola(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from errores import ResultadoCaducado

    sesion = con_versiones(cliente, tmp_path)
    tarea = comparar(cliente, sesion)
    capturado = capturar_en_cola(monkeypatch)
    lanzar_descarga(cliente, f"/api/sesion/{sesion}/comparacion/{tarea}/informe")
    subir(cliente, sesion, "b", crear_xlsx(tmp_path / "otra.xlsx", NUEVA[:3]))
    with pytest.raises(ResultadoCaducado, match="vuelva a comparar"):
        capturado["trabajo"](lambda *_: None)


def test_ids_de_la_otra_clase_en_el_informe(cliente: TestClient, tmp_path: Path) -> None:
    """El id de un informe no es una comparación, ni el de una copia marcada un informe."""
    sesion = con_versiones(cliente, tmp_path)
    tarea = comparar(cliente, sesion)
    url = f"/api/sesion/{sesion}/comparacion/{tarea}/informe"
    id_informe = lanzar_descarga(cliente, url)
    id_marcado = cliente.post(f"/api/sesion/{sesion}/comparacion/{tarea}/marcado").json()[
        "id_tarea"
    ]
    esperar(cliente, f"/api/sesion/{sesion}/comparacion/marcado/{id_marcado}/progreso")
    esperar(cliente, f"{url}/{id_informe}/progreso")
    assert cliente.get(f"/api/sesion/{sesion}/comparacion/{id_informe}/resumen").status_code == 404
    assert cliente.get(f"{url}/{id_marcado}/resultado").status_code == 404
    marcado = f"/api/sesion/{sesion}/comparacion/marcado/{id_informe}/resultado"
    assert cliente.get(marcado).status_code == 404


# --- El peso: en qué cola espera cada trabajo (spec de las dos colas, §4) ------


def test_comparar_es_siempre_ligero(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for ajuste in ("ligero_max_comparaciones", "ligero_max_celdas_xlsx"):
        monkeypatch.setattr(ajustes, ajuste, 0)
    monkeypatch.setattr(ajustes, "ligero_max_celdas_openpyxl", 0)
    pesos = capturar_pesos(monkeypatch)
    sesion = con_versiones(cliente, tmp_path)
    comparar(cliente, sesion)
    assert pesos[-1] == {"etiqueta": "comparación", "peso": "ligero", "cifra": None}


def test_el_informe_segun_sus_celdas(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion = con_versiones(cliente, tmp_path)
    tarea = comparar(cliente, sesion)
    url = f"/api/sesion/{sesion}/comparacion/{tarea}/informe"
    pesos = capturar_pesos(monkeypatch)
    generar_descarga(cliente, url)
    # Cambios × 7, la añadida × 5, la quitada × 4 y los detalles de las incidencias × 4
    # (el resumen no cuenta): la cifra exacta, para que la fórmula no se mueva sin verse.
    celdas = pesos[-1]["cifra"]
    assert celdas == 42
    assert pesos[-1]["peso"] == "ligero"

    monkeypatch.setattr(ajustes, "ligero_max_celdas_xlsx", celdas)
    generar_descarga(cliente, url)
    assert pesos[-1] == {"etiqueta": "descarga de comparar", "peso": "pesado", "cifra": celdas}


def test_la_copia_marcada_segun_las_celdas_del_libro(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Sólo la hoja leída: el libro entero (que suma cada celda con su XML) se prueba
    # aparte, en test_peso.py y en las pruebas de «otras hojas».
    monkeypatch.setattr(ajustes, "bytes_minimos_por_celda", 10**9)
    sesion = con_versiones(cliente, tmp_path)
    tarea = comparar(cliente, sesion)
    pesos = capturar_pesos(monkeypatch)
    url = f"/api/sesion/{sesion}/comparacion/{tarea}/marcado"

    def marcar() -> None:
        lanzado = cliente.post(url)
        assert lanzado.status_code == 202, lanzado.text
        progreso = esperar(
            cliente,
            f"/api/sesion/{sesion}/comparacion/marcado/{lanzado.json()['id_tarea']}/progreso",
        )
        assert progreso["estado"] == "completado", progreso

    marcar()
    # La versión nueva: 5 filas × 4 columnas.
    assert pesos[-1] == {"etiqueta": "marcado", "peso": "ligero", "cifra": 20}
    monkeypatch.setattr(ajustes, "ligero_max_celdas_openpyxl", 20)
    marcar()
    assert pesos[-1] == {"etiqueta": "marcado", "peso": "pesado", "cifra": 20}


def test_sin_cifras_la_copia_marcada_es_pesada(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Una versión nueva sin columnas descritas no se puede estimar: va a la pesada."""
    sesion = con_versiones(cliente, tmp_path)
    tarea = comparar(cliente, sesion)
    pesos = capturar_pesos(monkeypatch)
    nueva = gestor.obtener(sesion).archivo("b")
    columnas = nueva.columnas
    nueva.columnas = []
    try:
        lanzado = cliente.post(f"/api/sesion/{sesion}/comparacion/{tarea}/marcado")
    finally:
        nueva.columnas = columnas
    assert lanzado.status_code == 202, lanzado.text
    assert pesos[-1] == {"etiqueta": "marcado", "peso": "pesado", "cifra": None}


def test_la_copia_marcada_es_exclusiva_por_encima_del_umbral(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Sólo la hoja leída: el libro entero (que suma cada celda con su XML) se prueba
    # aparte, en test_peso.py y en las pruebas de «otras hojas».
    monkeypatch.setattr(ajustes, "bytes_minimos_por_celda", 10**9)
    sesion = con_versiones(cliente, tmp_path)
    tarea = comparar(cliente, sesion)
    marcas = capturar_exclusivas(monkeypatch)
    url = f"/api/sesion/{sesion}/comparacion/{tarea}/marcado"

    def marcar() -> None:
        lanzado = cliente.post(url)
        assert lanzado.status_code == 202, lanzado.text
        esperar(
            cliente,
            f"/api/sesion/{sesion}/comparacion/marcado/{lanzado.json()['id_tarea']}/progreso",
        )

    # La versión nueva: 5 filas × 4 columnas = 20 celdas; exclusiva si pasa del umbral.
    monkeypatch.setattr(ajustes, "celdas_exclusiva_openpyxl", 20)
    marcar()
    assert marcas[-1]["exclusiva"] is False
    monkeypatch.setattr(ajustes, "celdas_exclusiva_openpyxl", 19)
    marcar()
    assert marcas[-1] == {"etiqueta": "marcado", "exclusiva": True, "cifra": 20}


def test_copia_marcada_por_encima_del_tope_de_celdas(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """openpyxl guarda cada celda en memoria: por encima del tope se rechaza antes de
    apuntar y de encolar, y se remite al informe, que no copia el libro."""
    # Sólo la hoja leída: el libro entero (que suma cada celda con su XML) se prueba
    # aparte, en test_peso.py y en las pruebas de «otras hojas».
    monkeypatch.setattr(ajustes, "bytes_minimos_por_celda", 10**9)
    sesion = con_versiones(cliente, tmp_path)
    tarea = comparar(cliente, sesion)
    apuntes = capturar_apuntes(monkeypatch)
    antes = set(gestor.obtener(sesion).tareas)
    url = f"/api/sesion/{sesion}/comparacion/{tarea}/marcado"
    # La versión nueva: 5 filas × 4 columnas = 20 celdas.
    monkeypatch.setattr(ajustes, "max_celdas_formato", 19)
    respuesta = cliente.post(url)
    assert respuesta.status_code == 400, respuesta.text
    error = respuesta.json()["error"]
    assert error["codigo"] == "DEMASIADAS_CELDAS"
    assert "20 celdas" in error["mensaje"]
    assert "19" in error["mensaje"]
    assert "informe" in error["mensaje"]
    assert "TRABAJO_LANZADO" not in apuntes
    assert set(gestor.obtener(sesion).tareas) == antes

    # Justo en el tope, se lanza.
    monkeypatch.setattr(ajustes, "max_celdas_formato", 20)
    lanzado = cliente.post(url)
    assert lanzado.status_code == 202, lanzado.text
    assert "TRABAJO_LANZADO" in apuntes
    progreso = esperar(
        cliente, f"/api/sesion/{sesion}/comparacion/marcado/{lanzado.json()['id_tarea']}/progreso"
    )
    assert progreso["estado"] == "completado", progreso


def test_el_tope_de_la_copia_marcada_cuenta_las_otras_hojas_del_libro(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La copia marcada abre con openpyxl la versión nueva entera: una hoja grande
    detrás de la de datos (20 celdas) cuenta para el tope, antes de apuntar."""
    sesion = str(cliente.post("/api/sesion").json()["identificador"])
    subir(cliente, sesion, "a", escribir_csv(tmp_path / "original.csv", ORIGINAL))
    subir(cliente, sesion, "b", anadir_hoja_grande(crear_xlsx(tmp_path / "devuelto.xlsx", NUEVA)))
    tarea = comparar(cliente, sesion)
    apuntes = capturar_apuntes(monkeypatch)
    antes = set(gestor.obtener(sesion).tareas)
    monkeypatch.setattr(ajustes, "max_celdas_formato", 1_000)  # la otra: 4 000 celdas
    respuesta = cliente.post(f"/api/sesion/{sesion}/comparacion/{tarea}/marcado")
    assert respuesta.status_code == 400, respuesta.text
    error = respuesta.json()["error"]
    assert error["codigo"] == "DEMASIADAS_CELDAS"
    assert "otras hojas muy grandes" in error["mensaje"]
    assert "informe" in error["mensaje"]
    assert "TRABAJO_LANZADO" not in apuntes
    assert set(gestor.obtener(sesion).tareas) == antes

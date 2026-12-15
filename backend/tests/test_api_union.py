"""API de «Unir varios archivos», de extremo a extremo con ``TestClient``."""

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
from openpyxl.styles import Font, PatternFill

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
from tests.conftest import anadir_hoja_grande, escribir_csv

PARTE_1 = [["FOLIO", "NOMBRE", "ESTATUS"], ["1", "Ana", "Pendiente"], ["2", "Luis", "=SUMA(A1)"]]
PARTE_2 = [["folio", "Nombre", "Estatus", "OBS"], ["3", "Eva", "Listo", "nota"]]
PARTE_3 = [["ESTATUS", "FOLIO", "NOMBRE"], ["Pendiente", "4", "Sol"], ["Listo", "5", "Paz"]]


def crear_xlsx(ruta: Path, filas: list[list[str]], estilo: bool = False) -> Path:
    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.title = "Datos"
    for fila in filas:
        hoja.append(fila)
    if estilo:
        for celda in hoja[1]:
            celda.font = Font(bold=True, color="FFFFFF")
            celda.fill = PatternFill("solid", fgColor="1F4E79")
    libro.save(ruta)
    return ruta


@pytest.fixture
def cliente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    # Con monkeypatch: al terminar, la raíz vuelve a la de antes y no se queda
    # apuntando a la carpeta temporal de esta prueba, ya borrada.
    monkeypatch.setattr(gestor, "raiz", tmp_path / "sesiones")
    with TestClient(app) as instancia:
        yield instancia


@pytest.fixture
def partes(tmp_path: Path) -> list[Path]:
    # La primera, en Excel con estilo y sin la fila con «=SUMA»: openpyxl la
    # guardaría como fórmula de verdad. El escape se prueba con un CSV.
    return [
        crear_xlsx(tmp_path / "parte_1.xlsx", [PARTE_1[0], PARTE_1[1]], estilo=True),
        escribir_csv(tmp_path / "parte_2.csv", PARTE_2),
        crear_xlsx(tmp_path / "parte_3.xlsx", PARTE_3),
    ]


def subir(cliente: TestClient, sesion: str, ruta: Path) -> dict[str, Any]:
    with ruta.open("rb") as fichero:
        respuesta = cliente.post(
            f"/api/sesion/{sesion}/union/archivos", files={"archivo": (ruta.name, fichero)}
        )
    assert respuesta.status_code == 200, respuesta.text
    return dict(respuesta.json())


def con_partes(cliente: TestClient, rutas: list[Path]) -> tuple[str, list[str]]:
    sesion = str(cliente.post("/api/sesion").json()["identificador"])
    ranuras = [subir(cliente, sesion, ruta)["ranura"] for ruta in rutas]
    return sesion, ranuras


def esperar(cliente: TestClient, ruta: str) -> dict[str, Any]:
    for _ in range(400):
        datos = cliente.get(ruta).json()
        if datos["estado"] in ("completado", "error"):
            return dict(datos)
        time.sleep(0.05)
    raise AssertionError("no terminó a tiempo")


def unir(cliente: TestClient, sesion: str, **cuerpo: Any) -> str:
    respuesta = cliente.post(f"/api/sesion/{sesion}/union", json=cuerpo)
    assert respuesta.status_code == 202, respuesta.text
    tarea = str(respuesta.json()["id_tarea"])
    assert esperar(cliente, f"/api/sesion/{sesion}/union/{tarea}/progreso")["estado"] == (
        "completado"
    )
    return tarea


def descargar(cliente: TestClient, sesion: str, datos: dict[str, Any]) -> bytes:
    archivo = cliente.get(f"/api/sesion/{sesion}/descargas/{datos['id_descarga']}")
    assert archivo.status_code == 200
    return archivo.content


def test_subir_varios_orden_y_quitar(cliente: TestClient, partes: list[Path]) -> None:
    sesion, ranuras = con_partes(cliente, partes)
    assert all(r.startswith("un_") for r in ranuras)
    orden = [ranuras[2], ranuras[0], ranuras[1]]
    assert (
        cliente.post(f"/api/sesion/{sesion}/union/orden", json={"ranuras": orden}).status_code
        == 200
    )
    mala = cliente.post(f"/api/sesion/{sesion}/union/orden", json={"ranuras": orden[:2]})
    assert mala.status_code == 400
    assert cliente.delete(f"/api/sesion/{sesion}/union/archivos/{ranuras[1]}").status_code == 204
    plan = cliente.get(f"/api/sesion/{sesion}/union/plan").json()
    # Primero la parte 3 (ESTATUS, FOLIO, NOMBRE), después la 1.
    assert [c["nombre"] for c in plan["columnas"]] == ["ESTATUS", "FOLIO", "NOMBRE"]
    otra = cliente.delete(f"/api/sesion/{sesion}/union/archivos/un_noexiste")
    assert otra.status_code == 404


def test_aviso_de_repetido(cliente: TestClient, partes: list[Path]) -> None:
    sesion, _ = con_partes(cliente, partes[:1])
    repetido = subir(cliente, sesion, partes[0])
    assert any("idéntico" in aviso for aviso in repetido["avisos"])


def test_tope_de_archivos(
    cliente: TestClient, partes: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "max_aportaciones", 2)
    sesion, _ = con_partes(cliente, partes[:2])
    with partes[2].open("rb") as fichero:
        respuesta = cliente.post(
            f"/api/sesion/{sesion}/union/archivos", files={"archivo": ("p.xlsx", fichero)}
        )
    assert respuesta.status_code == 400


def test_plan(cliente: TestClient, partes: list[Path]) -> None:
    sesion, _ = con_partes(cliente, partes[:1])
    assert cliente.get(f"/api/sesion/{sesion}/union/plan").status_code == 400
    subir(cliente, sesion, partes[1])
    subir(cliente, sesion, partes[2])
    plan = cliente.get(f"/api/sesion/{sesion}/union/plan").json()
    assert [c["nombre"] for c in plan["columnas"]] == ["FOLIO", "NOMBRE", "ESTATUS", "OBS"]
    obs = plan["columnas"][3]
    assert obs["en_todos"] is False
    assert obs["faltan_en"] == ["parte_1.xlsx", "parte_3.xlsx"]
    assert plan["admite_formato"] is True


def test_recorrido_completo(cliente: TestClient, partes: list[Path]) -> None:
    sesion, _ = con_partes(cliente, partes)
    tarea = unir(cliente, sesion)
    resumen = cliente.get(f"/api/sesion/{sesion}/union/{tarea}/resumen").json()
    assert [(a["nombre"], a["filas"]) for a in resumen["archivos"]] == [
        ("parte_1.xlsx", 1),
        ("parte_2.csv", 1),
        ("parte_3.xlsx", 2),
    ]
    assert resumen["filas"] == 4
    assert resumen["columnas"] == 5
    assert resumen["faltan"] == [{"columna": "OBS", "faltan_en": ["parte_1.xlsx", "parte_3.xlsx"]}]
    previa = cliente.post(f"/api/sesion/{sesion}/union/{tarea}/vista_previa", json={}).json()
    assert previa["columnas"][0] == "ARCHIVO"
    assert previa["total"] == 4
    assert [fila[0] for fila in previa["filas"]] == [
        "parte_1.xlsx",
        "parte_2.csv",
        "parte_3.xlsx",
        "parte_3.xlsx",
    ]


def test_descarga_datos(cliente: TestClient, partes: list[Path], tmp_path: Path) -> None:
    con_formula = escribir_csv(tmp_path / "con_formula.csv", PARTE_1)
    sesion, _ = con_partes(cliente, [con_formula, partes[1]])
    tarea = unir(cliente, sesion)
    url = f"/api/sesion/{sesion}/union/{tarea}/salida"
    datos = generar_descarga(cliente, url, {"formato": "xlsx"})
    assert datos["nombre_archivo"] == "con_formula_unido.xlsx"
    assert datos["filas"] == 3
    hoja = load_workbook(io.BytesIO(descargar(cliente, sesion, datos))).active
    assert hoja is not None
    assert hoja.max_row == 4
    assert hoja["C3"].value == "'=SUMA(A1)"
    csv = generar_descarga(cliente, url, {"formato": "csv"})
    texto = descargar(cliente, sesion, csv).decode("utf-8-sig")
    assert texto.splitlines()[0] == "FOLIO,NOMBRE,ESTATUS,OBS,ARCHIVO"


def test_descarga_formato(cliente: TestClient, partes: list[Path]) -> None:
    sesion, _ = con_partes(cliente, partes)
    tarea = unir(cliente, sesion)
    lanzado = cliente.post(f"/api/sesion/{sesion}/union/{tarea}/formato")
    assert lanzado.status_code == 202, lanzado.text
    id_formato = lanzado.json()["id_tarea"]
    progreso = esperar(cliente, f"/api/sesion/{sesion}/union/formato/{id_formato}/progreso")
    assert progreso["estado"] == "completado", progreso
    datos = cliente.get(f"/api/sesion/{sesion}/union/formato/{id_formato}/resultado").json()
    assert datos["nombre_archivo"] == "parte_1_unido_formato.xlsx"
    hoja = load_workbook(io.BytesIO(descargar(cliente, sesion, datos)))["Datos"]
    assert hoja["A1"].font.b is True
    assert [hoja.cell(row=1, column=c).value for c in range(1, 6)] == [
        "FOLIO",
        "NOMBRE",
        "ESTATUS",
        "OBS",
        "ARCHIVO",
    ]
    assert hoja.max_row == 5
    otra = cliente.get(f"/api/sesion/{sesion}/union/formato/{id_formato}/resultado")
    assert otra.status_code == 404


def test_formato_rechaza_csv_primero(cliente: TestClient, partes: list[Path]) -> None:
    sesion, ranuras = con_partes(cliente, partes)
    cliente.post(
        f"/api/sesion/{sesion}/union/orden",
        json={"ranuras": [ranuras[1], ranuras[0], ranuras[2]]},
    )
    tarea = unir(cliente, sesion)
    resumen = cliente.get(f"/api/sesion/{sesion}/union/{tarea}/resumen").json()
    assert resumen["admite_formato"] is False
    respuesta = cliente.post(f"/api/sesion/{sesion}/union/{tarea}/formato")
    assert respuesta.status_code == 400
    assert "ponga primero un libro de Excel" in respuesta.json()["error"]["mensaje"]


def test_resultado_caducado(cliente: TestClient, partes: list[Path]) -> None:
    sesion, ranuras = con_partes(cliente, partes)
    tarea = unir(cliente, sesion)
    cliente.post(
        f"/api/sesion/{sesion}/union/orden",
        json={"ranuras": [ranuras[2], ranuras[0], ranuras[1]]},
    )
    respuesta = cliente.get(f"/api/sesion/{sesion}/union/{tarea}/resumen")
    assert respuesta.status_code == 409
    assert "vuelva a unir" in respuesta.json()["error"]["mensaje"].lower()


def test_ids_de_otra_tarea(cliente: TestClient, partes: list[Path]) -> None:
    sesion, _ = con_partes(cliente, partes)
    tarea = unir(cliente, sesion)
    id_formato = cliente.post(f"/api/sesion/{sesion}/union/{tarea}/formato").json()["id_tarea"]
    esperar(cliente, f"/api/sesion/{sesion}/union/formato/{id_formato}/progreso")
    assert cliente.get(f"/api/sesion/{sesion}/union/{id_formato}/resumen").status_code == 404
    resultado = cliente.get(f"/api/sesion/{sesion}/union/formato/{tarea}/resultado")
    assert resultado.status_code == 404


def test_registros_sin_datos(
    cliente: TestClient, partes: list[Path], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    sesion, _ = con_partes(cliente, partes)
    tarea = unir(cliente, sesion)
    cliente.post(f"/api/sesion/{sesion}/union/{tarea}/vista_previa", json={})
    generar_descarga(cliente, f"/api/sesion/{sesion}/union/{tarea}/salida", {"formato": "xlsx"})
    for prohibido in ("FOLIO", "NOMBRE", "Ana", "parte_1", "OBS"):
        assert prohibido not in caplog.text


def test_formato_con_tope(
    cliente: TestClient, partes: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """La copia con formato guarda cada celda en memoria (openpyxl): por encima
    del tope se pide descargar sólo los datos, en vez de agotar el servidor."""
    sesion, _ = con_partes(cliente, partes)
    tarea = unir(cliente, sesion)
    monkeypatch.setattr(ajustes, "max_celdas_formato", 10)
    respuesta = cliente.post(f"/api/sesion/{sesion}/union/{tarea}/formato")
    assert respuesta.status_code == 400
    assert "sólo con los datos" in respuesta.json()["error"]["mensaje"]
    monkeypatch.setattr(ajustes, "max_celdas_formato", 10_000_000)
    monkeypatch.setattr(ajustes, "max_filas_excel", 2)
    respuesta = cliente.post(f"/api/sesion/{sesion}/union/{tarea}/formato")
    assert respuesta.json()["error"]["codigo"] == "DEMASIADAS_FILAS"


def test_unir_usa_los_archivos_del_momento_de_lanzar(
    cliente: TestClient, partes: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si se quita un archivo mientras la unión espera en cola, la tarea se
    detiene con un mensaje claro, no con un error genérico al leerlo."""
    from servicios.tareas import registro_tareas

    capturado: dict[str, Any] = {}
    original = registro_tareas.lanzar

    def capturar(
        almacen: Any,
        funcion: Any,
        etiqueta: str = "tarea",
        al_terminar: Any = None,
        **opciones: Any,
    ) -> Any:
        capturado["trabajo"] = funcion
        return original(almacen, lambda informar: None, etiqueta, al_terminar, **opciones)

    sesion, ranuras = con_partes(cliente, partes)
    monkeypatch.setattr(registro_tareas, "lanzar", capturar)
    cliente.post(f"/api/sesion/{sesion}/union", json={})
    cliente.delete(f"/api/sesion/{sesion}/union/archivos/{ranuras[2]}")
    from errores import ResultadoCaducado

    with pytest.raises(ResultadoCaducado, match="vuelva a unir"):
        capturado["trabajo"](lambda *_: None)


def test_la_salida_se_detiene_si_los_archivos_cambiaron_en_cola(
    cliente: TestClient, partes: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Como la unión: si se quita un archivo mientras la descarga espera en cola."""
    from errores import ResultadoCaducado

    sesion, ranuras = con_partes(cliente, partes)
    tarea = unir(cliente, sesion)
    capturado = capturar_en_cola(monkeypatch)
    lanzar_descarga(cliente, f"/api/sesion/{sesion}/union/{tarea}/salida", {"formato": "csv"})
    cliente.delete(f"/api/sesion/{sesion}/union/archivos/{ranuras[2]}")
    with pytest.raises(ResultadoCaducado, match="vuelva a unir"):
        capturado["trabajo"](lambda *_: None)


# --- El peso: en qué cola espera cada trabajo (spec de las dos colas, §4) ------


def test_unir_los_datos_es_siempre_ligero(
    cliente: TestClient, partes: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "ligero_max_celdas_xlsx", 0)
    monkeypatch.setattr(ajustes, "ligero_max_celdas_openpyxl", 0)
    pesos = capturar_pesos(monkeypatch)
    sesion, _ = con_partes(cliente, partes)
    unir(cliente, sesion)
    assert pesos[-1] == {"etiqueta": "unión", "peso": "ligero", "cifra": None}


def test_la_descarga_de_datos_csv_ligera_y_xlsx_segun_sus_celdas(
    cliente: TestClient, partes: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion, _ = con_partes(cliente, partes)
    tarea = unir(cliente, sesion)
    url = f"/api/sesion/{sesion}/union/{tarea}/salida"
    pesos = capturar_pesos(monkeypatch)
    generar_descarga(cliente, url, {"formato": "xlsx"})
    # 4 filas × FOLIO, NOMBRE, ESTATUS, OBS y ARCHIVO.
    assert pesos[-1] == {"etiqueta": "descarga de unir", "peso": "ligero", "cifra": 20}
    monkeypatch.setattr(ajustes, "ligero_max_celdas_xlsx", 20)
    generar_descarga(cliente, url, {"formato": "xlsx"})
    assert pesos[-1]["peso"] == "pesado"
    generar_descarga(cliente, url, {"formato": "csv"})
    assert pesos[-1]["peso"] == "ligero"


def test_con_formato_segun_las_celdas_del_libro(
    cliente: TestClient, partes: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Sólo la hoja leída: el libro entero (que suma cada celda con su XML) se prueba
    # aparte, en test_peso.py y en las pruebas de «otras hojas».
    monkeypatch.setattr(ajustes, "bytes_minimos_por_celda", 10**9)
    sesion, _ = con_partes(cliente, partes)
    tarea = unir(cliente, sesion)
    pesos = capturar_pesos(monkeypatch)

    def con_formato() -> None:
        lanzado = cliente.post(f"/api/sesion/{sesion}/union/{tarea}/formato")
        assert lanzado.status_code == 202, lanzado.text
        progreso = esperar(
            cliente, f"/api/sesion/{sesion}/union/formato/{lanzado.json()['id_tarea']}/progreso"
        )
        assert progreso["estado"] == "completado", progreso

    con_formato()
    assert pesos[-1] == {"etiqueta": "unión con formato", "peso": "ligero", "cifra": 20}
    monkeypatch.setattr(ajustes, "ligero_max_celdas_openpyxl", 20)
    con_formato()
    assert pesos[-1] == {"etiqueta": "unión con formato", "peso": "pesado", "cifra": 20}


def test_unir_con_formato_es_exclusiva_por_encima_del_umbral(
    cliente: TestClient, partes: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Sólo la hoja leída: el libro entero (que suma cada celda con su XML) se prueba
    # aparte, en test_peso.py y en las pruebas de «otras hojas».
    monkeypatch.setattr(ajustes, "bytes_minimos_por_celda", 10**9)
    sesion, _ = con_partes(cliente, partes)
    tarea = unir(cliente, sesion)
    marcas = capturar_exclusivas(monkeypatch)

    def con_formato() -> None:
        lanzado = cliente.post(f"/api/sesion/{sesion}/union/{tarea}/formato")
        assert lanzado.status_code == 202, lanzado.text
        esperar(
            cliente, f"/api/sesion/{sesion}/union/formato/{lanzado.json()['id_tarea']}/progreso"
        )

    monkeypatch.setattr(ajustes, "celdas_exclusiva_openpyxl", 20)
    con_formato()
    assert marcas[-1]["exclusiva"] is False
    monkeypatch.setattr(ajustes, "celdas_exclusiva_openpyxl", 19)
    con_formato()
    assert marcas[-1] == {"etiqueta": "unión con formato", "exclusiva": True, "cifra": 20}


def test_el_tope_con_formato_cuenta_las_otras_hojas_del_primero(
    cliente: TestClient, partes: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """La copia con formato abre el primer libro entero con openpyxl: una hoja grande
    detrás de la de datos cuenta para el tope (el unido son 20 celdas), antes de
    apuntar y de encolar."""
    anadir_hoja_grande(partes[0])
    sesion, _ = con_partes(cliente, partes)
    tarea = unir(cliente, sesion)
    apuntes = capturar_apuntes(monkeypatch)
    antes = set(gestor.obtener(sesion).tareas)
    monkeypatch.setattr(ajustes, "max_celdas_formato", 1_000)  # la otra: 4 000 celdas
    respuesta = cliente.post(f"/api/sesion/{sesion}/union/{tarea}/formato")
    assert respuesta.status_code == 400, respuesta.text
    error = respuesta.json()["error"]
    assert error["codigo"] == "DEMASIADAS_CELDAS"
    assert "otras hojas muy grandes" in error["mensaje"]
    assert "sólo con los datos" in error["mensaje"]
    assert "TRABAJO_LANZADO" not in apuntes
    assert set(gestor.obtener(sesion).tareas) == antes


# --- Subidas que fallan no dejan nada --------------------------------------------


def _danado(tmp_path: Path, como: str) -> Path:
    if como == "corrupto":
        ruta = tmp_path / "roto.xlsx"
        ruta.write_bytes(b"PK\x03\x04" + b"basura sin estructura" * 10)
    else:  # un CSV con extensión de Excel
        ruta = tmp_path / "disfrazado.xlsx"
        ruta.write_bytes(b"FOLIO,NOMBRE\n1,Ana\n")
    return ruta


def _contenido(sesion: str) -> tuple[set[str], set[str], list[str]]:
    trabajo = gestor.obtener(sesion)
    return (
        {ruta.name for ruta in trabajo.directorio.iterdir()},
        set(trabajo.archivos),
        list(trabajo.union.archivos),
    )


@pytest.mark.parametrize("como", ["corrupto", "extension"])
def test_un_archivo_danado_no_deja_nada_en_la_sesion(
    cliente: TestClient, partes: list[Path], tmp_path: Path, como: str
) -> None:
    """Antes quedaban su original y a veces su Parquet en la carpeta de la sesión, sin
    contar para el tope: repetirlo llenaba el disco común."""
    sesion, _ = con_partes(cliente, partes[:1])
    antes = _contenido(sesion)
    ruta = _danado(tmp_path, como)
    with ruta.open("rb") as fichero:
        respuesta = cliente.post(
            f"/api/sesion/{sesion}/union/archivos", files={"archivo": (ruta.name, fichero)}
        )
    assert respuesta.status_code in (400, 415), respuesta.text
    assert _contenido(sesion) == antes


def test_sin_apunte_no_deja_nada_en_la_sesion(
    cliente: TestClient, partes: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sin su apunte (base ocupada), 503: ni en la lista, ni descrito, ni en el disco."""
    from errores import ServidorOcupado
    from rutas.dependencias import Apuntador

    sesion, _ = con_partes(cliente, partes[:1])
    antes = _contenido(sesion)

    def ocupada(*_: Any, **__: Any) -> None:
        raise ServidorOcupado("El servidor está ocupado; vuelva a intentarlo en unos segundos.")

    monkeypatch.setattr(Apuntador, "apuntar", ocupada)
    with partes[1].open("rb") as fichero:
        respuesta = cliente.post(
            f"/api/sesion/{sesion}/union/archivos", files={"archivo": (partes[1].name, fichero)}
        )
    assert respuesta.status_code == 503
    assert _contenido(sesion) == antes


def test_el_tope_se_vuelve_a_mirar_antes_de_anadir(
    cliente: TestClient, partes: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Varias subidas en paralelo pasaban todas la comprobación del principio y la lista
    acababa con más de ``max_aportaciones``. Se simula que otra subida termina mientras
    ésta calcula su huella: la lista se llena y ésta ya no entra, sin dejar nada."""
    import rutas.union as rutas_union

    monkeypatch.setattr(ajustes, "max_aportaciones", 2)
    sesion, ranuras = con_partes(cliente, partes[:1])
    antes = _contenido(sesion)
    trabajo = gestor.obtener(sesion)
    original = rutas_union._huella_contenido

    def con_otra_a_la_vez(ruta: Path) -> str:
        trabajo.union.archivos.append(ranuras[0])  # «otra» subida que acaba de entrar
        return original(ruta)

    monkeypatch.setattr(rutas_union, "_huella_contenido", con_otra_a_la_vez)
    with partes[1].open("rb") as fichero:
        respuesta = cliente.post(
            f"/api/sesion/{sesion}/union/archivos", files={"archivo": (partes[1].name, fichero)}
        )
    assert respuesta.status_code == 400
    assert "No se pueden unir más de 2" in respuesta.json()["error"]["mensaje"]
    trabajo.union.archivos.pop()
    assert _contenido(sesion) == antes
    assert len(trabajo.union.archivos) == 1

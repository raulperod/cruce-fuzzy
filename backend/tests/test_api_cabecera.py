"""La fila de los nombres de las columnas, por la API.

Lo que se comprueba en cada trabajo es lo mismo: la misma tabla con y sin un título encima
da los mismos resultados, y cada número de fila es el que se ve en Excel.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from main import app
from servicios.sesiones import gestor
from tests.conftest import con_titulo, crear_xlsx
from tests.test_api_duplicados import crear_sesion, subir

TABLA: list[list[Any]] = [
    ["CLAVE", "NOMBRE", "CIUDAD"],
    ["A1", "SECRETO ANA", "Norte"],
    ["A2", "Luis Gil", "Sur"],
    ["A3", "Luis Gil", "Norte"],
]


@pytest.fixture
def cliente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(gestor, "raiz", tmp_path / "sesiones")
    with TestClient(app) as instancia:
        yield instancia


@pytest.fixture
def sesion(cliente: TestClient) -> str:
    return crear_sesion(cliente)


def test_se_elige_otra_fila_y_se_vuelve(
    cliente: TestClient, sesion: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    libro = crear_xlsx(tmp_path / "a.xlsx", {"Otra": [["x"], [1]], "Datos": con_titulo(TABLA)})
    subir(cliente, sesion, libro)
    url = f"/api/sesion/{sesion}/archivos/a"
    assert cliente.get(url).json()["fila_cabecera"] == 1
    info = cliente.post(f"{url}/hoja", json={"hoja": "Datos"}).json()
    assert (info["fila_cabecera"], info["filas"]) == (4, 3)
    assert "fila 4" in info["avisos"][0]
    primeras = cliente.get(f"{url}/primeras-filas").json()
    assert primeras["fila_cabecera"] == 4
    assert primeras["filas"][0] == ["PADRÓN 2026", None, None]
    assert primeras["filas"][3] == TABLA[0]
    # Sólo la fila: la hoja se queda.
    info = cliente.post(f"{url}/hoja", json={"fila_cabecera": 5}).json()
    assert (info["hoja_activa"], info["fila_cabecera"], info["filas"]) == ("Datos", 5, 2)
    assert info["avisos"] == []
    # Una imposible no cambia nada.
    respuesta = cliente.post(f"{url}/hoja", json={"fila_cabecera": 2})
    assert respuesta.status_code == 400
    assert "vacía" in respuesta.json()["error"]["mensaje"]
    assert cliente.get(url).json() == info
    assert "SECRETO" not in caplog.text


@pytest.mark.parametrize("cuerpo", [{}, {"fila_cabecera": 0}, {"fila_cabecera": 31}])
def test_peticiones_que_no_valen(
    cliente: TestClient, sesion: str, tmp_path: Path, cuerpo: dict[str, int]
) -> None:
    subir(cliente, sesion, crear_xlsx(tmp_path / "a.xlsx", {"Datos": TABLA}))
    respuesta = cliente.post(f"/api/sesion/{sesion}/archivos/a/hoja", json=cuerpo)
    assert respuesta.status_code == 422


def test_las_primeras_filas_van_recortadas(
    cliente: TestClient, sesion: str, tmp_path: Path
) -> None:
    filas = [[f"C{n}" for n in range(15)], *[["x" * 100, *["y"] * 14]] * 40]
    subir(cliente, sesion, crear_xlsx(tmp_path / "a.xlsx", {"Datos": filas}))
    primeras = cliente.get(f"/api/sesion/{sesion}/archivos/a/primeras-filas").json()
    assert (len(primeras["filas"]), len(primeras["filas"][0])) == (30, 12)
    assert primeras["columnas_fuera"] == 3
    assert len(primeras["filas"][1][0]) == 60


def test_en_unir_y_en_consolidar(cliente: TestClient, sesion: str, tmp_path: Path) -> None:
    libro = crear_xlsx(tmp_path / "a.xlsx", {"Datos": con_titulo(TABLA)})
    for destino in ("union/archivos", "consolidacion/base"):
        url = f"/api/sesion/{sesion}/{destino}"
        with libro.open("rb") as archivo:
            info = cliente.post(url, files={"archivo": ("a.xlsx", archivo)}).json()
        assert info["fila_cabecera"] == 4
        if destino.startswith("union"):
            url += f"/{info['ranura']}"
        assert cliente.get(f"{url}/primeras-filas").json()["filas"][3] == TABLA[0]
        info = cliente.post(f"{url}/hoja", json={"fila_cabecera": 5}).json()
        assert (info["fila_cabecera"], info["filas"]) == (5, 2)


def test_lo_calculado_antes_de_cambiar_la_fila_caduca(
    cliente: TestClient, sesion: str, tmp_path: Path
) -> None:
    from tests.test_api_revision_archivo import lanzar

    subir(cliente, sesion, crear_xlsx(tmp_path / "a.xlsx", {"Datos": TABLA}))
    columnas = [{"nombre": "CLAVE", "revision": "curp"}]
    url = lanzar(cliente, f"/api/sesion/{sesion}/revision", {"columnas": columnas})
    cliente.post(f"/api/sesion/{sesion}/archivos/a/hoja", json={"fila_cabecera": 2})
    assert cliente.get(f"{url}/resumen").status_code == 409


def test_al_releer_nadie_ve_los_datos_a_medias(
    cliente: TestClient, sesion: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Se escribía encima: quien leía en ese instante, o tras una falla del disco, se
    encontraba un archivo cortado."""
    subir(cliente, sesion, crear_xlsx(tmp_path / "a.xlsx", {"Datos": TABLA}))
    datos = gestor.obtener(sesion).ruta_parquet("a")
    antes = datos.read_bytes()

    def a_medias(marco: Any, ruta: Path) -> None:
        ruta.write_bytes(b"PAR1")
        assert datos.read_bytes() == antes
        raise OSError("sin espacio")

    monkeypatch.setattr("rutas.archivos.guardar_parquet", a_medias)
    respuesta = cliente.post(f"/api/sesion/{sesion}/archivos/a/hoja", json={"fila_cabecera": 2})
    assert respuesta.status_code == 500, respuesta.text
    assert respuesta.json()["error"]["codigo"] == "ARCHIVO_NO_GUARDADO"
    assert datos.read_bytes() == antes
    assert not list(datos.parent.glob("*.nuevo"))
    assert cliente.get(f"/api/sesion/{sesion}/archivos/a").json()["filas"] == 3

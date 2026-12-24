"""Utilidades compartidas por las pruebas."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import xlsxwriter
from fastapi.testclient import TestClient

from config import ajustes
from main import app
from servicios import acceso
from servicios.sesiones import gestor


@pytest.fixture(autouse=True)
def _raiz_propia(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Ninguna prueba usa la carpeta temporal real: arrancar la aplicación la vacía, y con
    ella las sesiones de otra que esté abierta en la misma máquina."""
    monkeypatch.setattr(gestor, "raiz", tmp_path / "sesiones")


def escribir_csv(
    ruta: Path,
    filas: list[list[str]],
    delimitador: str = ",",
    codificacion: str = "utf-8",
    bom: bytes = b"",
) -> Path:
    """Escribe un CSV con el delimitador y la codificación indicados."""
    memoria = io.StringIO()
    escritor = csv.writer(memoria, delimiter=delimitador, lineterminator="\n")
    escritor.writerows(filas)
    ruta.write_bytes(bom + memoria.getvalue().encode(codificacion))
    return ruta


def crear_xlsx(ruta: Path, hojas: dict[str, list[list[Any]]]) -> Path:
    """Crea un libro de Excel con las hojas indicadas."""
    libro = xlsxwriter.Workbook(str(ruta), {"strings_to_formulas": False})
    for nombre, filas in hojas.items():
        hoja = libro.add_worksheet(nombre)
        for numero, fila in enumerate(filas):
            hoja.write_row(numero, 0, fila)
    libro.close()
    return ruta


def anadir_hoja_grande(ruta: Path, filas: int = 200, columnas: int = 20) -> Path:
    """Añade al final del libro una hoja «Grande» de números (la lectura toma la primera).

    Para probar que el tope de las copias con openpyxl cuenta el libro entero:
    openpyxl carga todas las hojas, no sólo la que se leyó.
    """
    from openpyxl import load_workbook

    libro = load_workbook(ruta)
    grande = libro.create_sheet("Grande")
    for fila in range(filas):
        grande.append([(fila + columna) % 10 for columna in range(columnas)])
    libro.save(ruta)
    libro.close()
    return ruta


def con_titulo(filas: list[list[Any]], arriba: int = 3) -> list[list[Any]]:
    """La misma tabla con ``arriba`` filas encima: un título en una celda y vacías."""
    return [["PADRÓN 2026"], *[[] for _ in range(arriba - 1)], *filas] if arriba else filas


@pytest.fixture
def carpeta(tmp_path: Path) -> Path:
    return tmp_path


# --- Control de acceso activado (lo usan test_api_acceso y test_api_usuarios) ---

COOKIE = "cruce_entrada"
CLAVE_ANA = "clave-de-ana-1"
CLAVE_BETO = "clave-de-beto-1"
CLAVE_NUEVA = "otra-clave-de-ana-2"
ORIGEN_PROPIO = "http://testserver"


def _preparar_control(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(ajustes, "autenticacion_activada", True)
    monkeypatch.setattr(ajustes, "cookie_segura", False)
    monkeypatch.setattr(ajustes, "directorio_datos", tmp_path / "datos")
    monkeypatch.setattr(ajustes, "scrypt_n", 2**4)
    monkeypatch.setattr(gestor, "raiz", tmp_path / "sesiones")
    acceso.cerrar_almacenes()


@pytest.fixture
def sin_usuarios(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    """El control activado y una base vacía, sin administrador."""
    _preparar_control(monkeypatch, tmp_path)
    with TestClient(app) as cliente:
        yield cliente
    acceso.cerrar_almacenes()


@pytest.fixture
def cliente(sin_usuarios: TestClient) -> TestClient:
    """Control activado con un administrador («admin») y dos personas («ana» y «beto»)."""
    usuarios, _ = acceso.almacenes()
    usuarios.crear("admin", "Quien administra", "administrador", "clave-de-admin-1", False)
    usuarios.crear("ana", "Ana López", "usuario", CLAVE_ANA, False)
    usuarios.crear("beto", "Beto Ruiz", "usuario", CLAVE_BETO, False)
    return sin_usuarios


@pytest.fixture
def otro_cliente(cliente: TestClient) -> TestClient:
    """Otro navegador: otra caja de cookies sobre la misma aplicación."""
    return TestClient(app)


def entrar(cliente: TestClient, usuario: str = "ana", contrasena: str = CLAVE_ANA) -> Any:
    respuesta = cliente.post(
        "/api/acceso/entrar", json={"usuario": usuario, "contrasena": contrasena}
    )
    assert respuesta.status_code == 200, respuesta.text
    return respuesta

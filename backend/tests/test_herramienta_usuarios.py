"""Pruebas del comando de administración de usuarios (crear el primer administrador)."""

from __future__ import annotations

import builtins
import contextlib
import getpass
import os
import sqlite3
import subprocess
import sys
import threading
import warnings
from pathlib import Path

import pytest

from config import ajustes
from errores import ErrorAplicacion
from herramientas import usuarios as herramienta
from servicios.base_datos import abrir_base
from servicios.entradas import AlmacenEntradas
from servicios.usuarios import AlmacenUsuarios

CONTRASENA = "contrasena-larga-1"


@pytest.fixture
def ruta_base(tmp_path: Path) -> Path:
    return tmp_path / "datos" / "usuarios.sqlite3"


def _almacen(ruta: Path) -> tuple[AlmacenUsuarios, sqlite3.Connection]:
    conexion = abrir_base(ruta)
    return AlmacenUsuarios(conexion, threading.Lock()), conexion


def test_crear_administrador_entra_y_no_debe_cambiar(ruta_base: Path) -> None:
    herramienta.crear_administrador("Admin", "Ana Pérez", CONTRASENA, ruta_base)
    almacen, conexion = _almacen(ruta_base)
    try:
        entrado = almacen.comprobar("admin", CONTRASENA)
        assert entrado.papel == "administrador"
        assert entrado.activo
        assert not entrado.debe_cambiar
        assert entrado.nombre == "Ana Pérez"
    finally:
        conexion.close()


def test_main_repetir_usuario_sale_con_error_en_espanol(
    ruta_base: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ajustes, "directorio_datos", ruta_base.parent)
    monkeypatch.setattr(getpass, "getpass", lambda _mensaje="": CONTRASENA)
    argumentos = ["crear-administrador", "--usuario", "admin", "--nombre", "Ana"]
    assert herramienta.main(argumentos) == 0
    capsys.readouterr()
    assert herramienta.main(argumentos) != 0
    salida = capsys.readouterr()
    assert "Ya existe un usuario" in salida.err
    assert CONTRASENA not in salida.out + salida.err


def test_poner_contrasena_desbloquea_y_cambia(ruta_base: Path) -> None:
    herramienta.crear_administrador("admin", "Ana", CONTRASENA, ruta_base)
    almacen, conexion = _almacen(ruta_base)
    try:
        for _ in range(ajustes.intentos_antes_de_bloquear + 1):
            with contextlib.suppress(ErrorAplicacion):
                almacen.comprobar("admin", "mal-mal-mal-mal")
        bloqueado = almacen.obtener("admin")
        assert bloqueado is not None and bloqueado.bloqueado_hasta is not None
    finally:
        conexion.close()
    herramienta.poner_contrasena("admin", "otra-contrasena-2", ruta_base)
    almacen, conexion = _almacen(ruta_base)
    try:
        entrado = almacen.comprobar("admin", "otra-contrasena-2")
        assert not entrado.debe_cambiar
    finally:
        conexion.close()


def test_poner_contrasena_desbloquea_en_todos_los_equipos(ruta_base: Path) -> None:
    """Bloqueada desde dos equipos de la red (no desde la consola): la consola la libera
    en los dos."""
    herramienta.crear_administrador("admin", "Ana", CONTRASENA, ruta_base)
    equipos = ["192.168.1.31", "192.168.1.32"]
    almacen, conexion = _almacen(ruta_base)
    try:
        for equipo in equipos:
            for _ in range(ajustes.intentos_antes_de_bloquear):
                with contextlib.suppress(ErrorAplicacion):
                    almacen.comprobar("admin", "mal-mal-mal-mal", equipo)
        bloqueado = almacen.obtener("admin")
        assert bloqueado is not None and bloqueado.bloqueado_hasta is not None
    finally:
        conexion.close()
    herramienta.poner_contrasena("admin", "otra-contrasena-2", ruta_base)
    almacen, conexion = _almacen(ruta_base)
    try:
        for equipo in equipos:
            assert almacen.comprobar("admin", "otra-contrasena-2", equipo).usuario == "admin"
    finally:
        conexion.close()


def test_poner_contrasena_cierra_las_entradas_abiertas(
    ruta_base: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Si la cuenta estaba comprometida, «Listo» tiene que querer decir que el intruso salió."""
    herramienta.crear_administrador("admin", "Ana", CONTRASENA, ruta_base)
    conexion = abrir_base(ruta_base)
    try:
        abierta = AlmacenEntradas(conexion, threading.Lock()).abrir("admin")
    finally:
        conexion.close()
    monkeypatch.setattr(ajustes, "directorio_datos", ruta_base.parent)
    monkeypatch.setattr(getpass, "getpass", lambda _mensaje="": "recuperada-contrasena-4")
    assert herramienta.main(["poner-contrasena", "admin"]) == 0
    salida = capsys.readouterr().out
    conexion = abrir_base(ruta_base)
    try:
        assert AlmacenEntradas(conexion, threading.Lock()).validar(abierta) is None
    finally:
        conexion.close()
    assert "Se cerró 1 entrada abierta" in salida


def test_poner_contrasena_de_usuario_inexistente_falla(
    ruta_base: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ajustes, "directorio_datos", ruta_base.parent)
    monkeypatch.setattr(getpass, "getpass", lambda _mensaje="": CONTRASENA)
    assert herramienta.main(["poner-contrasena", "nadie"]) != 0
    assert "No existe ese usuario" in capsys.readouterr().err


def test_poner_contrasena_no_reactiva_una_cuenta_desactivada(
    ruta_base: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    herramienta.crear_administrador("admin", "Ana", CONTRASENA, ruta_base)
    herramienta.crear_administrador("otro", "Beto", CONTRASENA, ruta_base)
    almacen, conexion = _almacen(ruta_base)
    try:
        almacen.modificar("otro", activo=False)
    finally:
        conexion.close()
    monkeypatch.setattr(ajustes, "directorio_datos", ruta_base.parent)
    monkeypatch.setattr(getpass, "getpass", lambda _mensaje="": "nueva-contrasena-3")
    assert herramienta.main(["poner-contrasena", "otro"]) == 0
    assert "desactivada" in capsys.readouterr().out
    almacen, conexion = _almacen(ruta_base)
    try:
        otro = almacen.obtener("otro")
        assert otro is not None and not otro.activo
    finally:
        conexion.close()


def test_main_pide_dos_veces_y_rechaza_si_no_coinciden(
    ruta_base: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ajustes, "directorio_datos", ruta_base.parent)
    respuestas = iter([CONTRASENA, "otra-distinta-99"])
    pedidas: list[str] = []

    def falso(mensaje: str = "") -> str:
        pedidas.append(mensaje)
        return next(respuestas)

    monkeypatch.setattr(getpass, "getpass", falso)
    codigo = herramienta.main(["crear-administrador", "--usuario", "admin", "--nombre", "Ana"])
    assert codigo != 0
    assert len(pedidas) == 2
    assert "no coinciden" in capsys.readouterr().err
    assert not ruta_base.exists() or _sin_usuarios(ruta_base)


def test_contrasena_corta_da_mensaje_claro(
    ruta_base: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ajustes, "directorio_datos", ruta_base.parent)
    monkeypatch.setattr(getpass, "getpass", lambda _mensaje="": "corta")
    assert herramienta.main(["crear-administrador", "--usuario", "admin", "--nombre", "Ana"]) != 0
    assert "al menos" in capsys.readouterr().err


def test_base_inaccesible_da_mensaje_sin_traza(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Un archivo donde debería estar la carpeta de datos: ni se crea ni se abre.
    ocupado = tmp_path / "no-es-carpeta"
    ocupado.write_text("x", encoding="utf-8")
    monkeypatch.setattr(ajustes, "directorio_datos", ocupado)
    monkeypatch.setattr(getpass, "getpass", lambda _mensaje="": CONTRASENA)
    assert herramienta.main(["crear-administrador", "--usuario", "admin"]) != 0
    error = capsys.readouterr().err
    assert "No se pudo abrir la base de usuarios" in error
    assert "Traceback" not in error


def test_base_ocupada_da_mensaje_sin_traza(
    ruta_base: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def ocupada(_ruta: Path) -> sqlite3.Connection:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(ajustes, "directorio_datos", ruta_base.parent)
    monkeypatch.setattr(getpass, "getpass", lambda _mensaje="": CONTRASENA)
    monkeypatch.setattr(herramienta, "abrir_base", ocupada)
    assert herramienta.main(["crear-administrador", "--usuario", "admin"]) != 0
    error = capsys.readouterr().err
    assert "No se pudo abrir la base de usuarios" in error
    assert "locked" not in error


def test_entrada_cerrada_cancela_sin_traza(
    ruta_base: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def cerrada(_mensaje: str = "") -> str:
        raise EOFError

    monkeypatch.setattr(ajustes, "directorio_datos", ruta_base.parent)
    monkeypatch.setattr(builtins, "input", cerrada)
    assert herramienta.main(["crear-administrador"]) != 0
    assert "Cancelado" in capsys.readouterr().err


def test_contrasena_con_eco_visible_se_rechaza(
    ruta_base: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def con_eco(_mensaje: str = "") -> str:
        warnings.warn("Can not control echo on the terminal.", getpass.GetPassWarning, 2)
        return CONTRASENA

    monkeypatch.setattr(ajustes, "directorio_datos", ruta_base.parent)
    monkeypatch.setattr(getpass, "getpass", con_eco)
    assert herramienta.main(["crear-administrador", "--usuario", "admin"]) != 0
    assert "sin mostrarla" in capsys.readouterr().err
    assert not ruta_base.exists() or _sin_usuarios(ruta_base)


def test_poner_contrasena_de_inexistente_no_la_pide(
    ruta_base: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    herramienta.crear_administrador("admin", "Ana", CONTRASENA, ruta_base)
    pedidas: list[str] = []

    def falso(mensaje: str = "") -> str:
        pedidas.append(mensaje)
        return CONTRASENA

    monkeypatch.setattr(ajustes, "directorio_datos", ruta_base.parent)
    monkeypatch.setattr(getpass, "getpass", falso)
    assert herramienta.main(["poner-contrasena", "nadie"]) != 0
    assert pedidas == []
    assert "No existe ese usuario" in capsys.readouterr().err


def _ejecutar(tmp_path: Path, *argumentos: str) -> subprocess.CompletedProcess[str]:
    """Lanza el comando de verdad, como lo haría quien instala, con su base en tmp_path."""
    entorno = os.environ.copy()
    entorno["CRUCE_DIRECTORIO_DATOS"] = str(tmp_path / "datos")
    entorno["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-m", "herramientas.usuarios", *argumentos],
        cwd=Path(__file__).resolve().parent.parent,
        env=entorno,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


def test_la_ayuda_del_comando_real_sale_bien_y_en_espanol(tmp_path: Path) -> None:
    for argumentos in (["--help"], ["poner-contrasena", "--help"]):
        resultado = _ejecutar(tmp_path, *argumentos)
        assert resultado.returncode == 0, resultado.stderr
        assert "Uso:" in resultado.stdout
        for ingles in ("usage", "show this help", "positional arguments", "options:"):
            assert ingles not in resultado.stdout, ingles
    assert "crear-administrador" in _ejecutar(tmp_path, "--help").stdout
    assert not (tmp_path / "datos").exists()  # la ayuda no abre la base


@pytest.mark.parametrize(
    ("argumentos", "esperado"),
    [
        ([], "Falta la orden"),
        (["--xx"], "Falta la orden"),  # argparse avisa antes de lo que falta
        (["borrar-todo"], "No existe la orden 'borrar-todo'"),
        (["poner-contrasena"], "Falta un dato obligatorio: usuario"),
        (["poner-contrasena", "ana", "--xx"], "No se reconoce: --xx"),
        (["crear-administrador", "--usuario"], "le falta su valor"),
    ],
)
def test_los_errores_de_uso_del_comando_real_salen_en_espanol(
    tmp_path: Path, argumentos: list[str], esperado: str
) -> None:
    resultado = _ejecutar(tmp_path, *argumentos)
    assert resultado.returncode == 2
    assert esperado in resultado.stderr
    assert "--help" in resultado.stderr  # cómo ver la ayuda
    for ingles in ("the following arguments", "unrecognized arguments", "invalid choice", "usage"):
        assert ingles not in resultado.stderr, ingles
    assert "Traceback" not in resultado.stderr
    assert not (tmp_path / "datos").exists()


def test_poner_contrasena_real_de_inexistente_sale_1_sin_pedirla(tmp_path: Path) -> None:
    resultado = _ejecutar(tmp_path, "poner-contrasena", "nadie")
    assert resultado.returncode == 1
    assert "No existe ese usuario" in resultado.stderr
    assert "Traceback" not in resultado.stderr
    assert "Contraseña" not in resultado.stdout + resultado.stderr  # no la pidió


def _sin_usuarios(ruta: Path) -> bool:
    almacen, conexion = _almacen(ruta)
    try:
        return not almacen.hay_administrador()
    finally:
        conexion.close()

"""Pruebas de la copia diaria de la base de usuarios (``python -m herramientas.respaldo``)."""

from __future__ import annotations

import os
import sqlite3
import stat
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from config import Ajustes, ajustes
from herramientas import respaldo
from herramientas import usuarios as herramienta_usuarios
from servicios.base_datos import VERSION_ESQUEMA, abrir_base
from servicios.usuarios import AlmacenUsuarios

CONTRASENA = "contrasena-larga-1"
AHORA = datetime(2026, 11, 4, 3, 15)


@pytest.fixture
def ruta_base(tmp_path: Path) -> Path:
    ruta = tmp_path / "datos" / "usuarios.sqlite3"
    herramienta_usuarios.crear_administrador("admin", "Ana", CONTRASENA, ruta)
    return ruta


def _copias(carpeta: Path) -> list[str]:
    return sorted(p.name for p in carpeta.glob("usuarios-*.sqlite3"))


def test_la_copia_se_abre_y_tiene_los_usuarios(ruta_base: Path, tmp_path: Path) -> None:
    copia = respaldo.copiar_base(ruta_base, tmp_path / "respaldos", AHORA)
    conexion = abrir_base(copia)
    try:
        assert AlmacenUsuarios(conexion, threading.Lock()).obtener("admin") is not None
        assert conexion.execute("PRAGMA user_version").fetchone()[0] == VERSION_ESQUEMA
    finally:
        conexion.close()


def test_nombre_con_fecha_y_hora(ruta_base: Path, tmp_path: Path) -> None:
    copia = respaldo.copiar_base(ruta_base, tmp_path / "respaldos", AHORA)
    assert copia.name == "usuarios-20261104-0315.sqlite3"


def test_deja_las_siete_mas_recientes(ruta_base: Path, tmp_path: Path) -> None:
    carpeta = tmp_path / "respaldos"
    for dia in range(1, 10):
        respaldo.copiar_base(ruta_base, carpeta, datetime(2026, 11, dia, 3, 0))
        if dia == 1:
            (carpeta / "notas.txt").write_text("no tocar", encoding="utf-8")
    assert _copias(carpeta) == [f"usuarios-202611{d:02d}-0300.sqlite3" for d in range(3, 10)]
    assert (carpeta / "notas.txt").exists()


def _claves_meta(ruta: Path) -> set[str]:
    conexion = sqlite3.connect(ruta)
    try:
        return {fila[0] for fila in conexion.execute("SELECT clave FROM meta")}
    finally:
        conexion.close()


def test_copia_con_el_servidor_escribiendo(ruta_base: Path, tmp_path: Path) -> None:
    """Lo confirmado que sólo está en el WAL entra; lo no confirmado, no.

    Un ``shutil.copy`` del archivo principal perdería lo primero.
    """
    servidor = abrir_base(ruta_base)
    otra = sqlite3.connect(ruta_base, isolation_level=None)
    try:
        servidor.execute("INSERT INTO meta (clave, valor) VALUES ('confirmado', x'00')")
        assert ruta_base.with_name(ruta_base.name + "-wal").stat().st_size > 0
        otra.execute("BEGIN IMMEDIATE")
        otra.execute("INSERT INTO meta (clave, valor) VALUES ('sin_confirmar', x'00')")
        copia = respaldo.copiar_base(ruta_base, tmp_path / "respaldos", AHORA)
        otra.execute("COMMIT")
    finally:
        otra.close()
        servidor.close()
    conexion = sqlite3.connect(copia)
    try:
        assert conexion.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        conexion.close()
    claves = _claves_meta(copia)
    assert "confirmado" in claves
    assert "sin_confirmar" not in claves


def test_copia_una_base_de_una_version_mas_nueva(ruta_base: Path, tmp_path: Path) -> None:
    """Volver atrás tras una actualización: la copia se hace igual y no toca el original."""
    conexion = sqlite3.connect(ruta_base)
    conexion.execute("PRAGMA user_version = 99")
    conexion.close()
    antes = ruta_base.read_bytes()
    copia = respaldo.copiar_base(ruta_base, tmp_path / "respaldos", AHORA)
    conexion = sqlite3.connect(copia)
    try:
        assert conexion.execute("PRAGMA user_version").fetchone()[0] == 99
        assert conexion.execute("SELECT count(*) FROM usuarios").fetchone()[0] == 1
    finally:
        conexion.close()
    assert ruta_base.read_bytes() == antes


def test_la_copia_no_escribe_en_la_base_original(ruta_base: Path, tmp_path: Path) -> None:
    conexion = sqlite3.connect(ruta_base)
    conexion.execute("PRAGMA user_version = 0")  # como una base de antes de versionar
    conexion.close()
    respaldo.copiar_base(ruta_base, tmp_path / "respaldos", AHORA)
    conexion = sqlite3.connect(ruta_base)
    try:
        assert conexion.execute("PRAGMA user_version").fetchone()[0] == 0
    finally:
        conexion.close()


def test_main_con_base_de_version_mas_nueva_sale_bien(
    ruta_base: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    conexion = sqlite3.connect(ruta_base)
    conexion.execute("PRAGMA user_version = 99")
    conexion.close()
    monkeypatch.setattr(ajustes, "directorio_datos", ruta_base.parent)
    assert respaldo.main([]) == 0
    assert "Traceback" not in capsys.readouterr().err


def test_fallo_no_deja_archivo_a_medias(
    ruta_base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    carpeta = tmp_path / "respaldos"
    respaldo.copiar_base(ruta_base, carpeta, datetime(2026, 11, 3, 3, 0))

    def falla(_origen: sqlite3.Connection, parcial: Path) -> None:
        parcial.write_bytes(b"a medias")
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(respaldo, "_volcar", falla)
    with pytest.raises(sqlite3.Error):
        respaldo.copiar_base(ruta_base, carpeta, AHORA)
    assert _copias(carpeta) == ["usuarios-20261103-0300.sqlite3"]
    assert not list(carpeta.glob("*.parcial"))


def test_un_fallo_no_borra_copias_antiguas(
    ruta_base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "copias_base_usuarios", 1)
    carpeta = tmp_path / "respaldos"
    respaldo.copiar_base(ruta_base, carpeta, datetime(2026, 11, 3, 3, 0))

    def falla(_origen: sqlite3.Connection, _parcial: Path) -> None:
        raise OSError("sin espacio")

    monkeypatch.setattr(respaldo, "_volcar", falla)
    with pytest.raises(OSError):
        respaldo.copiar_base(ruta_base, carpeta, AHORA)
    assert _copias(carpeta) == ["usuarios-20261103-0300.sqlite3"]


@pytest.mark.skipif(os.name == "nt", reason="los permisos 700 no existen en Windows")
def test_la_carpeta_nueva_es_privada(ruta_base: Path, tmp_path: Path) -> None:
    carpeta = tmp_path / "respaldos"
    respaldo.copiar_base(ruta_base, carpeta, AHORA)
    assert stat.S_IMODE(carpeta.stat().st_mode) == 0o700


def test_main_copia_a_la_carpeta_indicada(
    ruta_base: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(ajustes, "directorio_datos", ruta_base.parent)
    carpeta = tmp_path / "otra"
    assert respaldo.main(["--carpeta", str(carpeta)]) == 0
    salida = capsys.readouterr().out
    copias = _copias(carpeta)
    assert len(copias) == 1
    assert copias[0] in salida
    assert "admin" not in salida


def test_main_por_defecto_usa_respaldos_junto_a_los_datos(
    ruta_base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "directorio_datos", ruta_base.parent)
    assert respaldo.main([]) == 0
    assert len(_copias(ruta_base.parent.parent / "respaldos")) == 1


def test_base_inexistente_mensaje_sin_traza(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    datos = tmp_path / "vacio"
    monkeypatch.setattr(ajustes, "directorio_datos", datos)
    # Un código propio: actualizar.sh sigue sin copia sólo en este caso.
    assert respaldo.main([]) == respaldo.CODIGO_SIN_BASE == 3
    error = capsys.readouterr().err
    assert "No hay base de usuarios" in error
    assert "Traceback" not in error
    assert not (datos / "usuarios.sqlite3").exists()
    assert not (tmp_path / "respaldos").exists()


def test_base_ocupada_mensaje_sin_traza(
    ruta_base: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def ocupada(_ruta: Path) -> sqlite3.Connection:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(ajustes, "directorio_datos", ruta_base.parent)
    monkeypatch.setattr(respaldo, "_abrir_origen", ocupada)
    assert respaldo.main([]) == 1
    error = capsys.readouterr().err
    assert "No se pudo hacer la copia" in error
    assert "Traceback" not in error
    assert "locked" not in error


def test_el_comando_real_copia_y_la_ayuda_sale_en_espanol(ruta_base: Path, tmp_path: Path) -> None:
    entorno = os.environ.copy()
    entorno["CRUCE_DIRECTORIO_DATOS"] = str(ruta_base.parent)
    entorno["PYTHONIOENCODING"] = "utf-8"

    def ejecutar(*argumentos: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "herramientas.respaldo", *argumentos],
            cwd=Path(__file__).resolve().parent.parent,
            env=entorno,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            timeout=60,
            check=False,
        )

    ayuda = ejecutar("--help")
    assert ayuda.returncode == 0, ayuda.stderr
    assert "Uso:" in ayuda.stdout
    assert "usage" not in ayuda.stdout
    carpeta = tmp_path / "copias"
    resultado = ejecutar("--carpeta", str(carpeta))
    assert resultado.returncode == 0, resultado.stderr
    assert len(_copias(carpeta)) == 1
    mal = ejecutar("--carpeta")
    assert mal.returncode == 2
    assert "No se pudo entender la orden" in mal.stderr


def test_un_ajuste_de_copias_menor_que_uno_se_rechaza() -> None:
    with pytest.raises(ValueError):
        Ajustes(copias_base_usuarios=0)
    with pytest.raises(ValueError):
        Ajustes(copias_base_usuarios=-3)


def test_la_poda_nunca_borra_la_recien_hecha(
    ruta_base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Aunque el ajuste llegara roto (se salta la validación a propósito).
    monkeypatch.setattr(ajustes, "copias_base_usuarios", 0)
    copia = respaldo.copiar_base(ruta_base, tmp_path / "respaldos", AHORA)
    assert copia.exists()


def test_con_el_reloj_atrasado_no_se_borra_la_recien_hecha(ruta_base: Path, tmp_path: Path) -> None:
    carpeta = tmp_path / "respaldos"
    for dia in range(10, 17):
        respaldo.copiar_base(ruta_base, carpeta, datetime(2030, 1, dia, 3, 0))
    nueva = respaldo.copiar_base(ruta_base, carpeta, AHORA)
    copias = _copias(carpeta)
    assert nueva.name in copias
    assert len(copias) == 7
    assert "usuarios-20300110-0300.sqlite3" not in copias


def _usuarios_en(ruta: Path) -> int:
    conexion = sqlite3.connect(ruta)
    try:
        return int(conexion.execute("SELECT count(*) FROM usuarios").fetchone()[0])
    finally:
        conexion.close()


def test_dos_copias_del_mismo_minuto_no_se_pisan(ruta_base: Path, tmp_path: Path) -> None:
    """Actualizar y ``--volver`` en el mismo minuto: la segunda copia (con el esquema
    nuevo) sustituía a la primera, la única que abre la versión anterior."""
    carpeta = tmp_path / "respaldos"
    primera = respaldo.copiar_base(ruta_base, carpeta, AHORA)
    herramienta_usuarios.crear_administrador("otro", "Beto", CONTRASENA, ruta_base)
    segunda = respaldo.copiar_base(ruta_base, carpeta, AHORA)
    tercera = respaldo.copiar_base(ruta_base, carpeta, AHORA)
    assert len({primera, segunda, tercera}) == 3
    assert primera.name == "usuarios-20261104-0315.sqlite3"
    assert segunda.name == "usuarios-20261104-031500.sqlite3"
    assert tercera.name == "usuarios-20261104-031500-2.sqlite3"
    assert _usuarios_en(primera) == 1
    assert _usuarios_en(segunda) == 2
    assert not list(carpeta.glob("*.parcial"))


def test_la_del_mismo_minuto_lleva_los_segundos(ruta_base: Path, tmp_path: Path) -> None:
    carpeta = tmp_path / "respaldos"
    respaldo.copiar_base(ruta_base, carpeta, AHORA)
    segunda = respaldo.copiar_base(ruta_base, carpeta, AHORA.replace(second=40))
    assert segunda.name == "usuarios-20261104-031540.sqlite3"


def test_la_poda_ordena_bien_las_del_mismo_minuto(
    ruta_base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "copias_base_usuarios", 2)
    carpeta = tmp_path / "respaldos"
    respaldo.copiar_base(ruta_base, carpeta, AHORA)
    respaldo.copiar_base(ruta_base, carpeta, AHORA.replace(second=40))
    respaldo.copiar_base(ruta_base, carpeta, AHORA.replace(second=41))
    # Se va la primera del minuto (la de sólo cuatro cifras), no una de las nuevas.
    assert _copias(carpeta) == [
        "usuarios-20261104-031540.sqlite3",
        "usuarios-20261104-031541.sqlite3",
    ]


def test_sin_enlaces_duros_tampoco_se_pisan(
    ruta_base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Una carpeta en un disco que no admite enlaces duros (FAT, alguna unidad de red)."""

    def sin_enlaces(_origen: object, _destino: object) -> None:
        raise OSError(1, "Operation not permitted")

    monkeypatch.setattr(respaldo.os, "link", sin_enlaces)
    carpeta = tmp_path / "respaldos"
    primera = respaldo.copiar_base(ruta_base, carpeta, AHORA)
    herramienta_usuarios.crear_administrador("otro", "Beto", CONTRASENA, ruta_base)
    segunda = respaldo.copiar_base(ruta_base, carpeta, AHORA)
    assert primera != segunda
    assert _usuarios_en(primera) == 1
    assert _usuarios_en(segunda) == 2
    assert not list(carpeta.glob("*.parcial"))


def _antes(carpeta: Path) -> list[str]:
    return sorted(p.name for p in carpeta.glob("antes-de-actualizar-*.sqlite3"))


def test_la_de_antes_de_actualizar_no_entra_en_la_rotacion(ruta_base: Path, tmp_path: Path) -> None:
    """Las diarias (y las de cada ``--volver``) no empujan fuera a la de antes de actualizar."""
    carpeta = tmp_path / "respaldos"
    antes = respaldo.copiar_base(ruta_base, carpeta, AHORA, antes_de_actualizar=True)
    assert antes.name == "antes-de-actualizar-20261104-031500.sqlite3"
    for dia in range(5, 15):
        respaldo.copiar_base(ruta_base, carpeta, datetime(2026, 11, dia, 3, 0))
    assert len(_copias(carpeta)) == 7
    assert _antes(carpeta) == [antes.name]


def test_de_antes_de_actualizar_se_conservan_tres(ruta_base: Path, tmp_path: Path) -> None:
    carpeta = tmp_path / "respaldos"
    diaria = respaldo.copiar_base(ruta_base, carpeta, AHORA)
    for minuto in range(20, 25):
        respaldo.copiar_base(
            ruta_base, carpeta, AHORA.replace(minute=minuto), antes_de_actualizar=True
        )
    assert _antes(carpeta) == [
        f"antes-de-actualizar-20261104-03{minuto}00.sqlite3" for minuto in (22, 23, 24)
    ]
    assert _copias(carpeta) == [diaria.name]


def test_dos_de_antes_de_actualizar_del_mismo_segundo_no_se_pisan(
    ruta_base: Path, tmp_path: Path
) -> None:
    carpeta = tmp_path / "respaldos"
    primera = respaldo.copiar_base(ruta_base, carpeta, AHORA, antes_de_actualizar=True)
    segunda = respaldo.copiar_base(ruta_base, carpeta, AHORA, antes_de_actualizar=True)
    assert segunda.name == "antes-de-actualizar-20261104-031500-2.sqlite3"
    assert _antes(carpeta) == sorted([primera.name, segunda.name])


def test_main_antes_de_actualizar(
    ruta_base: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(ajustes, "directorio_datos", ruta_base.parent)
    carpeta = tmp_path / "otra"
    assert respaldo.main(["--antes-de-actualizar", "--carpeta", str(carpeta)]) == 0
    (copia,) = _antes(carpeta)
    assert copia in capsys.readouterr().out
    assert _copias(carpeta) == []


def test_interrumpir_la_copia_borra_el_parcial(
    ruta_base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrumpida(_origen: sqlite3.Connection, parcial: Path) -> None:
        parcial.write_bytes(b"a medias")
        raise KeyboardInterrupt

    monkeypatch.setattr(respaldo, "_volcar", interrumpida)
    carpeta = tmp_path / "respaldos"
    with pytest.raises(KeyboardInterrupt):
        respaldo.copiar_base(ruta_base, carpeta, AHORA)
    assert list(carpeta.iterdir()) == []


def test_el_parcial_lleva_el_pid_para_no_chocar(
    ruta_base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vistos: list[str] = []

    def espia(_origen: sqlite3.Connection, parcial: Path) -> None:
        vistos.append(parcial.name)
        raise OSError("parar")

    monkeypatch.setattr(respaldo, "_volcar", espia)
    with pytest.raises(OSError):
        respaldo.copiar_base(ruta_base, tmp_path / "respaldos", AHORA)
    assert str(os.getpid()) in vistos[0]


def test_se_borran_los_parciales_huerfanos_viejos_y_no_los_recientes(
    ruta_base: Path, tmp_path: Path
) -> None:
    carpeta = tmp_path / "respaldos"
    carpeta.mkdir()
    viejos = [
        carpeta / "usuarios-20261001-0300.sqlite3.111.parcial",
        carpeta / "usuarios-20261001-0300.sqlite3.111.parcial-wal",
        carpeta / "usuarios-20261001-0300.sqlite3.111.parcial-shm",
    ]
    reciente = carpeta / "usuarios-20261104-0314.sqlite3.222.parcial"
    ajeno = carpeta / "otro.parcial"
    for archivo in (*viejos, reciente, ajeno):
        archivo.write_bytes(b"x")
    hace_dos_horas = time.time() - 7200
    for archivo in (*viejos, ajeno):
        os.utime(archivo, (hace_dos_horas, hace_dos_horas))
    respaldo.copiar_base(ruta_base, carpeta, AHORA)
    assert not any(v.exists() for v in viejos)
    assert reciente.exists()
    assert ajeno.exists()


def test_fallo_al_podar_no_se_cuenta_como_fallo_de_la_copia(
    ruta_base: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def no_puede(_carpeta: Path, _conservar: int, _nueva: Path, _patron: object) -> None:
        raise PermissionError("denegado")

    monkeypatch.setattr(ajustes, "directorio_datos", ruta_base.parent)
    monkeypatch.setattr(respaldo, "_podar", no_puede)
    assert respaldo.main([]) == 0
    salida = capsys.readouterr()
    assert "Copia hecha" in salida.out
    assert "la copia se hizo, pero no se pudieron borrar las antiguas" in salida.err
    assert "Traceback" not in salida.err
    assert "denegado" not in salida.err


def _al_volver(carpeta: Path) -> list[str]:
    return sorted(p.name for p in carpeta.glob("antes-de-volver-*.sqlite3"))


def test_las_de_volver_no_podan_las_de_antes_de_actualizar(ruta_base: Path, tmp_path: Path) -> None:
    """Cada ``--volver`` hace su copia: no puede empujar fuera la única que abre la
    versión anterior (la de antes de actualizar), ni al revés."""
    carpeta = tmp_path / "respaldos"
    actualizar = respaldo.copiar_base(ruta_base, carpeta, AHORA, antes_de_actualizar=True)
    for minuto in range(20, 27):
        volver = respaldo.copiar_base(
            ruta_base, carpeta, AHORA.replace(minute=minuto), antes_de_volver=True
        )
    assert volver.name == "antes-de-volver-20261104-032600.sqlite3"
    assert _antes(carpeta) == [actualizar.name]
    assert _al_volver(carpeta) == [
        f"antes-de-volver-20261104-03{minuto}00.sqlite3" for minuto in (24, 25, 26)
    ]
    # Y otra de antes de actualizar tampoco poda las de volver.
    respaldo.copiar_base(ruta_base, carpeta, AHORA.replace(minute=30), antes_de_actualizar=True)
    assert len(_al_volver(carpeta)) == 3
    assert _copias(carpeta) == []


def test_main_antes_de_volver_y_exclusion_con_antes_de_actualizar(
    ruta_base: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(ajustes, "directorio_datos", ruta_base.parent)
    carpeta = tmp_path / "otra"
    assert respaldo.main(["--antes-de-volver", "--carpeta", str(carpeta)]) == 0
    (copia,) = _al_volver(carpeta)
    assert copia in capsys.readouterr().out
    assert _antes(carpeta) == [] and _copias(carpeta) == []
    with pytest.raises(SystemExit) as salida:
        respaldo.main(["--antes-de-volver", "--antes-de-actualizar", "--carpeta", str(carpeta)])
    assert salida.value.code == 2


def test_un_ajuste_de_copias_antes_de_volver_menor_que_uno_se_rechaza() -> None:
    with pytest.raises(ValueError):
        Ajustes(copias_antes_de_volver=0)


def test_sin_enlaces_duros_si_falla_el_reemplazo_no_queda_la_reserva(
    ruta_base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def sin_enlaces(_origen: object, _destino: object) -> None:
        raise OSError(1, "Operation not permitted")

    destinos: list[Path] = []

    def falla(_origen: object, destino: os.PathLike[str]) -> None:
        destinos.append(Path(destino))
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(respaldo.os, "link", sin_enlaces)
    monkeypatch.setattr(respaldo.os, "replace", falla)
    carpeta = tmp_path / "respaldos"
    with pytest.raises(OSError):
        respaldo.copiar_base(ruta_base, carpeta, AHORA)
    # Se llegó a reservar el nombre y a sustituir la reserva: es ese reemplazo el que falla.
    assert destinos == [carpeta / "usuarios-20261104-0315.sqlite3"]
    assert list(carpeta.iterdir()) == []


def test_sin_enlaces_duros_una_interrupcion_tras_reservar_no_deja_archivo_vacio(
    ruta_base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def sin_enlaces(_origen: object, _destino: object) -> None:
        raise OSError(1, "Operation not permitted")

    carpeta = tmp_path / "respaldos"
    abrir, cerrar = os.open, os.close
    reservas: list[int] = []
    interrumpidas: list[int] = []

    def abrir_mirando(ruta: os.PathLike[str], *argumentos: Any, **opciones: Any) -> int:
        descriptor = abrir(ruta, *argumentos, **opciones)
        if Path(ruta).parent == carpeta and Path(ruta).name.startswith("usuarios-"):
            reservas.append(descriptor)
        return descriptor

    def interrumpe_al_cerrar_la_reserva(descriptor: int) -> None:
        # Sólo el de la reserva: cualquier otro cierre (SQLite, el registro...) sigue igual.
        cerrar(descriptor)
        if descriptor in reservas:
            interrumpidas.append(descriptor)
            raise KeyboardInterrupt

    monkeypatch.setattr(respaldo.os, "link", sin_enlaces)
    monkeypatch.setattr(respaldo.os, "open", abrir_mirando)
    monkeypatch.setattr(respaldo.os, "close", interrumpe_al_cerrar_la_reserva)
    with pytest.raises(KeyboardInterrupt):
        respaldo.copiar_base(ruta_base, carpeta, AHORA)
    assert interrumpidas and interrumpidas == reservas[:1]
    assert list(carpeta.iterdir()) == []

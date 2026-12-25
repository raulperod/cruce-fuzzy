"""Pruebas de lo que mide «Estado del servidor» y de cuándo avisa."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest

from config import ajustes
from servicios import estado_servidor as modulo
from servicios.estado_servidor import (
    Copias,
    Equipo,
    Espacio,
    TrabajoVisible,
    leer_copias,
    leer_equipo,
    revisar,
)
from servicios.sesiones import Sesion
from servicios.tareas import RegistroTareas

AHORA = 1_800_000_000.0
HORA = 3600
BIEN = Equipo(
    disco=Espacio(libre=50, total=100),
    memoria=Espacio(libre=50, total=100),
    temperatura=50.0,
    segundos_encendido=60.0,
    version=None,
)
AL_DIA = Copias(ultima=AHORA - HORA, cuantas=7, ocupan=700)


def codigos(
    equipo: Equipo = BIEN,
    copias: Copias = AL_DIA,
    trabajos: list[TrabajoVisible] | None = None,
    perdidos: int = 0,
) -> list[str]:
    return [aviso.codigo for aviso in revisar(equipo, copias, trabajos or [], perdidos, AHORA)]


def con(**cambios: object) -> Equipo:
    return Equipo(**{**BIEN.__dict__, **cambios})  # type: ignore[arg-type]


def test_todo_en_orden() -> None:
    assert codigos() == []


@pytest.mark.parametrize(("libre", "avisa"), [(100, False), (99, True), (0, True)])
def test_disco_y_memoria_por_debajo_del_diez_por_ciento(libre: int, avisa: bool) -> None:
    justo = Espacio(libre=libre, total=1_000)
    assert codigos(con(disco=justo)) == (["DISCO_CASI_LLENO"] if avisa else [])
    assert codigos(con(memoria=justo)) == (["POCA_MEMORIA"] if avisa else [])


@pytest.mark.parametrize(("grados", "avisa"), [(79.9, False), (80.0, True)])
def test_temperatura_desde_ochenta(grados: float, avisa: bool) -> None:
    assert codigos(con(temperatura=grados)) == (["MUY_CALIENTE"] if avisa else [])


@pytest.mark.parametrize(("horas", "avisa"), [(36, False), (36.1, True)])
def test_copia_atrasada(horas: float, avisa: bool) -> None:
    copias = Copias(ultima=AHORA - horas * HORA, cuantas=7, ocupan=1)
    assert codigos(copias=copias) == (["COPIA_ATRASADA"] if avisa else [])


def test_ninguna_copia_tambien_avisa() -> None:
    assert codigos(copias=Copias(None, 0, 0)) == ["COPIA_ATRASADA"]


@pytest.mark.parametrize(
    ("minutos", "en_cola", "avisa"), [(30, True, False), (30.1, True, True), (300, False, False)]
)
def test_un_trabajo_que_lleva_mucho_esperando(minutos: float, en_cola: bool, avisa: bool) -> None:
    trabajo = TrabajoVisible("cruzar", "ana", en_cola, AHORA - minutos * 60, 0.0)
    assert codigos(trabajos=[trabajo]) == (["COLA_DETENIDA"] if avisa else [])


def test_apuntes_perdidos() -> None:
    assert codigos(perdidos=1) == ["REGISTRO_INCOMPLETO"]


def test_lo_que_no_se_puede_leer_no_avisa() -> None:
    nada = Equipo(None, None, None, None, None)
    assert codigos(nada) == []


# --- Leer el equipo -------------------------------------------------------------


@pytest.fixture
def raiz(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Un ``/`` de mentira, como el de la Raspberry."""
    monkeypatch.setattr(modulo, "RAIZ", tmp_path)
    for ruta, texto in {
        "proc/meminfo": "MemTotal: 8000 kB\nMemFree: 100 kB\nMemAvailable: 4000 kB\n",
        "proc/uptime": "93600.55 1.00\n",
        "sys/class/thermal/thermal_zone0/temp": "48312\n",
    }.items():
        (tmp_path / ruta).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / ruta).write_text(texto, encoding="utf-8")
    return tmp_path


def test_leer_el_equipo(raiz: Path) -> None:
    equipo = leer_equipo()
    assert equipo.memoria == Espacio(libre=4000 * 1024, total=8000 * 1024)
    assert equipo.temperatura == 48.3
    assert equipo.segundos_encendido == 93600.55
    assert equipo.disco is not None and 0 < equipo.disco.libre <= equipo.disco.total


def test_la_memoria_que_cuenta_es_la_que_se_acaba_antes(raiz: Path) -> None:
    # El servicio tiene su propio tope (MemoryMax): el equipo puede tener de sobra.
    grupo = raiz / "sys/fs/cgroup/system.slice/cruce-fuzzy.service"
    grupo.mkdir(parents=True)
    (raiz / "proc/self").mkdir()
    (raiz / "proc/self/cgroup").write_text("0::/system.slice/cruce-fuzzy.service\n")
    (grupo / "memory.max").write_text("1000000\n")
    (grupo / "memory.current").write_text("990000\n")
    # Lo guardado de los archivos se suelta cuando hace falta: no está ocupado.
    (grupo / "memory.stat").write_text("anon 1\ninactive_file 30000\nactive_file 10000\n")
    assert leer_equipo().memoria == Espacio(libre=50_000, total=1_000_000)
    (grupo / "memory.max").write_text("max\n")
    assert leer_equipo().memoria == Espacio(libre=4000 * 1024, total=8000 * 1024)


@pytest.mark.parametrize("texto", ["", "nada", "MemTotal: x kB\n"])
def test_archivos_ilegibles_son_no_disponible(raiz: Path, texto: str) -> None:
    for ruta in ("proc/meminfo", "proc/uptime", "sys/class/thermal/thermal_zone0/temp"):
        (raiz / ruta).write_text(texto, encoding="utf-8")
    equipo = leer_equipo()
    assert (equipo.memoria, equipo.temperatura, equipo.segundos_encendido) == (None, None, None)


def test_sin_esos_archivos_como_en_windows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(modulo, "RAIZ", tmp_path)
    equipo = leer_equipo()
    assert (equipo.memoria, equipo.temperatura, equipo.segundos_encendido) == (None, None, None)


@pytest.mark.parametrize(
    ("texto", "esperada"),
    [("2026-12-24 8eba7d1\n", "2026-12-24 8eba7d1"), ("", None), ("<b>x</b>", None)],
)
def test_version_del_paquete(
    texto: str, esperada: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(modulo, "ARCHIVO_VERSION", tmp_path / "version-instalada.txt")
    assert leer_equipo().version is None
    (tmp_path / "version-instalada.txt").write_text(texto, encoding="utf-8")
    assert leer_equipo().version == esperada


# --- Copias -----------------------------------------------------------------------


def test_solo_cuentan_las_copias_diarias(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ajustes, "directorio_datos", tmp_path / "datos")
    assert leer_copias(AHORA) == Copias(None, 0, 0)
    carpeta = tmp_path / "respaldos"
    carpeta.mkdir()
    for nombre, momento in {
        "usuarios-20261223-0004.sqlite3": AHORA - 100,
        "usuarios-20261224-0004.sqlite3": AHORA - 50,
        "usuarios-20261225-0004.sqlite3.77.parcial": AHORA,
        "antes-de-actualizar-20261225-000400.sqlite3": AHORA,
        "otra.sqlite3": AHORA,
    }.items():
        (carpeta / nombre).write_bytes(b"12345")
        os.utime(carpeta / nombre, (momento, momento))
    assert leer_copias(AHORA) == Copias(ultima=AHORA - 50, cuantas=2, ocupan=10)


# --- Trabajos -----------------------------------------------------------------------


def test_trabajos_en_marcha_y_en_cola(tmp_path: Path) -> None:
    registro = RegistroTareas()
    sesion = Sesion("s", tmp_path, 0.0, 0.0)
    empezo, seguir = threading.Event(), threading.Event()

    def largo(informar: object) -> None:
        informar("comparando", 40, 100)  # type: ignore[operator]
        empezo.set()
        seguir.wait(10)

    try:
        registro.lanzar(sesion, largo, dueno="ana", trabajo="cruzar")
        assert empezo.wait(10)
        segunda = registro.lanzar(sesion, lambda _: None, dueno="beto", trabajo="unir")
        en_marcha, en_cola = registro.trabajos()
        assert (en_marcha.trabajo, en_marcha.dueno, en_marcha.en_cola) == ("cruzar", "ana", False)
        assert en_marcha.porcentaje == 40.0
        assert (en_cola.trabajo, en_cola.dueno, en_cola.en_cola) == ("unir", "beto", True)
        assert abs(en_cola.desde - time.time()) < 5
        # Una cancelada en cola ya no espera a nadie.
        segunda.cancelada = True
        assert [t.trabajo for t in registro.trabajos()] == ["cruzar"]
    finally:
        seguir.set()
        registro.cerrar(plazo=5)
    assert registro.trabajos() == []


def test_una_copia_que_se_poda_mientras_se_mira_no_descarta_las_demas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "directorio_datos", tmp_path / "datos")
    carpeta = tmp_path / "respaldos"
    carpeta.mkdir()
    podada = carpeta / "usuarios-20261223-0004.sqlite3"
    queda = carpeta / "usuarios-20261224-0004.sqlite3"
    queda.write_bytes(b"12345")
    monkeypatch.setattr(Path, "glob", lambda *_: iter([podada, queda]))
    assert leer_copias(AHORA).cuantas == 1


def test_una_copia_con_fecha_futura_no_tapa_el_atraso(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Se hizo con el reloj adelantado: no dice cuándo fue de verdad."""
    monkeypatch.setattr(ajustes, "directorio_datos", tmp_path / "datos")
    carpeta = tmp_path / "respaldos"
    carpeta.mkdir()
    futura, vieja = (carpeta / f"usuarios-2026122{n}-0004.sqlite3" for n in (5, 1))
    futura.write_bytes(b"1")
    os.utime(futura, (AHORA + 50 * 24 * HORA,) * 2)
    (aviso,) = revisar(BIEN, leer_copias(AHORA), [], 0, AHORA)
    assert aviso.titulo == "La copia diaria de la base de usuarios está atrasada"
    vieja.write_bytes(b"1")
    os.utime(vieja, (AHORA - 60,) * 2)
    assert leer_copias(AHORA) == Copias(ultima=AHORA - 60, cuantas=2, ocupan=2)

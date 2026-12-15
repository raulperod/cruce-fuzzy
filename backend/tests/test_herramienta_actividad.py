"""Pruebas del comando de consola del registro de actividad (verificar y exportar)."""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from config import ajustes
from herramientas import actividad as herramienta
from herramientas import respaldo
from servicios.actividad import AlmacenActividad, Apunte
from servicios.base_datos import abrir_base


class _Reloj:
    def __init__(self) -> None:
        self.ahora = datetime(2026, 11, 4, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.ahora


@pytest.fixture
def reloj() -> _Reloj:
    return _Reloj()


@pytest.fixture
def datos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    carpeta = tmp_path / "datos"
    monkeypatch.setattr(ajustes, "directorio_datos", carpeta)
    return carpeta


@pytest.fixture
def ruta_base(datos: Path) -> Path:
    return datos / "usuarios.sqlite3"


@pytest.fixture
def conexion(ruta_base: Path) -> Iterator[sqlite3.Connection]:
    abierta = abrir_base(ruta_base)
    abierta.execute(
        "INSERT INTO usuarios (usuario, nombre, papel, hash_contrasena, creado) "
        "VALUES ('ana', 'Ana Pérez', 'administrador', 'x', '2026-11-01T00:00:00.000+00:00')"
    )
    yield abierta
    abierta.close()


@pytest.fixture
def registro(conexion: sqlite3.Connection, reloj: _Reloj) -> AlmacenActividad:
    return AlmacenActividad(conexion, threading.Lock(), reloj)


def _apuntar(registro: AlmacenActividad, cuantos: int, archivo: str = "padron.xlsx") -> None:
    for numero in range(cuantos):
        registro.apuntar(
            Apunte(
                usuario="ana",
                ip="10.0.0.5",
                tipo="ARCHIVO_SUBIDO",
                detalle={"ranura": "a", "archivo": archivo, "filas": numero},
            )
        )


def _copiar(ruta_base: Path, tmp_path: Path, momento: datetime, **clase: bool) -> Path:
    return respaldo.copiar_base(ruta_base, tmp_path / "respaldos", momento, **clase)


# --- verificar ----------------------------------------------------------------------


def test_verificar_integra_con_copias_que_cuadran(
    registro: AlmacenActividad,
    ruta_base: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _apuntar(registro, 3)
    _copiar(ruta_base, tmp_path, datetime(2026, 11, 4, 3, 0))
    _apuntar(registro, 2)
    _copiar(ruta_base, tmp_path, datetime(2026, 11, 4, 4, 0, 1), antes_de_actualizar=True)
    _copiar(ruta_base, tmp_path, datetime(2026, 11, 4, 5, 0, 2), antes_de_volver=True)
    _apuntar(registro, 1)
    assert herramienta.main(["verificar"]) == 0
    salida = capsys.readouterr()
    assert "íntegro" in salida.out.lower()
    copias = sorted((tmp_path / "respaldos").iterdir())
    assert len(copias) == 3
    for copia in copias:
        assert copia.name in salida.out
    assert salida.err == ""


def test_verificar_dice_el_plural_segun_la_cifra(
    registro: AlmacenActividad,
    ruta_base: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # En la Pi salía «cuadra con la base (1 apuntes)».
    _apuntar(registro, 1)
    copia = _copiar(ruta_base, tmp_path, datetime(2026, 11, 4, 3, 0))
    assert herramienta.main(["verificar", "--copias", str(copia.parent)]) == 0
    salida = capsys.readouterr().out
    assert "íntegro. 1 apunte comprobado" in salida
    assert "(1 apunte)." in salida
    _apuntar(registro, 1)
    assert herramienta.main(["verificar", "--copias", str(copia.parent)]) == 0
    salida = capsys.readouterr().out
    assert "íntegro. 2 apuntes comprobados" in salida
    assert "(1 apunte)." in salida


def test_verificar_no_escribe_en_la_base(
    registro: AlmacenActividad, ruta_base: Path, tmp_path: Path
) -> None:
    _apuntar(registro, 3)
    copia = _copiar(ruta_base, tmp_path, datetime(2026, 11, 4, 3, 0))
    antes = (ruta_base.read_bytes(), copia.read_bytes())
    assert herramienta.main(["verificar", "--copias", str(copia.parent)]) == 0
    assert (ruta_base.read_bytes(), copia.read_bytes()) == antes
    assert not copia.with_name(copia.name + "-wal").exists()


def test_verificar_base_manipulada_sale_1_con_el_apunte(
    registro: AlmacenActividad,
    conexion: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _apuntar(registro, 4)
    conexion.execute("UPDATE actividad SET detalle = '{\"filas\":99}' WHERE id = 2")
    assert herramienta.main(["verificar"]) == 1
    salida = capsys.readouterr()
    assert "2" in salida.err + salida.out
    assert "Traceback" not in salida.err


def test_verificar_copia_que_no_es_prefijo_sale_1_con_su_nombre(
    registro: AlmacenActividad,
    conexion: sqlite3.Connection,
    ruta_base: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _apuntar(registro, 3)
    buena = _copiar(ruta_base, tmp_path, datetime(2026, 11, 4, 2, 0))
    _apuntar(registro, 1)
    mala = _copiar(ruta_base, tmp_path, datetime(2026, 11, 4, 3, 0))
    # Después de la copia se reescribe el apunte 4 y se recalcula el resto de la cadena:
    # sola parece íntegra, pero la copia lo delata.
    conexion.execute("DELETE FROM actividad WHERE id = 4")
    _apuntar(registro, 1, archivo="otro.xlsx")
    assert registro.verificar().integra
    assert herramienta.main(["verificar"]) == 1
    salida = capsys.readouterr()
    texto = salida.out + salida.err
    # La buena sigue diciendo que cuadra; la mala sale con su nombre y el apunte.
    linea_mala = [linea for linea in texto.splitlines() if mala.name in linea]
    assert linea_mala and "4" in " ".join(linea_mala)
    linea_buena = [linea for linea in texto.splitlines() if buena.name in linea]
    assert linea_buena and "cuadra" in " ".join(linea_buena)
    assert "Traceback" not in texto


def test_verificar_base_mas_corta_que_una_copia_avisa_y_sale_0(
    registro: AlmacenActividad,
    ruta_base: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _apuntar(registro, 1)
    vieja = _copiar(ruta_base, tmp_path / "otra", datetime(2026, 11, 3, 3, 0))
    _apuntar(registro, 2)
    reciente = _copiar(ruta_base, tmp_path, datetime(2026, 11, 4, 3, 0))
    # Se restaura la copia vieja como base (README: «Volver atrás»): su cadena es más
    # corta que la de la copia reciente, y eso no es una manipulación.
    restaurada = tmp_path / "restaurada"
    restaurada.mkdir()
    shutil.copy(vieja, restaurada / "usuarios.sqlite3")
    monkeypatch.setattr(ajustes, "directorio_datos", restaurada)
    assert herramienta.main(["verificar", "--copias", str(reciente.parent)]) == 0
    salida = capsys.readouterr()
    assert "Aviso" in salida.out and "más corta" in salida.out
    assert reciente.name in salida.out
    assert salida.err == ""


def test_verificar_copia_danada_sale_1_en_espanol(
    registro: AlmacenActividad,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _apuntar(registro, 2)
    respaldos = tmp_path / "respaldos"
    respaldos.mkdir()
    (respaldos / "usuarios-20261104-0300.sqlite3").write_bytes(b"esto no es una base" * 100)
    assert herramienta.main(["verificar"]) == 1
    salida = capsys.readouterr()
    assert "usuarios-20261104-0300.sqlite3" in salida.out + salida.err
    assert "Traceback" not in salida.err


def test_verificar_ignora_lo_que_no_es_una_copia(
    registro: AlmacenActividad, tmp_path: Path
) -> None:
    _apuntar(registro, 2)
    respaldos = tmp_path / "respaldos"
    respaldos.mkdir()
    (respaldos / "notas.txt").write_text("hola")
    (respaldos / "usuarios-20261104-0300.sqlite3.123.parcial").write_bytes(b"a medias")
    assert herramienta.main(["verificar"]) == 0


def test_verificar_sin_carpeta_de_copias_sigue(
    registro: AlmacenActividad, capsys: pytest.CaptureFixture[str]
) -> None:
    _apuntar(registro, 2)
    assert herramienta.main(["verificar"]) == 0
    assert "copias" in capsys.readouterr().out.lower()


def test_verificar_con_carpeta_indicada_que_no_existe_sale_1(
    registro: AlmacenActividad, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _apuntar(registro, 1)
    assert herramienta.main(["verificar", "--copias", str(tmp_path / "nada")]) == 1
    assert "no existe" in capsys.readouterr().err.lower()


def test_verificar_con_la_carpeta_de_copias_ilegible_lo_dice_y_sale_1(
    registro: AlmacenActividad,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Sin permiso para leer la carpeta de copias, se dice eso, no que no se pudo leer
    la base (que sí se leyó)."""
    _apuntar(registro, 1)
    respaldos = tmp_path / "respaldos"
    respaldos.mkdir()
    original = Path.iterdir

    def sin_permiso(carpeta: Path) -> Iterator[Path]:
        if carpeta == respaldos:
            raise PermissionError(13, "Permission denied")
        return original(carpeta)

    monkeypatch.setattr(Path, "iterdir", sin_permiso)
    assert herramienta.main(["verificar"]) == 1
    salida = capsys.readouterr()
    assert "íntegro" in salida.out
    assert "No se pudo leer la carpeta de copias" in salida.err
    assert "la base de usuarios" not in salida.err
    assert "Traceback" not in salida.err


def test_verificar_tras_restaurar_una_copia_dice_cual_se_restauro(
    registro: AlmacenActividad,
    ruta_base: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """README «Al volver a una copia de la base»: tras restaurar una copia y usar la
    aplicación, las copias posteriores no cuadran desde el primer apunte nuevo. Sigue
    siendo un problema (sale 1), pero se dice lo más probable: que se restauró la copia
    que cuadra y termina justo antes de ese apunte, y que hay que apartar las otras."""
    _apuntar(registro, 2)
    restaurada_de = _copiar(ruta_base, tmp_path, datetime(2026, 11, 3, 3, 0))
    _apuntar(registro, 2)
    posterior = _copiar(ruta_base, tmp_path, datetime(2026, 11, 4, 3, 0))
    datos_nuevos = tmp_path / "restaurada"
    datos_nuevos.mkdir()
    shutil.copy(restaurada_de, datos_nuevos / "usuarios.sqlite3")
    monkeypatch.setattr(ajustes, "directorio_datos", datos_nuevos)
    conexion = abrir_base(datos_nuevos / "usuarios.sqlite3")
    try:
        _apuntar(AlmacenActividad(conexion, threading.Lock()), 1, archivo="nuevo.xlsx")
    finally:
        conexion.close()
    assert herramienta.main(["verificar", "--copias", str(posterior.parent)]) == 1
    salida = capsys.readouterr()
    texto = " ".join((salida.out + salida.err).split())
    assert f"Copia «{posterior.name}»: PROBLEMA" in texto
    assert "apunte 3" in texto
    assert "Si se volvió a una copia de la base, las copias posteriores salen así" in texto
    assert "Al volver a una copia de la base" in texto
    assert f"lo normal es que se restaurara «{restaurada_de.name}»" in texto
    # Si nadie volvió a una copia, apartar las posteriores escondería las pruebas de
    # una manipulación: la pista lo dice.
    assert (
        "Si nadie volvió a una copia, no aparte nada y avise a quien administra el servidor"
        in texto
    )
    assert f"Copia «{restaurada_de.name}»: cuadra" in texto


def test_verificar_sin_copia_que_explique_el_problema_no_lo_achaca_a_una(
    registro: AlmacenActividad,
    conexion: sqlite3.Connection,
    ruta_base: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Si ninguna copia cuadra y termina justo antes del apunte que no cuadra en otra,
    no se dice qué copia se restauró."""
    _apuntar(registro, 3)
    primera = _copiar(ruta_base, tmp_path, datetime(2026, 11, 4, 2, 0))
    _apuntar(registro, 1)
    segunda = _copiar(ruta_base, tmp_path, datetime(2026, 11, 4, 3, 0))
    # Reescrita entera: ninguna copia cuadra.
    conexion.execute("DELETE FROM actividad")
    conexion.execute("DELETE FROM sqlite_sequence")
    _apuntar(registro, 5, archivo="todo-nuevo.xlsx")
    assert registro.verificar().integra
    assert herramienta.main(["verificar"]) == 1
    texto = " ".join(capsys.readouterr().err.split())
    assert f"Copia «{primera.name}»: PROBLEMA" in texto
    assert f"Copia «{segunda.name}»: PROBLEMA" in texto
    assert "lo normal es que se restaurara" not in texto


def test_sin_base_dice_que_no_hay_y_sale_3(datos: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Con su propio código: comprobar.sh no debe decir «puede haberse tocado» de un
    registro que todavía no existe (no se ha creado el administrador)."""
    for orden in (["verificar"], ["exportar"]):
        assert herramienta.main(orden) == herramienta.CODIGO_SIN_BASE == 3
        salida = capsys.readouterr()
        assert "No hay base de usuarios" in salida.err
        assert "Traceback" not in salida.err
    assert not datos.exists()  # no la crea


def test_base_ilegible_sale_1_sin_traza(
    datos: Path, ruta_base: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    datos.mkdir()
    ruta_base.write_bytes(b"esto no es una base" * 100)
    for orden in (["verificar"], ["exportar"]):
        assert herramienta.main(orden) == 1
        salida = capsys.readouterr()
        assert "No se pudo" in salida.err
        assert "Traceback" not in salida.err


def test_base_de_antes_del_registro_sale_1_en_espanol(
    datos: Path, ruta_base: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    datos.mkdir()
    with sqlite3.connect(ruta_base) as vieja:
        vieja.execute("CREATE TABLE usuarios (usuario TEXT)")
    assert herramienta.main(["verificar"]) == 1
    salida = capsys.readouterr()
    assert "No se pudo" in salida.err and "Traceback" not in salida.err


# --- exportar -----------------------------------------------------------------------


def _dia_local(momento: datetime) -> str:
    return momento.astimezone().date().isoformat()


def test_exportar_a_la_salida_estandar_es_el_csv_de_la_api(
    registro: AlmacenActividad, capfdbinary: pytest.CaptureFixture[bytes]
) -> None:
    _apuntar(registro, 2, archivo='=HYPERLINK("http://x")')
    assert herramienta.main(["exportar"]) == 0
    crudo = capfdbinary.readouterr().out
    assert crudo.startswith(b"\xef\xbb\xbf")
    texto = crudo.decode("utf-8-sig")
    assert texto.splitlines()[0].startswith("Número,Fecha y hora,Usuario,Nombre")
    assert "Ana Pérez" in texto and " UTC" in texto
    assert "'=HYPERLINK" in texto  # escape de fórmulas
    assert len(texto.splitlines()) == 3


def test_exportar_filtra_por_dias_locales(
    registro: AlmacenActividad, reloj: _Reloj, tmp_path: Path
) -> None:
    primero = reloj.ahora
    _apuntar(registro, 1)
    reloj.ahora = primero + timedelta(days=2)
    _apuntar(registro, 2)
    reloj.ahora = primero + timedelta(days=4)
    _apuntar(registro, 1)
    dia = _dia_local(primero + timedelta(days=2))

    def lineas(*filtros: str) -> int:
        salida = tmp_path / f"s{len(list(tmp_path.glob('s*.csv')))}.csv"
        assert herramienta.main(["exportar", *filtros, "--salida", str(salida)]) == 0
        return len(salida.read_text(encoding="utf-8-sig").splitlines())

    assert lineas("--desde", dia, "--hasta", dia) == 3  # cabecera y 2 (hasta entra entero)
    assert lineas("--desde", dia) == 4
    assert lineas("--hasta", dia) == 4
    assert lineas() == 5


def test_exportar_no_apunta_nada_ni_pisa_un_archivo(
    registro: AlmacenActividad,
    ruta_base: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _apuntar(registro, 2)
    antes = ruta_base.read_bytes()
    salida = tmp_path / "actividad.csv"
    assert herramienta.main(["exportar", "--salida", str(salida)]) == 0
    assert ruta_base.read_bytes() == antes  # ni un apunte nuevo
    capsys.readouterr()
    contenido = salida.read_bytes()
    assert herramienta.main(["exportar", "--salida", str(salida)]) == 1
    assert "ya existe" in capsys.readouterr().err.lower()
    assert salida.read_bytes() == contenido


def test_exportar_con_fechas_mal_puestas_o_al_reves(
    registro: AlmacenActividad, capsys: pytest.CaptureFixture[str]
) -> None:
    _apuntar(registro, 1)
    with pytest.raises(SystemExit) as salio:
        herramienta.main(["exportar", "--desde", "ayer"])
    assert salio.value.code == 2
    assert "AAAA-MM-DD" in capsys.readouterr().err
    assert herramienta.main(["exportar", "--desde", "2026-11-05", "--hasta", "2026-11-01"]) == 1
    assert "anterior" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("opcion", "dia"),
    [
        ("--hasta", "9999-12-31"),
        ("--hasta", "3000-01-01"),
        ("--desde", "0001-01-01"),
        ("--desde", "1999-12-31"),
    ],
)
def test_exportar_con_fechas_fuera_de_lo_admitido(
    registro: AlmacenActividad, capsys: pytest.CaptureFixture[str], opcion: str, dia: str
) -> None:
    """El último día del calendario no tiene día siguiente (OverflowError) y el primero
    no se puede pasar a la hora local en Windows (OSError): se piden días razonables."""
    _apuntar(registro, 1)
    with pytest.raises(SystemExit) as salio:
        herramienta.main(["exportar", opcion, dia])
    assert salio.value.code == 2
    error = capsys.readouterr().err
    assert f"En {opcion}:" in error and "2000-01-01" in error and "2999-12-31" in error
    assert "Traceback" not in error


def test_exportar_en_los_extremos_admitidos(
    registro: AlmacenActividad, capfdbinary: pytest.CaptureFixture[bytes]
) -> None:
    _apuntar(registro, 1)
    assert herramienta.main(["exportar", "--desde", "2000-01-01", "--hasta", "2999-12-31"]) == 0
    assert len(capfdbinary.readouterr().out.decode("utf-8-sig").splitlines()) == 2


def test_exportar_con_mas_del_tope_pide_afinar(
    registro: AlmacenActividad,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _apuntar(registro, 3)
    monkeypatch.setattr(ajustes, "max_filas_csv_actividad", 2)
    assert herramienta.main(["exportar"]) == 1
    assert "afine" in capsys.readouterr().err.lower()


# --- el comando real ----------------------------------------------------------------


def _ejecutar(tmp_path: Path, *argumentos: str) -> subprocess.CompletedProcess[str]:
    entorno = os.environ.copy()
    entorno["CRUCE_DIRECTORIO_DATOS"] = str(tmp_path / "datos")
    entorno["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-m", "herramientas.actividad", *argumentos],
        cwd=Path(__file__).resolve().parent.parent,
        env=entorno,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


def test_la_ayuda_del_comando_real_sale_bien_y_en_espanol(tmp_path: Path) -> None:
    for argumentos in (["--help"], ["verificar", "--help"], ["exportar", "--help"]):
        resultado = _ejecutar(tmp_path, *argumentos)
        assert resultado.returncode == 0, resultado.stderr
        assert "Uso:" in resultado.stdout
        for ingles in ("usage", "show this help", "positional arguments", "options:"):
            assert ingles not in resultado.stdout, ingles
    assert "verificar" in _ejecutar(tmp_path, "--help").stdout
    assert "AAAA-MM-DD" in _ejecutar(tmp_path, "exportar", "--help").stdout
    assert not (tmp_path / "datos").exists()


@pytest.mark.parametrize(
    ("argumentos", "esperado"),
    [
        ([], "Falta la orden"),
        (["borrar"], "No existe la orden 'borrar'"),
        (["verificar", "--xx"], "No se reconoce: --xx"),
        (["verificar", "--copias"], "le falta su valor"),
        (["exportar", "--desde", "ayer"], "AAAA-MM-DD"),
    ],
)
def test_los_errores_de_uso_del_comando_real_salen_en_espanol(
    tmp_path: Path, argumentos: list[str], esperado: str
) -> None:
    resultado = _ejecutar(tmp_path, *argumentos)
    assert resultado.returncode == 2
    assert esperado in resultado.stderr
    assert "--help" in resultado.stderr
    for ingles in ("the following arguments", "unrecognized arguments", "invalid choice", "usage"):
        assert ingles not in resultado.stderr, ingles
    assert "Traceback" not in resultado.stderr


def test_el_comando_real_sin_base_sale_3(tmp_path: Path) -> None:
    resultado = _ejecutar(tmp_path, "verificar")
    assert resultado.returncode == 3
    assert "No hay base de usuarios" in resultado.stderr
    assert "Traceback" not in resultado.stderr
    assert not (tmp_path / "datos").exists()

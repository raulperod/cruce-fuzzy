"""Pruebas de la medición de scrypt (``python -m herramientas.medir_contrasena``)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from config import ajustes
from herramientas import medir_contrasena


@pytest.fixture(autouse=True)
def _n_de_fabrica(monkeypatch: pytest.MonkeyPatch) -> None:
    # El conftest baja scrypt_n para acelerar las pruebas; aquí se parte del valor real.
    monkeypatch.setattr(ajustes, "scrypt_n", 2**14)


def test_medir_da_la_mediana() -> None:
    marcas = iter([0.0, 0.1, 1.0, 1.3, 2.0, 2.2])
    mediana = medir_contrasena.medir(2**4, 8, 1, veces=3, reloj=lambda: next(marcas))
    assert mediana == pytest.approx(0.2)


def test_medir_de_verdad_es_rapido_y_positivo() -> None:
    assert medir_contrasena.medir(2**10, 8, 1, veces=1) > 0


def test_cumple_no_propone_cambio(capsys: pytest.CaptureFixture[str]) -> None:
    codigo = medir_contrasena.main([], medir_fn=lambda n, r, p: 0.1)
    salida = capsys.readouterr().out
    assert codigo == 0
    assert "Cumple" in salida
    assert "Se propone" not in salida


def test_lento_propone_un_n_menor(capsys: pytest.CaptureFixture[str]) -> None:
    tiempos = {2**14: 0.4, 2**13: 0.2}
    codigo = medir_contrasena.main([], medir_fn=lambda n, r, p: tiempos[n])
    salida = capsys.readouterr().out
    assert codigo == 0
    assert "CRUCE_SCRYPT_N=8192" in salida
    assert "/etc/cruce_fuzzy/entorno" in salida
    assert "sudo systemctl restart cruce-fuzzy" in salida
    assert "no deja a nadie fuera" in salida


def test_ninguno_cumple(capsys: pytest.CaptureFixture[str]) -> None:
    codigo = medir_contrasena.main([], medir_fn=lambda n, r, p: 1.0)
    capturado = capsys.readouterr()
    assert codigo == 1
    assert "ningún valor" in capturado.err
    assert "Se propone" not in capturado.out


def test_proponer_n_baja_hasta_el_minimo_y_no_mas() -> None:
    probados: list[int] = []

    def lenta(n: int, r: int, p: int) -> float:
        probados.append(n)
        return 1.0

    assert medir_contrasena.proponer_n(8, 1, medir_fn=lenta) is None
    assert probados == [2**14, 2**13, 2**12]


def test_proponer_n_parte_del_actual_y_nunca_sube(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ajustes, "scrypt_n", 2**16)
    probados: list[int] = []

    def medida(n: int, r: int, p: int) -> float:
        probados.append(n)
        return 0.1 if n <= 2**15 else 1.0

    assert medir_contrasena.proponer_n(8, 1, medir_fn=medida) == 2**15
    assert probados == [2**16, 2**15]


def test_proponer_n_con_actual_menor_que_el_minimo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ajustes, "scrypt_n", 2**10)
    assert medir_contrasena.proponer_n(8, 1, medir_fn=lambda n, r, p: 1.0) is None
    assert medir_contrasena.proponer_n(8, 1, medir_fn=lambda n, r, p: 0.1) == 2**10


def test_argumentos_invalidos_no_miden(capsys: pytest.CaptureFixture[str]) -> None:
    codigo = medir_contrasena.main(["--veces", "0"], medir_fn=lambda n, r, p: 0.1)
    assert codigo == 2
    assert "no son válidos" in capsys.readouterr().err


def test_el_tiempo_mostrado_es_el_que_decidio(capsys: pytest.CaptureFixture[str]) -> None:
    llamadas: list[int] = []
    valores = iter([0.249, 0.262, 0.5])

    def inestable(n: int, r: int, p: int) -> float:
        llamadas.append(n)
        return next(valores)

    assert medir_contrasena.main([], medir_fn=inestable) == 0
    salida = capsys.readouterr().out
    assert "0,249" in salida
    assert "0,262" not in salida
    assert llamadas == [2**14]


def test_lento_informa_de_lo_medido(capsys: pytest.CaptureFixture[str]) -> None:
    tiempos = {2**14: 0.4, 2**13: 0.2}
    llamadas: list[int] = []

    def medida(n: int, r: int, p: int) -> float:
        llamadas.append(n)
        return tiempos[n]

    medir_contrasena.main([], medir_fn=medida)
    salida = capsys.readouterr().out
    assert "0,400" in salida
    assert "0,200" in salida
    # La línea que se copia al archivo de ajustes va sin sangría, tal cual.
    assert "CRUCE_SCRYPT_N=8192" in salida.splitlines()
    assert llamadas == [2**14, 2**13]


def test_ninguno_cumple_informa_de_lo_medido(capsys: pytest.CaptureFixture[str]) -> None:
    medir_contrasena.main([], medir_fn=lambda n, r, p: 1.0)
    assert "1,000" in capsys.readouterr().err


def test_actual_menor_que_el_minimo_tiene_su_mensaje(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ajustes, "scrypt_n", 2**10)
    assert medir_contrasena.main([], medir_fn=lambda n, r, p: 1.0) == 1
    error = capsys.readouterr().err
    assert "entre" not in error
    assert "1024" in error
    assert "4096" in error


@pytest.mark.parametrize("valor", ["nan", "inf", "0", "-1"])
def test_objetivo_no_valido(valor: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert medir_contrasena.main(["--objetivo", valor], medir_fn=lambda n, r, p: 0.1) == 2
    assert "no son válidos" in capsys.readouterr().err


def test_objetivo_y_veces_llegan_a_la_medicion(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    recibidas: list[int] = []

    def falsa(n: int, r: int, p: int, veces: int = 20) -> float:
        recibidas.append(veces)
        return 0.4

    monkeypatch.setattr(medir_contrasena, "medir", falsa)
    assert medir_contrasena.main(["--veces", "7", "--objetivo", "0.5"]) == 0
    assert recibidas == [7]
    assert "Cumple" in capsys.readouterr().out


def test_el_comando_real_sale_en_espanol_y_sin_traza() -> None:
    entorno = os.environ.copy()
    entorno["CRUCE_SCRYPT_N"] = "1024"
    entorno["PYTHONIOENCODING"] = "utf-8"
    resultado = subprocess.run(
        [sys.executable, "-m", "herramientas.medir_contrasena", "--veces", "1"],
        cwd=Path(__file__).resolve().parent.parent,
        env=entorno,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert resultado.returncode in (0, 1), resultado.stderr
    assert "Traceback" not in resultado.stderr
    assert "Midiendo 1 comprobaciones" in resultado.stdout

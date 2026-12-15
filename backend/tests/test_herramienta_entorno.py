"""La herramienta que edita /etc/cruce_fuzzy/entorno sin romperlo."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from herramientas.entorno import (
    anadir_host_permitido,
    normalizar_dominio,
    poner_ajuste,
    quitar_host_permitido,
)

RAIZ = Path(__file__).resolve().parent.parent.parent
LINEA_PLANTILLA = 'CRUCE_HOSTS_PERMITIDOS=\'["192.168.1.50","127.0.0.1","localhost"]\''


def _plantilla() -> str:
    texto = (RAIZ / "despliegue" / "entorno.plantilla").read_text(encoding="utf-8")
    return texto.replace("@@IP@@", "192.168.1.50")


def test_normalizar_dominio_quita_esquema_barra_y_mayusculas() -> None:
    assert normalizar_dominio("  https://Cruce.Ejemplo.MX/ ") == "cruce.ejemplo.mx"
    assert normalizar_dominio("http://a.mx") == "a.mx"


@pytest.mark.parametrize(
    "texto", ["cruce", "cruce.ejemplo.mx:8443", "cru ce.mx", "-a.mx", "", "a.b/c"]
)
def test_normalizar_dominio_rechaza(texto: str) -> None:
    with pytest.raises(ValueError, match="no es un nombre de dominio válido"):
        normalizar_dominio(texto)


def test_anadir_host_a_la_plantilla() -> None:
    antes = _plantilla()
    despues = anadir_host_permitido(antes, "cruce.ejemplo.mx")
    nueva = 'CRUCE_HOSTS_PERMITIDOS=\'["192.168.1.50","127.0.0.1","localhost","cruce.ejemplo.mx"]\''
    lineas_antes = antes.splitlines()
    lineas_despues = despues.splitlines()
    assert len(lineas_antes) == len(lineas_despues)
    for vieja, nuevo in zip(lineas_antes, lineas_despues, strict=True):
        if vieja == LINEA_PLANTILLA:
            assert nuevo == nueva
        else:
            assert nuevo == vieja


def test_anadir_host_dos_veces_no_lo_repite() -> None:
    una = anadir_host_permitido(_plantilla(), "cruce.ejemplo.mx")
    assert anadir_host_permitido(una, "cruce.ejemplo.mx") == una


def test_anadir_host_sin_la_linea_la_crea() -> None:
    resultado = anadir_host_permitido("CRUCE_COOKIE_SEGURA=true\n", "cruce.ejemplo.mx")
    assert (
        resultado == "CRUCE_COOKIE_SEGURA=true\nCRUCE_HOSTS_PERMITIDOS='[\"cruce.ejemplo.mx\"]'\n"
    )
    # Sin salto de línea final: lo añade antes de la nueva.
    assert anadir_host_permitido("A=1", "a.mx").splitlines()[0] == "A=1"


def test_poner_ajuste_sustituye_y_no_toca_comentarios() -> None:
    texto = "# CRUCE_TAMANO_MAXIMO_MB=10\nCRUCE_TAMANO_MAXIMO_MB=50\nOTRA=1\n"
    assert poner_ajuste(texto, "CRUCE_TAMANO_MAXIMO_MB", "95") == (
        "# CRUCE_TAMANO_MAXIMO_MB=10\nCRUCE_TAMANO_MAXIMO_MB=95\nOTRA=1\n"
    )


def test_poner_ajuste_lo_anade_si_solo_esta_comentado() -> None:
    texto = "# CRUCE_TAMANO_MAXIMO_MB=10\n"
    assert poner_ajuste(texto, "CRUCE_TAMANO_MAXIMO_MB", "95").endswith(
        "\nCRUCE_TAMANO_MAXIMO_MB=95\n"
    )


def test_poner_ajuste_rechaza_clave_ajena() -> None:
    with pytest.raises(ValueError, match="CRUCE_"):
        poner_ajuste("A=1\n", "PATH", "x")


def test_anadir_host_con_saltos_de_windows_no_repite_la_linea() -> None:
    """Con CRLF la línea de hosts no casaba y se añadía otra, con saltos de Unix."""
    texto = "A=1\r\nCRUCE_HOSTS_PERMITIDOS='[\"localhost\"]'\r\nB=2\r\n"
    assert anadir_host_permitido(texto, "cruce.ejemplo.mx") == (
        'A=1\r\nCRUCE_HOSTS_PERMITIDOS=\'["localhost","cruce.ejemplo.mx"]\'\r\nB=2\r\n'
    )
    # Sin la línea, la nueva lleva el salto del archivo.
    assert anadir_host_permitido("A=1\r\n", "a.mx") == (
        "A=1\r\nCRUCE_HOSTS_PERMITIDOS='[\"a.mx\"]'\r\n"
    )


def test_poner_ajuste_con_saltos_de_windows_los_conserva() -> None:
    texto = "CRUCE_TAMANO_MAXIMO_MB=50\r\nOTRA=1\r\n"
    assert poner_ajuste(texto, "CRUCE_TAMANO_MAXIMO_MB", "95") == (
        "CRUCE_TAMANO_MAXIMO_MB=95\r\nOTRA=1\r\n"
    )
    assert poner_ajuste("OTRA=1\r\n", "CRUCE_X", "1") == "OTRA=1\r\nCRUCE_X=1\r\n"


def test_una_clave_repetida_cambia_la_ultima_la_que_aplica_systemd() -> None:
    texto = "CRUCE_TAMANO_MAXIMO_MB=50\nOTRA=1\nCRUCE_TAMANO_MAXIMO_MB=70\n"
    assert poner_ajuste(texto, "CRUCE_TAMANO_MAXIMO_MB", "95") == (
        "CRUCE_TAMANO_MAXIMO_MB=50\nOTRA=1\nCRUCE_TAMANO_MAXIMO_MB=95\n"
    )
    hosts = "CRUCE_HOSTS_PERMITIDOS='[\"a.mx\"]'\nCRUCE_HOSTS_PERMITIDOS='[\"b.mx\"]'\n"
    assert anadir_host_permitido(hosts, "c.mx") == (
        'CRUCE_HOSTS_PERMITIDOS=\'["a.mx"]\'\nCRUCE_HOSTS_PERMITIDOS=\'["b.mx","c.mx"]\'\n'
    )


def test_anadir_host_normaliza_el_dominio_por_si_misma() -> None:
    una = anadir_host_permitido("A=1\n", "https://Cruce.Ejemplo.MX/")
    assert una == "A=1\nCRUCE_HOSTS_PERMITIDOS='[\"cruce.ejemplo.mx\"]'\n"
    assert anadir_host_permitido(una, "CRUCE.ejemplo.mx") == una
    with pytest.raises(ValueError, match="no es un nombre de dominio válido"):
        anadir_host_permitido("A=1\n", "cruce.ejemplo.mx:8443")


def test_quitar_host_deja_la_plantilla_como_estaba() -> None:
    """Al cambiar de dominio en instalar.sh, el anterior no se queda en la lista."""
    antes = _plantilla()
    con_uno = anadir_host_permitido(antes, "cruce.ejemplo.mx")
    assert quitar_host_permitido(con_uno, "cruce.ejemplo.mx") == antes
    # Normaliza como anadir: lo guardado puede venir escrito de otra forma.
    assert quitar_host_permitido(con_uno, "https://CRUCE.Ejemplo.mx/") == antes


def test_quitar_host_que_no_esta_no_cambia_nada() -> None:
    texto = _plantilla()
    assert quitar_host_permitido(texto, "otro.ejemplo.mx") == texto
    # Sin la línea, tampoco se crea.
    assert quitar_host_permitido("A=1\n", "otro.ejemplo.mx") == "A=1\n"


def test_quitar_host_no_quita_la_ip_ni_localhost() -> None:
    """Sólo dominios: la IP de la oficina y localhost no se pueden quitar por error."""
    for texto in ("192.168.1.50", "localhost", "127.0.0.1"):
        with pytest.raises(ValueError, match="no es un nombre de dominio válido"):
            quitar_host_permitido(_plantilla(), texto)


def test_quitar_host_con_saltos_de_windows_y_repetido() -> None:
    texto = 'A=1\r\nCRUCE_HOSTS_PERMITIDOS=\'["a.mx","b.mx","a.mx"]\'\r\nB=2\r\n'
    assert quitar_host_permitido(texto, "a.mx") == (
        "A=1\r\nCRUCE_HOSTS_PERMITIDOS='[\"b.mx\"]'\r\nB=2\r\n"
    )
    # Con la clave repetida, la última, que es la que aplica systemd.
    hosts = 'CRUCE_HOSTS_PERMITIDOS=\'["a.mx"]\'\nCRUCE_HOSTS_PERMITIDOS=\'["a.mx","b.mx"]\'\n'
    assert quitar_host_permitido(hosts, "a.mx") == (
        "CRUCE_HOSTS_PERMITIDOS='[\"a.mx\"]'\nCRUCE_HOSTS_PERMITIDOS='[\"b.mx\"]'\n"
    )


def test_quitar_host_de_una_lista_rota_no_la_toca() -> None:
    with pytest.raises(ValueError, match="no es una lista válida"):
        quitar_host_permitido("CRUCE_HOSTS_PERMITIDOS='[roto'\n", "a.mx")


# --- el comando real ----------------------------------------------------------------


def _ejecutar(*argumentos: str) -> subprocess.CompletedProcess[str]:
    entorno = os.environ.copy()
    entorno["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-m", "herramientas.entorno", *argumentos],
        cwd=Path(__file__).resolve().parent.parent,
        env=entorno,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


def test_cli_normalizar_imprime_el_dominio() -> None:
    resultado = _ejecutar("normalizar", " https://Cruce.Ejemplo.MX/")
    assert resultado.returncode == 0, resultado.stderr
    assert resultado.stdout.strip() == "cruce.ejemplo.mx"


def test_cli_escribe_y_conserva_modo(tmp_path: Path) -> None:
    archivo = tmp_path / "entorno"
    archivo.write_text(_plantilla(), encoding="utf-8", newline="\n")
    if os.name == "posix":
        archivo.chmod(0o640)
    resultado = _ejecutar("--archivo", str(archivo), "anadir-host", "Cruce.Ejemplo.MX")
    assert resultado.returncode == 0, resultado.stderr
    assert "cruce.ejemplo.mx" in resultado.stdout
    assert '"cruce.ejemplo.mx"]' in archivo.read_text(encoding="utf-8")
    otra = _ejecutar("--archivo", str(archivo), "anadir-host", "cruce.ejemplo.mx")
    assert otra.returncode == 0
    assert "ya estaba" in otra.stdout
    poner = _ejecutar("--archivo", str(archivo), "poner", "CRUCE_TAMANO_MAXIMO_MB", "95")
    assert poner.returncode == 0, poner.stderr
    assert "CRUCE_TAMANO_MAXIMO_MB=95" in archivo.read_text(encoding="utf-8")
    assert list(tmp_path.iterdir()) == [archivo]
    if os.name == "posix":
        assert archivo.stat().st_mode & 0o777 == 0o640


def test_cli_quitar_host(tmp_path: Path) -> None:
    archivo = tmp_path / "entorno"
    archivo.write_text(_plantilla(), encoding="utf-8", newline="\n")
    if os.name == "posix":
        archivo.chmod(0o640)
    assert _ejecutar("--archivo", str(archivo), "anadir-host", "viejo.ejemplo.mx").returncode == 0
    resultado = _ejecutar("--archivo", str(archivo), "quitar-host", "Viejo.Ejemplo.MX")
    assert resultado.returncode == 0, resultado.stderr
    assert "Se quitó viejo.ejemplo.mx" in resultado.stdout
    assert archivo.read_text(encoding="utf-8") == _plantilla()
    otra = _ejecutar("--archivo", str(archivo), "quitar-host", "viejo.ejemplo.mx")
    assert otra.returncode == 0, otra.stderr
    assert "no estaba" in otra.stdout
    assert list(tmp_path.iterdir()) == [archivo]
    if os.name == "posix":
        assert archivo.stat().st_mode & 0o777 == 0o640
    # Sin --archivo, error de uso; con un dominio inválido, 1 sin tocar nada.
    assert _ejecutar("quitar-host", "a.mx").returncode == 2
    invalido = _ejecutar("--archivo", str(archivo), "quitar-host", "localhost")
    assert invalido.returncode == 1
    assert "no es un nombre de dominio válido" in invalido.stderr
    assert "Traceback" not in invalido.stderr
    assert archivo.read_text(encoding="utf-8") == _plantilla()


def test_cli_conserva_los_saltos_de_unix(tmp_path: Path) -> None:
    archivo = tmp_path / "entorno"
    archivo.write_bytes(b"A=1\n")
    assert _ejecutar("--archivo", str(archivo), "poner", "CRUCE_X", "2").returncode == 0
    assert archivo.read_bytes() == b"A=1\nCRUCE_X=2\n"


def test_cli_dominio_invalido_sale_1_sin_traza(tmp_path: Path) -> None:
    archivo = tmp_path / "entorno"
    archivo.write_text("A=1\n", encoding="utf-8")
    for argumentos in (
        ["normalizar", "cruce"],
        ["--archivo", str(archivo), "anadir-host", "cruce.ejemplo.mx:8443"],
    ):
        resultado = _ejecutar(*argumentos)
        assert resultado.returncode == 1
        assert "no es un nombre de dominio válido" in resultado.stderr
        assert "Traceback" not in resultado.stderr
    assert archivo.read_text(encoding="utf-8") == "A=1\n"


def test_cli_archivo_inexistente_sale_1_sin_traza(tmp_path: Path) -> None:
    resultado = _ejecutar("--archivo", str(tmp_path / "no_existe"), "poner", "CRUCE_X", "1")
    assert resultado.returncode == 1
    assert "Traceback" not in resultado.stderr
    assert "no_existe" in resultado.stderr
    assert "sudo" not in resultado.stderr


def test_cli_sin_permiso_sugiere_sudo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from herramientas import entorno

    archivo = tmp_path / "entorno"
    archivo.write_text("A=1\n", encoding="utf-8")

    def sin_permiso(*args: object, **kwargs: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(entorno, "_reescribir", sin_permiso)
    assert entorno.main(["--archivo", str(archivo), "poner", "CRUCE_X", "1"]) == 1
    error = capsys.readouterr().err
    assert "sudo" in error
    assert "Traceback" not in error


def test_cli_archivo_que_no_es_utf8_sale_1_en_espanol_y_no_se_toca(tmp_path: Path) -> None:
    archivo = tmp_path / "entorno"
    contenido = "# Configuración con acentos: ñ é\nA=1\n".encode("latin-1")
    archivo.write_bytes(contenido)
    resultado = _ejecutar("--archivo", str(archivo), "poner", "CRUCE_X", "1")
    assert resultado.returncode == 1
    assert "Traceback" not in resultado.stderr
    assert "UTF-8" in resultado.stderr
    assert "codec" not in resultado.stderr
    # No es un problema de permisos: sudo no lo arreglaría.
    assert "sudo" not in resultado.stderr
    assert archivo.read_bytes() == contenido
    assert list(tmp_path.iterdir()) == [archivo]


@pytest.mark.parametrize(
    "argumentos",
    [[], ["borrar"], ["anadir-host", "a.mx"], ["--archivo"], ["normalizar"], ["poner", "A"]],
)
def test_cli_sin_orden_sale_2(argumentos: list[str]) -> None:
    resultado = _ejecutar(*argumentos)
    assert resultado.returncode == 2
    if argumentos in ([], ["borrar"]):
        assert "quitar-host" in resultado.stderr
    assert "Para ver cómo se usa" in resultado.stderr
    assert "Traceback" not in resultado.stderr


def test_la_ayuda_sale_en_espanol() -> None:
    resultado = _ejecutar("--help")
    assert resultado.returncode == 0, resultado.stderr
    assert "Uso:" in resultado.stdout
    assert "quitar-host" in resultado.stdout
    for ingles in ("usage", "positional arguments", "options:"):
        assert ingles not in resultado.stdout

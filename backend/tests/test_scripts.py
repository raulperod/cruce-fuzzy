"""Los scripts de la raíz y las plantillas de despliegue: los que usa quien instala.

Los de Windows (``.bat``) y los de Linux (``.sh``, con ``despliegue/``) no se
ejecutan aquí: systemd, Caddy y ``apt`` sólo existen en la Raspberry. Estas
pruebas leen su texto y vigilan lo que, si se rompe, no se vería hasta allí.
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

from herramientas import respaldo
from servicios import actividad

RAIZ = Path(__file__).resolve().parents[2]
CARPETA_SCRIPTS = RAIZ / "scripts"
SCRIPTS = sorted(CARPETA_SCRIPTS.glob("*.bat"))
DESPLIEGUE = RAIZ / "despliegue"
SCRIPTS_SH = sorted([*CARPETA_SCRIPTS.glob("*.sh"), *DESPLIEGUE.glob("*.sh")])
ARCHIVOS_UNIX = sorted(
    [*CARPETA_SCRIPTS.glob("*.sh"), *(p for p in DESPLIEGUE.glob("*") if p.is_file())]
)

# Los marcadores que instalar.sh sustituye en cada plantilla. Ningún otro
# archivo de despliegue/ debe llevar alguno: quedaría sin sustituir.
MARCADORES = {
    "Caddyfile.plantilla": {"@@IP@@", "@@MAX_SUBIDA_MB@@"},
    "entorno.plantilla": {"@@IP@@"},
    # No es una plantilla: es donde se sustituyen los del Caddyfile (escribir_caddyfile).
    "comun.sh": {"@@IP@@", "@@MAX_SUBIDA_MB@@"},
}


def _texto(ruta: Path) -> str:
    return ruta.read_text(encoding="utf-8")


def _lineas_de_codigo(texto: str) -> list[str]:
    """Las líneas sin vacías ni comentarios (el ``#!`` también es un comentario)."""
    return [
        linea.strip()
        for linea in texto.splitlines()
        if linea.strip() and not linea.strip().startswith("#")
    ]


def _bloques_caddy(texto: str, sueltas: bool = False) -> dict[str, list[str]]:
    """Los bloques de primer nivel del Caddyfile: cabecera → líneas de dentro.

    Basta con contar las líneas que acaban en «{» y las que son «}»: las llaves
    de los marcadores de Caddy (``{host}``) abren y cierran en la misma línea.
    El bloque de opciones globales tiene la cabecera vacía. Con ``sueltas``, se
    admiten (y se saltan) directivas sueltas entre los bloques.
    """
    bloques: dict[str, list[str]] = {}
    nivel = 0
    actual: list[str] = []
    for linea in _lineas_de_codigo(texto):
        if nivel == 0:
            if sueltas and not linea.endswith("{"):
                continue
            assert linea.endswith("{"), f"Fuera de un bloque: {linea!r}"
            cabecera = linea[:-1].strip()
            assert cabecera not in bloques, f"Bloque repetido: {cabecera!r}"
            actual = bloques.setdefault(cabecera, [])
            nivel = 1
            continue
        if linea == "}":
            nivel -= 1
            if nivel == 0:
                continue
        elif linea.endswith("{"):
            nivel += 1
        actual.append(linea)
    assert nivel == 0, "Llaves sin cerrar"
    return bloques


def _subbloques(lineas: list[str], sueltas: bool = False) -> dict[str, list[str]]:
    """Los bloques de primer nivel dentro de un bloque ya extraído."""
    return _bloques_caddy("\n".join(lineas), sueltas) if lineas else {}


def _bloque_if(lineas: list[str], cabecera: str) -> list[str]:
    """Las líneas del ``if`` que empieza por ``cabecera``, hasta su ``fi``.

    Cuenta los ``if``/``fi`` anidados; exige que la cabecera esté una sola vez.
    """
    inicios = [i for i, linea in enumerate(lineas) if linea.strip().startswith(cabecera)]
    assert len(inicios) == 1, f"«{cabecera}» debe aparecer una vez; aparece {len(inicios)}"
    nivel = 0
    for i in range(inicios[0], len(lineas)):
        palabras = lineas[i].strip().split()
        if palabras[:1] == ["if"]:
            nivel += 1
        elif palabras[:1] == ["fi"] or palabras[:1] == ["fi;"]:
            nivel -= 1
            if nivel == 0:
                return lineas[inicios[0] : i + 1]
    raise AssertionError(f"«{cabecera}» sin su fi")


def _rama(lineas: list[str], cabecera: str) -> list[str]:
    """Las líneas de la rama ``elif``/``else`` que es ``cabecera``, hasta la siguiente."""
    (inicio,) = [i for i, linea in enumerate(lineas) if linea.strip() == cabecera]
    fin = next(
        i
        for i in range(inicio + 1, len(lineas))
        if lineas[i].strip().split()[:1] in (["elif"], ["else"], ["fi"])
    )
    return lineas[inicio:fin]


def _cuerpo_funcion(lineas: list[str], nombre: str) -> list[str]:
    """Las líneas de la función ``nombre() {`` hasta su ``}`` en la primera columna."""
    inicio = lineas.index(f"{nombre}() {{")
    fin = lineas.index("}", inicio)
    return lineas[inicio : fin + 1]


def _codigo(ruta: Path) -> list[str]:
    """Las líneas tal cual (con su sangría), sin las que son sólo un comentario."""
    return [linea for linea in _texto(ruta).splitlines() if not linea.strip().startswith("#")]


def _dentro_de_un_if_que_comprueba_que_falta(codigo: list[str], i: int) -> bool:
    """Si la línea ``i`` está dentro de un ``if [ ! -…`` (crear sólo lo que falte)."""
    nivel = 0
    for j in range(i - 1, -1, -1):
        palabras = codigo[j].strip().split()
        if palabras[:1] in (["fi"], ["fi;"]):
            nivel += 1
        elif palabras[:1] == ["if"]:
            if nivel == 0 and codigo[j].strip().startswith("if [ ! -"):
                return True
            nivel = max(nivel - 1, 0)
    return False


def test_hay_scripts() -> None:
    assert {ruta.name for ruta in SCRIPTS} >= {"iniciar.bat", "empaquetar.bat"}


def test_hay_scripts_de_linux() -> None:
    for nombre in ("instalar.sh", "actualizar.sh", "comprobar.sh", "iniciar.sh"):
        assert (CARPETA_SCRIPTS / nombre).is_file()
    assert {ruta.name for ruta in DESPLIEGUE.iterdir()} >= {
        "cruce-fuzzy.service",
        "cruce-fuzzy-respaldo.service",
        "cruce-fuzzy-respaldo.timer",
        "cruce-fuzzy-tunel.service",
        "cruce-fuzzy-caddy.service",
        "52cruce-fuzzy-actualizaciones",
        "20cruce-fuzzy-periodico",
        "Caddyfile.plantilla",
        "entorno.plantilla",
        "comun.sh",
    }


@pytest.mark.parametrize("ruta", SCRIPTS, ids=lambda ruta: ruta.name)
def test_bat_con_saltos_de_linea_de_windows(ruta: Path) -> None:
    """Con saltos de línea de Unix, cmd pierde la primera letra de cada línea
    («itle», «cho») y el script no arranca. Pasó con iniciar.bat al editarlo."""
    contenido = ruta.read_bytes()
    assert contenido.count(b"\n") == contenido.count(b"\r\n")


@pytest.mark.parametrize("ruta", SCRIPTS, ids=lambda ruta: ruta.name)
def test_bat_solo_ascii(ruta: Path) -> None:
    """Sin acentos: cmd los interpreta según la página de códigos del equipo."""
    assert ruta.read_bytes().isascii()


@pytest.mark.parametrize("ruta", ARCHIVOS_UNIX, ids=lambda ruta: ruta.name)
def test_sh_y_plantillas_con_saltos_de_unix(ruta: Path) -> None:
    """Con saltos de Windows, bash falla con un «$'\\r': command not found» que
    nadie entiende, y systemd lee «cruce\\r» como nombre de usuario. La marca de
    orden de bytes deja el «#!» y la primera línea ilegibles."""
    contenido = ruta.read_bytes()
    assert b"\r" not in contenido
    assert not contenido.startswith(b"\xef\xbb\xbf")
    contenido.decode("utf-8")  # acentos sí, pero en UTF-8


@pytest.mark.parametrize("ruta", SCRIPTS_SH, ids=lambda ruta: ruta.name)
def test_sh_con_modo_estricto(ruta: Path) -> None:
    """Sin él, un paso que falla deja seguir al siguiente sobre algo a medias."""
    assert "set -euo pipefail" in _lineas_de_codigo(_texto(ruta))[:5]


@pytest.mark.parametrize("ruta", SCRIPTS_SH, ids=lambda ruta: ruta.name)
def test_sh_sin_comillas_simples_partidas(ruta: Path) -> None:
    """Entre comillas simples, la barra del final de línea no une las líneas: sale
    tal cual en el mensaje («avise a quien preparó el \\»). Pasó en actualizar.sh."""
    for linea in _texto(ruta).splitlines():
        if linea.rstrip().endswith("\\") and not linea.strip().startswith("#"):
            # Una comilla simple sin cerrar en una línea que sigue en la siguiente.
            sin_dobles = re.sub(r'"[^"]*"', "", linea)
            assert sin_dobles.count("'") % 2 == 0, linea


@pytest.mark.parametrize(
    "ruta", sorted(p for p in DESPLIEGUE.glob("*") if p.is_file()), ids=lambda ruta: ruta.name
)
def test_plantillas_solo_con_sus_marcadores(ruta: Path) -> None:
    encontrados = set(re.findall(r"@@[A-Z_]+@@", _texto(ruta)))
    assert encontrados == MARCADORES.get(ruta.name, set())


def test_instalar_sustituye_todos_los_marcadores() -> None:
    # El Caddyfile lo generan instalar.sh y actualizar.sh con la función de comun.sh.
    instalar = _texto(CARPETA_SCRIPTS / "instalar.sh") + _texto(DESPLIEGUE / "comun.sh")
    for marcadores in MARCADORES.values():
        for marcador in marcadores:
            assert marcador in instalar


def test_caddy_redirige_todo_lo_que_no_es_el_certificado() -> None:
    """Review Focus 1: por HTTP sólo el certificado; nunca la aplicación."""
    texto = _texto(DESPLIEGUE / "Caddyfile.plantilla")
    bloques = _bloques_caddy(texto)
    assert set(bloques) == {"", "https://@@IP@@", "http://@@IP@@"}

    globales = bloques[""]
    assert "skip_install_trust" in globales
    # La API de serie (localhost:2019) chocaría con la del Caddy del sistema.
    assert "admin off" in globales
    # Los PCs entran por IP y no mandan SNI: sin esto Caddy no sabría qué certificado dar.
    assert "default_sni @@IP@@" in globales

    http = bloques["http://@@IP@@"]
    # Dentro del bloque http no hay nada fuera de «bind» y los dos handle: sin
    # «sueltas», cualquier otra directiva suelta hace fallar a _subbloques.
    assert http[0] == "bind @@IP@@"
    manejadores = _subbloques(http[1:])
    assert set(manejadores) == {"handle /certificado-oficina.crt", "handle"}
    assert [linea for linea in http if linea.startswith("handle")] == [
        "handle /certificado-oficina.crt {",
        "handle {",
    ]
    certificado = manejadores["handle /certificado-oficina.crt"]
    assert "root * /var/lib/cruce_fuzzy/publico" in certificado
    assert "file_server" in certificado
    assert [linea.split()[:2] for linea in manejadores["handle"]] == [
        ["redir", "https://{host}{uri}"]
    ]
    assert not any("reverse_proxy" in linea for linea in http)

    https = bloques["https://@@IP@@"]
    assert "tls internal" in https
    assert any(linea.startswith("reverse_proxy 127.0.0.1:8000") for linea in https)
    assert any(linea.startswith("max_size @@MAX_SUBIDA_MB@@") for linea in https)
    # La aplicación compara el Host con hosts_permitidos: Caddy debe conservarlo.
    assert not any("header_up" in linea and "Host" in linea for linea in https)
    # Se comprime la interfaz y nunca /api (BREACH: datos y secretos en la misma
    # respuesta comprimida); en el sitio de http no hay nada que comprimir.
    assert "@interfaz not path /api /api/*" in https
    assert "encode @interfaz zstd gzip" in https
    assert [linea for linea in https if linea.startswith("encode")] == [
        "encode @interfaz zstd gzip"
    ]
    assert not any(linea.startswith("encode") for linea in http)

    # Los dos sitios escuchan sólo en la IP de la oficina: sin «bind», Caddy abre el
    # 80 y el 443 en todas las direcciones y no arranca si otro programa usa uno en
    # otra (pasó en la primera Pi real: «tailscale serve» tenía el 443 en la suya).
    for sitio in (https, http):
        assert [linea for linea in sitio if linea.split()[0] == "bind"] == ["bind @@IP@@"]

    # Sin registro de accesos (ninguna directiva «log» en los sitios) y sin el de
    # errores de las peticiones: en un 502 lleva la dirección, con el
    # identificador de sesión. El único «log» es el que quita ese registro.
    assert [linea for linea in _lineas_de_codigo(texto) if linea.split()[0] == "log"] == [
        "log default {"
    ]
    assert _subbloques(globales, sueltas=True)["log default"] == ["exclude http.log.error"]


def test_servicio_como_dice_la_spec() -> None:
    lineas = _lineas_de_codigo(_texto(DESPLIEGUE / "cruce-fuzzy.service"))
    for esperada in (
        "User=cruce",
        "EnvironmentFile=/etc/cruce_fuzzy/entorno",
        "WorkingDirectory=/opt/cruce_fuzzy/backend",
        "Restart=on-failure",
        "ProtectSystem=strict",
        "ProtectHome=yes",
        "ReadWritePaths=/var/lib/cruce_fuzzy",
        "PrivateTmp=yes",
        "NoNewPrivileges=yes",
        "MemoryMax=6G",
        # Por encima de lo que espera la cola de apuntes al parar (SEGUNDOS_CERRAR_COLA).
        "TimeoutStopSec=90",
        # Las subidas grandes van a un temporal: en disco, no en el /tmp en RAM.
        "Environment=TMPDIR=/var/lib/cruce_fuzzy/tmp",
        "After=network-online.target",
        "WantedBy=multi-user.target",
    ):
        assert esperada in lineas
    assert actividad.SEGUNDOS_CERRAR_COLA < 90
    (arranque,) = [linea for linea in lineas if linea.startswith("ExecStart=")]
    assert arranque.startswith("ExecStart=/opt/cruce_fuzzy/venv/bin/python -m uvicorn main:app ")
    argumentos = arranque.split()
    for par in (
        ["--host", "127.0.0.1"],
        ["--port", "8000"],
        ["--workers", "1"],
        ["--forwarded-allow-ips", "127.0.0.1"],
    ):
        i = argumentos.index(par[0])
        assert argumentos[i : i + 2] == par
    assert "--proxy-headers" in argumentos


def test_unidad_del_caddy_propio() -> None:
    """Un Caddy aparte del caddy.service del sistema, que puede ser de otro proyecto
    (en la primera Pi real servía a otro proyecto): su configuración y su autoridad, propias.
    Con un usuario efímero (DynamicUser), no «caddy»: con él, el Caddy del sistema podía
    leer la clave privada de la autoridad en la que confían los PCs."""
    lineas = _lineas_de_codigo(_texto(DESPLIEGUE / "cruce-fuzzy-caddy.service"))
    for esperada in (
        "Type=notify",
        "DynamicUser=yes",
        "Environment=XDG_DATA_HOME=/var/lib/cruce_fuzzy-caddy",
        "Environment=XDG_CONFIG_HOME=/var/lib/cruce_fuzzy-caddy/config",
        # Con DynamicUser no hay carpeta personal y Caddy no arranca sin HOME (en la Pi
        # real: «Error obtaining home directory»).
        "Environment=HOME=/var/lib/cruce_fuzzy-caddy",
        "StateDirectory=cruce_fuzzy-caddy",
        "StateDirectoryMode=0700",
        "AmbientCapabilities=CAP_NET_BIND_SERVICE",
        # Con «bind», si la IP aún no está al arrancar, Caddy falla: que lo reintente.
        "Restart=on-failure",
        "RestartSec=5s",
        "After=network-online.target",
        "WantedBy=multi-user.target",
    ):
        assert esperada in lineas
    (arranque,) = [linea for linea in lineas if linea.startswith("ExecStart=")]
    assert arranque == (
        "ExecStart=/usr/bin/caddy run --config /etc/cruce_fuzzy-caddy/Caddyfile --adapter caddyfile"
    )
    assert not any("/etc/caddy" in linea for linea in lineas)
    # Sin usuario fijo, y sin rebajar lo que DynamicUser implica (ProtectSystem=strict,
    # ProtectHome=read-only, PrivateTmp, NoNewPrivileges, RemoveIPC, RestrictSUIDSGID).
    assert not any(re.match(r"(User|Group)=", linea) for linea in lineas)
    rebajas = re.compile(
        r"(ProtectSystem=(no|false|yes|true|full)|ProtectHome=(no|false)"
        r"|PrivateTmp=(no|false)|NoNewPrivileges=(no|false)|RemoveIPC=(no|false)"
        r"|RestrictSUIDSGID=(no|false)|ReadWritePaths=)$"
    )
    assert not any(rebajas.match(linea) for linea in lineas), lineas
    # Ninguna unidad de despliegue/ corre como el usuario caddy, el del Caddy del sistema.
    for unidad in sorted(DESPLIEGUE.glob("*.service")):
        for linea in _lineas_de_codigo(_texto(unidad)):
            assert not re.match(r"(User|Group)=caddy$", linea), (unidad.name, linea)

    comun = _lineas_de_codigo(_texto(DESPLIEGUE / "comun.sh"))
    assert "SERVICIO_CADDY=cruce-fuzzy-caddy.service" in comun
    assert "CADDYFILE=$DIR_AJUSTES_CADDY/Caddyfile" in comun
    assert "DIR_AJUSTES_CADDY=/etc/cruce_fuzzy-caddy" in comun
    # La raíz, bajo el XDG_DATA_HOME de la unidad (el enlace a la carpeta privada).
    assert "RAIZ_CADDY=/var/lib/cruce_fuzzy-caddy/caddy/pki/authorities/local/root.crt" in comun
    assert "DIR_ESTADO_CADDY_PRIVADO=/var/lib/private/cruce_fuzzy-caddy" in comun
    # Se instala con las demás unidades.
    assert '"$SERVICIO_CADDY"; do' in comun


def test_nunca_se_escribe_el_caddy_del_sistema() -> None:
    """El Caddyfile del sistema puede ser de otro proyecto: no se escribe; sólo se
    devuelve la de serie que guardó una versión anterior. Y caddy.service sólo se para
    si es el de serie, con la huella que dpkg guarda de su Caddyfile."""
    comun = _texto(DESPLIEGUE / "comun.sh")
    codigo = _lineas_de_codigo(comun)
    escrituras = [
        linea
        for linea in codigo
        if re.search(r"(install|cp|mv|sed -i|>)\s.*(/etc/caddy|CADDYFILE_SISTEMA)", linea)
    ]
    assert escrituras == ['mv -f -- "$CADDYFILE_SISTEMA.original" "$CADDYFILE_SISTEMA" || return 1']
    assert "CADDYFILE_SISTEMA=/etc/caddy/Caddyfile" in codigo
    assert 'install -m 644 -o root -g root "$temporal" "$CADDYFILE"' in comun
    assert "dpkg-query -W -f='${Conffiles}\\n' caddy" in comun
    # Parar el del sistema va después de mirar si es de otro proyecto.
    funcion = comun[comun.index("apartar_caddy_del_sistema() {") :]
    funcion = funcion[: funcion.index("\n}\n")]
    assert funcion.index("caddy_del_sistema_es_de_serie") < funcion.index(
        "systemctl disable --now caddy.service"
    )
    assert "sirve a otro proyecto" in funcion

    # instalar y actualizar lo apartan antes de arrancar el propio, y nunca tocan
    # caddy.service por su cuenta.
    for nombre in ("instalar.sh", "actualizar.sh"):
        texto = "\n".join(_lineas_de_codigo(_texto(CARPETA_SCRIPTS / nombre)))
        assert texto.index("apartar_caddy_del_sistema") < texto.index('"$SERVICIO_CADDY"')
        assert "caddy.service" not in texto
    assert "caddy.service" not in "\n".join(
        _lineas_de_codigo(_texto(CARPETA_SCRIPTS / "comprobar.sh"))
    )


# La primera línea del Caddyfile que escribía en /etc/caddy la versión de antes del Caddy
# propio (anterior al primer commit; está en la copia de entonces del proyecto).
_MARCA_CADDYFILE_ANTIGUO = "# Configuración de Caddy para CRUCE_FUZZY. instalar.sh la escribe en"


def test_el_caddyfile_antiguo_se_reconoce_por_su_primera_linea_exacta() -> None:
    """Un Caddyfile de otro proyecto que mencione CRUCE_FUZZY (aunque sea en un
    comentario) no es nuestro: si contara, el instalador pararía y desactivaría su Caddy,
    y lo cambiaría por un Caddyfile.original. Sólo la primera línea entera que escribía
    la versión anterior."""
    comun = _comun()
    assert f"MARCA_CADDYFILE_ANTIGUO='{_MARCA_CADDYFILE_ANTIGUO}'" in comun
    marca = _cuerpo_funcion(comun, "caddyfile_del_sistema_es_el_antiguo")
    assert 'primera="$(head -n 1 -- "$CADDYFILE_SISTEMA" 2>/dev/null)" || return 1' in marca
    assert '[ "$primera" = "$MARCA_CADDYFILE_ANTIGUO" ]' in marca
    de_serie = _cuerpo_funcion(comun, "caddy_del_sistema_es_de_serie")
    apartar = _cuerpo_funcion(comun, "apartar_caddy_del_sistema")
    assert "caddyfile_del_sistema_es_el_antiguo && return 0" in de_serie
    assert any(
        linea.startswith("if caddyfile_del_sistema_es_el_antiguo && [ -f ") for linea in apartar
    )
    # Ninguna búsqueda de la palabra suelta, en ningún script.
    for ruta in SCRIPTS_SH:
        for linea in _lineas_de_codigo(_texto(ruta)):
            assert not re.search(r"grep\s[^|]*CRUCE_FUZZY", linea), (ruta.name, linea)


def _bash() -> str | None:
    """El bash de Git en Windows (el del PATH puede ser el de WSL) o el del sistema."""
    de_git = Path(r"C:\Program Files\Git\bin\bash.exe")
    if de_git.is_file():
        return str(de_git)
    return shutil.which("bash")


@pytest.mark.parametrize(
    ("contenido", "es_nuestro"),
    [
        pytest.param(
            _MARCA_CADDYFILE_ANTIGUO + "\n# /etc/caddy/Caddyfile\n:80 {\n}\n", True, id="antiguo"
        ),
        pytest.param(_MARCA_CADDYFILE_ANTIGUO + "\n", True, id="solo-la-marca"),
        pytest.param(
            "# Otro proyecto. Antes aquí estaba CRUCE_FUZZY.\n:8080 {\n}\n", False, id="la-cita"
        ),
        pytest.param(
            ":8080 {\n}\n" + _MARCA_CADDYFILE_ANTIGUO + "\n", False, id="marca-no-al-principio"
        ),
        pytest.param(_MARCA_CADDYFILE_ANTIGUO + " y más\n", False, id="marca-alargada"),
        pytest.param("  " + _MARCA_CADDYFILE_ANTIGUO + "\n", False, id="marca-sangrada"),
        pytest.param("# Configuración de Caddy para CRUCE_FUZZY\n", False, id="marca-cortada"),
        pytest.param("", False, id="vacio"),
    ],
)
def test_caddyfile_del_sistema_es_el_antiguo_de_verdad(
    tmp_path: Path, contenido: str, es_nuestro: bool
) -> None:
    """La función de comun.sh, ejecutada con bash sobre un Caddyfile de prueba."""
    bash = _bash()
    if bash is None:
        pytest.skip("no hay bash en este equipo")
    comun = _comun()
    (definicion,) = [linea for linea in comun if linea.startswith("MARCA_CADDYFILE_ANTIGUO=")]
    funcion = "\n".join(_cuerpo_funcion(comun, "caddyfile_del_sistema_es_el_antiguo"))
    caddyfile = tmp_path / "Caddyfile"
    caddyfile.write_bytes(contenido.encode("utf-8"))
    guion = tmp_path / "prueba.sh"
    guion.write_bytes(
        (
            f"set -euo pipefail\n{definicion}\n{funcion}\n"
            'CADDYFILE_SISTEMA="$1"\n'
            "if caddyfile_del_sistema_es_el_antiguo; then echo si; else echo no; fi\n"
        ).encode()
    )
    resultado = subprocess.run(
        [bash, guion.as_posix(), caddyfile.as_posix()], capture_output=True, check=False
    )
    assert resultado.returncode == 0, resultado.stderr
    assert resultado.stdout.decode().strip() == ("si" if es_nuestro else "no")


def test_ninguna_orden_comparte_la_terminal_de_root() -> None:
    """Un proceso sin privilegios con la terminal de root se puede espiar: con ptrace
    (desde otro proceso del mismo usuario, el servicio) y TIOCSTI, leer lo que se teclea
    o escribir en el shell de root. «runuser -u» no abre otra sesión. Todo pasa por
    como_usuario: con terminal, --pty; sin ella, otra sesión y tuberías."""
    comun = _comun()
    cuerpo = _cuerpo_funcion(comun, "como_usuario")
    assert "set -o pipefail" in cuerpo
    assert "if [ -t 0 ] && [ -t 1 ]; then" in cuerpo
    assert 'runuser --pty -u "$usuario" -- "$@"' in cuerpo
    assert (
        '{ setsid --wait runuser -u "$usuario" -- "$@" </dev/null 2>&1 1>&3 3>&- \\ '
        "| cat >&2 3>&-; } 3>&1 | cat"
    ) in " ".join(cuerpo)
    # runuser sólo ahí, en ningún otro sitio de ningún script.
    for ruta in SCRIPTS_SH:
        lineas = _codigo(ruta)
        dentro: set[int] = set()
        if ruta.name == "comun.sh":
            inicio = lineas.index("como_usuario() {")
            dentro = set(range(inicio, lineas.index("}", inicio)))
        for i, linea in enumerate(lineas):
            if re.search(r"\brunuser\b", linea):
                assert i in dentro, (ruta.name, linea)
    como_cruce = " ".join(_cuerpo_funcion(comun, "como_cruce"))
    assert 'como_usuario "$USUARIO_SERVICIO" env PYTHONDONTWRITEBYTECODE=1 ' in como_cruce


def test_como_usuario_sin_terminal_conserva_salidas_y_estado(tmp_path: Path) -> None:
    """La rama sin terminal, con bash de verdad (runuser y setsid simulados, sin cambiar
    de usuario): la salida normal y la de errores llegan cada una a su sitio, sin \\r; la
    entrada es /dev/null y el estado es el de la orden."""
    bash = _bash()
    if bash is None:
        pytest.skip("no hay bash en este equipo")
    funcion = "\n".join(_cuerpo_funcion(_comun(), "como_usuario"))
    guion = tmp_path / "prueba.sh"
    orden = "read -r x || echo vacia; echo normal; echo errores >&2; exit 3"
    guion.write_bytes(
        (
            "set -euo pipefail\n"
            # runuser -u USUARIO -- ORDEN... y setsid --wait ORDEN...
            'runuser() { shift 3; "$@"; }\n'
            'setsid() { shift; "$@"; }\n'
            f"{funcion}\n"
            "estado=0\n"
            f'salida="$(como_usuario nadie sh -c \'{orden}\' 2>"$1")" || estado=$?\n'
            'printf "%s|%s" "$salida" "$estado"\n'
        ).encode()
    )
    errores = tmp_path / "errores.txt"
    resultado = subprocess.run(
        [bash, guion.as_posix(), errores.as_posix()],
        input=b"no se debe leer\n",
        capture_output=True,
        check=False,
    )
    assert resultado.returncode == 0, resultado.stderr
    assert resultado.stdout == b"vacia\nnormal|3"
    assert errores.read_bytes() == b"errores\n"


def test_instalar_y_actualizar_avisan_si_la_autoridad_cambio() -> None:
    """Al pasar la unidad de Caddy a DynamicUser, systemd mueve su carpeta a la privada:
    la autoridad es la misma. Si aun así fuera otra, los PCs dejarían de confiar en el
    https: que se vea con las dos huellas, antes de publicar la nueva."""
    aviso = " ".join(_cuerpo_funcion(_comun(), "avisar_si_cambio_la_autoridad"))
    assert 'cmp -s "$RAIZ_CADDY" "$CERTIFICADO_PUBLICO" && return 0' in aviso
    assert 'huella_certificado "$CERTIFICADO_PUBLICO"' in aviso
    instalar = _lineas_de_codigo(_texto(CARPETA_SCRIPTS / "instalar.sh"))
    i = instalar.index("avisar_si_cambio_la_autoridad")
    assert instalar[i + 1] == 'install -m 644 -o root -g root "$RAIZ_CADDY" "$CERTIFICADO_PUBLICO"'
    assert "avisar_si_cambio_la_autoridad" in _lineas_de_codigo(
        _texto(CARPETA_SCRIPTS / "actualizar.sh")
    )
    comprobar = _lineas_de_codigo(_texto(CARPETA_SCRIPTS / "comprobar.sh"))
    assert 'if [ -L "$DIR_ESTADO_CADDY" ] && [ -d "$DIR_ESTADO_CADDY_PRIVADO" ]; then' in comprobar


def _awk() -> str | None:
    """El awk del sistema o, en Windows, el que trae Git (no suele estar en el PATH)."""
    encontrado = shutil.which("awk")
    if encontrado:
        return encontrado
    de_git = Path(r"C:\Program Files\Git\usr\bin\awk.exe")
    return str(de_git) if de_git.is_file() else None


_CABECERA_UFW = """Status: active
Logging: on (low)
Default: deny (incoming), allow (outgoing), deny (routed)
New profiles: skip

To                         Action      From
--                         ------      ----
"""
# Las reglas de la primera Pi real (Tailscale y otro proyecto), sin la de CRUCE_FUZZY.
_REGLAS_PI_REAL = """\
Anywhere on tailscale0     ALLOW IN    Anywhere                   # Tailscale (dispositivos)
41641/udp                  ALLOW IN    Anywhere                   # Tailscale conexiones directas
8080/tcp                   ALLOW IN    192.168.1.0/24             # otro servicio desde la LAN
Anywhere (v6) on tailscale0 ALLOW IN    Anywhere (v6)              # Tailscale (dispositivos)
41641/udp (v6)             ALLOW IN    Anywhere (v6)              # Tailscale conexiones directas
"""


@pytest.mark.parametrize(
    ("reglas", "permitidos"),
    [
        pytest.param(_REGLAS_PI_REAL, set(), id="pi-real-sin-la-regla"),
        pytest.param(
            _REGLAS_PI_REAL + "192.168.1.50 80,443/tcp    ALLOW IN    192.168.1.0/24   # CRUCE\n",
            {80, 443},
            id="pi-real-con-la-regla",
        ),
        pytest.param("", set(), id="sin-reglas"),
        pytest.param(
            "80/tcp     ALLOW IN    Anywhere\n443        ALLOW IN    Anywhere\n",
            {80, 443},
            id="sueltas",
        ),
        pytest.param("1:1000/tcp    ALLOW IN    Anywhere\n", {80, 443}, id="rango"),
        pytest.param("Anywhere    ALLOW IN    192.168.1.0/24\n", {80, 443}, id="todo-desde-la-red"),
        pytest.param("Anywhere on wlan0    ALLOW IN    Anywhere\n", {80, 443}, id="su-interfaz"),
        pytest.param("Anywhere on eth1    ALLOW IN    Anywhere\n", set(), id="otra-interfaz"),
        pytest.param("80,443/udp    ALLOW IN    Anywhere\n", set(), id="udp"),
        pytest.param("8443/tcp    ALLOW IN    Anywhere\n", set(), id="8443-no-es-443"),
        pytest.param("WWW Full    ALLOW IN    Anywhere\n", set(), id="perfil-no-cuenta"),
        pytest.param("80,443/tcp (v6)    ALLOW IN    Anywhere (v6)\n", set(), id="solo-v6"),
        pytest.param("80/tcp    DENY IN    Anywhere\n", set(), id="deny"),
    ],
)
def test_ufw_permite_puerto(reglas: str, permitidos: set[int]) -> None:
    """El awk que lee «ufw status» (comun.sh), ejecutado de verdad: sin la regla, en la
    primera Pi real los PCs no llegaban y comprobar.sh, desde la propia Pi, decía que sí."""
    awk = _awk()
    if awk is None:
        pytest.skip("no hay awk en este equipo")
    comun = _texto(DESPLIEGUE / "comun.sh")
    funcion = comun[comun.index("ufw_permite_puerto() {") :]
    inicio = funcion.index('awk -v p="$1" -v interfaz="$2" \'') + len(
        'awk -v p="$1" -v interfaz="$2" \''
    )
    programa = funcion[inicio : funcion.index("\n    '\n", inicio)]
    for puerto in (80, 443):
        resultado = subprocess.run(
            [awk, "-v", f"p={puerto}", "-v", "interfaz=wlan0", programa],
            input=_CABECERA_UFW + reglas,
            capture_output=True,
            text=True,
            check=False,
        )
        assert resultado.stderr == ""
        assert (resultado.returncode == 0) == (puerto in permitidos), (puerto, reglas)


def test_el_cortafuegos_se_avisa_y_no_se_toca() -> None:
    """Instalar avisa (no falla: la aplicación responde) y comprobar.sh lo marca [MAL];
    ninguno cambia el cortafuegos, que es de quien administra la Raspberry."""
    comun = _texto(DESPLIEGUE / "comun.sh")
    assert "LC_ALL=C ufw status verbose" in comun
    assert "grep -qE '(deny|reject) \\(incoming\\)'" in comun
    assert "port 80,443 comment 'CRUCE_FUZZY'" in comun

    instalar = _lineas_de_codigo(_texto(CARPETA_SCRIPTS / "instalar.sh"))
    i = instalar.index('cerrados_ufw="$(puertos_cerrados_por_ufw "$ip")"')
    assert instalar.index('if ! esperar_salud "$ip" 60; then') < i
    assert instalar[i + 2] == 'aviso "$(texto_ufw_cerrado "$ip" "$cerrados_ufw")"'

    comprobar = _lineas_de_codigo(_texto(CARPETA_SCRIPTS / "comprobar.sh"))
    assert 'mal "$(texto_ufw_cerrado "$ip" "$cerrados_ufw")"' in comprobar

    for ruta in [
        CARPETA_SCRIPTS / "instalar.sh",
        CARPETA_SCRIPTS / "comprobar.sh",
        CARPETA_SCRIPTS / "actualizar.sh",
    ]:
        codigo = "\n".join(_lineas_de_codigo(_texto(ruta)))
        assert not re.search(r"\bufw (allow|deny|enable|disable|delete|reset|insert)\b", codigo)
    # En comun.sh sólo aparece «ufw allow» dentro del texto del aviso.
    assert [
        linea for linea in _lineas_de_codigo(comun) if re.search(r"\bufw (allow|enable)\b", linea)
    ] == [
        "sudo ufw allow proto tcp from ${red:-RED-DE-LA-OFICINA} to $1 port 80,443 comment "
        "'CRUCE_FUZZY' \\"
    ]


def test_unidad_del_tunel() -> None:
    texto = _texto(DESPLIEGUE / "cruce-fuzzy-tunel.service")
    lineas = _lineas_de_codigo(texto)
    carga = "LoadCredential=tunel:/etc/cruce_fuzzy/tunel.token"
    arranque = (
        "ExecStart=/usr/bin/cloudflared --no-autoupdate --loglevel warn "
        "--metrics 127.0.0.1:20250 tunnel run --post-quantum "
        "--token-file ${CREDENTIALS_DIRECTORY}/tunel"
    )
    for esperada in (
        carga,
        arranque,
        "DynamicUser=yes",
        "NoNewPrivileges=yes",
        "ProtectSystem=strict",
        "ProtectHome=yes",
        "PrivateTmp=yes",
        "After=network-online.target",
        "Wants=network-online.target",
        "Restart=on-failure",
        "RestartSec=5",
        "WantedBy=multi-user.target",
    ):
        assert esperada in lineas
    # El túnel no depende de la aplicación (spec §6.3): si ésta cae, Cloudflare
    # responde «no disponible» y el túnel sigue.
    assert "Requires=cruce-fuzzy" not in texto
    assert "BindsTo=" not in texto
    # La palabra sólo aparece donde hace falta (ni siquiera en un comentario).
    assert [linea for linea in texto.splitlines() if "token" in linea.lower()] == [
        carga,
        arranque,
    ]
    # Las métricas (y su /ready) sólo en el propio equipo, nunca hacia la red.
    assert re.findall(r"--metrics\s+(\S+)", texto) == ["127.0.0.1:20250"]
    # Lo que no aparece en la línea de órdenes es el valor de la credencial, no su ruta
    # (la ruta sí está en ExecStart).
    comentarios = " ".join(
        linea.lstrip("# ").strip() for linea in texto.splitlines() if linea.startswith("#")
    )
    assert "su valor no aparece en la línea de órdenes" in comentarios


def test_actualizaciones_automaticas() -> None:
    def sin_comentarios(nombre: str) -> list[str]:
        return [
            linea.strip()
            for linea in _texto(DESPLIEGUE / nombre).splitlines()
            if linea.strip() and not linea.strip().startswith("//")
        ]

    reglas = sin_comentarios("52cruce-fuzzy-actualizaciones")
    assert 'Unattended-Upgrade::Automatic-Reboot "true";' in reglas
    assert 'Unattended-Upgrade::Automatic-Reboot-Time "04:00";' in reglas
    inicio = reglas.index("Unattended-Upgrade::Origins-Pattern {")
    bloque = reglas[inicio : reglas.index("};", inicio)]
    assert '"site=pkg.cloudflare.com";' in bloque
    # El Caddy poscuántico viene de los backports de Debian: sin esto se quedaría en la
    # versión con que se instaló, sin sus correcciones de seguridad.
    assert (
        '"origin=Debian Backports,codename=${distro_codename}-backports,label=Debian Backports";'
        in bloque
    )
    periodico = sin_comentarios("20cruce-fuzzy-periodico")
    assert 'APT::Periodic::Update-Package-Lists "1";' in periodico
    assert 'APT::Periodic::Unattended-Upgrade "1";' in periodico
    # Los copia instalar.sh, no actualizar.sh: el comentario no debe decir lo contrario.
    for nombre in ("20cruce-fuzzy-periodico", "52cruce-fuzzy-actualizaciones"):
        assert "instalar.sh lo vuelve a copiar (actualizar.sh no)" in _texto(DESPLIEGUE / nombre)


def test_servicio_de_respaldo() -> None:
    lineas = _lineas_de_codigo(_texto(DESPLIEGUE / "cruce-fuzzy-respaldo.service"))
    for esperada in (
        "Type=oneshot",
        "User=cruce",
        "EnvironmentFile=/etc/cruce_fuzzy/entorno",
        "WorkingDirectory=/opt/cruce_fuzzy/backend",
        "ProtectSystem=strict",
        "ReadWritePaths=/var/lib/cruce_fuzzy",
        "ExecStart=/opt/cruce_fuzzy/venv/bin/python -m herramientas.respaldo "
        "--carpeta /var/lib/cruce_fuzzy/respaldos",
    ):
        assert esperada in lineas


def test_temporizador_diario_y_persistente() -> None:
    lineas = _lineas_de_codigo(_texto(DESPLIEGUE / "cruce-fuzzy-respaldo.timer"))
    assert "OnCalendar=daily" in lineas
    assert "Persistent=true" in lineas
    assert "WantedBy=timers.target" in lineas


def test_entorno_activa_el_control() -> None:
    lineas = _lineas_de_codigo(_texto(DESPLIEGUE / "entorno.plantilla"))
    assert "CRUCE_AUTENTICACION_ACTIVADA=true" in lineas
    assert "CRUCE_COOKIE_SEGURA=true" in lineas
    assert "CRUCE_DIRECTORIO_DATOS=/var/lib/cruce_fuzzy/datos" in lineas
    assert "CRUCE_DIRECTORIO_TEMPORAL=/var/lib/cruce_fuzzy/temporal" in lineas
    # Entre comillas simples: sin ellas, systemd quita las dobles de dentro como
    # haría el intérprete de órdenes, y la lista JSON llega rota a la aplicación.
    assert 'CRUCE_HOSTS_PERMITIDOS=\'["@@IP@@","127.0.0.1","localhost"]\'' in lineas


def test_instalar_no_pisa_lo_existente() -> None:
    """Review Focus 3: volver a instalar no reescribe los ajustes, no crea otro
    administrador y no borra nada de los datos."""
    lineas = _texto(CARPETA_SCRIPTS / "instalar.sh").splitlines()
    codigo = [linea for linea in lineas if not linea.strip().startswith("#")]

    # El entorno se escribe sólo si no existe: todo uso de su plantilla, dentro del if.
    bloque_entorno = _bloque_if(codigo, "if [ ! -f /etc/cruce_fuzzy/entorno ]")
    usos_plantilla = [linea for linea in codigo if "entorno.plantilla" in linea]
    assert usos_plantilla
    assert all(linea in bloque_entorno for linea in usos_plantilla)

    # crear-administrador sólo tras preguntar a la base si ya hay uno.
    texto = "\n".join(codigo)
    assert ".hay_administrador()" in texto
    bloque_admin = _bloque_if(codigo, 'if [ "$administrador" = "no" ]')
    usos_crear = [linea for linea in codigo if "crear-administrador" in linea]
    assert usos_crear
    assert all(linea in bloque_admin for linea in usos_crear)
    consulta = codigo.index(next(linea for linea in codigo if "consultar_administrador)" in linea))
    assert consulta < codigo.index(bloque_admin[0])

    # Nada se borra en los datos ni en los ajustes.
    for linea in codigo:
        if re.search(r"\brm\b", linea):
            assert not re.search(r"/var/lib|/etc/cruce_fuzzy|DIR_VAR|DIR_DATOS|ENTORNO", linea)


def test_instalar_cortada_a_medias_pone_el_codigo_nuevo() -> None:
    """Una instalación cortada con el entorno de Python completo pero sin el servicio no
    cuenta como hecha: al repetirla con otro .zip se copia el código de este paquete
    (antes se daba por instalada y seguía con el viejo). El entorno sólo se aprovecha si
    es de la misma lista de bibliotecas, y después se comprueba con pip check."""
    codigo = _lineas_de_codigo(_texto(CARPETA_SCRIPTS / "instalar.sh"))
    texto = "\n".join(codigo)
    assert (
        'if [ -f "$DIR_CODIGO/venv/$MARCA_VENV" ] && [ -f "$DIR_UNIDADES/$SERVICIO" ]; then'
        in codigo
    )
    assert 'elif [ -e "$DIR_CODIGO" ]; then' in codigo
    assert 'cmp -s "$DIR_CODIGO/venv/$MARCA_VENV" "$ORIGEN/$LISTA_LINUX"; then' in texto
    apartar = codigo.index('mv -- "$DIR_CODIGO/venv" "$entorno_aparte"')
    borrar = codigo.index('rm -rf -- "$DIR_CODIGO"', apartar)
    copiar = next(i for i, linea in enumerate(codigo) if 'copiar_codigo "$ORIGEN"' in linea)
    devolver = codigo.index('mv -- "$entorno_aparte" "$DIR_CODIGO/venv"')
    assert apartar < borrar < copiar < devolver
    assert codigo[devolver + 1].startswith('if ! "$DIR_CODIGO/venv/bin/python" -m pip check')
    assert 'instalar_entorno_python "$DIR_CODIGO"' in codigo


def test_comun_avisa_en_espanol_de_cualquier_fallo() -> None:
    """Una orden sin comprobar que falla no debe acabar con el mensaje en inglés
    de la herramienta y nada más: el trap ERR dice qué hacer."""
    lineas = _lineas_de_codigo(_texto(DESPLIEGUE / "comun.sh"))
    assert "set -E" in lineas[:5]
    assert any(linea.startswith("trap ") and linea.endswith(" ERR") for linea in lineas)
    texto = _texto(DESPLIEGUE / "comun.sh")
    assert "se interrumpió en la línea" in texto
    assert "vuelva a ejecutar: sudo bash" in texto


def test_como_cruce_se_detiene_si_falta_el_entorno_o_la_carpeta() -> None:
    """Se usa en «if !» y «||», donde ni set -e ni el trap ERR actúan: un entorno que
    no se puede leer o una carpeta que no existe deben parar a mano."""
    cuerpo = [
        linea.strip() for linea in _cuerpo_funcion(_codigo(DESPLIEGUE / "comun.sh"), "como_cruce")
    ]
    assert '. "$ARCHIVO_ENTORNO" || exit 1' in cuerpo
    assert 'cd "$DIR_CODIGO/backend" || exit 1' in cuerpo


def test_comprobar_sistema_avisa_si_la_zona_horaria_es_utc() -> None:
    """El registro de actividad muestra y filtra los días con la hora del servidor: una
    Raspberry recién instalada suele estar en UTC, y los días saldrían corridos seis
    horas. Es un aviso con la orden para cambiarla, no una razón para no instalar."""
    cuerpo = _cuerpo_funcion(_codigo(DESPLIEGUE / "comun.sh"), "comprobar_sistema")
    lineas = [linea.strip() for linea in cuerpo]
    assert 'zona="$(timedatectl show -p Timezone --value 2>/dev/null || true)"' in lineas
    inicio = lineas.index('case "$zona" in')
    fin = lineas.index("esac", inicio)
    bloque = lineas[inicio:fin]
    patrones = bloque[1].removesuffix(")").split(" | ")
    assert {"UTC", "Etc/UTC", "Etc/UCT", "Universal", "Etc/Universal"} <= set(patrones)
    texto = "\n".join(bloque)
    assert any(linea.startswith("aviso ") for linea in bloque)
    assert "fallar" not in texto
    assert "sudo timedatectl set-timezone America/Mexico_City" in texto
    assert "Se sigue." in texto


def test_instalar_detalles_del_sistema() -> None:
    codigo = _lineas_de_codigo(_texto(CARPETA_SCRIPTS / "instalar.sh"))
    # Lo que se instala, legible para el servicio aunque root tenga otra máscara.
    assert "umask 022" in codigo[:5]
    # La versión de Caddy, del paquete: «caddy version» puede decir «(devel)».
    assert "comprobar_version_caddy" in codigo
    assert not any("caddy version" in linea for linea in codigo)
    assert "dpkg-query -W -f='${Version}' caddy" in _texto(DESPLIEGUE / "comun.sh")
    # Un grupo «cruce» que ya existe sin su usuario no hace fallar useradd.
    assert any("getent group" in linea for linea in codigo)
    # La carpeta de TMPDIR del servicio, fuera de la de las sesiones.
    assert "DIR_TMP=$DIR_VARIABLE/tmp" in _lineas_de_codigo(_texto(DESPLIEGUE / "comun.sh"))
    (bucle,) = [linea for linea in codigo if linea.startswith("for carpeta in")]
    assert '"$DIR_TMP"' in bucle


def test_caddy_poscuantico_de_los_backports() -> None:
    """Auditoría criptográfica de 12-2026: Caddy ≥ 2.10 negocia X25519MLKEM768."""
    comun = _lineas_de_codigo(_texto(DESPLIEGUE / "comun.sh"))
    assert "CADDY_POSCUANTICO=2.10" in comun
    assert "LISTA_BACKPORTS=/etc/apt/sources.list.d/cruce-fuzzy-backports.sources" in comun
    # La versión se compara como la compara apt, no a mano («2.11.2-1~bpo13+1»).
    poscuantico = "\n".join(_cuerpo_funcion(_comun(), "caddy_poscuantico"))
    assert 'dpkg --compare-versions "$version" ge "$CADDY_POSCUANTICO"' in poscuantico
    # La lista: la de Debian, firmada con su clave, y la suite del sistema instalado.
    anadir = "\n".join(_cuerpo_funcion(_comun(), "anadir_backports"))
    for esperada in (
        '"URIs: http://deb.debian.org/debian"',
        '"Suites: $suite"',
        '"Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg"',
        'install -m 644 -o root -g root "$temporal" "$LISTA_BACKPORTS"',
    ):
        assert esperada in anadir
    # Si ya hay una lista activa con esa suite, no se duplica.
    assert "no se añaden otra vez" in anadir
    suite = "\n".join(_cuerpo_funcion(_comun(), "suite_backports"))
    assert "VERSION_CODENAME" in suite and "-backports" in suite
    # Sólo Caddy sale de los backports: se pide con -t, el resto sigue en trixie.
    instalar_caddy = "\n".join(_cuerpo_funcion(_comun(), "instalar_caddy_poscuantico"))
    assert 'apt-get install -y -t "$suite" caddy' in instalar_caddy
    # Los backports sólo traían Caddy 2.11 para amd64 (5-12-2026): en la Pi (arm64) apt
    # decía «ya está en su versión más reciente». Se mira antes con madison, por la
    # arquitectura propia, y se dice; el «Ojo» del otro proyecto, sólo si cambió la versión.
    i_madison = instalar_caddy.index("apt-cache madison caddy")
    assert i_madison < instalar_caddy.index('apt-get install -y -t "$suite" caddy')
    assert "$(dpkg --print-architecture)" in instalar_caddy[i_madison:]
    assert "Debian todavía no publica Caddy" in instalar_caddy
    assert '[ "$(version_caddy)" != "$antes" ]' in instalar_caddy
    # instalar.sh: después de lo de siempre y antes de mirar la versión; si falla, se
    # avisa y se sigue con el Caddy de Debian 13 (la aplicación funciona igual).
    codigo = _lineas_de_codigo(_texto(CARPETA_SCRIPTS / "instalar.sh"))
    i_apt = next(i for i, linea in enumerate(codigo) if "apt-get install -y python3-venv" in linea)
    i_pq = codigo.index("if ! instalar_caddy_poscuantico; then")
    i_version = codigo.index("comprobar_version_caddy")
    assert i_apt < i_pq < i_version
    assert codigo[i_pq + 1].startswith("aviso ")
    # Sin la versión poscuántica (riesgo aceptado en la Pi), una nota: ni falla ni «MAL».
    version = "\n".join(_cuerpo_funcion(_comun(), "comprobar_version_caddy"))
    assert "caddy_poscuantico" in version
    assert "Cuando haya internet" not in version
    comprobar = _lineas_de_codigo(_texto(CARPETA_SCRIPTS / "comprobar.sh"))
    i_c = comprobar.index("if caddy_poscuantico; then")
    assert comprobar[i_c + 1].startswith("bien ")
    (rama,) = [linea for linea in comprobar[i_c + 2 : i_c + 4] if not linea.startswith("else")]
    assert rama.startswith("nota ")


def test_instalar_sigue_con_su_tunel_aunque_haya_otro() -> None:
    """En la Pi real apareció el túnel de otro proyecto con el de CRUCE_FUZZY ya en marcha:
    el instalador lo tomó por el túnel compartido y aconsejó quitar el propio, que es el que
    sirve la dirección. Con token y la unidad activada o en marcha, se sigue con el propio."""
    codigo = _instalar()
    (deteccion,) = _indices(codigo, r'^\s*elif conector="\$\(conector_ajeno\)"; then')
    ya_existe, _ = _indices(codigo, r"^\s*tunel_propio=si$")
    cabecera = _ramas_que_rodean(codigo, ya_existe)[0]
    assert '[ -f "$TOKEN_TUNEL" ]' in cabecera
    texto = "\n".join(codigo[ya_existe - 12 : ya_existe + 1])
    assert 'systemctl is-enabled --quiet "$SERVICIO_TUNEL"' in texto
    assert 'systemctl is-active --quiet "$SERVICIO_TUNEL"' in texto
    assert ya_existe < deteccion
    # En esa rama no hay ajeno: el «Ojo, quite el propio» (que exige conector) no sale.
    assert codigo[ya_existe - 1].strip() == 'conector=""'


# --- instalar.sh: el acceso desde fuera (Cloudflare) --------------------------


def _ramas_que_rodean(codigo: list[str], i: int) -> list[str]:
    """Las cabeceras de las ramas (``if``, ``elif`` o ``else``) dentro de las que está
    la línea ``i``, de la más interna a la más externa. De un ``if … elif …`` cuenta
    sólo la rama en la que está la línea."""
    cabeceras: list[str] = []
    nivel = 0
    rama_vista = False
    for j in range(i - 1, -1, -1):
        linea = codigo[j].strip()
        palabras = linea.split()[:1]
        if palabras in (["fi"], ["fi;"]):
            nivel += 1
        elif palabras == ["if"]:
            if linea.endswith("fi"):
                continue  # un if de una sola línea no rodea nada
            if nivel == 0:
                if not rama_vista:
                    cabeceras.append(linea)
                rama_vista = False
            else:
                nivel -= 1
        elif palabras in (["elif"], ["else"]) and nivel == 0 and not rama_vista:
            cabeceras.append(linea)
            rama_vista = True
    return cabeceras


def _instalar() -> list[str]:
    return _codigo(CARPETA_SCRIPTS / "instalar.sh")


def _indices(codigo: list[str], patron: str) -> list[int]:
    return [i for i, linea in enumerate(codigo) if re.search(patron, linea)]


PREGUNTA_TUNEL = "¿Quiere poder entrar desde fuera de la oficina con Cloudflare? [s/N]"
PREGUNTA_95 = "¿Bajar el tamaño máximo de subida a 95 MB (el de Cloudflare)? [S/n]"
PREGUNTA_ACTUALIZACIONES = (
    "¿Instalar las actualizaciones de seguridad automáticas (con reinicio a las 04:00 "
    "sólo si hace falta)? [s/N]"
)


def test_instalar_pide_el_token_sin_eco() -> None:
    """El token del túnel da acceso a la Pi desde internet: no se ve al escribirlo y
    nunca va como argumento de un programa (lo vería cualquiera con ps), sólo por
    printf, que es de bash, a un archivo que nadie más puede leer."""
    codigo = _instalar()
    lecturas = _indices(codigo, r"\bread\b.*token")
    assert lecturas, "No se lee el token"
    assert all(re.search(r"\bread -r -s\b", codigo[i]) for i in lecturas)

    completo = codigo + _codigo(DESPLIEGUE / "comun.sh")
    usos = [linea.strip() for linea in completo if re.search(r"\$\{?token\b", linea)]
    assert usos
    for uso in usos:
        assert not re.search(r"\b(echo|cloudflared|curl|systemd-run|env)\b", uso), uso
        assert not re.search(r"(?<!\|)\|(?!\|)", uso), f"El token pasa por una tubería: {uso}"
        assert uso.startswith(("token=", "[[ ", "if [[ ", "printf '%s' \"$token\" >")), uso

    # Las palabras pegadas (la orden entera del panel) sólo se leen, se cuentan y se
    # toma la última: ningún otro uso que pudiera sacarlas a la pantalla o a un programa.
    permitidos = (
        r"partes_token=\(\)",
        r'if ! read -r -s -a partes_token -p "[^"$]*"; then',
        r'if \[ "\$\{#partes_token\[@\]\}" -gt 0 \]; then',
        r'token="\$\{partes_token\[-1\]\}"',
    )
    partes = [linea.strip() for linea in completo if "partes_token" in linea]
    assert partes
    for uso in partes:
        assert any(re.fullmatch(patron, uso) for patron in permitidos), uso
    # Con la traza de bash, cada orden se escribiría con sus valores, el token incluido.
    for linea in completo:
        assert not re.search(r"\bset\s+[-+]\w*x|xtrace|\bbash\s+-\w*x", linea), linea

    (escritura,) = _indices(codigo, r"printf '%s' \"\$token\" >")
    bloque = "\n".join(codigo[max(0, escritura - 6) : escritura + 4])
    assert "umask 077" in bloque
    assert 'install -m 600 -o root -g root "$temporal" "$TOKEN_TUNEL"' in bloque
    assert "TOKEN_TUNEL=/etc/cruce_fuzzy/tunel.token" in _lineas_de_codigo(
        _texto(DESPLIEGUE / "comun.sh")
    )


def test_instalar_no_pisa_el_token() -> None:
    """Volver a instalar con el túnel ya puesto (Review Focus 2) no cambia el token
    salvo que la persona diga que lo sustituye."""
    codigo = _instalar()
    for patron in (
        r"\bread -r -s\b",
        r"printf '%s' \"\$token\" >",
        r"install -m 600 .*\"\$TOKEN_TUNEL\"",
    ):
        indices = _indices(codigo, patron)
        assert indices, patron
        for i in indices:
            (cabecera, *_) = [c for c in _ramas_que_rodean(codigo, i) if "TOKEN_TUNEL" in c] or [""]
            assert cabecera.startswith('if [ ! -f "$TOKEN_TUNEL" ] || confirmar "'), codigo[i]
            assert cabecera.endswith('" n; then'), cabecera  # por defecto, no se sustituye
    # Al repetir sí se pregunta si sustituirlo: ningún mensaje puede decir lo contrario.
    assert "no se vuelve a pedir" not in _texto(CARPETA_SCRIPTS / "instalar.sh")


def test_instalar_tunel_usa_la_herramienta_de_entorno() -> None:
    """Añadir un dominio a una lista JSON con sed es frágil: lo hace la herramienta
    (Tarea 3). El tope de 95 MB sólo se pone sin preguntar en un entorno recién escrito."""
    codigo = _instalar()
    comun = _texto(DESPLIEGUE / "comun.sh")
    assert "-m herramientas.entorno" in comun
    (anadir,) = _indices(codigo, r"herramienta_entorno --archivo \"\$ARCHIVO_ENTORNO\" anadir-host")
    assert '"$dominio"' in codigo[anadir]
    assert any('"$tunel" = si' in c for c in _ramas_que_rodean(codigo, anadir))

    (poner,) = _indices(codigo, r"herramienta_entorno --archivo .* poner CRUCE_TAMANO_MAXIMO_MB 95")
    assert '"$ARCHIVO_ENTORNO"' in codigo[poner]
    ramas = _ramas_que_rodean(codigo, poner)
    assert any('"$tunel" = si' in c for c in ramas)
    (condicion,) = [c for c in ramas if "CRUCE_TAMANO" not in c and "entorno_nuevo" in c]
    assert condicion == f'elif [ "$entorno_nuevo" = si ] || confirmar "{PREGUNTA_95}" s; then'

    # «entorno_nuevo=si» sólo donde se escribe el entorno desde la plantilla.
    nuevos = _indices(codigo, r"^\s*entorno_nuevo=si$")
    assert len(nuevos) == 1
    assert _ramas_que_rodean(codigo, nuevos[0])[0] == "if [ ! -f /etc/cruce_fuzzy/entorno ]; then"
    assert nuevos[0] < anadir < poner
    # Y las dos órdenes antes de calcular el tope de Caddy, que lee el entorno.
    (calculo,) = _indices(codigo, r"max_subida=\"\$\(calcular_max_subida\)\"")
    assert poner < calculo


def test_instalar_tiene_10_pasos() -> None:
    texto = _texto(CARPETA_SCRIPTS / "instalar.sh")
    rotulos = re.findall(r'paso "Paso (\d+) de (\d+): ([^"]*)"', texto)
    assert [(n, total) for n, total, _ in rotulos] == [(str(n), "10") for n in range(1, 11)]
    assert not re.search(r"\bde 9\b", texto)
    assert rotulos[5][2].startswith("acceso desde fuera de la oficina (opcional)")
    assert rotulos[6][2].startswith("ajustes, servicio, copia diaria y Caddy")
    assert rotulos[7][2].startswith("comprobando que responde por https://")
    # Caddy escucha sólo en la IP (bind): sin ella en la Raspberry, no arranca en el 7.
    assert "no arrancará \\\nen el paso 7" in texto


def test_instalar_da_el_orden_del_panel_del_readme() -> None:
    """Lo que falta en el panel, en el orden del README: la puerta de Access antes que el
    nombre público, para que nada quede publicado sin ella (el orden inverso es el
    inseguro)."""
    texto = _texto(CARPETA_SCRIPTS / "instalar.sh")
    inicio = texto.index("Falta terminarlo en el panel de Cloudflare")
    final = texto.index("FIN", inicio)
    aviso = texto[inicio:final]
    pasos = re.findall(r"^  (\d)\. (.*)$", aviso, re.MULTILINE)
    assert [n for n, _ in pasos] == ["1", "2", "3", "4", "5"]
    assert "Access" in pasos[0][1] and "One-time PIN" in pasos[0][1]
    assert "nombre público" in pasos[1][1] and "http://127.0.0.1:8000" in pasos[1][1]
    assert "Protect with Access" in aviso and "Enforce" not in aviso
    assert "Bypass" in pasos[2][1]
    assert "Always Online" in pasos[3][1]
    assert "Tunnel health" in pasos[4][1]
    # El mismo orden que el README: Access, nombre público, caché, ajustes, aviso.
    readme = _texto(RAIZ / "README.md")
    seccion = readme[readme.index("### 3. Terminar en el panel de Cloudflare") :]
    assert seccion.index("**La aplicación de Access") < seccion.index(
        "**El nombre público del túnel"
    )


def test_instalar_el_repositorio_va_con_signed_by() -> None:
    """El repositorio de Cloudflare sólo vale para lo firmado con su clave (no para
    todo el sistema), y la clave se baja por https verificando el certificado."""
    cuerpo = [
        linea.strip()
        for linea in _cuerpo_funcion(_codigo(DESPLIEGUE / "comun.sh"), "instalar_cloudflared")
    ]
    texto = "\n".join(cuerpo)
    comun = _lineas_de_codigo(_texto(DESPLIEGUE / "comun.sh"))
    assert "CLAVE_CLOUDFLARE=/usr/share/keyrings/cloudflare-main.gpg" in comun
    assert "URL_CLAVE_CLOUDFLARE=https://pkg.cloudflare.com/cloudflare-main.gpg" in comun
    repositorios = [linea for linea in comun if "pkg.cloudflare.com/cloudflared" in linea]
    assert repositorios
    for linea in repositorios:
        assert (
            "deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] "
            "https://pkg.cloudflare.com/cloudflared any main"
        ) in linea
    assert "LISTA_CLOUDFLARE=/etc/apt/sources.list.d/cloudflared.list" in comun
    assert '"$LISTA_CLOUDFLARE"' in texto
    assert "--fail" in texto and '"$URL_CLAVE_CLOUDFLARE"' in texto
    assert not re.search(r"(\s-k\b|--insecure|http://)", texto)
    assert "apt-get update" in texto
    assert "apt-get install -y cloudflared" in texto


def test_instalar_cloudflared_que_falla_no_deja_el_repositorio() -> None:
    """Si la clave baja pero apt no llega al repositorio (el cortafuegos de la oficina),
    una lista de apt que se queda puesta hace fallar a apt después, en otro paso y con
    un mensaje que no dice por qué. Se quita lo que este paso añadió, y sólo eso."""
    codigo = _instalar()
    (llamada,) = _indices(codigo, r"^\s*if ! instalar_cloudflared; then$")
    fallo = min(i for i in _indices(codigo, r"^\s*fallar .*\$\{quitado:\+") if i > llamada)
    for archivo, marca in (
        ("$LISTA_CLOUDFLARE", "habia_lista"),
        ("$CLAVE_CLOUDFLARE", "habia_clave"),
    ):
        # Se mira antes si ya estaba...
        (inicial,) = _indices(codigo, rf"^\s*{marca}=no$")
        (antes,) = _indices(codigo, rf'^\s*if \[ -f "{re.escape(archivo)}" \]; then$')
        assert inicial < antes < llamada
        assert codigo[antes + 1].strip() == f"{marca}=si"
        # ...y sólo si no estaba se quita, en la rama del fallo y antes de terminar.
        (quitar,) = _indices(codigo, rf'rm -f -- "{re.escape(archivo)}"')
        assert llamada < quitar < fallo
        ramas = _ramas_que_rodean(codigo, quitar)
        # Sólo se dice que se quitó si de verdad estaba (y es lo que este paso añadió).
        assert ramas[0] == f'if [ "${marca}" = no ] && [ -f "{archivo}" ]; then'
        assert "if ! instalar_cloudflared; then" in ramas
        assert "quitado=" in codigo[quitar + 1]
    mensaje = " ".join(codigo[fallo : fallo + 8])
    assert "cortafuegos" in mensaje and "pkg.cloudflare.com" in mensaje
    # El mensaje lo dice sólo si se quitó algo: nada de «si se llegó a añadir».
    assert "${quitado:+" in codigo[fallo]
    assert "se llegó a añadir" not in _texto(CARPETA_SCRIPTS / "instalar.sh")


def test_instalar_tunel_es_opcional() -> None:
    """Sin el túnel la Pi queda como en la pieza 2 (spec §6.2): las actualizaciones
    automáticas van sin preguntar con el túnel y, sin él, sólo si se piden."""
    codigo = _instalar()
    (pregunta,) = _indices(codigo, re.escape(PREGUNTA_TUNEL))
    assert codigo[pregunta].strip().endswith('" n; then')  # por defecto, no
    (inicial,) = _indices(codigo, r"^tunel=no$")
    assert inicial < pregunta
    for i in _indices(codigo, r"^\s*tunel=si$"):
        assert any(PREGUNTA_TUNEL in c for c in _ramas_que_rodean(codigo, i))
    for funcion in ("instalar_cloudflared", "instalar_unidad_tunel"):
        llamadas = _indices(codigo, rf"\b{funcion}\b")
        assert llamadas, funcion
        for i in llamadas:
            ramas = _ramas_que_rodean(codigo, i)
            assert any('"$tunel_propio" = si' in c for c in ramas), funcion
    (actualizaciones,) = _indices(codigo, r"\binstalar_actualizaciones\b")
    # Con el túnel, «||» no llega a preguntar; sin él, por defecto no se instalan.
    assert _ramas_que_rodean(codigo, actualizaciones)[0] == (
        f'if [ "$tunel" = si ] || confirmar "{PREGUNTA_ACTUALIZACIONES}" n; then'
    )
    # Lo que instalan las tres funciones, en comun.sh.
    comun = _codigo(DESPLIEGUE / "comun.sh")
    actualizar = "\n".join(_cuerpo_funcion(comun, "instalar_actualizaciones"))
    assert "apt-get install -y unattended-upgrades" in actualizar
    for archivo in ("20cruce-fuzzy-periodico", "52cruce-fuzzy-actualizaciones"):
        assert archivo in actualizar
    assert "/etc/apt/apt.conf.d/" in actualizar
    assert "install -m 644 -o root -g root" in actualizar
    unidad = "\n".join(_cuerpo_funcion(comun, "instalar_unidad_tunel"))
    assert 'install -m 644 -o root -g root "$DIR_CODIGO/despliegue/$SERVICIO_TUNEL"' in unidad
    for orden in ("daemon-reload", 'enable "$SERVICIO_TUNEL"', 'restart "$SERVICIO_TUNEL"'):
        assert f"systemctl {orden}" in unidad
    assert "SERVICIO_TUNEL=cruce-fuzzy-tunel.service" in _lineas_de_codigo("\n".join(comun))
    assert "DOMINIO_TUNEL=/etc/cruce_fuzzy/tunel.dominio" in _lineas_de_codigo("\n".join(comun))


# --- actualizar.sh, comprobar.sh e iniciar.sh --------------------------------

# Lo que actualizar.sh no toca (spec, §5): datos, temporales, copias y ajustes.
_PROTEGIDO = re.compile(
    r"/var/lib|/etc/cruce_fuzzy|DIR_VARIABLE|DIR_DATOS|DIR_TEMPORAL|DIR_RESPALDOS|DIR_TMP"
    r"|DIR_PUBLICO|CERTIFICADO_PUBLICO|DIR_AJUSTES|ARCHIVO_ENTORNO|\$carpeta"
)
_ESCRIBE = re.compile(r"^(install|cp|mv|chmod|chown|mkdir|tee|ln|touch|sed -i)\b|>\s*\"?\$")


def test_actualizar_copia_la_base_antes() -> None:
    """La spec (§5): sin la copia de antes no se puede volver atrás con una base
    que el código nuevo ya marcó con su versión de esquema."""
    lineas = _texto(CARPETA_SCRIPTS / "actualizar.sh").splitlines()
    cuerpo = [linea.strip() for linea in _cuerpo_funcion(lineas, "copiar_la_base_y_parar")]
    (copia,) = [i for i, linea in enumerate(cuerpo) if "herramientas.respaldo" in linea]
    (parada,) = [i for i, linea in enumerate(cuerpo) if 'systemctl stop "$SERVICIO"' in linea]
    assert copia < parada
    # Como el servicio (con sus ajustes) y a la carpeta de las copias; la de antes de
    # actualizar, que no entra en la rotación de las diarias.
    assert cuerpo[copia] == (
        'como_cruce "$DIR_CODIGO/venv/bin/python" -m herramientas.respaldo "$clase" \\'
    )
    assert cuerpo[copia + 1] == '--carpeta "$DIR_RESPALDOS" || resultado=$?'
    # Sólo se sigue sin copia si la herramienta dice que no hay base (su código
    # propio); con cualquier otro fallo, no se sigue: lo siguiente es abortar.
    assert cuerpo[copia + 2] == f'if [ "$resultado" -eq {respaldo.CODIGO_SIN_BASE} ]; then'
    otro_fallo = cuerpo.index('elif [ "$resultado" -ne 0 ]; then')
    assert cuerpo[otro_fallo + 1].startswith("fallar ")

    # Nada se para ni se mueve antes de la copia: los «systemctl stop» que no son de
    # esa función son de una vuelta atrás.
    codigo = [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "actualizar.sh")]
    vueltas = _cuerpo_funcion(codigo, "volver_a_la_anterior") + _cuerpo_funcion(
        codigo, "volver_a_mano"
    )
    paradas = [linea for linea in codigo if linea.startswith("systemctl stop")]
    assert paradas
    assert all(linea in cuerpo or linea in vueltas for linea in paradas)
    llamadas = [i for i, linea in enumerate(codigo) if linea.startswith("copiar_la_base_y_parar ")]
    # Con --volver (la función va antes en el archivo) y al actualizar.
    assert [codigo[i] for i in llamadas] == [
        "copiar_la_base_y_parar --antes-de-volver",
        "copiar_la_base_y_parar --antes-de-actualizar",
    ]
    guardar_anterior = codigo.index('if ! mv -- "$DIR_CODIGO" "$DIR_ANTERIOR"; then')
    assert llamadas[-1] < guardar_anterior


def test_actualizar_con_una_herramienta_antigua_no_pide_lo_imposible() -> None:
    """Con código 2 el respaldo.py instalado no conoce la opción (una versión antigua):
    quien opera no puede «corregir lo que indique», así que se le dice a quién avisar."""
    lineas = _texto(CARPETA_SCRIPTS / "actualizar.sh").splitlines()
    cuerpo = [linea.strip() for linea in _cuerpo_funcion(lineas, "copiar_la_base_y_parar")]
    (dos,) = [i for i, linea in enumerate(cuerpo) if linea == 'elif [ "$resultado" -eq 2 ]; then']
    otro = cuerpo.index('elif [ "$resultado" -ne 0 ]; then')
    assert dos < otro
    mensaje = " ".join(cuerpo[dos + 1 : otro]).replace("\\ ", "")
    assert "no sabe hacer la copia de antes de $descripcion" in mensaje
    assert "Avise a quien preparó el .zip; no se cambió nada." in mensaje
    assert "Corrija" not in mensaje


def test_volver_usa_su_propia_clase_de_copia() -> None:
    """La copia de cada --volver no cuenta entre las de antes de actualizar (podría
    borrar la única que abre la versión anterior); el README lo explica."""
    readme = _texto(RAIZ / "README.md")
    volver = readme.split("### Volver atrás", 1)[1].split("\n### ", 1)[0]
    assert "antes-de-volver-" in volver
    # Lo que se manda restaurar es una antes-de-actualizar, nunca una antes-de-volver
    # (ésa ya tiene la base que la versión anterior no sabe leer).
    restaurar = [linea for linea in volver.splitlines() if linea.startswith("sudo install ")]
    assert restaurar and all("respaldos/antes-de-actualizar-" in linea for linea in restaurar)
    assert not [linea for linea in restaurar if "antes-de-volver-" in linea]
    seguido = " ".join(volver.split())
    assert "nunca una `antes-de-volver-…`" in seguido
    # Desde una versión instalada sin --antes-de-volver, repetir --volver se detiene:
    # el README dice con qué mensaje y qué hacer entonces.
    assert "La versión instalada no sabe hacer la copia de antes de volver" in seguido
    assert "sudo bash scripts/actualizar.sh\n" in volver


def test_volver_que_no_arranca_por_la_base_se_repite_tras_restaurar() -> None:
    """Si --volver no arranca la anterior porque la base ya es del esquema nuevo, el
    script deja la nueva puesta: arrancar el servicio tras restaurar la copia
    arrancaría la NUEVA, que volvería a cambiar la base. Hay que restaurar y repetir
    --volver; sólo tras la vuelta sola de una actualización la puesta es la anterior."""
    vuelta = " ".join(" ".join(_cuerpo_funcion(_actualizar(), "volver_a_mano")).split())
    final = vuelta.replace("\\ ", "").split("No se volvió a la versión anterior", 1)[1]
    assert "restáurela y vuelva a ejecutar: sudo bash scripts/actualizar.sh --volver" in final
    sola = " ".join(" ".join(_cuerpo_funcion(_actualizar(), "volver_a_la_anterior")).split())
    assert "sudo systemctl start cruce-fuzzy" in sola.replace("\\ ", "")

    readme = _texto(RAIZ / "README.md")
    volver = readme.split("### Volver atrás", 1)[1].split("\n### ", 1)[0]
    despues = volver.split("sudo install -m 600", 1)[1]
    seguido = " ".join(despues.split())
    # Los dos casos, cada uno con el mensaje que lo trae y su orden.
    assert "No se volvió a la versión anterior porque no arranca" in seguido
    assert "sudo bash scripts/actualizar.sh --volver" in despues
    assert "Tampoco la versión anterior responde" in seguido
    # El arranque a mano no va en el bloque de órdenes que vale para los dos.
    bloque = despues.split("```", 1)[0]
    assert "systemctl start" not in bloque
    assert seguido.index("No se volvió") < seguido.index("sudo bash scripts/actualizar.sh --volver")


def test_actualizar_pregunta_a_la_aplicacion_donde_esta_la_base() -> None:
    """Con CRUCE_DIRECTORIO_DATOS cambiado, mirar /var/lib/cruce_fuzzy/datos fijo
    hacía actualizar sin copia. Lo decide la aplicación con los ajustes del servicio."""
    codigo = _codigo(CARPETA_SCRIPTS / "actualizar.sh")
    assert not [linea for linea in codigo if "usuarios.sqlite3" in linea]
    cuerpo = [linea.strip() for linea in _cuerpo_funcion(codigo, "hay_base_usuarios")]
    texto = "\n".join(cuerpo)
    assert cuerpo[1].startswith('como_cruce "$DIR_CODIGO/venv/bin/python" -c ')
    assert "ajustes.directorio_datos / NOMBRE_BASE" in texto
    assert "if ! hay_base_usuarios; then" in [linea.strip() for linea in codigo]


def test_actualizar_dice_que_copia_restaurar() -> None:
    """La copia que abre la versión anterior es la de antes de actualizar: lo dicen
    el final de actualizar.sh y el README («Volver atrás»)."""
    final = _texto(CARPETA_SCRIPTS / "actualizar.sh").split("cat <<FIN")[-1]
    assert "antes-de-actualizar-" in final
    readme = _texto(RAIZ / "README.md")
    volver = readme.split("### Volver atrás", 1)[1].split("\n### ", 1)[0]
    assert "antes-de-actualizar-" in volver
    assert "respaldos/usuarios-" not in volver


def test_actualizar_vuelve_sola_si_falla() -> None:
    """Review Focus 4: si la versión nueva no arranca, también por las
    dependencias, se vuelve sola a la anterior y se dice."""
    codigo = [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "actualizar.sh")]

    # Con el servicio ya parado, todas las formas de fallar llevan a la misma función.
    for cabecera in (
        'if ! mv -- "$DIR_NUEVA" "$DIR_CODIGO"; then',
        'if ! poner_en_marcha "$ip"; then',
        'if ! esperar_salud "$ip" 60; then',
    ):
        bloque = _bloque_if(codigo, cabecera)
        assert any(linea.startswith("volver_a_la_anterior ") for linea in bloque), cabecera
    # Mientras se prepara la nueva, la aplicación sigue en marcha: no hay a qué volver,
    # se quita lo preparado y se dice que no se cambió nada.
    for cabecera in (
        'if ! copiar_codigo "$ORIGEN" "$DIR_NUEVA"; then',
        'if ! (instalar_entorno_python "$DIR_NUEVA"); then',
        'if ! reutilizar_venv "$DIR_CODIGO" "$DIR_NUEVA"; then',
    ):
        bloque = _bloque_if(codigo, cabecera)
        assert any(linea.startswith("fallar_preparando ") for linea in bloque), cabecera
    # instalar_entorno_python termina con «fallar» (exit): en un subshell, para que
    # su fallo llegue al if en vez de terminar el script sin volver atrás.
    assert not [
        linea
        for linea in codigo
        if "instalar_entorno_python" in linea and "(instalar_entorno_python" not in linea
    ]
    # El venv sólo se reutiliza si la lista de Linux es la misma con la que se hizo.
    assert 'if cmp -s "$DIR_CODIGO/venv/$MARCA_VENV" "$DIR_NUEVA/$LISTA_LINUX"; then' in codigo

    # Y cualquier otra salida a medias (un fallo inesperado, Ctrl+C) también.
    assert "trap al_salir EXIT" in codigo
    assert any(
        linea.startswith("(volver_a_la_anterior ") for linea in _cuerpo_funcion(codigo, "al_salir")
    )

    vuelta = _cuerpo_funcion(codigo, "volver_a_la_anterior")
    assert 'if ! mv -- "$DIR_ANTERIOR" "$DIR_CODIGO"; then' in vuelta
    assert 'if ! poner_en_marcha "$ip" || ! esperar_salud "$ip" 60; then' in vuelta
    texto = "\n".join(vuelta)
    assert "Volvió a la versión anterior" in texto
    # Si tampoco la anterior arranca, se dice qué mirar.
    assert "journalctl -u cruce-fuzzy" in texto
    # La actualización no se aplicó: termina con código de error.
    assert vuelta[-2] == "exit 1"


def test_actualizar_no_toca_datos_ni_ajustes() -> None:
    """Spec, §5: ni actualizar ni volver tocan /var/lib/cruce_fuzzy ni
    /etc/cruce_fuzzy; sólo crean lo que falte (la carpeta de TMPDIR, sobre todo)."""
    codigo = _codigo(CARPETA_SCRIPTS / "actualizar.sh")
    for i, linea in enumerate(codigo):
        orden = linea.strip()
        if re.search(r"\brm\b", orden):
            assert not _PROTEGIDO.search(orden), orden
        if _ESCRIBE.search(orden) and _PROTEGIDO.search(orden):
            assert not re.search(r"/etc/cruce_fuzzy|DIR_AJUSTES|ARCHIVO_ENTORNO", orden), orden
            assert _dentro_de_un_if_que_comprueba_que_falta(codigo, i), orden
    # Las carpetas de §3 que falten, con sus permisos (TMPDIR del servicio incluida).
    (bucle,) = [linea.strip() for linea in codigo if linea.strip().startswith("for carpeta in")]
    for carpeta in ("$DIR_DATOS", "$DIR_TEMPORAL", "$DIR_RESPALDOS", "$DIR_TMP"):
        assert f'"{carpeta}"' in bucle
    assert any(
        'install -d -m 700 -o "$USUARIO_SERVICIO" -g "$USUARIO_SERVICIO" "$carpeta"' in linea
        for linea in codigo
    )


def test_actualizar_tiene_volver() -> None:
    codigo = [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "actualizar.sh")]
    assert "--volver)" in codigo
    # Cualquier otro argumento se rechaza en vez de actualizar sin querer.
    caso = codigo[codigo.index("--volver)") :]
    assert caso[caso.index("*)") + 1].startswith("fallar ")
    vuelta = _cuerpo_funcion(codigo, "volver_a_mano")
    texto = "\n".join(vuelta)
    assert '-f "$DIR_ANTERIOR/venv/$MARCA_VENV" ]' in texto
    assert "copiar_la_base_y_parar --antes-de-volver" in vuelta
    assert "intercambiar_versiones" in texto
    # Las dos versiones se conservan: --volver otra vez deshace el anterior.
    intercambio = "\n".join(_cuerpo_funcion(codigo, "intercambiar_versiones"))
    assert 'mv -- "$DIR_ANTERIOR" "$DIR_CODIGO"' in intercambio
    assert "rm " not in intercambio


def test_comprobar_pruebas_en_venv_aparte() -> None:
    """La suite en la Pi: en un venv aparte que se borra, sobre carpetas propias,
    nunca la de datos ni la del servicio, ni con sus ajustes."""
    codigo = [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "comprobar.sh")]
    texto = "\n".join(codigo)
    assert "--pruebas)" in codigo
    assert "DIR_PRUEBAS=/opt/cruce_fuzzy-pruebas" in codigo
    assert "trap limpiar_pruebas EXIT" in codigo
    limpieza = "\n".join(_cuerpo_funcion(codigo, "limpiar_pruebas"))
    assert 'rm -rf -- "$DIR_PRUEBAS"' in limpieza
    assert '"$carpeta_pruebas"' in limpieza
    assert any(re.match(r'carpeta_pruebas="\$\(mktemp -d\b', linea) for linea in codigo)
    # La lista de Linux sin resolver nada, y después sólo pytest y httpx.
    assert '(instalar_entorno_python "$DIR_PRUEBAS")' in texto
    assert "requirements-dev.txt" in texto
    assert "^(pytest|httpx)==" in texto

    # La suite y el benchmark, aislados: sin los CRUCE_ de quien lo lanza ni los
    # ajustes del servicio, sobre la carpeta de mktemp y con un usuario sin acceso a
    # los datos del servicio.
    aislado = " ".join(_cuerpo_funcion(codigo, "aislado"))
    assert "como_usuario nobody env -i " in aislado
    assert "runuser" not in aislado
    assert 'CRUCE_DIRECTORIO_DATOS="$carpeta_pruebas/datos"' in aislado
    assert 'CRUCE_DIRECTORIO_TEMPORAL="$carpeta_pruebas/temporal"' in aislado
    assert "como_cruce" not in aislado
    assert "ARCHIVO_ENTORNO" not in aislado and "/etc/cruce_fuzzy" not in aislado
    (suite,) = [linea for linea in codigo if " -m pytest" in linea]
    benchmarks = [linea for linea in codigo if "tests/benchmark.py" in linea]
    # El de siempre, el de las dos colas y la descarga con cada escritor.
    assert len(benchmarks) == 4, benchmarks
    assert suite.startswith('aislado "$DIR_PRUEBAS/venv/bin/python" ')
    for benchmark in benchmarks:
        assert benchmark.startswith('if aislado "$DIR_PRUEBAS/venv/bin/python" ')
    # scrypt sí con los ajustes del servicio: como_cruce carga /etc/cruce_fuzzy/entorno.
    (medida,) = [linea for linea in codigo if "herramientas.medir_contrasena" in linea]
    assert "como_cruce " in medida


def test_comprobar_mide_la_concurrencia_en_las_pruebas() -> None:
    """Spec de las dos colas, §5.3: con --pruebas, después del benchmark de siempre,
    ``benchmark.py --concurrencia`` en el mismo venv aislado. Su fallo se cuenta con
    «if» (con «set -e» y el trap, un fallo suelto cortaría el resto), y sus cifras se
    muestran sin compararlas con las del PC: en la Pi se decide a la vista."""
    codigo = [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "comprobar.sh")]
    pruebas = _cuerpo_funcion(codigo, "pasar_pruebas")
    (de_siempre,) = [
        i
        for i, linea in enumerate(pruebas)
        if "tests/benchmark.py" in linea
        and "--concurrencia" not in linea
        and "--descarga" not in linea
    ]
    (concurrencia,) = [i for i, linea in enumerate(pruebas) if "--concurrencia" in linea]
    assert de_siempre < concurrencia
    assert pruebas[concurrencia] == (
        'if aislado "$DIR_PRUEBAS/venv/bin/python" tests/benchmark.py --concurrencia; then'
    )
    bloque = _bloque_if(pruebas, pruebas[concurrencia])
    assert any(linea.startswith("bien ") for linea in bloque)
    assert any(linea.startswith("mal ") for linea in bloque)
    assert "else" in bloque
    texto = "\n".join(bloque)
    # Sólo las muestra: ni las cifras del PC ni un umbral con el que compararlas.
    assert "sin compararlas" in texto
    assert not re.search(r"\d+[.,]\d+ ?s\b|\bMB\b|4[.,]5 ?GB|4 ?608", texto)
    assert "CRUCE_HILOS_PESADOS" in texto
    # Va también en el paso, para que se vea qué se está midiendo.
    (titulo,) = [linea for linea in pruebas if linea.startswith('paso "') and "olas" in linea]
    assert "concurrencia" in titulo.lower() or "dos colas" in titulo


def test_comprobar_lo_que_dice_la_spec() -> None:
    codigo = [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "comprobar.sh")]
    texto = "\n".join(codigo)
    for esperado in (
        'systemctl is-active --quiet "$SERVICIO"',
        'systemctl is-active --quiet "$SERVICIO_CADDY"',
        'systemctl is-active --quiet "$TEMPORIZADOR"',
        "esperar_salud",
        "huella_certificado",
        "timedatectl",
    ):
        assert esperado in texto
    # Cada comprobación se cuenta: un fallo no corta las demás (ni salta el trap).
    assert "fallos=$((fallos + 1))" in texto
    assert "((fallos++))" not in texto


def test_iniciar_sh_en_127_y_sin_usuarios() -> None:
    codigo = [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "iniciar.sh")]
    texto = "\n".join(codigo)
    (arranque,) = [linea for linea in codigo if "-m uvicorn main:app" in linea]
    argumentos = arranque.split()
    assert argumentos[argumentos.index("--host") + 1] == "127.0.0.1"
    assert "CRUCE_AUTENTICACION_ACTIVADA" not in texto
    assert "requirements-bloqueado-linux.txt" in texto
    assert "backend/.venv" in texto
    # Para quien no es administrador: ni comun.sh (exige root) ni sudo.
    # (Los mensajes sí pueden decir cómo instalar algo con «sudo apt».)
    assert "comun.sh" not in texto
    assert "id -u" not in texto
    assert not any(re.match(r"(if !? *)?sudo\b", linea) for linea in codigo)
    # Puerto al azar comprobado libre, como iniciar.bat (no el 0: dependencias.md).
    assert "20000" in texto and "65000" in texto
    assert "no sustituye al servicio" in texto


# --- Ronda 1 de la revisión de la tarea 6 ------------------------------------


def _ordenes(lineas: list[str]) -> list[str]:
    """Las líneas ya sin sangría, con las que siguen tras una barra unidas en una."""
    ordenes: list[str] = []
    actual = ""
    for linea in lineas:
        if linea.endswith("\\"):
            actual += linea[:-1]
            continue
        ordenes.append((actual + linea).strip())
        actual = ""
    return ordenes


def _actualizar() -> list[str]:
    return [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "actualizar.sh")]


def test_actualizar_para_el_servicio_solo_si_esta_instalado() -> None:
    """Una instalación cortada en el paso 6 antes de instalar las unidades:
    «systemctl stop» de una unidad que no existe falla, y actualizar.sh (al que
    remite instalar.sh) quedaba en un callejón sin salida. No vale is-active: no
    pararía una unidad que está en un bucle de reinicios."""
    lineas = _texto(CARPETA_SCRIPTS / "actualizar.sh").splitlines()
    cuerpo = [linea.strip() for linea in _cuerpo_funcion(lineas, "copiar_la_base_y_parar")]
    (parada,) = [i for i, linea in enumerate(cuerpo) if 'systemctl stop "$SERVICIO"' in linea]
    previas = cuerpo[:parada]
    (cabecera,) = [i for i, linea in enumerate(previas) if "$DIR_UNIDADES/$SERVICIO" in linea]
    assert previas[cabecera] == 'if [ -f "$DIR_UNIDADES/$SERVICIO" ]; then'
    assert "fi" not in previas[cabecera:]
    assert not any("is-active" in linea for linea in _actualizar())
    # Las unidades se instalan en la misma carpeta por la que se pregunta.
    assert '"$DIR_UNIDADES/$unidad" || return 1' in _texto(DESPLIEGUE / "comun.sh")


def test_actualizar_sobrevive_a_que_se_corte_la_sesion() -> None:
    """Si se corta la conexión SSH, los printf a una terminal muerta fallan y, con
    -eE, cortaban la vuelta atrás a medias. HUP se ignora, la salida va también a
    un registro (tee sigue aunque la terminal muera) y la vuelta no puede cortarse
    por un mensaje."""
    codigo = _actualizar()
    inicio = codigo.index("trap '' HUP")
    registro = next(i for i, linea in enumerate(codigo) if linea.startswith("exec > >("))
    assert "tee -a --output-error=warn" in codigo[registro]
    # tee no muere con Ctrl+C: si muriera, la siguiente escritura mataría al script.
    assert "trap '' INT TERM HUP; exec tee" in codigo[registro]
    argumentos = next(i for i, linea in enumerate(codigo) if linea == 'case "${1:-}" in')
    assert inicio < registro < argumentos
    assert any(linea.startswith("REGISTRO=/var/log/") for linea in codigo)
    for funcion in ("volver_a_la_anterior", "no_vuelve"):
        for orden in _ordenes(_cuerpo_funcion(codigo, funcion)):
            if orden.startswith(("printf ", "paso ", "problema ", "mostrar_registros ")):
                assert orden.endswith("|| true"), orden
    # Al salir se espera a que el registro esté escrito.
    assert any(linea.startswith("wait ") for linea in _cuerpo_funcion(codigo, "al_salir"))
    assert "trap - EXIT" not in codigo


def test_volver_a_mano_no_se_interrumpe_a_medias() -> None:
    vuelta = _cuerpo_funcion(_actualizar(), "volver_a_mano")
    copia = vuelta.index("copiar_la_base_y_parar --antes-de-volver")
    senales = vuelta.index("trap '' INT TERM")
    intercambio = next(i for i, linea in enumerate(vuelta) if "intercambiar_versiones" in linea)
    assert copia < senales < intercambio
    assert "no interrumpa" in "\n".join(vuelta[senales:intercambio])


def test_la_vuelta_mira_lo_que_hay_en_disco() -> None:
    """Entre el «mv» que aparta la instalada y la variable hay un instante: decide
    también por lo que hay en disco. Y si la anterior tampoco arranca, la pista de
    la copia de la base (lo más probable: el esquema que marcó la versión nueva)."""
    vuelta = _cuerpo_funcion(_actualizar(), "volver_a_la_anterior")
    assert (
        'if [ "$ANTERIOR_GUARDADA" = si ] || '
        '{ [ ! -e "$DIR_CODIGO" ] && [ -d "$DIR_ANTERIOR" ]; }; then'
    ) in vuelta
    assert "Volver atrás" in "\n".join(vuelta)


def test_la_anterior_de_antes_se_conserva_hasta_el_final() -> None:
    """La anterior de antes se aparta (no se borra) hasta saber que la nueva
    funciona: tras una actualización fallida, --volver sigue sirviendo."""
    codigo = _actualizar()
    assert 'DIR_VIEJA="$DIR_ANTERIOR.viejo"' in codigo
    assert not any(
        re.search(r'\brm\b.*"\$DIR_ANTERIOR"', linea)
        for linea in codigo
        if "DIR_VIEJA" not in linea
    )
    apartar = codigo.index('if ! mv -- "$DIR_ANTERIOR" "$DIR_VIEJA"; then')
    guardar = codigo.index('if ! mv -- "$DIR_CODIGO" "$DIR_ANTERIOR"; then')
    hecho = codigo.index("ESTADO=hecho", guardar)
    borrar = [i for i, linea in enumerate(codigo) if re.search(r'\brm\b.*"\$DIR_VIEJA"', linea)]
    assert apartar < guardar
    # Se borra al terminar bien (o un resto de antes, antes de empezar a cambiar nada).
    assert borrar and all(i > hecho or i < apartar for i in borrar)
    vuelta = "\n".join(_cuerpo_funcion(codigo, "volver_a_la_anterior"))
    assert 'mv -- "$DIR_VIEJA" "$DIR_ANTERIOR"' in vuelta


def test_reutilizar_venv_comprueba_cada_paso() -> None:
    cuerpo = _cuerpo_funcion(_actualizar(), "reutilizar_venv")
    assert 'rm -rf -- "$destino/venv" || return 1' in cuerpo
    assert '"$destino/venv/bin/python" -m pip check || return 1' in cuerpo
    assert "renombr" in _texto(CARPETA_SCRIPTS / "actualizar.sh")  # por qué cp -al es seguro


def test_comprobar_herramientas_de_pruebas_fijadas() -> None:
    """pytest y httpx con sus versiones de requirements-dev.txt, y lo que tienen en
    común con la aplicación (anyio, idna, h11...) con las de la lista de Linux."""
    codigo = [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "comprobar.sh")]
    (i,) = [i for i, linea in enumerate(codigo) if '"${herramientas[@]}"' in linea]
    orden = " ".join(codigo[i - 2 : i + 1])
    assert "pip install" in orden
    assert '-c "$DIR_PRUEBAS/$LISTA_LINUX"' in orden
    assert "--only-binary=:all:" in orden


def test_comprobar_se_para_si_se_interrumpen_las_pruebas() -> None:
    """pytest sale con 2 al pulsar Ctrl+C: no se sigue con la medida y el benchmark."""
    codigo = [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "comprobar.sh")]
    (suite,) = [i for i, linea in enumerate(codigo) if " -m pytest" in linea]
    assert codigo[suite].endswith("|| codigo_suite=$?")
    siguiente = "\n".join(codigo[suite : suite + 8])
    assert '"$codigo_suite" -eq 2' in siguiente
    assert "fallar " in siguiente


def test_comprobar_verifica_el_registro_de_actividad_como_cruce() -> None:
    """El registro y sus copias se comprueban con el entorno del servicio, y su fallo
    se cuenta con «if» (con «set -e» y el trap, un fallo suelto cortaría las demás)."""
    codigo = [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "comprobar.sh")]
    funcion = _cuerpo_funcion(codigo, "comprobar_actividad")
    (orden,) = [linea for linea in funcion if "herramientas.actividad" in linea]
    assert orden.startswith('como_cruce "$DIR_CODIGO/venv/bin/python" -m ')
    assert " verificar" in orden and orden.endswith("|| resultado=$?")
    # Sin base (aún no hay administrador) no se dice que se haya tocado: es una nota.
    sin_base = _rama(funcion, f'elif [ "$resultado" -eq {respaldo.CODIGO_SIN_BASE} ]; then')
    assert sin_base[1].startswith("nota ") and "administrador" in sin_base[1]
    otro = " ".join(_rama(funcion, "else")[1:]).replace("\\ ", "")
    assert otro.startswith("mal ") and "Puede haberse tocado" in otro
    # Tras volver a una copia de la base, las posteriores no cuadran: se dice qué hacer.
    assert "Si se volvió a una copia de la base" in otro
    assert "Al volver a una copia de la base" in otro
    assert "Puede haberse tocado" not in " ".join(sin_base)
    # Con las copias de la instalación sólo si la carpeta existe, y se ejecuta de verdad.
    copias = _bloque_if(funcion, 'if [ -d "$DIR_RESPALDOS" ]; then')
    assert copias[1] == 'copias=(--copias "$DIR_RESPALDOS")'
    assert [linea for linea in funcion if "--copias" in linea] == [copias[1]]
    assert orden.endswith('verificar "${copias[@]}" || resultado=$?')
    llamadas = [i for i, linea in enumerate(codigo) if linea == "comprobar_actividad"]
    assert len(llamadas) == 1
    assert codigo.index("comprobar_acceso") < llamadas[0] < codigo.index("comprobar_reloj")


def _comprobar_tunel() -> list[str]:
    """El cuerpo de ``comprobar_tunel`` de comprobar.sh, sin sangría."""
    codigo = [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "comprobar.sh")]
    return _cuerpo_funcion(codigo, "comprobar_tunel")


def test_comprobar_mira_el_tunel_solo_si_esta() -> None:
    codigo = [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "comprobar.sh")]
    funcion = _comprobar_tunel()
    # Sin token no hay túnel que comprobar: todo cuelga de ese if.
    assert 'if [ ! -f "$TOKEN_TUNEL" ]; then' in funcion
    sin_token = _bloque_if(funcion, 'if [ ! -f "$TOKEN_TUNEL" ]; then')
    assert "return 0" in sin_token
    llamadas = [i for i, linea in enumerate(codigo) if linea == "comprobar_tunel"]
    assert len(llamadas) == 1
    assert codigo.index("comprobar_actividad") < llamadas[0] < codigo.index("comprobar_reloj")


def test_comprobar_mira_el_servicio_del_tunel() -> None:
    texto = "\n".join(_comprobar_tunel())
    assert 'systemctl is-active --quiet "$SERVICIO_TUNEL"' in texto


def test_comprobar_un_200_sin_codigo_es_grave() -> None:
    funcion = _comprobar_tunel()
    texto = "\n".join(funcion)
    (orden,) = [i for i, linea in enumerate(funcion) if "--write-out" in linea]
    llamada = " ".join(funcion[max(orden - 2, 0) : orden + 1])
    assert '"https://$dominio/api/salud"' in llamada
    assert "curl" in llamada and "'%{http_code} %{redirect_url}'" in llamada
    # Sin seguir la redirección: hay que ver la primera respuesta, la de Access.
    assert not re.search(r"curl[^\n]*(\s-L\b|--location)", llamada)
    assert not re.search(r"\s-L\b|--location", texto)
    # Un 200 es el fallo grave: la puerta no está delante, y cuenta como fallo.
    doscientos = _rama(funcion, 'if [ "$codigo" = "200" ]; then')
    cuerpo = " ".join(doscientos).replace("\\ ", "")
    assert "mal " in cuerpo and "PELIGRO" in cuerpo
    assert "la puerta de Cloudflare no está delante" in cuerpo
    # Lo correcto: 302 o 303 hacia cloudflareaccess.com.
    assert '"$codigo" = "302"' in texto and '"$codigo" = "303"' in texto
    # El destino debe ser el servidor de Access, no el texto en cualquier parte.
    assert r"\.cloudflareaccess\.com(/|$)" in texto
    assert not re.search(r"\*cloudflareaccess\.com\*", texto)


def test_comprobar_lee_el_dominio_como_instalar() -> None:
    """Primera línea y sin blancos, igual que instalar.sh."""
    funcion = "\n".join(_comprobar_tunel())
    assert """head -n 1 "$DOMINIO_TUNEL" | tr -d '[:space:]'""" in funcion


def test_comprobar_mira_la_hora() -> None:
    texto = "\n".join(_comprobar_tunel())
    assert "timedatectl show -p NTPSynchronized" in texto
    # Cada fallo se cuenta con «mal» (que suma a fallos), nunca con un contador suelto.
    assert not re.search(r"\bfallos\b\s*=|\$\(\(\s*fallos", texto)
    assert "timedatectl show -p NTPSynchronized --value" in texto
    assert "mal " in texto and "bien " in texto


def test_actualizar_no_toca_el_token() -> None:
    """Leer el token para decidir sí; escribirlo, borrarlo o instalarlo, nunca. La
    unidad del túnel se copia sólo si cambió, y entonces se reinicia sólo si estaba en
    marcha: nunca se activa ni se arranca."""
    codigo = [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "actualizar.sh")]
    for linea in codigo:
        if "TOKEN_TUNEL" in linea or "tunel.token" in linea:
            assert not _ESCRIBE.search(linea), linea
            assert not re.search(r"\brm\b|\binstall\b|>", linea), linea
            assert linea.startswith("if [ ") or linea.startswith("[ "), linea
    assert not any("tunel.token" in linea for linea in codigo)
    funcion = _cuerpo_funcion(codigo, "reinstalar_unidad_tunel")
    assert 'if [ ! -f "$TOKEN_TUNEL" ]; then' in funcion
    # Unidad igual: no se hace nada. Cambiada: se copia, se recarga y se reinicia sólo si
    # el túnel está en marcha; nunca se activa ni se arranca uno parado a propósito.
    assert any(linea.startswith("if cmp -s ") and "$SERVICIO_TUNEL" in linea for linea in funcion)
    # La de comun.sh hace «enable» (no es «reinstalar_unidad_tunel», el nombre de ésta).
    assert not re.search(r"(?<!re)instalar_unidad_tunel", "\n".join(funcion))
    assert not any(re.search(r"systemctl (start|enable)\b", linea) for linea in funcion)
    assert any(
        linea.startswith("install -m 644") and "$SERVICIO_TUNEL" in linea for linea in funcion
    )
    assert any("systemctl daemon-reload" in linea for linea in funcion)
    # «try-restart» reinicia sólo si estaba en marcha: uno parado a mano sigue parado (una
    # caída la cubre Restart=on-failure de la unidad).
    assert not any(re.search(r"systemctl restart\b", linea) for linea in funcion)
    assert not any("is-enabled" in linea for linea in funcion)
    assert [linea for linea in funcion if "try-restart" in linea] == [
        'systemctl try-restart "$SERVICIO_TUNEL" || return 1'
    ]
    # Dentro de un «||», bash apaga set -e: cada orden debe devolver su propio fallo
    # (en una orden partida en varias líneas, al final de la última).
    for linea in _ordenes_completas(funcion):
        if re.match(r"(install|systemctl)\b", linea):
            assert linea.endswith("|| return 1"), linea
    cuerpo = "\n".join(funcion)
    assert re.search(r"systemctl daemon-reload \|\| return 1", cuerpo)
    # Dentro de poner_en_marcha, y un fallo del túnel avisa sin deshacer la actualización.
    poner = _cuerpo_funcion(codigo, "poner_en_marcha")
    (llamada,) = [linea for linea in poner if "reinstalar_unidad_tunel" in linea]
    assert llamada.startswith("reinstalar_unidad_tunel || aviso ")
    # Nada del entorno ni del token se reescribe en todo el script.
    assert not any("install" in linea and "ARCHIVO_ENTORNO" in linea for linea in codigo)


def _ordenes_completas(lineas: list[str]) -> list[str]:
    """Las líneas, con las que acaban en barra invertida unidas a la siguiente."""
    ordenes: list[str] = []
    actual = ""
    for linea in lineas:
        if linea.rstrip().endswith("\\"):
            actual += linea.rstrip()[:-1].strip() + " "
            continue
        ordenes.append(actual + linea.strip())
        actual = ""
    return ordenes


def test_ordenes_completas_une_las_continuaciones() -> None:
    assert _ordenes_completas(["install a \\", "    b || return 1", "x"]) == [
        "install a b || return 1",
        "x",
    ]


# --- el túnel: «en marcha» no es «conectado» (H1) ---------------------------------


def _comun() -> list[str]:
    return [linea.strip() for linea in _codigo(DESPLIEGUE / "comun.sh")]


def test_tunel_conectado_espera_a_ready() -> None:
    """cloudflared responde 200 en /ready sólo con alguna conexión con Cloudflare: con
    un token rechazado sigue vivo, reintentando, y systemd lo da por «en marcha»."""
    comun = _lineas_de_codigo(_texto(DESPLIEGUE / "comun.sh"))
    assert "PUERTO_METRICAS_TUNEL=20250" in comun
    assert "URL_TUNEL_LISTO=http://127.0.0.1:$PUERTO_METRICAS_TUNEL/ready" in comun
    cuerpo = "\n".join(_cuerpo_funcion(_comun(), "tunel_conectado"))
    assert '"$URL_TUNEL_LISTO"' in cuerpo
    assert "curl --fail --silent" in cuerpo
    assert "SECONDS" in cuerpo and "sleep 1" in cuerpo
    assert "return 1" in cuerpo
    # La unidad instalada de antes no lleva --metrics: se mira, para no esperar en balde.
    metricas = "\n".join(_cuerpo_funcion(_comun(), "tunel_con_metricas"))
    assert "--metrics 127.0.0.1:$PUERTO_METRICAS_TUNEL" in metricas
    assert '"$DIR_UNIDADES/$SERVICIO_TUNEL"' in metricas
    texto = _texto(DESPLIEGUE / "comun.sh").replace("\\\n", "")
    for parte in (
        "El túnel no logró conectarse con Cloudflare: lo normal es que el token no sea el de "
        "este túnel o que el cortafuegos no deje salir al puerto 7844.",
        "sudo journalctl -u cruce-fuzzy-tunel -n 30",
        "README",
    ):
        assert parte in texto, parte


def test_instalar_dice_conectado_solo_si_conecta() -> None:
    codigo = _instalar()
    texto = _texto(CARPETA_SCRIPTS / "instalar.sh")
    assert "Túnel de Cloudflare en marcha." not in texto
    (unidad,) = _indices(codigo, r"\binstalar_unidad_tunel\b")
    (espera,) = _indices(codigo, r"tunel_conectado 30")
    assert unidad < espera
    assert codigo[espera].strip() == "elif tunel_conectado 30; then"
    (conectado,) = _indices(codigo, r'echo "Túnel de Cloudflare conectado\."')
    assert _ramas_que_rodean(codigo, conectado)[0] == "elif tunel_conectado 30; then"
    (sin_conexion,) = _indices(codigo, r'aviso "\$TEXTO_TUNEL_SIN_CONEXION"')
    assert _ramas_que_rodean(codigo, sin_conexion)[0] == "else"
    assert espera < sin_conexion
    # No conectar no hace fallar la instalación: la oficina no depende del túnel.
    bloque = codigo[espera : sin_conexion + 3]
    assert not any(re.match(r"\s*fallar\b", linea) for linea in bloque)


def test_comprobar_mal_si_el_tunel_no_conecta() -> None:
    funcion = _comprobar_tunel()
    texto = "\n".join(funcion)
    assert "tunel_conectado" in texto
    (mal_conexion,) = [linea for linea in funcion if "TEXTO_TUNEL_SIN_CONEXION" in linea]
    assert mal_conexion == 'mal "$TEXTO_TUNEL_SIN_CONEXION"'
    assert '"El túnel de Cloudflare está en marcha."' not in texto


def test_actualizar_avisa_si_el_tunel_reiniciado_no_conecta() -> None:
    funcion = _cuerpo_funcion(_actualizar(), "reinstalar_unidad_tunel")
    (reinicio,) = [i for i, linea in enumerate(funcion) if "try-restart" in linea]
    (aviso_,) = [i for i, linea in enumerate(funcion) if "avisar_si_el_tunel_no_conecta" in linea]
    assert reinicio < aviso_
    assert funcion[aviso_] == "avisar_si_el_tunel_no_conecta 30"
    # El aviso no es un fallo: no dispara la vuelta atrás.
    cuerpo = "\n".join(_cuerpo_funcion(_comun(), "avisar_si_el_tunel_no_conecta"))
    assert 'systemctl is-active --quiet "$SERVICIO_TUNEL"' in cuerpo
    assert "tunel_con_metricas" in cuerpo and "tunel_conectado" in cuerpo
    assert 'aviso "$TEXTO_TUNEL_SIN_CONEXION"' in cuerpo
    assert "return 1" not in cuerpo and "fallar" not in cuerpo


# --- el túnel compartido con otros proyectos de la misma Pi -----------------------


def test_conector_ajeno_mira_las_tres_carpetas() -> None:
    cuerpo = _cuerpo_funcion(_comun(), "conector_ajeno")
    texto = "\n".join(cuerpo)
    (bucle,) = [linea for linea in cuerpo if linea.startswith("for carpeta in ")]
    assert bucle.split()[3:6] == [
        "/etc/systemd/system",
        "/lib/systemd/system",
        "/usr/lib/systemd/system;",
    ]
    assert '"$carpeta"/*.service' in texto
    # La nuestra no es ajena.
    assert '"$SERVICIO_TUNEL"' in texto
    (busqueda,) = [linea for linea in cuerpo if linea.startswith("if grep ")]
    assert "ExecStart=" in busqueda and "cloudflared" in busqueda
    assert "tunnel" in busqueda and "--token" in busqueda
    assert "printf '%s' \"$unidad\"" in texto


def test_instalar_con_un_conector_ajeno_no_pide_token_ni_instala_el_suyo() -> None:
    """Un solo túnel por Pi: si otro proyecto ya tiene su conector, CRUCE_FUZZY es una
    dirección más en ese túnel (se añade en el panel)."""
    codigo = _instalar()
    (deteccion,) = _indices(codigo, r'^\s*elif conector="\$\(conector_ajeno\)"; then')
    # Dos: el túnel propio que ya existe (antes de mirar el ajeno) y sin ajeno (else).
    ya_existe, propio = _indices(codigo, r"^\s*tunel_propio=si$")
    assert ya_existe < deteccion < propio
    assert _ramas_que_rodean(codigo, propio)[0] == "else"
    assert '[ -f "$TOKEN_TUNEL" ]' in _ramas_que_rodean(codigo, ya_existe)[0]
    (inicial,) = _indices(codigo, r"^tunel_propio=no$")
    assert inicial < deteccion
    # El token, cloudflared, la unidad y los búferes: sólo con el túnel propio.
    for patron in (
        r"\bread -r -s\b",
        r"\binstalar_cloudflared\b",
        r"\binstalar_unidad_tunel\b",
        r"\binstalar_ajustes_red_tunel\b",
    ):
        indices = _indices(codigo, patron)
        assert indices, patron
        for i in indices:
            assert deteccion < i
            assert any('"$tunel_propio" = si' in c for c in _ramas_que_rodean(codigo, i)), patron
    # El dominio, los hosts y el tope de 95, con cualquiera de los dos.
    for patron in (r"anadir-host", r"poner CRUCE_TAMANO_MAXIMO_MB 95", r'"\$DOMINIO_TUNEL"$'):
        indices = _indices(codigo, patron)
        assert indices, patron
        for i in indices:
            assert not any("tunel_propio" in c for c in _ramas_que_rodean(codigo, i)), patron


def test_instalar_explica_la_direccion_en_el_tunel_que_ya_existe() -> None:
    texto = _texto(CARPETA_SCRIPTS / "instalar.sh")
    assert "en el túnel que ya existe" in texto
    assert "Una Pi con varios proyectos" in texto
    readme = _texto(RAIZ / "README.md")
    inicio = readme.index("### Una Pi con varios proyectos")
    fin = readme.index("\n#", inicio + 5)
    seccion = readme[inicio:fin]
    for parte in ("http://127.0.0.1:8000", "Access", "Protect with Access", "otro proyecto"):
        assert parte in seccion, parte
    assert "[Una Pi con varios proyectos](#una-pi-con-varios-proyectos)" in readme


def test_el_repositorio_no_se_duplica() -> None:
    """Dos listas de pkg.cloudflare.com con distinto Signed-By rompen apt-get update:
    si otro proyecto ya puso la suya, no se escribe otra."""
    cuerpo = _cuerpo_funcion(_comun(), "instalar_cloudflared")
    texto = "\n".join(cuerpo)
    assert 'otra_lista="$(otra_lista_cloudflare)"' in texto
    # Sólo líneas activas (no comentadas) y sólo de *.list y *.sources: ni las copias
    # .save o .dpkg-old ni una línea con «#» delante cuentan. (Como expresión regular: el
    # texto literal sólo puede estar en la línea «deb [...]».)
    otra = "\n".join(_cuerpo_funcion(_comun(), "otra_lista_cloudflare"))
    assert r"grep -lsE '^[^#]*pkg\.cloudflare\.com/cloudflared'" in otra
    assert "/etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources" in otra
    assert "/etc/apt/sources.list.d/*\n" not in otra + "\n"
    (escritura,) = [
        i
        for i, linea in enumerate(cuerpo)
        if linea.startswith("install ") and '"$LISTA_CLOUDFLARE"' in linea
    ]
    previas = "\n".join(cuerpo[:escritura])
    assert "otra_lista" in previas
    assert any(linea.startswith('if [ -z "$otra_lista" ]') for linea in cuerpo[:escritura])


def test_comprobar_con_el_tunel_de_otro_proyecto() -> None:
    """Sin token propio, pero con dominio y un conector ajeno: se mira la redirección a
    Access (prueba el túnel ajeno de punta a punta) y qué unidad lo sirve, no /ready."""
    funcion = _comprobar_tunel()
    sin_token = _bloque_if(funcion, 'if [ ! -f "$TOKEN_TUNEL" ]; then')
    texto_sin_token = "\n".join(sin_token)
    assert '"$DOMINIO_TUNEL"' in texto_sin_token
    assert 'conector="$(conector_ajeno)"' in texto_sin_token
    assert "return 0" in texto_sin_token
    ajeno = _bloque_if(funcion, 'if [ -n "$conector" ]; then')
    assert not any("tunel_conectado" in linea for linea in ajeno)
    assert any("$conector" in linea for linea in ajeno if linea.startswith(("bien ", "mal ")))
    # La redirección a Access se mira con los dos.
    (redireccion,) = [i for i, linea in enumerate(funcion) if "--write-out" in linea]
    assert redireccion > funcion.index(ajeno[-1])


def test_comprobar_000_es_no_responde() -> None:
    """curl escribe 000 cuando no hay respuesta: decir «responde «000»» confunde."""
    texto = _texto(CARPETA_SCRIPTS / "comprobar.sh")
    assert "${codigo:-nada}" not in texto
    cuerpo = "\n".join(
        _cuerpo_funcion(
            [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "comprobar.sh")], "respuesta"
        )
    )
    assert '"000"' in cuerpo and "printf 'no responde (%s)'" in cuerpo
    # Por el nombre de fuera, lo que pide el informe (H2); por la IP, lo que corresponde.
    assert '"el nombre aún no existe en el DNS, o no hay conexión"' in texto
    assert "Caddy no está en marcha, o la IP no es la de esta Raspberry" in texto
    usos = [linea for linea in texto.splitlines() if "$(respuesta " in linea]
    assert len(usos) == 3


def test_caddyfile_formateado_como_caddy_fmt() -> None:
    """Una línea en blanco justo antes del bloque global hace que Caddy avise, en
    inglés, de que el Caddyfile no está formateado, en cada instalación."""
    lineas = _texto(DESPLIEGUE / "Caddyfile.plantilla").splitlines()
    primera = next(i for i, linea in enumerate(lineas) if linea.strip() == "{")
    assert lineas[primera - 1].strip() != ""
    # Sangría con tabuladores y sin blancos al final, como lo deja caddy fmt.
    for linea in lineas:
        assert linea == linea.rstrip()
        assert not linea.startswith(" ")


def test_comprobar_sistema_texto_neutro() -> None:
    """comprobar_sistema la usan instalar.sh y actualizar.sh: «se sigue con la
    instalación» no vale para la actualización."""
    assert "con la instalación" not in _texto(DESPLIEGUE / "comun.sh").replace("\\\n", "")


def test_comprobar_registro_sin_copias() -> None:
    funcion = _cuerpo_funcion(
        [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "comprobar.sh")],
        "comprobar_actividad",
    )
    texto = "\n".join(funcion)
    assert "todavía no hay copias con las que compararlo" in texto
    assert "*.sqlite3" in texto
    (cuadra,) = [i for i, linea in enumerate(funcion) if "cuadra con las copias" in linea]
    assert '[ -n "$con_copias" ]' in funcion[cuadra - 1]


def test_buferes_de_red_del_tunel() -> None:
    lineas = _lineas_de_codigo(_texto(DESPLIEGUE / "60-cruce-fuzzy-tunel.conf"))
    assert lineas == ["net.core.rmem_max=7500000", "net.core.wmem_max=7500000"]
    cuerpo = "\n".join(_cuerpo_funcion(_comun(), "instalar_ajustes_red_tunel"))
    assert "/etc/sysctl.d/$AJUSTES_RED_TUNEL" in cuerpo
    assert "install -m 644 -o root -g root" in cuerpo
    assert 'sysctl -q -p "/etc/sysctl.d/$AJUSTES_RED_TUNEL" || return 1' in cuerpo
    assert "AJUSTES_RED_TUNEL=60-cruce-fuzzy-tunel.conf" in _lineas_de_codigo(
        _texto(DESPLIEGUE / "comun.sh")
    )
    # Sólo en instalar.sh (y sólo con el túnel propio: otra prueba), nunca al actualizar.
    assert "instalar_ajustes_red_tunel" not in _texto(CARPETA_SCRIPTS / "actualizar.sh")


def test_python_del_entorno_que_no_arranca() -> None:
    cuerpo = _cuerpo_funcion(_comun(), "instalar_entorno_python")
    (arranca,) = [i for i, linea in enumerate(cuerpo) if "-c 'pass'" in linea]
    (check,) = [i for i, linea in enumerate(cuerpo) if "-m pip check" in linea]
    assert arranca < check
    assert cuerpo[arranca] == "if ! \"$destino/venv/bin/python\" -c 'pass'; then"
    mensaje = " ".join(cuerpo[arranca + 1 : arranca + 4])
    assert "no arranca" in mensaje and "falla del paquete" not in mensaje


def test_instalar_quita_el_dominio_anterior() -> None:
    codigo = _instalar()
    (quitar,) = _indices(codigo, r"herramienta_entorno --archivo \"\$ARCHIVO_ENTORNO\" quitar-host")
    (anadir,) = _indices(codigo, r"herramienta_entorno --archivo \"\$ARCHIVO_ENTORNO\" anadir-host")
    assert quitar < anadir
    assert '"$dominio_guardado"' in codigo[quitar]
    ramas = _ramas_que_rodean(codigo, quitar)
    assert any(
        '[ -n "$dominio_guardado" ] && [ "$dominio_guardado" != "$dominio" ]' in c for c in ramas
    )
    # El dominio nuevo se guarda después de cambiar la lista: si se corta antes, al
    # repetir sigue siendo el anterior el que hay que quitar.
    (guardar,) = _indices(codigo, r'install -m 644 -o root -g root "\$temporal" "\$DOMINIO_TUNEL"')
    assert anadir < guardar


def test_instalar_avisa_del_tunel_que_sigue_si_se_dice_que_no() -> None:
    texto = _texto(CARPETA_SCRIPTS / "instalar.sh")
    final = texto[texto.index('paso "Paso 10 de 10') :]
    assert '"$tunel" = no' in final
    assert "sudo systemctl disable --now cruce-fuzzy-tunel" in final
    assert "Cambiar el token o quitar el túnel" in final


# --- Ronda 1 del lote 2: el túnel compartido -------------------------------------


def _patron_grep(linea: str) -> re.Pattern[str]:
    """La expresión de un «grep -E… '…'» de bash, traducida a Python."""
    (expresion,) = re.findall(r"grep -E\w* '([^']+)'", linea)
    return re.compile(expresion.replace("[^[:space:]]", r"\S").replace("[[:space:]]", r"\s"))


def test_la_expresion_de_conector_ajeno_casa_lo_que_debe() -> None:
    """La misma expresión que usa conector_ajeno, con los ExecStart que pueden aparecer."""
    (linea,) = [
        linea for linea in _cuerpo_funcion(_comun(), "conector_ajeno") if "ExecStart" in linea
    ]
    patron = _patron_grep(linea)
    casos = {
        # El nuestro (conector_ajeno lo salta por su nombre, no por la expresión).
        _texto(DESPLIEGUE / "cruce-fuzzy-tunel.service")
        .split("\nExecStart=", 1)[1]
        .split("\n", 1)[0]: True,
        "/usr/bin/cloudflared proxy-dns --port 5053": False,
        "/usr/local/bin/cloudflared tunnel --no-autoupdate run --token-file /etc/cf/t": True,
        "/usr/bin/cloudflared --no-autoupdate tunnel run --token eyJhIjoi": True,
        "/usr/bin/docker run --rm cloudflare/cloudflared:latest tunnel run --token x": True,
        "-/usr/bin/cloudflared tunnel --config /etc/cloudflared/config.yml run": True,
        "/usr/bin/cloudflared update": False,
        "/usr/bin/python3 -m http.server": False,
    }
    for orden, esperado in casos.items():
        assert bool(patron.search(f"ExecStart={orden}")) is esperado, orden
    assert not patron.search("#ExecStart=/usr/bin/cloudflared tunnel run --token x")


def test_conector_ajeno_solo_cuenta_las_activadas_o_en_marcha() -> None:
    """Un cloudflared.service sobrante y desactivado no es un túnel: si contara, no se
    pondría el propio y la Pi se quedaría sin acceso desde fuera."""
    cuerpo = "\n".join(_cuerpo_funcion(_comun(), "conector_ajeno"))
    assert 'systemctl is-enabled "$(basename "$unidad")"' in cuerpo
    assert 'systemctl is-active --quiet "$(basename "$unidad")"' in cuerpo
    assert "enabled | enabled-runtime" in cuerpo


def test_instalar_dice_que_conector_encontro_y_si_esta_en_marcha() -> None:
    codigo = _instalar()
    (deteccion,) = _indices(codigo, r'if conector="\$\(conector_ajeno\)"; then')
    bloque = "\n".join(codigo[deteccion : deteccion + 25])
    assert 'systemctl is-active --quiet "$(basename "$conector")"' in bloque
    assert "conector_activo=si" in bloque
    assert "activado pero parado" in bloque


def test_el_ojo_solo_con_el_ajeno_en_marcha_y_el_token_si_existe() -> None:
    codigo = _instalar()
    (ojo,) = _indices(codigo, r"Ojo: sigue instalado el túnel propio")
    (cabecera,) = [c for c in _ramas_que_rodean(codigo, ojo) if "conector_activo" in c]
    assert '[ "$conector_activo" = si ]' in cabecera
    borrados = _indices(codigo, r'echo "  sudo rm \$TOKEN_TUNEL"')
    assert len(borrados) == 2
    for borrar in borrados:
        assert _ramas_que_rodean(codigo, borrar)[0] == 'if [ -f "$TOKEN_TUNEL" ]; then'
    assert not _indices(codigo, r"^  sudo rm \$TOKEN_TUNEL$")


def test_conector_que_escribe_las_peticiones() -> None:
    """Las direcciones de CRUCE llevan el identificador de sesión (regla 4): con el túnel
    compartido pasan por el conector ajeno, que a nivel info las escribe."""
    cuerpo = _cuerpo_funcion(_comun(), "conector_registra_peticiones")

    def patron(marca: str) -> re.Pattern[str]:
        (linea,) = [linea for linea in cuerpo if marca in linea and "grep -E" in linea]
        return _patron_grep(linea)

    orden_activa = patron("ExecStart")
    con_nivel = patron("--loglevel([= ]|$)")
    nivel_bajo = patron("--loglevel[= ]+(warn")
    con_entorno = patron("TUNNEL_LOGLEVEL='")
    entorno_bajo = patron("TUNNEL_LOGLEVEL=(warn")

    def registra(unidad: str) -> bool:
        """Lo mismo que hace la función con la salida de «systemctl cat»: vale la última
        línea ExecStart= no vacía (un añadido la reemplaza con «ExecStart=» y otra). Si
        lleva --loglevel, decide ella (en cloudflared la orden manda sobre el entorno);
        si no, la última línea con TUNNEL_LOGLEVEL=."""
        lineas = unidad.splitlines()
        ordenes = [linea for linea in lineas if orden_activa.search(linea)]
        if ordenes and con_nivel.search(ordenes[-1]):
            return not nivel_bajo.search(ordenes[-1])
        entornos = [linea for linea in lineas if con_entorno.search(linea)]
        return not (entornos and entorno_bajo.search(entornos[-1]))

    orden = "ExecStart=/usr/bin/cloudflared {} tunnel run --token x"
    casos = {
        orden.format("--no-autoupdate"): True,
        orden.format("--loglevel warn"): False,
        orden.format("--loglevel=error"): False,
        orden.format("--loglevel info"): True,
        "Environment=TUNNEL_LOGLEVEL=fatal\n" + orden.format(""): False,
        "Environment=TUNNEL_LOGLEVEL=debug\n" + orden.format(""): True,
        # Un comentario como el de nuestra propia unidad no baja nada.
        "# --loglevel warn: a nivel info escribe…\n" + orden.format(""): True,
        "# Environment=TUNNEL_LOGLEVEL=warn\n" + orden.format(""): True,
        # Un añadido que reemplaza la orden: vale la última no vacía.
        orden.format("--loglevel warn")
        + "\n# /etc/systemd/system/x.service.d/a.conf\n[Service]\nExecStart=\n"
        + orden.format(""): True,
        orden.format("") + "\n[Service]\nExecStart=\n" + orden.format("--loglevel warn"): False,
        # Con blancos tras el «=» también es una orden (systemd los quita); «ExecStart=»
        # con sólo blancos es la vacía.
        orden.format("--loglevel warn")
        + "\n[Service]\nExecStart=   \n"
        + orden.format("").replace("ExecStart=", "ExecStart= "): True,
        orden.format("") + "\n[Service]\nExecStart=\n"
        "ExecStart=  /usr/bin/cloudflared --loglevel warn tunnel run": False,
        # La orden manda sobre el entorno: «--loglevel info» registra aunque el entorno
        # diga warn, y «--loglevel warn» calla aunque el entorno diga info.
        "Environment=TUNNEL_LOGLEVEL=warn\n" + orden.format("--loglevel info"): True,
        "Environment=TUNNEL_LOGLEVEL=info\n" + orden.format("--loglevel warn"): False,
        "Environment=TUNNEL_LOGLEVEL=warn\n" + orden.format("--loglevel=debug"): True,
        # Del entorno vale la última línea: una callada seguida de otra (un añadido)
        # que lo sube registra; al revés, no.
        "Environment=TUNNEL_LOGLEVEL=warn\n"
        + orden.format("")
        + "\n[Service]\nEnvironment=TUNNEL_LOGLEVEL=info": True,
        "Environment=TUNNEL_LOGLEVEL=info\n"
        + orden.format("")
        + "\n[Service]\nEnvironment=TUNNEL_LOGLEVEL=error": False,
        # Una última comentada no cuenta: vale la anterior.
        "Environment=TUNNEL_LOGLEVEL=warn\n"
        + orden.format("")
        + "\n#Environment=TUNNEL_LOGLEVEL=info": False,
    }
    for unidad, esperado in casos.items():
        assert registra(unidad) is esperado, unidad
    texto = "\n".join(cuerpo)
    assert "systemctl cat" in texto  # con los añadidos (drop-ins), no sólo el archivo
    comun = _texto(DESPLIEGUE / "comun.sh").replace("\\\n", "")
    assert "TEXTO_CONECTOR_REGISTRA" in comun and "--loglevel warn" in comun
    # Se avisa al instalar y se marca al comprobar.
    instalar = _instalar()
    (aviso_,) = _indices(instalar, r'aviso "\$\(texto_conector_registra')
    assert any("conector_registra_peticiones" in c for c in _ramas_que_rodean(instalar, aviso_))
    funcion = _comprobar_tunel()
    assert any(linea.startswith('mal "$(texto_conector_registra') for linea in funcion), (
        "comprobar.sh no lo marca"
    )


def test_comprobar_con_dominio_y_sin_tunel_lo_dice() -> None:
    """Si el conector ajeno desaparece (o se quitó el propio sin borrar el dominio), el
    acceso desde fuera ya no funciona: no puede pasar en silencio."""
    funcion = _comprobar_tunel()
    sin_token = _bloque_if(funcion, 'if [ ! -f "$TOKEN_TUNEL" ]; then')
    (salida,) = [i for i, linea in enumerate(sin_token) if linea == "return 0"]
    assert sin_token[salida - 1] == 'if [ ! -f "$DOMINIO_TUNEL" ]; then'
    sin_nada = _bloque_if(funcion, 'if [ ! -f "$TOKEN_TUNEL" ] && [ -z "$conector" ]; then')
    texto = " ".join(sin_nada)
    assert "mal " in texto and "$DOMINIO_TUNEL" in texto and "instalar.sh" in texto
    # Y la redirección se mira igual.
    (redireccion,) = [i for i, linea in enumerate(funcion) if "--write-out" in linea]
    assert redireccion > funcion.index(sin_nada[-1])


def test_quitar_el_tunel_tambien_borra_el_dominio() -> None:
    readme = _texto(RAIZ / "README.md")
    seccion = readme[readme.index("### Cambiar el token o quitar el túnel") :]
    seccion = seccion[: seccion.index("\n### ", 5)]
    assert "sudo rm /etc/cruce_fuzzy/tunel.dominio" in seccion
    assert "otro proyecto" in seccion  # quitarlo corta también a quien lo comparta
    texto = _texto(CARPETA_SCRIPTS / "instalar.sh")
    assert "sudo rm $DOMINIO_TUNEL" in texto
    assert "otro proyecto que use este túnel" in texto


def test_listas_de_cloudflare_en_conflicto_se_dicen() -> None:
    """Si conviven la lista de CRUCE y la de otro proyecto con distinta clave, apt-get
    update falla: el mensaje lo dice, en vez de culpar al cortafuegos (también en el
    paso 2, que es donde falla primero)."""
    codigo = _instalar()
    (llamada,) = _indices(codigo, r"^\s*if ! instalar_cloudflared; then$")
    fallo = min(i for i in _indices(codigo, r"^\s*fallar .*\$\{quitado:\+") if i > llamada)
    bloque = "\n".join(codigo[llamada:fallo])
    assert 'if otra="$(conflicto_listas_cloudflare)"; then' in bloque
    assert '$(texto_listas_en_conflicto "$otra")' in bloque
    (actualizar_listas,) = _indices(codigo, r"^if ! apt-get update; then$")
    paso2 = "\n".join(codigo[actualizar_listas : actualizar_listas + 4])
    assert 'if otra="$(conflicto_listas_cloudflare)"; then' in paso2
    comun = _texto(DESPLIEGUE / "comun.sh").replace("\\\n", "")
    assert "distinta clave" in comun and "no es el cortafuegos" in comun
    cuerpo = "\n".join(_cuerpo_funcion(_comun(), "conflicto_listas_cloudflare"))
    assert "otra_lista_cloudflare" in cuerpo and "signed-by" in cuerpo.lower()


def test_readme_tunel_gestionado_en_local() -> None:
    readme = _texto(RAIZ / "README.md")
    inicio = readme.index("### Una Pi con varios proyectos")
    seccion = readme[inicio : readme.index("\n#", inicio + 5)]
    assert "config.yml" in seccion and "--loglevel warn" in seccion


def test_ningun_puerto_por_defecto_de_cloudflared() -> None:
    """Sin --metrics, cloudflared toma 127.0.0.1:20241 y, ocupado, hasta el 20245: un
    conector ajeno podría quedarse el nuestro y su /ready daría un «conectado» falso."""
    for ruta in [*SCRIPTS_SH, DESPLIEGUE / "cruce-fuzzy-tunel.service"]:
        assert not re.search(r"2024[1-5]", _texto(ruta)), ruta.name
    # Y aunque alguien ocupe el nuestro, sólo cuenta el /ready de nuestro proceso.
    cuerpo = "\n".join(_cuerpo_funcion(_comun(), "metricas_nuestras"))
    assert "MainPID" in cuerpo and "ss -Hltnp" in cuerpo
    assert "metricas_nuestras" in "\n".join(_cuerpo_funcion(_comun(), "tunel_conectado"))


# --- Ronda 2 del lote 2 ------------------------------------------------------------


def test_sin_ss_se_dice_y_no_se_culpa_al_token() -> None:
    """metricas_nuestras necesita ss (iproute2): sin él, «no conecta» sería falso."""
    codigo = _instalar()
    (paquetes,) = _indices(codigo, r"^if ! apt-get install -y python3-venv")
    assert re.search(r"iproute2;", codigo[paquetes])
    comun = _texto(DESPLIEGUE / "comun.sh").replace("\\\n", "")
    assert "TEXTO_SIN_SS=" in comun and "sudo apt install iproute2" in comun
    (espera,) = _indices(codigo, r"tunel_conectado 30")
    sin_ss = _indices(codigo, r"^\s*elif ! command -v ss >/dev/null 2>&1; then$")
    assert len(sin_ss) == 1 and sin_ss[0] < espera
    assert codigo[sin_ss[0] + 1].strip() == 'aviso "$TEXTO_SIN_SS"'
    funcion = _comprobar_tunel()
    (i,) = [
        i
        for i, linea in enumerate(funcion)
        if linea == "elif ! command -v ss >/dev/null 2>&1; then"
    ]
    assert funcion[i + 1] == 'mal "$TEXTO_SIN_SS"'
    assert i < next(j for j, linea in enumerate(funcion) if "tunel_conectado" in linea)
    avisar = _cuerpo_funcion(_comun(), "avisar_si_el_tunel_no_conecta")
    assert 'aviso "$TEXTO_SIN_SS"' in avisar


def test_comprobar_sin_tunel_no_cita_un_registro_que_no_hay() -> None:
    funcion = _comprobar_tunel()
    sin_nada = _bloque_if(funcion, 'if [ ! -f "$TOKEN_TUNEL" ] && [ -z "$conector" ]; then')
    assert 'ver_registro=""' in sin_nada
    (redireccion,) = [linea for linea in funcion if "debería redirigir a Access" in linea]
    assert "journalctl" not in redireccion and "${ver_registro}" in redireccion
    (inicial,) = [linea for linea in funcion if linea.startswith("local ver_registro=")]
    assert "journalctl -u $unidad" in inicial


def _empaquetar(script: Path, destino: Path) -> Path:
    """Lanza empaquetar.ps1 (sin el «pause» de empaquetar.bat) y devuelve el .zip."""
    resultado = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script, destino],
        capture_output=True,
        timeout=300,
        check=False,
    )
    assert resultado.returncode == 0, resultado.stdout.decode(errors="replace")
    (paquete,) = destino.glob("*.zip")
    return paquete


def _interfaz_al_final(entradas: list[str], carpeta: str) -> None:
    """frontend/dist va al final del .zip y su index.html el último: al descomprimir
    con «python3 -m zipfile -e» cada archivo toma la hora en que se extrae, e
    iniciar.sh compara frontend/src con frontend/dist/index.html."""
    dist = f"{carpeta}/frontend/dist/"
    posiciones = [i for i, entrada in enumerate(entradas) if entrada.startswith(dist)]
    assert posiciones == list(range(len(entradas) - len(posiciones), len(entradas)))
    assert entradas[-1] == f"{dist}index.html"


@pytest.mark.skipif(sys.platform != "win32", reason="empaquetar.ps1 es de Windows")
def test_empaquetar_incluye_despliegue_sin_cambiar_bytes(tmp_path: Path) -> None:
    """El .zip que se lleva a la Raspberry: con los .sh y despliegue/ tal cual (un
    salto de Windows rompería bash) y sin la base de usuarios."""
    paquete = _empaquetar(CARPETA_SCRIPTS / "empaquetar.ps1", tmp_path)
    proyecto = "CRUCE_FUZZY"  # fijo en empaquetar.ps1, se llame como se llame la carpeta
    with zipfile.ZipFile(paquete) as archivo_zip:
        entradas = archivo_zip.namelist()
        esperados = [
            *CARPETA_SCRIPTS.glob("*.sh"),
            *(p for p in DESPLIEGUE.iterdir() if p.is_file()),
        ]
        assert {p.name for p in esperados} >= {
            "instalar.sh",
            "actualizar.sh",
            "comprobar.sh",
            "iniciar.sh",
            "comun.sh",
            "Caddyfile.plantilla",
        }
        for ruta in esperados:
            entrada = f"{proyecto}/{ruta.relative_to(RAIZ).as_posix()}"
            assert entrada in entradas, f"Falta {entrada} en el .zip"
            assert archivo_zip.read(entrada) == ruta.read_bytes(), f"{entrada} cambió"
        # La versión que enseña «Estado del servidor», con la forma que ella admite.
        version = archivo_zip.read(f"{proyecto}/backend/version-instalada.txt").decode()
        assert re.fullmatch(r"\d{4}-\d\d-\d\d [0-9a-f]{7,40}( con cambios)?\n", version)
        assert not (RAIZ / "backend" / "version-instalada.txt").exists()
    # La interfaz construida sólo existe tras «npm run build»; sin ella, el orden
    # lo vigila la prueba del proyecto de mentira.
    if (RAIZ / "frontend" / "dist" / "index.html").is_file():
        _interfaz_al_final(entradas, proyecto)
    assert all("\\" not in entrada for entrada in entradas)
    assert not [e for e in entradas if e.startswith(f"{proyecto}/backend/datos/")]
    assert not [e for e in entradas if e.startswith(f"{proyecto}/saves/")]
    assert not [e for e in entradas if ".sqlite3" in e.lower()]


def _proyecto_de_mentira(raiz: Path) -> dict[str, bytes]:
    """Un proyecto con lo que debe ir y lo que no, junto a una copia de empaquetar.ps1."""
    archivos = {
        "scripts/empaquetar.ps1": (CARPETA_SCRIPTS / "empaquetar.ps1").read_bytes(),
        "scripts/instalar.sh": "#!/usr/bin/env bash\nset -euo pipefail\necho «sí»\n".encode(),
        "despliegue/comun.sh": b"set -euo pipefail\n",
        "despliegue/Caddyfile.plantilla": b"https://@@IP@@ {\n}\n",
        "docs/nota.md": "# Sí va\n".encode(),
        "frontend/dist/assets/index.js": b"// construida",
        "frontend/dist/index.html": b"<!doctype html>",
        "frontend/index.html": b"<!doctype html>",
        "frontend/package.json": b"{}",
        "frontend/src/main.tsx": b"// fuente",
        "zz_ultima/nota.txt": b"va antes que la interfaz",
        "backend/datos/usuarios.sqlite3": b"base",
        "backend/datos/nota.txt": b"no viaja",
        "otra/copia.sqlite3": b"base",
        "otra/usuarios.sqlite3-wal": b"wal",
        "otra/usuarios.SQLITE3-shm": b"shm",
        "saves/Separar por zona.crucefuzzy.json": b'{"columnas": ["ZONA"]}',
        "copias/usuarios-20261108-0004.sqlite3": b"base",
        "copias/bajar-copia.log": b"Copia guardada",
        ".superpowers/sdd/plan/progress.md": b"# ledger",
        "despliegue/prueba.token": b"eyJ-token-de-mentira",
        "otra/tunel.TOKEN": b"eyJ-otro-token",
        "backend/rust/cruce_xlsx/Cargo.toml": b"[package]",
        "backend/rust/cruce_xlsx/src/lib.rs": b"// rust",
        "backend/rust/cruce_xlsx/target/release/basura.o": b"compilado",
        "ruedas/cruce_xlsx-0.1.0-cp313-abi3-win_amd64.whl": b"PK-rueda-windows",
        "ruedas/cruce_xlsx-0.1.0-cp313-abi3-manylinux_2_28_aarch64.whl": b"PK-rueda-arm",
        "ruedas/SHA256SUMS": b"abc  rueda\n",
    }
    for nombre, contenido in archivos.items():
        ruta = raiz / nombre
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(contenido)
    # Las ruedas, más nuevas que el código: empaquetar no debe intentar compilar.
    ahora = time.time()
    for ruta in (raiz / "ruedas").iterdir():
        os.utime(ruta, (ahora + 100, ahora + 100))
    return archivos


@pytest.mark.skipif(sys.platform != "win32", reason="empaquetar.ps1 es de Windows")
def test_empaquetar_deja_fuera_la_base_y_las_configuraciones(tmp_path: Path) -> None:
    """Sobre un proyecto de mentira, para no depender de que este tenga base: ni
    backend/datos ni ningún *.sqlite3 (con -wal y -shm) en ninguna carpeta, ni las
    configuraciones guardadas de saves/ (ni .superpowers/); los scripts de Linux sí, con sus saltos
    de Unix y sus acentos intactos, y docs/ también."""
    archivos = _proyecto_de_mentira(tmp_path / "PROYECTO")
    salida = tmp_path / "salida"
    salida.mkdir()

    with zipfile.ZipFile(
        _empaquetar(tmp_path / "PROYECTO" / "scripts" / "empaquetar.ps1", salida)
    ) as z:
        entradas = set(z.namelist())
        for nombre in (
            "scripts/instalar.sh",
            "despliegue/comun.sh",
            "despliegue/Caddyfile.plantilla",
        ):
            assert z.read(f"CRUCE_FUZZY/{nombre}") == archivos[nombre]
    assert entradas == {
        f"CRUCE_FUZZY/{nombre}"
        for nombre in archivos
        if not nombre.startswith(
            (
                "backend/datos/",
                "otra/",
                "saves/",
                "copias/",
                ".superpowers/",
                "backend/rust/cruce_xlsx/target/",
            )
        )
        and not nombre.lower().endswith(".token")
    }


@pytest.mark.skipif(sys.platform != "win32", reason="empaquetar.ps1 es de Windows")
def test_el_zip_no_lleva_tokens(tmp_path: Path) -> None:
    """Un token del túnel de Cloudflare, esté donde esté, no entra en el .zip."""
    _proyecto_de_mentira(tmp_path / "PROYECTO")
    salida = tmp_path / "salida"
    salida.mkdir()

    with zipfile.ZipFile(
        _empaquetar(tmp_path / "PROYECTO" / "scripts" / "empaquetar.ps1", salida)
    ) as z:
        entradas = z.namelist()
    assert not [e for e in entradas if e.lower().endswith(".token")]
    assert "CRUCE_FUZZY/despliegue/comun.sh" in entradas


@pytest.mark.skipif(sys.platform != "win32", reason="empaquetar.ps1 es de Windows")
def test_empaquetar_deja_la_interfaz_construida_al_final(tmp_path: Path) -> None:
    """Aunque haya carpetas que se recorren después (zz_ultima/) y la fuente de la
    interfaz junto a ella (frontend/src, package.json)."""
    _proyecto_de_mentira(tmp_path / "PROYECTO")
    salida = tmp_path / "salida"
    salida.mkdir()

    with zipfile.ZipFile(
        _empaquetar(tmp_path / "PROYECTO" / "scripts" / "empaquetar.ps1", salida)
    ) as z:
        entradas = z.namelist()
    _interfaz_al_final(entradas, "CRUCE_FUZZY")
    assert entradas[-2:] == [
        "CRUCE_FUZZY/frontend/dist/assets/index.js",
        "CRUCE_FUZZY/frontend/dist/index.html",
    ]


@pytest.mark.skipif(sys.platform != "win32", reason="empaquetar.ps1 es de Windows")
def test_la_version_del_zip_no_dice_de_menos(tmp_path: Path) -> None:
    """Ni calla un archivo nuevo sin añadir a git, ni hereda una versión vieja si git falla."""
    raiz = tmp_path / "PROYECTO"
    _proyecto_de_mentira(raiz)
    (raiz / "backend" / "version-instalada.txt").write_text("2020-01-01 abcdef1\n")

    def git(*orden: str) -> None:
        identidad = ["-c", "user.name=Prueba", "-c", "user.email=prueba@example.com"]
        subprocess.run(["git", "-C", raiz, *identidad, *orden], check=True, capture_output=True)

    def version(destino: str) -> str | None:
        salida = tmp_path / destino
        salida.mkdir()
        with zipfile.ZipFile(_empaquetar(raiz / "scripts" / "empaquetar.ps1", salida)) as z:
            nombre = "CRUCE_FUZZY/backend/version-instalada.txt"
            return z.read(nombre).decode() if nombre in z.namelist() else None

    git("init", "-q")
    assert version("sin-commits") is None
    git("add", "-A")
    git("commit", "-q", "-m", "Todo")
    limpia = version("limpia")
    assert limpia and re.fullmatch(r"\d{4}-\d\d-\d\d [0-9a-f]{7,40}\n", limpia)
    (raiz / "backend" / "nuevo.py").write_text("")
    assert version("con-uno-nuevo") == limpia.replace("\n", " con cambios\n")


def test_el_ojo_solo_si_el_tunel_propio_sigue_activado_o_en_marcha() -> None:
    """Que exista el archivo de la unidad no basta: uno ya desactivado y parado no hace
    nada, y el aviso pediría quitar lo que ya está quitado."""
    codigo = _instalar()
    (ojo,) = _indices(codigo, r"Ojo: sigue instalado el túnel propio")
    (cabecera,) = [c for c in _ramas_que_rodean(codigo, ojo) if "conector_activo" in c]
    assert '[ "$propio_activo" = si ]' in cabecera
    assert "-f " not in cabecera
    (marca,) = _indices(codigo, r"^\s*propio_activo=si$")
    condicion = _ramas_que_rodean(codigo, marca)[0]
    assert 'systemctl is-enabled --quiet "$SERVICIO_TUNEL"' in condicion
    assert 'systemctl is-active --quiet "$SERVICIO_TUNEL"' in condicion
    (inicial,) = _indices(codigo, r"^\s*propio_activo=no$")
    assert inicial < marca < ojo


BORRAR_UNIDAD_TUNEL = (
    "sudo rm /etc/systemd/system/cruce-fuzzy-tunel.service && sudo systemctl daemon-reload"
)


def test_quitar_el_tunel_borra_tambien_la_unidad() -> None:
    """Con la unidad desactivada pero en su sitio, el instalador de otro proyecto de la
    Pi podía tomarla por un túnel. El README y los dos avisos del instalador dicen que
    se borre, con el daemon-reload."""
    readme = _texto(RAIZ / "README.md")
    seccion = readme.split("**Quitar el túnel**", 1)[1].split("### ", 1)[0]
    bloque = seccion.split("```bash\n", 1)[1].split("```", 1)[0]
    assert BORRAR_UNIDAD_TUNEL in bloque.splitlines()
    assert bloque.splitlines().index("sudo systemctl disable --now cruce-fuzzy-tunel") == 0
    instalar = _texto(CARPETA_SCRIPTS / "instalar.sh")
    con_variables = "sudo rm $DIR_UNIDADES/$SERVICIO_TUNEL && sudo systemctl daemon-reload"
    assert instalar.count(con_variables) == 2
    comun = _texto(DESPLIEGUE / "comun.sh")
    assert "DIR_UNIDADES=/etc/systemd/system" in comun
    assert 'SERVICIO_TUNEL="cruce-fuzzy-tunel.service"' in comun or (
        "SERVICIO_TUNEL=cruce-fuzzy-tunel.service" in comun
    )


def test_comprobar_con_tunel_propio_mira_que_siga_la_lista_de_cloudflared() -> None:
    """Sin ninguna lista activa de pkg.cloudflare.com/cloudflared (la borró otro
    proyecto, o se comentó), cloudflared deja de actualizarse sin que nadie lo vea."""
    funcion = _comprobar_tunel()
    propio = _bloque_if(funcion, 'if [ -f "$TOKEN_TUNEL" ]; then')
    (i,) = [i for i, linea in enumerate(propio) if linea == "if ! hay_lista_cloudflare; then"]
    aviso = propio[i + 1]
    assert aviso.startswith('mal "')
    assert "ya no se actualizará" in aviso
    assert "sudo bash scripts/instalar.sh" in aviso
    cuerpo = _cuerpo_funcion(_comun(), "hay_lista_cloudflare")
    texto = "\n".join(cuerpo)
    assert "/etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources" in texto
    (linea,) = [linea for linea in cuerpo if "pkg" in linea and "grep -E" in linea]
    activa = _patron_grep(linea)
    assert activa.search(
        "deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] "
        "https://pkg.cloudflare.com/cloudflared any main"
    )
    assert activa.search("URIs: https://pkg.cloudflare.com/cloudflared")
    assert not activa.search("# deb https://pkg.cloudflare.com/cloudflared any main")
    assert not activa.search("deb https://deb.debian.org/debian trixie main")
    # Un .sources con «Enabled: no» tampoco cuenta.
    (linea,) = [linea for linea in cuerpo if "Enabled" in linea and "grep -" in linea]
    assert "*.sources" in linea
    (expresion,) = re.findall(r"grep -\w+ '([^']+)'", linea)
    desactivada = re.compile(expresion.replace("[[:space:]]", r"\s"), re.IGNORECASE)
    assert desactivada.search("Enabled: no")
    assert not desactivada.search("Enabled: yes")


# Carpetas de dependencias, generadas o de datos: sus .md no son del proyecto.
_FUERA_DE_LA_DOCUMENTACION = {".venv", ".tmp", "node_modules", "dist", "ruedas_arm", "datos"}


def _documentacion() -> list[Path]:
    return sorted(
        ruta
        for ruta in RAIZ.rglob("*.md")
        if not _FUERA_DE_LA_DOCUMENTACION & set(ruta.relative_to(RAIZ).parts)
    )


def test_la_documentacion_no_lleva_caracteres_de_control() -> None:
    """Un «\\b» escrito en un texto que se procesó como cadena de Python acabó como un
    retroceso (0x08) en «tests\\benchmark.py» del README y de CLAUDE.md: en pantalla no
    se ve, y la orden copiada no funciona. Fuera del tabulador y los saltos de línea,
    ningún carácter de control."""
    documentos = _documentacion()
    assert RAIZ / "README.md" in documentos and RAIZ / "CLAUDE.md" in documentos
    for ruta in documentos:
        datos = ruta.read_bytes()
        malos = [
            (posicion, hex(byte))
            for posicion, byte in enumerate(datos)
            if (byte < 0x20 and byte not in (0x09, 0x0A, 0x0D)) or byte == 0x7F
        ]
        assert not malos, f"{ruta.relative_to(RAIZ)}: {malos[:5]}"


# --- Sacar la copia de la base a otra PC ---------------------------------------------

COPIA_RECIENTE = RAIZ / "despliegue" / "cruce-copia-reciente.sh"
BAJAR_COPIA = CARPETA_SCRIPTS / "bajar-copia-base.ps1"


def test_copia_reciente_es_segura_para_su_regla_de_sudo() -> None:
    """La regla de sudo deja lanzarlo sin contraseña: no debe admitir argumentos, ni
    escribir nada, ni leer como root lo que el usuario del servicio pueda cambiar."""
    codigo = _lineas_de_codigo(_texto(COPIA_RECIENTE))
    texto = "\n".join(codigo)
    assert 'if [ "$#" -ne 0 ]; then' in texto
    assert "CARPETA=/var/lib/cruce_fuzzy/respaldos" in texto
    # Sólo archivos normales (no enlaces) y sólo las diarias.
    assert "-type f -name 'usuarios-*.sqlite3'" in texto
    # La lectura, como el usuario del servicio y sin terminal.
    assert re.search(r"setsid -w setpriv --reuid=\"\$USUARIO_SERVICIO\"", texto)
    assert 'cat -- "$CARPETA/$reciente" </dev/null' in texto
    # No escribe ningún archivo: las únicas redirecciones van a la salida de errores.
    for linea in codigo:
        for redireccion in re.findall(r"(?<![<2&])>+\s*(\S+)", linea):
            assert redireccion.startswith("&2"), linea


def _copia_reciente_simulada(tmp_path: Path) -> Path:
    """El script con la carpeta de prueba y `id`, `setsid` y `setpriv` simulados."""
    guion = _texto(COPIA_RECIENTE).replace(
        "CARPETA=/var/lib/cruce_fuzzy/respaldos", "CARPETA=respaldos"
    )
    (tmp_path / "copia.sh").write_bytes(guion.encode())
    simulados = tmp_path / "simulados"
    simulados.mkdir()
    for nombre, cuerpo in {
        "id": "echo 0",
        "setsid": '[ "$1" = -w ] && shift\nexec "$@"',
        "setpriv": 'while [ "${1#--}" != "$1" ]; do shift; done\nexec "$@"',
    }.items():
        (simulados / nombre).write_bytes(f"#!/bin/bash\n{cuerpo}\n".encode())
        # Sin el permiso de ejecución, en Linux el PATH no lo encuentra y se usa el de
        # verdad (en Windows no hace falta: así pasaba aquí y fallaba en la Pi).
        (simulados / nombre).chmod(0o755)
    (tmp_path / "respaldos").mkdir()
    return tmp_path


def _lanzar_copia_reciente(carpeta: Path, *argumentos: str) -> subprocess.CompletedProcess[bytes]:
    bash = _bash()
    assert bash is not None
    return subprocess.run(
        [bash, "-c", 'PATH="$PWD/simulados:$PATH" bash ./copia.sh "$@"', "_", *argumentos],
        cwd=carpeta,
        capture_output=True,
        timeout=60,
        check=False,
    )


def test_copia_reciente_da_la_diaria_mas_reciente_tal_cual(tmp_path: Path) -> None:
    if _bash() is None:
        pytest.skip("no hay bash en este equipo")
    carpeta = _copia_reciente_simulada(tmp_path)
    respaldos = carpeta / "respaldos"
    contenido = b"SQLite format 3\x00" + bytes(range(256)) + b"\r\n\x1a\x00fin"
    (respaldos / "usuarios-20261107-0002.sqlite3").write_bytes(b"vieja")
    (respaldos / "usuarios-20261108-0004.sqlite3").write_bytes(contenido)
    # Las de antes de actualizar o de volver son de otra versión: no cuentan aunque
    # sean más recientes. Ni una a medias.
    (respaldos / "antes-de-actualizar-20261109-0100.sqlite3").write_bytes(b"otra")
    (respaldos / "usuarios-20261109-0000.sqlite3.parcial-12").write_bytes(b"a medias")
    resultado = _lanzar_copia_reciente(carpeta)
    assert resultado.returncode == 0, resultado.stderr
    assert resultado.stdout == contenido
    assert resultado.stderr.decode().strip() == "usuarios-20261108-0004.sqlite3"


def test_copia_reciente_sin_copias_o_con_argumentos(tmp_path: Path) -> None:
    if _bash() is None:
        pytest.skip("no hay bash en este equipo")
    carpeta = _copia_reciente_simulada(tmp_path)
    vacia = _lanzar_copia_reciente(carpeta)
    assert vacia.returncode == 3
    assert vacia.stdout == b""
    assert "No hay ninguna copia diaria" in vacia.stderr.decode()
    (carpeta / "respaldos" / "usuarios-20261108-0004.sqlite3").write_bytes(b"SQLite")
    con_argumento = _lanzar_copia_reciente(carpeta, "/etc/shadow")
    assert con_argumento.returncode == 2
    assert con_argumento.stdout == b""


def test_bajar_copia_es_un_ps1_de_windows() -> None:
    """Con BOM, como empaquetar.ps1: sin ella, PowerShell 5.1 lee los acentos como ANSI."""
    contenido = BAJAR_COPIA.read_bytes()
    assert contenido.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" in contenido
    assert b"\n" not in contenido.replace(b"\r\n", b"")
    texto = contenido.decode("utf-8-sig")
    # Sin preguntar nada (tarea programada) y sin contraseñas.
    assert "BatchMode=yes" in texto
    assert "sudo -n /usr/local/sbin/cruce-copia-reciente" in texto
    assert not re.search(r"(?i)password|contrase\w*\s*=", texto)


_SSH_FALSO = """\
import os, sys, pathlib
if sys.argv[1:] == ["-Q", "kex"]:
    clasicos = ["diffie-hellman-group14-sha256", "curve25519-sha256"]
    pq = {
        "pq": ["sntrup761x25519-sha512", "sntrup761x25519-sha512@openssh.com",
               "mlkem768x25519-sha256"],
        "solo_sntrup": ["sntrup761x25519-sha512@openssh.com"],
        "clasico": [],
    }[os.environ.get("KEX_SSH", "pq")]
    print("\\n".join(clasicos + pq))
    sys.exit(0)
pathlib.Path(os.environ["ARGS_SSH"]).write_text(" ".join(sys.argv[1:]), encoding="utf-8")
modo = os.environ["MODO_SSH"]
base = pathlib.Path(os.environ["BASE_SSH"]).read_bytes()
if modo == "falla":
    sys.stderr.write("No hay ninguna copia diaria en /var/lib/cruce_fuzzy/respaldos.\\n")
    sys.exit(3)
nombre = {
    "bien": "usuarios-20261108-0004.sqlite3",
    "otra": "usuarios-20261109-0004.sqlite3",
    "tercera": "usuarios-20261110-0004.sqlite3",
    "basura": "usuarios-20261108-0004.sqlite3",
    "nombre_raro": "..\\\\..\\\\fuera.sqlite3",
}[modo]
sys.stderr.write(nombre + "\\n")
sys.stdout.buffer.write(b"hola" if modo == "basura" else base)
"""


def _bajar_copia(
    tmp_path: Path,
    modo: str,
    carpeta: Path,
    conservar: int = 30,
    con_python: bool = True,
    kex: str = "pq",
    ruta_ssh: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Lanza bajar-copia-base.ps1 con un `ssh` falso que hace lo que dice ``modo``."""
    import os
    import sqlite3

    base = tmp_path / "base_de_prueba.sqlite3"
    if not base.exists():
        conexion = sqlite3.connect(base)
        conexion.execute("CREATE TABLE usuarios (usuario TEXT)")
        conexion.execute("INSERT INTO usuarios VALUES ('ana')")
        conexion.commit()
        conexion.close()
    # Con un espacio en la ruta, como la de «Program Files».
    falsos = tmp_path / "ssh falsos"
    falsos.mkdir(exist_ok=True)
    (falsos / "ssh_falso.py").write_text(_SSH_FALSO, encoding="utf-8")
    (falsos / "ssh.bat").write_text(
        f'@"{sys.executable}" "{falsos / "ssh_falso.py"}" %*\r\n', encoding="ascii"
    )
    entorno = dict(os.environ)
    entorno["PATH"] = f"{falsos};{entorno['PATH']}"
    entorno["MODO_SSH"] = modo
    entorno["BASE_SSH"] = str(base)
    entorno["KEX_SSH"] = kex
    entorno["ARGS_SSH"] = str(tmp_path / "argumentos_ssh.txt")
    return subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(BAJAR_COPIA),
            "-Equipo",
            "ana@pi",
            "-Carpeta",
            str(carpeta),
            "-Conservar",
            str(conservar),
            *(["-Python", sys.executable] if con_python else []),
            *(["-Ssh", str(falsos / "ssh.bat")] if ruta_ssh else []),
        ],
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )


@pytest.mark.skipif(sys.platform != "win32", reason="bajar-copia-base.ps1 es de Windows")
def test_bajar_copia_guarda_comprueba_y_conserva(tmp_path: Path) -> None:
    carpeta = tmp_path / "copias"
    primera = _bajar_copia(tmp_path, "bien", carpeta, conservar=2)
    assert primera.returncode == 0, primera.stdout + primera.stderr
    guardada = carpeta / "usuarios-20261108-0004.sqlite3"
    # Byte a byte: cmd no la trata como texto.
    assert guardada.read_bytes() == (tmp_path / "base_de_prueba.sqlite3").read_bytes()
    # Otra vez la misma: no se pisa.
    assert _bajar_copia(tmp_path, "bien", carpeta, conservar=2).returncode == 0
    assert _bajar_copia(tmp_path, "otra", carpeta, conservar=2).returncode == 0
    assert _bajar_copia(tmp_path, "tercera", carpeta, conservar=2).returncode == 0
    copias = sorted(p.name for p in carpeta.glob("usuarios-*.sqlite3"))
    assert copias == ["usuarios-20261109-0004.sqlite3", "usuarios-20261110-0004.sqlite3"]
    registro = (carpeta / "bajar-copia.log").read_text(encoding="utf-8-sig")
    assert "ya estaba" in registro
    assert "copias antiguas" in registro
    assert not list(carpeta.glob(".parcial-*"))


@pytest.mark.skipif(sys.platform != "win32", reason="bajar-copia-base.ps1 es de Windows")
@pytest.mark.parametrize(
    ("modo", "en_registro"),
    [("falla", "No hay ninguna copia diaria"), ("basura", "no es una base SQLite")],
)
def test_bajar_copia_que_falla_no_deja_nada(tmp_path: Path, modo: str, en_registro: str) -> None:
    carpeta = tmp_path / "copias"
    resultado = _bajar_copia(tmp_path, modo, carpeta)
    assert resultado.returncode == 1
    assert not list(carpeta.glob("*.sqlite3"))
    assert not list(carpeta.glob(".parcial-*"))
    assert en_registro in (carpeta / "bajar-copia.log").read_text(encoding="utf-8-sig")


@pytest.mark.skipif(sys.platform != "win32", reason="bajar-copia-base.ps1 es de Windows")
def test_bajar_copia_no_usa_un_nombre_que_venga_de_fuera(tmp_path: Path) -> None:
    carpeta = tmp_path / "copias"
    assert _bajar_copia(tmp_path, "nombre_raro", carpeta).returncode == 0
    assert not (tmp_path / "fuera.sqlite3").exists()
    (guardada,) = carpeta.glob("usuarios-*.sqlite3")
    assert re.fullmatch(r"usuarios-\d{8}-\d{4}\.sqlite3", guardada.name)


@pytest.mark.skipif(sys.platform != "win32", reason="bajar-copia-base.ps1 es de Windows")
@pytest.mark.parametrize(
    ("kex", "esperados"),
    [
        ("pq", "mlkem768x25519-sha256,sntrup761x25519-sha512,sntrup761x25519-sha512@openssh.com"),
        ("solo_sntrup", "sntrup761x25519-sha512@openssh.com"),
    ],
)
def test_bajar_copia_exige_intercambio_poscuantico(
    tmp_path: Path, kex: str, esperados: str
) -> None:
    """Auditoría criptográfica de 12-2026: la copia sólo viaja con un intercambio de
    claves poscuántico, con los que conozca ese ssh (uno que no conoce haría fallar a ssh)."""
    carpeta = tmp_path / "copias"
    resultado = _bajar_copia(tmp_path, "bien", carpeta, kex=kex, ruta_ssh=True)
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    argumentos = (tmp_path / "argumentos_ssh.txt").read_text(encoding="utf-8")
    assert f"-o KexAlgorithms={esperados} " in argumentos
    assert (carpeta / "usuarios-20261108-0004.sqlite3").is_file()


@pytest.mark.skipif(sys.platform != "win32", reason="bajar-copia-base.ps1 es de Windows")
def test_bajar_copia_con_un_ssh_sin_poscuantico_no_se_conecta(tmp_path: Path) -> None:
    """El ssh de Windows 9.5p2 sólo tiene intercambios clásicos: no se conecta y el
    registro dice qué instalar y cómo decirle al script cuál usar."""
    carpeta = tmp_path / "copias"
    resultado = _bajar_copia(tmp_path, "bien", carpeta, kex="clasico")
    assert resultado.returncode == 1
    assert not (tmp_path / "argumentos_ssh.txt").exists()
    assert not list(carpeta.glob("*.sqlite3"))
    registro = (carpeta / "bajar-copia.log").read_text(encoding="utf-8-sig")
    assert "poscuántico" in registro
    assert "winget install Microsoft.OpenSSH.Preview" in registro
    assert "-Ssh" in registro


@pytest.mark.skipif(sys.platform != "win32", reason="bajar-copia-base.ps1 es de Windows")
def test_bajar_copia_sin_decir_el_python(tmp_path: Path) -> None:
    """Como en la tarea programada, sin -Python: en PowerShell 5.1 $PSScriptRoot está
    vacío en los valores por defecto de los parámetros, y así fallaba al empezar."""
    carpeta = tmp_path / "copias"
    resultado = _bajar_copia(tmp_path, "bien", carpeta, con_python=False)
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert (carpeta / "usuarios-20261108-0004.sqlite3").is_file()


# --- Actualizar con menos tiempo parado ----------------------------------------------


def _flujo_de_actualizar() -> list[str]:
    """Las órdenes del flujo principal de actualizar.sh (desde el paso 1), sin funciones."""
    codigo = [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "actualizar.sh")]
    inicio = codigo.index('paso "Paso 1 de 5: comprobando el sistema y la instalación"')
    return codigo[inicio:]


def test_actualizar_prepara_la_nueva_antes_de_parar() -> None:
    """Copiar el código e instalar las bibliotecas no necesitan la aplicación parada:
    se hacen en /opt/cruce_fuzzy.nueva antes de pararla. Con el servicio parado sólo
    quedan el cambio de carpetas, las unidades, Caddy y el arranque."""
    flujo = _flujo_de_actualizar()
    preparar = flujo.index("preparar_la_nueva")
    parar = flujo.index("copiar_la_base_y_parar --antes-de-actualizar")
    assert preparar < parar
    for orden in ("copiar_codigo", "instalar_entorno_python", "reutilizar_venv", "pip "):
        assert not [linea for linea in flujo[parar:] if orden in linea], orden
    # Después de parar, la nueva se pone con un mv.
    assert 'if ! mv -- "$DIR_NUEVA" "$DIR_CODIGO"; then' in flujo[parar:]
    texto = _texto(CARPETA_SCRIPTS / "actualizar.sh")
    assert 'DIR_NUEVA="$DIR_CODIGO.nueva"' in texto
    # Y se dice cuánto estuvo parada.
    assert "La aplicación estuvo parada $((SECONDS - PARADA_DESDE)) s." in texto
    assert "un minuto o dos" not in texto


def test_actualizar_no_deja_restos_de_la_nueva() -> None:
    """Un resto de una actualización cortada se quita al empezar; una falla al
    prepararla quita lo preparado y dice que no se cambió nada; y una salida a medias
    (Ctrl+C) tampoco la deja."""
    codigo = [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "actualizar.sh")]
    preparar = _cuerpo_funcion(codigo, "preparar_la_nueva")
    assert 'if [ -e "$DIR_NUEVA" ] && ! rm -rf -- "$DIR_NUEVA"; then' in preparar
    fallo = "\n".join(_cuerpo_funcion(codigo, "fallar_preparando"))
    assert 'rm -rf -- "$DIR_NUEVA" || true' in fallo
    assert "No se cambió nada y la aplicación sigue en marcha." in fallo
    salida = _cuerpo_funcion(codigo, "al_salir")
    assert 'if [ "$codigo" -ne 0 ] && [ -e "$DIR_NUEVA" ]; then' in salida


def test_ningun_script_usa_los_ejecutables_sueltos_del_venv() -> None:
    """El venv se prepara en /opt/cruce_fuzzy.nueva y se mueve a /opt/cruce_fuzzy:
    los ejecutables de venv/bin (pip, uvicorn…) llevan dentro la carpeta donde se
    crearon y dejarían de funcionar. Todo se lanza como «venv/bin/python -m …»."""
    archivos = [*SCRIPTS_SH, *sorted(DESPLIEGUE.glob("*.service"))]
    for archivo in archivos:
        for linea in _codigo(archivo):
            for uso in re.findall(r"venv/bin/([A-Za-z0-9_.-]+)", linea):
                assert re.fullmatch(r"python3?", uso), (archivo.name, linea.strip())


_PS1_CONSTRUIR = CARPETA_SCRIPTS / "construir_rust.ps1"


def test_construir_rust_tiene_bom_y_saltos_de_windows() -> None:
    contenido = _PS1_CONSTRUIR.read_bytes()
    assert contenido.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" in contenido
    assert b"\n" not in contenido.replace(b"\r\n", b"")


def test_construir_rust_compila_las_dos_ruedas() -> None:
    texto = _PS1_CONSTRUIR.read_bytes().decode("utf-8-sig")
    assert "--target x86_64-pc-windows-msvc" in texto
    assert "--target aarch64-unknown-linux-gnu" in texto
    assert "--zig" in texto
    assert "--compatibility manylinux_2_28" in texto
    assert "SHA256SUMS" in texto
    assert "UTF8Encoding($false)" in texto  # sin BOM
    assert "`n" in texto  # saltos de Unix en SHA256SUMS
    # Borra las ruedas viejas antes de compilar.
    assert texto.index("Remove-Item") < texto.index("maturin build")
    # Mensajes en español cuando falta algo.
    for frase in ("No se encontró cargo", "Falta el destino de Rust", "No se encontró maturin"):
        assert frase in texto


@pytest.mark.skipif(sys.platform != "win32", reason="empaquetar.ps1 es de Windows")
def test_zip_lleva_las_ruedas_y_no_target(tmp_path: Path) -> None:
    archivos = _proyecto_de_mentira(tmp_path / "PROYECTO")
    salida = tmp_path / "salida"
    salida.mkdir()

    with zipfile.ZipFile(
        _empaquetar(tmp_path / "PROYECTO" / "scripts" / "empaquetar.ps1", salida)
    ) as z:
        entradas = z.namelist()
        for nombre, contenido in archivos.items():
            if nombre.startswith("ruedas/"):
                assert z.read(f"CRUCE_FUZZY/{nombre}") == contenido
    assert not [e for e in entradas if "/target/" in e]
    assert len([e for e in entradas if e.startswith("CRUCE_FUZZY/ruedas/")]) == 3


def _construir_falso(raiz: Path, codigo_salida: int) -> None:
    """Un construir_rust.ps1 que deja ruedas nuevas (o sale con el código dado)."""
    cuerpo = (
        "param([string]$Raiz)\r\n"
        f"if ({codigo_salida} -ne 0) {{ exit {codigo_salida} }}\r\n"
        "$r = Join-Path $Raiz 'ruedas'\r\n"
        "Get-ChildItem -LiteralPath $r -Filter 'cruce_xlsx-*.whl' | Remove-Item -Force\r\n"
        "foreach ($n in 'win_amd64', 'manylinux_2_28_aarch64') {\r\n"
        '  Set-Content -LiteralPath (Join-Path $r "cruce_xlsx-0.2.0-abi3-$n.whl") -Value 1\r\n'
        "}\r\n"
        "Set-Content -LiteralPath (Join-Path $r 'SHA256SUMS') -Value 'x'\r\n"
    )
    (raiz / "scripts" / "construir_rust.ps1").write_bytes(b"\xef\xbb\xbf" + cuerpo.encode())


@pytest.mark.skipif(sys.platform != "win32", reason="empaquetar.ps1 es de Windows")
def test_empaquetar_recompila_si_el_rust_es_mas_nuevo(tmp_path: Path) -> None:
    raiz = tmp_path / "PROYECTO"
    _proyecto_de_mentira(raiz)
    for ruta in (raiz / "ruedas").iterdir():
        ruta.unlink()
    for nombre in (
        "cruce_xlsx-0.1.0-cp313-abi3-win_amd64.whl",
        "cruce_xlsx-0.1.0-cp313-abi3-manylinux_2_28_aarch64.whl",
        "SHA256SUMS",
    ):
        (raiz / "ruedas" / nombre).write_bytes(b"vieja")
        os.utime(raiz / "ruedas" / nombre, (time.time() - 1000, time.time() - 1000))
    _construir_falso(raiz, 0)
    salida = tmp_path / "salida"
    salida.mkdir()

    with zipfile.ZipFile(_empaquetar(raiz / "scripts" / "empaquetar.ps1", salida)) as z:
        contenidos = {e: z.read(e) for e in z.namelist() if e.startswith("CRUCE_FUZZY/ruedas/")}
    assert any("0.2.0" in e for e in contenidos)


@pytest.mark.skipif(sys.platform != "win32", reason="empaquetar.ps1 es de Windows")
def test_empaquetar_falla_sin_poder_compilar(tmp_path: Path) -> None:
    raiz = tmp_path / "PROYECTO"
    _proyecto_de_mentira(raiz)
    (raiz / "backend/rust/cruce_xlsx/src/lib.rs").write_bytes(b"// cambiado")
    os.utime(raiz / "backend/rust/cruce_xlsx/src/lib.rs", (time.time() + 500, time.time() + 500))
    _construir_falso(raiz, 1)
    salida = tmp_path / "salida"
    salida.mkdir()

    resultado = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            raiz / "scripts" / "empaquetar.ps1",
            salida,
        ],
        capture_output=True,
        timeout=300,
        check=False,
    )
    assert resultado.returncode != 0
    assert not list(salida.glob("*.zip*"))


@pytest.mark.skipif(sys.platform != "win32", reason="empaquetar.ps1 es de Windows")
def test_empaquetar_falla_si_tras_compilar_siguen_viejas(tmp_path: Path) -> None:
    """Un construir_rust.ps1 que sale bien pero no deja ruedas al día: sin .zip."""
    raiz = tmp_path / "PROYECTO"
    _proyecto_de_mentira(raiz)
    (raiz / "backend/rust/cruce_xlsx/src/lib.rs").write_bytes(b"// cambiado")
    os.utime(raiz / "backend/rust/cruce_xlsx/src/lib.rs", (time.time() + 500, time.time() + 500))
    (raiz / "scripts" / "construir_rust.ps1").write_bytes(
        b"\xef\xbb\xbfparam([string]$Raiz)\r\nexit 0\r\n"
    )
    salida = tmp_path / "salida"
    salida.mkdir()

    resultado = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(raiz / "scripts" / "empaquetar.ps1"),
            str(salida),
        ],
        capture_output=True,
        timeout=300,
        check=False,
    )
    assert resultado.returncode != 0
    assert not list(salida.glob("*.zip*"))


# --- La rueda del escritor .xlsx en Rust (spec del escritor, §5.3 y §5.4) -----


def test_instalar_entorno_python_instala_la_rueda_tras_el_bloqueado() -> None:
    """La rueda va después de la lista de Linux (con --no-deps no entra nada más) y antes
    de la marca del venv: un venv sin la rueda no está completo."""
    comun = _comun()
    assert "MARCA_RUEDA=rueda-rust-instalada.txt" in comun
    cuerpo = _cuerpo_funcion(comun, "instalar_entorno_python")
    lista = next(i for i, linea in enumerate(cuerpo) if '-r "$lista"' in linea)
    rueda = cuerpo.index('if ! instalar_rueda_rust "$destino"; then')
    marca = cuerpo.index('cp "$lista" "$destino/venv/$MARCA_VENV"')
    assert lista < rueda < marca
    assert cuerpo[rueda + 1].startswith("fallar ")


def _guion_rueda(tmp_path: Path, destino: Path) -> Path:
    """Un guion con las funciones de la rueda de comun.sh, ejecutadas sobre ``destino``."""
    comun = _comun()
    (definicion,) = [linea for linea in comun if linea.startswith("MARCA_RUEDA=")]
    funciones = "\n".join(
        "\n".join(_cuerpo_funcion(comun, nombre))
        for nombre in ("linea_rueda_arm", "rueda_al_dia", "instalar_rueda_rust")
    )
    guion = tmp_path / "prueba.sh"
    guion.write_bytes(
        (
            f"set -euo pipefail\n{definicion}\n{funciones}\n"
            'estado=0\ninstalar_rueda_rust "$1" || estado=$?\n'
            'if rueda_al_dia "$1"; then al_dia=si; else al_dia=no; fi\n'
            'printf "%s|%s" "$estado" "$al_dia"\n'
        ).encode()
    )
    # Un python falso que apunta sus argumentos (pip install y pip check).
    binarios = destino / "venv" / "bin"
    binarios.mkdir(parents=True)
    (binarios / "python").write_bytes(
        b'#!/bin/sh\necho "$@" >> "$(dirname "$0")/llamadas.txt"\n'
        b'if [ "$*" = "-B -c import cruce_xlsx" ] && [ -f "$(dirname "$0")/no_carga" ]; then\n'
        b"    exit 1\nfi\n"
    )
    (binarios / "python").chmod(0o755)  # en Linux, sin él no se puede ejecutar
    return guion


@pytest.mark.parametrize("huella_buena", [True, False], ids=["buena", "no-cuadra"])
def test_instalar_rueda_rust_comprueba_la_huella_y_no_baja_nada(
    tmp_path: Path, huella_buena: bool
) -> None:
    """sha256sum -c antes de instalar, y pip sin índice ni dependencias: en la Pi no se
    baja ni se compila nada. Una huella que no cuadra no llega a pip."""
    cuerpo = " ".join(_cuerpo_funcion(_comun(), "instalar_rueda_rust"))
    assert "sha256sum -c" in cuerpo
    assert "--no-index --no-deps --force-reinstall" in cuerpo
    assert "--index-url" not in cuerpo and "pip download" not in cuerpo
    assert "fallar " not in cuerpo  # la llaman desde subshells y desde fallar_preparando

    bash = _bash()
    if bash is None:
        pytest.skip("no hay bash en este equipo")
    destino = tmp_path / "destino"
    ruedas = destino / "ruedas"
    ruedas.mkdir(parents=True)
    nombre = "cruce_xlsx-0.1.0-cp313-abi3-manylinux_2_28_aarch64.whl"
    windows = "cruce_xlsx-0.1.0-cp313-abi3-win_amd64.whl"
    (ruedas / nombre).write_bytes(b"PK-rueda-arm")
    (ruedas / windows).write_bytes(b"PK-rueda-win")
    huella = hashlib.sha256(b"PK-rueda-arm" if huella_buena else b"otra").hexdigest()
    linea = f"{huella}  {nombre}"
    (ruedas / "SHA256SUMS").write_bytes(
        f"{hashlib.sha256(b'PK-rueda-win').hexdigest()}  {windows}\n{linea}\n".encode()
    )
    guion = _guion_rueda(tmp_path, destino)
    resultado = subprocess.run(
        [bash, guion.as_posix(), destino.as_posix()], capture_output=True, check=False
    )
    assert resultado.returncode == 0, resultado.stderr
    llamadas = destino / "venv" / "bin" / "llamadas.txt"
    marca = destino / "venv" / "rueda-rust-instalada.txt"
    if huella_buena:
        assert resultado.stdout == b"0|si"
        ordenes = llamadas.read_text().splitlines()
        assert len(ordenes) == 3
        assert ordenes[0].startswith("-m pip install ")
        assert "--no-index --no-deps --force-reinstall" in ordenes[0]
        assert ordenes[0].endswith(f"/ruedas/{nombre}")
        assert ordenes[1] == "-m pip check"
        assert ordenes[2] == "-B -c import cruce_xlsx"
        assert marca.read_bytes() == f"{linea}\n".encode()
    else:
        assert resultado.stdout == b"1|no"
        assert not llamadas.exists()
        assert not marca.exists()
        assert "huella" in resultado.stderr.decode("utf-8")


def test_instalar_rueda_rust_falla_si_la_rueda_no_carga(tmp_path: Path) -> None:
    """Una rueda que se instala pero no se importa en la Pi: 1, sin marca y con el porqué."""
    bash = _bash()
    if bash is None:
        pytest.skip("no hay bash en este equipo")
    destino = tmp_path / "destino"
    ruedas = destino / "ruedas"
    ruedas.mkdir(parents=True)
    nombre = "cruce_xlsx-0.1.0-cp313-abi3-manylinux_2_28_aarch64.whl"
    (ruedas / nombre).write_bytes(b"PK-rueda-arm")
    (ruedas / "SHA256SUMS").write_bytes(
        f"{hashlib.sha256(b'PK-rueda-arm').hexdigest()}  {nombre}\n".encode()
    )
    guion = _guion_rueda(tmp_path, destino)
    (destino / "venv" / "bin" / "no_carga").write_bytes(b"")
    resultado = subprocess.run(
        [bash, guion.as_posix(), destino.as_posix()], capture_output=True, check=False
    )
    assert resultado.returncode == 0, resultado.stderr
    assert resultado.stdout == b"1|no"
    assert not (destino / "venv" / "rueda-rust-instalada.txt").exists()
    assert "no carga" in resultado.stderr.decode("utf-8")


def test_linea_rueda_arm_exige_exactamente_una(tmp_path: Path) -> None:
    """Sin SHA256SUMS, sin la línea de ARM o con dos, no hay rueda que instalar: 1."""
    bash = _bash()
    if bash is None:
        pytest.skip("no hay bash en este equipo")
    funcion = "\n".join(_cuerpo_funcion(_comun(), "linea_rueda_arm"))
    guion = tmp_path / "prueba.sh"
    guion.write_bytes(
        (
            f"set -euo pipefail\n{funcion}\n"
            'if linea="$(linea_rueda_arm "$1")"; then printf "%s" "$linea"; '
            "else printf no; fi\n"
        ).encode()
    )
    arm = "a" * 64 + "  cruce_xlsx-0.1.0-cp313-abi3-manylinux_2_28_aarch64.whl"
    win = "b" * 64 + "  cruce_xlsx-0.1.0-cp313-abi3-win_amd64.whl"
    otra = "c" * 64 + "  cruce_xlsx-0.2.0-cp313-abi3-manylinux_2_28_aarch64.whl"
    casos: list[tuple[str | None, str]] = [
        (None, "no"),
        (f"{win}\n", "no"),
        (f"{win}\n{arm}\n", arm),
        (f"{arm}\n{otra}\n", "no"),
    ]
    for numero, (contenido, esperado) in enumerate(casos):
        destino = tmp_path / f"destino{numero}"
        (destino / "ruedas").mkdir(parents=True)
        if contenido is not None:
            (destino / "ruedas" / "SHA256SUMS").write_bytes(contenido.encode())
        resultado = subprocess.run(
            [bash, guion.as_posix(), destino.as_posix()], capture_output=True, check=False
        )
        assert resultado.returncode == 0, resultado.stderr
        assert resultado.stdout.decode() == esperado, contenido


def test_instalar_rueda_rust_no_escribe_dentro_de_la_marca_enlazada() -> None:
    """El venv reutilizado lleva enlaces duros: escribir la marca encima cambiaría también
    la de la versión instalada. Se escribe otra y se renombra encima."""
    cuerpo = _cuerpo_funcion(_comun(), "instalar_rueda_rust")
    texto = "\n".join(cuerpo)
    assert '> "$destino/venv/$MARCA_RUEDA"' not in texto
    assert '> "$marca"' not in texto
    assert 'mv -f -- "$marca.nueva" "$marca" || return 1' in cuerpo


def test_actualizar_reinstala_la_rueda_si_cambio_su_huella() -> None:
    """Spec del escritor, §5.3: con la lista igual se aprovecha el venv y, si la huella de
    la rueda cambió, se reinstala sólo la rueda, sin internet. Si no se puede, nada cambia."""
    cuerpo = _cuerpo_funcion(_actualizar(), "preparar_la_nueva")
    reutilizar = next(i for i, linea in enumerate(cuerpo) if "reutilizar_venv" in linea)
    rueda = cuerpo.index('if ! rueda_al_dia "$DIR_NUEVA"; then')
    assert reutilizar < rueda
    bloque = _bloque_if(cuerpo, cuerpo[rueda])
    instalar = bloque.index('if ! instalar_rueda_rust "$DIR_NUEVA"; then')
    assert bloque[instalar + 1].startswith("fallar_preparando ")
    # Al día: la marca es la línea de SHA256SUMS de la versión nueva.
    al_dia = " ".join(_cuerpo_funcion(_comun(), "rueda_al_dia"))
    assert 'linea_rueda_arm "$destino"' in al_dia
    assert '"$destino/venv/$MARCA_RUEDA"' in al_dia


def test_instalacion_cortada_instala_la_rueda_en_el_entorno_aprovechado() -> None:
    codigo = [linea.strip() for linea in _instalar()]
    devolver = codigo.index('mv -- "$entorno_aparte" "$DIR_CODIGO/venv"')
    rueda = codigo.index('if ! rueda_al_dia "$DIR_CODIGO"; then', devolver)
    bloque = _bloque_if(codigo, codigo[rueda])
    instalar = bloque.index('if ! instalar_rueda_rust "$DIR_CODIGO"; then')
    assert bloque[instalar + 1].startswith("fallar ")


def test_comprobar_mira_el_escritor_de_rust() -> None:
    codigo = [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "comprobar.sh")]
    servicios = _cuerpo_funcion(codigo, "comprobar_servicios")
    (cabecera,) = [linea for linea in servicios if "import cruce_xlsx" in linea]
    assert cabecera.startswith(
        "if como_cruce \"$DIR_CODIGO/venv/bin/python\" -c 'import cruce_xlsx'"
    )
    bloque = " ".join(_bloque_if(servicios, cabecera))
    assert 'bien "El escritor .xlsx rápido (Rust) está instalado."' in bloque
    (texto_mal,) = re.findall(r'mal "([^"]*)"', bloque)
    assert "más lent" in texto_mal
    assert "actualizar.sh" in texto_mal and "ruedas/" in texto_mal


def test_comprobar_pruebas_mide_la_descarga_con_los_dos_escritores() -> None:
    codigo = [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "comprobar.sh")]
    pruebas = _cuerpo_funcion(codigo, "pasar_pruebas")
    (concurrencia,) = [i for i, linea in enumerate(pruebas) if "--concurrencia" in linea]
    for escritor in ("rust", "xlsxwriter"):
        orden = (
            'if aislado "$DIR_PRUEBAS/venv/bin/python" tests/benchmark.py --descarga '
            f"--escritor {escritor}; then"
        )
        assert concurrencia < pruebas.index(orden)
        bloque = _bloque_if(pruebas, orden)
        assert any(linea.startswith("bien ") for linea in bloque)
        assert any(linea.startswith("mal ") for linea in bloque)
        texto = "\n".join(bloque)
        assert "sin compararlas" in texto
        assert not re.search(r"\d+[.,]\d+ ?s\b|\bMB\b", texto)


def test_iniciar_bat_instala_la_rueda_si_esta() -> None:
    lineas = _texto(CARPETA_SCRIPTS / "iniciar.bat").splitlines()
    codigo = [linea.strip() for linea in lineas if not linea.strip().upper().startswith("REM")]
    bloqueado = next(i for i, linea in enumerate(codigo) if "requirements-bloqueado.txt" in linea)
    (busca,) = [linea for linea in codigo if "ruedas\\cruce_xlsx-*-win_amd64.whl" in linea]
    assert busca.startswith("for %%W in (")
    (instala,) = [linea for linea in codigo if "pip install" in linea and "RUEDA" in linea]
    assert "--no-index --no-deps --force-reinstall --quiet" in instala
    assert bloqueado < codigo.index(instala)
    # Sin rueda, o si no instala, un aviso y sigue: nunca a :fallo_dependencias.
    assert "if not defined RUEDA goto :sin_rueda" in codigo
    sin_rueda = codigo.index(":sin_rueda")
    assert codigo[sin_rueda + 1].startswith("echo   [AVISO]")
    assert "if errorlevel 1 goto :fallo_rueda" in codigo
    fallo = codigo.index(":fallo_rueda")
    assert codigo[fallo + 1].startswith("echo   [AVISO]")
    assert ":rueda_lista" in codigo
    contenido = (CARPETA_SCRIPTS / "iniciar.bat").read_bytes()
    assert contenido.isascii()
    assert contenido.count(b"\n") == contenido.count(b"\r\n")


def test_iniciar_sh_instala_la_rueda_en_arm() -> None:
    codigo = [linea.strip() for linea in _codigo(CARPETA_SCRIPTS / "iniciar.sh")]
    texto = "\n".join(codigo)
    assert 'if [ "$(uname -m)" = aarch64 ]; then' in codigo
    (instala,) = [i for i, linea in enumerate(codigo) if linea.endswith('"$RUEDA"; then')]
    orden = " ".join(codigo[instala - 1 : instala + 1])
    assert '"$PY" -m pip install ' in orden
    assert "--no-index --no-deps --force-reinstall" in orden
    lista = next(i for i, linea in enumerate(codigo) if '-r "$LISTA"' in linea)
    assert lista < instala
    assert "ruedas/cruce_xlsx-*_aarch64.whl" in texto
    # Sin rueda, en otra máquina o si no instala: aviso y sigue (nunca fallar).
    ordenes = _ordenes_completas(codigo)
    avisos = [orden for orden in ordenes if orden.startswith('aviso "') and "xlsxwriter" in orden]
    assert len(avisos) == 3  # sin rueda, si no instala y en otra máquina
    assert all("Se sigue." in aviso for aviso in avisos)
    assert not any(linea.startswith("fallar") and "rueda" in linea for linea in codigo)


# --- hooks de git (.githooks) ----------------------------------------------------------

HOOKS = RAIZ / ".githooks"
_LO_PRIVADO = "10.20.30.40"


def _git(
    carpeta: Path, *argumentos: str, comprobar: bool = True
) -> subprocess.CompletedProcess[str]:
    entorno = dict(os.environ)
    for clave, valor in (("NAME", "Prueba"), ("EMAIL", "prueba@ejemplo.invalid")):
        entorno[f"GIT_AUTHOR_{clave}"] = valor
        entorno[f"GIT_COMMITTER_{clave}"] = valor
    return subprocess.run(
        ["git", "-C", str(carpeta), *argumentos],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=entorno,
        timeout=120,
        check=comprobar,
    )


def _repo_con_hooks(
    tmp_path: Path, lista: str | None = "# lo privado\n10\\.20\\.30\\.40\n"
) -> Path:
    """Un repositorio con los hooks del proyecto y una lista fuera de él (si se da)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "core.hooksPath", HOOKS.as_posix())
    if lista is not None:
        archivo = tmp_path / "vigilar-publico.txt"
        archivo.write_text(lista, encoding="utf-8")
        _git(repo, "config", "cruce.listaPrivada", archivo.as_posix())
    return repo


def _commits(repo: Path, rama: str = "HEAD") -> int:
    resultado = _git(repo, "rev-list", "--count", rama, comprobar=False)
    return int(resultado.stdout.strip()) if resultado.returncode == 0 else 0


def test_los_hooks_son_de_unix_y_no_citan_lo_privado() -> None:
    """Saltos de Unix (los ejecuta el bash de Git), shebang y set -euo pipefail; y ni ellos
    ni nada del repositorio contienen lo de la lista, si está configurada en este clon."""
    for nombre in ("pre-commit", "commit-msg", "pre-push"):
        contenido = (HOOKS / nombre).read_bytes()
        assert b"\r" not in contenido, nombre
        assert contenido.startswith(b"#!/usr/bin/env bash\n"), nombre
        assert b"set -euo pipefail" in contenido, nombre
    assert b"\r" not in (HOOKS / "comun.sh").read_bytes()
    ruta = subprocess.run(
        ["git", "-C", str(RAIZ), "config", "--get", "cruce.listaPrivada"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    if not ruta or not Path(ruta).exists():
        pytest.skip("este clon no tiene configurada la lista de lo privado")
    patrones = [
        linea
        for linea in Path(ruta).read_text(encoding="utf-8").splitlines()
        if linea.strip() and not linea.lstrip().startswith("#")
    ]
    hallados = subprocess.run(
        [
            "git",
            "-C",
            str(RAIZ),
            "grep",
            "-I",
            "-l",
            "-i",
            "-E",
            *(argumento for p in patrones for argumento in ("-e", p)),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert hallados.returncode == 1, "archivos con algo de la lista: " + hallados.stdout


def test_pre_commit_frena_lo_de_la_lista(tmp_path: Path) -> None:
    """Dice el archivo y la línea, nunca el texto, y no hace el commit."""
    repo = _repo_con_hooks(tmp_path)
    (repo / "notas.md").write_text(f"uno\nla Pi está en {_LO_PRIVADO}\n", encoding="utf-8")
    _git(repo, "add", "-A")
    resultado = _git(repo, "commit", "-q", "-m", "notas", comprobar=False)
    assert resultado.returncode != 0
    assert "notas.md, línea 2" in resultado.stderr
    assert _LO_PRIVADO not in resultado.stdout + resultado.stderr
    assert _commits(repo) == 0


def test_pre_commit_frena_un_nombre_de_archivo(tmp_path: Path) -> None:
    repo = _repo_con_hooks(tmp_path)
    (repo / f"pi-{_LO_PRIVADO}.txt").write_text("nada\n", encoding="utf-8")
    _git(repo, "add", "-A")
    resultado = _git(repo, "commit", "-q", "-m", "archivo", comprobar=False)
    assert resultado.returncode != 0
    assert "nombre de un archivo" in resultado.stderr
    assert _LO_PRIVADO not in resultado.stderr
    assert _commits(repo) == 0


def test_lo_limpio_pasa_y_el_mensaje_tambien_se_mira(tmp_path: Path) -> None:
    repo = _repo_con_hooks(tmp_path)
    (repo / "README.md").write_text("# Ejemplo con usuario@IP-DE-LA-PI\n", encoding="utf-8")
    _git(repo, "add", "-A")
    bien = _git(repo, "commit", "-q", "-m", "limpio", comprobar=False)
    assert bien.returncode == 0, bien.stderr
    assert _commits(repo) == 1

    (repo / "README.md").write_text("# Otro\n", encoding="utf-8")
    _git(repo, "add", "-A")
    mensaje = _git(repo, "commit", "-q", "-m", f"probado en {_LO_PRIVADO}", comprobar=False)
    assert mensaje.returncode != 0
    assert "el mensaje coincide" in mensaje.stderr
    assert _LO_PRIVADO not in mensaje.stderr
    assert _commits(repo) == 1


@pytest.mark.parametrize("lista", [None, "# sólo comentarios\n\n"], ids=["sin-lista", "vacia"])
def test_sin_lista_no_hay_commit(tmp_path: Path, lista: str | None) -> None:
    repo = _repo_con_hooks(tmp_path, lista)
    (repo / "README.md").write_text("# Ejemplo\n", encoding="utf-8")
    _git(repo, "add", "-A")
    resultado = _git(repo, "commit", "-q", "-m", "limpio", comprobar=False)
    assert resultado.returncode != 0
    assert "lista de lo que no debe publicarse" in resultado.stderr
    assert _commits(repo) == 0


def test_pre_push_frena_lo_que_entro_con_no_verify(tmp_path: Path) -> None:
    """La última red: un commit hecho saltándose los hooks no se sube; lo limpio, sí."""
    repo = _repo_con_hooks(tmp_path)
    remoto = tmp_path / "remoto.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remoto))
    _git(repo, "remote", "add", "origin", str(remoto))
    (repo / "README.md").write_text("# Ejemplo\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "limpio")
    primera = _git(repo, "push", "-q", "origin", "main", comprobar=False)
    assert primera.returncode == 0, primera.stderr
    assert _commits(remoto, "main") == 1

    (repo / "notas.md").write_text(f"la Pi: {_LO_PRIVADO}\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--no-verify", "-m", "se coló")
    segunda = _git(repo, "push", "-q", "origin", "main", comprobar=False)
    assert segunda.returncode != 0
    assert "notas.md, línea 1" in segunda.stderr
    assert _LO_PRIVADO not in segunda.stderr
    assert _commits(remoto, "main") == 1

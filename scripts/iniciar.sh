#!/usr/bin/env bash
set -euo pipefail
# Arranca CRUCE_FUZZY en este equipo para usarlo uno mismo: el equivalente de
# iniciar.bat para un PC con Linux, o para probar en la Raspberry sin el servicio.
#
# Uso, dentro de la carpeta del proyecto (sin sudo):
#     bash scripts/iniciar.sh            en un puerto al azar
#     bash scripts/iniciar.sh 8080       en ese puerto
#
# Escucha sólo en 127.0.0.1 (este equipo) y sin control de usuarios, como
# iniciar.bat. No sustituye al servicio de la oficina: para eso, instalar.sh.

# La raíz del proyecto, una carpeta por encima de scripts/.
cd "$(dirname "${BASH_SOURCE[0]}")/.."
PY=backend/.venv/bin/python
LISTA=backend/requirements-bloqueado-linux.txt
# Copia de la lista con la que se instaló el entorno: si cambia, se reinstala.
MARCA=backend/.venv/requisitos-instalados.txt

fallar() {
    printf '\n  [ERROR] %s\n\n' "$1" >&2
    exit 1
}

aviso() {
    printf '\n  [AVISO] %s\n\n' "$1" >&2
}

interrumpido() {
    # Una orden que falla sin comprobarse: su mensaje (en inglés) sale arriba; aquí
    # se dice en español qué hacer.
    trap - ERR
    fallar "El arranque se interrumpió en la línea $1 de iniciar.sh (el mensaje de \
arriba dice por qué). Corrija lo que indique y vuelva a ejecutar: bash scripts/iniciar.sh"
}
trap 'interrumpido "$LINENO"' ERR

echo
echo "  CRUCE_FUZZY"
echo "  =================================================="

# --------------------------------------------------------------------------
# 1. Puerto
#
# El que se indique, o uno al azar entre 20000 y 65000 que nadie esté usando.
# No se le pide al sistema «uno libre» (puerto 0): suele devolver el mismo que
# se acaba de soltar, y dos arranques seguidos saldrían con el mismo número.
# Se sortea primero y sólo después se comprueba; si tras 20 intentos no hay
# ninguno, el 8000 de siempre.
# --------------------------------------------------------------------------
if [ "$#" -gt 1 ]; then
    fallar "Sobra «$2». Uso: bash scripts/iniciar.sh [PUERTO]"
fi
if ! command -v python3 >/dev/null 2>&1; then
    fallar "No se encuentra Python 3. Instálelo (en Debian o Ubuntu: sudo apt install \
python3 python3-venv) y vuelva a ejecutar: bash scripts/iniciar.sh"
fi
if [ "$#" -eq 1 ]; then
    PUERTO="$1"
    if ! [[ "$PUERTO" =~ ^[1-9][0-9]{0,4}$ ]] || [ "$PUERTO" -gt 65535 ]; then
        fallar "«$PUERTO» no es un puerto válido: escriba un número entre 1 y 65535, por \
ejemplo: bash scripts/iniciar.sh 8080"
    fi
else
    PUERTO="$(python3 - <<'FIN'
import random
import socket

for _ in range(20):
    puerto = random.randint(20000, 65000)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as prueba:
        try:
            prueba.bind(("127.0.0.1", puerto))
        except OSError:
            continue
    print(puerto)
    break
else:
    print(8000)
FIN
)"
fi

# --------------------------------------------------------------------------
# 2. Python y su entorno
#
# La lista de Linux es la que se probó, con Python 3.13 o posterior. El
# entorno se rehace si la lista cambió desde la última vez.
# --------------------------------------------------------------------------
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 13) else 1)'; then
    fallar "Este equipo tiene Python $(python3 -c 'import platform; print(platform.python_version())') \
y hace falta el 3.13 o posterior, con el que están probadas las bibliotecas de \
$LISTA. Instale uno más reciente y vuelva a ejecutar: bash scripts/iniciar.sh"
fi
if [ -d backend/.venv ] && [ ! -x "$PY" ]; then
    fallar "La carpeta backend/.venv es de otro sistema (por ejemplo, de Windows) o está \
incompleta. Bórrela (rm -rf backend/.venv) y vuelva a ejecutar: bash scripts/iniciar.sh"
fi
if [ ! -x "$PY" ]; then
    echo
    echo "  Primera ejecución: preparando el entorno de Python."
    echo "  Esto tarda un par de minutos (con internet) y sólo ocurre una vez."
    if ! python3 -m venv backend/.venv; then
        fallar "No se pudo crear el entorno de Python. Compruebe que puede escribir en esta \
carpeta y que está instalado python3-venv (en Debian o Ubuntu: sudo apt install \
python3-venv)."
    fi
fi
if ! cmp -s "$MARCA" "$LISTA"; then
    echo
    echo "  Instalando las bibliotecas de Python..."
    rm -f -- "$MARCA"
    if ! "$PY" -m pip install --disable-pip-version-check --no-input --quiet --no-deps \
        --only-binary=:all: -r "$LISTA"; then
        fallar "No se pudieron instalar las bibliotecas de Python (mensaje de arriba). \
Compruebe que el equipo tiene internet y vuelva a ejecutar: bash scripts/iniciar.sh"
    fi
    if ! "$PY" -m pip check; then
        fallar "Las bibliotecas instaladas no encajan entre sí (pip check, arriba). Borre \
backend/.venv (rm -rf backend/.venv) y vuelva a ejecutar: bash scripts/iniciar.sh"
    fi
    cp -- "$LISTA" "$MARCA"
    echo "  Entorno de Python listo."
fi

# --------------------------------------------------------------------------
# 2b. El escritor .xlsx rápido (Rust)
#
# Su rueda va en ruedas/ del .zip, sólo para la Raspberry (aarch64). Se instala
# sin internet si no carga o si las ruedas cambiaron (MARCA_RUEDAS es la copia
# de ruedas/SHA256SUMS con que se instaló). Sin ella la aplicación funciona
# igual: las descargas .xlsx se escriben con xlsxwriter, más despacio.
# --------------------------------------------------------------------------
MARCA_RUEDAS=backend/.venv/ruedas-instaladas.txt
if [ "$(uname -m)" = aarch64 ]; then
    RUEDA=""
    for candidata in ruedas/cruce_xlsx-*_aarch64.whl; do
        if [ -f "$candidata" ]; then
            RUEDA="$candidata"
        fi
    done
    if [ -z "$RUEDA" ]; then
        aviso "No está la rueda del escritor .xlsx rápido (ruedas/): las descargas .xlsx se \
escriben con xlsxwriter, más despacio. Se sigue."
    elif ! cmp -s ruedas/SHA256SUMS "$MARCA_RUEDAS" \
        || ! "$PY" -c 'import cruce_xlsx' >/dev/null 2>&1; then
        echo "  Instalando el escritor .xlsx rápido..."
        rm -f -- "$MARCA_RUEDAS"
        if ! "$PY" -m pip install --disable-pip-version-check --no-input --quiet \
            --no-index --no-deps --force-reinstall "$RUEDA"; then
            aviso "No se pudo instalar el escritor .xlsx rápido (mensaje de arriba): las \
descargas .xlsx se escriben con xlsxwriter, más despacio. Se sigue."
        elif [ -f ruedas/SHA256SUMS ]; then
            cp -- ruedas/SHA256SUMS "$MARCA_RUEDAS"
        fi
    fi
else
    aviso "El escritor .xlsx rápido (Rust) sólo viene para la Raspberry (aarch64), no para \
este equipo ($(uname -m)): las descargas .xlsx se escriben con xlsxwriter, más despacio. \
Se sigue."
fi

# --------------------------------------------------------------------------
# 3. Interfaz web
#
# Se construye si falta o si el código es más reciente, como iniciar.bat. Sin
# npm (en la Raspberry, por ejemplo) se usa la que trae el .zip.
# --------------------------------------------------------------------------
construir=no
if [ ! -f frontend/dist/index.html ]; then
    construir=si
elif [ -n "$(find frontend/src frontend/package.json frontend/index.html \
    frontend/vite.config.ts -newer frontend/dist/index.html -print -quit 2>/dev/null || true)" ]; then
    construir=si
fi
if [ "$construir" = si ]; then
    if command -v npm >/dev/null 2>&1; then
        echo
        echo "  Construyendo la interfaz web..."
        if ! (cd frontend && npm install --no-fund --no-audit && npm run build); then
            fallar "Falló la construcción de la interfaz web. Revise los mensajes de arriba."
        fi
        echo "  Interfaz construida."
    elif [ -f frontend/dist/index.html ]; then
        aviso "El código de la interfaz parece más reciente que la ya construida y no hay \
npm para reconstruirla: se usa la que hay. Si es un .zip recién descomprimido, es lo normal."
    else
        fallar "La interfaz web no está construida y no se encuentra npm. Instale Node.js \
18 o posterior, o copie una carpeta frontend/dist ya construida desde otro equipo."
    fi
fi

# --------------------------------------------------------------------------
# 4. Archivos de ejemplo para probar sin buscar datos (como iniciar.bat, se
# mira el último que se añadió).
# --------------------------------------------------------------------------
if [ ! -f ejemplos/padron_sucio.xlsx ] && [ -f ejemplos/crear_ejemplos.py ]; then
    if ! "$PY" ejemplos/crear_ejemplos.py >/dev/null; then
        aviso "No se pudieron crear los archivos de ejemplo (mensaje de arriba). La \
aplicación funciona igual."
    fi
fi

# --------------------------------------------------------------------------
# 5. Abrir el navegador en cuanto responda, si hay escritorio.
# --------------------------------------------------------------------------
DIRECCION="http://127.0.0.1:$PUERTO"
if { [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; } \
    && command -v xdg-open >/dev/null 2>&1 && command -v curl >/dev/null 2>&1; then
    (
        trap - ERR
        set +e
        for _ in $(seq 120); do
            if curl --silent --fail --max-time 1 "$DIRECCION/api/salud" >/dev/null 2>&1; then
                xdg-open "$DIRECCION" >/dev/null 2>&1
                break
            fi
            sleep 0.5
        done
    ) &
fi

# --------------------------------------------------------------------------
# 6. Servidor
# --------------------------------------------------------------------------
cat <<FIN

  Iniciando el servidor en $DIRECCION

  Ábralo en el navegador de este equipo. Podrá elegir entre cruzar dos
  archivos, consolidar un archivo base, separar un archivo, encontrar
  duplicados, comparar dos versiones, unir varios archivos, limpiar columnas o
  revisar un archivo.
  Archivos de ejemplo para todas las funciones en: ejemplos/

  Es sólo para este equipo y sin usuarios: no sustituye al servicio de la
  oficina (instalar.sh), ni deja entrar a otros PCs.

  Para detener el servidor: presione Ctrl+C.
  ==================================================

FIN

cd backend
if ! .venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port "$PUERTO"; then
    fallar "El servidor terminó con un error (arriba). Si el mensaje habla del puerto, \
puede que ya esté en uso: indique otro, por ejemplo: bash scripts/iniciar.sh 8080"
fi

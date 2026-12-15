#!/usr/bin/env bash
# cruce-copia-reciente: escribe en la salida la copia diaria más reciente de la base de
# usuarios, para sacarla de la Raspberry (README, «Sacar las copias de la base a otra
# PC»). Lo usa bajar-copia-base.ps1 desde la PC por SSH, sin contraseña:
#
#   ssh USUARIO@PI sudo -n /usr/local/sbin/cruce-copia-reciente > copia.sqlite3
#
# Se instala como root en /usr/local/sbin y una regla de sudo deja lanzarlo sin
# contraseña, sólo así y **sin argumentos** (README). Por eso:
#   * no admite ninguno: la regla no sirve para leer otra cosa;
#   * sólo mira la carpeta de las copias diarias (usuarios-*.sqlite3, archivos normales;
#     no las de antes de actualizar ni de antes de volver, que son de otra versión);
#   * no escribe nada en ningún sitio;
#   * lee la copia como el usuario del servicio, sin terminal (setsid): aunque alguien
#     con esa cuenta cambiara el archivo por un enlace a otro, no leería nada que esa
#     cuenta no pueda leer ya.
# El nombre de la copia sale por la salida de errores (la PC lo usa para nombrarla).
set -euo pipefail

CARPETA=/var/lib/cruce_fuzzy/respaldos
USUARIO_SERVICIO=cruce

if [ "$#" -ne 0 ]; then
    echo "cruce-copia-reciente no admite argumentos." >&2
    exit 2
fi
if [ "$(id -u)" -ne 0 ]; then
    echo "Hay que lanzarlo con sudo." >&2
    exit 2
fi

reciente=$(find "$CARPETA" -maxdepth 1 -type f -name 'usuarios-*.sqlite3' -printf '%f\n' \
    | LC_ALL=C sort | tail -n 1)
if [ -z "$reciente" ]; then
    echo "No hay ninguna copia diaria en $CARPETA." >&2
    exit 3
fi
case "$reciente" in
    *[!A-Za-z0-9._-]*)
        echo "El nombre de la copia más reciente no es el esperado." >&2
        exit 3
        ;;
esac

echo "$reciente" >&2
setsid -w setpriv --reuid="$USUARIO_SERVICIO" --regid="$USUARIO_SERVICIO" --init-groups \
    cat -- "$CARPETA/$reciente" </dev/null

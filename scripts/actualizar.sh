#!/usr/bin/env bash
set -euo pipefail
# Pasa CRUCE_FUZZY a la versión de este .zip en la Raspberry Pi, o vuelve a la
# anterior.
#
# Uso, dentro de la carpeta del .zip nuevo descomprimido:
#     sudo bash scripts/actualizar.sh            pasar a la versión de este .zip
#     sudo bash scripts/actualizar.sh --volver   volver a la versión anterior
# (con «bash»: el .zip no conserva el permiso de ejecución).
#
# Prepara la versión nueva aparte (/opt/cruce_fuzzy.nueva: código y bibliotecas)
# con la aplicación en marcha; después hace una copia de la base de usuarios, para
# el servicio, cambia las carpetas y arranca la nueva: la aplicación sólo está parada
# ese rato. La versión instalada se guarda en /opt/cruce_fuzzy.anterior; si la nueva
# no arranca, se vuelve sola a ella y lo dice. Ni actualizar ni volver tocan los datos, los
# temporales, las copias ni los ajustes (/var/lib/cruce_fuzzy, /etc/cruce_fuzzy):
# sólo crean las carpetas que falten.

if [ "${1:-}" = "--volver" ]; then
    QUE_SE_HACE="La vuelta a la versión anterior"
    REPETIR_CON="--volver"
else
    QUE_SE_HACE="La actualización"
fi
# shellcheck source=../despliegue/comun.sh
source "$(dirname "${BASH_SOURCE[0]}")/../despliegue/comun.sh"

# Lo que se instala, legible para el servicio y para Caddy aunque root tenga otra máscara.
umask 022
ORIGEN="$DIR_PAQUETE"

# Por dónde va: «cambiando» desde que se para el servicio; con la instalada ya
# apartada en DIR_ANTERIOR, ANTERIOR_GUARDADA=si. Una salida a medias en ese
# estado vuelve sola a la anterior (al_salir).
ESTADO=""
ANTERIOR_GUARDADA=no
ip=""
# La anterior de antes se aparta aquí hasta saber que la nueva funciona.
DIR_VIEJA="$DIR_ANTERIOR.viejo"
# La versión nueva se prepara aquí, con la aplicación en marcha, antes de pararla.
DIR_NUEVA="$DIR_CODIGO.nueva"
# Desde cuándo está parada la aplicación ($SECONDS de bash), para decirlo al final.
PARADA_DESDE=""
# Todo lo que se dice queda también aquí: si se corta la conexión (SSH) a mitad, se
# puede leer después cómo terminó.
REGISTRO=/var/log/cruce_fuzzy-actualizar.log
PID_REGISTRO=""

problema() {
    # problema TEXTO: explica una falla sin terminar (quien llama decide qué hacer).
    printf '\nPROBLEMA: %s\n' "$1" >&2
}

no_vuelve() {
    # no_vuelve TEXTO: ni la versión nueva ni la anterior funcionan. Termina.
    printf '\nERROR: %s\n' "No se pudo dejar en marcha ninguna versión. $1 La \
aplicación puede estar parada. Este script no tocó los datos, las copias de la base \
($DIR_RESPALDOS) ni los ajustes; la versión nueva, si llegó a arrancar, sí pudo cambiar la \
base de usuarios: la copia de antes de actualizar (antes-de-actualizar-...) sigue en esa \
carpeta. Guarde estos mensajes y avise a quien preparó el .zip." >&2 \
        || true
    exit 1
}

comprobar_instalacion() {
    # Que haya una instalación completa sobre la que actualizar, y su IP.
    if [ ! -f "$DIR_CODIGO/venv/$MARCA_VENV" ]; then
        fallar "No hay ninguna instalación completa en $DIR_CODIGO. Para instalar por \
primera vez (o terminar una instalación que se cortó), use: sudo bash scripts/instalar.sh"
    fi
    if [ ! -f "$ARCHIVO_ENTORNO" ]; then
        fallar "Faltan los ajustes ($ARCHIVO_ENTORNO): la instalación no llegó a \
terminar. Ejecute antes: sudo bash scripts/instalar.sh"
    fi
    if ! id -u "$USUARIO_SERVICIO" >/dev/null 2>&1 || ! command -v caddy >/dev/null 2>&1 \
        || ! command -v curl >/dev/null 2>&1; then
        fallar "Falta el usuario del servicio o algún programa del sistema (Caddy, curl): \
la instalación no llegó a terminar. Ejecute antes: sudo bash scripts/instalar.sh"
    fi
    ip="$(ip_del_entorno)"
    if ! es_ipv4 "$ip"; then
        fallar "No se encuentra la IP de la Raspberry en CRUCE_HOSTS_PERMITIDOS de \
$ARCHIVO_ENTORNO. Escríbala ahí (sudo nano $ARCHIVO_ENTORNO) y vuelva a ejecutar: \
sudo bash $(basename "$0")${REPETIR_CON:+ $REPETIR_CON}"
    fi
}

crear_lo_que_falte() {
    # Las carpetas de la spec (§3) que falten, con sus permisos: por ejemplo la de
    # TMPDIR, si la instalación es de antes de que el servicio la usara. Lo que ya
    # existe no se toca.
    if [ ! -d "$DIR_PUBLICO" ]; then
        install -d -m 755 -o root -g root "$DIR_PUBLICO"
    fi
    local carpeta
    for carpeta in "$DIR_DATOS" "$DIR_TEMPORAL" "$DIR_RESPALDOS" "$DIR_TMP"; do
        if [ ! -d "$carpeta" ]; then
            install -d -m 700 -o "$USUARIO_SERVICIO" -g "$USUARIO_SERVICIO" "$carpeta"
            echo "Creada la carpeta $carpeta."
        fi
    done
}

copiar_la_base_y_parar() {
    # copiar_la_base_y_parar CLASE: CLASE es --antes-de-actualizar o --antes-de-volver.
    # La copia de la base, con el código instalado y mientras el servicio sigue en
    # marcha (la copia en línea de SQLite no lo necesita parado). Sin copia no se
    # sigue: para volver atrás con una base que el código nuevo ya haya marcado con
    # su versión de esquema, hace falta la de antes (README, «Volver atrás»).
    # Al actualizar es la de antes de actualizar (antes-de-actualizar-*.sqlite3) y con
    # --volver la de antes de volver (antes-de-volver-*.sqlite3): cada clase se cuenta
    # aparte de las diarias y de la otra, así que ni ellas ni las de un --volver
    # empujan fuera la que abre la versión anterior, y ninguna sustituye a otra copia
    # aunque sea del mismo minuto. (Lo lanza el código instalado: toda versión debe
    # seguir entendiendo --antes-de-actualizar; la instalada puede no entender
    # --antes-de-volver, y entonces sale con 2 y no se cambia nada.)
    # Sólo se sigue sin ella si todavía no hay base (nadie ha entrado nunca). Lo
    # decide la herramienta, que la busca donde la aplicación (también con
    # CRUCE_DIRECTORIO_DATOS cambiado), y lo dice con su código 3 (CODIGO_SIN_BASE).
    local clase="$1" resultado=0 descripcion="actualizar"
    if [ "$clase" = --antes-de-volver ]; then
        descripcion="volver"
    fi
    echo "Copiando la base de usuarios a $DIR_RESPALDOS..."
    como_cruce "$DIR_CODIGO/venv/bin/python" -m herramientas.respaldo "$clase" \
        --carpeta "$DIR_RESPALDOS" || resultado=$?
    if [ "$resultado" -eq 3 ]; then
        echo "Se sigue sin copia: todavía no hay ninguna base de usuarios que perder."
    elif [ "$resultado" -eq 2 ]; then
        # Código de argumentos no entendidos: el respaldo.py instalado es de antes.
        fallar "La versión instalada no sabe hacer la copia de antes de $descripcion. Avise \
a quien preparó el .zip; no se cambió nada."
    elif [ "$resultado" -ne 0 ]; then
        fallar "No se pudo hacer la copia de la base de usuarios (mensaje de arriba) y, \
sin ella, no se sigue. No se cambió nada y la aplicación sigue en marcha. Corrija lo \
que indique y vuelva a ejecutar: sudo bash $(basename "$0")${REPETIR_CON:+ $REPETIR_CON}"
    fi
    ESTADO=cambiando
    # Sólo si la unidad está instalada: una instalación cortada en el paso 6 de
    # instalar.sh no la tiene, y «systemctl stop» fallaría. Se mira el archivo y no
    # «is-active»: una unidad en un bucle de reinicios no está activa, pero hay que
    # pararla igual.
    if [ -f "$DIR_UNIDADES/$SERVICIO" ]; then
        echo "Parando el servicio (la aplicación deja de responder unos segundos)..."
        PARADA_DESDE=$SECONDS
        if ! systemctl stop "$SERVICIO"; then
            fallar "No se pudo parar el servicio (mensaje de arriba)."
        fi
    else
        echo "El servicio todavía no estaba instalado: no hay nada que parar."
    fi
}

hay_base_usuarios() {
    # 0 si existe la base de usuarios donde la busca la aplicación de DIR_CODIGO con
    # los ajustes del servicio (CRUCE_DIRECTORIO_DATOS incluido); 1 si no, o si no se
    # pudo saber. Una sola orden: se usa en «if !».
    como_cruce "$DIR_CODIGO/venv/bin/python" -c 'import sys
from config import ajustes
from servicios.acceso import NOMBRE_BASE
sys.exit(0 if (ajustes.directorio_datos / NOMBRE_BASE).is_file() else 1)'
}

reutilizar_venv() {
    # reutilizar_venv ORIGEN DESTINO: la lista de bibliotecas no cambió, así que
    # DESTINO recibe el venv de ORIGEN con enlaces duros (no ocupa el doble ni tarda),
    # y ORIGEN conserva el suyo, marca incluida. Si el disco no admite enlaces, una
    # copia normal. El venv sirve aunque cambie de carpeta: el servicio y los scripts
    # lo usan como «venv/bin/python -m …» (los ejecutables sueltos de venv/bin, como
    # pip o uvicorn, llevan dentro la carpeta donde se creó y no se usan).
    # Los enlaces duros son seguros porque nada escribe dentro de un archivo del
    # venv: pip y Python, cuando cambian uno (instalar, los .pyc), escriben otro y lo
    # renombran encima, que separa los dos venv en vez de cambiar ambos; y nada hace
    # chmod ni chown -R sobre un venv reutilizado (copiar_codigo lo hace antes de
    # que exista).
    local origen="$1" destino="$2"
    if ! cp -al "$origen/venv" "$destino/venv" 2>/dev/null; then
        rm -rf -- "$destino/venv" || return 1
        cp -a "$origen/venv" "$destino/venv" || return 1
    fi
    "$destino/venv/bin/python" -m pip check || return 1
}

fallar_preparando() {
    # fallar_preparando TEXTO: algo falló mientras se preparaba la versión nueva, con
    # la aplicación todavía en marcha: se quita lo preparado y no se cambió nada.
    rm -rf -- "$DIR_NUEVA" || true
    fallar "$1 No se cambió nada y la aplicación sigue en marcha. Corrija lo que indique y \
vuelva a ejecutar: sudo bash $(basename "$0")"
}

preparar_la_nueva() {
    # La versión nueva, entera, en DIR_NUEVA: código y bibliotecas, con la aplicación
    # en marcha. Antes se hacía con el servicio parado: copiar el código (tar, chown y
    # chmod de todo) y, si cambiaban las bibliotecas, instalarlas desde internet, que
    # tardaba minutos.
    # Un resto de una actualización que se cortó: se quita y se empieza de nuevo.
    if [ -e "$DIR_NUEVA" ] && ! rm -rf -- "$DIR_NUEVA"; then
        fallar "No se pudo quitar $DIR_NUEVA, que quedó de una actualización anterior \
(mensaje de arriba)."
    fi
    if ! copiar_codigo "$ORIGEN" "$DIR_NUEVA"; then
        fallar_preparando "No se pudo copiar el código nuevo a $DIR_NUEVA (mensaje de arriba)."
    fi
    if cmp -s "$DIR_CODIGO/venv/$MARCA_VENV" "$DIR_NUEVA/$LISTA_LINUX"; then
        echo "Las bibliotecas de Python no cambian: se aprovechan las de la versión instalada."
        if ! reutilizar_venv "$DIR_CODIGO" "$DIR_NUEVA"; then
            fallar_preparando "No se pudieron aprovechar las bibliotecas de la versión \
instalada (mensaje de arriba)."
        fi
        # La rueda del escritor .xlsx en Rust no está en la lista: si el paquete trae otra
        # (su huella de SHA256SUMS cambió), se reinstala sólo ella, sin internet.
        if ! rueda_al_dia "$DIR_NUEVA"; then
            echo "El escritor .xlsx rápido (Rust) cambia: se instala su rueda, sin internet..."
            if ! instalar_rueda_rust "$DIR_NUEVA"; then
                fallar_preparando "No se pudo instalar el escritor .xlsx rápido (Rust) de la \
versión nueva (mensaje de arriba)."
            fi
        fi
    else
        echo "Las bibliotecas de Python cambian: se instalan con internet; tarda unos \
minutos, con la aplicación en marcha..."
        # En un subshell: instalar_entorno_python termina con «fallar» si algo va mal.
        if ! (instalar_entorno_python "$DIR_NUEVA"); then
            fallar_preparando "No se pudieron instalar las bibliotecas de la versión nueva \
(mensaje de arriba)."
        fi
    fi
    echo "Versión nueva lista en $DIR_NUEVA."
}

reinstalar_unidad_tunel() {
    # La unidad del túnel de Cloudflare de la versión que hay en DIR_CODIGO, pero sólo
    # si el túnel está configurado. Unidad igual: no se hace nada (ni arrancar ni
    # reiniciar: puede estar parado a propósito, y un reinicio corta a quien trabaja por
    # fuera). Cambiada: se copia y se recarga, y se reinicia sólo si está en marcha
    # («try-restart»); nunca se activa (por eso no se usa instalar_unidad_tunel, que
    # hace «enable»). Cada orden devuelve su error: esta función se llama dentro de un
    # «||», que apaga set -e.
    # Del token sólo se mira si existe: ni se lee ni se escribe, y los ajustes
    # (ARCHIVO_ENTORNO) tampoco se tocan. Una versión sin esta unidad se deja como está.
    if [ ! -f "$TOKEN_TUNEL" ]; then
        return 0
    fi
    if [ ! -f "$DIR_CODIGO/despliegue/$SERVICIO_TUNEL" ]; then
        return 0
    fi
    if cmp -s "$DIR_CODIGO/despliegue/$SERVICIO_TUNEL" "$DIR_UNIDADES/$SERVICIO_TUNEL"; then
        echo "La unidad del túnel de Cloudflare no cambia: no se toca."
        return 0
    fi
    install -m 644 -o root -g root "$DIR_CODIGO/despliegue/$SERVICIO_TUNEL" \
        "$DIR_UNIDADES/$SERVICIO_TUNEL" || return 1
    systemctl daemon-reload || return 1
    # Sólo si está en marcha: uno parado a mano sigue parado (una caída la cubre
    # Restart=on-failure de la unidad). Nunca se activa ni se arranca aquí.
    systemctl try-restart "$SERVICIO_TUNEL" || return 1
    # Reiniciado no quiere decir conectado (con un token que ya no sirve sigue vivo,
    # reintentando): se espera a /ready y, si no conecta, se avisa. No es una falla de la
    # actualización (la oficina no depende del túnel), así que no se vuelve atrás.
    avisar_si_el_tunel_no_conecta 30
}

poner_en_marcha() {
    # poner_en_marcha IP: instala los servicios y la configuración de Caddy de la
    # versión que hay en DIR_CODIGO y lo arranca todo. 0 si arrancó (aún sin saber
    # si responde); si no, explica qué falló y da 1.
    local ip="$1" max_subida
    if ! instalar_unidades; then
        problema "No se pudieron instalar los servicios en systemd (mensaje de arriba)."
        return 1
    fi
    if ! max_subida="$(calcular_max_subida)"; then
        problema "La aplicación no arranca con los ajustes de $ARCHIVO_ENTORNO (mensaje \
de arriba)."
        return 1
    fi
    if ! escribir_caddyfile "$ip" "$max_subida"; then
        problema "La configuración de Caddy generada no es válida (mensaje de arriba)."
        return 1
    fi
    # Una instalación de antes del Caddy propio usaba el del sistema: se aparta, como al
    # instalar (si sirve a otro proyecto, no se toca).
    if ! apartar_caddy_del_sistema; then
        problema "No se pudo parar el Caddy del sistema (mensaje de arriba)."
        return 1
    fi
    # Sin la API de administración (admin off), Caddy no se recarga: se reinicia.
    if ! systemctl enable --quiet "$SERVICIO" "$TEMPORIZADOR" "$SERVICIO_CADDY" \
        || ! systemctl restart "$SERVICIO" "$TEMPORIZADOR" "$SERVICIO_CADDY"; then
        problema "No arrancó el servicio, la copia diaria o Caddy (mensaje de arriba)."
        return 1
    fi
    # El túnel no es la aplicación: si falla, la oficina sigue funcionando y no se
    # deshace la actualización por eso. Se avisa, y comprobar.sh lo volverá a decir.
    reinstalar_unidad_tunel || aviso "No se pudo poner en marcha el túnel de Cloudflare \
(mensaje de arriba). La aplicación sigue en la oficina; mire: sudo journalctl -u cruce-fuzzy-tunel -n 50"
    # Una instalación que se cortó antes de dejar el certificado que descargan los PCs.
    if [ ! -f "$CERTIFICADO_PUBLICO" ]; then
        if ! esperar_raiz_caddy 30; then
            problema "Caddy no creó su certificado raíz."
            return 1
        fi
        install -m 644 -o root -g root "$RAIZ_CADDY" "$CERTIFICADO_PUBLICO" || return 1
    else
        # Al pasar la unidad de Caddy a DynamicUser, systemd mueve su carpeta a la privada
        # sin regenerar la autoridad: si aun así cambió, que se vea (no se vuelve atrás:
        # la versión anterior no la recuperaría).
        avisar_si_cambio_la_autoridad
    fi
}

volver_a_la_anterior() {
    # volver_a_la_anterior MOTIVO: la actualización falló. Deja la versión que
    # funcionaba (la de DIR_ANTERIOR, si ya se había apartado), la arranca y lo
    # dice. Termina siempre con error: la actualización no se aplicó.
    # Ningún mensaje puede cortarla (por eso cada printf lleva «|| true»): con -e, una
    # escritura que falla terminaría el script con el servicio parado.
    ESTADO=volviendo
    trap '' INT TERM
    printf '\nERROR: %s\n' "$1" >&2 || true
    paso "Volviendo sola a la versión anterior (no interrumpa)" || true
    systemctl stop "$SERVICIO" >/dev/null 2>&1 || true
    # Por lo que hay en disco, no sólo por la variable: entre el «mv» que aparta la
    # instalada y ANTERIOR_GUARDADA=si hay un instante.
    local devuelta=no
    if [ "$ANTERIOR_GUARDADA" = si ] || { [ ! -e "$DIR_CODIGO" ] && [ -d "$DIR_ANTERIOR" ]; }; then
        if [ -e "$DIR_CODIGO" ] && ! rm -rf -- "$DIR_CODIGO"; then
            no_vuelve "No se pudo quitar la versión nueva de $DIR_CODIGO (mensaje de arriba); \
la anterior está en $DIR_ANTERIOR."
        fi
        if ! mv -- "$DIR_ANTERIOR" "$DIR_CODIGO"; then
            no_vuelve "No se pudo poner la versión anterior en su sitio (mensaje de arriba); \
está en $DIR_ANTERIOR."
        fi
        devuelta=si
    fi
    # La anterior de antes vuelve a ser la anterior: --volver sigue sirviendo.
    if [ -d "$DIR_VIEJA" ] && [ ! -e "$DIR_ANTERIOR" ]; then
        if ! mv -- "$DIR_VIEJA" "$DIR_ANTERIOR"; then
            problema "No se pudo devolver la versión anterior de antes a $DIR_ANTERIOR \
(mensaje de arriba); está en $DIR_VIEJA." || true
        fi
    fi
    if ! poner_en_marcha "$ip" || ! esperar_salud "$ip" 60; then
        mostrar_registros "$SERVICIO" || true
        no_vuelve "Tampoco la versión anterior responde (registro de arriba). Mire el \
registro completo con: sudo journalctl -u cruce-fuzzy -n 100. Si habla de la versión de \
la base de usuarios, la versión nueva llegó a cambiarla y la anterior necesita también la \
copia de la base de antes de actualizar: el README («Volver atrás») explica cómo \
restaurarla. Aquí la versión puesta ya es la anterior: después de restaurarla, arránquela \
con: sudo systemctl start cruce-fuzzy"
    fi
    if [ "$devuelta" = si ]; then
        printf '\nVolvió a la versión anterior, que responde en https://%s.' "$ip" >&2 || true
    else
        printf '\nSigue la versión que había, que responde en https://%s.' "$ip" >&2 || true
    fi
    # (Comillas dobles: en las simples, la barra del final de línea no une las líneas.)
    printf ' %s\n' "$QUE_SE_HACE NO se hizo: guarde los mensajes de arriba y avise a \
quien preparó el .zip. Los datos y los ajustes no se tocaron." >&2 || true
    exit 1
}

al_salir() {
    # Una salida a medias (una falla que no se esperaba, Ctrl+C) con el servicio ya
    # parado: también se vuelve a la anterior (que termina con exit y vuelve aquí,
    # ya con otro ESTADO). Después, que el registro quede escrito entero.
    local codigo=$?
    if [ "$ESTADO" = cambiando ] && [ "$codigo" -ne 0 ]; then
        # En un subshell: termina con exit, y un exit dentro de este trap no dejaría
        # llegar a la espera del registro.
        (volver_a_la_anterior "$QUE_SE_HACE no terminó (mensaje de arriba).") || codigo=1
    fi
    # Lo preparado que no llegó a ponerse (un Ctrl+C mientras se preparaba, una falla
    # antes del cambio de carpetas): no se deja para la próxima.
    if [ "$codigo" -ne 0 ] && [ -e "$DIR_NUEVA" ]; then
        rm -rf -- "$DIR_NUEVA" || true
    fi
    if [ -n "$PID_REGISTRO" ]; then
        exec >&- 2>&-
        wait "$PID_REGISTRO" 2>/dev/null || true
    fi
}

intercambiar_versiones() {
    # La instalada pasa a DIR_ANTERIOR y la anterior a DIR_CODIGO, sin borrar
    # ninguna: otro --volver deshace este.
    local intermedia="$DIR_CODIGO.cambio"
    if [ -e "$intermedia" ]; then
        problema "Quedó $intermedia de un intento anterior. Revise qué contiene; si es \
una de las versiones, póngala en $DIR_CODIGO o $DIR_ANTERIOR según corresponda."
        return 1
    fi
    mv -- "$DIR_CODIGO" "$intermedia" || return 1
    if ! mv -- "$DIR_ANTERIOR" "$DIR_CODIGO"; then
        mv -- "$intermedia" "$DIR_CODIGO" || true
        return 1
    fi
    mv -- "$intermedia" "$DIR_ANTERIOR" || return 1
}

volver_a_mano() {
    # --volver: pone la versión anterior. Si no responde, deja la que había.
    paso "Paso 1 de 3: comprobando la instalación"
    if [ "$(id -u)" -ne 0 ]; then
        fallar "Hay que ejecutarlo como administrador. Escriba: sudo bash $(basename "$0") --volver"
    fi
    comprobar_instalacion
    if [ ! -f "$DIR_ANTERIOR/venv/$MARCA_VENV" ]; then
        fallar "No hay ninguna versión anterior completa a la que volver ($DIR_ANTERIOR). \
Sólo existe después de una actualización."
    fi
    echo "Instalación correcta; la versión anterior está en $DIR_ANTERIOR."

    paso "Paso 2 de 3: copia de la base de usuarios y parada del servicio"
    crear_lo_que_falte
    copiar_la_base_y_parar --antes-de-volver
    # Desde aquí cada paso se comprueba a mano: no se usa la vuelta de al_salir. Y no
    # se deja interrumpir: con el servicio parado, o entre dos «mv», saldría sin
    # decir nada y sin la aplicación en marcha.
    ESTADO=volviendo_a_mano
    trap '' INT TERM

    paso "Paso 3 de 3: poniendo la versión anterior y comprobando que responde (no interrumpa)"
    if ! intercambiar_versiones; then
        if [ -d "$DIR_CODIGO" ]; then
            systemctl start "$SERVICIO" || true
        fi
        fallar "No se pudo cambiar de versión (mensaje de arriba). La versión en uso \
debe estar en $DIR_CODIGO: compruébelo con «ls /opt»."
    fi
    if ! poner_en_marcha "$ip" || ! esperar_salud "$ip" 60; then
        mostrar_registros "$SERVICIO"
        aviso "La versión anterior no responde (registro de arriba). Se deja la que había."
        systemctl stop "$SERVICIO" >/dev/null 2>&1 || true
        if ! intercambiar_versiones || ! poner_en_marcha "$ip" || ! esperar_salud "$ip" 60; then
            mostrar_registros "$SERVICIO"
            no_vuelve "Tampoco responde la versión que había. Mire el registro completo \
con: sudo journalctl -u cruce-fuzzy -n 100"
        fi
        fallar "No se volvió a la versión anterior porque no arranca; sigue la que \
había, que responde en https://$ip. Si el registro de arriba habla de la versión de la \
base de usuarios, la anterior necesita también la copia de la base de antes de actualizar: \
restáurela y vuelva a ejecutar: sudo bash scripts/actualizar.sh --volver (no arranque el servicio \
a mano: la versión puesta es la nueva y volvería a cambiar la base). El README («Volver \
atrás») explica cómo."
    fi
    ESTADO=hecho
    cat <<FIN

CRUCE_FUZZY volvió a la versión anterior y responde en https://$ip.

  La que estaba instalada queda en $DIR_ANTERIOR: para volver a ella,
  ejecute otra vez: sudo bash scripts/actualizar.sh --volver
  Comprobar la instalación:   sudo bash scripts/comprobar.sh
FIN
}

trap al_salir EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
# Si se corta la conexión, se sigue hasta el final (o hasta volver a la anterior):
# parar a medias dejaría el servicio parado. Lo ignoran también tee y pip.
trap '' HUP
if [ "$(id -u)" -eq 0 ]; then
    # tee con --output-error=warn sigue escribiendo el registro aunque la terminal ya
    # no exista; así los mensajes del script nunca fallan por eso. Ignora también
    # Ctrl+C (está en el mismo grupo de procesos): si muriera, la siguiente escritura
    # del script lo mataría a él (SIGPIPE) en mitad de la vuelta a la anterior.
    (umask 077 && : >>"$REGISTRO")
    exec > >(trap '' INT TERM HUP; exec tee -a --output-error=warn "$REGISTRO") 2>&1
    PID_REGISTRO=$!
    echo "=== $(date '+%Y-%m-%d %H:%M:%S') sudo bash $(basename "$0") $*"
fi

case "${1:-}" in
    "")
        if [ "$#" -gt 0 ]; then
            fallar "No se entiende el argumento vacío. Uso: sudo bash scripts/actualizar.sh"
        fi
        ;;
    --volver)
        if [ "$#" -gt 1 ]; then
            fallar "Sobra «$2». Uso: sudo bash scripts/actualizar.sh --volver"
        fi
        volver_a_mano
        exit 0
        ;;
    *)
        fallar "No se entiende «$1». Uso: sudo bash scripts/actualizar.sh para pasar a la versión de \
este .zip, o sudo bash scripts/actualizar.sh --volver para volver a la anterior."
        ;;
esac

# --- 1 ----------------------------------------------------------------------
paso "Paso 1 de 5: comprobando el sistema y la instalación"
comprobar_sistema
comprobar_origen
comprobar_instalacion
echo "Sistema e instalación correctos (IP $ip)."

# --- 2 ----------------------------------------------------------------------
paso "Paso 2 de 5: preparando la versión nueva (la aplicación sigue en marcha)"
crear_lo_que_falte
preparar_la_nueva

# --- 3 ----------------------------------------------------------------------
paso "Paso 3 de 5: copia de la base de usuarios y parada del servicio"
copiar_la_base_y_parar --antes-de-actualizar

# --- 4 ----------------------------------------------------------------------
paso "Paso 4 de 5: poniendo la versión nueva en su sitio"
# Un resto de una actualización que se cortó (un apagón): si falta la anterior, es
# ella; si no, es la de antes de esa, que ya sobra.
if [ -e "$DIR_VIEJA" ]; then
    if [ ! -e "$DIR_ANTERIOR" ]; then
        if ! mv -- "$DIR_VIEJA" "$DIR_ANTERIOR"; then
            fallar "No se pudo recuperar la versión anterior de $DIR_VIEJA (mensaje de arriba)."
        fi
    elif ! rm -rf -- "$DIR_VIEJA"; then
        fallar "No se pudo quitar $DIR_VIEJA, que quedó de una actualización anterior \
(mensaje de arriba)."
    fi
fi
# La anterior de antes no se borra hasta saber que la nueva funciona: si no, tras
# una actualización fallida no habría a qué volver con --volver.
if [ -e "$DIR_ANTERIOR" ]; then
    if ! mv -- "$DIR_ANTERIOR" "$DIR_VIEJA"; then
        fallar "No se pudo apartar la versión anterior de $DIR_ANTERIOR (mensaje de arriba)."
    fi
fi
if ! mv -- "$DIR_CODIGO" "$DIR_ANTERIOR"; then
    fallar "No se pudo apartar la versión instalada (mensaje de arriba)."
fi
ANTERIOR_GUARDADA=si
echo "La versión instalada queda en $DIR_ANTERIOR."
if ! mv -- "$DIR_NUEVA" "$DIR_CODIGO"; then
    volver_a_la_anterior "No se pudo poner la versión nueva en $DIR_CODIGO (mensaje de arriba)."
fi
echo "La versión nueva está en $DIR_CODIGO."

# --- 5 ----------------------------------------------------------------------
paso "Paso 5 de 5: arrancando la versión nueva y comprobando que responde por https://$ip"
if ! poner_en_marcha "$ip"; then
    mostrar_registros "$SERVICIO"
    volver_a_la_anterior "La versión nueva no se pudo poner en marcha (arriba)."
fi
if ! esperar_salud "$ip" 60; then
    mostrar_registros "$SERVICIO"
    volver_a_la_anterior "La versión nueva no responde en https://$ip después de 60 \
segundos (registro de arriba)."
fi
if [ -n "$PARADA_DESDE" ]; then
    echo "La aplicación estuvo parada $((SECONDS - PARADA_DESDE)) s."
fi
ESTADO=hecho
# La nueva funciona: la anterior de antes ya sobra.
if [ -e "$DIR_VIEJA" ] && ! rm -rf -- "$DIR_VIEJA"; then
    aviso "No se pudo borrar $DIR_VIEJA (mensaje de arriba): bórrela a mano cuando pueda \
(sudo rm -rf $DIR_VIEJA)."
fi

if ! hay_base_usuarios; then
    aviso "Todavía no hay ningún administrador. Créelo con: sudo bash scripts/instalar.sh (no \
repite lo ya hecho y lo pide al final)."
fi
cat <<FIN

CRUCE_FUZZY está actualizado y responde en https://$ip.

  La versión anterior queda en $DIR_ANTERIOR.
  Para volver a ella:         sudo bash scripts/actualizar.sh --volver
  Copia de la base de antes:  la antes-de-actualizar-*.sqlite3 más reciente
                              de $DIR_RESPALDOS
  Comprobar la instalación:   sudo bash scripts/comprobar.sh
FIN

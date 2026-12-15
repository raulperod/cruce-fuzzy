# Funciones comunes de los scripts de Linux (instalar.sh, actualizar.sh...).
#
# No se ejecuta solo: los scripts de la raíz lo cargan con
#   source "$(dirname "${BASH_SOURCE[0]}")/../despliegue/comun.sh"   (desde scripts/)
# Los mensajes los lee quien instala, que no tiene por qué ser técnico: dicen
# qué pasó y qué hacer. Los de error y los avisos van a la salida de errores.

set -euo pipefail
# -E: el trap ERR de abajo actúa también dentro de las funciones y los $(...).
set -E
shopt -s inherit_errexit

# Lo que se dice si se interrumpe (el script que lo carga puede cambiarlo antes),
# y con qué argumentos hay que repetirlo (por ejemplo, «--volver»).
QUE_SE_HACE="${QUE_SE_HACE:-La instalación}"
REPETIR_CON="${REPETIR_CON:-}"

# Dónde queda todo en la Raspberry (spec, §3).
DIR_CODIGO=/opt/cruce_fuzzy
DIR_ANTERIOR=/opt/cruce_fuzzy.anterior
DIR_VARIABLE=/var/lib/cruce_fuzzy
DIR_DATOS=$DIR_VARIABLE/datos
DIR_TEMPORAL=$DIR_VARIABLE/temporal
DIR_RESPALDOS=$DIR_VARIABLE/respaldos
DIR_PUBLICO=$DIR_VARIABLE/publico
# TMPDIR del servicio: las subidas grandes pasan por un temporal, y /tmp (con
# PrivateTmp) está en RAM y contaría para MemoryMax. Aparte de «temporal», que
# es de las sesiones y la aplicación barre.
DIR_TMP=$DIR_VARIABLE/tmp
DIR_AJUSTES=/etc/cruce_fuzzy
ARCHIVO_ENTORNO=$DIR_AJUSTES/entorno
USUARIO_SERVICIO=cruce
SERVICIO=cruce-fuzzy.service
DIR_UNIDADES=/etc/systemd/system
TEMPORIZADOR=cruce-fuzzy-respaldo.timer
# El Caddy propio (no el caddy.service del sistema, que puede servir otro proyecto):
# su configuración y su autoridad de certificados ($XDG_DATA_HOME/caddy de la unidad).
SERVICIO_CADDY=cruce-fuzzy-caddy.service
DIR_AJUSTES_CADDY=/etc/cruce_fuzzy-caddy
CADDYFILE=$DIR_AJUSTES_CADDY/Caddyfile
# Con DynamicUser (la unidad), /var/lib/cruce_fuzzy-caddy es un enlace a la carpeta
# privada /var/lib/private/cruce_fuzzy-caddy: los scripts, como root, leen por el enlace.
DIR_ESTADO_CADDY=/var/lib/cruce_fuzzy-caddy
DIR_ESTADO_CADDY_PRIVADO=/var/lib/private/cruce_fuzzy-caddy
RAIZ_CADDY=/var/lib/cruce_fuzzy-caddy/caddy/pki/authorities/local/root.crt
# El Caddyfile del Caddy del sistema (el del paquete de Debian).
CADDYFILE_SISTEMA=/etc/caddy/Caddyfile
# La primera línea exacta del Caddyfile que una versión anterior de CRUCE_FUZZY escribía
# en /etc/caddy (antes del Caddy propio). Se compara la línea entera, no una palabra: un
# Caddyfile de otro proyecto que mencione CRUCE_FUZZY (aunque sea en un comentario) no es
# nuestro y no se toca.
MARCA_CADDYFILE_ANTIGUO='# Configuración de Caddy para CRUCE_FUZZY. instalar.sh la escribe en'
CERTIFICADO_PUBLICO=$DIR_PUBLICO/certificado-oficina.crt
LISTA_LINUX=backend/requirements-bloqueado-linux.txt
# Copia de la lista con la que se creó el venv: sólo existe si pip terminó bien.
MARCA_VENV=requisitos-instalados.txt
# La línea de ruedas/SHA256SUMS de la rueda del escritor .xlsx en Rust instalada en el
# venv (spec del escritor .xlsx en Rust, §5.3): si la del paquete es otra, se reinstala.
MARCA_RUEDA=rueda-rust-instalada.txt
# Acceso desde fuera con Cloudflare (opcional; spec de acceso por Cloudflare, §6).
# El token del túnel sólo lo lee root (600); systemd se lo entrega al servicio.
TOKEN_TUNEL=/etc/cruce_fuzzy/tunel.token
DOMINIO_TUNEL=/etc/cruce_fuzzy/tunel.dominio
SERVICIO_TUNEL=cruce-fuzzy-tunel.service
# El repositorio oficial de cloudflared, limitado a su clave (pkg.cloudflare.com).
CLAVE_CLOUDFLARE=/usr/share/keyrings/cloudflare-main.gpg
URL_CLAVE_CLOUDFLARE=https://pkg.cloudflare.com/cloudflare-main.gpg
LISTA_CLOUDFLARE=/etc/apt/sources.list.d/cloudflared.list
# Caddy con intercambio de claves poscuántico (X25519MLKEM768 por defecto desde la 2.10;
# auditoría criptográfica de 12-2026). Debian 13 trae la 2.6.2: sale de sus backports.
CADDY_POSCUANTICO=2.10
LISTA_BACKPORTS=/etc/apt/sources.list.d/cruce-fuzzy-backports.sources
# cloudflared publica sus métricas sólo en el propio equipo (--metrics de la unidad):
# /ready da 200 únicamente si tiene alguna conexión con Cloudflare. No es el puerto de
# serie de cloudflared (ni los cuatro siguientes): otro conector de la misma Raspberry podría
# quedárselo, y su /ready no diría nada del nuestro.
PUERTO_METRICAS_TUNEL=20250
URL_TUNEL_LISTO=http://127.0.0.1:$PUERTO_METRICAS_TUNEL/ready
# Búferes de red para el QUIC del túnel (en /etc/sysctl.d, sólo con el túnel propio).
AJUSTES_RED_TUNEL=60-cruce-fuzzy-tunel.conf
# «En marcha» no es «conectado»: con un token rechazado cloudflared sigue vivo,
# reintentando, y systemd lo da por bueno.
TEXTO_TUNEL_SIN_CONEXION="El túnel no logró conectarse con Cloudflare: lo normal es que el \
token no sea el de este túnel o que el cortafuegos no deje salir al puerto 7844. Mire qué \
dice su registro con: sudo journalctl -u cruce-fuzzy-tunel -n 30 (y el README: «Acceso \
desde fuera (Cloudflare)», «Lo que puede pasar»). Si el token no es válido, vuelva a ejecutar \
sudo bash scripts/instalar.sh y responda «s» cuando pregunte si sustituirlo. La aplicación sigue \
funcionando en la oficina."
# metricas_nuestras pregunta a ss (iproute2) quién escucha en el puerto de métricas: sin
# él no se puede saber si el túnel conecta, y decir «no conecta» culparía al token.
TEXTO_SIN_SS="Falta la orden ss (del paquete iproute2), con la que se comprueba que quien \
responde en el puerto de las métricas es este túnel: no se puede saber si conectó \
con Cloudflare. Instálela con: sudo apt install iproute2"
# El conector de otro proyecto, a nivel info (el de serie), escribe en su registro la
# dirección de cada petición, y las de CRUCE_FUZZY llevan el identificador de la sesión
# (regla de seguridad: los registros llevan metadatos, nunca datos). {unidad}, la suya.
TEXTO_CONECTOR_REGISTRA="El túnel de otro proyecto ({unidad}) escribe en su registro la \
dirección de cada petición (no lleva --loglevel warn), y las de CRUCE_FUZZY llevan el \
identificador de la sesión de trabajo. Pida a quien mantiene ese proyecto que añada \
--loglevel warn a la orden de su conector (ExecStart de {unidad}); README, «Una Pi con \
varios proyectos»."

# La carpeta del paquete descomprimido (la que contiene despliegue/).
DIR_PAQUETE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

fallar() {
    # fallar MENSAJE: lo muestra en la salida de errores y termina con código 1.
    printf '\nERROR: %s\n' "$1" >&2
    exit 1
}

aviso() {
    printf '\nAVISO: %s\n' "$1" >&2
}

paso() {
    # paso TEXTO: el encabezado de cada paso, para saber por dónde va.
    printf '\n==> %s\n' "$1"
}

error_inesperado() {
    # error_inesperado CODIGO LINEA ARCHIVO: lo llama el trap ERR cuando falla una
    # orden que no se comprobó a mano (su herramienta ya dijo por qué, en inglés).
    # Dentro de un $(...) o un (...) sólo se sale con el mismo código: el aviso lo
    # da una sola vez el script, al ver que ese $(...) falló.
    local codigo="$1" linea="$2" archivo
    archivo="$(basename "$3")"
    trap - ERR
    if [ "$BASH_SUBSHELL" -gt 0 ]; then
        exit "$codigo"
    fi
    printf '\nERROR: %s\n' "$QUE_SE_HACE se interrumpió en la línea $linea de \
$archivo (el mensaje de arriba dice por qué). Corrija lo que indique y \
vuelva a ejecutar: sudo bash $(basename "$0")${REPETIR_CON:+ $REPETIR_CON}" >&2
    exit 1
}
# Ojo (es de bash): en una función llamada en un «if !», «||» o «&&», ni set -e
# ni este trap ERR actúan sobre las órdenes de dentro, tampoco en sus (...) ni en
# sus $(...): una que falla no la detiene, y la función devuelve lo que dé la
# última. Las funciones que se usan así comprueban a mano cada paso («|| return 1»,
# o «|| exit 1» dentro de un (...)) o hacen uno solo.
trap 'error_inesperado "$?" "$LINENO" "${BASH_SOURCE[0]:-$0}"' ERR

mostrar_registros() {
    # mostrar_registros UNIDAD: las últimas líneas de su registro, para saber qué pasó.
    printf '\nÚltimas líneas del registro de %s:\n' "$1" >&2
    journalctl -u "$1" -n 30 --no-pager >&2 || true
}

ip_del_entorno() {
    # La IP de la Raspberry tal como quedó en los ajustes (la que no es 127.x).
    grep -E '^CRUCE_HOSTS_PERMITIDOS=' "$ARCHIVO_ENTORNO" \
        | grep -oE '([0-9]{1,3}\.){3}[0-9]{1,3}' | grep -v '^127\.' | head -n 1 || true
}

comprobar_origen() {
    # Que el script se lance desde el .zip descomprimido y no desde lo instalado:
    # copiaría la carpeta sobre sí misma.
    case "$DIR_PAQUETE/" in
        "$DIR_CODIGO"/* | "$DIR_ANTERIOR"/*)
            fallar "Este script está dentro de la carpeta instalada ($DIR_PAQUETE). Ejecútelo \
desde la carpeta donde descomprimió el .zip."
            ;;
    esac
}

copiar_codigo() {
    # copiar_codigo ORIGEN DESTINO: copia el paquete a DESTINO (que no debe existir),
    # sin entornos de Python, datos ni dependencias de la interfaz; todo de root y
    # de sólo lectura para los demás. 0 si fue bien; si no, la orden que falló ya
    # dijo por qué. (Se usa en «if !»: cada paso se comprueba a mano.)
    local origen="$1" destino="$2"
    install -d -m 755 -o root -g root "$destino" || return 1
    tar -C "$origen" \
        --exclude=./venv --exclude=./backend/.venv --exclude=./backend/datos \
        --exclude=./backend/.env --exclude=./frontend/node_modules --exclude=__pycache__ \
        -cf - . | tar -C "$destino" --no-same-owner --no-same-permissions -xf - || return 1
    chown -R root:root "$destino" || return 1
    chmod -R u=rwX,go=rX "$destino" || return 1
}

instalar_unidades() {
    # Copia a systemd el servicio y la copia diaria del código de DIR_CODIGO (las
    # de su versión) y se lo hace saber.
    local unidad
    for unidad in cruce-fuzzy.service cruce-fuzzy-respaldo.service cruce-fuzzy-respaldo.timer \
        "$SERVICIO_CADDY"; do
        install -m 644 -o root -g root "$DIR_CODIGO/despliegue/$unidad" \
            "$DIR_UNIDADES/$unidad" || return 1
    done
    systemctl daemon-reload || return 1
}

confirmar() {
    # confirmar PREGUNTA POR_DEFECTO: hace la pregunta (que ya lleva su «[s/N]» o
    # «[S/n]») hasta que la respuesta sea sí o no; Intro equivale a POR_DEFECTO («s» o «n»).
    # 0 si es sí y 1 si es no. Si no se puede leer (sin terminal), termina.
    local pregunta="$1" defecto="$2" respuesta
    while true; do
        if ! read -r -p "$pregunta " respuesta; then
            fallar "No se pudo leer la respuesta. Ejecute el instalador desde una terminal: \
sudo bash $(basename "$0")"
        fi
        respuesta="${respuesta//[[:space:]]/}"
        case "${respuesta:-$defecto}" in
            s | S | si | Si | SI | sí | Sí | SÍ) return 0 ;;
            n | N | no | No | NO) return 1 ;;
        esac
        echo "Responda «s» (sí) o «n» (no)."
    done
}

herramienta_entorno() {
    # herramienta_entorno ARGUMENTOS...: python -m herramientas.entorno del código
    # instalado, como root: el archivo de ajustes es de root y el usuario del servicio
    # sólo lo lee. Sin el archivo de bytecode: el código instalado no se toca. Se usa
    # en «if !» y en $(...): cada paso se comprueba a mano.
    (
        cd "$DIR_CODIGO/backend" || exit 1
        PYTHONDONTWRITEBYTECODE=1 "$DIR_CODIGO/venv/bin/python" -m herramientas.entorno "$@"
    )
}

otra_lista_cloudflare() {
    # Escribe la primera lista de apt, que no sea la nuestra, con una línea activa (no
    # comentada) del repositorio de cloudflared; nada si no la hay. Sólo *.list y
    # *.sources: las copias (.save, .dpkg-old) apt no las lee. Siempre 0.
    grep -lsE '^[^#]*pkg\.cloudflare\.com/cloudflared' /etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources \
        | grep -vxF "$LISTA_CLOUDFLARE" | head -n 1 || true
}

hay_lista_cloudflare() {
    # 0 si apt tiene alguna lista activa del repositorio de cloudflared, la nuestra o la
    # de otro proyecto: una línea no comentada en un *.list o un *.sources, y en un
    # .sources sin «Enabled: no». Sin ninguna, cloudflared deja de actualizarse.
    local lista
    for lista in /etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources; do
        [ -f "$lista" ] || continue
        grep -Eqs '^[^#]*pkg\.cloudflare\.com/cloudflared' "$lista" || continue
        if [[ "$lista" == *.sources ]] && grep -qsiE '^[[:space:]]*Enabled:[[:space:]]*no' "$lista"; then
            continue
        fi
        return 0
    done
    return 1
}

conflicto_listas_cloudflare() {
    # Si la lista de CRUCE_FUZZY convive con la de otro proyecto firmada con otra clave,
    # apt-get update falla (y no es la red): escribe la otra y da 0. Si no, 1.
    local otra
    [ -f "$LISTA_CLOUDFLARE" ] || return 1
    otra="$(otra_lista_cloudflare)"
    [ -n "$otra" ] || return 1
    if grep -qsiE '^[^#]*signed-by[=:][[:space:]]*/usr/share/keyrings/cloudflare-main\.gpg' "$otra"; then
        return 1
    fi
    printf '%s' "$otra"
}

texto_listas_en_conflicto() {
    # texto_listas_en_conflicto OTRA: qué pasa y qué hacer, para fallar.
    printf '%s' "Hay dos listas del repositorio de Cloudflare con distinta clave: la de \
CRUCE_FUZZY ($LISTA_CLOUDFLARE) y $1, seguramente de otro proyecto de esta Raspberry. apt \
no las acepta juntas, así que no es el cortafuegos ni la red. Quite la de CRUCE_FUZZY (la \
otra da el mismo repositorio): sudo rm $LISTA_CLOUDFLARE y vuelva a ejecutar: sudo bash \
scripts/instalar.sh"
}

instalar_cloudflared() {
    # Añade el repositorio oficial de Cloudflare, limitado a su clave (signed-by: la
    # clave no sirve para los demás repositorios del sistema), e instala cloudflared.
    # Volver a hacerlo no rompe nada: renueva la clave (Cloudflare la cambia a veces)
    # y deja la misma línea. 0 si fue bien; si no, la orden que falló ya dijo por qué.
    local temporal
    install -d -m 755 -o root -g root "$(dirname "$CLAVE_CLOUDFLARE")" || return 1
    temporal="$(mktemp)" || return 1
    if ! curl --fail --silent --show-error --location --proto '=https' --max-time 60 \
        --output "$temporal" "$URL_CLAVE_CLOUDFLARE" \
        || ! [ -s "$temporal" ] \
        || ! install -m 644 -o root -g root "$temporal" "$CLAVE_CLOUDFLARE"; then
        rm -f -- "$temporal"
        return 1
    fi
    # Otro proyecto de la misma Raspberry (un solo túnel por Pi) puede haber puesto ya su
    # lista del repositorio: dos con distinto signed-by rompen «apt-get update», así que
    # entonces no se escribe la nuestra. La clave sí se renueva: es la misma ruta para todos.
    local otra_lista
    otra_lista="$(otra_lista_cloudflare)"
    if [ -z "$otra_lista" ]; then
        printf '%s\n' \
            "deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main" \
            >"$temporal" || { rm -f -- "$temporal"; return 1; }
        install -m 644 -o root -g root "$temporal" "$LISTA_CLOUDFLARE" \
            || { rm -f -- "$temporal"; return 1; }
    else
        echo "El repositorio de Cloudflare ya está en $otra_lista: no se añade otro."
    fi
    rm -f -- "$temporal"
    apt-get update || return 1
    apt-get install -y cloudflared || return 1
}

instalar_actualizaciones() {
    # Instala unattended-upgrades con los ajustes de DIR_CODIGO: lo de seguridad de
    # Debian y cloudflared, cada día, y el reinicio de madrugada sólo si hace falta.
    # (En el .zip pueden llegar con el bit de ejecución: van con 644.)
    local archivo
    apt-get install -y unattended-upgrades || return 1
    for archivo in 20cruce-fuzzy-periodico 52cruce-fuzzy-actualizaciones; do
        install -m 644 -o root -g root "$DIR_CODIGO/despliegue/$archivo" \
            "/etc/apt/apt.conf.d/$archivo" || return 1
    done
}

conector_ajeno() {
    # Escribe la ruta de la primera unidad de systemd ajena que lanza un conector de
    # Cloudflare (su ExecStart ejecuta «cloudflared … tunnel» o lleva --token), con
    # cloudflared.service incluida, activada o en marcha; 0 si la hay, 1 si no. La
    # nuestra no cuenta. Con una,
    # CRUCE_FUZZY no pone otro conector: es una dirección más en ese túnel (un solo
    # túnel por Raspberry; README, «Una Pi con varios proyectos»).
    local carpeta unidad
    for carpeta in /etc/systemd/system /lib/systemd/system /usr/lib/systemd/system; do
        for unidad in "$carpeta"/*.service; do
            [ -f "$unidad" ] || continue
            [ "$(basename "$unidad")" != "$SERVICIO_TUNEL" ] || continue
            if grep -Eqs '^[[:space:]]*ExecStart=.*cloudflared.*([[:space:]]tunnel([[:space:]]|$)|--token)' "$unidad"; then
                # Sólo si está activada o en marcha: un cloudflared.service que sobró y se
                # desactivó no es un túnel, y contarlo dejaría la Pi sin el propio.
                case "$(systemctl is-enabled "$(basename "$unidad")" 2>/dev/null || true)" in
                    enabled | enabled-runtime) ;;
                    *) systemctl is-active --quiet "$(basename "$unidad")" || continue ;;
                esac
                printf '%s' "$unidad"
                return 0
            fi
        done
    done
    return 1
}

conector_registra_peticiones() {
    # conector_registra_peticiones UNIDAD: 0 si ese conector escribe en su registro la
    # dirección de cada petición (nivel info, el de serie): ni su orden (--loglevel) ni
    # su entorno (TUNNEL_LOGLEVEL) lo bajan a warn, error o fatal. Con «systemctl cat»,
    # que incluye los añadidos (systemctl edit): de la orden cuenta la última ExecStart= no
    # vacía (un añadido la vacía y pone otra). En cloudflared la opción de la orden manda
    # sobre el entorno: si esa orden lleva --loglevel, decide sólo ella (con «--loglevel
    # info» registra aunque el entorno diga warn); si no, la última línea con
    # TUNNEL_LOGLEVEL= (la de un añadido va después y la sustituye). Las líneas
    # comentadas no cuentan. Lo que diga un config.yml o un EnvironmentFile no se ve.
    local unidad orden nivel
    unidad="$(systemctl cat "$1" 2>/dev/null || true)"
    # «ExecStart= /usr/bin/…», con blancos tras el «=», también es una orden (systemd los
    # quita); sólo la que no lleva nada más es la vacía.
    orden="$(printf '%s\n' "$unidad" | grep -E '^[[:space:]]*ExecStart=[[:space:]]*[^[:space:]]' | tail -n 1 || true)"
    if printf '%s\n' "$orden" | grep -Eqs '^[^#]*--loglevel([= ]|$)'; then
        if printf '%s\n' "$orden" | grep -Eqs '^[^#]*--loglevel[= ]+(warn|error|fatal)'; then
            return 1
        fi
        return 0
    fi
    nivel="$(printf '%s\n' "$unidad" | grep -E '^[^#]*TUNNEL_LOGLEVEL=' | tail -n 1 || true)"
    if printf '%s\n' "$nivel" | grep -Eqs '^[^#]*TUNNEL_LOGLEVEL=(warn|error|fatal)'; then
        return 1
    fi
    return 0
}

texto_conector_registra() {
    # texto_conector_registra UNIDAD: TEXTO_CONECTOR_REGISTRA con esa unidad.
    printf '%s' "${TEXTO_CONECTOR_REGISTRA//"{unidad}"/$1}"
}

tunel_con_metricas() {
    # 0 si la unidad del túnel instalada publica sus métricas (/ready); la de las
    # versiones anteriores no lo hacía, y esperarla sería en balde.
    grep -qsF -- "--metrics 127.0.0.1:$PUERTO_METRICAS_TUNEL" "$DIR_UNIDADES/$SERVICIO_TUNEL"
}

metricas_nuestras() {
    # 0 si quien escucha en el puerto de las métricas es el proceso de nuestra unidad. Si
    # otro programa se lo quedó, su /ready no dice nada de nuestro túnel.
    local pid
    pid="$(systemctl show -p MainPID --value "$SERVICIO_TUNEL" 2>/dev/null || true)"
    [ -n "$pid" ] && [ "$pid" != 0 ] || return 1
    ss -Hltnp "sport = :$PUERTO_METRICAS_TUNEL" 2>/dev/null | grep -qF "pid=$pid,"
}

tunel_conectado() {
    # tunel_conectado SEGUNDOS: espera hasta SEGUNDOS a que cloudflared tenga alguna
    # conexión con Cloudflare (su /ready da 200 sólo entonces). 0 si conectó, 1 si no.
    local limite=$((SECONDS + $1))
    while true; do
        if metricas_nuestras \
            && curl --fail --silent --max-time 2 --output /dev/null "$URL_TUNEL_LISTO"; then
            return 0
        fi
        [ "$SECONDS" -lt "$limite" ] || return 1
        sleep 1
    done
}

avisar_si_el_tunel_no_conecta() {
    # avisar_si_el_tunel_no_conecta SEGUNDOS: si el túnel está en marcha y no conecta en
    # ese tiempo, lo avisa. No es una falla (la oficina no depende del túnel): siempre 0.
    if ! systemctl is-active --quiet "$SERVICIO_TUNEL" || ! tunel_con_metricas; then
        return 0
    fi
    if ! command -v ss >/dev/null 2>&1; then
        aviso "$TEXTO_SIN_SS"
    elif ! tunel_conectado "$1"; then
        aviso "$TEXTO_TUNEL_SIN_CONEXION"
    fi
}

instalar_ajustes_red_tunel() {
    # Los búferes de red que pide cloudflared para QUIC (si no, avisa en cada arranque y
    # va algo más lento), en /etc/sysctl.d y aplicados ya.
    install -m 644 -o root -g root "$DIR_CODIGO/despliegue/$AJUSTES_RED_TUNEL" \
        "/etc/sysctl.d/$AJUSTES_RED_TUNEL" || return 1
    sysctl -q -p "/etc/sysctl.d/$AJUSTES_RED_TUNEL" || return 1
}

instalar_unidad_tunel() {
    # Copia a systemd la unidad del túnel de DIR_CODIGO y la (re)arranca: así toma un
    # token nuevo si se acaba de cambiar.
    install -m 644 -o root -g root "$DIR_CODIGO/despliegue/$SERVICIO_TUNEL" \
        "$DIR_UNIDADES/$SERVICIO_TUNEL" || return 1
    systemctl daemon-reload || return 1
    systemctl enable "$SERVICIO_TUNEL" || return 1
    systemctl restart "$SERVICIO_TUNEL" || return 1
}

calcular_max_subida() {
    # Escribe el tamaño máximo de una petición para Caddy (MiB): el de un archivo
    # según la aplicación de DIR_CODIGO con los ajustes del servicio, más margen.
    # Si la aplicación no arranca con esos ajustes, su error sale arriba y da 1.
    local valor
    valor="$(como_cruce "$DIR_CODIGO/venv/bin/python" -c \
        'from config import ajustes; print(ajustes.tamano_maximo_mb + 10)')" || return 1
    [[ "$valor" =~ ^[0-9]+$ ]] || return 1
    printf '%s' "$valor"
}

escribir_caddyfile() {
    # escribir_caddyfile IP MAX_SUBIDA_MB: genera el Caddyfile del Caddy propio
    # (CADDYFILE) desde la plantilla de DIR_CODIGO. Si la configuración no es válida no
    # toca la que hay y da 1 (el error de Caddy sale arriba). No reinicia Caddy. Nunca
    # escribe en /etc/caddy: ése es del Caddy del sistema, que puede ser de otro proyecto.
    local ip="$1" max_subida="$2" temporal
    temporal="$(mktemp)" || return 1
    if ! sed -e "s/@@IP@@/$ip/g" -e "s/@@MAX_SUBIDA_MB@@/$max_subida/g" \
        "$DIR_CODIGO/despliegue/Caddyfile.plantilla" >"$temporal" \
        || ! caddy adapt --adapter caddyfile --config "$temporal" >/dev/null; then
        rm -f -- "$temporal"
        return 1
    fi
    # Legible para el usuario efímero de la unidad de Caddy (la carpeta de ajustes de la
    # aplicación no lo es).
    install -d -m 755 -o root -g root "$DIR_AJUSTES_CADDY" || { rm -f -- "$temporal"; return 1; }
    install -m 644 -o root -g root "$temporal" "$CADDYFILE" || { rm -f -- "$temporal"; return 1; }
    rm -f -- "$temporal"
}

caddyfile_del_sistema_es_el_antiguo() {
    # 0 si el Caddyfile del Caddy del sistema es el que escribía una versión anterior de
    # CRUCE_FUZZY: su primera línea es exactamente MARCA_CADDYFILE_ANTIGUO. 1 si no, o si
    # no hay.
    local primera
    [ -f "$CADDYFILE_SISTEMA" ] || return 1
    primera="$(head -n 1 -- "$CADDYFILE_SISTEMA" 2>/dev/null)" || return 1
    [ "$primera" = "$MARCA_CADDYFILE_ANTIGUO" ]
}

caddy_del_sistema_es_de_serie() {
    # 0 si el Caddyfile del Caddy del sistema es el que trae el paquete de Debian (su
    # huella es la que dpkg guarda del archivo) o el que escribía una versión anterior de
    # CRUCE_FUZZY (su primera línea exacta), o si no hay. 1 si es de otro proyecto.
    local de_serie
    [ -f "$CADDYFILE_SISTEMA" ] || return 0
    caddyfile_del_sistema_es_el_antiguo && return 0
    de_serie="$(dpkg-query -W -f='${Conffiles}\n' caddy 2>/dev/null \
        | awk -v archivo="$CADDYFILE_SISTEMA" '$1 == archivo { print $2 }' || true)"
    [ -n "$de_serie" ] && [ "$(md5sum <"$CADDYFILE_SISTEMA" | cut -d' ' -f1)" = "$de_serie" ]
}

apartar_caddy_del_sistema() {
    # El paquete de Debian deja el Caddy del sistema (caddy.service) en marcha con su
    # configuración de serie, que abre el puerto 80 en todas las direcciones: el Caddy
    # propio no podría abrirlo en la IP de la oficina. Si es el de serie (o el de una
    # versión anterior de CRUCE_FUZZY, que se cambia por la de serie que guardó), se para
    # y no vuelve a arrancar. Si sirve a otro proyecto, no se toca. 1 si algo falla.
    if ! systemctl is-enabled --quiet caddy.service 2>/dev/null \
        && ! systemctl is-active --quiet caddy.service 2>/dev/null; then
        return 0
    fi
    if ! caddy_del_sistema_es_de_serie; then
        echo "El Caddy del sistema (caddy.service) sirve a otro proyecto ($CADDYFILE_SISTEMA): \
no se toca. CRUCE_FUZZY usa el suyo ($SERVICIO_CADDY), sólo en la IP de la oficina."
        return 0
    fi
    if caddyfile_del_sistema_es_el_antiguo && [ -f "$CADDYFILE_SISTEMA.original" ]; then
        mv -f -- "$CADDYFILE_SISTEMA.original" "$CADDYFILE_SISTEMA" || return 1
    fi
    systemctl disable --now caddy.service || return 1
    echo "El Caddy del sistema (caddy.service) tenía la configuración de serie: parado y \
desactivado. CRUCE_FUZZY usa el suyo ($SERVICIO_CADDY)."
}

version_caddy() {
    # La versión del paquete de Debian, sin la época; vacía si no está instalado.
    local version
    version="$(dpkg-query -W -f='${Version}' caddy 2>/dev/null || true)"
    printf '%s' "${version#*:}"
}

caddy_poscuantico() {
    # 0 si el Caddy instalado negocia X25519MLKEM768 (la $CADDY_POSCUANTICO o posterior).
    # Se compara como apt («2.11.2-1~bpo13+1» es mayor que «2.10»).
    local version
    version="$(version_caddy)"
    [ -n "$version" ] && dpkg --compare-versions "$version" ge "$CADDY_POSCUANTICO"
}

suite_backports() {
    # «trixie-backports»: la del sistema instalado, no una fija.
    local codigo
    codigo="$(. /etc/os-release && printf '%s' "${VERSION_CODENAME:-}")"
    [ -n "$codigo" ] || return 1
    printf '%s' "$codigo-backports"
}

anadir_backports() {
    # anadir_backports SUITE: la lista de los backports de Debian, firmada con la clave
    # de Debian. Sus paquetes tienen prioridad 100: nada sale de ahí si no se pide con -t,
    # y lo que salió se actualiza desde ahí. Si ya hay una lista activa con esa suite
    # (a mano u otro proyecto), no se duplica. 0 si fue bien.
    local suite="$1" temporal estado
    if [ ! -f "$LISTA_BACKPORTS" ] && grep -qsE "^[^#]*([[:space:]]|^)$suite([[:space:]]|$)" \
        /etc/apt/sources.list /etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources; then
        echo "Los backports de Debian ($suite) ya están en la lista de programas: no se añaden otra vez."
        return 0
    fi
    temporal="$(mktemp)" || return 1
    estado=0
    printf '%s\n' "Types: deb" "URIs: http://deb.debian.org/debian" "Suites: $suite" \
        "Components: main" "Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg" \
        >"$temporal" || estado=1
    if [ "$estado" -eq 0 ]; then
        install -m 644 -o root -g root "$temporal" "$LISTA_BACKPORTS" || estado=1
    fi
    rm -f -- "$temporal"
    return "$estado"
}

instalar_caddy_poscuantico() {
    # Caddy de los backports de Debian (la 2.10 o posterior: X25519MLKEM768). Sólo Caddy:
    # el resto del sistema sigue en su versión. El paquete es uno: el Caddy del sistema
    # (caddy.service, de otro proyecto si lo hay) también pasa a esa versión. 0 si fue bien
    # o si los backports no lo traen para esta arquitectura (se dice; riesgo aceptado); si
    # no, la orden que falló ya dijo por qué.
    local suite antes
    suite="$(suite_backports)" || return 1
    if caddy_poscuantico; then
        echo "Caddy $(version_caddy) ya hace intercambio de claves poscuántico."
        return 0
    fi
    anadir_backports "$suite" || return 1
    apt-get update || return 1
    # Debian puede publicar un paquete de los backports sólo para algunas arquitecturas
    # (Caddy 2.11, el 5-12-2026: sólo amd64; la Pi es arm64). Sin él, apt diría «ya está
    # en su versión más reciente», que confunde.
    # madison: «caddy | 2.11.2-1~bpo13+1 | http://… trixie-backports/main arm64 Packages»; se
    # mira la arquitectura propia (la Pi también baja los índices de armhf).
    if ! apt-cache madison caddy 2>/dev/null \
        | grep -q "[[:space:]]$suite/[^[:space:]]* $(dpkg --print-architecture) "; then
        echo "Debian todavía no publica Caddy $CADDY_POSCUANTICO o posterior en $suite para \
esta arquitectura ($(dpkg --print-architecture)): se sigue con la $(version_caddy). Cuando \
lo publique, se instalará volviendo a ejecutar: sudo bash scripts/instalar.sh"
        return 0
    fi
    antes="$(version_caddy)"
    apt-get install -y -t "$suite" caddy || return 1
    if [ "$(version_caddy)" != "$antes" ] && systemctl is-active --quiet caddy.service; then
        echo "Ojo: el Caddy del sistema (caddy.service) también pasa a la versión \
$(version_caddy). Si lo usa otro proyecto, compruebe que sigue respondiendo."
    fi
}

comprobar_version_caddy() {
    # Exige Caddy 2.6 o posterior (tls internal para una IP). Se lee la versión
    # del paquete de Debian: «caddy version» puede decir «(devel)» en el Caddy
    # compilado por Debian. Si no se entiende, avisa y sigue.
    local version mayor menor
    version="$(dpkg-query -W -f='${Version}' caddy 2>/dev/null || true)"
    version="${version#*:}" # sin la época de Debian («1:2.6.2-6»)
    if [[ "$version" =~ ^([0-9]+)\.([0-9]+) ]]; then
        mayor="${BASH_REMATCH[1]}"
        menor="${BASH_REMATCH[2]}"
        if [ "$mayor" -lt 2 ] || { [ "$mayor" -eq 2 ] && [ "$menor" -lt 6 ]; }; then
            fallar "La versión de Caddy ($version) es demasiado antigua: hace falta la 2.6 \
o posterior, que trae Debian 13. Actualice el sistema (sudo apt full-upgrade) y vuelva a \
ejecutar: sudo bash $(basename "$0")"
        fi
        echo "Caddy $version."
        if ! caddy_poscuantico; then
            echo "Nota: Caddy $version no hace intercambio de claves poscuántico en la red \
local (hace falta la $CADDY_POSCUANTICO o posterior, de los backports de Debian). La \
aplicación funciona igual, con el intercambio clásico."
        fi
    else
        aviso "No se pudo saber qué versión de Caddy está instalada («${version:-ninguna}»). \
Hace falta la 2.6 o posterior (la de Debian 13). Se sigue."
    fi
}

comprobar_sistema() {
    # Comprueba que esta máquina puede llevar la aplicación. Aborta si no; el
    # reloj sin sincronizar sólo avisa.
    if [ "$(id -u)" -ne 0 ]; then
        fallar "Hay que ejecutarlo como administrador. Escriba: sudo bash $(basename "$0")"
    fi

    local arquitectura
    arquitectura="$(uname -m)"
    if [ "$arquitectura" != "aarch64" ]; then
        fallar "Este equipo es «$arquitectura» y la instalación es para una Raspberry Pi con \
el sistema de 64 bits (aarch64). Instale Raspberry Pi OS de 64 bits."
    fi

    local id_sistema="" version_sistema=""
    if [ -r /etc/os-release ]; then
        id_sistema="$(. /etc/os-release && printf '%s %s' "${ID:-}" "${ID_LIKE:-}")"
        version_sistema="$(. /etc/os-release && printf '%s' "${VERSION_ID:-}")"
    fi
    case " $id_sistema " in
        *" debian "*) ;;
        *) fallar "El sistema no es Debian ni Raspberry Pi OS. Instale Raspberry Pi OS de \
64 bits (Debian 13 «Trixie» o posterior)." ;;
    esac
    if ! [[ "$version_sistema" =~ ^[0-9]+$ ]] || [ "$version_sistema" -lt 13 ]; then
        fallar "El sistema es demasiado antiguo (versión «${version_sistema:-desconocida}»). \
Hace falta Raspberry Pi OS basado en Debian 13 «Trixie» o posterior."
    fi

    if ! command -v python3 >/dev/null 2>&1; then
        fallar "No se encuentra Python 3. Instálelo con: sudo apt install python3"
    fi
    if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 13) else 1)'; then
        fallar "La versión de Python es $(python3 -c 'import platform; print(platform.python_version())') \
y hace falta la 3.13 o posterior. Actualice el sistema a Debian 13 «Trixie»."
    fi

    if [ ! -f "$DIR_PAQUETE/frontend/dist/index.html" ]; then
        fallar "Falta la interfaz ya construida (frontend/dist/index.html). El .zip debe \
hacerse con scripts\empaquetar.bat después de «npm run build» en el PC de Windows."
    fi

    local libres_kb
    libres_kb="$(df -Pk /var/lib | awk 'NR == 2 { print $4 }')"
    if [ "${libres_kb:-0}" -lt $((2 * 1024 * 1024)) ]; then
        fallar "Quedan menos de 2 GB libres en el disco (/var/lib). Libere espacio y \
vuelva a intentarlo."
    fi

    local sincronizado
    sincronizado="$(timedatectl show -p NTPSynchronized --value 2>/dev/null || true)"
    if [ "$sincronizado" != "yes" ]; then
        aviso "El reloj de la Raspberry no está sincronizado. Sin la hora correcta, los \
navegadores rechazan el certificado y las entradas caducan cuando no toca. Si la oficina \
no deja salir a internet, pida a TI la dirección de su servidor de hora (NTP) y póngala \
en /etc/systemd/timesyncd.conf; la Raspberry Pi 5 sólo guarda la hora apagada si lleva \
la pila del reloj. Se sigue."
    fi

    # El registro de actividad muestra la hora y corta los días de sus filtros con
    # la zona horaria del servidor: en UTC saldrían corridos varias horas.
    local zona
    zona="$(timedatectl show -p Timezone --value 2>/dev/null || true)"
    case "$zona" in
        UTC | Etc/UTC | Etc/UCT | UCT | Universal | Etc/Universal | Zulu | Etc/Zulu)
            aviso "La Raspberry tiene la zona horaria «$zona» (UTC), así que el registro de \
actividad mostraría las horas y cortaría los días con la hora de UTC y no con la de la \
oficina. Para cambiarla, escriba, con la zona de la oficina (por ejemplo, la de la \
Ciudad de México):
    sudo timedatectl set-timezone America/Mexico_City
Si la aplicación ya estaba en marcha, reiníciela para que tome la zona nueva:
    sudo systemctl restart cruce-fuzzy
Se sigue."
            ;;
    esac
}

instalar_entorno_python() {
    # instalar_entorno_python DESTINO: crea DESTINO/venv con las versiones exactas
    # de DESTINO/backend/requirements-bloqueado-linux.txt y lo comprueba. Si todo
    # va bien, deja una copia de la lista en DESTINO/venv/requisitos-instalados.txt:
    # es la marca de que el venv está completo y de con qué lista se hizo.
    local destino="$1"
    local lista="$destino/$LISTA_LINUX"
    [ -f "$lista" ] || fallar "Falta $LISTA_LINUX en el paquete. Vuelva a hacer el .zip \
con scripts\empaquetar.bat."

    if ! python3 -m venv "$destino/venv"; then
        fallar "No se pudo crear el entorno de Python. Compruebe que está instalado \
python3-venv (sudo apt install python3-venv) y vuelva a intentarlo."
    fi
    if ! "$destino/venv/bin/python" -m pip install --disable-pip-version-check \
        --no-input --no-deps --only-binary=:all: -r "$lista"; then
        fallar "No se pudieron instalar las bibliotecas de Python. Lo más habitual es que \
la Raspberry no tenga internet: compruébelo (por ejemplo, con: ping -c 3 pypi.org) y vuelva \
a intentarlo. Si sí lo tiene, avise a quien preparó el .zip con el mensaje de arriba."
    fi
    # Antes de culpar al paquete: si el Python del entorno ni siquiera arranca, pip
    # check fallaría igual y el mensaje de abajo sería falso.
    if ! "$destino/venv/bin/python" -c 'pass'; then
        fallar "El Python del entorno ($destino/venv) no arranca (mensaje de arriba): \
no es una falla de las bibliotecas. Compruebe que el sistema es el de 64 bits y que \
python3 funciona (python3 --version), y vuelva a intentarlo."
    fi
    if ! "$destino/venv/bin/python" -m pip check; then
        fallar "Las bibliotecas instaladas no encajan entre sí (pip check, arriba). Es \
una falla del paquete, no de la Raspberry: avise a quien preparó el .zip."
    fi
    if ! instalar_rueda_rust "$destino"; then
        fallar "No se pudo instalar el escritor .xlsx rápido (Rust) (mensaje de arriba)."
    fi
    cp "$lista" "$destino/venv/$MARCA_VENV"
}

linea_rueda_arm() {
    # linea_rueda_arm DESTINO: la línea de DESTINO/ruedas/SHA256SUMS de la rueda de la
    # Raspberry (la que acaba en _aarch64.whl). 1 si no hay exactamente una.
    local sumas="$1/ruedas/SHA256SUMS" lineas
    [ -f "$sumas" ] || return 1
    lineas="$(grep -E '^[0-9a-f]{64}  [A-Za-z0-9._+-]+_aarch64\.whl$' "$sumas" || true)"
    [ -n "$lineas" ] || return 1
    [ "$(printf '%s\n' "$lineas" | wc -l)" -eq 1 ] || return 1
    printf '%s\n' "$lineas"
}

rueda_al_dia() {
    # rueda_al_dia DESTINO: 0 si el venv de DESTINO tiene instalada la rueda que trae el
    # paquete de DESTINO (su marca es esa misma línea de SHA256SUMS); 1 si no, o si el
    # paquete no la trae (entonces instalar_rueda_rust dice qué pasa).
    local destino="$1" linea
    linea="$(linea_rueda_arm "$destino")" || return 1
    [ -f "$destino/venv/$MARCA_RUEDA" ] || return 1
    [ "$(cat "$destino/venv/$MARCA_RUEDA")" = "$linea" ]
}

instalar_rueda_rust() {
    # instalar_rueda_rust DESTINO: instala en DESTINO/venv la rueda del escritor .xlsx en
    # Rust de DESTINO/ruedas (spec del escritor, §5.3): comprueba su huella con
    # SHA256SUMS, la instala sin índice ni dependencias (no se baja ni se compila nada),
    # pasa pip check y deja la marca. 1 con el porqué en cada falla, sin terminar: la
    # llaman desde subshells y antes de fallar_preparando. (Se usa en «if !»: cada paso
    # se comprueba a mano.)
    local destino="$1" linea rueda marca="$1/venv/$MARCA_RUEDA"
    if ! linea="$(linea_rueda_arm "$destino")"; then
        printf '\n%s\n' "Falta la rueda del escritor .xlsx rápido en el paquete (un \
ruedas/*_aarch64.whl con su línea en ruedas/SHA256SUMS). Vuelva a hacer el .zip con \
scripts\empaquetar.bat: debe llevar la carpeta ruedas/." >&2
        return 1
    fi
    rueda="${linea#*  }"
    if ! (cd "$destino/ruedas" && printf '%s\n' "$linea" | sha256sum -c --quiet - >&2); then
        printf '\n%s\n' "La rueda $rueda no cuadra con su huella de ruedas/SHA256SUMS: \
el .zip llegó dañado o incompleto. Vuelva a copiarlo (o a hacerlo con scripts\empaquetar.bat)." >&2
        return 1
    fi
    if ! "$destino/venv/bin/python" -m pip install --disable-pip-version-check --no-input \
        --no-index --no-deps --force-reinstall "$destino/ruedas/$rueda"; then
        printf '\n%s\n' "No se pudo instalar la rueda $rueda (mensaje de arriba). Es una \
falla del paquete: avise a quien preparó el .zip." >&2
        return 1
    fi
    if ! "$destino/venv/bin/python" -m pip check; then
        printf '\n%s\n' "Con la rueda $rueda las bibliotecas no encajan (pip check, \
arriba). Es una falla del paquete: avise a quien preparó el .zip." >&2
        return 1
    fi
    if ! "$destino/venv/bin/python" -B -c 'import cruce_xlsx' >&2; then
        printf '\n%s\n' "La rueda $rueda se instaló pero no carga en esta Raspberry (el \
mensaje de arriba dice por qué). Es una falla del paquete: avise a quien preparó el .zip." >&2
        return 1
    fi
    # Otra marca renombrada encima, nunca escrita dentro: en un venv reutilizado la marca
    # es un enlace duro a la de la versión instalada, y la cambiaría también.
    printf '%s\n' "$linea" >"$marca.nueva" || return 1
    mv -f -- "$marca.nueva" "$marca" || return 1
}

esperar_salud() {
    # esperar_salud IP SEGUNDOS: espera a que https://IP/api/salud responda,
    # verificando el certificado con la raíz de Caddy (nunca con -k).
    # Devuelve 0 si respondió y 1 si pasó el tiempo.
    local ip="$1" segundos="$2" limite
    limite=$((SECONDS + segundos))
    while [ "$SECONDS" -lt "$limite" ]; do
        if [ -f "$RAIZ_CADDY" ] && curl --silent --fail --max-time 5 \
            --cacert "$RAIZ_CADDY" "https://$ip/api/salud" >/dev/null 2>&1; then
            return 0
        fi
        sleep 1
    done
    return 1
}

esperar_raiz_caddy() {
    # esperar_raiz_caddy SEGUNDOS: Caddy crea su autoridad al arrancar la primera
    # vez; espera a que exista el certificado raíz. 0 si apareció, 1 si no.
    local limite=$((SECONDS + $1))
    while [ ! -f "$RAIZ_CADDY" ]; do
        [ "$SECONDS" -lt "$limite" ] || return 1
        sleep 1
    done
}

huella_certificado() {
    # huella_certificado [ARCHIVO]: la huella SHA-256 del certificado (por
    # defecto, la raíz de Caddy), como AB:CD:... La que hay que comparar en cada PC.
    local archivo="${1:-$RAIZ_CADDY}"
    openssl x509 -noout -fingerprint -sha256 -in "$archivo" | sed 's/^[^=]*=//'
}

avisar_si_cambio_la_autoridad() {
    # Si ya se repartió un certificado a los PCs (CERTIFICADO_PUBLICO) y la raíz de Caddy
    # ya no es ésa, lo dice con las dos huellas: la autoridad se regeneró (no debería, ni
    # al pasar la unidad a DynamicUser: systemd mueve la carpeta, no la crea de nuevo) y
    # los PCs dejarán de confiar en el https. Sólo avisa: no cambia nada ni falla.
    local publicada actual
    [ -f "$CERTIFICADO_PUBLICO" ] && [ -f "$RAIZ_CADDY" ] || return 0
    cmp -s "$RAIZ_CADDY" "$CERTIFICADO_PUBLICO" && return 0
    publicada="$(huella_certificado "$CERTIFICADO_PUBLICO" 2>/dev/null || echo desconocida)"
    actual="$(huella_certificado 2>/dev/null || echo desconocida)"
    aviso "La autoridad de certificados de Caddy ya no es la que se repartió a los PCs \
(huella repartida: $publicada; huella actual: $actual). Los PCs verán el https como no \
seguro hasta que instalen el certificado nuevo. Si se esperaba conservarla, no instale \
nada todavía: guarde este mensaje y avise a quien preparó el .zip. Si se acepta la \
nueva, ejecute sudo bash scripts/instalar.sh (publica la nueva) y vuelva a instalarla en cada \
PC, comparando la huella nueva."
}

es_ipv4() {
    # es_ipv4 TEXTO: 0 si es una dirección IPv4 como 192.168.1.50.
    local ip="$1" parte
    [[ "$ip" =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]] || return 1
    for parte in "${BASH_REMATCH[@]:1}"; do
        # Sin ceros a la izquierda (010 no es 10 para todos los programas).
        [[ "$parte" =~ ^(0|[1-9][0-9]*)$ ]] || return 1
        [ "$parte" -le 255 ] || return 1
    done
}

interfaz_de_ip() {
    # interfaz_de_ip IP: la interfaz de red que tiene esa IP (eth0, wlan0...), o nada.
    ip -o -4 addr show 2>/dev/null \
        | awk -v ip="$1" '{ split($4, partes, "/"); if (partes[1] == ip) { print $2; exit } }' \
        || true
}

red_de_ip() {
    # red_de_ip IP: la red de la oficina a la que pertenece (192.168.1.0/24), o nada.
    local con_mascara
    con_mascara="$(ip -o -4 addr show 2>/dev/null \
        | awk -v ip="$1" '{ split($4, partes, "/"); if (partes[1] == ip) { print $4; exit } }' \
        || true)"
    [ -n "$con_mascara" ] || return 0
    python3 -c 'import ipaddress, sys; print(ipaddress.ip_interface(sys.argv[1]).network)' \
        "$con_mascara" 2>/dev/null || true
}

ufw_permite_puerto() {
    # ufw_permite_puerto PUERTO INTERFAZ < «ufw status»: 0 si alguna regla ALLOW IN de
    # IPv4 deja entrar por TCP a ese puerto: sin puerto (todos), con él en una lista
    # («80,443/tcp») o en un rango («8000:8100/tcp»), y «on INTERFAZ» sólo si es la de la
    # IP. No mira de dónde (From) ni las reglas DENY anteriores, ni los perfiles de
    # aplicación («Apache Full»): ésos no cuentan, y el aviso lo dice.
    awk -v p="$1" -v interfaz="$2" '
        / ALLOW IN / {
            destino = $0
            sub(/ +ALLOW IN .*/, "", destino)
            if (destino ~ /\(v6\)/) next
            if (match(destino, / on [^ ]+$/)) {
                if (substr(destino, RSTART + 4) != interfaz) next
                destino = substr(destino, 1, RSTART - 1)
            }
            n = split(destino, partes, / +/)
            ultimo = partes[n]
            if (ultimo ~ /^[0-9:,]+(\/tcp)?$/) {
                sub(/\/tcp$/, "", ultimo)
                m = split(ultimo, lista, ",")
                for (i = 1; i <= m; i++) {
                    if (split(lista[i], rango, ":") == 2) {
                        if (p + 0 >= rango[1] + 0 && p + 0 <= rango[2] + 0) { hay = 1; exit }
                    } else if (lista[i] + 0 == p + 0) { hay = 1; exit }
                }
            } else if (ultimo == "Anywhere" || ultimo ~ /^[0-9.\/]+$/) {
                # Una dirección sin puerto: todos los puertos.
                hay = 1; exit
            }
        }
        END { exit !hay }
    '
}

puertos_cerrados_por_ufw() {
    # puertos_cerrados_por_ufw IP: si UFW está activo y deniega lo que entra, escribe los
    # puertos de Caddy (80 y 443) que ninguna regla deja entrar. Nada si UFW no está, no
    # está activo o los deja entrar. Sólo lee (ufw status). Otro cortafuegos (nftables
    # escrito a mano) no se mira.
    local estado interfaz puerto cerrados=""
    command -v ufw >/dev/null 2>&1 || return 0
    estado="$(LC_ALL=C ufw status verbose 2>/dev/null || true)"
    grep -q '^Status: active' <<<"$estado" || return 0
    grep -qE '(deny|reject) \(incoming\)' <<<"$estado" || return 0
    interfaz="$(interfaz_de_ip "$1")"
    for puerto in 80 443; do
        if ! ufw_permite_puerto "$puerto" "$interfaz" <<<"$estado"; then
            cerrados="${cerrados:+$cerrados y }$puerto"
        fi
    done
    printf '%s' "$cerrados"
}

texto_ufw_cerrado() {
    # texto_ufw_cerrado IP PUERTOS: qué pasa y la orden que lo arregla, con la red de la IP.
    local red puertos="al puerto $2"
    red="$(red_de_ip "$1")"
    [[ "$2" == *" y "* ]] && puertos="a los puertos $2"
    printf '%s' "El cortafuegos de la Raspberry (UFW) está activo y ninguna regla deja \
entrar $puertos: desde los PCs no se llegará a la aplicación ni al certificado, aunque \
aquí, en la propia Raspberry, todo responda. Permítalo sólo desde la red de la oficina con: \
sudo ufw allow proto tcp from ${red:-RED-DE-LA-OFICINA} to $1 port 80,443 comment 'CRUCE_FUZZY' \
(si ya lo permite de otra forma, con un perfil de aplicación, compruébelo desde un PC)."
}

como_usuario() {
    # como_usuario USUARIO ORDEN...: lanza ORDEN como USUARIO (sin privilegios) sin darle
    # la terminal de root. Con ella, cualquier proceso de ese usuario (el servicio, por
    # ejemplo) podría engancharse con ptrace a la orden y, por sus descriptores o con
    # TIOCSTI, leer lo que se teclea (la contraseña del primer administrador) o escribir
    # órdenes en el shell de root. «runuser -u» no abre una sesión nueva: comparte la
    # terminal de control.
    # - Con la entrada y la salida en una terminal (interactiva: puede pedir datos por
    #   teclado), «runuser --pty»: la orden recibe una terminal propia y runuser hace de
    #   puente. Sólo así: con la salida capturada ($(...)) o en una tubería, --pty
    #   mezclaría la salida de errores con la normal y cambiaría cada salto
    #   por un retorno de carro y un salto.
    # - Si no, sin terminal: setsid (otra sesión, sin terminal de control: no puede abrir
    #   /dev/tty), la entrada de /dev/null y las dos salidas por tuberías (cat las copia a
    #   donde iban). El estado es el de la orden (pipefail). No puede pedir datos.
    local usuario="$1"
    shift
    (
        set -o pipefail
        if [ -t 0 ] && [ -t 1 ]; then
            runuser --pty -u "$usuario" -- "$@"
        else
            { setsid --wait runuser -u "$usuario" -- "$@" </dev/null 2>&1 1>&3 3>&- \
                | cat >&2 3>&-; } 3>&1 | cat
        fi
    )
}

como_cruce() {
    # como_cruce ORDEN...: la lanza como el usuario del servicio, desde
    # DIR_CODIGO/backend y con los ajustes del servicio, igual que la vería él. Sin la
    # terminal de root (como_usuario): sólo pide datos por teclado si se lanza en una
    # terminal. Se usa en «if !» y «||»: cada paso que puede fallar se comprueba a mano
    # (véase el «Ojo» de arriba).
    (
        set -a
        # shellcheck source=/dev/null
        . "$ARCHIVO_ENTORNO" || exit 1
        set +a
        local -a ajustes=()
        mapfile -t ajustes < <(env | grep '^CRUCE_' || true)
        cd "$DIR_CODIGO/backend" || exit 1
        como_usuario "$USUARIO_SERVICIO" env PYTHONDONTWRITEBYTECODE=1 "${ajustes[@]}" "$@"
    )
}

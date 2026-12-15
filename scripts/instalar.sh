#!/usr/bin/env bash
# Instala CRUCE_FUZZY como servidor de la oficina en una Raspberry Pi 5
# (Raspberry Pi OS de 64 bits, Debian 13 «Trixie»), con Caddy delante (https).
#
# Uso, dentro de la carpeta del .zip descomprimido:
#     sudo bash scripts/instalar.sh
# (con «bash»: el .zip no conserva el permiso de ejecución).
#
# Volver a ejecutarlo sobre una instalación hecha no rompe nada: no toca los
# datos, ni el archivo de ajustes, ni crea otro administrador, ni cambia el
# código instalado. Para pasar a una versión nueva está actualizar.sh.

set -euo pipefail

# shellcheck source=../despliegue/comun.sh
source "$(dirname "${BASH_SOURCE[0]}")/../despliegue/comun.sh"

# Lo que se instala, legible para el servicio y para Caddy aunque root tenga otra máscara.
umask 022
ORIGEN="$DIR_PAQUETE"

ip_propuesta() {
    # La primera IPv4 de las interfaces de la Raspberry (sin la local ni las
    # 169.254.x, que salen cuando no hay servidor de direcciones).
    local candidata
    for candidata in $(hostname -I 2>/dev/null || true); do
        if es_ipv4 "$candidata" && [[ "$candidata" != 127.* && "$candidata" != 169.254.* ]]; then
            printf '%s' "$candidata"
            return 0
        fi
    done
}

consultar_administrador() {
    # Escribe «si» si la base ya tiene un administrador activo y «no» si no.
    # La abre el usuario del servicio, con sus ajustes: la misma base que usa él.
    como_cruce "$DIR_CODIGO/venv/bin/python" -c '
import threading

from config import ajustes
from servicios.acceso import NOMBRE_BASE
from servicios.base_datos import abrir_base
from servicios.usuarios import AlmacenUsuarios

conexion = abrir_base(ajustes.directorio_datos / NOMBRE_BASE)
try:
    print("si" if AlmacenUsuarios(conexion, threading.Lock()).hay_administrador() else "no")
finally:
    conexion.close()
'
}

# --- 1 ----------------------------------------------------------------------
paso "Paso 1 de 10: comprobando el sistema"
comprobar_sistema
comprobar_origen
instalado=no
# Hecha es la que llegó a instalar el servicio (paso 7). Con el entorno de Python completo
# pero sin el servicio, la instalación se cortó a medias (en la primera Raspberry real,
# en el paso 5): al repetirla con un .zip más nuevo, antes se daba por hecha y seguía con
# el código viejo; ahora se pone el de este paquete.
if [ -f "$DIR_CODIGO/venv/$MARCA_VENV" ] && [ -f "$DIR_UNIDADES/$SERVICIO" ]; then
    instalado=si
    echo "Ya hay una instalación en $DIR_CODIGO. Se comprueba y se repara lo que haga falta \
sin tocar los datos, los ajustes ni los usuarios. Para pasar a una versión nueva, use: \
sudo bash scripts/actualizar.sh"
elif [ -e "$DIR_CODIGO" ]; then
    echo "Hay en $DIR_CODIGO una instalación que no llegó a terminar: se pone el código de \
este paquete."
fi
echo "Sistema correcto."

# --- 2 ----------------------------------------------------------------------
paso "Paso 2 de 10: instalando los programas del sistema (python3-venv, caddy, sqlite3)"
export DEBIAN_FRONTEND=noninteractive
if ! apt-get update; then
    if otra="$(conflicto_listas_cloudflare)"; then
        fallar "No se pudo consultar la lista de programas. $(texto_listas_en_conflicto "$otra")"
    fi
    fallar "No se pudo consultar la lista de programas. Compruebe que la Raspberry tiene \
internet (por ejemplo, con: ping -c 3 deb.debian.org) y vuelva a intentarlo."
fi
if ! apt-get install -y python3-venv caddy sqlite3 curl openssl iproute2; then
    fallar "No se pudieron instalar los programas del sistema (mensaje de arriba). Compruebe \
que la Raspberry tiene internet y vuelva a intentarlo; si otro programa está instalando \
actualizaciones, espere a que termine."
fi
if ! instalar_caddy_poscuantico; then
    aviso "No se pudo instalar el Caddy de los backports de Debian (mensaje de arriba): se \
queda el de Debian 13, que funciona igual pero sin intercambio de claves poscuántico en la \
red local. Se sigue."
fi
comprobar_version_caddy
echo "Programas instalados."

# --- 3 ----------------------------------------------------------------------
paso "Paso 3 de 10: usuario del servicio y carpetas"
if ! id -u "$USUARIO_SERVICIO" >/dev/null 2>&1; then
    # Si el grupo ya existe (un intento anterior, o creado a mano), se usa ese.
    if getent group "$USUARIO_SERVICIO" >/dev/null; then
        grupo=(--gid "$USUARIO_SERVICIO")
    else
        grupo=(--user-group)
    fi
    if ! useradd --system "${grupo[@]}" --home-dir "$DIR_VARIABLE" --no-create-home \
        --shell /usr/sbin/nologin "$USUARIO_SERVICIO"; then
        fallar "No se pudo crear el usuario del sistema «$USUARIO_SERVICIO» (mensaje de \
arriba). Vuelva a ejecutar: sudo bash scripts/instalar.sh"
    fi
    echo "Se creó el usuario del sistema «$USUARIO_SERVICIO» (sin consola ni contraseña)."
fi
# La carpeta de arriba y la pública, de root y legibles: Caddy sirve el certificado.
install -d -m 755 -o root -g root "$DIR_VARIABLE" "$DIR_PUBLICO"
chown root:root "$DIR_VARIABLE" "$DIR_PUBLICO"
chmod 755 "$DIR_VARIABLE" "$DIR_PUBLICO"
# Sólo las carpetas, nunca lo que hay dentro: los datos no se tocan.
for carpeta in "$DIR_DATOS" "$DIR_TEMPORAL" "$DIR_RESPALDOS" "$DIR_TMP"; do
    install -d -m 700 -o "$USUARIO_SERVICIO" -g "$USUARIO_SERVICIO" "$carpeta"
    chown "$USUARIO_SERVICIO:$USUARIO_SERVICIO" "$carpeta"
    chmod 700 "$carpeta"
done
install -d -m 750 -o root -g "$USUARIO_SERVICIO" "$DIR_AJUSTES"
chown "root:$USUARIO_SERVICIO" "$DIR_AJUSTES"
chmod 750 "$DIR_AJUSTES"
echo "Carpetas listas en $DIR_VARIABLE y $DIR_AJUSTES."

# --- 4 ----------------------------------------------------------------------
paso "Paso 4 de 10: código y bibliotecas de Python"
if [ "$instalado" = si ]; then
    echo "El código instalado no se cambia. Para pasar a una versión nueva: sudo bash scripts/actualizar.sh"
else
    # Lo que haya es el resto de una instalación que no terminó: el código se vuelve a
    # copiar entero (el de este paquete). Si su entorno de Python está completo y es de
    # la misma lista de bibliotecas, se aparta y se aprovecha: no hace falta volver a
    # descargarlo.
    entorno_aparte="$DIR_CODIGO.venv-anterior"
    rm -rf -- "$entorno_aparte"
    if [ -f "$DIR_CODIGO/venv/$MARCA_VENV" ] \
        && cmp -s "$DIR_CODIGO/venv/$MARCA_VENV" "$ORIGEN/$LISTA_LINUX"; then
        mv -- "$DIR_CODIGO/venv" "$entorno_aparte"
    fi
    if [ -e "$DIR_CODIGO" ]; then
        rm -rf -- "$DIR_CODIGO"
    fi
    echo "Copiando el código a $DIR_CODIGO..."
    if ! copiar_codigo "$ORIGEN" "$DIR_CODIGO"; then
        fallar "No se pudo copiar el código a $DIR_CODIGO (mensaje de arriba). Compruebe \
que queda espacio en el disco y vuelva a ejecutar: sudo bash scripts/instalar.sh"
    fi
    if [ -d "$entorno_aparte" ]; then
        echo "Las bibliotecas de Python ya estaban instaladas: se aprovechan."
        mv -- "$entorno_aparte" "$DIR_CODIGO/venv"
        if ! "$DIR_CODIGO/venv/bin/python" -m pip check; then
            fallar "Las bibliotecas que ya estaban no encajan (pip check, arriba). Borre \
$DIR_CODIGO (sudo rm -rf $DIR_CODIGO) y vuelva a ejecutar: sudo bash scripts/instalar.sh"
        fi
        # La rueda del escritor .xlsx en Rust, si la de este paquete no es la que tenía.
        if ! rueda_al_dia "$DIR_CODIGO"; then
            if ! instalar_rueda_rust "$DIR_CODIGO"; then
                fallar "No se pudo instalar el escritor .xlsx rápido (Rust) (mensaje de \
arriba)."
            fi
        fi
    else
        echo "Instalando las bibliotecas de Python (con internet; tarda unos minutos)..."
        instalar_entorno_python "$DIR_CODIGO"
    fi
    echo "Código y bibliotecas instalados."
fi

# --- 5 ----------------------------------------------------------------------
paso "Paso 5 de 10: dirección IP de la Raspberry"
propuesta=""
if [ -f /etc/cruce_fuzzy/entorno ]; then
    propuesta="$(ip_del_entorno)"
fi
if [ -z "$propuesta" ]; then
    propuesta="$(ip_propuesta || true)"
fi
echo "Escriba la IP fija con la que los PCs entrarán (la que el router o TI tiene"
echo "reservada para esta Raspberry). Presione Intro para aceptar la propuesta."
while true; do
    if ! read -r -p "IP de la Raspberry [${propuesta:-sin propuesta}]: " respuesta; then
        fallar "No se pudo leer la respuesta. Ejecute el instalador desde una terminal: \
sudo bash scripts/instalar.sh"
    fi
    ip="${respuesta:-$propuesta}"
    ip="${ip//[[:space:]]/}"
    if es_ipv4 "$ip"; then
        break
    fi
    echo "«$ip» no es una dirección IPv4 válida (por ejemplo, 192.168.1.50). Pruebe otra vez."
done
if [[ " $(hostname -I 2>/dev/null || true) " != *" $ip "* ]]; then
    aviso "La Raspberry no tiene ahora mismo la IP $ip. Si es la que tiene reservada y \
todavía no la recibe, reinicie la Raspberry y vuelva a ejecutar: sudo bash \
scripts/instalar.sh. Caddy sólo escucha en esa IP: hasta que la Raspberry la tenga, no arrancará \
en el paso 7."
fi
if [ -f /etc/cruce_fuzzy/entorno ] && ! grep -qF "\"$ip\"" /etc/cruce_fuzzy/entorno; then
    fallar "Los ajustes (/etc/cruce_fuzzy/entorno) ya existen y tienen otra IP. Si la \
Raspberry cambió de IP, cámbiela en CRUCE_HOSTS_PERMITIDOS de ese archivo \
(sudo nano /etc/cruce_fuzzy/entorno) y vuelva a ejecutar: sudo bash scripts/instalar.sh"
fi

# --- 6 ----------------------------------------------------------------------
paso "Paso 6 de 10: acceso desde fuera de la oficina (opcional)"
# Lo que hace falta para el túnel y las actualizaciones automáticas está en el
# código instalado; una instalación de antes no lo trae (instalar.sh no cambia el
# código: eso es de actualizar.sh).
piezas=si
for pieza in "despliegue/$SERVICIO_TUNEL" despliegue/20cruce-fuzzy-periodico \
    despliegue/52cruce-fuzzy-actualizaciones backend/herramientas/entorno.py; do
    [ -f "$DIR_CODIGO/$pieza" ] || piezas=no
done
tunel=no
# El túnel es «propio» si CRUCE_FUZZY pone su conector; si ya hay uno de otro proyecto
# en esta Raspberry (conector), es una dirección más en ese túnel.
tunel_propio=no
conector=""
conector_activo=no
dominio=""
dominio_guardado=""
if [ "$piezas" = no ]; then
    aviso "La versión instalada en $DIR_CODIGO es anterior al acceso desde fuera y a las \
actualizaciones automáticas, así que este paso se salta. Para tenerlos, ejecute desde este \
.zip: sudo bash scripts/actualizar.sh, y después otra vez: sudo bash scripts/instalar.sh"
else
    echo "Con Cloudflare se puede entrar a la aplicación desde fuera de la oficina sin abrir"
    echo "puertos en el router: cada persona recibe un código en su correo. Antes hay que"
    echo "preparar el túnel en el panel de Cloudflare y copiar su token (README: «Acceso"
    echo "desde fuera (Cloudflare)»). Sin él, la aplicación sólo se usa desde la oficina."
    if confirmar "¿Quiere poder entrar desde fuera de la oficina con Cloudflare? [s/N]" n; then
        tunel=si

        if [ -f "$DOMINIO_TUNEL" ]; then
            dominio_guardado="$(head -n 1 "$DOMINIO_TUNEL" | tr -d '[:space:]')"
        fi
        while true; do
            if ! read -r -p "Nombre con el que se entrará desde fuera (por ejemplo, \
cruce.sudominio.com)${dominio_guardado:+ [$dominio_guardado]}: " respuesta; then
                fallar "No se pudo leer la respuesta. Ejecute el instalador desde una \
terminal: sudo bash scripts/instalar.sh"
            fi
            # La herramienta quita https://, la barra y las mayúsculas, o dice qué falla.
            if dominio="$(herramienta_entorno normalizar -- "${respuesta:-$dominio_guardado}")"; then
                break
            fi
            echo "Pruebe otra vez."
        done

        # Un solo túnel por Raspberry (README, «Una Pi con varios proyectos»): si otro
        # proyecto ya tiene su conector, no se pide token ni se instala otro, y la
        # unidad ajena no se toca. La dirección se añade a ese túnel en el panel.
        # Excepción: si CRUCE_FUZZY ya tiene su túnel (token y unidad activada o en
        # marcha), su dirección va por él; pasarla al ajeno cortaría el acceso hasta
        # cambiar el panel. Se sigue con el propio y sólo se menciona el otro.
        if [ -f "$TOKEN_TUNEL" ] && { systemctl is-enabled --quiet "$SERVICIO_TUNEL" \
            || systemctl is-active --quiet "$SERVICIO_TUNEL"; }; then
            if ajeno="$(conector_ajeno)"; then
                echo "En esta Raspberry también hay un túnel de otro proyecto ($ajeno)."
                echo "CRUCE_FUZZY sigue con el suyo, que ya tiene su token: no se cambia."
            fi
            conector=""
            tunel_propio=si
        elif conector="$(conector_ajeno)"; then
            if systemctl is-active --quiet "$(basename "$conector")"; then
                conector_activo=si
                estado_conector="en marcha"
            else
                estado_conector="activado pero parado"
            fi
            echo "En esta Raspberry ya hay un túnel de Cloudflare de otro proyecto:"
            echo "  $conector ($estado_conector)."
            echo "CRUCE_FUZZY usará ese mismo túnel, con una dirección más: no se pide el token"
            echo "ni se instala otro conector. Al final se explica qué añadir en el panel."
            if [ "$conector_activo" = no ]; then
                aviso "Ese túnel está parado: desde fuera no se entrará hasta que el otro \
proyecto lo ponga en marcha (sudo systemctl start $(basename "$conector"))."
            fi
            # Las peticiones de CRUCE_FUZZY pasarán por ese conector (regla 4 de seguridad).
            if conector_registra_peticiones "$(basename "$conector")"; then
                aviso "$(texto_conector_registra "$(basename "$conector")")"
            fi
        else
            conector=""
            tunel_propio=si
        fi
    fi
    if [ "$tunel_propio" = si ]; then
        if [ ! -f "$TOKEN_TUNEL" ] || confirmar "¿Sustituir el token del túnel ya guardado? [s/N]" n; then
            echo "Pegue el token del túnel (lo da el panel de Cloudflare al crear el túnel; el"
            echo "README dice dónde). Puede pegar la orden entera que muestra el panel"
            echo "(«cloudflared service install …»): se toma sólo el token."
            echo "No se ve al escribirlo ni al pegarlo; presione Intro al terminar."
            while true; do
                partes_token=()
                if ! read -r -s -a partes_token -p "Token del túnel: "; then
                    echo
                    fallar "No se pudo leer el token. Ejecute el instalador desde una \
terminal: sudo bash scripts/instalar.sh"
                fi
                echo
                token=""
                if [ "${#partes_token[@]}" -gt 0 ]; then
                    token="${partes_token[-1]}"
                fi
                partes_token=()
                if [[ "$token" =~ ^[A-Za-z0-9+/=_-]{50,}$ ]]; then
                    break
                fi
                echo "Eso no parece un token del túnel (es una sola línea larga de letras y"
                echo "números, sin espacios). Cópielo otra vez del panel de Cloudflare."
            done
            # printf es de bash: el token no pasa como argumento a ningún programa (lo
            # vería cualquiera con ps). El temporal, en la carpeta de ajustes y sólo de root.
            if ! (
                umask 077
                temporal="$(mktemp "$DIR_AJUSTES/.tunel.token.XXXXXX")" || exit 1
                trap 'rm -f -- "$temporal"' EXIT
                printf '%s' "$token" >"$temporal" || exit 1
                install -m 600 -o root -g root "$temporal" "$TOKEN_TUNEL" || exit 1
            ); then
                token=""
                fallar "No se pudo guardar el token del túnel en $TOKEN_TUNEL (mensaje \
de arriba). Compruebe que queda espacio en el disco y vuelva a ejecutar: sudo bash scripts/instalar.sh"
            fi
            token=""
            echo "Token guardado en $TOKEN_TUNEL (sólo lo puede leer root)."
        else
            echo "Se conserva el token guardado en $TOKEN_TUNEL."
        fi

        # Si apt no llega al repositorio, una lista suya que se quedara puesta haría
        # fallar a apt después, en otro paso y sin decir por qué: se quita lo que este
        # paso añadió (lo que ya estaba de una instalación anterior, no).
        habia_lista=no
        if [ -f "$LISTA_CLOUDFLARE" ]; then
            habia_lista=si
        fi
        habia_clave=no
        if [ -f "$CLAVE_CLOUDFLARE" ]; then
            habia_clave=si
        fi
        echo "Instalando cloudflared desde el repositorio de Cloudflare..."
        if ! instalar_cloudflared; then
            quitado=""
            if [ "$habia_lista" = no ] && [ -f "$LISTA_CLOUDFLARE" ]; then
                rm -f -- "$LISTA_CLOUDFLARE"
                quitado="la lista del repositorio de Cloudflare ($LISTA_CLOUDFLARE)"
            fi
            if [ "$habia_clave" = no ] && [ -f "$CLAVE_CLOUDFLARE" ]; then
                rm -f -- "$CLAVE_CLOUDFLARE"
                quitado="${quitado:+$quitado y }la clave del repositorio ($CLAVE_CLOUDFLARE)"
            fi
            if otra="$(conflicto_listas_cloudflare)"; then
                fallar "No se pudo instalar cloudflared (mensaje de arriba). $(texto_listas_en_conflicto "$otra")"
            fi
            fallar "No se pudo instalar cloudflared (mensaje de arriba)${quitado:+; se quitó lo que este paso había añadido: $quitado}. Lo normal es que la Raspberry no llegue a \
pkg.cloudflare.com: o no tiene internet, o el cortafuegos de la oficina lo bloquea. \
Compruébelo con: curl -sI https://pkg.cloudflare.com/cloudflare-main.gpg (debe responder \
«HTTP/2 200»). Si no responde, pida a quien lleve la red que deje salir a \
pkg.cloudflare.com por https (el túnel necesita además lo que dice el README, «Acceso desde \
fuera (Cloudflare)»). Después vuelva a ejecutar: sudo bash scripts/instalar.sh (si el token ya se \
guardó, responda «n» cuando pregunte si sustituirlo)."
        fi
        echo "cloudflared instalado."
    fi
    if [ "$tunel" = no ] && [ -f "$TOKEN_TUNEL" ]; then
        echo "El acceso desde fuera que ya estaba configurado sigue como estaba (al final se dice cómo quitarlo)."
    fi

    # Con el túnel la Pi está expuesta a internet y se instalan sin preguntar (spec,
    # §6.2); sin él, la Pi queda como estaba salvo que se pidan.
    if [ "$tunel" = no ]; then
        echo "Sin el túnel no son obligatorias, pero mantienen al día la seguridad de Debian."
    fi
    if [ "$tunel" = si ] || confirmar "¿Instalar las actualizaciones de seguridad automáticas (con reinicio a las 04:00 sólo si hace falta)? [s/N]" n; then
        echo "Instalando las actualizaciones automáticas (seguridad de Debian y, si está, cloudflared)..."
        if ! instalar_actualizaciones; then
            fallar "No se pudieron instalar las actualizaciones automáticas (mensaje de \
arriba). Compruebe que la Raspberry tiene internet y vuelva a ejecutar: sudo bash scripts/instalar.sh"
        fi
        echo "Actualizaciones automáticas listas (reinicio a las 04:00 sólo si hace falta)."
    elif [ -f /etc/apt/apt.conf.d/52cruce-fuzzy-actualizaciones ]; then
        echo "Las actualizaciones automáticas que ya estaban siguen como estaban."
    fi
fi

# --- 7 ----------------------------------------------------------------------
paso "Paso 7 de 10: ajustes, servicio, copia diaria y Caddy"
entorno_nuevo=no
if [ ! -f /etc/cruce_fuzzy/entorno ]; then
    temporal="$(mktemp)"
    sed "s/@@IP@@/$ip/g" "$DIR_CODIGO/despliegue/entorno.plantilla" >"$temporal"
    install -m 640 -o root -g "$USUARIO_SERVICIO" "$temporal" /etc/cruce_fuzzy/entorno
    rm -f -- "$temporal"
    entorno_nuevo=si
    echo "Ajustes escritos en /etc/cruce_fuzzy/entorno (control de usuarios activado)."
else
    echo "Los ajustes ya existían en /etc/cruce_fuzzy/entorno: no se tocan."
fi

if [ "$tunel" = si ]; then
    # Con otro nombre que el de la vez anterior, el anterior deja de estar permitido.
    if [ -n "$dominio_guardado" ] && [ "$dominio_guardado" != "$dominio" ]; then
        if ! herramienta_entorno --archivo "$ARCHIVO_ENTORNO" quitar-host "$dominio_guardado"; then
            aviso "No se pudo quitar el nombre anterior ($dominio_guardado) de los nombres \
permitidos (mensaje de arriba). Quítelo a mano de CRUCE_HOSTS_PERMITIDOS (sudo nano \
$ARCHIVO_ENTORNO) y reinicie: sudo systemctl restart cruce-fuzzy"
        fi
    fi
    # Sin repetirlo: si ya estaba, la herramienta no cambia nada.
    if ! herramienta_entorno --archivo "$ARCHIVO_ENTORNO" anadir-host "$dominio"; then
        fallar "No se pudo añadir $dominio a los nombres permitidos de $ARCHIVO_ENTORNO \
(mensaje de arriba). Revise ese archivo (sudo nano $ARCHIVO_ENTORNO) y vuelva a ejecutar: \
sudo bash scripts/instalar.sh"
    fi
    # Después de cambiar la lista: si se corta antes, al repetir el guardado sigue siendo
    # el anterior, y se vuelve a quitar.
    temporal="$(mktemp)"
    printf '%s\n' "$dominio" >"$temporal"
    install -m 644 -o root -g root "$temporal" "$DOMINIO_TUNEL"
    rm -f -- "$temporal"
    # Cloudflare no deja pasar peticiones de más de 100 MB: 95 deja margen, y es el
    # mismo tope dentro y fuera (un solo mensaje). Un entorno que ya existía no se
    # cambia sin preguntar.
    if grep -qxF 'CRUCE_TAMANO_MAXIMO_MB=95' "$ARCHIVO_ENTORNO"; then
        echo "El tamaño máximo de subida ya es de 95 MB."
    elif [ "$entorno_nuevo" = si ] || confirmar "¿Bajar el tamaño máximo de subida a 95 MB (el de Cloudflare)? [S/n]" s; then
        if ! herramienta_entorno --archivo "$ARCHIVO_ENTORNO" poner CRUCE_TAMANO_MAXIMO_MB 95; then
            fallar "No se pudo poner el tamaño máximo de subida en $ARCHIVO_ENTORNO \
(mensaje de arriba). Revise ese archivo (sudo nano $ARCHIVO_ENTORNO) y vuelva a ejecutar: \
sudo bash scripts/instalar.sh"
        fi
    else
        aviso "El tamaño máximo de subida sigue como estaba. Cloudflare rechaza lo que pase \
de 100 MB, así que desde fuera un archivo más grande fallará con un mensaje poco claro."
    fi
fi

if ! max_subida="$(calcular_max_subida)"; then
    fallar "La aplicación no arranca con los ajustes de /etc/cruce_fuzzy/entorno (mensaje \
de arriba). Revise ese archivo; si no lo cambió a mano, avise a quien preparó el .zip \
y, con el corregido, ejecute desde él: sudo bash scripts/actualizar.sh"
fi

if ! escribir_caddyfile "$ip" "$max_subida"; then
    fallar "La configuración de Caddy generada no es válida (mensaje de arriba). Es una \
falla del paquete: avise a quien preparó el .zip. Con el .zip corregido, descomprímalo y \
ejecute desde él: sudo bash scripts/actualizar.sh (instalar.sh no vuelve a copiar el código ya \
instalado)."
fi

if ! instalar_unidades; then
    fallar "No se pudieron instalar los servicios en systemd (mensaje de arriba). Vuelva \
a ejecutar: sudo bash scripts/instalar.sh"
fi
if ! apartar_caddy_del_sistema; then
    fallar "No se pudo parar el Caddy del sistema, que tiene la configuración de serie y \
ocupa el puerto 80 (mensaje de arriba). Párelo con: sudo systemctl disable --now caddy y \
vuelva a ejecutar: sudo bash scripts/instalar.sh"
fi
systemctl enable "$SERVICIO" "$TEMPORIZADOR" "$SERVICIO_CADDY"
if ! systemctl restart "$SERVICIO"; then
    mostrar_registros "$SERVICIO"
    fallar "El servicio de la aplicación no arrancó (registro de arriba). Vuelva a \
intentarlo con: sudo bash scripts/instalar.sh; si se repite, guarde ese registro y avise. Si le \
dan un .zip corregido, descomprímalo y ejecute desde él: sudo bash scripts/actualizar.sh \
(instalar.sh no vuelve a copiar el código ya instalado)."
fi
systemctl start "$TEMPORIZADOR"
if ! systemctl restart "$SERVICIO_CADDY"; then
    mostrar_registros "$SERVICIO_CADDY"
    fallar "Caddy no arrancó (registro de arriba). Lo más habitual es que otro programa \
use ya el puerto 80 o el 443 en la IP $ip (lo dice: sudo ss -ltnp | grep -E ':(80|443) '): \
párelo o cámbielo de puerto y vuelva a ejecutar: sudo bash scripts/instalar.sh"
fi

# La raíz de la autoridad de Caddy aparece al arrancar la primera vez.
if ! esperar_raiz_caddy 30; then
    mostrar_registros "$SERVICIO_CADDY"
    fallar "Caddy no creó su certificado raíz (registro de arriba). Vuelva a \
ejecutar: sudo bash scripts/instalar.sh"
fi
# Antes de publicarla: si ya había una repartida a los PCs y ésta es otra, que se vea.
avisar_si_cambio_la_autoridad
install -m 644 -o root -g root "$RAIZ_CADDY" "$CERTIFICADO_PUBLICO"
echo "Servicio, copia diaria y Caddy en marcha."

tunel_sin_conexion=no
if [ "$tunel_propio" = si ]; then
    # Una versión instalada de antes puede no traer el archivo: sin él, sólo es más lento.
    if [ -f "$DIR_CODIGO/despliegue/$AJUSTES_RED_TUNEL" ]; then
        if instalar_ajustes_red_tunel; then
            echo "Búferes de red del túnel ampliados (/etc/sysctl.d/$AJUSTES_RED_TUNEL)."
        else
            aviso "No se pudieron ampliar los búferes de red del túnel (mensaje de arriba). \
El túnel funciona igual, algo más lento, y su registro lo avisará en cada arranque."
        fi
    fi
    if ! instalar_unidad_tunel; then
        mostrar_registros "$SERVICIO_TUNEL"
        fallar "El túnel de Cloudflare no arrancó (registro de arriba). Vuelva a ejecutar: \
sudo bash scripts/instalar.sh; si el registro dice que el token no es válido, responda «s» cuando \
pregunte si sustituirlo y pegue el del panel de Cloudflare."
    fi
    # «En marcha» no es «conectado»: con un token que Cloudflare rechaza, cloudflared
    # sigue vivo reintentando. No conectar no hace fallar la instalación: la oficina no
    # depende del túnel.
    echo "Comprobando que el túnel conecta con Cloudflare (hasta 30 segundos)..."
    if ! tunel_con_metricas; then
        aviso "El túnel de Cloudflare está en marcha, pero la versión instalada no deja \
comprobar si conectó. Para tenerlo, ejecute desde el .zip nuevo: sudo bash scripts/actualizar.sh"
    elif ! command -v ss >/dev/null 2>&1; then
        aviso "$TEXTO_SIN_SS"
    elif tunel_conectado 30; then
        echo "Túnel de Cloudflare conectado."
    else
        tunel_sin_conexion=si
        aviso "$TEXTO_TUNEL_SIN_CONEXION"
    fi
fi

# --- 8 ----------------------------------------------------------------------
paso "Paso 8 de 10: comprobando que responde por https://$ip"
if ! esperar_salud "$ip" 60; then
    mostrar_registros "$SERVICIO"
    mostrar_registros "$SERVICIO_CADDY"
    fallar "La aplicación no responde en https://$ip después de 60 segundos (registros de \
arriba). Compruebe que $ip es la IP de esta Raspberry; si lo es, vuelva a ejecutar: \
sudo bash scripts/instalar.sh"
fi
echo "Responde."
# Responde aquí, en la propia Raspberry; desde los PCs puede no llegar si el cortafuegos
# lo impide (pasó en la primera Pi real). No se cambia el cortafuegos: sólo se avisa.
cerrados_ufw="$(puertos_cerrados_por_ufw "$ip")"
if [ -n "$cerrados_ufw" ]; then
    aviso "$(texto_ufw_cerrado "$ip" "$cerrados_ufw")"
fi

# --- 9 ----------------------------------------------------------------------
paso "Paso 9 de 10: administrador"
administrador="$(consultar_administrador)" || administrador=error
if [ "$administrador" = "no" ]; then
    echo "Todavía no hay ningún administrador. Cree ahora el primero: elija un nombre de"
    echo "usuario y una contraseña (no se ve al escribirla). Con él podrá dar de alta a los demás."
    if ! como_cruce "$DIR_CODIGO/venv/bin/python" -m herramientas.usuarios crear-administrador; then
        fallar "No se creó el administrador. Vuelva a ejecutar: sudo bash scripts/instalar.sh \
(no repite lo ya hecho y vuelve a pedir el administrador)."
    fi
elif [ "$administrador" = "si" ]; then
    echo "Ya hay un administrador: no se crea otro."
else
    fallar "No se pudo consultar la base de usuarios (mensaje de arriba). Espere unos \
segundos y vuelva a ejecutar: sudo bash scripts/instalar.sh"
fi

# --- 10 ---------------------------------------------------------------------
paso "Paso 10 de 10: listo"
huella="$(huella_certificado "$CERTIFICADO_PUBLICO")"
cat <<FIN

CRUCE_FUZZY está instalado y arranca solo con la Raspberry.

  Dirección para los PCs:     https://$ip

  Certificado de la oficina:  http://$ip/certificado-oficina.crt
  Huella SHA-256 (compárela en cada PC antes de instalarlo):
    $huella

  Código:                     $DIR_CODIGO
  Datos (base de usuarios):   $DIR_DATOS
  Copias diarias de la base:  $DIR_RESPALDOS (se guardan las 7 últimas)
  Ajustes:                    /etc/cruce_fuzzy/entorno

Órdenes de uso diario:
  Estado:                     sudo systemctl status cruce-fuzzy
  Registro:                   sudo journalctl -u cruce-fuzzy -n 50
  Reiniciar:                  sudo systemctl restart cruce-fuzzy
  Comprobar la instalación:   sudo bash scripts/comprobar.sh
  Pasar a una versión nueva:  sudo bash scripts/actualizar.sh   (desde el .zip nuevo)
FIN
if [ "$tunel" = si ]; then
    if [ -n "$conector" ]; then
        donde_ruta="como una dirección más en el túnel que ya existe (el del otro proyecto)"
        cat <<FIN

Acceso desde fuera de la oficina:  https://$dominio
  Túnel:                      el de otro proyecto de esta Raspberry, que lo sirve
                              $conector
                              (no se instaló otro conector: un solo túnel por
                              Raspberry; README, «Una Pi con varios proyectos»)
FIN
    else
        donde_ruta="en el túnel"
        cat <<FIN

Acceso desde fuera de la oficina:  https://$dominio
  Token del túnel:            $TOKEN_TUNEL (sólo root)
  Estado del túnel:           sudo systemctl status $SERVICIO_TUNEL
FIN
        if [ "$tunel_sin_conexion" = si ]; then
            echo "  El túnel todavía NO está conectado con Cloudflare: véase el AVISO del paso 7."
        fi
    fi
    cat <<FIN

Falta terminarlo en el panel de Cloudflare (README: «Acceso desde fuera (Cloudflare)»,
paso a paso). Hasta entonces, NO dé la dirección a nadie:
  1. Primero, una aplicación de Access sobre $dominio con «One-time PIN» como único método:
     sólo los correos permitidos y sesión de 24 horas. Anote su AUD tag.
  2. Después, el nombre público $dominio hacia http://127.0.0.1:8000
     (ningún otro servicio), $donde_ruta,
     con «Protect with Access» activado y el AUD tag de la aplicación del paso 1.
  3. Una regla de caché «Bypass» para todo $dominio.
  4. Apagados «Always Online», Rocket Loader, la ofuscación de correos y la analítica RUM.
  5. El aviso «Tunnel health» por correo al administrador.
Después, compruebe que la puerta está delante con: sudo bash scripts/comprobar.sh
FIN
    # Con el túnel compartido, el conector propio de una instalación anterior sobra; sólo
    # se avisa si sigue activado o en marcha: uno desactivado y parado no hace nada.
    propio_activo=no
    if systemctl is-enabled --quiet "$SERVICIO_TUNEL" || systemctl is-active --quiet "$SERVICIO_TUNEL"; then
        propio_activo=si
    fi
    if [ -n "$conector" ] && [ "$conector_activo" = si ] && [ "$propio_activo" = si ]; then
        cat <<FIN

Ojo: sigue instalado el túnel propio de CRUCE_FUZZY ($SERVICIO_TUNEL), de una
instalación anterior. Con el túnel compartido sobra: cuando la dirección funcione por
el del otro proyecto, quítelo (README, «Cambiar el token o quitar el túnel»):
  sudo systemctl disable --now cruce-fuzzy-tunel
  sudo rm $DIR_UNIDADES/$SERVICIO_TUNEL && sudo systemctl daemon-reload
FIN
        if [ -f "$TOKEN_TUNEL" ]; then
            echo "  sudo rm $TOKEN_TUNEL"
        fi
    fi
fi
# Contestar «no» no quita un túnel que ya estaba: se dice, y cómo quitarlo.
if [ "$tunel" = no ] && { [ -f "$TOKEN_TUNEL" ] || [ -f "$DOMINIO_TUNEL" ] \
    || systemctl is-active --quiet "$SERVICIO_TUNEL"; }; then
    cat <<FIN

El acceso desde fuera (túnel de Cloudflare) que ya estaba configurado sigue activo:
contestar «no» no lo quita. Para quitarlo (README, «Cambiar el token o quitar el túnel»):
FIN
    if [ -f "$TOKEN_TUNEL" ] || systemctl is-active --quiet "$SERVICIO_TUNEL"; then
        echo "  sudo systemctl disable --now cruce-fuzzy-tunel"
    fi
    if [ -f "$DIR_UNIDADES/$SERVICIO_TUNEL" ]; then
        echo "  sudo rm $DIR_UNIDADES/$SERVICIO_TUNEL && sudo systemctl daemon-reload"
    fi
    if [ -f "$TOKEN_TUNEL" ]; then
        echo "  sudo rm $TOKEN_TUNEL"
    fi
    if [ -f "$DOMINIO_TUNEL" ]; then
        echo "  sudo rm $DOMINIO_TUNEL"
    fi
    cat <<FIN
y, en el panel de Cloudflare, quite la dirección de CRUCE_FUZZY del túnel (o el túnel,
si no lo usa nadie más) y su aplicación de Access.
Ojo: si hay otro proyecto que use este túnel (el de CRUCE_FUZZY), apagar
cruce-fuzzy-tunel lo deja también a él sin acceso desde fuera.
FIN
fi

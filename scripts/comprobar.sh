#!/usr/bin/env bash
set -euo pipefail
# Comprueba que CRUCE_FUZZY está bien instalado en la Raspberry Pi y, si se pide,
# pasa las pruebas y mide el rendimiento en ella.
#
# Uso, desde la carpeta del .zip o desde /opt/cruce_fuzzy:
#     sudo bash scripts/comprobar.sh             el servicio, Caddy, la copia diaria,
#                                        https, el certificado, el registro de
#                                        actividad (frente a las copias) y el reloj
#     sudo bash scripts/comprobar.sh --pruebas   además, la suite de pruebas, lo que tarda
#                                        comprobar una contraseña, el benchmark y
#                                        la medida de las dos colas de tareas y la
#                                        descarga .xlsx con los dos escritores
#                                        (con internet; una hora o más)
#
# No cambia nada de la instalación. Con --pruebas usa un entorno de Python aparte
# (/opt/cruce_fuzzy-pruebas) y una carpeta temporal propia, que se borran al
# terminar; nunca los datos ni los ajustes del servicio.

QUE_SE_HACE="La comprobación"
if [ "${1:-}" = "--pruebas" ]; then
    REPETIR_CON="--pruebas"
fi
# shellcheck source=../despliegue/comun.sh
source "$(dirname "${BASH_SOURCE[0]}")/../despliegue/comun.sh"

umask 022
DIR_PRUEBAS=/opt/cruce_fuzzy-pruebas
carpeta_pruebas=""
fallos=0

bien() {
    printf '  [bien]  %s\n' "$1"
}

mal() {
    # mal TEXTO: una comprobación que falla, con qué hacer. Se cuentan y se sigue.
    printf '  [MAL]   %s\n' "$1"
    fallos=$((fallos + 1))
}

nota() {
    printf '  [nota]  %s\n' "$1"
}

respuesta() {
    # respuesta CODIGO POR_QUE: lo que respondió curl, para los mensajes. Sin respuesta
    # curl escribe «000»: entonces «no responde (POR_QUE)», no «responde «000»».
    if [ -z "$1" ] || [ "$1" = "000" ]; then
        printf 'no responde (%s)' "$2"
    else
        printf 'responde «%s»' "$1"
    fi
}

limpiar_pruebas() {
    # Al salir, pase lo que pase: el entorno y la copia del código de las pruebas,
    # y su carpeta temporal.
    rm -rf -- "$DIR_PRUEBAS"
    if [ -n "$carpeta_pruebas" ]; then
        rm -rf -- "$carpeta_pruebas"
    fi
}

aislado() {
    # aislado ORDEN...: la lanza desde la copia de las pruebas como «nobody», que
    # no puede leer los datos del servicio, con un entorno vacío (ni los ajustes
    # del servicio ni los CRUCE_ de quien lo lanza: las pruebas los fijan ellas) y
    # con los datos, los temporales y el TMPDIR en la carpeta de las pruebas. Sin la
    # terminal de root (como_usuario, en comun.sh).
    (
        cd "$DIR_PRUEBAS/backend"
        como_usuario nobody env -i PATH=/usr/local/bin:/usr/bin:/bin LANG=C.UTF-8 \
            HOME="$carpeta_pruebas" TMPDIR="$carpeta_pruebas/tmp" PYTHONDONTWRITEBYTECODE=1 \
            CRUCE_DIRECTORIO_DATOS="$carpeta_pruebas/datos" \
            CRUCE_DIRECTORIO_TEMPORAL="$carpeta_pruebas/temporal" \
            "$@"
    )
}

comprobar_servicios() {
    paso "Servicios"
    if systemctl is-active --quiet "$SERVICIO"; then
        bien "La aplicación está en marcha."
    else
        mal "La aplicación no está en marcha. Mire por qué con: sudo journalctl -u cruce-fuzzy -n 50"
    fi
    if systemctl is-enabled --quiet "$SERVICIO"; then
        bien "La aplicación arranca sola con la Raspberry."
    else
        mal "La aplicación no arranca sola con la Raspberry. Actívelo con: sudo systemctl enable cruce-fuzzy"
    fi
    if systemctl is-active --quiet "$SERVICIO_CADDY" && systemctl is-enabled --quiet "$SERVICIO_CADDY"; then
        bien "Caddy (https) está en marcha y arranca solo."
    else
        mal "Caddy no está en marcha o no arranca solo. Mire por qué con: sudo journalctl -u cruce-fuzzy-caddy -n 50"
    fi
    if caddy_poscuantico; then
        bien "Caddy $(version_caddy) hace intercambio de claves poscuántico (X25519MLKEM768) en la red local."
    else
        # Riesgo aceptado (5-12-2026): los backports de Debian sólo traen Caddy 2.11 para
        # amd64; en la Pi (arm64) se sigue con el intercambio clásico. Nota, no falla.
        nota "Caddy $(version_caddy) no hace intercambio de claves poscuántico en la red local (hace falta la $CADDY_POSCUANTICO o posterior, de los backports de Debian; para arm64 todavía no está). Si llega a estar, se instala con: sudo bash scripts/instalar.sh"
    fi
    if systemctl is-active --quiet "$TEMPORIZADOR" && systemctl is-enabled --quiet "$TEMPORIZADOR"; then
        bien "La copia diaria de la base está programada."
    else
        mal "La copia diaria de la base no está programada. Actívela con: sudo systemctl enable --now $TEMPORIZADOR"
    fi
    local ultima
    ultima="$(find "$DIR_RESPALDOS" -maxdepth 1 -name 'usuarios-*.sqlite3' -printf '%f\n' 2>/dev/null \
        | sort | tail -n 1 || true)"
    if [ -n "$ultima" ]; then
        bien "Última copia de la base: $ultima (en $DIR_RESPALDOS)."
    else
        nota "Todavía no hay ninguna copia de la base: la primera se hace en el primer día."
    fi
    if [ -f "$DIR_CODIGO/venv/$MARCA_VENV" ]; then
        bien "La instalación de $DIR_CODIGO está completa."
    else
        mal "La instalación de $DIR_CODIGO no está completa. Ejecute: sudo bash scripts/instalar.sh"
    fi
    # Como el servicio (como_cruce): que la aplicación pueda cargar el escritor de Rust.
    if como_cruce "$DIR_CODIGO/venv/bin/python" -c 'import cruce_xlsx' >/dev/null 2>&1; then
        bien "El escritor .xlsx rápido (Rust) está instalado."
    else
        mal "El escritor .xlsx rápido (Rust) no está instalado o no carga: la aplicación \
funciona, pero las descargas .xlsx salen más lentas (con xlsxwriter). Repita sudo bash \
scripts/actualizar.sh con un .zip que lleve la carpeta ruedas/."
    fi
    if [ -f "$DIR_ANTERIOR/venv/$MARCA_VENV" ]; then
        nota "Hay una versión anterior en $DIR_ANTERIOR (sudo bash scripts/actualizar.sh --volver)."
    fi
}

comprobar_acceso() {
    paso "Acceso desde los PCs"
    local ip codigo huella sin_respuesta
    ip="$(ip_del_entorno)"
    sin_respuesta="Caddy no está en marcha, o la IP no es la de esta Raspberry"
    if ! es_ipv4 "$ip"; then
        mal "No se encuentra la IP de la Raspberry en CRUCE_HOSTS_PERMITIDOS de $ARCHIVO_ENTORNO."
        return 0
    fi
    if esperar_salud "$ip" 15; then
        bien "Responde en https://$ip con el certificado de la oficina."
    else
        mal "No responde en https://$ip. Compruebe que es la IP de la Raspberry (hostname -I) \
y mire: sudo journalctl -u cruce-fuzzy -n 50 y sudo journalctl -u cruce-fuzzy-caddy -n 50"
    fi
    codigo="$(curl --silent --output /dev/null --max-time 5 --write-out '%{http_code}' \
        "http://$ip/" 2>/dev/null || true)"
    if [ "$codigo" = "301" ] || [ "$codigo" = "308" ]; then
        bien "Por http (sin la s) no se ofrece la aplicación: se redirige a https."
    else
        mal "Por http://$ip/ $(respuesta "$codigo" "$sin_respuesta"), y debería redirigir a \
https. Vuelva a ejecutar: sudo bash scripts/instalar.sh (rehace la configuración de Caddy)."
    fi
    codigo="$(curl --silent --output /dev/null --max-time 5 --write-out '%{http_code}' \
        "http://$ip/certificado-oficina.crt" 2>/dev/null || true)"
    if [ "$codigo" = "200" ]; then
        bien "El certificado se descarga en http://$ip/certificado-oficina.crt"
    else
        mal "El certificado no se descarga en http://$ip/certificado-oficina.crt: \
$(respuesta "$codigo" "$sin_respuesta"). Vuelva a ejecutar: sudo bash scripts/instalar.sh"
    fi

    # Lo de arriba se pregunta desde la propia Raspberry: no pasa por el cortafuegos.
    local cerrados_ufw
    cerrados_ufw="$(puertos_cerrados_por_ufw "$ip")"
    if [ -n "$cerrados_ufw" ]; then
        mal "$(texto_ufw_cerrado "$ip" "$cerrados_ufw")"
    elif command -v ufw >/dev/null 2>&1 \
        && grep -q '^Status: active' <<<"$(LC_ALL=C ufw status 2>/dev/null || true)"; then
        bien "El cortafuegos (UFW) deja entrar al 80 y al 443."
    fi

    # La autoridad, en la carpeta privada de DynamicUser (sólo root y la unidad): con la
    # unidad de antes, en /var/lib/cruce_fuzzy-caddy del usuario caddy, que comparte el
    # Caddy del sistema (de otro proyecto), cualquiera de sus procesos podía leer root.key.
    if [ -L "$DIR_ESTADO_CADDY" ] && [ -d "$DIR_ESTADO_CADDY_PRIVADO" ]; then
        bien "La autoridad de Caddy está en su carpeta privada ($DIR_ESTADO_CADDY_PRIVADO)."
    elif [ -d "$DIR_ESTADO_CADDY" ]; then
        mal "La autoridad de Caddy sigue en $DIR_ESTADO_CADDY, al alcance del usuario caddy \
(el del Caddy del sistema). Actualice con: sudo bash scripts/actualizar.sh (systemd la pasa a la \
carpeta privada sin cambiarla)."
    fi
    if [ -f "$RAIZ_CADDY" ] && huella="$(huella_certificado)"; then
        bien "Huella SHA-256 del certificado de la oficina (compárela en cada PC):"
        printf '            %s\n' "$huella"
        if cmp -s "$RAIZ_CADDY" "$CERTIFICADO_PUBLICO"; then
            bien "El certificado que descargan los PCs es el que usa Caddy."
        else
            mal "El certificado que descargan los PCs ($CERTIFICADO_PUBLICO) no es el que usa \
Caddy. Vuelva a ejecutar: sudo bash scripts/instalar.sh (lo copia de nuevo)."
        fi
    else
        mal "No se encuentra el certificado raíz de Caddy ($RAIZ_CADDY). Mire: sudo journalctl -u cruce-fuzzy-caddy -n 50"
    fi
}

comprobar_actividad() {
    paso "Registro de actividad"
    # Recorre la cadena de apuntes y la compara con cada copia de la base. Lo que dice
    # el comando sale tal cual (arriba de esta línea); aquí sólo se cuenta su falla, con
    # «|| resultado=$?»: una falla no corta las demás comprobaciones ni salta el trap. Con
    # 3 no hay base todavía (nadie ha creado el administrador): no hay nada que tocar.
    local -a copias=()
    local resultado=0 con_copias=""
    if [ -d "$DIR_RESPALDOS" ]; then
        copias=(--copias "$DIR_RESPALDOS")
    fi
    como_cruce "$DIR_CODIGO/venv/bin/python" -m herramientas.actividad verificar "${copias[@]}" || resultado=$?
    con_copias="$(find "$DIR_RESPALDOS" -maxdepth 1 -name '*.sqlite3' -print -quit 2>/dev/null || true)"
    if [ "$resultado" -eq 0 ] && [ -n "$con_copias" ]; then
        bien "El registro de actividad está íntegro y cuadra con las copias."
    elif [ "$resultado" -eq 0 ]; then
        bien "El registro de actividad está íntegro (todavía no hay copias con las que compararlo)."
    elif [ "$resultado" -eq 3 ]; then
        nota "Todavía no hay base de usuarios, ni registro de actividad que comprobar: se crean con el primer administrador (sudo bash scripts/instalar.sh lo pide al final)."
    else
        mal "El registro de actividad no cuadra (arriba). Puede haberse tocado fuera de la \
aplicación: no borre las copias de $DIR_RESPALDOS y avise a quien instaló la Raspberry. \
Si se volvió a una copia de la base, las copias posteriores salen así: apártelas (README \
«Al volver a una copia de la base»)."
    fi
}

comprobar_tunel() {
    # Sólo si hay acceso desde fuera: el túnel propio (existe su token) o un nombre de
    # fuera guardado (el túnel de otro proyecto de esta Raspberry; README, «Una Pi con
    # varios proyectos»). Con el nombre guardado se mira siempre la redirección a Access:
    # si el conector ajeno desaparece, no puede pasar en silencio. Todo se cuenta con
    # «mal»/«bien»: una falla no corta las demás comprobaciones.
    local conector="" unidad="$SERVICIO_TUNEL"
    if [ ! -f "$TOKEN_TUNEL" ]; then
        if [ ! -f "$DOMINIO_TUNEL" ]; then
            return 0
        fi
        if conector="$(conector_ajeno)"; then
            unidad="$(basename "$conector")"
        else
            conector=""
        fi
    fi
    paso "Acceso desde fuera (Cloudflare)"
    local dominio="" codigo_y_destino codigo destino
    local ver_registro="sudo journalctl -u $unidad -n 50 y "
    if [ ! -f "$TOKEN_TUNEL" ] && [ -z "$conector" ]; then
        # Sin túnel no hay registro que mirar: no se cita uno que no existe.
        ver_registro=""
        mal "Hay un nombre de fuera guardado ($DOMINIO_TUNEL) pero ningún túnel: ni el de CRUCE_FUZZY (no hay token) ni uno de otro proyecto activado o en marcha. Desde fuera no se puede entrar. Si se quitó a propósito, borre también ese archivo (sudo rm $DOMINIO_TUNEL; README, «Cambiar el token o quitar el túnel»); si no, vuelva a ejecutar sudo bash scripts/instalar.sh (o ponga en marcha el túnel del otro proyecto)."
    fi
    if [ -n "$conector" ]; then
        # El conector es de otro proyecto: su /ready no es cosa nuestra. Lo que prueba el
        # túnel de punta a punta es la redirección a Access de nuestra dirección (abajo).
        if systemctl is-active --quiet "$unidad"; then
            bien "El túnel es el de otro proyecto de esta Raspberry: lo sirve $unidad ($conector), en marcha."
        else
            mal "El túnel es el de otro proyecto de esta Raspberry ($conector) y no está en marcha. Mire por qué con: sudo journalctl -u $unidad -n 50"
        fi
        if conector_registra_peticiones "$unidad"; then
            mal "$(texto_conector_registra "$unidad")"
        fi
    fi
    if [ -f "$TOKEN_TUNEL" ]; then
        if ! systemctl is-active --quiet "$SERVICIO_TUNEL"; then
            mal "El túnel de Cloudflare no está en marcha. Mire por qué con: sudo journalctl -u cruce-fuzzy-tunel -n 50"
        elif ! tunel_con_metricas; then
            nota "El túnel está en marcha, pero la versión instalada no deja comprobar si conectó con Cloudflare. Para tenerlo: sudo bash scripts/actualizar.sh (desde el .zip nuevo)."
        elif ! command -v ss >/dev/null 2>&1; then
            mal "$TEXTO_SIN_SS"
        elif tunel_conectado 10; then
            bien "El túnel de Cloudflare está en marcha y conectado."
        else
            mal "$TEXTO_TUNEL_SIN_CONEXION"
        fi
        # El conector propio se actualiza con apt (unattended-upgrades): sin la lista del
        # repositorio, se queda en la versión instalada y Cloudflare acaba rechazándola.
        if ! hay_lista_cloudflare; then
            mal "No hay ninguna lista activa del repositorio de Cloudflare (pkg.cloudflare.com/cloudflared) en /etc/apt/sources.list.d: cloudflared ya no se actualizará, y Cloudflare deja de admitir las versiones de más de un año. Para reponerla, vuelva a ejecutar: sudo bash scripts/instalar.sh (conteste «s» al túnel; el token guardado se conserva)."
        fi
    fi
    if [ -f "$DOMINIO_TUNEL" ]; then
        dominio="$(head -n 1 "$DOMINIO_TUNEL" | tr -d '[:space:]' || true)"
    fi
    if [ -z "$dominio" ]; then
        mal "No se encuentra el dominio del túnel ($DOMINIO_TUNEL). Vuelva a ejecutar: sudo bash scripts/instalar.sh"
    else
        # Sin código de Access y sin seguir la redirección (nada de -L): hay que ver la
        # primera respuesta, que debe ser la de Access y no la de la aplicación.
        codigo_y_destino="$(curl --silent --output /dev/null --max-time 10 \
            --write-out '%{http_code} %{redirect_url}' "https://$dominio/api/salud" 2>/dev/null || true)"
        codigo="${codigo_y_destino%% *}"
        destino=""
        if [[ "$codigo_y_destino" == *" "* ]]; then
            destino="${codigo_y_destino#* }"
        fi
        if [ "$codigo" = "200" ]; then
            mal "PELIGRO: https://$dominio/api/salud responde sin pedir el código de Access: la puerta de Cloudflare no está delante de la aplicación. Cualquiera en internet llega a su pantalla de entrada. Revise la aplicación de Access en el panel de Cloudflare (README, «Acceso desde fuera»)."
        elif { [ "$codigo" = "302" ] || [ "$codigo" = "303" ]; } && [[ "$destino" =~ ^https://[A-Za-z0-9.-]+\.cloudflareaccess\.com(/|$) ]]; then
            bien "Sin código de Access, https://$dominio redirige a la puerta de Cloudflare."
        else
            mal "https://$dominio/api/salud $(respuesta "$codigo" "el nombre aún no existe en el DNS, o no hay conexión"), y debería redirigir a Access. Puede ser una falla del túnel o de Cloudflare: mire ${ver_registro}el panel de Cloudflare."
        fi
    fi
    if [ "$(timedatectl show -p NTPSynchronized --value 2>/dev/null || true)" = "yes" ]; then
        bien "La hora está sincronizada (Access rechaza firmas con el reloj desfasado)."
    else
        mal "La hora no está sincronizada: con el reloj desfasado, Cloudflare Access rechazaría las entradas. Revise /etc/systemd/timesyncd.conf (el README lo explica)."
    fi
}

comprobar_reloj() {
    paso "Reloj"
    local sincronizado
    sincronizado="$(timedatectl show -p NTPSynchronized --value 2>/dev/null || true)"
    if [ "$sincronizado" = "yes" ]; then
        bien "El reloj está sincronizado."
    else
        mal "El reloj no está sincronizado: los navegadores pueden rechazar el certificado y \
las entradas caducar cuando no toca. Pida a TI la dirección de su servidor de hora (NTP) y \
póngala en /etc/systemd/timesyncd.conf (el README lo explica)."
    fi
}

pasar_pruebas() {
    # La suite completa, lo que tarda una contraseña, el benchmark y la medida de
    # las dos colas y la descarga con los dos escritores, sobre el código instalado. Lo que falle se cuenta; las fallas de preparación abortan.
    paso "Pruebas en esta Raspberry (con internet; tardan una hora o más)"
    if ! id -u nobody >/dev/null 2>&1; then
        fallar "No existe el usuario «nobody» del sistema, con el que se pasan las pruebas."
    fi
    trap limpiar_pruebas EXIT
    if [ -e "$DIR_PRUEBAS" ]; then
        echo "Se borra $DIR_PRUEBAS, que quedó de una comprobación anterior."
        rm -rf -- "$DIR_PRUEBAS"
    fi
    # En el disco y no en /tmp, que en Trixie está en la memoria.
    carpeta_pruebas="$(mktemp -d -p /var/tmp cruce_fuzzy-pruebas.XXXXXX)"

    echo "Preparando un entorno de Python aparte en $DIR_PRUEBAS..."
    if ! copiar_codigo "$DIR_CODIGO" "$DIR_PRUEBAS"; then
        fallar "No se pudo copiar el código a $DIR_PRUEBAS (mensaje de arriba). Compruebe \
que queda espacio en el disco."
    fi
    # Las mismas versiones que el servicio, sin resolver nada (en un subshell:
    # termina con «fallar» si algo va mal, y así se dice aquí qué estaba haciendo)...
    if ! (instalar_entorno_python "$DIR_PRUEBAS"); then
        fallar "No se pudo preparar el entorno de las pruebas (mensaje de arriba)."
    fi
    # ...y sólo pytest y httpx, con las versiones de requirements-dev.txt. Éste
    # incluye requirements.txt, que traería versiones distintas de las de Linux.
    local -a herramientas=()
    mapfile -t herramientas < <(grep -E '^(pytest|httpx)==' \
        "$DIR_PRUEBAS/backend/requirements-dev.txt" | sed 's/[[:space:]#].*//' || true)
    if [ "${#herramientas[@]}" -ne 2 ]; then
        fallar "No se encuentran las versiones de pytest y httpx en requirements-dev.txt. \
Es una falla del paquete: avise a quien preparó el .zip."
    fi
    # Con la lista de Linux como restricciones (-c): lo que tienen en común con la
    # aplicación (anyio, idna, h11...) se queda en sus versiones. Lo que sólo usan
    # ellas (pluggy, iniconfig, httpcore...) no está fijado en ninguna lista.
    if ! "$DIR_PRUEBAS/venv/bin/python" -m pip install --disable-pip-version-check \
        --no-input --only-binary=:all: -c "$DIR_PRUEBAS/$LISTA_LINUX" "${herramientas[@]}" \
        || ! "$DIR_PRUEBAS/venv/bin/python" -m pip check; then
        fallar "No se pudieron instalar las herramientas de pruebas (mensaje de arriba). \
Compruebe que la Raspberry tiene internet (ping -c 3 pypi.org)."
    fi
    if ! install -d -m 700 -o nobody "$carpeta_pruebas/datos" "$carpeta_pruebas/temporal" \
        "$carpeta_pruebas/tmp" || ! chown nobody "$carpeta_pruebas" \
        || ! chown -R nobody "$DIR_PRUEBAS"; then
        fallar "No se pudieron preparar las carpetas de las pruebas (mensaje de arriba)."
    fi

    paso "Suite de pruebas"
    local codigo_suite=0
    aislado "$DIR_PRUEBAS/venv/bin/python" -m pytest -p no:cacheprovider || codigo_suite=$?
    if [ "$codigo_suite" -eq 0 ]; then
        bien "Todas las pruebas pasan en la Raspberry."
    elif [ "$codigo_suite" -eq 2 ]; then
        # pytest sale con 2 al presionar Ctrl+C (o si no pudo cargar las pruebas): no se
        # sigue con la medida y el benchmark. Lo de las pruebas se borra al salir.
        fallar "Las pruebas se interrumpieron (Ctrl+C, o no se pudieron cargar: \
arriba). No se sigue con la medida ni con el benchmark."
    else
        mal "Hay pruebas que fallan en la Raspberry (arriba). Guarde la salida y avise a quien \
preparó el .zip."
    fi

    paso "Lo que tarda comprobar una contraseña (con los ajustes del servicio)"
    if como_cruce "$DIR_CODIGO/venv/bin/python" -m herramientas.medir_contrasena; then
        bien "Medido (arriba)."
    else
        mal "Comprobar una contraseña es demasiado lento en esta Raspberry (arriba)."
    fi

    paso "Benchmark (tiempos del cruce; tarda unos minutos)"
    if aislado "$DIR_PRUEBAS/venv/bin/python" tests/benchmark.py; then
        bien "Benchmark terminado. Copie las cifras de arriba en la tabla «Rendimiento en la \
Raspberry Pi 5» del README."
    else
        mal "El benchmark no terminó (arriba)."
    fi

    # Spec de las dos colas, §5.3: las mismas medidas que en el PC, con los ajustes
    # por defecto (aislado no carga el entorno del servicio). Sólo se muestran: lo que
    # se espera de la Pi no es lo del PC, y se decide a la vista de las cifras.
    paso "Dos colas de tareas (concurrencia y memoria; en la Pi, unas 2 horas)"
    if aislado "$DIR_PRUEBAS/venv/bin/python" tests/benchmark.py --concurrencia; then
        bien "Medida de las dos colas terminada; sus cifras, arriba, sin compararlas con las \
del PC. Si un .csv tarda mucho más con dos cruces en marcha o la memoria se acerca a la de \
la Raspberry, ajuste CRUCE_HILOS_PESADOS o los umbrales en /etc/cruce_fuzzy/entorno \
(README, «Dos colas de tareas»)."
    else
        mal "La medida de las dos colas no terminó (arriba)."
    fi

    # Spec del escritor .xlsx en Rust, §5.3: la descarga del cruce en el peor caso
    # (1 048 575 filas) con los dos escritores, en el mismo entorno aislado, que lleva
    # la rueda. Sólo se muestran, como las de las colas.
    paso "Descarga .xlsx con los dos escritores, Rust y xlsxwriter (unos minutos cada una)"
    if aislado "$DIR_PRUEBAS/venv/bin/python" tests/benchmark.py --descarga --escritor rust; then
        bien "Descarga con el escritor de Rust medida; sus cifras, arriba, sin compararlas \
con las del PC."
    else
        mal "La medida de la descarga con el escritor de Rust no terminó (arriba)."
    fi
    if aislado "$DIR_PRUEBAS/venv/bin/python" tests/benchmark.py --descarga --escritor xlsxwriter; then
        bien "Descarga con xlsxwriter (el escritor de respaldo) medida; sus cifras, arriba, \
sin compararlas con las del PC."
    else
        mal "La medida de la descarga con xlsxwriter no terminó (arriba)."
    fi
}

con_pruebas=no
case "${1:-}" in
    "")
        if [ "$#" -gt 0 ]; then
            fallar "No se entiende el argumento vacío. Uso: sudo bash scripts/comprobar.sh [--pruebas]"
        fi
        ;;
    --pruebas)
        if [ "$#" -gt 1 ]; then
            fallar "Sobra «$2». Uso: sudo bash scripts/comprobar.sh --pruebas"
        fi
        con_pruebas=si
        ;;
    *)
        fallar "No se entiende «$1». Uso: sudo bash scripts/comprobar.sh, o sudo bash scripts/comprobar.sh \
--pruebas para pasar además las pruebas y medir el rendimiento."
        ;;
esac
if [ "$(id -u)" -ne 0 ]; then
    fallar "Hay que ejecutarlo como administrador. Escriba: sudo bash $(basename "$0")${REPETIR_CON:+ $REPETIR_CON}"
fi
if [ ! -f "$ARCHIVO_ENTORNO" ]; then
    fallar "No hay ninguna instalación (faltan los ajustes, $ARCHIVO_ENTORNO). Para \
instalar: sudo bash scripts/instalar.sh"
fi

comprobar_servicios
comprobar_acceso
comprobar_actividad
comprobar_tunel
comprobar_reloj
if [ "$con_pruebas" = si ]; then
    pasar_pruebas
fi

if [ "$fallos" -eq 0 ]; then
    printf '\nTodo correcto.\n'
elif [ "$fallos" -eq 1 ]; then
    printf '\n%s\n' "Hay 1 comprobación que falla (marcada con MAL arriba). Dice qué hacer; \
si no se arregla, guarde esta salida y avise." >&2
    exit 1
else
    printf '\n%s\n' "Hay $fallos comprobaciones que fallan (marcadas con MAL arriba). Cada \
una dice qué hacer; si no se arregla, guarde esta salida y avise." >&2
    exit 1
fi

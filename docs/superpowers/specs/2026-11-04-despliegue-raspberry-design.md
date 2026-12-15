# Despliegue en la Raspberry Pi 5 — especificación

Pieza 2 de 4 del paso a **servidor de la oficina en una Raspberry Pi 5** (la 1,
usuarios y acceso, está terminada: `2026-11-03-usuarios-y-acceso-design.md`).
Fecha: 4 de noviembre de 2026. Enfoque aprobado: **Caddy delante**, con su
autoridad de certificados interna.

Quedan para después: 3, registro de actividad; 4, dos colas de tareas.

---

## 1. Para qué

La aplicación tiene que vivir en una Raspberry Pi 5 de 8 GB, siempre encendida en
la red de la oficina, y servir por HTTPS a varias personas desde el navegador de
sus PCs, con el control de usuarios de la pieza 1 activado. Quien la instala no
es necesariamente técnico: instalar, actualizar, volver atrás y recuperar el
acceso son órdenes que se copian del README.

Éxito:

* con la Pi recién instalada y un `.zip` hecho con `empaquetar.bat`, una sola
  orden deja la aplicación funcionando en `https://IP`, arrancando sola con la Pi
  y reiniciándose si falla;
* un PC que ha instalado una vez el certificado de la oficina entra sin avisos
  del navegador; uno que no lo ha instalado ve el aviso y nada más (nunca se
  sirve la aplicación por HTTP a otros equipos);
* actualizar no toca datos ni ajustes, y si la versión nueva no arranca se
  vuelve sola a la anterior;
* en un PC con Windows, `iniciar.bat` sigue exactamente como hoy.

### Lo que dijo la persona usuaria / lo que se supone

| Decidido por la persona usuaria | |
|---|---|
| HTTPS | **Caddy delante** (no la aplicación sirviendo HTTPS, no un certificado de TI) |
| Dirección | **IP fija** (`https://192.168.x.y`); el router o TI la reserva |
| Instalación | **Con internet** en la Pi (apt y pip); el uso diario no lo necesita |
| Sistema | **Raspberry Pi OS 64 bits actual** (Debian 13 «Trixie», Python 3.13) |
| Alcance de la red | **Sólo la oficina** de momento (Tailscale descartado por ahora; se podría poner delante después sin rehacer nada) |

Supuestos (propuestos y sin respuesta: se pueden quitar al revisar esta spec):

* copia diaria de la base de usuarios, con las 7 últimas;
* actualizar guarda la versión anterior y vuelve a ella si la nueva no arranca;
* la interfaz se construye en Windows (va dentro del `.zip`): la Pi no necesita
  Node;
* la Pi arranca de una tarjeta SD o de un disco USB/NVMe; se recomienda disco
  (los temporales escriben mucho), pero no se exige.

## 2. Alcance

Dentro: los scripts de Linux (`instalar.sh`, `actualizar.sh`, `iniciar.sh`,
`comprobar.sh`), las plantillas del servicio, del temporizador y de Caddy, la
lista bloqueada para Linux ARM, los ajustes nuevos (`hosts_permitidos`), el
comando de copia de la base, la medición de scrypt, el reparto del certificado
raíz, la documentación (README: «Servidor en la Raspberry») y las pruebas.

Fuera (otras piezas o YAGNI): registro de actividad (3), colas (4), instalación
sin internet, acceso desde fuera de la oficina, un nombre DNS (el certificado se
podría ampliar después), cortafuegos (la aplicación sólo escucha en `127.0.0.1`;
fuera quedan el 80 y el 443 de Caddy y lo que ya tuviera la Pi, como SSH),
varias Raspberry, monitorización.

## 3. Cómo queda montado

```
PC ──https──▶ Caddy :443 (tls internal, IP) ──http──▶ uvicorn 127.0.0.1:8000 (servicio cruce-fuzzy)
PC ──http───▶ Caddy :80  ─ /certificado-oficina.crt → archivo; lo demás → redirección a https
```

| Qué | Dónde | Dueño |
|---|---|---|
| Código, interfaz construida y entorno de Python | `/opt/cruce_fuzzy` (`venv` dentro) | root, sólo lectura para el servicio |
| Versión anterior | `/opt/cruce_fuzzy.anterior` | root |
| Base de usuarios | `/var/lib/cruce_fuzzy/datos` | usuario `cruce`, permisos 700 |
| Temporales de las sesiones | `/var/lib/cruce_fuzzy/temporal` (en disco: en Trixie `/tmp` está en RAM) | `cruce`, 700 |
| Copias de la base | `/var/lib/cruce_fuzzy/respaldos` | `cruce`, 700 |
| Certificado raíz para descargar | `/var/lib/cruce_fuzzy/publico/certificado-oficina.crt` | root, 644 (es público) |
| Ajustes | `/etc/cruce_fuzzy/entorno` | root, 640, grupo `cruce` |
| Caddy | `/etc/caddy/Caddyfile` (generado) | root |

### 3.1 La aplicación

* Servicio `cruce-fuzzy.service` de systemd: usuario de sistema `cruce` sin
  consola, `uvicorn main:app --host 127.0.0.1 --port 8000 --workers 1
  --proxy-headers --forwarded-allow-ips 127.0.0.1`, `Restart=on-failure`,
  arranca con la Pi (`WantedBy=multi-user.target`, después de la red).
* Endurecido: `NoNewPrivileges`, `ProtectSystem=strict`, `ProtectHome`,
  `PrivateTmp`, `ReadWritePaths=/var/lib/cruce_fuzzy`, `MemoryMax=6G` (que un
  cruce desbocado no tumbe la Pi entera: el total medido del proceso fue 550 MB).
* `EnvironmentFile=/etc/cruce_fuzzy/entorno`, que el instalador escribe con:
  `CRUCE_AUTENTICACION_ACTIVADA=true`, `CRUCE_COOKIE_SEGURA=true`,
  `CRUCE_DIRECTORIO_DATOS`, `CRUCE_DIRECTORIO_TEMPORAL` y
  `CRUCE_HOSTS_PERMITIDOS` (la IP, `127.0.0.1` y `localhost`). Al actualizar no
  se toca.
* Los registros van a journald (`journalctl -u cruce-fuzzy`). Siguen las reglas
  de siempre: metadatos, nunca datos.

### 3.2 Cambios en la aplicación

* **`hosts_permitidos`** (`config.py`, tupla, vacía por defecto = sin
  comprobar, como hoy). Con valores, se rechazan las peticiones con otro
  `Host` (400, con el envoltorio de error en español; `TrustedHostMiddleware`
  de Starlette responde un texto en inglés, así que se usa su lógica dentro de
  un middleware propio o se envuelve su respuesta). Protege del «DNS rebinding»: una web maliciosa que hace que su
  nombre apunte a la IP de la Pi.
* **Cabeceras del proxy**: con `--proxy-headers`, `request.url.scheme` es
  `https` cuando Caddy lo dice (`X-Forwarded-Proto`), y sólo si la petición
  viene de `127.0.0.1`. Caddy conserva el `Host`. Así, sin tocar código, el
  control de `Origin` (`rutas/dependencias.py`) compara con `https://IP` y la
  comprobación de la pieza 1 de «cookie segura por http» no salta. Se prueba
  (§10) que una petición con `X-Forwarded-Proto: https` desde otra dirección no
  cuenta como https.
* **Copia de la base**: `python -m herramientas.respaldo` copia la base con la
  API de copia de `sqlite3` (coherente aunque el servidor esté escribiendo) a
  `respaldos/usuarios-AAAAMMDD-HHMM.sqlite3` y deja las 7 más recientes. Mensajes
  en español y sin traza, como `herramientas.usuarios`. Lo lanza
  `cruce-fuzzy-respaldo.timer` una vez al día (con `Persistent=true`, por si la
  Pi estaba apagada a esa hora).
* **Medición de scrypt**: `python -m herramientas.medir_contrasena` mide 20
  comprobaciones con los parámetros actuales y dice la mediana; si pasa de
  0,25 s, propone el `scrypt_n` mayor que cumple (no lo cambia solo). El hash
  ya guarda sus parámetros y se rehace al entrar si cambian (pieza 1), así que
  ajustarlos después no deja a nadie fuera.

### 3.3 Caddy

`/etc/caddy/Caddyfile`, generado por el instalador a partir de una plantilla
(`despliegue/Caddyfile.plantilla`):

* opciones globales: `skip_install_trust` (no tocar el almacén del sistema),
  sin registro de accesos (las direcciones llevan identificadores; regla 4);
* `https://IP { tls internal; reverse_proxy 127.0.0.1:8000 }`, con
  `request_body max_size` igual al tamaño máximo de subida de `config.py` más
  margen, y tiempos de espera holgados (una descarga grande tarda);
* `http://IP { handle /certificado-oficina.crt { file_server desde publico/ };
  handle { redir https://{host}{uri} } }`.

La autoridad interna de Caddy tiene una raíz de unos 10 años; el certificado de
la Pi dura horas y Caddy lo renueva solo. Se instala desde el repositorio de
Debian (`apt install caddy`), que en Trixie trae una versión con `tls internal`
para direcciones IP; el instalador comprueba la versión.

### 3.4 El certificado de la oficina

Tras arrancar Caddy por primera vez, el instalador copia su raíz
(`/var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt`) a
`publico/certificado-oficina.crt` y muestra su **huella SHA-256**. Cada PC lo
descarga de `http://IP/certificado-oficina.crt` y lo instala en «Entidades de
certificación raíz de confianza» (README con los pasos de Windows, y una línea
para Firefox, que tiene su propio almacén). Por HTTP cualquiera en la red
podría cambiar el archivo por el camino: por eso el README pide comparar la
huella que muestra Windows con la que dio la Pi. `comprobar.sh` la vuelve a
mostrar cuando haga falta.

## 4. Instalar

Se copia el `.zip` a la Pi, se descomprime (`python3 -m zipfile -e …`, sin
depender de `unzip`) y, dentro, `sudo bash instalar.sh` (con `bash`: el `.zip`
no conserva el permiso de ejecución). Pasos, cada uno con su mensaje y, si
falla, qué hacer:

1. Comprobaciones: root, `aarch64`, Debian 13 o posterior, Python ≥ 3.13,
   `frontend/dist/index.html` presente, 2 GB libres en `/var/lib`, y el reloj
   sincronizado (`timedatectl`): sin hora correcta el certificado de la Pi y la
   caducidad de las entradas fallan. Si no está sincronizado, avisa y explica
   (servidor NTP de la oficina o la pila del reloj de la Pi 5); no aborta.
2. `apt install` de `python3-venv`, `caddy` y `sqlite3`.
3. Usuario `cruce` y carpetas con sus permisos.
4. Copia del código a `/opt/cruce_fuzzy`, `venv` nuevo, `pip install --no-deps
   -r backend/requirements-bloqueado-linux.txt` y `pip check`.
5. Pregunta la IP, proponiendo la de la interfaz principal; la valida.
6. Escribe `/etc/cruce_fuzzy/entorno` (sólo si no existe) y el `Caddyfile`;
   instala y arranca `cruce-fuzzy.service`, el temporizador de la copia y Caddy.
7. Espera a `https://IP/api/salud` (con la raíz de Caddy como autoridad, sin
   `-k`). Si no responde en 60 s, muestra las últimas líneas de journald.
8. Si no hay administrador, lanza `herramientas.usuarios crear-administrador`
   como `cruce`.
9. Resumen: la dirección, la huella del certificado, dónde está todo y las
   órdenes de uso diario.

Volver a ejecutar `instalar.sh` sobre una instalación hecha no rompe nada: no
toca datos, ni el archivo de ajustes, ni crea otro administrador; para cambiar
de versión se dice que use `actualizar.sh`.

## 5. Actualizar y volver atrás

`sudo bash actualizar.sh`, desde el `.zip` nuevo descomprimido:

1. Las comprobaciones del paso 1 que apliquen.
2. Para el servicio y guarda `/opt/cruce_fuzzy` como `/opt/cruce_fuzzy.anterior`
   (sustituye la anterior de antes).
3. Copia el código nuevo. Si la lista bloqueada no cambió, reutiliza el `venv`;
   si cambió, crea uno nuevo.
4. Arranca y espera a `/api/salud`. Si no responde, **vuelve sola** a la
   anterior, la arranca y lo dice.

`sudo bash actualizar.sh --volver` vuelve a la anterior a mano. Ninguno de los
dos toca `/var/lib/cruce_fuzzy` ni `/etc/cruce_fuzzy`. Una base de usuarios con
una versión de esquema más nueva que la del código (la pieza 1 la marca con
`user_version`) da un error claro al arrancar: el README dice que, para volver
atrás en ese caso, se restaure también la copia de la base de antes de
actualizar (por eso `actualizar.sh` hace una copia antes de empezar).

## 6. Dependencias para Linux ARM

`requirements-bloqueado.txt` es la lista de Windows y no sirve tal cual: con
`uvicorn[standard]`, en Linux se instala `uvloop` y no `colorama`. Se añade
`requirements-bloqueado-linux.txt`, con las **mismas versiones** de todo lo
común, `uvloop` fijado y sin lo que sólo es de Windows. Se instala con
`--no-deps` (lo que no esté en la lista no entra) y después `pip check` (si
falta algo, el instalador para con un mensaje).

* Se verifica aquí que existe una rueda para `manylinux aarch64` y CPython 3.13
  de cada paquete (`pip download --only-binary=:all: --platform … --no-deps`):
  así ninguno se compila en la Pi. Lo comprueba una prueba que no necesita red
  (compara la lista de Linux con la de Windows: mismas versiones en lo común,
  las diferencias permitidas son sólo las de plataforma).
* Que funcionen de verdad en ARM se comprueba en la Pi con `comprobar.sh`. No
  se puede probar desde aquí; se dice así en el README.
* CLAUDE.md, «Añadir o subir una dependencia», gana un paso: actualizar también
  la lista de Linux y volver a comprobar las ruedas.

## 7. Comprobar y medir: `comprobar.sh`

Se ejecuta en la Pi (`sudo bash comprobar.sh`) tras instalar o actualizar:

* estado del servicio, de Caddy y del temporizador, `/api/salud` por https, la
  huella del certificado y la sincronización del reloj;
* con `--pruebas`: crea un `venv` aparte (`/opt/cruce_fuzzy-pruebas`, se borra
  al acabar) con `requirements-dev`, pasa la suite completa sobre una carpeta
  temporal propia (nunca la de datos ni la del servicio), mide scrypt y lanza
  `tests/benchmark.py`. Las cifras se pegan en una tabla nueva del README,
  «Rendimiento en la Raspberry Pi 5»; hasta entonces la tabla dice «sin medir».

## 8. `iniciar.sh`

El equivalente de `iniciar.bat` para un PC con Linux o para probar en la propia
Pi sin servicio: `venv` en `backend/.venv`, lista bloqueada de Linux, interfaz
ya construida (o construirla si hay `npm`), puerto al azar en `127.0.0.1`, sin
usuarios, como `iniciar.bat`. No sustituye al servicio y lo dice al arrancar.

## 9. Errores

Cada script en `bash` con `set -euo pipefail`, mensajes en español para personal
no técnico (qué pasó y qué hacer) y código de salida distinto de 0. Nada de lo
que se imprime lleva contraseñas. Los scripts pueden llevar acentos (UTF-8),
pero **saltos de línea de Unix**: con los de Windows, `bash` falla con un
`$'\r'` incomprensible.

## 10. Pruebas

Automáticas, aquí:

* `hosts_permitidos`: vacío deja pasar todo; con valores, otro `Host` da 400 con
  el envoltorio; `/api/salud` con un `Host` permitido sí responde;
* cabeceras del proxy (con la aplicación configurada como en el servicio):
  `X-Forwarded-Proto: https` desde `127.0.0.1` cuenta como https (la entrada con
  cookie segura funciona y el `Origin` `https://IP` vale); la misma cabecera
  desde otra dirección no;
* `herramientas.respaldo`: la copia se abre y tiene los usuarios, deja 7, base
  inexistente u ocupada con mensaje y sin traza, nombres de archivo ordenables;
* `herramientas.medir_contrasena`: la propuesta de `scrypt_n` con un reloj
  simulado;
* `test_scripts.py`: los `.sh` y las plantillas con saltos de Unix,
  `set -euo pipefail` en cada script, y que las plantillas sólo tengan los
  marcadores que el instalador sustituye;
* la lista de Linux frente a la de Windows (§6);
* `empaquetar.ps1` incluye los `.sh` y `despliegue/` sin cambiarles los saltos
  de línea;
* si esta máquina tiene WSL con Debian, se ejecutan además `bash -n` y
  `shellcheck` sobre los scripts (si no, se dice).

A mano, en la Pi (lista en el README, «Comprobar la instalación»): instalar
desde cero, entrar desde un PC con y sin el certificado, reiniciar la Pi y que
vuelva sola, matar el proceso y que se reinicie, actualizar, actualizar con una
versión rota y que vuelva sola, `--volver`, la copia del día siguiente y
`comprobar.sh --pruebas`. **Nada de esto se puede probar desde aquí**: systemd,
Caddy y el rendimiento real quedan sin verificar hasta hacerlo en la Pi.

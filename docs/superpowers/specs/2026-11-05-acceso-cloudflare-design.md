# Acceso desde fuera con Cloudflare — especificación

Amplía la pieza 2 (`2026-11-04-despliegue-raspberry-design.md`): la aplicación
sigue en la **Raspberry Pi 5 de la oficina** y Cloudflare se pone delante para
entrar desde fuera. Fecha: 5 de noviembre de 2026. Enfoque aprobado: **A, túnel
de Cloudflare con Access delante y la base local**.

Las piezas 1 (usuarios y acceso) y 3 (registro de actividad) están terminadas y
no cambian. La 4 (dos colas de tareas) sigue pendiente.

---

## 1. Para qué

La petición de partida fue «en vez de usarlo en la Pi, subirlo a Cloudflare».
Tras las preguntas, lo que se busca y lo que lo limita es esto.

### Lo que dijo la persona usuaria

* Quiere **entrar desde fuera** de la oficina (casa, otras sedes) y **no mantener
  equipo**. Ni más potencia ni escala.
* Los archivos (padrones con CURP, nombres, folios) **no pueden guardarse fuera
  de la oficina**. Que **pasen** por la red de Cloudflare al subirlos o
  descargarlos, descifrados en tránsito pero sin guardarse, **sí está
  permitido**.
* Tiene un **dominio comprado en Cloudflare**.
* La puerta de Cloudflare será un **código de un solo uso por correo** a una
  lista de correos permitidos.
* Con la Pi apagada no funciona, y lo acepta.

### Lo que se supone

* La aplicación hace lo mismo que hoy: los siete trabajos, el control de
  usuarios activado, el registro de actividad y las reglas de CLAUDE.md.
* Desde la oficina se sigue entrando directo por la red local (Caddy, pieza 2):
  si cae internet, la oficina sigue trabajando.
* Desde fuera entran menos de 50 personas, el tope del plan gratuito.

### Éxito

1. Desde casa, alguien abre `https://cruce.<dominio>`, recibe el código por
   correo, entra con su contraseña de la aplicación y trabaja igual que en la
   oficina.
2. Ningún archivo, Parquet, resultado ni la base se guarda fuera de la Pi:
   Cloudflare no lo almacena ni en su caché.
3. El router de la oficina no abre ningún puerto.
4. Sin código de Access, ninguna petición llega a la aplicación; lo comprueba
   `comprobar.sh`.
5. Si la Pi o el internet de la oficina caen, quien está fuera ve un mensaje en
   español que lo explica, no un error incomprensible.

### Lo que no se cumple del todo

«No mantener equipo»: la máquina sigue en la oficina, porque los datos no pueden
salir de ella. El mantenimiento se reduce (§7), pero no desaparece. Un servicio
24/7 independiente de la oficina exigiría guardar los datos fuera, y la norma no
lo permite.

---

## 2. Alcance

**Entra:**

* túnel de Cloudflare (`cloudflared`) en la Pi hacia la aplicación;
* Access con código por correo y su comprobación también en `cloudflared`;
* la configuración de Cloudflare, explicada en el README;
* los cambios pequeños de la aplicación y de la interfaz (§5);
* el paso nuevo de `instalar.sh`, la unidad de systemd, las comprobaciones de
  `comprobar.sh` y las actualizaciones automáticas;
* las pruebas y la documentación.

**No entra:**

* llevar la aplicación, los archivos o la base a Cloudflare o a Supabase (§3);
* una página propia de «servidor no disponible» servida por un Worker, que se
  puede añadir después;
* cambios en el motor, los trabajos, la base o el registro de actividad;
* la pieza 4.

---

## 3. Alternativas descartadas

### 3.1 Todo en Cloudflare (contenedores, R2, D1)

Descartada por la norma de datos: los Parquet, las subidas y los resultados
vivirían en centros de datos de Cloudflare. Además, la aplicación no cabe en un
Worker: Python en WebAssembly, unos 128 MB de memoria y un solo hilo, frente a
los 550 MB y todos los núcleos que necesita el cruce, y sin disco que dure. Con
sus contenedores habría que rehacer el estado en memoria, las tareas en hilos y
el disco de sesión (se pierde al dormirse el contenedor), y trocear las subidas
por el tope de 100 MB.

### 3.2 Tailscale en vez de Cloudflare

Cifra de extremo a extremo y no necesita dominio, pero cada persona instala una
aplicación, y la persona usuaria pidió Cloudflare. Queda como alternativa si un
día la norma prohibiera también el tránsito.

### 3.3 La base de usuarios y actividad en D1 o Supabase

Se analizó a petición de la persona usuaria. Es la base de las piezas 1 y 3:
usuarios, entradas (cookie) y el registro de actividad encadenado.

| Criterio | SQLite local (hoy) | D1 de Cloudflare | Supabase (Postgres) |
|---|---|---|---|
| **Norma de datos** | Los nombres de personas y de archivos quedan en la oficina | Fuera: el registro guarda nombres de archivo | Fuera: lo mismo |
| **Apuntar en la misma transacción** (regla 12: el cambio y su apunte, juntos o ninguno) | Sí, `BEGIN IMMEDIATE` | No admite `BEGIN`; sólo lotes atómicos que no pueden leer y luego decidir. La cadena de huellas (leer el último hash y escribir el siguiente) habría que rediseñarla | Sí, con transacciones completas |
| **Acceso desde Python** | Directo, biblioteca estándar | Sólo desde un Worker o por su API HTTP, una petición por consulta | Directo, pero con una dependencia nueva (psycopg) |
| **Cada clic** (la entrada se comprueba en cada petición y la interfaz sondea cada 0,5 s) | Menos de 1 ms | Un viaje a internet | Un viaje a internet |
| **Si cae internet** | La oficina sigue | Nadie entra, tampoco dentro | Nadie entra, tampoco dentro |
| **Coste** | 0 | Gratis en uso bajo | El plan gratuito se pausa tras una semana sin uso; Pro, 25 USD/mes |
| **Cambios** | Ninguno | Reescribir `base_datos`, `usuarios`, `entradas` y `actividad` | Igual, más la migración a Postgres |

**Decisión: ni D1 ni Supabase; la base sigue en SQLite en la Pi.** Las dos sacan
de la oficina datos que hoy no salen, atan cada clic a internet y rompen el
«falla cerrado» de la pieza 3. Si hubiera que elegir entre ellas, Supabase encaja
mejor por sus transacciones reales, pero sólo tendría sentido con la alternativa
3.1, ya descartada.

---

## 4. Cómo queda montado

```
PC fuera ──https──▶ Cloudflare: Access (código) ─▶ borde (no guarda) ─┐
                                                                      │ túnel abierto desde la Pi
                                                    Pi: cloudflared ◀─┘
                                                          │ http://127.0.0.1:8000
PC oficina ──https (red local)──▶ Pi: Caddy ───────▶ aplicación (uvicorn)
                                                          │
                                                 datos, Parquet, SQLite (disco de la Pi)
```

* `cloudflared` abre una conexión **de salida** hacia Cloudflare y la mantiene:
  no hay puertos abiertos ni redirecciones en el router.
* El camino del túnel va **directo a la aplicación**, sin Caddy: Cloudflare ya
  pone el HTTPS, y la aplicación limita lo que llega (regla de seguridad 3).
* El camino de la oficina no cambia (pieza 2).

### 4.1 Cloudflare (a mano, desde el panel; el README lo explica paso a paso)

| Qué | Cómo |
|---|---|
| Túnel | Uno con nombre (`cruce-oficina`), gestionado desde el panel. En la Pi sólo vive su token |
| Nombre público | `cruce.<dominio>` → `http://127.0.0.1:8000`. Ningún otro nombre: lo demás, 404 del túnel |
| Access | Aplicación sobre `cruce.<dominio>`; política «correos permitidos»; único método, el código por correo; sesión de 24 h |
| Doble cerrojo | En la regla del nombre público, la comprobación de la firma de Access en `cloudflared` («Enforce Access JWT validation» con el `audTag` de la aplicación de Access): aunque se cambie por error la política o el DNS, el túnel rechaza lo que no haya pasado por la puerta. La aplicación no descarga claves (regla de seguridad 8) |
| Caché | Regla de caché **«Bypass»** para todo `cruce.<dominio>`. Cloudflare guarda por defecto `.xlsx`, `.csv` y `.zip`; así nunca guarda una descarga |
| Lo que se apaga | «Always Online» (guarda copias de las páginas), Rocket Loader y la ofuscación de correos (reescriben la página) |
| Aviso | Notificación «Tunnel health» por correo al administrador |

Coste: 0 USD. El plan gratuito de Zero Trust admite hasta 50 personas, y el
túnel no cuesta nada.

**Lo que Cloudflare ve:**

* quién pasó Access (su correo), cuándo y desde qué IP; el plan gratuito guarda
  esos registros 24 h;
* el tráfico mientras lo reenvía, sin guardarlo.

**Lo que no ve:**

* lo que pasa dentro de la oficina;
* nada guardado: ni los archivos, ni la base, ni el registro de actividad.

---

## 5. Cambios en la aplicación

### 5.1 Lo que ya funciona y sólo se prueba

`cloudflared` llega desde `127.0.0.1`, como Caddy, así que uvicorn
(`--proxy-headers --forwarded-allow-ips 127.0.0.1`) se cree sus cabeceras:

* **`X-Forwarded-Proto: https`**: `request.url.scheme` es `https`, la cookie
  `Secure` viaja y `entrar` no da `CONEXION_NO_SEGURA`.
* **`Origin`**: `comprobar_origen` compara con el esquema y el `Host` de la
  petición, que serán `https://cruce.<dominio>`. Coincide sin cambios.
* **IP en el registro de actividad**: uvicorn toma de `X-Forwarded-For` la
  dirección más a la derecha que no es de confianza. Cloudflare añade la del
  cliente al final, así que una cabecera falsa del cliente queda delante y no
  cuenta. La IP pública distingue «desde fuera» de «desde la oficina» sin un
  campo nuevo.

### 5.2 Ajustes en el entorno (sin código)

* `CRUCE_HOSTS_PERMITIDOS` lleva la IP de la Pi **y** `cruce.<dominio>`. La
  plantilla del entorno gana el marcador `@@DOMINIO@@`.
* `CRUCE_TAMANO_MAXIMO_MB=95`, por debajo de los 100 MB que Cloudflare admite por
  petición en los planes gratuito y Pro, con margen para la cabecera
  multipart. Es el mismo tope en los dos caminos: un solo mensaje. Caddy toma el
  suyo del mismo valor (`@@MAX_SUBIDA_MB@@`, como hoy). Sin el paso del túnel, el
  instalador deja el 100 de siempre.

### 5.3 Cambios de código

1. **`Cache-Control: no-store` en toda respuesta de `/api`**, con un middleware
   en `main.py`: JSON, descargas (`FileResponse`, `StreamingResponse`) y errores.
   Hoy sólo lo llevan los errores y el CSV del registro. Es el segundo cerrojo,
   junto a la regla de caché de §4.1. No se toca lo que no es `/api` (la interfaz
   construida, que sí se puede cachear en el navegador).
2. **`tamano_maximo_mb` en `limites` de `GET /api/acceso/yo`** (`LimitesAcceso`,
   también con el control apagado). La interfaz rechaza antes de enviar un
   archivo mayor, con el mismo texto que el error del servidor, y no copia el
   valor (como ya pasa con la contraseña).
3. **La interfaz entiende lo que responde Cloudflare** (`servicios/api.ts`):

| Lo que llega | Cómo se reconoce | Mensaje |
|---|---|---|
| 413 de Cloudflare | 413 sin el envoltorio de error de la aplicación | «El archivo pasa del máximo de {N} MB.» |
| Pi apagada o sin internet | 502, 503, 504 o 520-530 sin el envoltorio | «El servidor de la oficina no responde. Puede estar apagado o sin internet.» Cuenta como «no se llegó al servidor» en `useSondeo` (aviso al tercer fallo seguido) |
| Sesión de Access caducada | Las peticiones a `/api` se hacen con `redirect: "manual"`; una respuesta `opaqueredirect` es Access que redirige a su página | «Su acceso por internet caducó. Recargue la página para pedir un código nuevo; su trabajo se conserva.» No se borra el estado (`sessionStorage`) |

Un 503 **con** envoltorio (`SERVIDOR_OCUPADO`, `SIN_ADMINISTRADOR`) sigue
mostrando su mensaje, como hoy. `redirect: "manual"` no afecta a la aplicación:
ninguna ruta de `/api` responde con una redirección (el plan lo comprueba); en
la oficina, sin Access, nunca llega una.

### 5.4 Tiempo de respuesta

Cloudflare corta con un 524 la petición cuya respuesta no empieza en 100 s; Caddy
espera hoy 15 minutos (`response_header_timeout 15m`). Los trabajos largos ya
van en segundo plano con sondeo. El plan repasa las rutas que generan un archivo
dentro de la propia petición y mide su peor caso con `benchmark.py`: la del
cruce, con 1 millón de filas (el tope de Excel), debe empezar a responder en
menos de 100 s. La que no lo cumpla pasa a segundo plano con la tarea de
siempre (`servicios/tareas.py`, `useSondeo`). Si todas lo cumplen, no cambia
nada y la medición queda en las cifras de referencia.

---

## 6. Instalación en la Pi

### 6.1 De dónde sale `cloudflared`

Del **repositorio apt oficial de Cloudflare** (`pkg.cloudflare.com`), con su
clave en `/usr/share/keyrings` y el repositorio limitado a esa clave
(`signed-by`), actualizado por `unattended-upgrades`.

Decisión de seguridad, presentada con su alternativa (un `.deb` de versión fija,
como la lista bloqueada): se prefiere el repositorio porque `cloudflared` es la
pieza expuesta a internet, Cloudflare deja de admitir versiones de más de un año,
y el objetivo es no mantener equipo. Coste aceptado: una versión nueva sin
probar puede romper el túnel. Si pasa, la oficina sigue por la red local y
`comprobar.sh` lo detecta.

### 6.2 Paso nuevo de `instalar.sh`: «Acceso desde fuera (opcional)»

* Pregunta si se quiere. Sin él, la Pi queda como en la pieza 2.
* Pide el dominio (validado: nombre DNS, sin esquema ni barra) y el token del
  túnel **sin eco** (`read -s`), nunca como argumento.
* Guarda el token en `/etc/cruce_fuzzy/tunel.token` (root, 600). Si ya existe,
  no lo pisa salvo que se pida (repetible, como el resto del instalador).
* Añade el repositorio y su clave, e instala `cloudflared`.
* Añade el dominio a `CRUCE_HOSTS_PERMITIDOS` y pone `CRUCE_TAMANO_MAXIMO_MB=95`
  **sólo** si el entorno es nuevo o la persona lo confirma: el instalador nunca
  reescribe un entorno existente sin preguntar (pieza 2).
* Instala la unidad `despliegue/cruce-fuzzy-tunel.service` y la arranca.
* Instala y configura `unattended-upgrades` (§7).
* Al final dice qué falta hacer en el panel de Cloudflare, con remisión al
  README.

El `audTag` no se pide en la Pi: la comprobación de la firma de Access se
configura en el panel (§4.1), porque el túnel se gestiona desde allí.

### 6.3 La unidad `cruce-fuzzy-tunel.service`

* `LoadCredential=tunel:/etc/cruce_fuzzy/tunel.token`: systemd lo lee como root
  y se lo da al servicio en `$CREDENTIALS_DIRECTORY`, sin que el usuario del
  servicio pueda leer el archivo original.
* `ExecStart=/usr/bin/cloudflared --no-autoupdate --loglevel warn tunnel run --token-file ${CREDENTIALS_DIRECTORY}/tunel`
  * `--no-autoupdate`: las actualizaciones vienen de apt, no del propio binario.
  * `--loglevel warn`: el registro del servidor no guarda direcciones, que
    llevan el identificador de sesión (regla de seguridad 4).
* Usuario propio sin privilegios (`DynamicUser=yes`), `NoNewPrivileges=yes`,
  `ProtectSystem=strict`, `ProtectHome=yes`, `PrivateTmp=yes`.
* `After=network-online.target`, `Wants=network-online.target`,
  `Restart=on-failure`, `RestartSec=5`.
* No depende de `cruce-fuzzy.service`: si la aplicación está parada, el túnel
  sigue y Cloudflare da 502. La interfaz lo explica (§5.3).

### 6.4 `actualizar.sh` y el `.zip`

* `actualizar.sh` reinstala la unidad del túnel como las demás y la reinicia sólo
  si cambió. Nunca toca el token ni el entorno.
* `empaquetar.ps1` no lleva tokens: no hay ninguno en el repositorio, y una
  prueba vigila que no entre un `*.token`.

### 6.5 `comprobar.sh`

Si el túnel está configurado (existe el token), tres comprobaciones más:

1. `cruce-fuzzy-tunel.service` activo.
2. Desde la Pi, `curl` a `https://cruce.<dominio>/api/salud` **sin** código de
   Access: debe ser una redirección (302/303) a `*.cloudflareaccess.com`. Un 200
   es un **fallo grave** (la puerta no está delante); otro código o sin
   respuesta, fallo del túnel o de Cloudflare.
3. La hora sincronizada (`timedatectl show -p NTPSynchronized`): con un reloj
   desfasado, la firma de Access se rechazaría.

---

## 7. Menos mantenimiento

* `unattended-upgrades` con las actualizaciones de seguridad de Debian y el
  repositorio de Cloudflare. Reinicio automático a las 04:00 sólo si hace falta
  (`Automatic-Reboot "true"`, `Automatic-Reboot-Time "04:00"`). Coste aceptado:
  quien trabaje a esa hora pierde su sesión de trabajo, que dura 30 minutos de
  todos modos. La base, el registro y las copias no se pierden.
* La Pi 5 arranca sola al volver la luz, y las unidades arrancan con ella.
* En el README, como recomendación de equipo, sin código: arrancar desde SSD,
  un SAI pequeño, y copiar de vez en cuando las copias diarias de la base a un
  disco USB que se queda en la oficina.

---

## 8. Errores

| Situación | Lo que pasa |
|---|---|
| Pi apagada | Fuera: mensaje «el servidor de la oficina no responde». Dentro: no hay aplicación |
| Internet de la oficina caído | Fuera: el mismo mensaje. Dentro: todo funciona |
| Aplicación parada con el túnel vivo | 502 de Cloudflare, el mismo mensaje |
| Correo no permitido en Access | Cloudflare no envía código; nada llega a la Pi |
| Sesión de Access caducada | Mensaje para recargar; el trabajo se conserva |
| Archivo de más de 95 MB | Se rechaza antes de enviarlo; si llegara, 413 con su mensaje |
| Token del túnel inválido o revocado | El servicio falla al conectar; `comprobar.sh` lo dice; se cambia el token con `instalar.sh` |
| La puerta no está delante (configuración rota) | `comprobar.sh` lo marca como fallo grave; el doble cerrojo de `cloudflared` sigue rechazando |

---

## 9. Pruebas

Cada cambio con la prueba que falla antes (regla del proyecto).

### 9.1 Backend (pytest)

* `test_despliegue.py`: una petición como la del túnel (desde 127.0.0.1, `Host`
  del dominio, `X-Forwarded-Proto: https`, `X-Forwarded-For: <falsa>, <real>`):
  * se entra y la cookie lleva `Secure`;
  * «salir» con `Origin: https://cruce.<dominio>` da 204, y con uno ajeno, 403;
  * `ENTRADA` guarda la IP real;
  * la misma cabecera desde otra IP no cuenta.
* `no-store` en **toda** respuesta de `/api`: se recorren las rutas como en
  `test_api_acceso.py`, más las descargas de cada trabajo, el CSV del registro y
  los errores. Lo que no es `/api` no lo lleva.
* `limites` de `yo` con `tamano_maximo_mb`, con el control encendido y apagado.

### 9.2 Scripts (`test_scripts.py`)

* La unidad del túnel: `LoadCredential` con `--token-file` desde
  `$CREDENTIALS_DIRECTORY`, `--no-autoupdate`, `--loglevel warn`, `DynamicUser`,
  `ProtectSystem=strict`, `NoNewPrivileges`; saltos de Unix y sin BOM.
* `instalar.sh`: el token con `read -s` y nunca como argumento; no pisa token ni
  entorno; `@@DOMINIO@@` se sustituye; el repositorio con `signed-by`.
* `comprobar.sh`: un 200 sin código es fallo grave; exige la redirección a
  `cloudflareaccess.com`.
* `actualizar.sh` no menciona el token.
* El `.zip` no lleva `*.token`.

### 9.3 Interfaz

`npm run verificar`, y en el navegador con un servidor de prueba en un puerto
81xx que imita a Cloudflare: un 413 en HTML, un 530 en HTML y una redirección a
otro dominio. Se comprueban los tres mensajes y que el trabajo sigue al
recargar.

### 9.4 Medición

`benchmark.py` mide lo que tarda en empezar a responder la descarga del cruce de
1 millón de filas (§5.4). La cifra va a las de referencia de CLAUDE.md.

### 9.5 Prueba real con Cloudflare (opcional, recomendada)

La persona usuaria crea un túnel de prueba en `prueba-cruce.<dominio>` con
Access y lanza `cloudflared` en el PC de desarrollo contra un servidor de prueba
en un puerto 81xx. El token lo pone ella: no se manejan credenciales de su
cuenta. Se comprueba:

* la redirección a Access y el código;
* el 413 de un archivo de 96 MB;
* la descarga con `cf-cache-status` `BYPASS` o `DYNAMIC`, nunca `HIT`;
* la IP real en el registro;
* el mensaje con el túnel parado.

Al terminar, se borran el túnel y el subdominio de prueba.

### 9.6 Lo que queda sin probar hasta la Pi

* El servicio del túnel con systemd.
* El reinicio de `unattended-upgrades`.
* El arranque tras un corte de luz.
* El correo de «Tunnel health».

Va en el README, en «Qué se ha probado y qué no».

---

## 10. Documentación

* **README:** sección nueva «Acceso desde fuera (Cloudflare)», con los pasos del
  panel de §4.1 (qué marcar en cada pantalla), qué ve Cloudflare y qué no, los
  mensajes de §8 y la tabla de §9.6. En «Configuración», el tope de 95 MB.
* **CLAUDE.md:** la unidad y el paso nuevo en la estructura de despliegue, y en
  «Decisiones ya tomadas»:
  * no a la nube por la norma de datos;
  * no a D1 ni a Supabase, con el motivo;
  * el túnel directo a la aplicación, sin Caddy;
  * el doble cerrojo de Access;
  * la caché anulada y `no-store`;
  * los 95 MB;
  * `cloudflared` desde el repositorio oficial;
  * `--loglevel warn`.

  Las tablas de pruebas, al día en los dos sitios.

## 11. Cambios durante la implementación

Detalles que se decidieron al implementar (y al probar la instalación en una «Pi
simulada», un contenedor Debian) y que esta spec no recogía. Mandan sobre lo de
arriba donde lo contradigan.

* **El túnel se comparte entre proyectos.** Una Raspberry lleva un solo conector
  de Cloudflare: si otro proyecto de la Pi ya tiene el suyo, CRUCE_FUZZY no pone
  otro, sino que su nombre de fuera es una dirección más en ese túnel (README,
  «Una Pi con varios proyectos»). `conector_ajeno` (`despliegue/comun.sh`) busca en
  las tres carpetas de systemd una unidad que no sea `cruce-fuzzy-tunel.service`
  y cuya `ExecStart=` lance `cloudflared tunnel` o lleve `--token` (también en
  Docker), y **sólo cuenta las activadas o en marcha**: un `cloudflared.service`
  sobrante y desactivado no es un túnel, y contarlo dejaría la Pi sin ninguno. Con
  uno ajeno no se pide token ni se instalan `cloudflared`, la unidad ni los
  búferes; si ya hay una lista de apt del repositorio, no se escribe otra (dos
  con distinta clave rompen `apt-get update`, y se dice así). El instalador dice
  cuál encontró y si está en marcha; `comprobar.sh` mira esa unidad y la
  redirección de nuestra dirección a Access, y con un nombre de fuera guardado
  sin ningún túnel da `[MAL]`. Si el conector ajeno no lleva `--loglevel warn`,
  escribe la dirección de cada petición (que lleva el identificador de sesión,
  regla 4): se avisa al instalar y se marca al comprobar. Vale la última
  `ExecStart=` no vacía (con los añadidos de `systemctl edit`); si lleva
  `--loglevel`, decide ella (en `cloudflared` la orden manda sobre el entorno); si
  no, la última línea con `TUNNEL_LOGLEVEL=`. Las comentadas no cuentan. Con el
  ajeno en marcha y el propio de una instalación anterior todavía activado o en
  marcha, el instalador avisa de que el propio sobra y cómo quitarlo, unidad
  incluida (`rm` y `daemon-reload`).
* **`/ready` en `127.0.0.1:20250`.** La unidad lleva `--metrics
  127.0.0.1:20250`: sólo en el propio equipo, y fuera de los puertos que
  `cloudflared` toma de serie (20241-20245), que podría tener otro conector.
  `tunel_conectado` espera al 200 de `/ready` (lo da sólo con alguna conexión a
  Cloudflare): el instalador dice «conectado» sólo entonces y, si no, avisa sin fallar;
  `comprobar.sh` da `[MAL]` si está en marcha pero sin conexión, y `actualizar.sh`
  avisa tras reiniciarlo sin volver atrás. Antes se comprueba que quien escucha
  en ese puerto es el proceso de nuestra unidad (`metricas_nuestras`: el
  `MainPID` en la salida de `ss`); por eso el paso 2 instala `iproute2`, y sin
  `ss` hay un mensaje propio. Una unidad de una versión anterior, sin
  `--metrics`, no se espera: se dice que se actualice.
* **Búferes de red.** `cloudflared` usa QUIC y pide unos 7 MB de búfer; con los de
  serie avisa en cada arranque y va algo más lento. Con el túnel propio, el
  instalador pone `net.core.rmem_max` y `wmem_max` en
  `/etc/sysctl.d/60-cruce-fuzzy-tunel.conf` y los aplica; si `sysctl` falla (en un
  contenedor no existen), avisa y sigue. `actualizar.sh` no lo toca, y quitar el
  túnel lo deja.
* **`quitar-host` al cambiar de dominio.** `herramientas.entorno` tiene, además de
  `anadir-host`, `quitar-host`: al repetir `instalar.sh` con otro nombre de fuera,
  el anterior sale de `CRUCE_HOSTS_PERMITIDOS` antes de guardar el nuevo (nunca la
  IP ni `localhost`; una lista rota no se toca). Corrige el coste que §6.2
  aceptaba («el anterior se queda en la lista»).
* **Las cinco descargas generadas, en segundo plano.** El `.xlsx` del cruce con
  1 048 575 filas y 23 columnas tarda 85,5 s, demasiado cerca del corte de 100 s
  (§5.4). La salida del cruce, la de duplicados, la de unir, el informe de comparar
  y la descarga de consolidar se ponen en cola (`rutas/generacion.py`,
  `lanzar_generacion`): la `POST` responde 202 con `id_tarea` y se siguen con
  `…/{id_generacion}/progreso` y `/resultado`, que da la respuesta de antes. La
  huella de los archivos se toma al lanzar, al empezar y al terminar: si cambiaron,
  `RESULTADO_CADUCADO` sin dejar archivo. Separar comprueba la huella del base de
  la misma forma.
* **`EntregaUnaVez` y el barrido de generados.** El archivo de una descarga se
  borra al entregarlo en un `finally` (`rutas/salida.py`), también si el envío
  falla a mitad o el servidor se para mientras entrega. El que nadie pide (se
  recargó la página, «Dejar de esperar») lo borra el barrido pasados
  `minutos_conservar_generado` (10) o la siguiente generación del mismo trabajo si
  nadie la recogió en un minuto; nunca uno que se está entregando. El barrido
  olvida además las generaciones ya sin archivo y las canceladas en cola, para que
  la sesión no las acumule. Mientras un paso prepara una descarga, «Terminar y
  borrar» de la cabecera está desactivado.

# Despliegue en la Raspberry Pi 5 — plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Que la aplicación se instale con una orden en una Raspberry Pi 5 (Raspberry Pi OS Trixie, 64 bits) y sirva por HTTPS, detrás de Caddy, con el control de usuarios activado, arranque solo, se actualice con vuelta atrás automática y copie a diario la base de usuarios.

**Architecture:** Caddy (`tls internal`, IP fija) delante de uvicorn en `127.0.0.1:8000` como servicio de systemd con el usuario `cruce`. La aplicación gana sólo un ajuste (`hosts_permitidos`) y dos comandos de consola (`herramientas.respaldo`, `herramientas.medir_contrasena`); todo lo demás son scripts de bash y plantillas en `despliegue/`, más una lista bloqueada para Linux ARM.

**Tech Stack:** Python 3.13 / FastAPI / uvicorn (`--proxy-headers`), SQLite (`sqlite3.Connection.backup`), bash, systemd, Caddy 2 (paquete de Debian), pytest.

**Spec:** `docs/superpowers/specs/2026-11-04-despliegue-raspberry-design.md` (y la de la pieza 1, `2026-11-03-usuarios-y-acceso-design.md`, para el control de acceso).

## Global Constraints

- Todo en español: código, nombres, comentarios, mensajes, documentación (CLAUDE.md, «Idioma»). Mensajes para personal no técnico: qué pasó y qué hacer.
- Sin git en el proyecto: cada tarea termina con la instantánea en `scratchpad/sdd2/fotos/` y su línea en el ledger, no con un commit.
- **Antes de empezar la tarea 1:** el arreglo de los detalles menores de la pieza 1 (otro agente) debe haber terminado; toca `main.py`, `config.py`, `rutas/`, README y CLAUDE.md.
- Nunca escribir ni borrar en `backend/datos` ni en `%TEMP%\cruce_fuzzy`; las pruebas usan `tmp_path` y las fixtures de `tests/conftest.py`.
- Servidores propios sólo en puertos 81xx; no tocar los que no se arrancaron.
- Registros: metadatos, nunca valores de celda, nombres de columna ni nombres de usuario.
- Sin dependencias nuevas de ejecución. Herramientas de desarrollo nuevas tampoco (shellcheck sólo si ya está en WSL).
- Rutas en la Pi (spec §3): código `/opt/cruce_fuzzy` (con `venv`), anterior `/opt/cruce_fuzzy.anterior`, datos `/var/lib/cruce_fuzzy/{datos,temporal,respaldos,publico}`, ajustes `/etc/cruce_fuzzy/entorno` (640, root:cruce), usuario de sistema `cruce`.
- uvicorn: `--host 127.0.0.1 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips 127.0.0.1`.
- Scripts `.sh` y plantillas de `despliegue/`: UTF-8, **saltos de Unix**, `set -euo pipefail`, se lanzan con `sudo bash …` (el `.zip` no conserva el permiso de ejecución).
- Copias de la base: se guardan **7**; nombre `usuarios-AAAAMMDD-HHMM.sqlite3`.
- scrypt: objetivo **< 0,25 s** por comprobación (mediana de 20); nunca se cambia solo, se propone.
- Controles al terminar cada tarea: desde `backend/`, `.venv\Scripts\python.exe -m pytest -q`, `-m ruff check .`, `-m ruff format --check .`, `-m mypy .`; si se toca el frontend, `npm run verificar` y `npm run build`.

## Review Focus

1. Un PC que llega por `http://IP/` a una ruta que no es el certificado: debe recibir una redirección a https, nunca la aplicación por HTTP (tarea 5: prueba de la plantilla de Caddy).
2. `X-Forwarded-Proto: https` enviado por un equipo de la red (no por Caddy): no debe contar como https ni saltarse la cookie segura (tarea 1).
3. Volver a ejecutar `instalar.sh` sobre una instalación hecha: no debe sobrescribir `/etc/cruce_fuzzy/entorno`, ni crear otro administrador, ni tocar datos (tarea 5: prueba de que el script comprueba antes de escribir el entorno y antes de llamar a `crear-administrador`).
4. Una actualización que no arranca: debe volver sola a la anterior y decirlo, también si el fallo es de dependencias (`pip check`) y no del arranque (tarea 6).
5. La copia diaria con la base ocupada por el servidor: debe salir coherente (API de copia, no copiar el archivo) y, si falla, no dejar un archivo a medias que cuente entre las 7 (tarea 2).

---

### Task 1: `hosts_permitidos` y cabeceras del proxy

**Files:**
- Modify: `backend/config.py` (ajuste nuevo junto a `origenes_cors`)
- Modify: `backend/main.py` (middleware nuevo, mismo estilo ASGI que `OcultarDocumentacion`)
- Create: `backend/tests/test_despliegue.py`

**Interfaces:**
- Produces: `ajustes.hosts_permitidos: tuple[str, ...] = ()` (variable `CRUCE_HOSTS_PERMITIDOS`, lista JSON como `origenes_cors`); clase `ComprobarHost` en `main.py`. La tarea 5 escribe `CRUCE_HOSTS_PERMITIDOS=["IP","127.0.0.1","localhost"]` en el entorno.

- [ ] **Step 1: Pruebas que fallan** en `tests/test_despliegue.py`:
  - `test_sin_hosts_permitidos_deja_pasar_cualquiera`: con `()`, `GET /api/salud` con `Host: otro.ejemplo` → 200.
  - `test_host_no_permitido_da_400_con_envoltorio`: con `("192.168.1.50","127.0.0.1","localhost")`, `Host: malo.ejemplo` → 400, `respuesta.json()["error"]["codigo"] == "HOST_NO_PERMITIDO"`, mensaje en español, cabecera `cache-control: no-store`.
  - `test_host_permitido_con_puerto_pasa`: `Host: 192.168.1.50:443` → 200 (se compara sin el puerto; también sin mayúsculas).
  - `test_https_del_proxy_cuenta_desde_127`: envolver `app` en `uvicorn.middleware.proxy_headers.ProxyHeadersMiddleware(app, trusted_hosts="127.0.0.1")`, `TestClient(..., base_url="http://192.168.1.50", client=("127.0.0.1", 50000))`, control activado con `cookie_segura=True` (fixtures de `conftest.py`), `X-Forwarded-Proto: https`: entrar → 200 con la cookie, y un `POST` posterior con `Origin: https://192.168.1.50` no da 403.
  - `test_https_del_proxy_no_cuenta_desde_otra_ip`: lo mismo con `client=("192.168.1.77", 50000)`: entrar se rechaza con el error de «entre por https» de la pieza 1.
- [ ] **Step 2:** `.venv\Scripts\python.exe -m pytest tests/test_despliegue.py -v` → FAIL (`hosts_permitidos` no existe / 200 en vez de 400).
- [ ] **Step 3:** `hosts_permitidos` en `config.py` con su comentario (DNS rebinding; vacío = como hoy) y `ComprobarHost` en `main.py`, añadido **el último** (el más externo): compara `Host` sin puerto y en minúsculas; responde con `respuesta_error(400, _error("HOST_NO_PERMITIDO", "Esta dirección no es la del servidor. Entre con la dirección que le dio quien lo instaló."))`. Si `errores.py` tiene catálogo de códigos, añadir ahí el código.
- [ ] **Step 4:** el mismo pytest → PASS; luego la suite completa y los controles.
- [ ] **Step 5:** instantánea y ledger.

### Task 2: copia diaria de la base (`herramientas.respaldo`)

**Files:**
- Create: `backend/herramientas/respaldo.py`
- Modify: `backend/config.py` (`copias_base_usuarios: int = 7`)
- Create: `backend/tests/test_herramienta_respaldo.py`

**Interfaces:**
- Consumes: `servicios.acceso.NOMBRE_BASE`, `servicios.base_datos.abrir_base`, `ajustes.directorio_datos`.
- Produces: `copiar_base(ruta_base: Path, carpeta: Path, ahora: datetime) -> Path`; `main(argv: list[str]) -> int` con `python -m herramientas.respaldo [--carpeta RUTA]` (por defecto `directorio_datos.parent / "respaldos"`). Lo usan el temporizador (tarea 5) y `actualizar.sh` (tarea 6).

- [ ] **Step 1: Pruebas que fallan:**
  - `test_la_copia_se_abre_y_tiene_los_usuarios` (crear un administrador con `herramientas.usuarios.crear_administrador`, copiar, abrir la copia con `AlmacenUsuarios` y `obtener("admin")` no es `None`).
  - `test_nombre_con_fecha_y_hora` (`ahora=datetime(2026,11,4,3,15)` → `usuarios-20261104-0315.sqlite3`).
  - `test_deja_las_siete_mas_recientes` (9 copias con fechas distintas → quedan las 7 últimas; un archivo ajeno de la carpeta no se borra).
  - `test_copia_con_el_servidor_escribiendo` (otra conexión con una transacción de escritura abierta y confirmada a medias no impide una copia coherente: `PRAGMA integrity_check` == `ok`).
  - `test_fallo_no_deja_archivo_a_medias` (forzar error en la copia con monkeypatch: no queda `usuarios-*.sqlite3` nuevo; se escribe en `*.parcial` y se renombra al final).
  - `test_base_inexistente_mensaje_sin_traza` y `test_base_ocupada_mensaje_sin_traza` (vía `main`, código 1, `"Traceback" not in err`, mensaje en español), como en `test_herramienta_usuarios.py`.
- [ ] **Step 2:** pytest del archivo → FAIL (módulo no existe).
- [ ] **Step 3:** implementar con `conexion.backup(destino)`; la carpeta se crea con permisos 700 si no existe; la poda ordena por nombre y sólo mira `usuarios-????????-????.sqlite3`. Imprime una línea con el nombre de la copia (sin usuarios).
- [ ] **Step 4:** pytest → PASS; suite y controles.
- [ ] **Step 5:** instantánea y ledger.

### Task 3: medir scrypt (`herramientas.medir_contrasena`)

**Files:**
- Create: `backend/herramientas/medir_contrasena.py`
- Create: `backend/tests/test_herramienta_medir.py`

**Interfaces:**
- Consumes: `servicios.usuarios._calcular_scrypt(contrasena, sal, n, r, p) -> bytes` (hacerla pública como `calcular_scrypt` si mypy/ruff se quejan de importar un nombre privado; actualizar sus usos).
- Produces: `medir(n: int, r: int, p: int, veces: int = 20, reloj: Callable[[], float] = time.perf_counter) -> float` (mediana en segundos); `proponer_n(r: int, p: int, objetivo: float = 0.25, medir_fn=medir) -> int | None` (mayor potencia de 2 entre `2**12` y el `scrypt_n` actual que cumple; `None` si ninguna); `main(argv) -> int`. Lo llama `comprobar.sh --pruebas` (tarea 6).

- [ ] **Step 1: Pruebas que fallan:** `test_medir_da_la_mediana` (reloj simulado con duraciones 0.1, 0.3, 0.2 → 0.2 con `veces=3`); `test_cumple_no_propone_cambio` (salida dice «cumple» y código 0); `test_lento_propone_un_n_menor` (`medir_fn` simulada: 0.4 s con `2**14`, 0.2 con `2**13` → propone `2**13` y la salida dice `CRUCE_SCRYPT_N=8192`); `test_ninguno_cumple` (→ mensaje y código 1).
- [ ] **Step 2:** pytest → FAIL.
- [ ] **Step 3:** implementar. La salida explica que cambiarlo no deja a nadie fuera (el hash guarda sus parámetros y se rehace al entrar) y dónde se cambia (`/etc/cruce_fuzzy/entorno`, luego `sudo systemctl restart cruce-fuzzy`).
- [ ] **Step 4:** pytest → PASS; suite y controles.
- [ ] **Step 5:** instantánea y ledger.

### Task 4: lista bloqueada para Linux ARM

**Files:**
- Create: `backend/requirements-bloqueado-linux.txt`
- Create: `backend/tests/test_dependencias.py`
- Modify: `CLAUDE.md` («Dependencias»: cuatro listas, y el paso nuevo al añadir o subir una)

**Interfaces:**
- Produces: `backend/requirements-bloqueado-linux.txt`, que instalan las tareas 5 y 6 con `pip install --no-deps -r` + `pip check`.

- [ ] **Step 1: Prueba que falla** `test_dependencias.py`:
  - `test_linux_mismas_versiones_que_windows`: lee las dos listas (nombres normalizados con PEP 503), todo lo común tiene la misma versión.
  - `test_linux_solo_difiere_en_lo_de_plataforma`: `windows - linux == {"colorama"}` y `linux - windows == {"uvloop"}` (si al resolver salen otras, se añaden aquí con un comentario de por qué).
  - `test_linux_sin_marca_de_orden_y_con_saltos_de_unix`.
- [ ] **Step 2:** pytest → FAIL (no existe el archivo).
- [ ] **Step 3:** crear la lista: misma cabecera explicativa adaptada, las versiones de la de Windows, sin `colorama`, con `uvloop==<la última compatible con uvicorn 0.52.4 que tenga rueda cp313 manylinux aarch64>`. Comprobar las ruedas desde aquí, en una carpeta del scratchpad:
  `.venv\Scripts\python.exe -m pip download --only-binary=:all: --no-deps --platform manylinux_2_28_aarch64 --platform manylinux_2_17_aarch64 --platform manylinux2014_aarch64 --python-version 3.13 --implementation cp -r requirements-bloqueado-linux.txt -d <scratchpad>\ruedas_arm`
  Expected: todas descargadas, ningún `.tar.gz`. Las puramente Python (`py3-none-any`) cuentan. Borrar la carpeta al acabar.
- [ ] **Step 4:** si Docker Desktop está en marcha, comprobación real en ARM (emulado): `docker run --rm --platform linux/arm64 -v <proyecto>\backend:/app:ro python:3.13-slim-trixie sh -c "cp -r /app /tmp/b && cd /tmp/b && python -m venv /tmp/v && /tmp/v/bin/pip install -q --no-deps -r requirements-bloqueado-linux.txt && /tmp/v/bin/pip check && /tmp/v/bin/pip install -q pytest && /tmp/v/bin/python -m pytest -q -x"`, copiando sin `.venv` ni `datos`. Expected: `pip check` sin problemas y la suite pasa. **Antes, preguntar a la persona usuaria** (baja una imagen de unos 50 MB y paquetes de PyPI). Si no hay Docker o dice que no, ledger: «sin verificar en ARM».
- [ ] **Step 5:** pytest → PASS; CLAUDE.md actualizado; instantánea y ledger.

### Task 5: plantillas e `instalar.sh`

**Files:**
- Create: `despliegue/cruce-fuzzy.service`, `despliegue/cruce-fuzzy-respaldo.service`, `despliegue/cruce-fuzzy-respaldo.timer`, `despliegue/Caddyfile.plantilla`, `despliegue/entorno.plantilla`, `despliegue/comun.sh`
- Create: `instalar.sh` (raíz)
- Modify: `backend/tests/test_scripts.py`

**Interfaces:**
- Consumes: tareas 1-4 (`CRUCE_HOSTS_PERMITIDOS`, `herramientas.respaldo`, la lista de Linux).
- Produces, en `despliegue/comun.sh` (funciones de bash que reutiliza la tarea 6): `fallar MENSAJE` (stderr, sale 1), `comprobar_sistema` (root, `aarch64`, Debian ≥ 13 por `/etc/os-release`, `python3` ≥ 3.13, `frontend/dist/index.html`, 2 GB libres en `/var/lib`; reloj con `timedatectl show -p NTPSynchronized` → aviso, no aborta), `instalar_entorno_python DESTINO` (venv + `pip install --no-deps -r …linux.txt` + `pip check`), `esperar_salud IP SEGUNDOS` (`curl --cacert` con la raíz de Caddy a `https://IP/api/salud`), `huella_certificado` (`openssl x509 -noout -fingerprint -sha256`).
- Marcadores de las plantillas: `Caddyfile.plantilla` sólo `@@IP@@` y `@@MAX_SUBIDA_MB@@`; `entorno.plantilla` sólo `@@IP@@`.

- [ ] **Step 1: Pruebas que fallan** en `test_scripts.py` (manteniendo las de `.bat`):
  - `test_sh_y_plantillas_con_saltos_de_unix` (todo `*.sh` de la raíz y todo `despliegue/*`: sin `\r`, sin BOM).
  - `test_sh_con_modo_estricto` (cada `.sh` contiene `set -euo pipefail` en sus 5 primeras líneas de código).
  - `test_plantillas_solo_con_sus_marcadores` (los `@@…@@` de cada plantilla son exactamente los de arriba).
  - `test_caddy_redirige_todo_lo_que_no_es_el_certificado` (el bloque `http://@@IP@@` sólo sirve `/certificado-oficina.crt` y lo demás es `redir https://`; el bloque https usa `tls internal` y `reverse_proxy 127.0.0.1:8000`; global `skip_install_trust`; sin directiva `log`).
  - `test_servicio_como_dice_la_spec` (`User=cruce`, `EnvironmentFile=/etc/cruce_fuzzy/entorno`, `--host 127.0.0.1`, `--workers 1`, `--proxy-headers`, `--forwarded-allow-ips 127.0.0.1`, `Restart=on-failure`, `ProtectSystem=strict`, `ReadWritePaths=/var/lib/cruce_fuzzy`, `PrivateTmp=yes`, `NoNewPrivileges=yes`, `MemoryMax=6G`).
  - `test_temporizador_diario_y_persistente` (`OnCalendar=daily`, `Persistent=true`).
  - `test_entorno_activa_el_control` (`CRUCE_AUTENTICACION_ACTIVADA=true`, `CRUCE_COOKIE_SEGURA=true`, datos y temporal en `/var/lib/cruce_fuzzy`, `CRUCE_HOSTS_PERMITIDOS` con `@@IP@@`, `127.0.0.1`, `localhost`).
  - `test_instalar_no_pisa_lo_existente` (Review Focus 3: el texto de `instalar.sh` escribe el entorno sólo bajo `if [ ! -f /etc/cruce_fuzzy/entorno ]` y llama a `crear-administrador` sólo tras comprobar que no hay administrador — p. ej. con `python -c` que use `AlmacenUsuarios.hay_administrador`).
- [ ] **Step 2:** pytest de `test_scripts.py` → FAIL.
- [ ] **Step 3:** escribir plantillas, `comun.sh` e `instalar.sh` con los 9 pasos de la spec §4 (mensajes en español, cada fallo con qué hacer; la IP propuesta con `hostname -I`, validada como IPv4; `@@MAX_SUBIDA_MB@@` = `tamano_maximo_mb` + 10, leído con `python -c "from config import ajustes; …"`; la raíz de Caddy copiada a `publico/certificado-oficina.crt` tras el primer arranque, esperando a que exista). Si en WSL hay `bash`: `wsl bash -n instalar.sh despliegue/comun.sh`, y `shellcheck` si ya está instalado.
- [ ] **Step 4:** pytest → PASS; suite y controles; `bash -n` sin errores.
- [ ] **Step 5:** instantánea y ledger.

### Task 6: `actualizar.sh`, `comprobar.sh` e `iniciar.sh`

**Files:**
- Create: `actualizar.sh`, `comprobar.sh`, `iniciar.sh` (raíz)
- Modify: `backend/tests/test_scripts.py`

**Interfaces:**
- Consumes: `despliegue/comun.sh` (tarea 5), `herramientas.respaldo` (tarea 2), `herramientas.medir_contrasena` (tarea 3), `tests/benchmark.py`.

- [ ] **Step 1: Pruebas que fallan** (por el texto de los scripts, como en la tarea 5):
  - `test_actualizar_copia_la_base_antes` (llama a `herramientas.respaldo` antes de parar el servicio).
  - `test_actualizar_vuelve_sola_si_falla` (Review Focus 4: tanto un fallo de `instalar_entorno_python`/`pip check` como de `esperar_salud` llevan a la misma función de vuelta atrás, que restaura `/opt/cruce_fuzzy.anterior` y arranca).
  - `test_actualizar_no_toca_datos_ni_ajustes` (no aparece `rm` ni escritura sobre `/var/lib/cruce_fuzzy` ni `/etc/cruce_fuzzy`).
  - `test_actualizar_tiene_volver` (acepta `--volver`).
  - `test_comprobar_pruebas_en_venv_aparte` (`--pruebas` usa `/opt/cruce_fuzzy-pruebas`, lo borra con `trap` al salir, y fija `CRUCE_DIRECTORIO_DATOS` y `CRUCE_DIRECTORIO_TEMPORAL` a una carpeta de `mktemp -d`).
  - `test_iniciar_sh_en_127_y_sin_usuarios` (`--host 127.0.0.1`, no fija `CRUCE_AUTENTICACION_ACTIVADA`, usa la lista de Linux).
- [ ] **Step 2:** pytest → FAIL.
- [ ] **Step 3:** escribir los tres según la spec §5, §7 y §8. `actualizar.sh` reutiliza el `venv` sólo si `cmp` dice que la lista de Linux no cambió. `iniciar.sh`: puerto al azar entre 20000 y 65000 comprobado libre (como `iniciar.bat`, véase CLAUDE.md sobre por qué no el puerto 0), y dice que no sustituye al servicio. `wsl bash -n` (y `shellcheck` si está).
- [ ] **Step 4:** pytest → PASS; suite y controles. Si hay WSL con `python3` ≥ 3.13, ejecutar `iniciar.sh` en WSL en un puerto 81xx (fijado con argumento) y comprobar `GET /api/salud` → 200; pararlo después. Si no se puede, ledger.
- [ ] **Step 5:** instantánea y ledger.

### Task 7: empaquetado y documentación

**Files:**
- Modify: `empaquetar.ps1` (sólo si hace falta: comprobar que los `.sh` y `despliegue/` entran y conservan sus bytes)
- Modify: `README.md` (sección nueva «Servidor en la Raspberry»; tabla «Rendimiento en la Raspberry Pi 5» con «sin medir»; «Comprobar la instalación»; tablas de pruebas)
- Modify: `CLAUDE.md` (estructura: `despliegue/`, los `.sh`, `herramientas/` con sus tres comandos; `hosts_permitidos` en la tabla de configuración; decisiones nuevas; tablas de pruebas)

- [ ] **Step 1: Prueba que falla** `test_scripts.py::test_empaquetar_incluye_despliegue_sin_cambiar_bytes`: ejecutar `empaquetar.ps1` con destino en `tmp_path` (sólo en Windows; `pytest.mark.skipif` en otro sistema), abrir el `.zip` y comprobar que `instalar.sh`, `actualizar.sh`, `comprobar.sh`, `iniciar.sh` y `despliegue/*` están y sus bytes son idénticos a los del disco; y que no hay entradas de `backend/datos` ni `.sqlite3`. (Si ya pasa sin tocar `empaquetar.ps1`, ledger: la prueba queda como guardia.)
- [ ] **Step 2:** pytest → resultado anotado.
- [ ] **Step 3:** README, con los pasos que copia quien instala: preparar la Pi (Raspberry Pi OS 64 bits, IP reservada, reloj), copiar y descomprimir el `.zip` (`python3 -m zipfile -e`), `sudo bash instalar.sh`, instalar el certificado en Windows comparando la huella (y Firefox), uso diario (`systemctl status`, `journalctl -u cruce-fuzzy`), actualizar y `--volver`, restaurar una copia de la base, ajustar scrypt, y lo que no se ha podido probar desde aquí. CLAUDE.md: las decisiones de la spec que no son evidentes (Caddy delante y sin registro de accesos; el certificado por http con huella; lista bloqueada aparte con `--no-deps` + `pip check`; vuelta atrás automática; `MemoryMax`; temporales en disco; `hosts_permitidos`). Tablas de pruebas idénticas en los dos.
- [ ] **Step 4:** controles completos (backend y frontend), `empaquetar.bat` a una carpeta del scratchpad y revisión del `.zip` (archivos, tamaño, exclusiones).
- [ ] **Step 5:** instantánea y ledger.

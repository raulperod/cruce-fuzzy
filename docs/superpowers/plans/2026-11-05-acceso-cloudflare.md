# Acceso desde fuera con Cloudflare — plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** que la aplicación de la Raspberry se use desde fuera de la oficina a través de un túnel de Cloudflare con Access delante, sin que ningún dato se guarde fuera.

**Architecture:** `cloudflared` en la Pi abre un túnel de salida hacia Cloudflare y entrega a `127.0.0.1:8000`. La aplicación apenas cambia: `no-store` en `/api`, el tope de subida en `limites`, y una interfaz que entiende las respuestas de Cloudflare. El instalador gana un paso opcional, el túnel tiene su unidad de systemd, `comprobar.sh` verifica que la puerta está delante y `unattended-upgrades` mantiene la Pi.

**Tech Stack:** FastAPI, pytest, React + TypeScript, bash, systemd, `cloudflared` (repositorio apt de Cloudflare), `unattended-upgrades`.

**Spec:** `docs/superpowers/specs/2026-11-05-acceso-cloudflare-design.md`

## Global Constraints

* Todo en español: código, nombres, comentarios, mensajes y documentación (CLAUDE.md, «Idioma»). Los mensajes de error dicen qué pasó y qué hacer.
* Antes de dar una tarea por terminada: `pytest`, `ruff check .`, `ruff format --check .` y `mypy .` en verde desde `backend/` (`.venv\Scripts\python.exe -m …`). Si toca el frontend, `npm run verificar` desde `frontend/`.
* Sin dependencias nuevas de Python ni de npm. Nada que descargue en tiempo de ejecución (regla de seguridad 8).
* Los `.sh` y todo `despliegue/` van en UTF-8 sin BOM, con saltos de Unix y `set -euo pipefail` donde sean scripts. Aquí no se ejecutan: los vigila `test_scripts.py` leyendo su texto.
* El proyecto **no es un repositorio git**. En vez de `git commit`, cada tarea termina con una foto del árbol y su línea en el ledger, como en las piezas 2 y 3 (`foto.sh` / `paquete.sh` del espacio de trabajo).
* Nunca usar ni borrar `%TEMP%\cruce_fuzzy`, ni escribir en `backend/datos`. Servidores de prueba sólo en puertos 81xx; no tocar 8011 ni 8012.
* Los registros del servidor llevan metadatos, nunca datos, ni nombres de usuario o de archivo (regla de seguridad 4).
* Valores fijados por la spec: tope de subida con túnel `95` MB; tope de Cloudflare 100 MB; corte de Cloudflare a los 100 s; sesión de Access de 24 h; reinicio automático a las `04:00`; token en `/etc/cruce_fuzzy/tunel.token` (root, 600); unidad `cruce-fuzzy-tunel.service`.
* Textos de la interfaz, tal cual (spec §5.3):
  * `El archivo pasa del máximo de {N} MB.`
  * `El servidor de la oficina no responde. Puede estar apagado o sin internet.`
  * `Su acceso por internet caducó. Recargue la página para pedir un código nuevo; su trabajo se conserva.`

## Review Focus

1. **Cuerpos que no son JSON.** Cloudflare responde páginas HTML (413, 502, 403 de un bloqueo). Hoy `peticion` hace `JSON.parse` y lanzaría un `SyntaxError` sin mensaje. Cualquier respuesta sin el envoltorio debe dar un `ErrorApi` en español, nunca una excepción sin tratar (Tarea 5, `esErrorSinEnvoltorio`).
2. **Volver a instalar con el túnel ya puesto.** `instalar.sh` dos veces con el mismo dominio no duplica el `Host` en `CRUCE_HOSTS_PERMITIDOS` ni pisa el token (Tarea 3, `test_anadir_host_dos_veces_no_lo_repite`; Tarea 7, prueba de no pisar).
3. **El dominio mal escrito.** `https://Cruce.Ejemplo.MX/`, con espacios o con puerto, se normaliza (esquema, barra y mayúsculas fuera) o se rechaza con un mensaje en español; nunca entra tal cual en la lista (Tarea 3).
4. **El sondeo con Access caducado.** Mientras una tarea corre, cada sondeo recibe `ACCESO_INTERNET_CADUCADO`. Debe verse el mensaje de recargar y no «El servidor no responde», sin borrar el estado (Tarea 5, verificación en el navegador, caso 3).
5. **Una descarga de `/api` sin `no-store`.** Una ruta nueva que devuelve un `FileResponse` sin pasar por el middleware. La prueba recorre todas las rutas de descarga, no sólo una (Tarea 1).

---

### Task 1: `no-store` en todo `/api` y ninguna redirección

**Files:**
- Modify: `backend/main.py` (middleware nuevo junto a `OcultarDocumentacion`, `ExigirEntradaEnApi` y `ComprobarHost`)
- Test: `backend/tests/test_despliegue.py`

**Interfaces:**
- Produces: clase `NoAlmacenarApi` (middleware ASGI puro, como `ComprobarHost`). Añade `Cache-Control: no-store` a toda respuesta cuya ruta empiece por `/api` y que no lo traiga ya. No toca nada fuera de `/api`.

- [ ] **Step 1: Escribir las pruebas que fallan**, en `test_despliegue.py`:
  - `test_toda_respuesta_de_api_lleva_no_store`: con el control apagado, `GET /api/salud`, `GET /api/algoritmos` y el JSON de crear sesión llevan `cache-control: no-store`.
  - `test_las_descargas_llevan_no_store`, parametrizada sobre las descargas de cada trabajo (salida del cruce `.xlsx` y `.csv`, el `.zip` de separar, el resultado de duplicados, el de comparar, el de unir y el de limpiar). Usa los ayudantes de los `test_api_*.py` que ya preparan cada trabajo: importarlos o reutilizar sus fixtures, no reescribirlos. Comprueba `respuesta.status_code == 200` y `"no-store" in respuesta.headers["cache-control"]`.
  - `test_fuera_de_api_no_se_fuerza_no_store`: `GET /` (la interfaz, si `frontend/dist` existe; si no, `pytest.skip`) no lleva `no-store` añadido por este middleware.
  - `test_ninguna_ruta_redirige`: recorre los `.py` de `backend/rutas/` y comprueba que ninguno contiene `RedirectResponse` ni `status_code=30`. Mensaje: «La interfaz trata una redirección como Access caducado (spec §5.3)».

- [ ] **Step 2: Ejecutarlas y ver que fallan**
  Run: `.venv\Scripts\python.exe -m pytest tests/test_despliegue.py -k "no_store or redirige" -v`
  Expected: FAIL las de `no-store` (falta la cabecera en JSON y descargas); PASS `test_ninguna_ruta_redirige` (protege lo que ya es cierto: anotarlo en el informe).

- [ ] **Step 3: Implementar `NoAlmacenarApi` en `backend/main.py`** y registrarlo con `app.add_middleware` **antes** de `ComprobarHost`, para que también lo lleven las respuestas de `ExigirEntradaEnApi` y `OcultarDocumentacion`; `ComprobarHost` ya pone su propio `no-store`. Envuelve `send` y añade la cabecera en `http.response.start` si `scope["path"]` empieza por `/api`. Docstring: el porqué (segundo cerrojo junto a la regla de caché de Cloudflare; spec §5.3.1).

- [ ] **Step 4: Ejecutar las pruebas y la suite**
  Run: `.venv\Scripts\python.exe -m pytest -q`
  Expected: todo PASS.

- [ ] **Step 5: Foto y línea en el ledger.**

---

### Task 2: tope de subida en `limites` y la petición del túnel

**Files:**
- Modify: `backend/modelos/acceso.py` (`LimitesAcceso`), `backend/rutas/acceso.py` (`_limites`), `frontend/src/tipos/acceso.ts`
- Test: `backend/tests/test_api_acceso.py` (limites), `backend/tests/test_despliegue.py` (túnel)

**Interfaces:**
- Produces: `LimitesAcceso.tamano_maximo_mb: int`, el valor de `ajustes.tamano_maximo_mb`. En TypeScript, el mismo campo `tamano_maximo_mb: number` en el tipo de `limites`.

- [ ] **Step 1: Escribir las pruebas que fallan**
  - `test_api_acceso.py::test_yo_anuncia_el_tope_de_subida`, parametrizada con el control encendido y apagado: con `monkeypatch.setattr(ajustes, "tamano_maximo_mb", 95)`, `GET /api/acceso/yo` da `limites["tamano_maximo_mb"] == 95`.
  - En `test_despliegue.py`, un ayudante `_por_el_tunel()`, como `_detras_del_proxy("127.0.0.1")` pero con `base_url="http://cruce.ejemplo.mx"`. `HOSTS_TUNEL = ("cruce.ejemplo.mx", "192.168.1.50")`.
  - `test_por_el_tunel_se_entra_y_sale`: `cookie_segura=True`, `hosts_permitidos=HOSTS_TUNEL`, cabeceras `X-Forwarded-Proto: https` y `X-Forwarded-For: 203.0.113.9, 198.51.100.7`. `entrar` da cookie con `secure`; «salir» con `Origin: https://cruce.ejemplo.mx` y la cookie a mano da 204.
  - `test_por_el_tunel_un_origin_ajeno_da_403`: lo mismo con `Origin: https://otra.web` en «salir»; da 403 con código `ORIGEN_NO_PERMITIDO` (usar el código real de `OrigenNoPermitido` en `errores.py`).
  - `test_por_el_tunel_la_actividad_guarda_la_ip_real`: tras `entrar`, el último apunte `ENTRADA` del registro (consultado con los ayudantes de `test_api_actividad_apuntes.py`) lleva la IP `198.51.100.7`, nunca `203.0.113.9`.

- [ ] **Step 2: Ejecutarlas y ver que fallan**
  Run: `.venv\Scripts\python.exe -m pytest tests/test_api_acceso.py -k tope_de_subida tests/test_despliegue.py -k tunel -v`
  Expected: FAIL `test_yo_anuncia_el_tope_de_subida` (falta el campo). Las del túnel deberían pasar sin cambios de código (spec §5.1). Si alguna falla, es un hallazgo: parar y anotarlo en el informe, sin parchear `X-Forwarded-For` a mano.

- [ ] **Step 3: Añadir `tamano_maximo_mb: int` a `LimitesAcceso` y a `_limites()`**, y el campo al tipo de `frontend/src/tipos/acceso.ts`. En `App.tsx`, añadir la comparación del campo nuevo donde se comparan los `limites` (líneas 211-213).

- [ ] **Step 4: Ejecutar**
  Run: `.venv\Scripts\python.exe -m pytest -q` y, en `frontend/`, `npm run verificar`
  Expected: PASS y sin errores de tipos.

- [ ] **Step 5: Foto y línea en el ledger.**

---

### Task 3: `herramientas/entorno.py`, editar el entorno sin romperlo

Lo usa el instalador (Tarea 7) para añadir el dominio y el tope a un `/etc/cruce_fuzzy/entorno` ya existente. Editar una lista JSON con `sed` es frágil, por eso va en Python y con pruebas.

> Ruling (desviación de la spec §5.2): no se usa un marcador `@@DOMINIO@@` en la plantilla. El entorno se escribe siempre desde la plantilla de hoy, y el dominio se añade después con esta herramienta, para el entorno nuevo y para uno existente. Así hay un solo camino.

**Files:**
- Create: `backend/herramientas/entorno.py`
- Test: `backend/tests/test_herramienta_entorno.py`

**Interfaces:**
- Produces:
  - `normalizar_dominio(texto: str) -> str`: quita espacios, `http://` o `https://` y la barra final, y pasa a minúsculas. Exige `^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$`. Si no cumple, `ValueError` con mensaje en español: «"{texto}" no es un nombre de dominio válido. Escríbalo como cruce.sudominio.com, sin https:// ni barras.» No admite puerto.
  - `anadir_host_permitido(texto_entorno: str, dominio: str) -> str`: añade el dominio a la lista JSON de la línea `CRUCE_HOSTS_PERMITIDOS='[…]'`, conservando las comillas simples, sin repetirlo y sin tocar las demás líneas. Si no existe la línea, la añade al final con `'["{dominio}"]'`.
  - `poner_ajuste(texto_entorno: str, clave: str, valor: str) -> str`: sustituye la línea `CLAVE=…` no comentada, o la añade al final. `clave` debe cumplir `^CRUCE_[A-Z0-9_]+$`.
  - CLI: `python -m herramientas.entorno normalizar DOMINIO` (imprime el dominio normalizado; sin `--archivo`), `python -m herramientas.entorno --archivo RUTA anadir-host DOMINIO` y `… --archivo RUTA poner CLAVE VALOR`. Escribe en un temporal del mismo directorio y hace `os.replace`, conservando el modo y el dueño del original (`os.stat` → `os.chmod`; `os.chown` sólo si existe, es decir, en Linux). Imprime una línea en español con lo que cambió, o «ya estaba». Errores: mensaje en español, sin traza, código 1; errores de uso con código 2 y ayuda en español (mismo patrón que `herramientas/actividad.py` y `comun.py`).

- [ ] **Step 1: Escribir las pruebas que fallan** en `test_herramienta_entorno.py`:
  - `test_normalizar_dominio_quita_esquema_barra_y_mayusculas`: `"  https://Cruce.Ejemplo.MX/ "` → `"cruce.ejemplo.mx"`.
  - `test_normalizar_dominio_rechaza` parametrizada con `"cruce"`, `"cruce.ejemplo.mx:8443"`, `"cru ce.mx"`, `"-a.mx"`, `""`, `"a.b/c"`: `ValueError` cuyo mensaje contiene `"no es un nombre de dominio válido"`.
  - `test_anadir_host_a_la_plantilla`: con el texto de `despliegue/entorno.plantilla` tras sustituir `@@IP@@` por `192.168.1.50`, la línea resultante es `CRUCE_HOSTS_PERMITIDOS='["192.168.1.50","127.0.0.1","localhost","cruce.ejemplo.mx"]'`. Las demás líneas son idénticas.
  - `test_anadir_host_dos_veces_no_lo_repite`.
  - `test_anadir_host_sin_la_linea_la_crea`.
  - `test_poner_ajuste_sustituye_y_no_toca_comentarios`: un comentario `# CRUCE_TAMANO_MAXIMO_MB=…` sigue igual; la línea activa pasa a `CRUCE_TAMANO_MAXIMO_MB=95`.
  - `test_poner_ajuste_rechaza_clave_ajena`: `"PATH"` da `ValueError`.
  - `test_cli_normalizar_imprime_el_dominio`: `normalizar " https://Cruce.Ejemplo.MX/"` imprime `cruce.ejemplo.mx` y sale 0.
  - `test_cli_escribe_y_conserva_modo` (en Windows sólo el contenido; el modo, con `skipif` fuera de POSIX), `test_cli_dominio_invalido_sale_1_sin_traza` y `test_cli_sin_orden_sale_2`, con `subprocess` y `python -m herramientas.entorno`, como `test_herramienta_actividad.py`.

- [ ] **Step 2: Ejecutarlas y ver que fallan**
  Run: `.venv\Scripts\python.exe -m pytest tests/test_herramienta_entorno.py -v`
  Expected: FAIL con `ModuleNotFoundError: herramientas.entorno`.

- [ ] **Step 3: Implementar `backend/herramientas/entorno.py`** con las firmas de arriba. La lista se lee con `json.loads` sobre lo que hay entre las comillas simples y se escribe con `json.dumps(lista, separators=(",", ":"))`.

- [ ] **Step 4: Ejecutar**
  Run: `.venv\Scripts\python.exe -m pytest tests/test_herramienta_entorno.py -v` y la suite entera
  Expected: PASS.

- [ ] **Step 5: Foto y línea en el ledger.**

---

### Task 4: medir la descarga más lenta (corte de 100 s)

**Files:**
- Modify: `backend/tests/benchmark.py` (opción nueva `--descarga`)
- Modify: `CLAUDE.md` («Cifras de referencia»), con la cifra medida

**Interfaces:**
- Consumes: `generacion_salida.escribir` y la tabla de índices del cruce, como los usa `rutas/salida.py`.

- [ ] **Step 1: Inventario.** Listar en el informe cada ruta de `backend/rutas/` que genera un archivo **dentro de la petición** (no en una tarea de `servicios/tareas.py`). Para cada una, anotar su peor caso por los topes de `config.py`: `max_filas_excel` y `max_celdas_formato`.

- [ ] **Step 2: Añadir `--descarga` a `benchmark.py`.** Genera dos lados sintéticos con `max_filas_excel` filas (1 048 575) y 10 columnas, cruza por igualdad para no medir el cruce, y mide con `time.perf_counter` lo que tarda `escribir` en dejar el `.xlsx` y el `.csv` del resultado. Imprime filas, segundos y si pasa de 100 s.

- [ ] **Step 3: Ejecutar**
  Run: `.venv\Scripts\python.exe tests\benchmark.py --descarga`
  Expected: una línea por formato, con segundos. Por la cifra de referencia (3,5 s por 100 000 filas), alrededor de 35-40 s.

- [ ] **Step 4: Decidir.**
  - Si todo empieza a responder en menos de **80 s** (un 20 % de margen sobre los 100 s, como la regla de desviación del benchmark): anotar la cifra en «Cifras de referencia» de CLAUDE.md, con una frase sobre el corte de 100 s de Cloudflare.
  - Si alguna pasa de 80 s: **parar y anotar en el informe** la ruta y la cifra. Pasarla a segundo plano es una tarea nueva, que decide el controlador.

- [ ] **Step 5: Foto y línea en el ledger.**

---

### Task 5: la interfaz entiende a Cloudflare

**Files:**
- Modify: `frontend/src/servicios/api.ts`
- Modify: `frontend/src/App.tsx` (pasa el tope a `api.ts` al saber quién está dentro)
- Verificación: un servidor de prueba en el espacio de trabajo, no en el proyecto

**Interfaces:**
- Consumes: `limites.tamano_maximo_mb` (Tarea 2).
- Produces, en `api.ts`:
  - `fijarTopeSubida(mb: number): void`, que guarda el tope en el módulo (por defecto `100`).
  - Los códigos de `ErrorApi` nuevos `ACCESO_INTERNET_CADUCADO` y `ARCHIVO_DEMASIADO_GRANDE` (el mismo código que el del backend). Un servidor que no responde se reporta con el `SIN_CONEXION` de siempre, para que `useSondeo` lo cuente como «no se llegó».

- [ ] **Step 1: Un clasificador puro** `errorSinEnvoltorio(estado: number, tipo: ResponseType): ErrorApi | null` en `api.ts`:
  - `tipo === "opaqueredirect"` → `ACCESO_INTERNET_CADUCADO` con su texto.
  - `413` → `ARCHIVO_DEMASIADO_GRANDE` con `El archivo pasa del máximo de ${tope} MB.`
  - `502`, `503`, `504` o de `520` a `530` → `SIN_CONEXION` con `El servidor de la oficina no responde. Puede estar apagado o sin internet.`
  - Cualquier otro estado no-ok → `ERROR_DESCONOCIDO` con «No se pudo completar la operación.»

  Se usa sólo cuando el cuerpo **no** trae `{ error: { codigo, mensaje } }`. Un error con envoltorio sigue como hoy.

- [ ] **Step 2: Usarlo en `peticion` y en `bajarEntero`:**
  - Ambos hacen `fetch` con `redirect: "manual"` (respetando lo que ya traiga `opciones`).
  - Primero se mira `respuesta.type === "opaqueredirect"`.
  - El cuerpo se lee como texto y se intenta `JSON.parse` dentro de un `try`: un cuerpo HTML no puede lanzar un `SyntaxError`.
  - `avisarEntrada` sólo se llama con el envoltorio, como hoy.
  - `ACCESO_INTERNET_CADUCADO` no avisa a los oyentes de entrada: no hay que volver a «Entrar», hay que recargar.

- [ ] **Step 3: Comprobar el tamaño antes de enviar.** Un ayudante `comprobarTamano(archivo: File): void` lanza `ErrorApi` `ARCHIVO_DEMASIADO_GRANDE` si `archivo.size > tope * 1024 * 1024`. Se llama al principio de `subirArchivo` y de cada otra función de `api` que manda un `FormData` con un archivo (base y devuelto de consolidación, unir). Buscarlas con `grep -n "FormData" frontend/src/servicios/api.ts`. En `App.tsx`, llamar a `fijarTopeSubida(persona.limites.tamano_maximo_mb)` donde se recibe la respuesta de `yo`, también con el control apagado.

- [ ] **Step 4: Tipos**
  Run: `npm run verificar` (en `frontend/`)
  Expected: sin errores.

- [ ] **Step 5: Verificación en el navegador.**
  - Construir (`npm run build`) y arrancar el backend en el puerto **8131**, con el control apagado y `CRUCE_DIRECTORIO_TEMPORAL` en el espacio de trabajo.
  - Escribir en el espacio de trabajo, no en el proyecto, un proxy de prueba en Python de la biblioteca estándar, en el **8132**. Reenvía todo al 8131 salvo cuando se activa un modo con `POST /__modo/{normal|413|530|redirigir}`:
    - en `413`, cualquier `POST` responde 413 con `<html>413 Request Entity Too Large</html>`;
    - en `530`, todo `/api` responde 530 con HTML;
    - en `redirigir`, todo `/api` responde 302 a `https://ejemplo.cloudflareaccess.com/`.
  - Con el navegador integrado en `http://127.0.0.1:8132`, comprobar:
    1. Modo 413, al subir un archivo: se ve el mensaje del máximo. En la consola, ningún `SyntaxError`.
    2. Modo 530 con un cruce en marcha (con datos de prueba sintéticos): al tercer sondeo fallido sale el aviso «El servidor de la oficina no responde…», y en modo normal se quita solo.
    3. Modo redirigir con una tarea en marcha: sale el mensaje de recargar, no el de «no responde». Al volver a modo normal y recargar, el trabajo sigue.
    4. Un archivo de más de 100 MB (para el tope por defecto, con el control apagado) se rechaza **sin** petición de subida. En la pestaña de red, ningún `POST`.
  - Parar los dos servidores y borrar el proxy y los datos de prueba.

- [ ] **Step 6: Foto y línea en el ledger.**

---

### Task 6: unidades y ajustes de la Pi

**Files:**
- Create: `despliegue/cruce-fuzzy-tunel.service`
- Create: `despliegue/52cruce-fuzzy-actualizaciones` (para `/etc/apt/apt.conf.d/`)
- Create: `despliegue/20cruce-fuzzy-periodico` (para `/etc/apt/apt.conf.d/`)
- Test: `backend/tests/test_scripts.py`

**Interfaces:**
- Produces: los tres archivos, con estos nombres exactos, que copia la Tarea 7.

- [ ] **Step 1: Escribir las pruebas que fallan** en `test_scripts.py`:
  - `test_unidad_del_tunel`: la unidad contiene, cada una en su línea:
    - `LoadCredential=tunel:/etc/cruce_fuzzy/tunel.token`
    - `ExecStart=/usr/bin/cloudflared --no-autoupdate --loglevel warn tunnel run --token-file ${CREDENTIALS_DIRECTORY}/tunel`
    - `DynamicUser=yes`, `NoNewPrivileges=yes`, `ProtectSystem=strict`, `ProtectHome=yes`, `PrivateTmp=yes`
    - `After=network-online.target`, `Wants=network-online.target`, `Restart=on-failure`, `RestartSec=5`
    - `WantedBy=multi-user.target`

    Y **no** contiene `Requires=cruce-fuzzy` ni `BindsTo=` (el túnel no depende de la aplicación, spec §6.3), ni la palabra `token` fuera de esas dos líneas.
  - `test_actualizaciones_automaticas`:
    - `52cruce-fuzzy-actualizaciones` contiene `"site=pkg.cloudflare.com";` dentro de `Unattended-Upgrade::Origins-Pattern`, más `Unattended-Upgrade::Automatic-Reboot "true";` y `Unattended-Upgrade::Automatic-Reboot-Time "04:00";`.
    - `20cruce-fuzzy-periodico` contiene `APT::Periodic::Update-Package-Lists "1";` y `APT::Periodic::Unattended-Upgrade "1";`.
  - Añadir los tres archivos a la lista que ya comprueba saltos de Unix, sin BOM y UTF-8 (la prueba de `despliegue/`). Comprobar que la cubren.

- [ ] **Step 2: Ejecutarlas y ver que fallan**
  Run: `.venv\Scripts\python.exe -m pytest tests/test_scripts.py -k "tunel or actualizaciones" -v`
  Expected: FAIL (los archivos no existen).

- [ ] **Step 3: Crear los tres archivos** con un comentario de cabecera en español que diga para qué son y quién los instala (como `cruce-fuzzy.service`). En la unidad, el porqué de `--loglevel warn` (regla de seguridad 4), de `--no-autoupdate` (lo actualiza apt) y de no depender de la aplicación.

- [ ] **Step 4: Ejecutar**
  Run: `.venv\Scripts\python.exe -m pytest tests/test_scripts.py -v`
  Expected: PASS.

- [ ] **Step 5: Foto y línea en el ledger.**

---

### Task 7: el paso del túnel en `instalar.sh`

**Files:**
- Modify: `instalar.sh` (de 9 pasos a 10; el nuevo es el 6, «Acceso desde fuera (opcional)», justo antes de «ajustes, servicio, copia diaria y Caddy»), `despliegue/comun.sh`
- Test: `backend/tests/test_scripts.py`

**Interfaces:**
- Consumes: `python -m herramientas.entorno` (Tarea 3), ejecutado como en `comun.sh` se ejecutan las demás herramientas (venv de `/opt`, como `cruce` o como root según el archivo); los archivos de la Tarea 6.
- Produces, en `comun.sh`:
  - `TOKEN_TUNEL=/etc/cruce_fuzzy/tunel.token`, `DOMINIO_TUNEL=/etc/cruce_fuzzy/tunel.dominio` y `SERVICIO_TUNEL=cruce-fuzzy-tunel.service`.
  - `instalar_cloudflared`: clave en `/usr/share/keyrings/cloudflare-main.gpg` desde `https://pkg.cloudflare.com/cloudflare-main.gpg`; `/etc/apt/sources.list.d/cloudflared.list` con `deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main`; luego `apt-get update` e `apt-get install -y cloudflared`. **Comprobar la línea del repositorio con la documentación actual de Cloudflare** al implementar; si cambió, usar la actual y dejar un `Ruling:`.
  - `instalar_actualizaciones`: `apt-get install -y unattended-upgrades` y copia de los dos archivos de apt de la Tarea 6.
  - `instalar_unidad_tunel`: copia la unidad, `daemon-reload`, `enable` y `restart`.

- [ ] **Step 1: Escribir las pruebas que fallan** en `test_scripts.py`:
  - `test_instalar_pide_el_token_sin_eco`: hay un `read -r -s` que lee el token, y ninguna línea pasa el token como argumento a un programa: ni `cloudflared … $token`, ni `echo "$token" |`. Se escribe con `printf '%s' … >` sobre un temporal con `umask 077` y se instala con `install -m 600 -o root -g root`.
  - `test_instalar_no_pisa_el_token`: la escritura del token está bajo una comprobación de que `$TOKEN_TUNEL` no existe o de que la persona confirmó sustituirlo.
  - `test_instalar_tunel_usa_la_herramienta_de_entorno`: aparecen `herramientas.entorno` con `anadir-host` y con `poner CRUCE_TAMANO_MAXIMO_MB 95`. El `poner` sobre un entorno que ya existía está bajo una confirmación.
  - `test_instalar_tiene_10_pasos`: los rótulos van de `Paso 1 de 10` a `Paso 10 de 10`, sin huecos ni restos de `de 9`. Ajustar las pruebas existentes que citan `de 9`.
  - `test_instalar_el_repositorio_va_con_signed_by`: la línea del repositorio lleva `signed-by=`.
  - `test_instalar_tunel_es_opcional`: sin el túnel (respuesta «no»), no se llama a `instalar_cloudflared` ni a `instalar_unidad_tunel`, pero sí a `instalar_actualizaciones` (para cualquier Pi).

- [ ] **Step 2: Ejecutarlas y ver que fallan**
  Run: `.venv\Scripts\python.exe -m pytest tests/test_scripts.py -k instalar -v`
  Expected: FAIL las nuevas.

- [ ] **Step 3: Implementar el paso 6 de 10.**
  - Pregunta `¿Quiere poder entrar desde fuera de la oficina con Cloudflare? [s/N]`.
  - Con «s»:
    - pide el dominio y lo normaliza con `python -m herramientas.entorno normalizar` (Tarea 3); si es inválido, repite la pregunta con el mensaje de la herramienta;
    - pide el token sin eco si no existe, o pregunta si sustituirlo si ya existe;
    - guarda `$DOMINIO_TUNEL` (644);
    - llama a `instalar_cloudflared`.
  - Con o sin túnel, llama a `instalar_actualizaciones`.
  - En el paso 7, tras escribir o respetar el entorno:
    - si hay túnel, `anadir-host` siempre (es idempotente);
    - `poner CRUCE_TAMANO_MAXIMO_MB 95` sin preguntar si el entorno se acaba de escribir, y con `¿Bajar el tamaño máximo de subida a 95 MB (el de Cloudflare)? [S/n]` si ya existía;
    - después, el cálculo de Caddy de siempre (`calcular_max_subida`, que ya lee el entorno) e `instalar_unidad_tunel`.
  - En el paso final, si hay túnel, recordar los pasos del panel con la remisión a «Acceso desde fuera (Cloudflare)» del README.
  - Cada fallo con `fallar` y un mensaje que diga qué hacer, como los demás.

- [ ] **Step 4: Ejecutar**
  Run: `.venv\Scripts\python.exe -m pytest tests/test_scripts.py -v`; además, `bash -n instalar.sh despliegue/comun.sh` desde Git Bash
  Expected: PASS y sin errores de sintaxis.

- [ ] **Step 5: Foto y línea en el ledger.**

---

### Task 8: `comprobar.sh`, `actualizar.sh` y el `.zip`

**Files:**
- Modify: `comprobar.sh`, `actualizar.sh`
- Test: `backend/tests/test_scripts.py`

**Interfaces:**
- Consumes: `TOKEN_TUNEL`, `DOMINIO_TUNEL`, `SERVICIO_TUNEL` e `instalar_unidad_tunel` de `comun.sh` (Tarea 7).

- [ ] **Step 1: Escribir las pruebas que fallan:**
  - `test_comprobar_mira_el_tunel_solo_si_esta`: las comprobaciones del túnel están bajo `[ -f "$TOKEN_TUNEL" ]`.
  - `test_comprobar_un_200_sin_codigo_es_grave`: hay un `curl` a `https://$dominio/api/salud` con `-w '%{http_code} %{redirect_url}'` y sin `-L`. Un `200` lleva a un mensaje que contiene `PELIGRO` y «la puerta de Cloudflare no está delante», y cuenta como fallo. La redirección exige `302` o `303` con `cloudflareaccess.com` en la dirección.
  - `test_comprobar_mira_la_hora`: `timedatectl show -p NTPSynchronized`.
  - `test_comprobar_mira_el_servicio_del_tunel`: `systemctl is-active` con `$SERVICIO_TUNEL`.
  - `test_actualizar_no_toca_el_token`: `actualizar.sh` no contiene `tunel.token` ni `TOKEN_TUNEL`. Si existe la unidad instalada, la reinstala con `instalar_unidad_tunel`, bajo `[ -f "$TOKEN_TUNEL" ]` (leer la variable sí está permitido; ajustar la prueba para que sólo prohíba escribir o borrar: `>`, `rm`, `install … $TOKEN_TUNEL`).
  - `test_el_zip_no_lleva_tokens`: en la prueba existente del `.zip` con un proyecto de prueba, poner un `despliegue/prueba.token` y comprobar que no entra. Si `empaquetar.ps1` no lo excluye, añadir `*.token` a sus exclusiones.

- [ ] **Step 2: Ejecutarlas y ver que fallan**
  Run: `.venv\Scripts\python.exe -m pytest tests/test_scripts.py -k "comprobar or actualizar or zip" -v`
  Expected: FAIL las nuevas.

- [ ] **Step 3: Implementar** en `comprobar.sh` las tres comprobaciones de spec §6.5, con el estilo de las que ya tiene: `bien`/`fallo`, contando fallos con `if`. En `actualizar.sh`, la reinstalación de la unidad junto a las demás. En `empaquetar.ps1`, la exclusión si hace falta.

- [ ] **Step 4: Ejecutar**
  Run: `.venv\Scripts\python.exe -m pytest tests/test_scripts.py -v`; `bash -n comprobar.sh actualizar.sh`
  Expected: PASS.

- [ ] **Step 5: Foto y línea en el ledger.**

---

### Task 9: documentación

**Files:**
- Modify: `README.md`, `CLAUDE.md`

- [ ] **Step 1: README, sección nueva «Acceso desde fuera (Cloudflare)»** después de «Servidor en la Raspberry», con:
  - **qué es y qué no** (los datos no se guardan fuera; con la Pi apagada no funciona);
  - **los pasos del panel en orden**, diciendo qué marcar:
    1. crear el túnel y copiar el token;
    2. el nombre público hacia `http://127.0.0.1:8000`, con «Enforce Access JWT validation» y el `audTag`;
    3. la aplicación de Access con «correos permitidos», sólo el código por correo y sesión de 24 h;
    4. la regla de caché «Bypass» para el subdominio;
    5. apagar «Always Online», Rocket Loader y la ofuscación de correos;
    6. la notificación «Tunnel health»;
  - **`sudo bash instalar.sh`** con el paso nuevo;
  - **cómo cambiar el token** (repetir `instalar.sh`) **y cómo quitar el túnel** (`systemctl disable --now cruce-fuzzy-tunel` y borrar el token);
  - **qué ve Cloudflare y qué no**, y la tabla de errores de spec §8;
  - **la recomendación de equipo**: SSD, SAI y copia a USB;
  - en «Configuración», el tope de 95 MB con túnel;
  - en «Qué se ha probado y qué no», las líneas de spec §9.6.
- [ ] **Step 2: CLAUDE.md:**
  - en la estructura de despliegue, la unidad, los dos archivos de apt y `herramientas/entorno.py`, y el comando en «Comandos»;
  - en «Decisiones ya tomadas», las filas de spec §10, una por decisión, con su porqué y su coste, incluido el `Ruling:` de la Tarea 3 (sin `@@DOMINIO@@`);
  - las tablas de pruebas iguales en README y CLAUDE.md, con la cifra total de pruebas nueva y las filas de `test_despliegue.py`, `test_scripts.py`, `test_api_acceso.py` y `test_herramienta_entorno.py` al día.
- [ ] **Step 3: Comprobar que las dos tablas coinciden** (como en la pieza 3) y que el total es el que da `pytest -q`.
  Run: `.venv\Scripts\python.exe -m pytest -q`
  Expected: PASS, y el total coincide con el de las dos tablas.
- [ ] **Step 4: Foto y línea en el ledger.**

---

## Fuera de este plan

* La prueba real con Cloudflare (spec §9.5) la hace la persona usuaria con su cuenta y su token. Cuando el plan termine, se le ofrece guiarla paso a paso.
* La página de «servidor no disponible» con un Worker (spec §2, «No entra»).

# Registro de actividad — plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Un registro encadenado de quién hizo qué (sin datos), consultable por administradores en la aplicación y verificable por consola, que dura 2 años.

**Architecture:** Tabla `actividad` en `usuarios.sqlite3` (esquema 2) con huella SHA-256 encadenada, gestionada por `servicios/actividad.py` (sin FastAPI). Las rutas apuntan a través de una dependencia `Apuntador`; las tareas en segundo plano, por un apunte de fin que `tareas.lanzar` escribe al terminar; el barrido purga y apunta caducidades. API, pantalla y comando de consola leen y verifican.

**Tech Stack:** Python 3.13, FastAPI, sqlite3 (WAL), hashlib, pydantic; React + TS.

**Spec:** `docs/superpowers/specs/2026-11-04-registro-actividad-design.md` (y `2026-11-03-usuarios-y-acceso-design.md` para el control de acceso).

## Global Constraints

- Todo en español; mensajes para personal no técnico (CLAUDE.md «Idioma»). Sin git: el controlador hace instantáneas; no hay commits.
- Nunca escribir ni borrar en `backend/datos` ni en `%TEMP%\cruce_fuzzy`; pruebas con `tmp_path` y las fixtures de `tests/conftest.py`.
- Servidores propios sólo en puertos 81xx. Sin dependencias nuevas.
- `detalle` del apunte: sólo nombres de archivo (el nombre mostrado, ya saneado), cifras, códigos y usuarios afectados. **Nunca un valor de celda ni un nombre de columna**, ni contraseñas, ni rutas del sistema.
- El registro del servidor (logging) sigue sin nombres de usuario ni de archivo (regla 4 de CLAUDE.md).
- Con `autenticacion_activada = False` no se apunta nada, no se crea ninguna fila y la API de actividad da 404.
- Si un apunte obligatorio no se puede escribir: 503 `SERVIDOR_OCUPADO` y la acción no ocurre (spec §4.1). Excepciones con reintento (5 s) y contador `apuntes_perdidos`: `TRABAJO_TERMINADO`, `SESION_CADUCADA`, `SALIDA`, `PURGA`.
- `dias_conservar_actividad = 730` (`ge=1`) en `config.py`; tope del CSV 100 000 filas; página 1-500, 100 por defecto.
- Ninguna ruta borra ni cambia apuntes.
- Controles al terminar cada tarea (desde `backend/`): pytest, `ruff check`, `ruff format --check`, `mypy`; con frontend, `npm run verificar` y `npm run build`.

## Review Focus

1. Un `detalle` que lleva datos sin querer (p. ej. la lista de columnas de un cambio de consolidar, el nombre de un archivo con la ruta): cada `tipo` tiene sus claves permitidas y nada más entra (tarea 1: `test_detalle_solo_admite_sus_claves`; tarea 3: `test_ningun_dato_del_archivo_llega_a_la_actividad`).
2. Muchas peticiones apuntando a la vez (dos personas, sondeos, tareas que terminan): la cadena no se bifurca ni repite anterior (tarea 1: `test_apuntes_simultaneos_no_bifurcan_la_cadena`, 8 hilos × 50).
3. La purga a la vez que se apunta: queda íntegra (tarea 1: `test_purga_mientras_se_apunta`).
4. Un nombre de archivo malicioso («=HYPERLINK(…)», «@SUMA», con comillas o saltos de línea) en el CSV: sale como texto (tarea 4: `test_csv_escapa_formulas_y_saltos`).
5. La base ocupada al apuntar antes de consolidar: 503 y el archivo base no cambia (tarea 3: `test_consolidar_sin_apunte_no_escribe`).

---

### Task 1: Esquema 2 y motor de la actividad

**Files:**
- Modify: `backend/servicios/base_datos.py` (`VERSION_ESQUEMA = 2`, tabla `actividad` e índices, migración v1→v2)
- Create: `backend/servicios/actividad.py`
- Modify: `backend/servicios/acceso.py` (exponer el almacén de actividad con la misma conexión y cerrojo)
- Modify: `backend/config.py` (`dias_conservar_actividad`)
- Create: `backend/tests/test_actividad.py`

**Interfaces:**
- Produces (en `servicios/actividad.py`):
  - `Resultado = Literal["bien", "fallo", "cancelado"]`
  - `@dataclass(frozen=True) class Apunte: usuario: str; ip: str; tipo: str; trabajo: str = ""; sesion: str = ""; detalle: Mapping[str, object] = field(default_factory=dict); resultado: Resultado = "bien"`
  - `CLAVES_DETALLE: Mapping[str, frozenset[str]]` — un `tipo` por cada código de la spec §4 con sus claves permitidas; `tipo` desconocido o clave no permitida → `ValueError` (error de programación, no de usuario). Valores: `str`, `int`, `float`, `bool` o listas de `str`; el JSON del detalle ≤ 4 KB.
  - `@dataclass(frozen=True) class FilaActividad: id: int; fecha: datetime; usuario: str; ip: str; tipo: str; trabajo: str; sesion: str; detalle: dict[str, object]; resultado: Resultado`
  - `@dataclass(frozen=True) class FiltroActividad: usuario: str | None = None; tipo: str | None = None; trabajo: str | None = None; desde: datetime | None = None; hasta: datetime | None = None`
  - `@dataclass(frozen=True) class Integridad: integra: bool; comprobados: int; desde: datetime | None; problema: str | None; aviso: str | None` (problema/aviso en español; `problema` cita el `id`).
  - `class AlmacenActividad(conexion: sqlite3.Connection, cerrojo: threading.Lock, reloj: Callable[[], datetime] = ahora_utc)` con `apuntar(apunte: Apunte) -> int` (lanza `ServidorOcupado` si la base está ocupada), `apuntar_con_reintento(apunte: Apunte, segundos: float = 5.0) -> bool`, `consultar(filtro: FiltroActividad, limite: int, antes_de: int | None = None) -> list[FilaActividad]`, `contar(filtro) -> int`, `verificar() -> Integridad`, `purgar() -> int`, `comparar_con_copia(ruta: Path) -> Integridad`.
  - `apuntes_perdidos() -> int` (contador del proceso).
- Produces (en `servicios/acceso.py`): `actividad() -> AlmacenActividad` (misma conexión y cerrojo que `almacenes()`).

- [ ] **Step 1: Pruebas que fallan** (`tests/test_actividad.py`):
  - `test_base_nueva_nace_en_version_2_con_actividad`; `test_migra_una_base_v1_sin_perder_nada` (crear una v1 con el esquema de la versión anterior —copiar el SQL actual antes de cambiarlo en la prueba—, con un usuario y una entrada: tras abrir, `user_version == 2`, el usuario entra con su contraseña y la entrada sigue válida).
  - `test_apuntar_encadena` (tres apuntes: el primero con 64 ceros de anterior; cada `hash_anterior` = `hash` del previo; `verificar().integra`).
  - `test_detalle_solo_admite_sus_claves` (Review Focus 1: clave ajena → `ValueError`; valor dict anidado → `ValueError`; detalle > 4 KB → `ValueError`; `tipo` desconocido → `ValueError`).
  - `test_cambiar_borrar_o_intercalar_se_detecta` (con SQL directo: cambiar el `detalle` de la fila 2; borrar la 2; insertar una fila con hash inventado → `integra False` y `problema` menciona el `id`).
  - `test_apuntes_simultaneos_no_bifurcan_la_cadena` (Review Focus 2: 8 hilos × 50 apuntes → 400 filas, ningún `hash_anterior` repetido, íntegra).
  - `test_purga_deja_la_cadena_integra_y_apunta` (reloj simulado: apuntes de hace 800 y de hace 10 días; `purgar()` con 730 borra los viejos, guarda `actividad_desde_id/_hash` en `meta`, añade `PURGA` con `borrados` y `hasta`; `verificar().integra` y `desde` es la fecha del primero que queda).
  - `test_purga_mientras_se_apunta` (Review Focus 3: un hilo apunta en bucle mientras otro purga → íntegra).
  - `test_consultar_filtra_y_pagina` (por usuario, tipo, trabajo, fechas; del más nuevo al más viejo; `antes_de`).
  - `test_copia_prefijo_cuadra_y_reescrita_no` (copiar la base con `sqlite3.backup`, apuntar más, `comparar_con_copia` → íntegra; reescribir en la base actual un apunte anterior a la copia recomputando toda la cadena → la comparación lo detecta; base actual más corta que la copia → `aviso`, no `problema`).
  - `test_base_ocupada_al_apuntar` (otra conexión con `BEGIN IMMEDIATE` retenida y espera corta → `apuntar` lanza `ServidorOcupado`; `apuntar_con_reintento(…, 0.2)` devuelve `False` y suma uno a `apuntes_perdidos()`).
- [ ] **Step 2:** `.venv\Scripts\python.exe -m pytest tests/test_actividad.py -q` → FAIL (módulo inexistente).
- [ ] **Step 3:** Implementar. Forma canónica para la huella: `json.dumps({…todas las columnas salvo hash…}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`; `hash = sha256((hash_anterior + canonico).encode()).hexdigest()`. `apuntar` dentro de `BEGIN IMMEDIATE` con el cerrojo, leyendo el último `hash` por `id`. La purga en la misma transacción que su `PURGA`. `verificar` recorre por `id` en bloques de 10 000. Fechas ISO UTC con milisegundos.
- [ ] **Step 4:** pytest del archivo → PASS; suite completa (las pruebas existentes de `user_version` pasan a 2) y controles.
- [ ] **Step 5:** instantánea y ledger.

### Task 2: Apuntes de acceso, administración y consola

**Files:**
- Modify: `backend/rutas/dependencias.py` (dependencia `Apuntador`)
- Modify: `backend/rutas/acceso.py`, `backend/rutas/usuarios.py`, `backend/herramientas/usuarios.py`
- Modify: `backend/servicios/usuarios.py` sólo si hace falta saber si el usuario de un intento fallido existe sin cambiar el tiempo de respuesta
- Create: `backend/tests/test_api_actividad_apuntes.py`

**Interfaces:**
- Consumes: `Apunte`, `AlmacenActividad`, `actividad()` (tarea 1).
- Produces (en `rutas/dependencias.py`): `class Apuntador` con `apuntar(tipo: str, *, trabajo: str = "", sesion: str = "", detalle: Mapping[str, object] | None = None, resultado: Resultado = "bien") -> None` (no hace nada con el control apagado; usuario de `UsuarioActual`, IP de `peticion.client.host`; obligatorio: deja subir `ServidorOcupado`) y `apuntar_sin_fallar(...) -> None` (con reintento, para las excepciones de la spec §4.1); y `ApuntadorActual = Annotated[Apuntador, Depends(apuntador)]`. Para `entrar` (sin usuario aún) un constructor que reciba el usuario explícito.

- [ ] **Step 1: Pruebas que fallan** (cliente con el control activo, fixtures de `conftest.py`): una por grupo de la spec §4 «Acceso», «Administración» y «Consola de la Pi»: `ENTRADA` con IP; `SALIDA`; `ENTRADA_FALLIDA` con usuario existente (se guarda) e inexistente (`usuario` vacío); `CUENTA_BLOQUEADA`; `CONTRASENA_CAMBIADA`; `USUARIO_ALTA`, `USUARIO_CAMBIO` (`cambios` sin valores), `USUARIO_BAJA`, `USUARIO_REACTIVADO`, `CONTRASENA_RESTABLECIDA`, `USUARIO_DESBLOQUEADO`; `CONSOLA_ADMINISTRADOR_CREADO` y `CONSOLA_CONTRASENA_PUESTA` con autor `consola`. Además `test_ninguna_contrasena_en_la_actividad` (buscar las contraseñas usadas en todo el texto de la tabla) y `test_control_apagado_no_apunta` (la tabla queda vacía).
- [ ] **Step 2:** pytest del archivo → FAIL.
- [ ] **Step 3:** Implementar `Apuntador` y llamarlo en cada ruta **antes** de responder (en entrar, después de comprobar; en administración, en la misma petición tras el cambio). `SALIDA` con `apuntar_sin_fallar`. Que `ENTRADA_FALLIDA` no cambie el tiempo de respuesta entre usuario existente e inexistente (la comprobación de existencia sale de lo que `comprobar` ya sabe; no una consulta aparte que delate por tiempo).
- [ ] **Step 4:** pytest → PASS; suite y controles.
- [ ] **Step 5:** instantánea y ledger.

### Task 3: Apuntes de archivos, descargas, consolidar, trabajos y sesiones

**Files:**
- Modify: `backend/rutas/archivos.py`, `backend/rutas/consolidacion.py`, `backend/rutas/union.py` (subidas; consolidar aplicar y deshacer; separar)
- Modify: `backend/rutas/salida.py` (`descargar`: el único punto de descarga)
- Modify: `backend/servicios/tareas.py` (`lanzar` con apunte de fin) y los 8 sitios que lo llaman (`rutas/cruce.py`, `duplicados.py`, `comparacion.py` ×2, `union.py` ×2, `limpieza.py`, `consolidacion.py`)
- Modify: `backend/servicios/sesiones.py` (aviso al retirar una sesión: borrada o caducada)
- Test: `backend/tests/test_api_actividad_apuntes.py`

**Interfaces:**
- Consumes: `Apuntador` (tarea 2), `AlmacenActividad.apuntar_con_reintento` (tarea 1).
- Produces:
  - `RegistroTareas.lanzar(sesion, funcion, etiqueta="tarea", al_terminar: Callable[[str, Any | None], None] | None = None)`: `al_terminar(resultado, valor)` se llama en el hilo al acabar con `"bien"`, `"fallo"` o `"cancelado"` y el valor devuelto (o `None`); un fallo de `al_terminar` se registra sin datos y no cambia el estado de la tarea.
  - `GestorSesiones` con un observador opcional `al_retirar: Callable[[Sesion, Literal["borrada", "caducada"]], None] | None`.

- [ ] **Step 1: Pruebas que fallan:**
  - `ARCHIVO_SUBIDO` en las tres vías de subida (archivos, base/aportaciones de consolidar, unir) con `archivo`, `filas`, `columnas`, `bytes`, `ranura`.
  - `RESULTADO_DESCARGADO` con el nombre entregado (una prueba con el cruce y otra con separar).
  - `CONSOLIDAR_APLICAR` (antes de escribir, y el segundo apunte con `celdas`, `filas`, `excluidos` y `resultado`) y `CONSOLIDAR_DESHACER`.
  - `TRABAJO_LANZADO` y `TRABAJO_TERMINADO` para cruzar, duplicados, comparar (y su copia marcada), unir (y con formato), limpiar y separar; con `resultado` `bien`, `cancelado` (cancelar una tarea) y `fallo` (una que falla).
  - `SESION_BORRADA` (Terminar y borrar; Salir; baja de la persona) y `SESION_CADUCADA` (barrido con reloj o caducidad forzada) con usuario `sistema` y el dueño en `detalle`.
  - `test_ningun_dato_del_archivo_llega_a_la_actividad` (Review Focus 1: subir un CSV con cabeceras y valores únicos conocidos, consolidar y cruzar; ninguno de esos textos aparece en la tabla `actividad`).
  - `test_consolidar_sin_apunte_no_escribe` (Review Focus 5: simular `ServidorOcupado` al apuntar → 503 `SERVIDOR_OCUPADO`, la huella del base no cambia y no hay copia «anterior»).
  - `test_subida_sin_apunte_da_503` (lo mismo con una subida: no queda archivo en la sesión).
- [ ] **Step 2:** pytest → FAIL.
- [ ] **Step 3:** Implementar. El detalle de cada trabajo: archivos de entrada por su nombre mostrado y las cifras que ya devuelven los resultados (filas, grupos, cambios…) — elige en cada sitio y no metas nombres de columna (p. ej. «columna clave» NO va). Consolidar: apunte obligatorio antes de escribir; el de resultado con `apuntar_sin_fallar`. El fin de los trabajos con `apuntar_con_reintento` (excepción de la spec §4.1).
- [ ] **Step 4:** pytest → PASS; suite y controles; ejecutar `tests\benchmark.py` (cruce de 10 000) y comparar con un cruce medido en el mismo momento sin el cambio (CLAUDE.md, «Cifras de referencia»): sin diferencia apreciable.
- [ ] **Step 5:** instantánea y ledger.

### Task 4: Consulta (API), CSV, integridad, purga y salud

**Files:**
- Create: `backend/modelos/actividad.py`, `backend/rutas/actividad.py`
- Modify: `backend/main.py` (incluir el enrutador como los demás; purga una vez al día en el barrido; `apuntes_perdidos` en `/api/salud` sólo con el control activo)
- Create: `backend/tests/test_api_actividad.py`

**Interfaces:**
- Consumes: tarea 1; `exigir_administrador`; `generacion_salida.escapar_formulas`.
- Produces: `GET /api/actividad` (query: `usuario`, `tipo`, `trabajo`, `desde`, `hasta` como fechas, `antes_de`, `limite` 1-500), respuesta `{"apuntes": [...], "siguiente": int | null}` con cada apunte `{id, fecha, usuario, nombre (actual, o vacío), ip, tipo, trabajo, sesion, detalle, resultado}`; `GET /api/actividad.csv` (mismos filtros); `GET /api/actividad/integridad` → `{integra, comprobados, desde, problema, aviso}`.

- [ ] **Step 1: Pruebas que fallan:** sólo administradores (403 a un usuario normal; 404 con el control apagado); filtros y paginación; validación (límite 0 o 501 → 422; tipo desconocido → 422); CSV: BOM, cabeceras en español, una fila por apunte, `test_csv_escapa_formulas_y_saltos` (Review Focus 4: nombres «=HYPERLINK("x")», «@SUMA(A1)», «+1», «-1», con «"», con salto de línea → texto inofensivo y una sola fila), tope (con el tope bajado por monkeypatch → 413 con «afine los filtros»), apunta `ACTIVIDAD_EXPORTADA` con los filtros; integridad íntegra y con una fila manipulada; la purga corre en el barrido (llamar a la función del barrido con reloj simulado) y no más de una vez al día; `apuntes_perdidos` en salud; el recorrido de rutas de la pieza 1 sigue en verde con las nuevas.
- [ ] **Step 2:** pytest → FAIL.
- [ ] **Step 3:** Implementar (trabajo de base de datos en `asyncio.to_thread`). Medir `verificar()` con 1 000 000 de apuntes sintéticos en una base de `tmp_path` (script en el scratchpad, no prueba): si pasa de 2 s, cachear en memoria el `id` y `hash` del último tramo comprobado y continuar desde ahí; anotar la cifra en el informe.
- [ ] **Step 4:** pytest → PASS; suite y controles.
- [ ] **Step 5:** instantánea y ledger.

### Task 5: Comando `herramientas.actividad` y `comprobar.sh`

**Files:**
- Create: `backend/herramientas/actividad.py`, `backend/tests/test_herramienta_actividad.py`
- Modify: `comprobar.sh` (y `backend/tests/test_scripts.py`)

**Interfaces:**
- Consumes: tarea 1; `herramientas.usuarios._AnalizadorEnEspanol`; carpeta de respaldos de `herramientas.respaldo`.
- Produces: `python -m herramientas.actividad verificar [--copias CARPETA]` (0 íntegra y copias que cuadran; 1 si no; avisos sin cambiar el código) y `exportar [--desde AAAA-MM-DD] [--hasta AAAA-MM-DD] [--salida ARCHIVO]` (CSV como el de la API; a la salida estándar si no hay `--salida`).

- [ ] **Step 1: Pruebas que fallan:** verificar íntegra con copias que cuadran (`usuarios-*` y `antes-de-*`); una base manipulada (1, con el `id` en el mensaje); una copia que no es prefijo (1, con su nombre); una base actual más corta que una copia (aviso, 0); base inexistente u ocupada (mensaje en español, sin traza); exportar con fechas; por subprocess `--help` en español. En `test_scripts.py`: `comprobar.sh` llama a `herramientas.actividad verificar` como `cruce` con el entorno cargado y cuenta su fallo con `if` (no lo mata el trap).
- [ ] **Step 2:** pytest → FAIL.
- [ ] **Step 3:** Implementar; abrir la base en sólo lectura (como `respaldo.py`) para no escribir en ella.
- [ ] **Step 4:** pytest → PASS; suite, controles y `bash -n comprobar.sh` en WSL.
- [ ] **Step 5:** instantánea y ledger.

### Task 6: Pantalla «Actividad»

**Files:**
- Create: `frontend/src/acceso/PantallaActividad.tsx`, `frontend/src/tipos/actividad.ts`
- Modify: `frontend/src/acceso/MenuUsuario.tsx`, `frontend/src/App.tsx`, `frontend/src/servicios/api.ts`

**Interfaces:**
- Consumes: la API de la tarea 4.

- [ ] **Step 1:** Tipos espejo de `modelos/actividad.py`; funciones de `api.ts` para listar, integridad y la URL del CSV (descarga con `descargarEntero` o enlace, como las demás).
- [ ] **Step 2:** `PantallaActividad`, con el estilo de `PantallaUsuarios` (misma estructura, tokens de color, accesibilidad): estado de integridad arriba (verde «Registro íntegro desde <fecha>» / rojo con qué hacer, spec §5), filtros (persona: lista de usuarios de `/api/usuarios`; qué: los tipos agrupados con su texto en español; trabajo; desde/hasta), tabla (fecha y hora local, persona con su nombre, equipo, qué, trabajo, archivos, resultado), «Cargar más», «Descargar CSV». Textos de cada `tipo` en un solo sitio (`tipos/actividad.ts`).
- [ ] **Step 3:** Entrada «Actividad» en el menú sólo para administradores, junto a «Usuarios»; navegación como la de «Usuarios».
- [ ] **Step 4:** `npm run verificar` y `npm run build`; recorrido a mano en el navegador con un servidor propio en el puerto 81xx (control activo, base en el scratchpad): filtros, «Cargar más», CSV, y el aviso rojo tras manipular una fila con SQL. Capturas en el informe.
- [ ] **Step 5:** instantánea y ledger.

### Task 7: Documentación

**Files:**
- Modify: `README.md` (sección «Registro de actividad»: qué se apunta y qué no, quién lo ve, cuánto dura, el CSV, la integridad y qué hacer si avisa, el comando de la Pi, que restaurar una copia devuelve el registro de entonces; tablas de pruebas; `dias_conservar_actividad` en «Configuración»)
- Modify: `CLAUDE.md` (estructura y tabla del control de usuarios con actividad; regla 4 matizada: el registro del servidor sigue sin usuarios ni archivos; el de actividad sí, por decisión de la persona usuaria, y nunca celdas ni columnas; «al añadir un endpoint o una acción que importe, apúntala»; decisiones nuevas: cadena SHA-256 en la misma base, fail-closed con sus excepciones, consolidar apuntado antes de escribir, intento fallido sin usuario inexistente, copias como ancla, esquema 2; tablas de pruebas)

- [ ] **Step 1:** Escribir ambos, con las cifras reales (pruebas, la medición de `verificar` de la tarea 4).
- [ ] **Step 2:** controles completos y `empaquetar.bat` a una carpeta del scratchpad (el .zip no lleva bases).
- [ ] **Step 3:** instantánea y ledger.

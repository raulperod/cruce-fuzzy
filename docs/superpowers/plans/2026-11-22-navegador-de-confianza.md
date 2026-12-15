# Confiar en este navegador: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objetivo:** una casilla al entrar que hace que la entrada dure 7 días fijos desde que se entra,
también con el navegador cerrado.

**Arquitectura:** columna `caduca` en `entradas` (añadida sin subir `user_version`);
`AlmacenEntradas` la usa en vez de la inactividad cuando no es nula; la ruta de entrar pone la
cookie con `Max-Age` y apunta `confianza` en `ENTRADA`; la pantalla de entrar ofrece la casilla
con los días que da `limites`.

**Tecnologías:** FastAPI, pydantic-settings, SQLite, React + TypeScript.

**Spec:** `docs/superpowers/specs/2026-11-22-navegador-de-confianza-design.md`

## Restricciones globales

* Todo en español (CLAUDE.md, «Idioma»).
* `dias_navegador_confianza = 7`, `CRUCE_DIAS_NAVEGADOR_CONFIANZA`, `ge=1`, `le=30`.
* `user_version` sigue en 3; arrancar con la base al día **no escribe** (decisión «Arrancar no
  escribe en la base»).
* Una entrada normal (sin casilla) se comporta exactamente como hoy, también la cookie (sin
  `max_age` ni `expires`).
* La cookie de confianza: `nombre_cookie()`, `path="/"`, `httponly=True`, `samesite="strict"`,
  `secure=ajustes.cookie_segura`, `max_age = dias × 86400`.
* Antes de cada commit, desde `backend/`: `.venv\Scripts\python.exe -m pytest`, `ruff check .`,
  `ruff format .`, `mypy .`; en la tarea de interfaz, además `npm run verificar` y `npm run build`
  desde `frontend/`.

## Puntos de revisión

1. **Una entrada de confianza con `ultimo_uso` de hace horas** (el portátil cerrado de noche):
   debe seguir valiendo y, al usarse, renovar `ultimo_uso` sin caducar (tarea 2:
   `test_confianza_sin_uso_durante_horas_sigue_y_se_renueva`).
2. **Volver a la versión anterior con entradas de confianza en la base**: la versión anterior
   ignora la columna; la base no debe necesitar migración inversa (tarea 1:
   `test_columna_caduca_sin_cambiar_version`, que comprueba `user_version == 3`).
3. **Entrar con la casilla en un navegador que ya traía otra entrada** (`reemplaza`): la vieja se
   cierra y la nueva es de confianza (tarea 3: `test_entrar_con_confiar_reemplaza_la_anterior`).
4. **Cambiar la contraseña desde otro navegador** corta la de confianza (tarea 3:
   `test_cambiar_contrasena_corta_la_de_confianza`).
5. **El servidor recibe `"confiar": "si"`** (texto): 422, no se entra (tarea 3:
   `test_confiar_mal_formado_da_422`).

---

### Task 1: el ajuste y la columna de la base

**Archivos:**
- Modificar: `backend/config.py` (junto a `minutos_inactividad_entrada`)
- Modificar: `backend/servicios/base_datos.py` (`_ESQUEMA` de `entradas`, `_esquema_al_dia`,
  `_preparar_esquema`)
- Pruebas: `backend/tests/test_usuarios.py` (las de versión del esquema), y la de ajustes donde ya
  se pruebe un `Field(ge=...)` de `config` (buscar `copias_antes_de_volver`)

**Interfaces:**
- Produce: `ajustes.dias_navegador_confianza: int`; tabla `entradas` con `caduca TEXT` (nulable).

- [ ] **Step 1: pruebas que fallan**

```python
def test_columna_caduca_sin_cambiar_version(tmp_path: Path) -> None:
    # Una base 3 creada con el esquema de antes (entradas sin caduca; crearla con sqlite3 a mano
    # copiando _ESQUEMA sin la columna y PRAGMA user_version = 3, más la clave de intentos):
    # abrir_base la deja con la columna, user_version sigue en 3, y las filas que había siguen.

def test_base_al_dia_con_caduca_no_escribe(tmp_path: Path) -> None:
    # Abierta una vez, una segunda apertura con otra conexión reteniendo la escritura
    # (BEGIN IMMEDIATE sin COMMIT) arranca igual: el mismo patrón que la prueba que ya existe de
    # «arrancar con la base retenida no necesita escribir».

def test_base_nueva_nace_con_caduca(tmp_path: Path) -> None:
    # PRAGMA table_info(entradas) incluye "caduca".

def test_dias_navegador_confianza_acotado() -> None:
    # Ajustes(dias_navegador_confianza=0) y =31 dan ValidationError; 7 por defecto.
```

- [ ] **Step 2:** `pytest tests/test_usuarios.py -k "caduca" -v` y la de ajustes → FALLAN.
- [ ] **Step 3: implementar**
  - `config.py`: `dias_navegador_confianza: int = Field(default=7, ge=1, le=30)`, con un
    comentario de una línea (plazo fijo desde que se entra con la casilla).
  - `_ESQUEMA`: `caduca TEXT` al final de `entradas`.
  - `_esquema_al_dia`: además, `"caduca"` en `PRAGMA table_info(entradas)`.
  - `_preparar_esquema`, después de ejecutar `_ESQUEMA` y antes de marcar la versión: si la tabla
    no tiene la columna, `ALTER TABLE entradas ADD COLUMN caduca TEXT`. Docstring: por qué sin
    subir la versión (spec §3.2).
- [ ] **Step 4:** las mismas → PASAN; suite, ruff, mypy.
- [ ] **Step 5: commit** `Entradas: columna caduca y ajuste dias_navegador_confianza`.

---

### Task 2: las entradas de confianza

**Archivos:**
- Modificar: `backend/servicios/entradas.py` (`abrir`, `validar`, `_borrar_si_caducada`,
  `barrer`, docstring del módulo)
- Pruebas: `backend/tests/test_entradas.py`

**Interfaces:**
- Consume: la columna de la tarea 1.
- Produce: `AlmacenEntradas.abrir(usuario, sello=None, *, reemplaza=None, al_escribir=None,
  confianza: bool = False) -> str`. Lo demás, mismas firmas.

La regla de «vigente», en SQL, sirve en `validar`, en la renovación y en `barrer`:

```sql
(caduca IS NULL AND ultimo_uso > :limite) OR (caduca IS NOT NULL AND caduca > :ahora)
```

(`:limite` = ahora − `minutos_inactividad_entrada`; las dos fechas en `iso_utc`). En
`validar`, leer también `caduca` y decidir con la misma regla en Python antes de renovar; la
renovación (`UPDATE ... SET ultimo_uso`) cambia su condición `ultimo_uso > limite` por la regla
de vigente, y el `SELECT 1` de después también. Caducada → `_borrar_si_caducada` con la regla
negada.

- [ ] **Step 1: pruebas que fallan** (con el `reloj` falso del archivo)

```python
def test_confianza_vale_siete_dias_sin_uso(entradas, reloj) -> None:
    codigo = entradas.abrir("ana", confianza=True)
    reloj.avanzar(timedelta(days=7) - timedelta(seconds=1))   # usar el método que tenga RelojFalso
    assert entradas.validar(codigo) == "ana"

def test_confianza_caduca_justo_a_los_siete_dias(entradas, reloj) -> None:
    codigo = entradas.abrir("ana", confianza=True)
    reloj.avanzar(timedelta(days=7))
    assert entradas.validar(codigo) is None
    # y la fila ya no está

def test_confianza_sin_uso_durante_horas_sigue_y_se_renueva(entradas, conexion, reloj) -> None:
    codigo = entradas.abrir("ana", confianza=True)
    reloj.avanzar(timedelta(hours=10))
    assert entradas.validar(codigo) == "ana"
    assert ultimo_uso(conexion, codigo) == iso_utc(reloj())

def test_sin_confianza_sigue_en_30_minutos(entradas, reloj) -> None:
    # abrir sin confianza; a los 30 minutos sin uso, None (como test_caduca_a_los_30_minutos_sin_uso)

def test_barrer_borra_las_dos_clases(entradas, reloj) -> None:
    # una normal de hace 31 min y una de confianza de hace 7 días: barrer devuelve 2;
    # una de confianza de hace 6 días se queda.

def test_cerrar_de_cierra_tambien_las_de_confianza(entradas) -> None:
    # dos de ana (una de confianza) y cerrar_de("ana") devuelve 2
```

- [ ] **Step 2:** `pytest tests/test_entradas.py -v` → FALLAN las nuevas.
- [ ] **Step 3: implementar** lo de *Interfaces*; `abrir` escribe `caduca = iso_utc(ahora +
  timedelta(days=ajustes.dias_navegador_confianza))` o `NULL` en los dos `INSERT`. Docstring del
  módulo: un párrafo sobre la entrada de confianza (plazo fijo, sin inactividad).
- [ ] **Step 4:** `pytest tests/test_entradas.py tests/test_usuarios.py -v` → PASAN; suite, ruff,
  mypy.
- [ ] **Step 5: commit** `Entradas: las de confianza valen 7 días desde que se abren`.

---

### Task 3: entrar con la casilla

**Archivos:**
- Modificar: `backend/modelos/acceso.py` (`SolicitudEntrar`, `LimitesAcceso`)
- Modificar: `backend/rutas/acceso.py` (`_poner_cookie`, `entrar`, `_limites`)
- Modificar: `backend/servicios/actividad.py` (`CLAVES_DETALLE["ENTRADA"]`, `_CIFRAS`)
- Pruebas: `backend/tests/test_api_acceso.py`, `backend/tests/test_api_actividad_apuntes.py`

**Interfaces:**
- Consume: `AlmacenEntradas.abrir(..., confianza=...)` de la tarea 2.
- Produce: `SolicitudEntrar.confiar: bool = False`; `LimitesAcceso.dias_navegador_confianza:
  int`; `_poner_cookie(respuesta, codigo, *, confianza: bool) -> None`; el apunte `ENTRADA` con
  `detalle={"confianza": 0|1}`; `"confianza"` en `_CIFRAS`.

- [ ] **Step 1: pruebas que fallan**

```python
def test_entrar_con_confiar_pone_cookie_de_siete_dias(...) -> None:
    # Con cookie_segura activada como en las pruebas de __Host-: la cabecera Set-Cookie de
    # entrar con {"confiar": true} lleva "Max-Age=604800", "__Host-", "HttpOnly", "Secure",
    # "SameSite=strict" y "Path=/".

def test_entrar_sin_confiar_no_lleva_max_age(...) -> None:
    # Set-Cookie sin "Max-Age" ni "expires".

def test_entrar_con_confiar_reemplaza_la_anterior(...) -> None:
    # Entrar sin casilla, luego con casilla en el mismo cliente: en la base queda una sola
    # entrada de ana, con caduca no nula.

def test_cambiar_contrasena_corta_la_de_confianza(...) -> None:
    # Dos clientes de ana, el primero con confiar; el segundo cambia la contraseña; el primero
    # recibe 401 en /api/acceso/yo.

def test_confiar_mal_formado_da_422(...) -> None:
    # {"usuario": "ana", "contrasena": ..., "confiar": "si"} → 422 y sin Set-Cookie.

def test_limites_traen_los_dias_de_confianza(...) -> None:
    # limites.dias_navegador_confianza == 7 con el control activado y también apagado.
```

En `test_api_actividad_apuntes.py`:

```python
def test_entrada_apunta_si_es_de_confianza(...) -> None:
    # Dos entradas, con y sin casilla: sus ENTRADA llevan detalle {"confianza": 1} y {"confianza": 0}.

def test_sin_apunte_no_se_entra_tampoco_con_confiar(...) -> None:
    # Como la prueba que ya existe de ENTRADA sin apunte (503 y sin cookie), con confiar=True.
```

- [ ] **Step 2:** `pytest tests/test_api_acceso.py tests/test_api_actividad_apuntes.py -k
  "confia or limites" -v` → FALLAN.
- [ ] **Step 3: implementar**: el campo y el límite en los modelos; `_poner_cookie` con
  `max_age` sólo si `confianza` (y su comentario actualizado); `entrar` pasa `confianza=
  solicitud.confiar` a `abrir` y `detalle={"confianza": int(solicitud.confiar)}` a
  `apuntador.en_transaccion("ENTRADA", ...)`; `_limites()` añade el ajuste; `CLAVES_DETALLE
  ["ENTRADA"] = frozenset({"confianza"})` y `"confianza"` en `_CIFRAS`. Las pruebas de
  `test_actividad.py` que fijan las claves de `ENTRADA` (si alguna lo hace) se ajustan.
- [ ] **Step 4:** las mismas → PASAN; la suite entera (el recorrido de rutas de
  `test_api_acceso.py` debe seguir en verde), ruff, mypy.
- [ ] **Step 5: commit** `Acceso: entrar con «Confiar en este navegador»`.

---

### Task 4: la casilla en la pantalla de entrar

**Archivos:**
- Modificar: `frontend/src/acceso/PantallaEntrar.tsx`
- Modificar: los tipos de `SolicitudEntrar` y `LimitesAcceso` (donde estén: `servicios/api.ts`
  o `tipos/`)
- Modificar: `frontend/src/acceso/PantallaActividad.tsx` (el `switch` del detalle) y
  `ORDEN_CLAVES`

**Interfaces:**
- Consume: `confiar` y `limites.dias_navegador_confianza` de la tarea 3.

- [ ] **Step 1: implementar**
  - Casilla desmarcada bajo la contraseña: etiqueta «Confiar en este navegador durante {N} días»
    y, debajo, «No la marque en una computadora compartida. "Salir" la quita.» (clase `pie`).
    `N` = `limites.dias_navegador_confianza`; si todavía no hay `limites`, no se muestra.
    `apiAcceso.entrar({ usuario, contrasena, confiar })`.
  - `PantallaActividad`: `case "confianza"`: con 1, «en un navegador de confianza»; con 0, nada.
- [ ] **Step 2:** `npm run verificar` y `npm run build` → verdes.
- [ ] **Step 3: comprobar en el navegador** con un servidor de prueba con el control activado y
  `CRUCE_COOKIE_SEGURA=false` (los datos en una carpeta del scratchpad: `CRUCE_DIRECTORIO_DATOS`
  y `CRUCE_DIRECTORIO_TEMPORAL`; el primer administrador con `herramientas.usuarios`, como en el
  README): la casilla aparece con «7 días»; entrar con ella → la cookie lleva `Max-Age`
  (`document.cookie` no la ve por `HttpOnly`: mirarla en la respuesta de red); el registro de
  actividad muestra «en un navegador de confianza»; sin la casilla, la cookie no lleva
  `Max-Age`. Consola sin errores ni violaciones de la CSP. Cerrar el navegador de verdad no se
  puede simular en el panel: lo prueba el `Max-Age` de la cookie y la tarea 3.
- [ ] **Step 4: commit** `Entrar: casilla «Confiar en este navegador»`.

---

### Task 5: documentación

**Archivos:** `CLAUDE.md`, `README.md`

- [ ] **Step 1:** CLAUDE.md: la fila «Entrada por inactividad de 30 minutos, sin duración
  máxima» gana la excepción (casilla, plazo fijo y no deslizante, la columna `caduca` sin subir
  `user_version` y por qué, `confianza` en el apunte); una fila en la tabla de ajustes
  (`dias_navegador_confianza`, `7`, 1-30); las cifras de pruebas y lo que cubren
  `test_entradas.py`, `test_api_acceso.py`, `test_api_actividad_apuntes.py`, `test_usuarios.py`
  (con el `cuentas.py` del scratchpad, o recontando con `pytest --co -q`), en los dos sitios.
- [ ] **Step 2:** README: `CRUCE_DIAS_NAVEGADOR_CONFIANZA` en «Configuración»; la casilla en
  «Servidor con usuarios»; junto a «Session Duration: 24 hours», cómo subirla a una semana en
  Access y que eso alarga la puerta de Cloudflare para todos (decisión de quien administra).
- [ ] **Step 3:** `pytest tests/test_scripts.py` (vigila los `.md`), suite, ruff, mypy, `npm run
  verificar`; commit `Documentación de «Confiar en este navegador»`.

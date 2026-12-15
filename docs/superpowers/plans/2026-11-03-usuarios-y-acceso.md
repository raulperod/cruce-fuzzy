# Usuarios y acceso — plan de implementación

> **Para agentes:** SUB-HABILIDAD OBLIGATORIA: usar superpowers:subagent-driven-development
> (recomendada) o superpowers:executing-plans para ejecutar este plan tarea a tarea. Los
> pasos usan casillas (`- [ ]`) para seguir el avance.

**Objetivo:** usuarios con contraseña, entradas guardadas en el servidor, un
administrador que gestiona a los demás desde la aplicación y sesiones de trabajo
que sólo ve su propietario, activables con `CRUCE_AUTENTICACION_ACTIVADA` sin
cambiar nada cuando están apagadas.

**Arquitectura:**
- **Motor:** `servicios/usuarios.py` (usuarios, scrypt, bloqueo, nunca sin
  administrador) y `servicios/entradas.py` (códigos de entrada con caducidad por
  inactividad), sobre una base SQLite en `ajustes.directorio_datos`.
- **Control:** `verificar_acceso` (punto único) comprueba la cookie
  `cruce_entrada`; `obtener_sesion` exige que la sesión de trabajo sea de quien
  la pide.
- **Rutas:** `rutas/acceso.py` (entrar, salir, quién soy, cambiar contraseña) y
  `rutas/usuarios.py` (administración); un comando
  `herramientas/usuarios.py` para el primer administrador.
- **Interfaz:** pantallas de entrar, cambiar la contraseña y usuarios en
  `frontend/src/acceso/`.

**Tecnologías:** FastAPI, pydantic v2, `sqlite3`, `hashlib.scrypt`, `secrets`,
`hmac` (biblioteca estándar: **sin dependencias nuevas**), React 18 + TS +
Tailwind v4.

**Especificación:** [docs/superpowers/specs/2026-11-03-usuarios-y-acceso-design.md](../specs/2026-11-03-usuarios-y-acceso-design.md)

**El proyecto no es un repositorio git.** Antes de empezar, respaldo con
`empaquetar.ps1`; el avance se apunta en el registro del scratchpad. Donde el
formato diría «commit», se apunta la tarea en el registro.

## Restricciones globales

- **Idioma:** todo en español; mensajes para personal no técnico.
- **Capas:** `servicios/` no importa FastAPI; rutas finas; constantes sólo en
  `config.py`.
- **Ajustes nuevos** (`config.py`, con su `CRUCE_…`): `directorio_datos: Path`
  (por defecto `backend/datos`, junto a `config.py`; permanente, nunca la
  temporal), `cookie_segura = True`, `minutos_inactividad_entrada = 30`,
  `segundos_renovar_entrada = 60`, `intentos_antes_de_bloquear = 5`,
  `minutos_bloqueo = 15`, `scrypt_n = 2**14`, `scrypt_r = 8`, `scrypt_p = 1`,
  `longitud_minima_contrasena = 10`. `autenticacion_activada` sigue `False`.
- **Contraseñas:** 10-128 caracteres, distinta del usuario; scrypt con sal de 16
  bytes; nunca en claro; comparación con `hmac.compare_digest`.
- **Usuario:** 3-40 de `[a-z0-9._-]`, guardado en minúsculas; al entrar se
  quitan espacios de los extremos y se pasa a minúsculas.
- **Mensaje único de fallo:** «Usuario o contraseña incorrectos» para
  inexistente, errónea y desactivado (con scrypt de relleno si no existe).
- **Cookie:** `cruce_entrada`, `HttpOnly`, `SameSite=Strict`, `Path=/`, sin
  `Max-Age`, `Secure` si `ajustes.cookie_segura`. En la base sólo la huella
  SHA-256 del código.
- **Registros:** sólo cifras; ni nombres de usuario ni contraseñas.
- **Con el control apagado** la aplicación se comporta exactamente como hoy: la
  suite existente debe seguir pasando sin tocarla.
- **Al terminar cada tarea:** pytest, ruff (check y format) y mypy en el backend;
  `npm run verificar` y `npm run build` si tocó la interfaz. Temporales en
  `tmp_path` o carpetas propias, **nunca** `%TEMP%\cruce_fuzzy`.

## Puntos de revisión

1. **Peticiones simultáneas de la misma persona** (la interfaz sondea cada medio
   segundo mientras sube archivos): la base SQLite no da «database is locked» ni
   pierde renovaciones. Prueba en la tarea 2 con varios hilos validando y
   renovando a la vez.
2. **Usuario escrito con mayúsculas o espacios al entrar** («  Ana »): entra
   como `ana`. Prueba en la tarea 1 (`comprobar`) y en la 3 (`/entrar`).
3. **Reinicio del servidor:** las entradas siguen valiendo (están en la base),
   pero las sesiones de trabajo no (viven en memoria): la persona sigue dentro y
   la interfaz trata la sesión perdida como hoy. Prueba en la tarea 2 (otro
   `AlmacenEntradas` sobre la misma base valida el código) y en la 3.
4. **Desactivar a alguien con trabajo en marcha:** además de cortar sus
   entradas, se eliminan sus sesiones de trabajo (como al salir), para que sus
   archivos no queden en el servidor hasta caducar. Prueba en la tarea 4.
   (Ruling del plan: la spec dice que desactivar corta las entradas; borrar
   también las sesiones es la consecuencia coherente con «Salir».)
5. **La descarga de un resultado** (enlace que abre el navegador): con la cookie
   `SameSite=Strict` y el control activado sigue funcionando desde la propia
   aplicación. Prueba en la tarea 3 (descarga con cookie → 200; sin cookie →
   401) y comprobación en el navegador en la tarea 6.

---

### Tarea 1: el motor de usuarios

**Archivos:**
- Crear: `backend/servicios/base_datos.py`, `backend/servicios/usuarios.py`
- Modificar: `backend/config.py` (ajustes nuevos), `backend/errores.py`
- Pruebas: `backend/tests/test_usuarios.py`

**Interfaces:**
- Produce:
  - `abrir_base(ruta: Path) -> sqlite3.Connection` en `base_datos.py`:
    `check_same_thread=False`, `journal_mode=WAL`, `busy_timeout` de 5 s, crea
    la carpeta y las tablas `usuarios` y `entradas` si no existen (el esquema
    de ambas vive aquí; `entradas` la usa la tarea 2).
  - `Usuario` (dataclass, sin el hash): `usuario, nombre, papel: Literal["administrador","usuario"], activo, debe_cambiar, bloqueado_hasta: datetime | None, creado, ultimo_acceso: datetime | None`.
  - `AlmacenUsuarios(conexion, cerrojo: threading.Lock, reloj: Callable[[], datetime] = ahora_utc)`
    con los métodos de la spec §3.3: `hay_administrador`, `crear`, `comprobar`,
    `cambiar_contrasena`, `restablecer -> str`, `poner_contrasena`, `modificar`,
    `desbloquear`, `listar`, `obtener`.
  - `contrasena_temporal() -> str` (14 caracteres, alfabeto sin `0 O 1 l I`).
  - Errores (`errores.py`): `CredencialesIncorrectas` (401), `CuentaBloqueada`
    (403, mensaje con los minutos que quedan), `UsuarioYaExiste` (409),
    `UltimoAdministrador` (409), `ContrasenaNoValida` (422, código
    `CONTRASENA_NO_VALIDA`, el mensaje dice qué regla falla), `UsuarioNoValido`
    (422, `USUARIO_NO_VALIDO`), y para la tarea 3: `NoAutenticado` (401), `CambioDeContrasenaPendiente`
    (403), `AccesoDenegado` (403), `OrigenNoPermitido` (403),
    `SinAdministrador` (503).

- [ ] **Paso 1: pruebas que fallan** (`tests/test_usuarios.py`, base en `tmp_path`, reloj falso)
  - `test_reglas_de_usuario`: «ab», «a b», «ña», 41 caracteres → error; «Ana.Lopez» se guarda `ana.lopez`.
  - `test_reglas_de_contrasena`: 9 caracteres y la igual al usuario (`Ana.Lopez` / `ana.lopez`) → `ContrasenaNoValida`; 10 vale; 129 no.
  - `test_la_contrasena_no_se_guarda_en_claro`: los bytes del archivo de la base no contienen la contraseña.
  - `test_comprobar_da_el_mismo_error`: errónea, inexistente y desactivado → `CredencialesIncorrectas` con el mismo mensaje.
  - `test_comprobar_normaliza_el_usuario` (punto de revisión 2): «  ANA.lopez » entra.
  - `test_bloqueo`: 5 fallos → `CuentaBloqueada`; la correcta tampoco entra; a los 15 min (reloj) sí; un acierto pone los fallos a 0; `desbloquear` lo quita.
  - `test_nunca_sin_administrador`: con uno, desactivarlo o quitarle el papel → `UltimoAdministrador`; con dos, sí.
  - `test_restablecer`: devuelve una temporal de 14 caracteres que entra y marca `debe_cambiar`.
  - `test_cambiar_contrasena_pide_la_actual` y quita `debe_cambiar`.
  - `test_usuario_duplicado_sin_distinguir_mayusculas`.
  - `test_contrasena_temporal_sin_confundibles` (200 generadas).
- [ ] **Paso 2: ejecutarlas** — esperado: fallan al importar.
- [ ] **Paso 3: implementar.** Hash `scrypt$n$r$p$sal_b64$hash_b64` (dklen 32,
  `maxmem` suficiente para `n`); scrypt de relleno con un hash fijo calculado
  una vez. Cada escritura bajo el cerrojo y en una transacción; «nunca sin
  administrador» se comprueba dentro de la misma transacción.
- [ ] **Paso 4: ejecutarlas** — esperado: pasan.
- [ ] **Paso 5: registro** — pytest, ruff, mypy; apuntar la tarea.

### Tarea 2: las entradas

**Archivos:**
- Crear: `backend/servicios/entradas.py`
- Pruebas: `backend/tests/test_entradas.py`

**Interfaces:**
- Consume: `abrir_base`, el cerrojo y el reloj de la tarea 1.
- Produce: `AlmacenEntradas(conexion, cerrojo, reloj=ahora_utc)` con
  `abrir(usuario) -> str`, `validar(codigo) -> str | None`, `cerrar(codigo)`,
  `cerrar_de(usuario, salvo: str | None = None) -> int`, `barrer() -> int`
  (spec §4.1). Caducidad y renovación con `ajustes.minutos_inactividad_entrada`
  y `ajustes.segundos_renovar_entrada`.

- [ ] **Paso 1: pruebas que fallan**
  - `test_caduca_a_los_30_minutos_sin_uso` (reloj falso): a 29 min vale y renueva; 31 min tras el último uso, `None`.
  - `test_renovar_dentro_del_minuto_no_escribe`: dos `validar` a 10 s → una sola escritura (contar con un reloj y leer `ultimo_uso`).
  - `test_solo_se_guarda_la_huella`: el código no aparece en la base; su SHA-256 sí.
  - `test_cerrar_y_cerrar_de` (con y sin `salvo`), `test_barrer`.
  - `test_otro_almacen_sobre_la_misma_base_valida` (punto de revisión 3).
  - `test_validar_desde_varios_hilos` (punto de revisión 1): 8 hilos × 50 `validar`/`abrir` sin excepción y con `ultimo_uso` final coherente.
- [ ] **Paso 2: ejecutarlas** — esperado: fallan al importar.
- [ ] **Paso 3: implementar.**
- [ ] **Paso 4: ejecutarlas** — esperado: pasan.
- [ ] **Paso 5: registro** — pytest, ruff, mypy; apuntar la tarea.

### Tarea 3: el control de acceso y las rutas de acceso

**Archivos:**
- Crear: `backend/rutas/acceso.py`, `backend/modelos/acceso.py`
- Modificar: `backend/rutas/dependencias.py`, `backend/main.py`, `backend/servicios/sesiones.py`, `backend/rutas/general.py` (crear sesión con propietario), `backend/errores.py` (quitar `AutenticacionNoImplementada`)
- Pruebas: `backend/tests/test_api_acceso.py` (y ajustar la prueba existente del 501, si la hay)

**Interfaces:**
- Consume: tareas 1 y 2.
- Produce:
  - Un único `AlmacenUsuarios` y `AlmacenEntradas` del proceso, creados al
    arrancar (`lifespan`) sobre `ajustes.directorio_datos / "usuarios.sqlite3"`
    sólo si el control está activado; accesibles para rutas y pruebas (p. ej.
    `servicios/acceso.py: almacenes() -> tuple[AlmacenUsuarios, AlmacenEntradas]`).
  - `verificar_acceso(peticion: Request) -> Usuario | None` con las reglas de
    spec §4.2 (orden: sin administrador → 503; cookie → 401; desactivado → 401;
    `debe_cambiar` fuera de `/api/acceso/` → 403; `Origin` ajeno en un método
    que cambia algo → 403). `UsuarioActual = Annotated[Usuario | None, Depends(verificar_acceso)]`.
  - `Sesion.propietario: str | None`; `GestorSesiones.crear(propietario: str | None = None)`;
    `GestorSesiones.eliminar_de(propietario: str) -> int`; `obtener_sesion`
    depende de `UsuarioActual` y responde `SesionNoEncontrada` si no es suya.
  - `rutas/acceso.py`: `POST /api/acceso/entrar`, `POST /api/acceso/salir`,
    `GET /api/acceso/yo`, `POST /api/acceso/contrasena` (spec §5). El
    enrutador se incluye **sin** la dependencia global; `entrar` y `yo` no
    exigen entrada (`yo` responde 401 si el control está activo y no la hay);
    `salir` y `contrasena` usan `UsuarioActual`. `GET /api/salud` queda fuera
    del control (sacarlo a su propio enrutador o excluirlo en `verificar_acceso`).
  - `YoRespuesta(autenticacion: bool, usuario: str | None, nombre: str | None, papel: str | None, debe_cambiar: bool)`.

- [ ] **Paso 1: pruebas que fallan** (`TestClient`; un fixture activa el control, pone `cookie_segura=False`, `directorio_datos` y `gestor.raiz` en `tmp_path`, y crea un administrador y un usuario con el motor)
  - `test_sin_administrador_responde_503_en_todo`.
  - `test_entrar_yo_salir`: la cookie con `HttpOnly` y `SameSite=Strict` y sin `Secure`; con `cookie_segura=True`, con `Secure`; tras salir, `yo` → 401.
  - `test_entrar_normaliza_el_usuario` (punto 2).
  - `test_todas_las_rutas_exigen_entrada`: recorre `app.routes` con prefijo `/api` (salvo `entrar`, `yo` y `salud`), sustituye los parámetros de ruta por valores válidos de forma, y cada una responde 401 sin cookie.
  - `test_la_sesion_de_otra_persona_no_existe`: A crea una sesión y sube un archivo; B recibe 404 al usarla y al pedir una descarga de A.
  - `test_descarga_con_y_sin_entrada` (punto 5).
  - `test_debe_cambiar_bloquea_todo_salvo_acceso` y, tras `/contrasena`, entra.
  - `test_cambiar_contrasena_cierra_las_otras_entradas`.
  - `test_origen_ajeno_en_un_post` → 403; mismo origen y sin `Origin` → bien.
  - `test_salir_elimina_las_sesiones_de_trabajo`.
  - `test_tras_reiniciar_sigue_dentro_pero_la_sesion_no` (punto 3): se rehacen los almacenes sobre la misma base y se vacía `gestor`; `yo` → 200 y la sesión vieja → 404.
  - `test_registros_sin_nombres` (`caplog`).
  - `test_control_apagado_como_hoy`: sin activar, `yo` → `autenticacion: false` y crear sesión funciona sin cookie.
- [ ] **Paso 2: ejecutarlas** — esperado: fallan (404 en `/api/acceso/...` o 501).
- [ ] **Paso 3: implementar** siguiendo las interfaces; el «propio origen» es
  `esquema://host` de la petición (con `X-Forwarded-Proto` si lo pone un proxy
  de confianza no se considera aún: pieza 2).
- [ ] **Paso 4: ejecutarlas** y la **suite completa** — esperado: todo pasa.
- [ ] **Paso 5: registro** — ruff, mypy; repasar la lista de seguridad de CLAUDE.md; apuntar la tarea.

### Tarea 4: la administración de usuarios

**Archivos:**
- Crear: `backend/rutas/usuarios.py`
- Modificar: `backend/modelos/acceso.py`, `backend/main.py`
- Pruebas: `backend/tests/test_api_usuarios.py`

**Interfaces:**
- Consume: tareas 1-3 (`UsuarioActual`, almacenes, `gestor.eliminar_de`).
- Produce: `GET/POST /api/usuarios`, `PATCH /api/usuarios/{usuario}`,
  `POST /api/usuarios/{usuario}/restablecer`, `POST /api/usuarios/{usuario}/desbloquear`
  (spec §5); un `AdministradorActual` que da 403 `AccesoDenegado` a quien no es
  administrador; con el control apagado, 404. `UsuarioListado(usuario, nombre,
  papel, activo, bloqueado_hasta, ultimo_acceso)`; el alta y el
  restablecimiento devuelven `{usuario, contrasena_temporal}`.

- [ ] **Paso 1: pruebas que fallan**
  - `test_solo_administradores` (403 para un usuario; 404 con el control apagado).
  - `test_alta_con_temporal_propuesta_y_escrita`: la temporal entra y obliga a cambiarla; duplicado → 409.
  - `test_restablecer_corta_las_entradas_de_esa_persona`.
  - `test_desactivar_corta_y_elimina_sus_sesiones` (punto de revisión 4); reactivar vuelve a dejar entrar.
  - `test_ultimo_administrador` → 409, también sobre sí mismo.
  - `test_desbloquear`.
  - `test_validacion` (papel fuera de la lista, usuario con espacios, nombre de 81) → 422 con el envoltorio.
- [ ] **Paso 2: ejecutarlas** — esperado: 404.
- [ ] **Paso 3: implementar.**
- [ ] **Paso 4: ejecutarlas** y la suite completa — esperado: pasan.
- [ ] **Paso 5: registro** — ruff, mypy; apuntar la tarea.

### Tarea 5: el comando y el empaquetado

**Archivos:**
- Crear: `backend/herramientas/__init__.py`, `backend/herramientas/usuarios.py`
- Modificar: `empaquetar.ps1` (excluir `backend/datos`)
- Pruebas: `backend/tests/test_herramienta_usuarios.py`

**Interfaces:**
- Consume: la tarea 1.
- Produce: `python -m herramientas.usuarios crear-administrador [--usuario U] [--nombre N]`
  y `python -m herramientas.usuarios poner-contrasena <usuario>` (spec §6);
  funciones `crear_administrador(usuario, nombre, contrasena, ruta_base) -> None`
  y `poner_contrasena(usuario, contrasena, ruta_base) -> None` (desbloquea y no
  marca `debe_cambiar`); `main(argv: list[str]) -> int`.

- [ ] **Paso 1: pruebas que fallan**: crear el administrador (y que entra);
  repetirlo con el mismo usuario → código de salida ≠ 0 y mensaje en español;
  `poner-contrasena` desbloquea y cambia; con `getpass` sustituido por
  monkeypatch, `main` pide dos veces y rechaza si no coinciden.
- [ ] **Paso 2-4:** ejecutar (fallan), implementar con `argparse` y `getpass`, ejecutar (pasan).
- [ ] **Paso 5: empaquetado:** `empaquetar.ps1` excluye `backend\datos`;
  comprobar creando un archivo de prueba en esa carpeta, empaquetando y
  viendo que no está en el `.zip` (borrar el archivo de prueba después).
- [ ] **Paso 6: registro** — pytest, ruff, mypy; apuntar la tarea.

### Tarea 6: la interfaz

**Archivos:**
- Crear: `frontend/src/acceso/PantallaEntrar.tsx`, `CambiarContrasena.tsx`,
  `PantallaUsuarios.tsx`, `estado/acceso.ts` (si hace falta), `tipos/acceso.ts`
- Modificar: `frontend/src/servicios/api.ts` (`apiAcceso`, `apiUsuarios`, trato
  central del 401), `frontend/src/App.tsx` (arranque, cabecera, «Salir»),
  `frontend/src/componentes/useSondeo.ts` (dejar de preguntar ante 401)

**Interfaces:**
- Consume: las rutas de las tareas 3 y 4.
- Produce: lo de spec §8.

- [ ] **Paso 1: tipos y cliente** — espejo de `modelos/acceso.py`; en `api.ts`,
  un 401 `NO_AUTENTICADO` avisa a quien escuche (p. ej. un evento o una
  función registrada por `App.tsx`) sin perder el `ErrorApi` para el que llamó.
- [ ] **Paso 2: arranque y pantallas** según spec §8: `yo` antes de nada;
  «Entrar» (con el mensaje de bloqueo), «Cambiar la contraseña» obligada y
  voluntaria, pantalla de `SIN_ADMINISTRADOR`; la entrada caducada vuelve a
  «Entrar» con «Su entrada caducó; vuelva a entrar» y conserva el estado si
  vuelve la misma persona (si es otra, borra el `sessionStorage` de todas las
  tareas antes de mostrar nada; guardar el usuario de la última entrada en
  `sessionStorage` para saberlo).
- [ ] **Paso 3: cabecera y «Salir»** — nombre, menú, «Usuarios» para
  administradores; «Salir» con el diálogo de trabajo sin descargar
  (`trabajoPendiente` de todas las tareas), `POST /api/acceso/salir`, borrar el
  `sessionStorage` de todas las tareas y volver a «Entrar».
- [ ] **Paso 4: pantalla «Usuarios»** según spec §8 (temporal mostrada una vez
  con «Copiar»; confirmaciones; acciones no permitidas desactivadas con su
  motivo visible).
- [ ] **Paso 5: verificar** — `npm run verificar` y `npm run build` sin errores.
- [ ] **Paso 6: navegador** — servidor de prueba propio (puerto 81xx; control
  activado, `cookie_segura=False`, `minutos_inactividad_entrada` corto para la
  caducidad, `directorio_datos` y temporales en carpetas propias); crear el
  administrador con el comando; recorrer: entrar, alta de una persona,
  cambio obligado, una tarea con descarga (punto 5), caducidad, «Salir» con
  trabajo sin descargar, dos personas en dos pestañas privadas sin verse el
  trabajo, y que con el control apagado todo sea como hoy. Parar el servidor,
  borrar las carpetas y dejar `dist` limpio.
- [ ] **Paso 7: registro** — apuntar la tarea.

### Tarea 7: documentación y entrega

**Archivos:**
- Modificar: `README.md`, `CLAUDE.md`

- [ ] **Paso 1: README** — apartado «Servidor con usuarios» (spec §10).
- [ ] **Paso 2: CLAUDE.md** — estructura (`acceso/`, `herramientas/`), regla 9
  implementada (y la prueba que recorre las rutas), decisiones nuevas de la spec
  §10, la configuración nueva, y las tablas de pruebas (iguales en README y
  CLAUDE.md) con las cifras reales.
- [ ] **Paso 3: control final** — pytest completo sin avisos, ruff, mypy,
  `npm run verificar`, `npm run build`, `test_scripts.py`.
- [ ] **Paso 4: revisión final** — un revisor nuevo con el modelo más capaz,
  con este plan, la spec y los puntos de revisión; sin usar `%TEMP%\cruce_fuzzy`.
- [ ] **Paso 5: entrega** — `empaquetar.ps1` y verificar el zip (sin carpetas
  excluidas, sin `backend/datos`, sin ejemplos en `dist`).

# Usuarios y acceso — especificación

Pieza 1 de 4 del paso a **servidor de la oficina en una Raspberry Pi 5**.
Fecha: 3 de noviembre de 2026. Enfoque aprobado: cookie de sesión guardada en el
servidor.

Las otras piezas, cada una con su propia especificación más adelante:
2. despliegue en la Raspberry (`iniciar.sh`, servicio, HTTPS con certificado
   propio, bloqueado para ARM, carpeta temporal en disco, medición);
3. registro de actividad (quién hizo qué, sin datos);
4. dos colas de tareas.

---

## 1. Para qué

Varias personas usarán la aplicación desde el navegador de sus PCs, contra una
Raspberry Pi siempre encendida en la red de la oficina. Los archivos son datos
sensibles. Hoy la aplicación no pide contraseña (`verificar_acceso` está vacío)
y una sesión de trabajo se abre con sólo conocer su código.

Éxito: nadie entra sin su usuario y contraseña; cada persona sólo ve su propio
trabajo; un administrador da altas y bajas desde la aplicación; «Salir», una
baja o un restablecimiento cortan el acceso al momento; y en un PC personal
(`iniciar.bat`) todo sigue como hoy.

### Lo que dijo la persona usuaria / lo que se supone

| Decidido por la persona usuaria | |
|---|---|
| Uso | Servidor de la oficina; varias personas desde sus PCs |
| Acceso | **Un usuario por persona**, con contraseña |
| Cifrado | HTTPS con certificado propio (pieza 2) |
| Administración | **Desde la aplicación web**, con un papel de administrador |
| Registro | Quién hizo qué, sin datos (pieza 3) |
| Duración de la entrada | **Sólo por inactividad**: 30 minutos sin usarla |
| Primer administrador | **Comando en la Raspberry**; sin él, nadie entra |
| Mecanismo | **Opción 1**: cookie con un código guardado (su huella) en el servidor |
| Reglas de usuarios (parte 1), encaje en el servidor (parte 2), interfaz y pruebas (parte 3) | Aprobadas tal como se presentaron |

Supuestos (no corregidos al presentarlos): en un PC personal la aplicación
funciona sin usuarios; las contraseñas se guardan con scrypt de la biblioteca
estándar; cada persona sólo ve su trabajo y nadie el de otra.

## 2. Alcance

Dentro: usuarios, entradas, administración, cambio de contraseña, propiedad de
las sesiones de trabajo, el comando de la Raspberry, la interfaz de todo ello,
la exclusión de la carpeta de datos al empaquetar, pruebas y documentación.

Fuera (otras piezas o YAGNI):

* HTTPS, servicio y despliegue (pieza 2). Esta pieza se prueba con HTTP en
  local; la cookie lleva `Secure` según un ajuste (§4.3).
* El registro de actividad por usuario (pieza 3). Aquí sólo los registros del
  servidor con cifras.
* Recuperar la contraseña por correo, entrar con la cuenta del dominio, doble
  factor, tope de intentos por dirección IP, tope de sesiones de trabajo por
  persona (sigue el tope global `max_sesiones_simultaneas`).

## 3. Usuarios (`servicios/usuarios.py`)

No importa FastAPI.

### 3.1 Datos

| Campo | |
|---|---|
| `usuario` | 3-40 caracteres de `[a-z0-9._-]`; se guarda en minúsculas y se compara sin distinguir mayúsculas; único |
| `nombre` | Nombre para mostrar, 1-80 caracteres |
| `papel` | `"administrador"` o `"usuario"` |
| `activo` | Desactivar es la baja: no se borra a nadie (la pieza 3 necesita saber quién era) |
| `debe_cambiar` | Tras un alta o un restablecimiento |
| `hash_contrasena` | `scrypt$n$r$p$sal_b64$hash_b64` |
| `fallos_seguidos`, `bloqueado_hasta` | Bloqueo |
| `creado`, `ultimo_acceso` | Fechas (UTC, ISO) |

### 3.2 Reglas

* **Contraseña**: 10-128 caracteres; no puede ser igual al usuario (sin
  distinguir mayúsculas). Sin reglas de composición.
* **scrypt** de `hashlib`: `n=2**14, r=8, p=1, dklen=32`, sal de 16 bytes de
  `secrets`; comparación con `hmac.compare_digest`. Los parámetros viven en
  `config.py` (`scrypt_n`, `scrypt_r`, `scrypt_p`). La pieza 2 mide en la
  Raspberry que verificar tarde < 0,25 s y los ajusta si no.
* **Comprobación sin pistas**: usuario inexistente, contraseña errónea y
  usuario desactivado responden lo mismo («Usuario o contraseña incorrectos»).
  Con un usuario inexistente se calcula igualmente un scrypt de relleno, para
  que el tiempo de respuesta no lo delate.
* **Bloqueo**: `intentos_antes_de_bloquear = 5` fallos seguidos →
  `bloqueado_hasta = ahora + minutos_bloqueo (15)`. Mientras dure, ni la
  contraseña correcta entra (`CUENTA_BLOQUEADA`, con los minutos que quedan).
  Un acierto pone `fallos_seguidos = 0`. El administrador puede desbloquear.
* **Nunca sin administrador**: ninguna operación puede dejar cero
  administradores activos (desactivar o quitar el papel al último, tampoco a sí
  mismo). Se comprueba dentro de la misma transacción.
* **Contraseña temporal propuesta**: 14 caracteres de un alfabeto sin
  confundibles (sin `0 O 1 l I`), con `secrets`.

### 3.3 Operaciones

```python
class AlmacenUsuarios:
    def __init__(self, ruta_base: Path, reloj: Callable[[], datetime] = ...) -> None
    def hay_administrador(self) -> bool
    def crear(self, usuario, nombre, papel, contrasena, debe_cambiar: bool) -> Usuario
    def comprobar(self, usuario, contrasena) -> Usuario            # o CredencialesIncorrectas / CuentaBloqueada
    def cambiar_contrasena(self, usuario, actual, nueva) -> None   # pide la actual
    def restablecer(self, usuario) -> str                          # devuelve la temporal; debe_cambiar
    def poner_contrasena(self, usuario, nueva, debe_cambiar) -> None  # para el comando
    def modificar(self, usuario, *, nombre=None, papel=None, activo=None) -> Usuario
    def desbloquear(self, usuario) -> Usuario
    def listar(self) -> list[Usuario]
    def obtener(self, usuario) -> Usuario | None
```

`Usuario` es una dataclass sin el hash. Base SQLite (`sqlite3`, en
`directorio_datos / "usuarios.sqlite3"`), con un cerrojo del proceso y
`journal_mode=WAL`; se crea con su esquema al primer uso.

## 4. Entradas y control de acceso

### 4.1 Entradas (`servicios/entradas.py`)

Tabla `entradas` en la misma base: `huella` (SHA-256 hex del código, clave),
`usuario`, `creada`, `ultimo_uso`.

```python
class AlmacenEntradas:
    def abrir(self, usuario) -> str              # el código: secrets.token_urlsafe(32)
    def validar(self, codigo) -> str | None      # usuario, o None si no existe o caducó
    def cerrar(self, codigo) -> None
    def cerrar_de(self, usuario, salvo: str | None = None) -> int
    def barrer(self) -> int                      # caducadas
```

* Caduca a los `minutos_inactividad_entrada` (30) sin uso. `validar` renueva
  `ultimo_uso`, pero escribe como mucho una vez cada `segundos_renovar_entrada`
  (60) por entrada.
* Sólo se guarda la huella del código.
* Desactivar a una persona, restablecer su contraseña o que ella la cambie
  cierran sus entradas (al cambiarla ella, todas salvo la actual).
* El barrido de caducadas va con el barrido de sesiones que ya existe.

### 4.2 `verificar_acceso` (`rutas/dependencias.py`)

* `ajustes.autenticacion_activada` en `False` (por defecto): no hace nada,
  como hoy.
* En `True`:
  * sin administrador todavía → 503 `SIN_ADMINISTRADOR` («La aplicación aún no
    tiene administrador. Quien la instaló debe crearlo en el servidor.»);
  * sin cookie válida → 401 `NO_AUTENTICADO`;
  * usuario desactivado → 401 `NO_AUTENTICADO` (y su entrada se cierra);
  * `debe_cambiar` y la ruta no es de `/api/acceso/` → 403
    `CAMBIO_DE_CONTRASENA_PENDIENTE`;
  * método que cambia algo (no GET/HEAD/OPTIONS) con `Origin` presente y
    distinto del propio origen (esquema + host de la petición) → 403
    `ORIGEN_NO_PERMITIDO`.
* Devuelve el `Usuario` (o `None` con el control apagado) para las rutas que
  lo necesiten (`UsuarioActual`).
* Fuera del control: `POST /api/acceso/entrar` y `GET /api/salud`. Así se
  mantiene el punto único: el enrutador de acceso declara su propia
  dependencia en vez de la global.
* El 501 `AutenticacionNoImplementada` desaparece (ya está implementada).

### 4.3 La cookie

`cruce_entrada`; `HttpOnly`; `SameSite=Strict`; `Path=/`; sin `Max-Age`
(dura lo que la entrada en el servidor). `Secure` si `ajustes.cookie_segura`
(por defecto `True`; las pruebas y un servidor de prueba en HTTP lo ponen en
`False`). Al salir se borra.

### 4.4 Cada sesión de trabajo es de quien la creó

* `Sesion.propietario: str | None` (con el control apagado, `None`).
* `POST /api/sesion` la crea con el usuario actual.
* `obtener_sesion` depende del usuario actual: si la sesión es de otra
  persona, `SesionNoEncontrada` (404), el mismo error que si no existiera.
  Todas las rutas que usan `SesionActual` —también las descargas— quedan
  cubiertas sin tocarlas.
* `GestorSesiones.eliminar_de(usuario) -> int` para «Salir».

## 5. La API (`rutas/acceso.py`, `rutas/usuarios.py`, `modelos/acceso.py`)

| Ruta | Quién | Qué |
|---|---|---|
| `POST /api/acceso/entrar` | cualquiera | `{usuario, contrasena}` → pone la cookie; devuelve `YoRespuesta` |
| `POST /api/acceso/salir` | con entrada | Cierra la entrada, borra la cookie y elimina las sesiones de trabajo de la persona |
| `GET /api/acceso/yo` | cualquiera | `{autenticacion: bool, usuario?, nombre?, papel?, debe_cambiar?}`; con el control activo y sin entrada, 401 |
| `POST /api/acceso/contrasena` | con entrada (también con `debe_cambiar`) | `{actual, nueva}`; quita `debe_cambiar` y cierra sus otras entradas |
| `GET /api/usuarios` | administrador | Lista: usuario, nombre, papel, activo, bloqueado (y hasta cuándo), último acceso |
| `POST /api/usuarios` | administrador | `{usuario, nombre, papel, contrasena?}`; sin contraseña, propone una; devuelve la temporal **una vez** |
| `PATCH /api/usuarios/{usuario}` | administrador | `{nombre?, papel?, activo?}` |
| `POST /api/usuarios/{usuario}/restablecer` | administrador | Devuelve la temporal **una vez** |
| `POST /api/usuarios/{usuario}/desbloquear` | administrador | |

* Validación pydantic con los límites de §3.1-3.2 (`Literal` para el papel).
* Errores nuevos en `errores.py`: `NoAutenticado` (401), `CredencialesIncorrectas`
  (401), `CuentaBloqueada` (403), `CambioDeContrasenaPendiente` (403),
  `AccesoDenegado` (403, no es administrador), `OrigenNoPermitido` (403),
  `SinAdministrador` (503), `UsuarioYaExiste` (409), `UltimoAdministrador`
  (409). Mensajes para personal no técnico.
* Las rutas de administrador con el control apagado: 404 (no hay usuarios).
* Registros: sólo cifras («entrada correcta», «entrada fallida», «cuenta
  bloqueada», «usuario dado de alta»), nunca un nombre de usuario.

## 6. El comando (`backend/herramientas/usuarios.py`)

```
python -m herramientas.usuarios crear-administrador
python -m herramientas.usuarios poner-contrasena <usuario>
```

* Pide usuario y nombre (si faltan), y la contraseña dos veces con `getpass`.
* `crear-administrador` crea un administrador activo, sin `debe_cambiar`
  (lo eligió quien lo crea). `poner-contrasena` recupera el acceso de una
  cuenta (también de un administrador olvidado) y desbloquea.
* Mensajes en español; código de salida distinto de 0 si falla.
* Para las pruebas, las funciones aceptan la contraseña como parámetro.

## 7. Configuración (`config.py`)

`directorio_datos: Path` (por defecto `backend/datos`, permanente; **no** la
carpeta temporal), `cookie_segura = True`, `minutos_inactividad_entrada = 30`,
`segundos_renovar_entrada = 60`, `intentos_antes_de_bloquear = 5`,
`minutos_bloqueo = 15`, `scrypt_n = 2**14`, `scrypt_r = 8`, `scrypt_p = 1`,
`longitud_minima_contrasena = 10`. `autenticacion_activada` sigue en `False`
por defecto. Todos con su variable `CRUCE_…`.

`empaquetar.ps1` excluye `backend/datos` (la base de usuarios no puede acabar
en un `.zip`); `.gitignore` no aplica (no hay git).

## 8. Interfaz

* **Arranque** (`App.tsx`): `GET /api/acceso/yo` antes de nada. Control
  apagado → como hoy. 401 → pantalla **«Entrar»**. `debe_cambiar` → pantalla
  **«Cambiar la contraseña»** (no deja pasar de ahí). 503 `SIN_ADMINISTRADOR`
  → pantalla con ese mensaje.
* **Entrar** (`acceso/PantallaEntrar.tsx`): usuario, contraseña, botón;
  muestra «Usuario o contraseña incorrectos» o el bloqueo con sus minutos.
* **Cambiar la contraseña** (`acceso/CambiarContrasena.tsx`): actual, nueva y
  repetirla; dice la longitud mínima; sirve para la obligada y para la
  voluntaria (desde el menú).
* **Cabecera**: nombre de la persona con un menú «Cambiar la contraseña» y
  «Salir»; para administradores, «Usuarios».
* **Salir**: si hay algo sin descargar en alguna tarea (`trabajoPendiente`),
  el mismo diálogo que «Terminar y borrar»; después `POST /api/acceso/salir`,
  se borra el `sessionStorage` de todas las tareas y vuelve a «Entrar».
* **Entrada caducada**: el cliente (`servicios/api.ts`) trata cualquier 401
  `NO_AUTENTICADO` de forma central: lleva a «Entrar» con «Su entrada caducó;
  vuelva a entrar» y conserva el estado de la pestaña. Al volver a entrar con
  el mismo usuario, se sigue donde se estaba (si la sesión de trabajo vive).
  Si entra otra persona, se borra el estado guardado antes de mostrar nada.
  `useSondeo` deja de preguntar ante 401.
* **Usuarios** (`acceso/PantallaUsuarios.tsx`, sólo administradores): tabla
  con usuario, nombre, papel, estado (activo / desactivado / bloqueado hasta
  HH:MM) y último acceso; «Dar de alta» (usuario, nombre, papel; contraseña
  temporal propuesta, mostrada una vez con «Copiar»); por fila «Restablecer
  contraseña» (idem), «Desbloquear», «Desactivar»/«Reactivar», «Hacer
  administrador»/«Quitar administrador». Cada acción con confirmación; las no
  permitidas (dejar sin administradores) desactivadas con su motivo visible.
* Con los componentes existentes (`Pantalla`, `Boton`, `Dialogo`, `Alerta`,
  `Tarjeta`); textos en español para personal no técnico.

## 9. Pruebas

`tests/test_usuarios.py` (motor, con reloj falso):

* reglas de usuario y de contraseña (longitud, igual al usuario);
* la base no contiene la contraseña en claro ni su prefijo;
* comprobar: correcto, erróneo, inexistente y desactivado dan el mismo error;
* bloqueo al 5.º fallo, la correcta tampoco entra, fin a los 15 minutos,
  desbloquear, el acierto reinicia la cuenta;
* nunca sin administrador (desactivar y quitar el papel al último, también a
  sí mismo); con dos, sí;
* restablecer devuelve una temporal válida y marca `debe_cambiar`;
* usuario duplicado sin distinguir mayúsculas.

`tests/test_entradas.py`: caducidad a los 30 minutos sin uso (reloj falso);
renovar dentro del minuto no escribe; sólo se guarda la huella; cerrar,
`cerrar_de` con y sin `salvo`; barrer.

`tests/test_api_acceso.py` (`TestClient`, control activado, `cookie_segura`
en `False`, `directorio_datos` y `gestor.raiz` en `tmp_path`):

* sin administrador: 503 en todas las rutas;
* entrar, quién soy, salir; la cookie con `HttpOnly` y `SameSite=Strict`;
  con `cookie_segura` en `True`, también `Secure`;
* **todas las rutas de la API sin entrada → 401**, recorriendo
  `app.routes` (salvo entrar y salud), para que una ruta nueva no quede fuera;
* la sesión de trabajo de otra persona → 404, también en una descarga;
* rutas de administrador: 403 para un usuario, funcionan para un
  administrador (alta con temporal, restablecer, desbloquear, desactivar corta
  la entrada al momento, último administrador → 409);
* `debe_cambiar`: todo da 403 salvo acceso; tras cambiarla, entra;
* cambiar la contraseña cierra las otras entradas;
* `Origin` ajeno en un POST → 403; el propio y sin `Origin` → bien;
* salir elimina las sesiones de trabajo de la persona;
* registros sin nombres de usuario ni contraseñas.

`tests/test_herramienta_usuarios.py`: crear el administrador y poner una
contraseña sin interacción; errores con código de salida.

La suite existente sigue pasando con el control apagado (es el modo por
defecto).

Navegador: entrar, el cambio obligado, la pantalla de usuarios, la caducidad
(con un ajuste corto en el servidor de prueba), y dos personas en dos
navegadores sin verse el trabajo.

## 10. Documentación

README: apartado «Servidor con usuarios» (activar el control, crear el
administrador, dar de alta, recuperar el acceso, dónde está la base y que hay
que respaldarla). CLAUDE.md: estructura (`acceso/`, `herramientas/`), la regla
de seguridad 9 ya implementada (y que toda ruta nueva queda cubierta por
`verificar_acceso` y por la prueba que recorre las rutas), decisiones nuevas
(cookie en el servidor y no JWT, scrypt de la biblioteca estándar, bajas sin
borrar, nunca sin administrador, primer administrador por comando, sesiones de
trabajo con propietario, `Origin` en lo que cambia algo), configuración nueva
y tabla de pruebas.

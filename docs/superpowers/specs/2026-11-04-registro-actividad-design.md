# Registro de actividad — especificación

Pieza 3 de 4 del paso a **servidor de la oficina en una Raspberry Pi 5** (1,
usuarios y acceso, y 2, despliegue, terminadas). Fecha: 4 de noviembre de 2026.
Enfoque aprobado: **opción A**, una tabla encadenada dentro de la base de
usuarios.

Queda para después: 4, dos colas de tareas.

---

## 1. Para qué

La aplicación escribe sobre registros oficiales (consolidar) y reparte datos
sensibles (separar, descargas). Ante una incidencia hay que poder responder
**«¿quién hizo esto, cuándo y con qué archivo?»** meses después, con un registro
que nadie haya podido retocar sin que se note.

Éxito:

* cada acción que importa deja un apunte con quién, cuándo, desde qué equipo, qué
  trabajo, qué archivos (por su nombre) y cifras; nunca un valor de celda ni un
  nombre de columna;
* un administrador lo consulta en la aplicación, filtra y lo descarga en CSV;
* nadie, ni un administrador, puede borrar ni cambiar apuntes desde la
  aplicación, y una manipulación directa de la base se detecta;
* se conserva 2 años y lo más antiguo se borra solo, sin que eso parezca una
  manipulación;
* con el control de usuarios apagado (un PC con `iniciar.bat`), todo sigue como
  hoy y no se registra nada.

### Lo que dijo la persona usuaria / lo que se supone

| Decidido por la persona usuaria | |
|---|---|
| Uso | **Rendir cuentas** ante incidencias con datos oficiales |
| Archivos | **Se guarda su nombre** tal como se subió (no su contenido) |
| Duración | **2 años**; lo más antiguo se borra solo |
| Consulta | **Administradores, en la aplicación**: pantalla «Actividad» con filtros y CSV; nadie borra ni cambia |
| Dónde | **Opción A**: tabla encadenada en la base de usuarios |
| Qué se apunta | **La lista de §4**, aprobada tal cual |

Supuestos (no corregidos al presentarlos): con el control apagado no se
registra nada; la IP es la del equipo de la persona (la que da el proxy); las
vistas previas y los sondeos no se apuntan.

## 2. Alcance

Dentro: la tabla y su cadena, el servicio que apunta y verifica, los apuntes de
§4 en las rutas y en el comando de consola, la purga a los 2 años, la API de
consulta y de CSV para administradores, la pantalla «Actividad», el comando
`python -m herramientas.actividad` (verificar y exportar), la subida del esquema
a la versión 2, pruebas y documentación.

Fuera (YAGNI u otras piezas): enviar el registro a otro servidor (syslog, SIEM),
firmas con clave externa, alertas, estadísticas o gráficos de uso, que cada
persona vea su propia actividad, las dos colas (pieza 4).

## 3. Almacenamiento

### 3.1 Esquema (versión 2)

En `usuarios.sqlite3`, tabla nueva `actividad`:

| Columna | |
|---|---|
| `id` | entero autoincremental (`INTEGER PRIMARY KEY AUTOINCREMENT`: nunca se reutiliza) |
| `fecha` | ISO 8601 en UTC con milisegundos |
| `usuario` | el nombre de usuario de quien actúa; `consola` para el comando de la Pi; `sistema` para lo automático (caducidad, purga) |
| `ip` | la del cliente (`request.client.host`, que con `--proxy-headers` es la del PC), o vacía |
| `tipo` | código estable de §4 (`ENTRADA`, `CONSOLIDAR_APLICAR`…) |
| `trabajo` | `cruzar`, `consolidar`, `separar`, `duplicados`, `comparar`, `unir`, `limpiar` o vacío |
| `sesion` | el identificador de la sesión de trabajo, o vacío (para unir los apuntes de un mismo trabajo) |
| `detalle` | JSON pequeño con nombres de archivo y cifras (§4); nunca datos |
| `resultado` | `bien`, `fallo` o `cancelado` |
| `hash_anterior` | huella del apunte anterior |
| `hash` | huella de este apunte |

Índices por `fecha`, `usuario` y `tipo`. `base_datos.py` pasa a
`VERSION_ESQUEMA = 2`: una base de la versión 1 se migra al abrir (crea la tabla
y sus índices dentro de la misma transacción que ya marca la versión). Es la
primera migración real: hay prueba de que una base v1 con usuarios y entradas
sale v2 con todo intacto, y de que la v1 de la aplicación anterior da el error
de «versión más nueva» con una v2 (lo que ya hace la pieza 1).

### 3.2 La cadena

`hash = SHA-256(hash_anterior ‖ forma canónica del apunte)`, donde la forma
canónica es el JSON de todas las columnas salvo `hash`, con claves ordenadas y
sin espacios. El primer apunte de una base lleva `hash_anterior` de 64 ceros.

Se apunta siempre dentro de una transacción `BEGIN IMMEDIATE` que lee el último
`hash` y escribe el nuevo, con el cerrojo del proceso: dos apuntes simultáneos
no pueden encadenar con el mismo anterior.

**Lo que protege y lo que no** (se dice así en la documentación): detecta que
alguien con acceso a la base borre, cambie o intercale filas con un editor de
SQLite. No impide que alguien con root en la Pi reescriba la cadena entera desde
un punto. Contra eso, el ancla son las **copias diarias** y las de antes de
actualizar (pieza 2): `verificar` comprueba además que la cadena de cada copia
es un prefijo de la actual (§6), así que una reescritura posterior a una copia
se nota mientras esa copia exista.

### 3.3 Purga a los 2 años

Ajuste `dias_conservar_actividad` (730 por defecto, `ge=1`) en `config.py`. Una
vez al día (en el barrido periódico de `main.py`) se borran los apuntes más
antiguos que el plazo, en una transacción que además:

* guarda en `meta` el `id` y el `hash_anterior` del primer apunte que queda
  (`actividad_desde_id`, `actividad_desde_hash`): la verificación empieza ahí;
* añade un apunte `PURGA` (usuario `sistema`) con cuántos se borraron y hasta qué
  fecha.

Así una purga legítima no rompe la cadena y queda a la vista.

## 4. Qué se apunta

`detalle` lleva sólo lo de esta tabla. Nombres de archivo: el **nombre mostrado**
(ya saneado con `sanear_nombre`), nunca rutas.

| Grupo | `tipo` | `detalle` |
|---|---|---|
| Acceso | `ENTRADA`, `SALIDA`, `ENTRADA_FALLIDA`, `CUENTA_BLOQUEADA`, `CONTRASENA_CAMBIADA` | en `ENTRADA_FALLIDA` y `CUENTA_BLOQUEADA`, el usuario se apunta **sólo si existe**; si no, `usuario` vacío (lo tecleado a veces es una contraseña, regla de la pieza 1) |
| Administración | `USUARIO_ALTA`, `USUARIO_CAMBIO` (nombre, papel), `USUARIO_BAJA`, `USUARIO_REACTIVADO`, `CONTRASENA_RESTABLECIDA`, `USUARIO_DESBLOQUEADO` | `{"sobre": usuario afectado, "cambios": [campos]}` sin valores de contraseña |
| Consola de la Pi | `CONSOLA_ADMINISTRADOR_CREADO`, `CONSOLA_CONTRASENA_PUESTA` | `{"sobre": usuario}`, autor `consola` |
| Archivos | `ARCHIVO_SUBIDO` | `{"ranura", "archivo", "filas", "columnas", "bytes"}` |
|  | `RESULTADO_DESCARGADO` | `{"archivo"}` (el nombre que se entrega) y el formato |
| Consolidar | `CONSOLIDAR_APLICAR` | `{"base", "devueltos": [nombres], "celdas", "filas", "excluidos"}` |
|  | `CONSOLIDAR_DESHACER` | `{"base", "celdas"}` |
| Trabajos | `TRABAJO_LANZADO`, `TRABAJO_TERMINADO` | trabajo, archivos de entrada por su nombre y cifras del resultado (filas, grupos, cambios…); `resultado` bien/fallo/cancelado |
| Sesión | `SESION_BORRADA` (Terminar y borrar, Salir, baja), `SESION_CADUCADA` (usuario `sistema` actuando sobre la sesión de su dueño, que va en `detalle`) | |
| Registro | `PURGA` | `{"borrados", "hasta"}` |

No se apuntan: vistas previas, sondeos de progreso, `yo`, `salud`, la consulta
del propio registro. La descarga del CSV del registro sí (`ACTIVIDAD_EXPORTADA`,
con los filtros usados), porque saca nombres de archivo del servidor.

### 4.1 Si no se puede apuntar

Un apunte que no se puede escribir (base ocupada más de 5 s) **impide la
operación** que lo pide: la petición responde 503 «servidor ocupado» con su
mensaje en español y no hace nada. Rendir cuentas exige que no haya acciones sin
apunte. Excepciones, porque ya ocurrieron y no se pueden deshacer:
`TRABAJO_TERMINADO`, `SESION_CADUCADA`, `SALIDA` y `PURGA` se reintentan unos
segundos y, si aun así fallan, se registra en el registro del servidor un aviso
con el `tipo` (sin nombres) y se cuenta en `/api/salud`
(`apuntes_perdidos`). Las acciones que escriben sobre datos oficiales
(`CONSOLIDAR_APLICAR`, `CONSOLIDAR_DESHACER`) se apuntan **antes** de escribir y
su resultado se completa con un segundo apunte del mismo `sesion`; si el
segundo falla, el primero ya prueba quién lo lanzó.

Con el control de usuarios apagado no se apunta nada y no hay pantalla.

## 5. Consulta

API, sólo administradores (403 a los demás, 404 con el control apagado, como
`/api/usuarios`):

* `GET /api/actividad?usuario=&tipo=&trabajo=&desde=&hasta=&antes_de=&limite=` →
  apuntes del más nuevo al más viejo, paginados por `id` (`antes_de`), `limite`
  1-500 (100 por defecto), validados con pydantic; `desde`/`hasta` fechas.
* `GET /api/actividad.csv` con los mismos filtros (sin límite de página, con un
  tope de 100 000 filas; si se pasa, 413 con «afine los filtros»). Columnas en
  español, UTF-8 con BOM para Excel, escape de fórmulas
  (`generacion_salida.escapar_formulas`): un nombre de archivo que empiece por
  «=» no se ejecuta al abrirlo. Apunta `ACTIVIDAD_EXPORTADA`.
* `GET /api/actividad/integridad` → `{"integra": bool, "comprobados", "desde",
  "problema": texto o null}` recorriendo la cadena. Se calcula en
  `asyncio.to_thread`; con 2 años de apuntes es del orden de un millón de filas
  como mucho: se mide y, si pasa de 2 s, se cachea el resultado del tramo ya
  comprobado.

Interfaz: entrada «Actividad» en el menú de la persona, sólo para
administradores (junto a «Usuarios»). Tabla con fecha y hora local, persona
(con su nombre actual), equipo (IP), qué (texto en español por `tipo`), trabajo,
archivos y resultado; filtros por persona, tipo, trabajo y fechas; «Cargar más»;
«Descargar CSV». Arriba, el estado de la cadena: «Registro íntegro desde
<fecha>» o, en rojo, «Atención: el registro se ha modificado fuera de la
aplicación cerca del apunte N» con qué hacer (avisar a quien instaló la Pi y
conservar las copias).

## 6. Comando de consola

`python -m herramientas.actividad`, con el estilo de `herramientas.usuarios`
(analizador en español, mensajes sin traza):

* `verificar [--copias CARPETA]`: recorre la cadena de la base y, con
  `--copias` (por defecto la carpeta de respaldos), comprueba que la cadena de
  cada copia (`usuarios-*` y `antes-de-*`) es un prefijo de la actual (mismos
  `id` y `hash` hasta donde llega la copia, teniendo en cuenta la purga). Sale 0
  si todo cuadra, 1 si no, con qué copia y qué apunte. Lo usa `comprobar.sh`.
* `exportar --desde --hasta [--salida ARCHIVO]`: CSV como el de la API.

Los apuntes de la consola (`CONSOLA_…`) los hace `herramientas.usuarios` al
crear el administrador y al poner una contraseña.

## 7. Seguridad y registros

* La regla 4 de CLAUDE.md («los registros llevan metadatos, nunca datos») sigue
  para el **registro del servidor**: no cambia. El registro de actividad es otra
  cosa y se dice así en CLAUDE.md: lleva usuarios, IPs y nombres de archivo
  (decisión de la persona usuaria), nunca celdas ni columnas; vive en la base
  de usuarios (permisos 700/600 de la pieza 2) y sólo lo leen administradores.
* El nombre de archivo se guarda saneado; al mostrarlo se escapa como cualquier
  texto (React) y en el CSV con el escape de fórmulas.
* Ninguna ruta borra ni cambia apuntes. La prueba que recorre las rutas (pieza 1)
  sigue cubriendo las nuevas (`verificar_acceso` y `exigir_administrador`).
* Copias: la tabla viaja con la base en las copias diarias y en las de antes de
  actualizar; restaurar una copia (README «Volver atrás») devuelve también el
  registro de entonces: se dice en el README y `verificar` lo detecta como «la
  cadena actual es más corta que una copia» (aviso, no error, con su
  explicación).

## 8. Rendimiento

Un apunte es una fila pequeña en una transacción: medir que no añade más de unos
milisegundos a una subida o a lanzar un trabajo. Nada de esto toca la ruta
caliente del cruce. La purga y la verificación van fuera del bucle de eventos.

## 9. Pruebas

* Motor (`test_actividad.py`): apuntar encadena; dos hilos apuntando a la vez no
  repiten anterior; cambiar, borrar o intercalar una fila se detecta (y en qué
  apunte); la purga deja la cadena íntegra y su apunte `PURGA`; una copia que es
  prefijo cuadra y una reescrita no; la migración v1→v2; `detalle` sin datos
  (con un archivo de celdas y columnas conocidas, ningún valor ni nombre de
  columna aparece en la base); el usuario de una entrada fallida inexistente no
  se guarda.
* API (`test_api_actividad.py`): sólo administradores; filtros y paginación;
  CSV con BOM, columnas y escape de fórmulas, su tope y su apunte; integridad;
  control apagado → 404 y nada apuntado.
* De extremo a extremo: cada `tipo` de §4 sale de su acción real (subir,
  descargar, consolidar aplicar/deshacer, cada trabajo lanzado y terminado o
  cancelado, entrar, salir, administración, consola), con `resultado` correcto;
  una base ocupada al apuntar da 503 y la acción no ocurre (consolidar no
  escribe).
* Comando: verificar y exportar, con copias que cuadran y que no.
* Interfaz: `npm run verificar` y `npm run build`; recorrido a mano en el
  navegador (filtros, CSV, aviso de integridad con una base manipulada).

## 10. Cambios durante la implementación

Detalles que se decidieron al implementar y que esta spec no recogía. Mandan sobre
lo de arriba donde lo contradigan.

* **Fechas de 2000-01-01 a 2999-12-31.** Los filtros `desde` y `hasta` de la API
  (y de `exportar`) fuera de ese intervalo dan 422 en español: más allá, el
  calendario de Python fallaba con un 500. La interfaz y el README dicen el mismo
  intervalo.
* **Código 3 sin base.** `herramientas.actividad` (y `herramientas.respaldo`) salen
  con 3 cuando no existe la base de usuarios, distinto del 1 de un problema:
  `comprobar.sh` lo trata como una nota (instalación sin usuarios todavía) y
  `actualizar.sh` sigue sin copia sólo entonces.
* **Plazo de 20 s al cerrar la cola de apuntes.** Los apuntes que ya ocurrieron y
  van por `ColaApuntes` (el fin de un trabajo, las sesiones borradas o caducadas)
  se escriben al apagar, antes de cerrar la base, con un plazo de 20 s
  (`SEGUNDOS_CERRAR_COLA`, por debajo del `TimeoutStopSec=90` de la unidad); lo que
  queda se cuenta en `apuntes_perdidos`.
* **`CUENTA_BLOQUEADA` entre las excepciones de §4.1.** Cuando se apunta, el
  bloqueo ya está escrito en la base: si el apunte no se puede escribir, la cuenta
  sigue bloqueada (403), con reintento y el apunte perdido contado.
* **`ARCHIVO_NO_GUARDADO`.** `ARCHIVO_SUBIDO` se apunta antes de poner el archivo
  en su sitio (la subida no queda sin apunte). Si después no se puede guardar en el
  disco de la sesión (`ARCHIVO_NO_GUARDADO`, 500, la ranura sigue como estaba), se
  apunta además el mismo tipo con `resultado` fallo y `{"ranura", "archivo",
  "motivo": "ARCHIVO_NO_GUARDADO"}`, con reintento (ya ocurrió): sin él, el registro
  diría que se subió un archivo que no llegó a quedarse. `ARCHIVO_SUBIDO` admite por
  eso la clave `motivo`, que es un código.

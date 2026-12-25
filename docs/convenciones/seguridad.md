# Reglas de seguridad

Parte de las convenciones de [CLAUDE.md](../../CLAUDE.md).

1. **Ningún nombre de archivo del usuario toca una ruta.** Dentro del directorio
   de sesión sólo se escriben nombres generados por nosotros. El original se
   sanea con `sanear_nombre()` y sólo se muestra.
2. **El identificador de sesión se valida con `PATRON_ID` antes de usarse**, sin
   excepción. Es lo que impide construir una ruta con `..`.
3. **Los límites de tamaño se aplican sobre lo que realmente llega**, no sobre
   lo que declara el cliente. En los zip (`.xlsx`), también sobre el tamaño ya
   expandido. En un CSV, también las columnas (`max_columnas_archivo`), contadas
   en la cabecera antes de leerlo. El disco total queda acotado por el tope de
   sesiones (`max_sesiones_simultaneas`, y por persona `max_sesiones_por_persona`)
   y por los archivos de cada una: dos en el cruce, pero hasta `max_aportaciones` + 1
   (51) en Unir y en Consolidar, cada uno de hasta `tamano_maximo_mb`, más su
   Parquet y las descargas generadas. Una subida que falla (la lectura, el apunte o
   una petición cortada) no deja nada en disco. La memoria de una copia con openpyxl
   la acota `max_celdas_formato`, contado sobre el **libro entero** (openpyxl carga
   todas las hojas, no sólo la que se leyó): `peso.comprobar_tope_copia`.
   Las imágenes de un libro las mide Pillow sin decodificarlas, sólo PNG, JPEG y GIF
   y hasta 50 millones de píxeles (`servicios/imagenes.py`): abrir más formatos
   ampliaría lo que puede atacar un archivo preparado.
4. **Los registros llevan metadatos, nunca datos.** Número de filas, columnas,
   milisegundos. Ni un valor de celda, ni un nombre de columna del usuario.
   Esto es el **registro del servidor** (`logging`, el `journalctl` de la Pi), y
   tampoco lleva nombres de usuario ni de archivo. Las trazas salen sin el texto del
   error, que puede citar celdas (`servicios/registro_servidor.py`): por eso
   `registro.exception` se puede usar, pero nunca `str(error)` en el mensaje. El **registro de actividad**
   (`servicios/actividad.py`) es otra cosa: por decisión de la persona usuaria
   guarda quién (usuario), desde dónde (IP) y con qué archivo (su nombre mostrado,
   ya saneado), porque sirve para rendir cuentas; vive en la base de usuarios y
   sólo lo leen administradores. Pero **nunca** un valor de celda ni un nombre de
   columna, ni contraseñas ni rutas: cada `tipo` admite sólo sus claves
   (`CLAVES_DETALLE`), las cifras sólo números y los códigos sólo
   `[A-Za-z0-9_.-]{1,64}`; en el `motivo` de una falla va el código del error,
   nunca su mensaje (los mensajes citan columnas).
5. **Nada que salga hacia el cliente lleva rutas del sistema.** El constructor
   de `ErrorAplicacion` las depura; no hay que acordarse en cada `raise`.
6. **Toda entrada se valida con pydantic**, incluidos los enteros con sus
   límites (`ge`, `le`) y las opciones cerradas con `Literal`.
7. **El escape de fórmulas se aplica en la escritura**, en
   `generacion_salida.escapar_formulas`, no en cada sitio que genera datos.
   Al escribir con openpyxl en una copia del libro, cada dato pasa por
   `escritura_base._escribir_dato`: openpyxl da tipo fórmula a cualquier texto
   que empiece por «=» y tipo error a «#N/A», así que un dato devuelto o
   limpiado se convertiría en algo que Excel calcula. Se guarda como texto, tal
   cual. Al copiar celdas (separar) se conserva su tipo: una fórmula del
   original sigue siendo fórmula.
8. **Sin dependencias que descarguen nada en tiempo de ejecución**, y sin CDNs
   en el frontend: ni fuentes, ni scripts, ni hojas de estilo externas. Lo hace
   cumplir el navegador: toda respuesta lleva la CSP de `politica_contenido`
   (`main.py`), con scripts sólo de `/assets/` y `/tema-inicial.js` y sin
   `'unsafe-inline'`. Nada de `<script>` en línea ni `onclick=` en `index.html`
   (lo vigila `test_despliegue.py`): un script nuevo antes de pintar va a
   `frontend/public/` y a la lista de `script-src`.
9. La autenticación tiene **un solo punto**: `verificar_acceso`
   (`rutas/dependencias.py`), ya implementada y puesta en `main.py` como
   dependencia de todos los enrutadores. Apagada (por defecto) no hace nada;
   activada comprueba, en este orden: que haya un administrador (503), la cookie
   (401), que la persona siga existiendo y activa (401), el cambio de contraseña
   pendiente (403) y el `Origin` en lo que cambia algo (403). Fuera del control
   sólo quedan `POST /api/acceso/entrar` y `GET /api/salud`: el enrutador de
   acceso declara su propia dependencia, no se salta la global. **Una ruta nueva
   queda cubierta con incluirla en `main.py` como las demás**, y lo comprueba
   `test_api_acceso.py::test_toda_ruta_no_publica_lleva_verificar_acceso`:
   recorre las rutas tal como las atiende FastAPI (también los enrutadores
   anidados) y exige `verificar_acceso` en el árbol de dependencias de toda ruta
   de `/api` que no esté en `RUTAS_PUBLICAS` (directa, o a través de
   `UsuarioActual` o `SesionActual`). `test_todas_las_rutas_exigen_entrada`
   (cada ruta sin entrada da 401) ya no lo demuestra por sí sola, porque el 401
   lo da antes el middleware de abajo; `test_con_cambio_pendiente_todas_las_rutas_dan_403`
   sí depende de la dependencia de cada ruta, y
   `test_el_recorrido_coincide_con_el_esquema` garantiza que el recorrido no se
   deja rutas. Si una ruta debe ser pública, se añade a `RUTAS_PUBLICAS` de
   `dependencias.py` y a `_SIN_CONTROL` de esa prueba (una prueba exige que
   coincidan, salvo «yo», que lleva su propia dependencia) y hay que justificarlo.
   Antes de buscar la ruta, el middleware `ExigirEntradaEnApi` (`main.py`) pasa
   las tres primeras comprobaciones (`comprobar_entrada`, la misma función) a
   todo `/api` salvo `RUTAS_PUBLICAS`: sin entrar, una dirección inventada da el
   mismo 401 que una real y no se pueden descubrir rutas. No sustituye a
   `verificar_acceso`, que sigue siendo el control de cada ruta. Las sesiones de
   trabajo se piden siempre con `SesionActual`, que exige ser su dueño;
   `GestorSesiones.obtener` (sin dueño) sólo lo usan las pruebas.
10. **Nunca se escribe sobre el archivo que subió el usuario.** La consolidación
    genera una copia; el original de la sesión queda intacto.
11. **Antes de escribir por posición se verifica la correspondencia.** Escribir
    en la columna equivocada de un registro oficial es peor que no escribir:
    `verificar_correspondencia` compara las cabeceras y, ante la duda, aborta.
12. **Al añadir un endpoint o una acción que importe, apúntela en el registro de
    actividad, y que falle cerrada.** Importa lo que cambia algo, sube o saca
    archivos, lanza un trabajo o toca cuentas (la lista de la spec
    `docs/superpowers/specs/2026-11-04-registro-actividad-design.md`, §4); las
    vistas previas, los sondeos y las consultas no se apuntan. Sin su apunte la
    acción **no ocurre**: `ApuntadorActual.apuntar` antes de hacerla (sube 503
    `SERVIDOR_OCUPADO`), o `en_transaccion` si el cambio es en la base de usuarios
    (cambio y apunte en la misma transacción). Sólo lo que ya ocurrió y no se
    puede deshacer va con reintento y se cuenta como perdido (`apuntar_sin_fallar`,
    `apuntar_diferido`). Un `tipo` o una clave nuevos se añaden a `CLAVES_DETALLE`
    pensando si pueden llevar datos, y el tipo a `tipos/actividad.ts`. La prueba
    es doble: que la acción deja su apunte y que, con la base ocupada, no ocurre
    (como las de `test_api_actividad_apuntes.py`).

Al añadir un endpoint, repase esta lista antes de darlo por terminado.

### Configuración del control de acceso

Todo en `config.py`, con su variable `CRUCE_…` (README: «Configuración»):

| Ajuste | Por defecto | |
|---|---|---|
| `autenticacion_activada` | `False` | El interruptor. Apagado, la aplicación es la de siempre |
| `hosts_permitidos` | `()` | Lista de `Host` (sin puerto) admitidos; otro da 400 `HOST_NO_PERMITIDO` (`ComprobarHost`, el middleware más externo). Vacío = sin comprobar. Los IPv6 van entre corchetes; si así todos quedan vacíos, se rechaza todo (falla cerrado) |
| `directorio_datos` | `backend/datos` | Permanente, nunca la carpeta temporal ni se barre. `empaquetar.ps1` lo excluye |
| `copias_base_usuarios` | `7` | Copias de la base que conserva `herramientas.respaldo`; al hacer una nueva se borran las más antiguas |
| `copias_antes_de_actualizar` | `3` | Las de `--antes-de-actualizar` (las de `actualizar.sh`), contadas aparte: las diarias no las empujan fuera |
| `copias_antes_de_volver` | `3` | Las de `--antes-de-volver` (las de `actualizar.sh --volver`), contadas aparte de las diarias y de las de antes de actualizar: volver atrás no debe podar la que abre la versión anterior |
| `cookie_segura` | `True` | Marca `Secure`. Las pruebas y un servidor de prueba en HTTP la ponen a `False`. Activada, `entrar` por `http://` fuera de localhost se rechaza (`CONEXION_NO_SEGURA`) |
| `minutos_inactividad_entrada` | `30` | Caducidad por inactividad |
| `dias_navegador_confianza` | `7` | Lo que vale una entrada con «Confiar en este navegador» al entrar, desde que se abre y sin contar la inactividad (plazo fijo); su cookie lleva ese `Max-Age`. Entre 1 y 30 |
| `segundos_renovar_entrada` | `60` | La entrada se renueva en la base como mucho una vez por este tiempo |
| `intentos_antes_de_bloquear`, `minutos_bloqueo` | `5`, `15` | Bloqueo de un nombre, contado por nombre y equipo (la IP): sólo frena al equipo desde el que se falló |
| `intentos_por_equipo` | `20` | Fallos de un mismo equipo con cualquier nombre; al pasarlos, el equipo queda bloqueado `minutos_bloqueo` para todos los nombres, sin gastar scrypt (429 `DEMASIADOS_INTENTOS`). Mínimo 1 |
| `max_sesiones_por_persona` | `10` | Sesiones de trabajo abiertas de una misma persona; sólo con el control activado (apagado, cada sesión es su propio dueño y sólo cuenta `max_sesiones_simultaneas`). Por encima, 429 `DEMASIADAS_SESIONES_PROPIAS`. Mínimo 1 |
| `max_area_hoja_excel` | `50 000 000` | Celdas de una hoja de `.xlsx` contando las vacías de en medio (la última fila con algo por la última columna con algo), mirado en el XML antes de dárselo al lector: 400 `HOJA_DEMASIADO_GRANDE`. No es del control de acceso. Mínimo 1 |
| `max_textos_libro_excel` | `50 000 000` | Textos distintos que un `.xlsx` dice tener (`uniqueCount`): el lector reserva memoria para todos al abrirlo. Por encima, 400 `ARCHIVO_DEMASIADO_GRANDE`. No es del control de acceso. Mínimo 1 |
| `max_columnas_archivo` | `16 384` | Columnas de un archivo (el máximo de Excel). En un CSV se cuentan en la cabecera antes de leerlo, y una primera fila de más de 256 KB también se rechaza: 400 `DEMASIADAS_COLUMNAS`. No es del control de acceso. Mínimo 1 |
| `scrypt_n`, `scrypt_r`, `scrypt_p` | `2**16`, `8`, `1` | Coste de la contraseña (64 MiB); comprobar tiene que tardar menos de 0,25 s en la Raspberry. Desde la auditoría criptográfica del 5-12-2026 (antes `2**14`; decisión de la persona usuaria): en la Pi 5, 0,195 s; `2**17`, 0,390 s. Los hashes de antes se rehacen al entrar |
| `scrypt_n_maximo`, `scrypt_r_maximo`, `scrypt_p_maximo` | `2**20`, `32`, `16` | Tope de lo que se acepta de un hash guardado (base corrupta). Por encima de los de arriba, o nadie entra |
| `longitud_minima_contrasena` | `10` | La máxima (128) y la del nombre (80) también viven ahí. La interfaz recibe la mínima, la máxima, `minutos_expiracion_sesion` y `tamano_maximo_mb` en `limites` de `GET /api/acceso/yo`: no tiene copia propia |
| `dias_conservar_actividad` | `730` | Días que se conserva el registro de actividad (mínimo 1); lo más antiguo se purga dejando un apunte `PURGA` |
| `minutos_conservar_generado` | `10` | Minutos que se guarda una descarga generada terminada que nadie pidió (recargar, «Dejar de esperar»); la borra el barrido de `main.py` (`barrer_generados`), nunca una que se está entregando (`Descarga.sirviendo`). Lanzar otra del mismo trabajo en la sesión borra la anterior terminada hace más de un minuto (`SEGUNDOS_PARA_RECOGER`) sin recoger; las que están en cola o generándose no se tocan (la cabecera deja lanzar «Descargar y terminar» con la del paso en marcha). El barrido también olvida las generaciones ya sin archivo y, pasado el mismo plazo desde que se lanzaron, las canceladas en cola. Mínimo 1. No es del control de acceso, pero no hay otra tabla |
| `max_filas_csv_actividad` | `100 000` | Tope de la descarga del registro (API y `exportar`); por encima, 413 «afine los filtros» |
| `max_reglas_validacion`, `max_condiciones_regla`, `max_valores_lista` | `200`, `10`, `500` | Los de «Poner reglas de captura» (no son del control de acceso): reglas por archivo, condiciones de una regla con dependencia y opciones de una lista desplegable. Acotan lo que se pide (`modelos/reglas.py`, y el archivo de configuración) y lo que se escribe |
| `hilos_pesados`, `hilos_ligeros` | `2`, `1` | Hilos de las dos colas de tareas (`servicios/tareas.py`); mínimo 1. Sustituyen a `hilos_tareas`, que desapareció. No son del control de acceso |
| `ligero_max_comparaciones` | `50 000 000` | Un cruce o una búsqueda de duplicados con menos comparaciones va a la cola ligera (`servicios/peso.py`) |
| `max_parejas_por_tanda`, `max_celdas_tabla_dato`, `celdas_minimas_matriz` | `2 000 000`, `20 000 000`, `2 000` | Cruce por varios datos: parejas que se completan a la vez, celdas de las tablas de cada dato (los dos acotan la memoria), y desde cuántas parejas un grupo de la columna exacta se compara con su propia matriz. No cambian el resultado |
| `aviso_parte_libre`, `aviso_temperatura`, `aviso_horas_sin_copia`, `aviso_minutos_en_cola` | `0,10`, `80`, `36`, `30` | Cuándo avisa «Estado del servidor» a quien administra |
| `ligero_max_celdas_xlsx` | `500 000` | Una descarga `.xlsx` de datos con menos celdas, a la ligera |
| `ligero_max_celdas_openpyxl` | `100 000` | Una copia con openpyxl con menos celdas, a la ligera. Los tres umbrales, mínimo 0 (0: nada es ligero) |
| `celdas_exclusiva_openpyxl` | `1 000 000` | Una copia con openpyxl de **más** celdas es exclusiva: nunca dos a la vez (`es_exclusiva`). Mínimo 1 |
| `max_celdas_formato` | `2 000 000` | Tope de toda copia con openpyxl (unir con formato, separar, la copia marcada, la de limpiar, la de reglas y «Aplicar» de Consolidar): por encima, 400 `DEMASIADAS_CELDAS` antes de lanzar (en Aplicar, antes de la marca y del apunte), con la salida sin formato de cada una. Cuenta el **libro entero**, no sólo la hoja leída: la cifra es la mayor entre la de la hoja y la estimada del libro (`peso.celdas_de_la_copia`) |
| `bytes_minimos_por_celda` | `16` | Bytes por celda con que se estima, por lo que ocupan sus hojas descomprimidas, cuántas celdas cargará openpyxl de un `.xlsx` (`peso.estimar_libro`). Menos es más estricto (salen más celdas). Mínimo 1. No es del control de acceso |

Las pruebas que activan el control redirigen `ajustes.directorio_datos` y
`gestor.raiz` a `tmp_path` (véanse las fixtures de `tests/conftest.py`): nunca
la carpeta temporal real ni `backend/datos`.

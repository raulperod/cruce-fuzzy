# Estructura

Parte de las convenciones de [CLAUDE.md](../../CLAUDE.md).

```
backend/
  main.py            aplicación, ciclo de vida, manejadores de error, montaje del frontend
  config.py          ÚNICO punto de configuración; nada de constantes sueltas por ahí
  errores.py         excepciones de dominio con código estable y mensaje en español
  modelos/           esquemas pydantic (entrada y salida de la API)
  rutas/             endpoints; finos, sin lógica de negocio (generacion.py: lo común de las
                     siete descargas que se generan en segundo plano)
  servicios/         toda la lógica; no importan nada de fastapi
  tests/             pytest + benchmark.py; excel_real/ (comprobar_reglas.ps1 + casos_reglas.py:
                     comprueban con Excel de escritorio, por COM, los libros que escribe «Poner
                     reglas de captura»; a mano, fuera de pytest)
  herramientas/      comandos de consola para quien instala el servidor: usuarios.py (primer
                     administrador, recuperar), respaldo.py (copia de la base), medir_contrasena.py,
                     actividad.py (verificar y exportar el registro de actividad; sólo lee),
                     entorno.py (normalizar el dominio del túnel y editar /etc/cruce_fuzzy/entorno:
                     añadir y quitar hosts, poner ajustes; la usa instalar.sh, como root)
frontend/src/
  App.tsx            elige entre los nueve asistentes y gestiona una sesión por tarea
  estado/            un reductor por asistente
  servicios/         cliente de la API, formateo y pestanas.ts (avisos entre pestañas)
  componentes/       piezas reutilizables por todas las pantallas: el ui-kit (useSondeo.ts sigue una tarea;
                     useGeneracion.ts, una descarga generada)
  pasos/             asistente de CRUCE (AsistenteCruce + un componente por paso)
  consolidacion/     asistente de CONSOLIDACIÓN (idem)
  separar/           asistente de SÓLO SEPARAR un archivo, sin consolidar
  duplicados/        asistente de ENCONTRAR DUPLICADOS dentro de un archivo
  comparar/          asistente de COMPARAR DOS VERSIONES de un archivo
  unir/              asistente de UNIR VARIOS ARCHIVOS en uno
  limpiar/           asistente de LIMPIAR COLUMNAS de un archivo (espacios, mayúsculas, acentos)
  revisar/           asistente de REVISAR UN ARCHIVO (señala las celdas mal capturadas)
  reglas/            asistente de PONER REGLAS DE CAPTURA a un archivo (listas, límites, dependencias);
                     el editor de reglas, EditorReglas.tsx, está en componentes/ porque Separar lo reutiliza
  acceso/            pantallas de entrar, cambiar la contraseña, usuarios, actividad y el menú de la persona
  tipos/             espejo de los esquemas pydantic
frontend/ui-kit/     la página con las piezas y los valores de la interfaz, vivos (`npm run dev`, en
                     /ui-kit/); no va en el build. Las reglas, en diseno.md
backend/rust/cruce_xlsx/   crate de Rust (PyO3 y rust_xlsxwriter): el escritor .xlsx de las descargas;
                     Cargo.toml con versiones exactas y Cargo.lock en git; sus pruebas, con cargo test
```

Los scripts van en `scripts/`: `iniciar.bat` arranca la aplicación, `.githooks/` (en la raíz) frena los commits y las subidas con algo de la instalación propia (README, «Antes del primer commit»), `bajar-copia-base.ps1` baja a una PC
la copia diaria de la base de la Raspberry (README, «Sacar las copias de la base a otra PC»)
`construir_rust.ps1` compila las dos ruedas del escritor .xlsx (Windows y Linux ARM) en
`ruedas/` con su `SHA256SUMS`, y `empaquetar.bat` (lógica en
`empaquetar.ps1`) la guarda en un `.zip` sin dependencias ni datos (tampoco
`backend\datos`, la base de usuarios). Si se añade una carpeta generada, de
dependencias o con datos, hay que excluirla también ahí **y en `.gitignore`**: el
código vive en git (`https://github.com/raulperod/cruce-fuzzy`, **público**: nada de la instalación propia entra en él; véase en «Decisiones ya tomadas» la del repositorio público), y los dos deben
dejar fuera lo mismo, salvo `frontend/dist` y `ruedas/`, que van en el `.zip` pero no en git
(se construyen; `backend/rust/cruce_xlsx/target/` no va en ninguno). Los saltos de línea los fija `.gitattributes` (Unix salvo `.bat` y
`.ps1`): un tipo de archivo nuevo de Windows va ahí.

El despliegue en la Raspberry Pi 5 (spec `docs/superpowers/specs/2026-11-04-despliegue-raspberry-design.md`;
README: «Servidor en la Raspberry»), con el acceso desde fuera por Cloudflare (spec
`docs/superpowers/specs/2026-11-05-acceso-cloudflare-design.md`; README: «Acceso desde fuera
(Cloudflare)»), vive en `scripts/` y en `despliegue/`:

```
scripts/
  instalar.sh          instalación (10 pasos; el 6, opcional: el túnel y las actualizaciones
                       automáticas; repetible sin pisar ajustes, token, datos ni administrador)
  actualizar.sh        pasar a la versión del .zip, con vuelta atrás sola; --volver, a mano
  comprobar.sh         estado de todo; --pruebas: suite, scrypt, benchmark y las dos colas
                       (--concurrencia) en un venv aparte
  iniciar.sh           el iniciar.bat de Linux (127.0.0.1, sin usuarios, lista de Linux)
despliegue/
  comun.sh           funciones y rutas de la Pi que cargan los tres primeros (un solo sitio)
  cruce-fuzzy.service, cruce-fuzzy-respaldo.service y .timer   unidades de systemd
  cruce-fuzzy-caddy.service                                     el Caddy propio (no el caddy.service del
                                                                sistema, que puede ser de otro proyecto),
                                                                con DynamicUser: su autoridad, en
                                                                /var/lib/private/cruce_fuzzy-caddy
  cruce-fuzzy-tunel.service                                     el túnel (cloudflared), sólo con el paso 6
                                                                y si no hay ya el conector de otro proyecto
  cruce-copia-reciente.sh                                       la copia diaria más reciente, por la salida;
                                                                se instala a mano en /usr/local/sbin con su
                                                                regla de sudo (README), para bajar-copia-base.ps1
  60-cruce-fuzzy-tunel.conf                                     sysctl: búferes de red del túnel propio
  20cruce-fuzzy-periodico, 52cruce-fuzzy-actualizaciones        apt: unattended-upgrades diario, también
                                                                de pkg.cloudflare.com y de los backports de
                                                                Debian (Caddy), reinicio a las 04:00
  Caddyfile.plantilla, entorno.plantilla                        con marcadores @@IP@@ y @@MAX_SUBIDA_MB@@
```

Los `.sh` y todo `despliegue/` van en UTF-8 sin BOM, con **saltos de Unix** (con
los de Windows bash falla con un `$'\r'` incomprensible) y `set -euo pipefail`;
se lanzan con `sudo bash …` porque el `.zip` no guarda el permiso de ejecución.
Aquí no se ejecutan: `test_scripts.py` lee su texto y vigila lo que sólo se vería
en la Pi (saltos, marcadores, que instalar no pise nada, la vuelta atrás…), y
lanza `empaquetar.ps1` para ver que el `.zip` los lleva byte a byte. Lo demás se ha
comprobado en contenedores (Debian 13 ARM, Caddy 2.6.2; el paso del túnel, en
`debian:trixie` de amd64) y lo que falta está en el
README («Qué se ha probado y qué no»): **no se da por probado lo que no se ha
podido probar aquí**.

La aplicación tiene **nueve trabajos** que comparten sesión, lectura de archivos y
componentes:

| | Servicios | Rutas |
|---|---|---|
| Cruzar dos archivos | `cruce_fuzzy.py`, `cruce_varios.py` (unir columnas y comparar varios datos con su peso), `abreviaturas.py` (la lista y las propias; las aplica `normalizacion.py`), `revision_cruce.py` (las decisiones a mano), `generacion_salida.py` | `rutas/cruce.py`, `rutas/salida.py` |
| Consolidar un base | `consolidacion.py`, `escritura_base.py` | `rutas/consolidacion.py` |
| Separar un archivo | `consolidacion.agrupar_por_columnas`, `escritura_base.separar_por_columna` | las de separar de `rutas/consolidacion.py` (con la sección opcional `reglas`, que usa `escritura_reglas` y `reglas_validacion`) |
| Encontrar duplicados | `duplicados.py` (reutiliza `cruce_fuzzy.preparar_lado` y `generacion_salida.escribir`), `depuracion.py` (qué filas se conservan) | `rutas/duplicados.py` |
| Comparar dos versiones | `comparacion.py` (usa de Consolidar la clave y su índice), `escritura_base.escribir_version_marcada`, `generacion_salida.escribir_libro_xlsx` | `rutas/comparacion.py` |
| Unir varios archivos | `union.py`, `escritura_base.escribir_union_con_formato` | `rutas/union.py` |
| Limpiar columnas | `limpieza.py` (usa `config.particulas_titulo`), `escritura_base.escribir_limpieza`, `generacion_salida.escribir_csv_limpio` y `escribir_xlsx` (para `.xls` y para «sólo los datos» de un `.xlsx`, `formato: "datos"`) | `rutas/limpieza.py` |
| Revisar un archivo | `claves_oficiales.py` (CURP, RFC y nombre, valor a valor), `revision_archivo.py` (las revisiones, la propuesta y las hojas del informe), `escritura_base.escribir_revision_marcada`, `generacion_salida.escribir_libro_xlsx` | `rutas/revision.py` |
| Poner reglas de captura | `reglas_validacion.py` (planifica: valida lo pedido y lo convierte en validaciones y colores de Excel, sin openpyxl), `escritura_reglas.py` (las escribe en una copia del libro; también la hoja `Reglas_listas`, el bloqueo y la protección), `proteccion_excel.py` (el hash SHA-512 de la contraseña), `generacion_salida.escribir_xlsx` (para `.csv` y `.xls`) | `rutas/reglas.py` (y `rutas/generacion.py`); esquemas en `modelos/reglas.py` |
| Las copias con formato (todas) | `imagenes.py` (qué dibujos se conservan y de cuáles se avisa), `vinculos_externos.py` | |
| Configuraciones guardadas (todas salvo unir) | `configuraciones.py` | `rutas/configuracion.py` |

Aparte de los nueve trabajos, el **control de usuarios** es transversal y
está apagado por defecto (`autenticacion_activada`):

| | Servicios | Rutas |
|---|---|---|
| Base SQLite (WAL) | `base_datos.py` (abre, crea el esquema, errores en español) | |
| Usuarios y contraseñas | `usuarios.py` (`AlmacenUsuarios`) | `rutas/usuarios.py` (administración) |
| Entradas (cookie) | `entradas.py` (`AlmacenEntradas`) | `rutas/acceso.py` (entrar, salir, yo, contraseña) |
| Los dos almacenes del proceso | `acceso.py` (`almacenes`, `preparar_almacenes`) | |
| Punto único de control | | `rutas/dependencias.py` (`verificar_acceso`, `UsuarioActual`, `exigir_administrador`) |
| Primer administrador y recuperación | | `herramientas/usuarios.py` (`python -m herramientas.usuarios`) |
| Registro de actividad: apuntar, cadena, purga, consulta, verificar | `actividad.py` (`AlmacenActividad`, `CLAVES_DETALLE`, `ColaApuntes`, `PurgaDiaria`) | `rutas/actividad.py` (listado, CSV, integridad; sólo administradores) |
| El CSV del registro | `actividad_csv.py` (aparte: necesita polars y el escape de fórmulas) | |
| Apuntar desde una ruta | | `rutas/dependencias.py` (`Apuntador`, `ApuntadorActual`) |
| Registro del servidor (`logging`): trazas sin el texto del error | `registro_servidor.py`; lo instala `main.py` | |
| Estado del servidor: qué se mide y cuándo avisa | `estado_servidor.py`; los trabajos, `RegistroTareas.trabajos` | `rutas/estado.py`; esquemas en `modelos/estado.py` |
| Comprobar y exportar el registro desde la consola | | `herramientas/actividad.py` (`python -m herramientas.actividad`, sólo lee) |

Los esquemas de lo demás están en `modelos/acceso.py` y `modelos/actividad.py`. En la
interfaz, `acceso/` (el registro en `acceso/PantallaActividad.tsx`, con sus tipos
y el texto de cada apunte en `tipos/actividad.ts`) y `servicios/pestanas.ts`; la
puerta de acceso es el `App` de `App.tsx`, y la aplicación de siempre es
`Aplicacion`.

«Separar un archivo» no tiene servicios ni rutas propios: sube el archivo a la
ranura del base y reutiliza la separación de la consolidación. En la interfaz,
los dos sitios comparten `componentes/SepararPorColumnas.tsx`.

Las **siete descargas que se generan** (la salida del cruce, la de duplicados, la de
unir, el informe de comparar, la descarga de consolidar, la copia con reglas de «Poner reglas
de captura» y la de Revisar) van en segundo plano con
`rutas/generacion.py` (`lanzar_generacion`): la `POST` de siempre responde 202 con
`id_tarea` (`RespuestaLanzamientoTarea`), y se siguen con `<POST>/{id_generacion}/progreso`
y `/resultado`, que da la `RespuestaSalida` de antes. En la interfaz,
`componentes/useGeneracion.ts` (gancho y `esperarGeneracion`) y `EsperaGeneracion.tsx`.

Todo trabajo en segundo plano pasa por el **planificador de dos colas**
(`servicios/tareas.py`, `registro_tareas`): una pesada de `hilos_pesados` hilos y una
ligera de `hilos_ligeros`, con turnos por persona. El dueño lo pone `lanzar_trabajo`
(`rutas/dependencias.py`); el peso (`servicios/peso.py`), la ruta al lanzar, con una
función pequeña junto a ella; y, si es una copia con openpyxl, también su tope de
celdas (`comprobar_tope_openpyxl`) y su marca de exclusiva (`es_exclusiva`). Véase
«Decisiones ya tomadas».

**Regla de dependencias**: `servicios/` no sabe que existe FastAPI. Las rutas
traducen entre HTTP y los servicios. Así el núcleo se prueba sin levantar nada.

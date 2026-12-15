# Comparar dos versiones — especificación

Fecha: 9 de octubre de 2026 · Estado: **pendiente de revisión**

## 1. Para qué

En la oficina se reparte un archivo a un área y el área lo devuelve. Antes de
aceptarlo hay que saber **qué tocó**: qué filas añadió o quitó y qué celdas
cambió. Hoy se hace a ojo, o consolidando para ver el informe, cosa que no
sirve si no se quiere escribir nada ni si interesan todas las columnas.

Esta quinta tarea, **«Comparar dos versiones»**, recibe la versión original y
la nueva de un archivo, empareja sus filas por una columna clave y devuelve
dos cosas:

- un **informe de diferencias**;
- una **copia de la versión nueva con los cambios marcados** en color.

**Éxito** es que, con un archivo devuelto real, la persona suba las dos
versiones, confirme la clave, pulse «Comparar» y vea en pantalla qué cambió,
con el veredicto primero. Después descarga el informe y la copia marcada para
revisarla en Excel. Ninguno de los dos archivos subidos se modifica.

### Lo que dijo la persona usuaria / lo que se supone

| Dicho | Supuesto |
|---|---|
| Resultado: **las dos cosas** (informe y versión nueva marcada) | La copia marcada se revisa en Excel con el formato del original |
| Emparejar filas **por una columna clave** | Un folio, CURP o clave que no cambia entre versiones |
| Uso normal: **ver qué cambió un área** antes de aceptar su archivo | Las columnas suelen ser las mismas; a veces se añade o quita alguna |
| Enfoque: **motor propio que reutiliza las piezas de Consolidar** (clave, índice, comparación canónica, apertura del libro con openpyxl) | Es sólo lectura: no se tocan las reglas de escritura de Consolidar |

### Diferencia con «Consolidar»

| | Consolidar | Comparar |
|---|---|---|
| Escribe | Sí, en una copia de la base | No |
| Columnas | Sólo las parejas elegidas | Todas las comunes, menos las desmarcadas |
| Celda vaciada | No borra salvo que se pida | Cuenta como cambio («borrado») |
| Filas nuevas | Se informan, no se añaden | Se informan como «añadidas» |
| Filas que faltan | No se consideran | Se informan como «quitadas» |
| Archivos devueltos | Varios | Exactamente dos versiones |

## 2. Alcance

**Dentro:**
- subir las dos versiones (Excel o CSV, eligiendo hoja);
- elegir la clave de cada una y sus opciones;
- elegir qué columnas comunes se comparan;
- comparar en segundo plano con progreso y cancelación;
- ver el veredicto, las cifras, los cambios por columna y la vista previa
  (cambios, añadidas, quitadas);
- descargar el informe (`.xlsx`) y la versión nueva marcada (sólo si es
  `.xlsx`);
- guardar y cargar la configuración.

**Fuera de esta versión:**
- comparar sin clave (por posición);
- comparar la clave por parecido;
- más de dos versiones;
- aplicar los cambios (eso es Consolidar);
- informe en CSV.

## 3. El motor (`servicios/comparacion.py`)

Sin FastAPI, como todo `servicios/`.

### 3.1 Entrada

| Dato | Regla |
|---|---|
| `original`, `nueva` | `pl.DataFrame` con las columnas necesarias, leídas del Parquet de cada ranura |
| `columna_clave_original`, `columna_clave_nueva` | Una columna de cada versión |
| `opciones_clave` | `OpcionesClave` de Consolidar (recortar espacios y sin mayúsculas por defecto; acentos y ceros a la izquierda, desactivados) |
| `columnas_excluidas` | Nombres de columnas comunes que no se comparan |
| `progreso` | La función de `servicios/tareas.py` |

### 3.2 Columnas comunes

- **Qué es común:** una columna es común si su nombre coincide en las dos
  versiones con `configuraciones.forma_canonica` (sin distinguir mayúsculas,
  acentos, espacios ni `_`).
- **Cuál se compara:** cada común se compara con la de la otra versión que le
  corresponde.
- **Qué se excluye:** las dos columnas clave, y las de `columnas_excluidas`
  (por nombre de la versión original).
- **Las que no son comunes:** se informan como «sólo en la original» o «sólo
  en la nueva».
- **Nombres repetidos:** si dos columnas de una misma versión dan la misma
  forma canónica, ninguna de las dos se considera común y se informa.

### 3.3 Pasos

1. **Clave**:
   - `consolidacion.normalizar_clave` en cada versión;
   - índice clave → fila con la misma lógica que `_indice_por_clave`
     (claves vacías y repetidas fuera, como incidencias, con sus filas);
   - el índice se extrae a una función pública reutilizable si hace falta,
     sin cambiar su comportamiento en Consolidar.
2. **Emparejar**: unión completa por clave en polars.
   - Clave sólo en la nueva → **añadida**.
   - Clave sólo en la original → **quitada**.
   - En las dos → **emparejada**.
3. **Comparar** cada columna común de las filas emparejadas:
   - con `normalizacion.canonizar_par`, vectorizado por columna;
   - las fechas se comparan como fechas, los espacios de los extremos no
     cuentan y `"007"` contra `"007"` no cambia.
   - Tipo de cambio, como `consolidacion._clasificar`:
     - **relleno**: estaba vacía, ahora tiene dato;
     - **borrado**: tenía dato, ahora está vacía;
     - **modificado**: el resto.
   - **Antes** y **después** se guardan como texto **tal como venían**
     (`a_texto`), no en forma canónica.
4. **Progreso** por columna comparada («comparando», hechas, total).

### 3.4 Salida

`ResultadoComparacion`, guardado en la sesión:

| Parte | Contenido |
|---|---|
| `cambios` | `pl.DataFrame`: `clave`, `fila_original`, `fila_nueva`, `columna` (nombre en la nueva), `tipo`, `antes`, `despues`. Orden: por `fila_nueva`, y dentro por el orden de las columnas en la nueva |
| `filas_anadidas` | Índices de fila de la nueva, en orden |
| `filas_quitadas` | Índices de fila de la original, en orden |
| `columnas_comparadas` | Pares (nombre en la original, nombre en la nueva), en el orden de la nueva |
| `solo_original`, `solo_nueva` | Nombres de columna |
| `incidencias` | Las de Consolidar (`Incidencia`), con origen «versión original» o «versión nueva» |
| `estadisticas` | Ver abajo |

`estadisticas`:
- `filas_original`, `filas_nueva`;
- `emparejadas`, `anadidas`, `quitadas`;
- `filas_con_cambios`, `celdas_cambiadas`;
- `rellenos`, `borrados`, `modificados`;
- `cambios_por_columna`: lista de (columna, cantidad), de más a menos;
- `segundos_total`.

Si la clave tiene **un solo valor distinto** en una versión con más de una
fila, se lanza `ConfiguracionInvalida` («La columna clave tiene el mismo valor
en todas las filas: no sirve para emparejar.»). El motivo es el mismo que en
Consolidar.

### 3.5 Rendimiento

Una unión exacta y comparaciones por columna en polars, sin comparación
difusa ni bucles por fila. Se añade un caso a `tests/benchmark.py`
(`--comparar`, 100 000 filas y 10 columnas con un 5 % de cambios) y **no se
afirma ninguna cifra sin medirla**.

## 4. Las descargas

Las dos se generan bajo demanda, se borran al servirlas (`GET /descargas/{id}`)
y **nunca escriben sobre un archivo subido**.

### 4.1 Informe de diferencias

**Nombre:** `<nombre de la nueva>_comparacion.xlsx`. Es un libro con varias
hojas.

| Hoja | Contenido |
|---|---|
| **Resumen** | Las cifras de 3.4, los cambios por columna, las columnas sólo en una versión, las incidencias (tipo y cantidad), y los nombres de los dos archivos y de las claves |
| **Cambios** | `CLAVE`, `COLUMNA`, `TIPO` (`relleno`/`borrado`/`modificado`), `ANTES`, `DESPUES`, `FILA_ORIGINAL`, `FILA_NUEVA` (números de fila de Excel: índice + 2) |
| **Añadidas** | `FILA_NUEVA` y todas las columnas de la nueva, para esas filas |
| **Quitadas** | `FILA_ORIGINAL` y todas las columnas de la original, para esas filas |
| **Incidencias** | `VERSION`, `TIPO`, `CLAVE`, `FILA` |

- **Hojas vacías:** las hojas sin filas no se crean; el Resumen, siempre.
- **Escritor:** se añade a `generacion_salida.py` una función
  `escribir_libro_xlsx(hojas: list[tuple[str, pl.DataFrame]], ruta, max_filas)`
  con el mismo formato que `escribir_xlsx`:
  - cabecera en negrita, fila fija y autofiltro;
  - escape de fórmulas y modo de memoria constante;
  - `DemasiadasFilas` si una hoja pasa del máximo, nombrando la hoja.

### 4.2 Versión nueva marcada

**Nombre:** `<nombre de la nueva>_marcado.xlsx`.

**Cuándo se ofrece:** sólo si la nueva es un `.xlsx`. Con un CSV o un `.xls`
la API responde con un error claro y la interfaz desactiva el botón y
explica el motivo.

**Cómo se hace:**
1. Se abre el archivo subido con `escritura_base._abrir_libro`, que conserva
   la extensión x14: listas desplegables y formato condicional.
2. Se toma la hoja elegida.
3. Se comprueba con `verificar_correspondencia` que las cabeceras de la fila
   1 coinciden con las columnas leídas. Si no cuadran, se aborta con un
   mensaje, como en Consolidar; por ejemplo, con un título encima.
4. Se guarda en un archivo nuevo de la sesión.

**Marcas:**

| Qué | Marca |
|---|---|
| Celda modificada o rellenada | Fondo `#FFF2CC` y comentario «Antes: X», o «Antes: (vacía)» si era un relleno |
| Celda borrada | Fondo `#FFF2CC` y comentario «Antes: X (ahora vacía)» |
| Fila añadida | Fondo `#E2F0D9` en las celdas de la fila, hasta la última columna con cabecera |

- **Hoja «Leyenda»** al final, con:
  - los dos colores y qué significan;
  - cuántas filas se quitaron (no se pueden marcar porque no están) y que se
    ven en el informe;
  - si se superó el tope, que los comentarios se omitieron.
- **Tope de comentarios:** con más de `ajustes.max_comentarios_marcado`
  (**5 000**) celdas cambiadas, sólo se pone el color, sin comentarios.
- **Cómo se genera:** se mide con 100 000 filas.
  - Si tarda **más de 5 s**, se genera como tarea en segundo plano con
    progreso, como al separar.
  - Si no, como petición normal en `asyncio.to_thread`.
  - La decisión, con su cifra, queda en `CLAUDE.md`.

## 5. La API (`rutas/comparacion.py`)

- **Subida:** los archivos se suben con el endpoint de siempre: la original a
  la ranura `a` y la nueva a la `b`, en la sesión propia de la tarea.
- **Prefijo:** `/api/sesion/{id}/comparacion`.

| Método y ruta | Qué hace |
|---|---|
| `GET /columnas` | Columnas comunes (con su nombre en cada versión), sólo en una y sólo en otra; columna clave propuesta en cada versión |
| `POST ""` (202) | Valida `SolicitudComparacion` y lanza la tarea |
| `GET /{id_tarea}/progreso` | Igual que el cruce |
| `DELETE /{id_tarea}` | Cancela |
| `GET /{id_tarea}/resumen` | Las estadísticas, las columnas sólo en una versión, las incidencias y si la nueva admite copia marcada |
| `POST /{id_tarea}/vista_previa` | `{vista: "cambios" \| "anadidas" \| "quitadas", columna: str \| null, limite: 1–200, desplazamiento}`. Con `cambios`, las filas de la tabla de cambios; con las otras, las filas completas |
| `POST /{id_tarea}/informe` | Genera el informe y devuelve `RespuestaSalida` |
| `POST /{id_tarea}/marcado` | Genera la copia marcada y devuelve `RespuestaSalida`, o lanza la tarea si se decide en 4.2 |

**Clave propuesta:**
- Es la común con más valores distintos y sin vacíos ni repetidos, entre las
  de tipo texto o entero.
- Si ninguna es única, la más única de ellas.
- Se usa `describir_columnas` (ya informa de los valores distintos).

**`SolicitudComparacion`:**
- `columna_clave_original`, `columna_clave_nueva`: 1–300 caracteres, y deben
  existir;
- `opciones_clave`: `OpcionesClaveEntrada`;
- `columnas_excluidas`: lista de hasta 500 nombres de 1–300 caracteres.

**Seguridad:** repasar la lista de `CLAUDE.md`.
- identificador de sesión validado;
- nombres de archivo generados;
- registros sólo con cifras (filas, columnas, cambios, milisegundos);
- escape de fórmulas;
- el archivo subido no se modifica; la copia marcada se escribe en uno nuevo;
- verificar la correspondencia antes de escribir por posición.

## 6. Interfaz

### 6.1 Inicio

- **Quinta tarjeta, «Comparar dos versiones»**, con el ejemplo «Por ejemplo,
  un archivo que repartió y le devuelven: qué filas añadieron o quitaron y qué
  celdas tocaron».
- **Color: violeta**, en `data-tarea="comparar"`. Se comprueba el contraste
  AA en claro y oscuro: el acento sobre la superficie y sobre su fondo suave,
  y el texto blanco sobre el sólido.
- **Rejilla:** `md:grid-cols-2 lg:grid-cols-3` (3 + 2 en pantalla ancha).
- **Introducción:** la menciona.
- **`iniciar.bat`:** su mensaje la nombra.

### 6.2 Pasos (`frontend/src/comparar/`, reductor `estado/comparar.ts`)

| Paso | Contenido |
|---|---|
| **1. Archivos** | Zonas «Versión original» y «Versión nueva», con elección de hoja (`ResumenArchivo`). «Usar una configuración guardada» |
| **2. Clave y columnas** | Ver abajo |
| **3. Diferencias** | `EncabezadoPaso naturaleza="lectura"` con el texto «Sólo lectura: los archivos que subió no se modifican». Ver 6.3 |

**Paso 2, «Clave y columnas»:**
- **Columna clave de cada versión:**
  - propuesta por `GET /columnas`;
  - con sus cifras (con dato, distintos, vacíos);
  - si tiene repetidos, aviso «Esta columna repite valores: esas filas no se
    podrán comparar».
- **«Opciones de la clave»**, plegadas: las casillas de Consolidar.
- **«Columnas que se comparan»:**
  - casillas de las comunes, todas marcadas;
  - un enlace «Desmarcar todas / Marcar todas»;
  - debajo, «Sólo en la original: …» y «Sólo en la nueva: …».
- **Botón principal «Comparar»**, con barra de progreso y «Cancelar».
  Bloqueado si no hay clave en alguna versión o ninguna columna marcada.

### 6.3 Diferencias

1. **Veredicto**:
   - con cambios: «El archivo nuevo cambió N celdas en M filas, añadió A
     filas y quitó Q»; se omite lo que valga cero;
   - sin cambios: «Las dos versiones son iguales en las K columnas
     comparadas»;
   - con incidencias: un aviso aparte, por ejemplo «5 claves repetidas: sus
     filas no se compararon»; el detalle de esas filas va en la hoja
     «Incidencias» del informe.
2. **Cifras**, sueltas: filas emparejadas, añadidas, quitadas y celdas
   cambiadas.
3. **«Qué columnas cambiaron»**:
   - una lista con la cantidad de cada una, de más a menos;
   - pulsar una filtra la vista previa por esa columna, y «Todas» quita el
     filtro.
4. **Vista previa**:
   - `ControlSegmentado` con «Cambios / Añadidas / Quitadas» y sus cuentas;
   - en «Cambios», las columnas Clave, Columna, Tipo (`Etiqueta`) y
     «Antes → Después»;
   - en las otras dos, las filas completas;
   - «Ver más» hasta 200.
5. **Descargas**:
   - `AccionPrincipal` «Descargar el informe»;
   - botón secundario «Descargar la versión nueva marcada»; si no es `.xlsx`,
     desactivado con la explicación «La versión nueva es un CSV: sólo se
     puede marcar un libro de Excel»;
   - «Guardar configuración»;
   - al pie: «¿Quiere aplicar estos cambios a su base? Use «Consolidar un
     archivo base».»

### 6.4 Lo común

- sesión propia;
- «Otra tarea» y «Terminar y borrar», con aviso si no se descargó el informe;
- `sessionStorage`;
- cambiar un archivo, una hoja, la clave, sus opciones o las columnas quita
  el resultado;
- mientras la comparación corre, la barra de pasos no deja salir, y los
  fallos sueltos del sondeo se toleran, como en las demás tareas;
- móvil y modo oscuro.

## 7. Configuraciones guardadas

- **Tarea nueva:** `"comparar"`, con la sección:

  | Campo | Regla |
  |---|---|
  | `columna_clave_original`, `columna_clave_nueva` | 1–300 caracteres |
  | `opciones_clave` | `OpcionesClaveEntrada` |
  | `columnas_excluidas` | Hasta 500 nombres |

- **Versión del formato:** `version` sigue en 1.
- **Por qué las excluidas y no las incluidas:** una columna nueva el mes
  siguiente se compara sin tocar la configuración.
- **Emparejamiento:** las claves se buscan en las ranuras `a` y `b` con las
  reglas de siempre. Las sugeridas se confirman en el paso 2 (`MarcaColumna`).
- **Columnas excluidas:**
  - se emparejan contra las comunes por forma canónica;
  - las que no aparecen se ignoran sin aviso, porque ya no hay nada que comparar;
  - **no** se sugieren por parecido: excluir una columna equivocada ocultaría
    cambios.
- **Nombre propuesto:** «Comparar por {clave original}».

## 8. Pruebas (pytest)

`tests/test_comparacion.py` (motor):
- emparejar por clave con las opciones de clave (espacios, mayúsculas, ceros);
- filas añadidas y quitadas, en orden;
- los tres tipos de cambio, con antes y después tal como venían;
- una fecha guardada como fecha contra la misma escrita como texto: sin
  cambio;
- claves vacías y repetidas, en cada versión, fuera y como incidencias;
- clave con un solo valor: error;
- columnas comunes por forma canónica, sólo en una versión, nombres que
  chocan;
- columnas excluidas;
- dos versiones idénticas: cero cambios;
- orden de la tabla de cambios;
- cancelar.

`tests/test_generacion_salida.py`:
- `escribir_libro_xlsx`: varias hojas, formato, escape y tope por hoja.

`tests/test_escritura_base.py`, la copia marcada:
- fondo y comentario en la celda cambiada;
- fila añadida en verde;
- hoja Leyenda;
- tope de comentarios;
- conserva formato y listas desplegables, también x14 (`libro_como_excel`);
- rechazo si las cabeceras no cuadran;
- el original no cambia.

`tests/test_api_comparacion.py`:
- recorrido completo, `GET /columnas` con la clave propuesta;
- vista previa en sus tres vistas y con filtro de columna;
- informe con sus hojas, sin crear las vacías;
- copia marcada, y su rechazo con un CSV;
- errores con su envoltorio;
- resumen antes de terminar (409);
- registros sin datos;
- `DemasiadasFilas` en una hoja.

Configuraciones (`test_configuraciones.py`, `test_api_configuracion.py`):
- la sección nueva y sus límites;
- otra tarea;
- emparejamiento de las claves y de las excluidas.

**Antes de darlo por terminado:**
- pytest, ruff, mypy, `npm run verificar` y `npm run build`;
- el benchmark;
- prueba en el navegador en claro, oscuro y móvil, con un ejemplo nuevo.

## 9. Documentación y entregables

- **Ejemplos:** `ejemplos/crear_ejemplos.py` genera `version_original.xlsx` y
  `version_devuelta.xlsx`, con:
  - una lista desplegable y color de cabecera;
  - cambios de los tres tipos;
  - una fila añadida y otra quitada;
  - una fecha escrita de otra forma, que no debe salir como cambio;
  - una clave repetida;
  - una columna añadida.
- **`iniciar.bat`:** comprueba el último ejemplo.
- **README:**
  - la quinta tarea, con su sección;
  - el rendimiento medido;
  - la tabla de pruebas.
- **`CLAUDE.md`:**
  - en la estructura y la tabla de trabajos, `comparar/`, `comparacion.py` y
    `rutas/comparacion.py`;
  - las decisiones: sólo lectura; todas las comunes menos las excluidas; las
    excluidas, y no las incluidas, en la configuración; la copia marcada,
    sólo `.xlsx` y con la correspondencia verificada; el tope de
    comentarios; el modo de generación medido;
  - las cifras de referencia;
  - la tabla de pruebas;
  - «cuatro trabajos» pasa a «cinco».
- **`empaquetar.ps1`:** sin cambios, salvo que aparezca alguna carpeta
  generada nueva.

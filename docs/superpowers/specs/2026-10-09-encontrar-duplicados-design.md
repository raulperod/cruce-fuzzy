# Encontrar duplicados — especificación

Fecha: 9 de octubre de 2026 · Estado: **pendiente de revisión**

## 1. Para qué

En los padrones y listados de la oficina la misma persona aparece a veces dos
o más veces: capturada en momentos distintos, con el nombre escrito distinto
(«José Pérez López», «JOSE PEREZ LOPEZ», «Jose Peres Lopez»). Hoy no hay forma
de encontrarlas sin revisar a ojo o cruzar el archivo contra sí mismo, que da
cada pareja dos veces y empareja cada fila consigo misma.

Esta cuarta tarea, **«Encontrar duplicados»**, recibe **un solo archivo** y
devuelve ese archivo con las filas que parecen la misma **agrupadas y
marcadas**, para decidir en Excel qué hacer con cada grupo.

**Éxito** es que, con un padrón real, la persona suba el archivo, elija la
columna del nombre (y si quiere, una que deba coincidir exacta, como la fecha
de nacimiento), pulse «Buscar duplicados» y descargue un Excel donde cada
grupo de posibles duplicados está junto, numerado, con su parecido, y con los
grupos dudosos señalados para revisarlos primero.

### Lo que dijo la persona usuaria / lo que se supone

| Dicho | Supuesto |
|---|---|
| El resultado es **el archivo marcado** (no un informe de parejas ni borrar filas) | Quien decide qué fila se queda es una persona, en Excel |
| Se compara **una columna por parecido + otra opcional exacta** | La exacta suele ser fecha de nacimiento, CURP parcial, municipio… |
| Las cadenas (A≈B, B≈C) van **juntas en un grupo, y se avisa** si no todos se parecen entre sí | Es preferible un grupo de más señalado que perder un duplicado |
| Enfoque: **motor propio** reutilizando la limpieza y la comparación por bloques del cruce; el resultado son **sólo datos** (xlsx/csv), no una copia con el formato del original | |
| Incluir la tarea en las **configuraciones guardadas** | Es un trabajo que se repite cada mes con el mismo formato |

## 2. Alcance

**Dentro:** subir un archivo (Excel o CSV, eligiendo hoja), elegir la columna
a comparar y opcionalmente una exacta, el umbral y las opciones avanzadas del
cruce; buscar en segundo plano con progreso y cancelación; ver cifras, veredicto
y vista previa por grupos; descargar en xlsx o csv sólo las filas con
duplicados o todas; guardar y cargar la configuración.

**Fuera de esta versión:** marcar, conservar o borrar duplicados desde la
pantalla; comparar más de una columna por parecido; conservar el formato del
archivo original (colores, anchos, validaciones); comparar dos archivos entre
sí (eso es el cruce).

## 3. El motor (`servicios/duplicados.py`)

Sin FastAPI, como todo `servicios/`.

### 3.1 Entrada

| Dato | Regla |
|---|---|
| Serie a comparar | La columna elegida, leída sola del Parquet (regla de rendimiento 4) |
| Serie exacta | Opcional; también leída sola |
| `umbral` | 0–100, **90** por defecto (más alto que el cruce: aquí un falso duplicado cuesta más) |
| `algoritmo`, `normalizacion` | Los mismos tipos y valores por defecto que el cruce |
| `informar` | La función de progreso de `servicios/tareas.py` |
| `cancelada` | Como en el cruce |

### 3.2 Pasos

1. **Limpiar y deduplicar** con `_preparar_lado` del cruce (se mueve a un
   módulo común o se importa; no se copia). Filas con el **mismo valor
   normalizado** son el mismo único y quedan en el mismo grupo con parecido
   100 sin compararse.
2. **Separar por la columna exacta**, si se eligió. Su valor se compara
   recortando espacios y sin distinguir mayúsculas (expresiones de polars).
   Con exacta, la unidad de deduplicación es el par (valor exacto, valor
   normalizado), y sólo se comparan pares con el mismo valor exacto.
3. **Comparar dentro de cada conjunto** con `rapidfuzz.process.cdist`
   (`workers=-1`, `dtype=np.uint8`, `score_cutoff=umbral`) **por bloques** de
   `ajustes.tamano_bloque` filas contra los únicos **posteriores** del mismo
   conjunto: cada pareja se calcula una vez y nunca un único contra sí mismo.
   Las parejas que superan el umbral se recogen con numpy (`np.nonzero`), sin
   recorrer la matriz en Python. Conjuntos de un solo único se saltan.
4. **Encadenar** con una unión-buscar (union-find) sobre los índices de los
   únicos: si A≈B y B≈C, A, B y C forman un grupo.
5. **Marcar grupos dudosos**: un grupo de 3 o más únicos se marca «revisar» si
   alguna pareja interna está por debajo del umbral. Se comprueba con un
   `cdist` del grupo contra sí mismo (los grupos son pequeños). Los grupos de
   más de `ajustes.max_filas_grupo_duplicados` (**50**) filas no se comprueban
   por dentro: se marcan «revisar» directamente, porque casi siempre indican
   un valor genérico o un umbral demasiado bajo.
6. **Volver a filas**: cada fila hereda el grupo de su único.

### 3.3 Casos especiales

| Caso | Tratamiento |
|---|---|
| Valor a comparar vacío (o vacío tras limpiar) | La fila no entra en ningún grupo; se cuenta en «sin dato» |
| Valor exacto vacío, habiendo columna exacta | La fila no se compara; se cuenta en «sin dato» |
| Un único que se repite sólo consigo mismo (todas sus filas son idénticas) | Es un grupo: son duplicados exactos |
| Mismo valor, distinto valor exacto | No son duplicados (para eso está la exacta) |

### 3.4 Salida del motor

Una tabla de índices (como el cruce: cambiar el formato de salida no obliga a
repetir la comparación), guardada en la sesión:

| Columna | Significado |
|---|---|
| `fila` | Índice de la fila original (0…n−1) |
| `grupo` | 1, 2, 3… numerado por **primera aparición** en el archivo; nulo si no tiene duplicados |
| `parecido` | Máximo parecido de esa fila con otra de su grupo (100 si hay otra idéntica tras limpiar) |
| `revisar` | Booleano, igual para todo el grupo |

Y un resumen: filas totales, grupos, filas en grupos, filas sin dato, grupos
por revisar, grupos de más de 50 filas. La numeración es **determinista**: los
mismos datos dan siempre los mismos grupos con los mismos números.

### 3.5 Rendimiento

Comparar un archivo consigo mismo por la mitad superior cuesta `u·(u−1)/2`
comparaciones (u = únicos): con 100 000 únicos, 5 000 millones, la mitad que
un cruce de 100 000 contra 100 000. Con la columna exacta el coste baja mucho,
pero aparecen muchos conjuntos pequeños: si un bucle sobre miles de conjuntos
resulta lento al medirlo, los conjuntos pequeños se juntan en un mismo `cdist`
con máscara. **No se afirma ninguna cifra sin medir**: se añade el caso al
`tests/benchmark.py` (10 000, 50 000 y 100 000 únicos, con y sin exacta) y las
cifras van al README y a la tabla de referencia de `CLAUDE.md`.

La estimación de tiempo que se muestra al lanzar usa la misma fórmula del cruce
con el número de comparaciones real.

## 4. La API (`rutas/duplicados.py`)

Fina, sin lógica. El archivo se sube con el endpoint que ya existe,
`POST /api/sesion/{id}/archivos/a` (la sesión es propia de esta tarea, así que
la ranura `a` no choca con nada), y la hoja con el de siempre.

| Método y ruta | Qué hace |
|---|---|
| `POST /api/sesion/{id}/duplicados` | Valida `SolicitudDuplicados` y lanza la tarea en segundo plano (202, `id_tarea`, únicos, segundos estimados) |
| `GET …/duplicados/{id_tarea}/progreso` | Igual que el cruce |
| `DELETE …/duplicados/{id_tarea}` | Cancela |
| `GET …/duplicados/{id_tarea}/resumen` | Las cifras de 3.4 |
| `POST …/duplicados/vista_previa` | Las primeras filas en orden de grupo (hasta 200), con filtro `todos` / `revisar` |
| `POST …/duplicados/descarga` | Genera el archivo (`formato`: `xlsx`/`csv`; `filas`: `duplicados`/`todas`) y lo sirve; se borra al servirlo |

`SolicitudDuplicados` (`modelos/duplicados.py`):

| Campo | Regla |
|---|---|
| `columna` | 1–300 caracteres; debe existir en el archivo |
| `columna_exacta` | Opcional, 1–300; debe existir y ser distinta de `columna` |
| `umbral` | `StrictInt`, 0–100, por defecto 90 |
| `algoritmo` | `Algoritmo` del cruce |
| `normalizacion` | `OpcionesNormalizacionEntrada` del cruce |

Seguridad (repasar la lista de `CLAUDE.md` al terminar): identificador de
sesión con `PATRON_ID`; nombres de archivo generados por nosotros; registros
con sólo cifras (filas, únicos, grupos, milisegundos), nunca nombres de columna
ni valores; escape de fórmulas en la escritura; el archivo subido no se toca.

## 5. El archivo de resultado

- **Columnas añadidas al principio**:
  - `GRUPO`
  - `PARECIDO`
  - `REVISAR` («sí» si el grupo está marcado, vacío si no)
  - `FILA_ORIGINAL` (número de fila en Excel: índice + 2, contando la cabecera)
- **Después, las columnas originales** tal cual, con sus tipos (los Excel
  conservan los suyos).
- **Si una columna original ya se llama** `GRUPO`, `PARECIDO`, `REVISAR` o
  `FILA_ORIGINAL`, la añadida lleva el sufijo `_DUP`.
- **Orden de las filas:** por grupo y, dentro de cada grupo, por fila original.
- **Con «Todas las filas»,** las que no tienen duplicados van al final, en su
  orden original y con `GRUPO` vacío.
- **Excel:**
  - se escribe con `escribir_xlsx` de `generacion_salida.py` (cabecera en
    negrita, fila fija, autofiltro, tope de filas);
  - se le añade una opción nueva: **sombrear un grupo sí y otro no** (gris
    muy claro / blanco), para distinguir dónde acaba cada grupo;
  - las demás salidas no cambian.
- **CSV:** el mismo contenido, sin sombreado.
- **Nombre del archivo:** `<nombre del archivo>_duplicados.xlsx` (o `.csv`),
  con el nombre saneado como en el resto de descargas.

## 6. Interfaz

### 6.1 Inicio

- **Una cuarta tarjeta: «Encontrar duplicados».**
  - Ejemplo: «Por ejemplo, un padrón donde la misma persona se capturó dos
    veces con el nombre escrito distinto».
  - Color propio: **verde azulado** (`data-tarea="duplicados"` en `index.css`,
    redefiniendo los mismos tokens de acento que las otras tres).
  - Se comprueba el contraste AA del color en claro y oscuro antes de fijarlo.
- **Las cuatro tarjetas van en dos columnas de dos** (una sola en móvil).
- **`App.tsx`:** gestiona también esta tarea, con su propia sesión del
  servidor.
- **Mensajes del arranque:** se actualiza el texto de `iniciar.bat` que nombra
  las tareas.

### 6.2 Pasos (`frontend/src/duplicados/`)

Un reductor `estado/duplicados.ts` y un componente por paso, como el cruce.

| Paso | Contenido |
|---|---|
| **1. Archivo** | Subir y elegir hoja, como en el cruce. Debajo, «Usar una configuración guardada». |
| **2. Columnas** | **Columna a comparar**, con valores de ejemplo y sus cifras (con dato, distintos, vacíos). **«Además, que coincida exacta» (opcional)**: segundo selector, con la línea «Así no se juntan dos personas distintas con el mismo nombre». Sin exacta, una pista suave lo sugiere sin bloquear. |
| **3. Similitud** | Deslizador del umbral en **90** con «Más alto: sólo los casi idénticos. Más bajo: encuentra más, pero con más falsos duplicados». «Opciones avanzadas» con fórmula y limpieza, las del cruce. Botón principal **«Buscar duplicados»**, barra de progreso y «Cancelar». |
| **4. Resultado** | Marcado «Sólo lectura: el archivo que subió no se modifica» (`EncabezadoPaso`, `naturaleza="lectura"`). |

### 6.3 Resultado

1. **Veredicto**, lo primero:
   - Con grupos por revisar: «Se encontraron 12 grupos con 30 filas · revise
     2 grupos en los que no todos se parecen», con «Ver los grupos por
     revisar» (pone el filtro).
   - Sin grupos por revisar: «Se encontraron 12 grupos con 30 filas».
   - Sin duplicados: «No se encontraron duplicados con un parecido de 90 o
     más», con «Ajustar el umbral» (vuelve al paso 3).
   - Si hay grupos de más de 50 filas, un aviso aparte: «Un grupo tiene 180
     filas: puede que el umbral sea demasiado bajo o que la columna tenga un
     valor genérico».
2. **Cifras**: filas, grupos, filas en grupos, filas sin dato. Se presentan
   sin sugerir que suman entre sí.
3. **Vista previa** (`TablaVistaPrevia`): filas en orden de grupo, sombreadas
   grupo sí, grupo no, con `GRUPO`, `PARECIDO` y `REVISAR` delante. Filtro
   «Todos los grupos» / «Por revisar».
4. **Tarjeta de descarga**: formato (Excel / CSV), «Sólo las filas con
   duplicados» / «Todas las filas», **«Descargar»** como acción principal y
   «Guardar configuración».

### 6.4 Lo común

- **Cabecera:** «Otra tarea» y «Terminar y borrar», con el aviso si no se ha
  descargado el resultado.
- **Al recargar:** el estado se guarda en `sessionStorage` y no se pierde
  mientras viva la sesión.
- **Cambios que invalidan el resultado:** cambiar el archivo, la columna, la
  exacta o una opción borra el resultado anterior, como en el cruce.
- **Móvil y modo oscuro:** el mismo cuidado que las otras tres tareas, con el
  objetivo táctil mínimo de `Boton`.

## 7. Configuraciones guardadas

- **Formato:** se añade `"duplicados"` a `tarea` y la sección `duplicados`:

  | Campo | Regla |
  |---|---|
  | `columna` | 1–300 caracteres |
  | `columna_exacta` | Opcional, 1–300 |
  | `umbral` | 0–100 |
  | `algoritmo`, `normalizacion` | Como en el cruce |

  - **`version` sigue en 1:** es un añadido, y los archivos de las otras
    tareas siguen siendo válidos.
  - **Una versión anterior de la aplicación rechaza el archivo** con su
    mensaje de «otra tarea» o de valor no válido, sin romperse.
- **Emparejamiento:**
  - `columna` y `columna_exacta` se buscan en el archivo de la ranura `a`;
  - se usan las mismas reglas: igual salvo la forma, si no la más parecida
    con umbral 80 y margen 5;
  - una sugerida se confirma en el paso 2, con `MarcaColumna`.
- **Al cargar:**
  - el umbral, la fórmula y la limpieza vienen de las opciones que devuelve
    el servidor, no del archivo crudo;
  - la franja «Usando…» se muestra como en las otras tareas.
- **Nombre propuesto al guardar:** «Duplicados por NOMBRE» (o «… y FECHA»).
- **Mensaje de tarea equivocada:** se añade «Encontrar duplicados» a los
  nombres de tarea.

## 8. Pruebas (pytest)

`tests/test_duplicados.py` (motor, sin levantar la aplicación):

- Duplicados exactos y escritos distinto («José Pérez» / «JOSE PEREZ» /
  «Jose Peres») caen en el mismo grupo.
- La columna exacta separa homónimos con distinta fecha y junta los de la
  misma; mayúsculas y espacios de la exacta no cuentan.
- Cadena A≈B≈C con A≉C: un grupo, marcado «revisar»; un grupo donde todos se
  parecen no se marca.
- Vacíos en la columna a comparar y en la exacta: sin grupo y contados.
- Una fila nunca es duplicado de sí misma; un valor único no forma grupo.
- Numeración determinista y por primera aparición; mismo resultado al
  repetir.
- Grupo de más de 50 filas: marcado «revisar» y contado.
- Cancelar a mitad deja la tarea cancelada sin resultado.
- Los cinco algoritmos funcionan; umbral 100 sólo junta idénticos tras
  limpiar.

`tests/test_api_duplicados.py` (con `TestClient`):

- Recorrido completo: subir, lanzar, progreso, resumen, vista previa con y sin
  filtro, descarga xlsx y csv con «duplicados» y «todas».
- Columnas añadidas, orden, `FILA_ORIGINAL`, sufijo `_DUP` ante colisión,
  escape de fórmulas, sombreado alterno en el xlsx.
- Errores con su envoltorio: columna inexistente, exacta igual a la
  comparada, umbral fuera de rango, sin archivo, sesión inválida.
- Los registros no contienen nombres de columna ni valores.

`test_configuraciones.py` y `test_api_configuracion.py`: la nueva sección,
sus límites y mensajes, el emparejamiento en la tarea `duplicados`, y que un
archivo de duplicados se rechaza en las otras tareas y al revés.

Antes de darlo por terminado: pytest, ruff, mypy, `npm run verificar`,
`npm run build`, el benchmark y una prueba manual en el navegador (claro,
oscuro y móvil) con un archivo de ejemplo nuevo.

## 9. Documentación y entregables

- `ejemplos/crear_ejemplos.py` genera un `padron_con_duplicados.xlsx` con
  duplicados escritos distinto, homónimos con distinta fecha y una cadena
  dudosa; `iniciar.bat` comprueba ese último archivo para generar los que
  falten.
- README: la cuarta tarea, cómo se usa, el rendimiento medido y la tabla de
  pruebas.
- `CLAUDE.md`:
  - en la estructura y en la tabla de trabajos, la carpeta `duplicados/` y
    sus servicios y rutas;
  - en las decisiones, las de esta tarea: umbral 90, cadenas juntas y
    marcadas, sólo datos y no copia con formato, ranura `a` en sesión
    propia;
  - las cifras de referencia y la tabla de pruebas.
- `empaquetar.ps1` no cambia, salvo que aparezca alguna carpeta generada
  nueva.

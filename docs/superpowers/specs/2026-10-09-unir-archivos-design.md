# Unir varios archivos — especificación

Fecha: 9 de octubre de 2026 · Estado: **pendiente de revisión**

## 1. Para qué

En la oficina, un listado se reparte por áreas (con «Separar un archivo» o a
mano) y cada área devuelve su parte. Hoy, juntar esas partes en un solo archivo
se hace copiando y pegando, con el riesgo de saltarse filas o descolocar
columnas cuando un área añadió o reordenó alguna.

La sexta tarea, **«Unir varios archivos»**, recibe de 2 a 50 archivos con casi
las mismas columnas y los **apila** en uno solo, emparejando las columnas por
nombre. Es lo contrario de «Separar».

**Éxito** es que la persona:
- suba las partes y vea qué columnas faltan en cuáles;
- pulse «Unir»;
- descargue un único archivo con todas las filas y una columna que diga de qué
  archivo vino cada una, a elegir entre:
  - una copia con el formato del primero (colores, anchos, listas
    desplegables);
  - sólo los datos.

### Lo que dijo la persona usuaria / lo que se supone

| Dicho | Supuesto |
|---|---|
| «Unir» es **apilar filas** | Los archivos tienen casi las mismas columnas |
| Columnas distintas: **juntar por nombre**; vacías donde falten y aviso | El nombre se compara sin mayúsculas, acentos, espacios ni `_` |
| Resultado: **que se pueda elegir** entre el formato del primero y sólo los datos | El primero suele ser el formato original que se repartió |
| Enfoque: **motor propio con las piezas existentes** | No se tocan las reglas de Consolidar; es sólo lectura |

## 2. Alcance

**Dentro:**
- **Archivos:** subir de 2 a 50 (Excel o CSV, eligiendo hoja), cambiar su
  orden y quitarlos.
- **Plan de columnas:** ver cuál será antes de unir.
- **Unir:** en segundo plano, con progreso y cancelación.
- **Resultado:** ver las cifras, las filas de cada archivo y una vista previa.
- **Descargas:**
  - sólo los datos, en xlsx o csv;
  - con el formato del primero, en xlsx y en segundo plano.

**Fuera de esta versión:**
- juntar columnas por clave;
- quitar las filas repetidas entre archivos (para eso está «Encontrar
  duplicados»);
- elegir qué columnas entran;
- configuraciones guardadas: no hay nada que elegir que se repita, salvo una
  casilla.

## 3. El motor (`servicios/union.py`)

Sin FastAPI, como todo `servicios/`.

### 3.1 Plan de columnas

`planificar(archivos: list[tuple[str, list[str], dict[str, pl.DataType]]]) -> PlanUnion`.
Recibe, en el orden elegido, el nombre mostrado, las columnas y sus tipos de
cada archivo.

**Emparejamiento:**
- **Misma columna:** dos columnas de archivos distintos lo son si coincide su
  `configuraciones.forma_canonica`.
- **Nombre en el resultado:** el del primer archivo que la trae.
- **Orden:** primero las del primer archivo, en su orden; después, las nuevas
  de cada archivo siguiente, en el orden en que aparecen.
- **Choques dentro de un mismo archivo:**
  - si dos columnas de un archivo dan la misma forma («Nombre» y «NOMBRE»),
    no se mezclan: cada una se empareja sólo por su nombre exacto;
  - se informa en `chocan`.

**Tipo de cada columna del resultado:**

| Tipos en los archivos que la traen | Tipo en el resultado | Convertida |
|---|---|---|
| Todos iguales | Ese | No |
| Sólo enteros y decimales | `Float64` | No |
| Sólo `Date` y `Datetime` | `Datetime` | No |
| Cualquier otra mezcla | `String` | Sí (se informa con el archivo que lo provoca) |

Se ignoran las columnas totalmente vacías de un archivo, que el lector tipa
como `Null` o como texto. No pueden forzar una conversión a texto.

**`PlanUnion`:**
- `columnas: list[ColumnaUnion]`, y cada una lleva:
  - `nombre`;
  - `origenes: dict[int, str]`, de índice de archivo a nombre en ese archivo;
  - `tipo`, el tipo resultante;
  - `convertida_a_texto: bool`;
  - `motivo: str | None`, por ejemplo «en devuelto.csv es texto»;
- `faltan: dict[str, list[int]]`, de columna a los archivos donde no está;
- `chocan: list[tuple[int, list[str]]]`.

### 3.2 Unir

`unir(datos: list[pl.DataFrame], nombres: list[str], plan: PlanUnion, con_origen: bool, progreso=None) -> ResultadoUnion`.

1. **Preparar cada archivo, en orden:**
   - renombrar sus columnas a las del resultado y añadir como nulas las que
     le faltan;
   - convertir al tipo del plan:
     - a texto, con `normalizacion.texto_para_mostrar` (fechas sin
       microsegundos y sin hora si es medianoche);
     - a número, con `cast`;
     - a `Datetime`, con `cast`;
   - informar `progreso("uniendo", i, total)`.
2. **Apilar:** `pl.concat(how="vertical")` en el orden del plan.
3. **Columna de origen:** si `con_origen`, se añade al final la columna
   `ARCHIVO` con el nombre mostrado de cada uno; si ya existe, la añadida se
   llama `ARCHIVO_DUP`.

**`ResultadoUnion`:**
- `datos: pl.DataFrame`;
- `filas_por_archivo: list[int]`;
- `plan`;
- `con_origen`;
- `nombre_origen: str | None`;
- `segundos`.

El resultado se guarda en la sesión como Parquet: no se recalcula para la
vista previa ni para las descargas.

### 3.3 Rendimiento

`pl.concat` y conversiones por columna, sin bucles por fila. Se añade
`--unir` a `tests/benchmark.py` (10 archivos de 10 000, 50 000 y 100 000 filas
en total, 10 columnas) y **no se afirma ninguna cifra sin medirla**.

## 4. Las descargas

Las dos se generan bajo demanda, se borran al servirlas y **nunca escriben
sobre un archivo subido**.

### 4.1 Sólo los datos

**Nombre:** `<primer archivo>_unido.xlsx` o `.csv`.

**Escritura:** con `generacion_salida.escribir`:
- cabecera, fila fija y autofiltro;
- escape de fórmulas;
- `DemasiadasFilas` con el tope de Excel, que sugiere el CSV.

### 4.2 Con el formato del primero

**Nombre:** `<primer archivo>_unido_formato.xlsx`.

**Función:** `escribir_union_con_formato(ruta_primero, hoja, columnas_primero,
plan, otros: list[pl.DataFrame], nombres: list[str], con_origen, destino,
progreso)` en `escritura_base.py`.

1. **Condiciones:** el primero tiene que ser `.xlsx`; si no,
   `ConfiguracionInvalida` («Para conservar el formato, ponga primero un libro
   de Excel (.xlsx).»).
2. **Abrir y comprobar:**
   - abrir con `_abrir_libro`;
   - tomar la hoja elegida;
   - `verificar_correspondencia(hoja, columnas_primero, de_que="del primer archivo")`.
3. **Columnas del plan que no son del primero:**
   - se escriben como cabeceras nuevas a la derecha, con el estilo de la
     última cabecera existente;
   - lo mismo para `ARCHIVO`, si `con_origen`;
   - `ARCHIVO` también se rellena en las filas del primero.
4. **Filas de los demás archivos:**
   - **Dónde:** debajo de la última fila de datos leída del primero (fila
     `filas_primero + 2`), en el orden del plan.
   - **Formato:** cada celda copia el estilo (fuente, relleno, bordes, formato
     de número, alineación) de la celda de la **primera fila de datos** de su
     columna. Las columnas nuevas no llevan estilo, salvo el formato de fecha
     si el valor es una fecha.
   - **Fórmulas:** los valores pasan por `escapar_formulas`, así que un texto
     que empieza por `=` se escribe con el apóstrofo, como en las demás
     descargas. Nunca se convierte en fórmula.
   - **Progreso:** se informa por archivo.
5. **Alargar lo que llegaba hasta el final de los datos del primero:**
   - **Qué se alarga:** las validaciones de datos, el formato condicional, el
     autofiltro y las tablas de Excel.
   - **Cuándo:** si su rango empieza en la fila 2 o antes y llega al menos
     hasta la última fila de datos del primero, su fila final pasa a ser la
     nueva última fila.
   - **Extensión x14:** también con lo que se recupera de ella, mediante
     `_restaurar_x14` con un ajuste de rangos.
6. **Otras hojas del libro:** intactas.
7. **Guardar** en `destino`.

**Lo que no hace, y se dice en pantalla:** las fórmulas de las filas del
primero no se copian a las filas nuevas.

**Cómo se genera:** en segundo plano (`servicios/tareas.py`), con su progreso
y su resultado, como el marcado de Comparar. Se mide con 100 000 filas y la
cifra va a `CLAUDE.md`.

## 5. La API (`rutas/union.py`)

**Estado en la sesión:** `sesion.union`, con:
- `archivos: list[str]`, las ranuras `un_…` en orden;
- `huellas` de contenido, para el aviso de repetido;
- `resultado`, el Parquet del último unido y sus metadatos.

**Prefijo:** `/api/sesion/{id}/union`.

| Método y ruta | Qué hace |
|---|---|
| `POST /archivos` | Sube uno (multipart, hoja opcional). Tope `ajustes.max_aportaciones` (50). Aviso si es idéntico a otro ya subido |
| `POST /archivos/{ranura}/hoja` | Cambia la hoja |
| `DELETE /archivos/{ranura}` | Lo quita |
| `POST /orden` | `{ranuras: [...]}`, que debe ser una permutación exacta de las subidas |
| `GET /plan` | `planificar` sobre los subidos, con al menos 2 |
| `POST ""` (202) | `{con_origen: bool = true}` → lanza la tarea de unir |
| `GET /{id_tarea}/progreso`, `DELETE /{id_tarea}` | Como siempre |
| `GET /{id_tarea}/resumen` | Filas por archivo (nombre y filas), total, columnas, avisos (faltan, convertidas, chocan), `admite_formato` (el primero es `.xlsx`) |
| `POST /{id_tarea}/vista_previa` | `{limite: 1–200, desplazamiento}`, con `ARCHIVO` delante si existe |
| `POST /{id_tarea}/salida` | `{formato: "xlsx" \| "csv"}` → `RespuestaSalida` (sólo datos) |
| `POST /{id_tarea}/formato` (202) | Lanza la versión con formato |
| `GET /formato/{id}/progreso` y `GET /formato/{id}/resultado` | Igual que el marcado de Comparar, con sus comprobaciones de tipo de tarea y de archivo ya descargado |

**Lo que ya se aprendió en Comparar:**
- **Huella:** el resultado guarda la de los archivos (orden, ranuras, fecha y
  tamaño de cada Parquet). Si cambian, el resumen, la vista previa y las
  descargas responden 409 `RESULTADO_CADUCADO` («Los archivos cambiaron desde
  la unión: vuelva a unir.»).
- **Tipo de tarea:** se comprueba con `isinstance`.

**Seguridad:** repasar la lista de `CLAUDE.md`.
- nombres generados (`un_…`) y nombre mostrado saneado;
- tope de archivos y de tamaño;
- registros sólo con cifras;
- escape de fórmulas;
- el subido nunca se modifica;
- la correspondencia se verifica antes de escribir por posición.

## 6. Interfaz

### 6.1 Inicio

- **Sexta tarjeta, «Unir varios archivos»**, con el ejemplo «Por ejemplo, el
  listado que separó por áreas y le devuelven en varias partes: se juntan en
  uno solo».
- **Color: rosa frambuesa**, en `data-tarea="unir"`. Se comprueba el contraste
  AA en claro y en oscuro, y que se distinga del rojo de «Borrar».
- **Rejilla:** la misma `md:grid-cols-2 lg:grid-cols-3`, que queda en 3 + 3.
- **Introducción e `iniciar.bat`:** la mencionan.

### 6.2 Pasos (`frontend/src/unir/`, reductor `estado/unir.ts`)

| Paso | Contenido |
|---|---|
| **1. Archivos** | Ver abajo |
| **2. Columnas** | Ver abajo |
| **3. Resultado** | Ver 6.3 |

**Paso 1, «Archivos»:**
- `ZonaCarga` con `multiple`.
- Lista ordenada; cada archivo con:
  - nombre, filas y columnas;
  - selector de hoja;
  - botones **subir**, **bajar** y **quitar**, con su texto accesible.
- Pista: «El primero manda en el orden de las columnas y, si conserva el
  formato, en el aspecto».
- Avisos de repetido y de «el primero no es `.xlsx`».
- Hacen falta al menos 2 archivos.

**Paso 2, «Columnas»:**
- El plan en una tabla: columna, «en todos» o «falta en: …», y «se unirá como
  texto: …».
- El aviso de columnas que chocan.
- La casilla «Añadir la columna ARCHIVO con el nombre de cada archivo»,
  marcada por defecto.
- El botón principal **«Unir»**, con barra de progreso y «Cancelar».

### 6.3 Resultado

`EncabezadoPaso naturaleza="lectura"` con el texto «Sólo lectura: los archivos
que subió no se modifican».

1. **Veredicto:** «Se unieron N archivos en uno de F filas y C columnas», y
   los avisos debajo.
2. **Filas por archivo:** una lista corta con nombre y filas. Un archivo con
   0 filas se marca.
3. **Vista previa:** con `ARCHIVO` delante; «Ver más» hasta 200.
4. **Descarga:**
   - `ControlSegmentado` con «Excel con el formato del primero» (desactivado
     y explicado sin `admite_formato`), «Excel, sólo datos» y «CSV»;
   - `AccionPrincipal` «Descargar», con barra de progreso en la versión con
     formato;
   - la línea sobre las fórmulas, si se conserva el formato.
5. **Pie:** «¿Puede haber filas repetidas entre archivos? Use «Encontrar
   duplicados» con el archivo unido.»

### 6.4 Lo común

- sesión propia y `sessionStorage`;
- «Otra tarea» y «Terminar y borrar», con aviso si no se descargó;
- añadir, quitar o reordenar archivos, cambiar una hoja o la casilla de
  `ARCHIVO` quita el resultado;
- con la tarea en marcha, la barra de pasos no deja salir;
- el sondeo tolera fallos sueltos y se detiene ante error o tarea inexistente;
- móvil y modo oscuro.

## 7. Pruebas (pytest)

`tests/test_union.py` (motor):
- emparejar por forma, con el orden de las columnas;
- columnas que faltan, vacías en sus filas;
- choques dentro de un archivo;
- las cuatro reglas de tipo, y que una columna vacía no fuerce texto;
- la columna de origen y su choque de nombre (`ARCHIVO_DUP`);
- `con_origen=False`;
- un archivo sin filas;
- el orden de archivos;
- cancelar.

`tests/test_escritura_base.py` (con formato):
- el formato copiado en las filas nuevas;
- columnas nuevas y `ARCHIVO` en todas las filas;
- listas desplegables y formato condicional alargados, también los x14
  (`libro_como_excel`), y un rango que no llegaba al final que no se alarga;
- otras hojas intactas;
- `=` escrito como texto;
- el rechazo si las cabeceras no cuadran o el primero no es `.xlsx`;
- el original igual byte a byte.

`tests/test_api_union.py`:
- subir varios, el aviso de repetido, el tope, la hoja, quitar y el orden (con
  una permutación inválida que da error);
- el plan, con menos de 2 rechazado;
- el recorrido completo, el resumen y la vista previa;
- las descargas de datos (xlsx y csv) y la versión con formato en segundo
  plano;
- el rechazo con formato si el primero es CSV;
- `RESULTADO_CADUCADO` tras cambiar un archivo;
- los ids de otra tarea;
- el resultado ya descargado;
- los registros sin datos.

**Antes de darlo por terminado:**
- pytest, ruff, mypy, `npm run verificar` y `npm run build`;
- el benchmark;
- la prueba en el navegador en claro, oscuro y móvil, con un ejemplo nuevo.

## 8. Documentación y entregables

- **Ejemplos:** `ejemplos/crear_ejemplos.py` genera `partes_union/`, con tres
  partes de un mismo seguimiento (una con una columna más, otra con las
  columnas en otro orden y una fecha escrita como texto). El primero va con
  formato y una lista desplegable.
- **`iniciar.bat`:** comprueba el último ejemplo.
- **README:**
  - la sexta tarea, con su sección;
  - el rendimiento;
  - la tabla de pruebas.
- **`CLAUDE.md`:**
  - en la estructura y la tabla de trabajos, `unir/`, `union.py` y
    `rutas/union.py`;
  - las decisiones: apilar por forma del nombre, las reglas de tipo, el
    formato del primero con los rangos alargados, sin configuraciones
    guardadas, y la versión con formato medida;
  - las cifras de referencia;
  - la tabla de pruebas;
  - «cinco trabajos» pasa a «seis».
- **`empaquetar.ps1`:** sin cambios, salvo una carpeta generada nueva.

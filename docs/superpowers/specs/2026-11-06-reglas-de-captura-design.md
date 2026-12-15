# Reglas de captura — especificación

Octava tarea de CRUCE_FUZZY y una sección nueva de Separar. Fecha: 6 de noviembre
de 2026. Enfoque aprobado: **un solo traductor de reglas** (`servicios/reglas_validacion.py`)
que convierte reglas validadas con pydantic en validación de datos y formato
condicional nativos de Excel, usado por la tarea nueva y por Separar.

---

## 1. Para qué

Un archivo se reparte para que otras personas lo llenen. Hoy, para que sólo
puedan escribir lo correcto, alguien tiene que montar a mano en Excel las
listas desplegables, las reglas entre columnas («si en A puso SI, en B no
escriba nada»), los colores y la protección de la hoja, como en el formato
semanal y mensual de la fiscalía. Esta función deja definir esas reglas desde
la aplicación y entrega el archivo con ellas ya puestas, tanto un archivo suelto
como cada uno de los archivos que salen de separar.

Éxito: quien la usa elige columnas, pone sus reglas (con el mensaje y los
colores que quiera), opcionalmente protege la hoja, y descarga un `.xlsx` que
Excel abre sin avisos. En él, lo prohibido se rechaza con su mensaje, lo que no
debe llenarse se ve en el color de «no escriba», y lo que se coló (pegando)
o falta se ve en el color de error. Al mes siguiente carga la configuración
guardada y no vuelve a definir nada.

### Lo que dijo la persona usuaria / lo que se supone

| Decidido por la persona usuaria | |
|---|---|
| Dónde | **Las dos**: una tarea propia y, además, al separar |
| Reglas | **Lista cerrada**, **«si A = X, B vacía»**, **«si A = X, B obligatoria»** y **números y fechas** |
| Varias condiciones | **Sí**, en la misma columna («N sólo se llena si A = SI y C = NO») |
| Combinar | **Elegir Y u O** en cada regla (no grupos mezclados) |
| Presentación | **El color y el mensaje de error, a elección** |
| Protección | **Opcional, con contraseña** |
| Filas | **Sólo las existentes** (las que ya tienen datos) |
| Configuración guardada | **Sí**, como en las demás tareas, nunca con la contraseña |
| Enfoque | **A**: un traductor único, reglas nativas de Excel, sin columnas auxiliares ni macros |

Supuestos (no corregidos al presentarlos): la cabecera va en la primera fila,
como en el resto de la aplicación; el archivo subido nunca se toca; un archivo
y una hoja por vez.

## 2. Alcance

Dentro:

* La tarea **«Poner reglas de captura»** (`reglas`): subir un `.xlsx`, `.xls` o
  `.csv`, elegir la hoja, definir reglas y descargar un `.xlsx`.
* La sección opcional **«Reglas para cada archivo»** en el paso de separar
  (`componentes/SepararPorColumnas.tsx`), que la reciben «Separar un archivo» y
  la separación de Consolidar.
* La protección opcional de la hoja (y de la estructura del libro) con contraseña.
* Las reglas en las configuraciones guardadas: tarea `reglas` nueva y sección
  opcional en la de `separar`.

Fuera (se puede añadir después, no ahora):

* Grupos mezclados de Y y O; reglas de un tipo distinto a los cuatro elegidos
  (longitud de texto, patrón de CURP o RFC, listas dependientes en cascada como
  entidad → municipio).
* Filas en blanco debajo de los datos para capturar registros nuevos.
* Macros, columnas auxiliares ocultas y celdas resumen de errores.
* Leer y editar las reglas que ya trae un archivo: sólo se escriben reglas nuevas.

## 3. Qué es una regla

Hay dos clases. Una columna tiene **como mucho una regla de valores** y
**cualquier número de reglas de dependencia** (hasta el tope).

### 3.1 Regla de valores: qué se puede escribir

| Tipo | Parámetros |
|---|---|
| `lista` | `valores`: textos que escribe la persona usuaria (SI, NO, SD…), de 1 a `max_valores_lista`, sin repetidos ni vacíos, cada uno de hasta 255 caracteres. Desplegable en la celda |
| `entero`, `decimal` | `operador` y uno o dos límites numéricos |
| `fecha` | `operador` y una o dos fechas (`AAAA-MM-DD`) |
| `hora` | `operador` y una o dos horas (`HH:MM`) |

`operador` ∈ `entre`, `mayor_que`, `menor_que`, `mayor_o_igual`, `menor_o_igual`,
`igual_a`. Con `entre`, el mínimo tiene que ser menor o igual que el máximo.

### 3.2 Regla de dependencia: cuándo se puede llenar

* `efecto`:
  * `solo_si`: la columna sólo se puede llenar si se cumplen las condiciones;
  * `no_si`: la columna no se puede llenar si se cumplen;
  * `obligatoria_si`: la columna tiene que llenarse si se cumplen.
* `condiciones`: de 1 a `max_condiciones_regla`, cada una con `columna` (otra
  columna del archivo, nunca la misma), `operador` ∈ `igual_a`, `distinto_de`,
  `vacia`, `no_vacia`, y `valor` (texto; sólo con `igual_a` y `distinto_de`).
* `combinar`: `todas` (Y) o `alguna` (O).

Varias reglas `solo_si` en la misma columna se exigen todas a la vez; varias
`no_si`, la bloquean si se cumple cualquiera.

### 3.3 Presentación, en cada regla

* `titulo_error` (hasta 32 caracteres, el límite de Excel) y `mensaje_error`
  (hasta 225). Si se dejan en blanco, se genera uno claro: «Esta columna sólo se
  puede llenar si "A" es "SI" y "C" es "NO"».
* `titulo_ayuda` (32) y `mensaje_ayuda` (255), opcionales: lo que se ve al
  seleccionar la celda.
* `color_bloqueada` (por defecto gris `#D9D9D9`) y `color_error` (por defecto
  rojo `#FF9999`), en `#RRGGBB`.

Una columna tiene **una sola validación** en Excel, así que cuando una columna
lleva varias reglas, el título y el mensaje de error que se muestran son los de
su primera regla, en este orden: la de valores, después las de dependencia en el
orden en que se pusieron. La pantalla lo dice junto a cada mensaje que no se
usará. Los colores de error y de bloqueo son por columna con el mismo criterio.

Cambios aceptados durante la implementación: el mensaje es el de la primera regla
**que valida** (una `obligatoria_si` no tiene validación donde mostrarlo), y si es
la de valores sin mensaje propio, el mensaje por defecto añade la frase de los
«sólo si» y «no si» de la columna. Un mensaje por defecto de más de 225 caracteres
se corta entre palabras, con «…». Los colores son los de la primera regla.

### 3.4 Lo que se comprueba antes de escribir

Con pydantic y en el servicio, con mensajes en español que dicen qué regla y qué
hacer: que las columnas nombradas existan en la hoja; que ninguna dependa de sí
misma; que no haya dos reglas de valores en la misma columna; los límites
(`ge`, `le`, `Literal`); los colores; que la fórmula combinada de cada columna
no pase de 255 caracteres (el límite de Excel en una validación), y si pasa, se
dice qué columna y que se quiten o repartan condiciones.

Se responde **un solo error, el primero** (400 `CONFIGURACION_INVALIDA`, con la
columna de la regla delante: «Columna "EDAD": …»), no una lista de errores por
regla; cambio aceptado durante la implementación: es lo que da el envoltorio de
error de toda la API, y la pantalla lo enseña junto a las reglas.

## 4. Cómo se traduce a Excel

Filas: de la 2 a la `1 + filas de datos`. Un archivo sin filas de datos no
admite reglas («El archivo no tiene filas de datos: no hay dónde poner reglas»).

Las columnas se resuelven **por posición**, después de
`verificar_correspondencia`: si las cabeceras de la hoja no son las que se
leyeron, se aborta.

Las fórmulas se escriben con referencias relativas a la primera fila de datos
(`$X2`), con nombres de función en inglés (así las guarda Excel; las muestra en
el idioma de cada equipo).

* **Condición:** `igual_a` → `$X2&""="valor"`; `distinto_de` → `$X2&""<>"valor"`;
  `vacia` → `$X2=""`; `no_vacia` → `$X2<>""`. El `&""` hace que un número se
  compare como texto (Excel compara sin distinguir mayúsculas). Las comillas
  del valor se duplican.
* **Regla:** `AND(c1, c2, …)` o `OR(…)`.
* **Habilitada** (por columna) = `AND(todas las solo_si, NOT(OR(todas las no_si)))`;
  si no hay ninguna, `TRUE`. **Bloqueada** = `NOT(habilitada)`.

**Validación** (una por columna con alguna regla de valores, `solo_si` o `no_si`):

| Regla de valores | Sin dependencias | Con dependencias |
|---|---|---|
| ninguna | — | personalizada: `=habilitada` |
| `lista` | lista con origen en la hoja oculta de listas | lista con origen `IF(habilitada, rango, celda vacía)`; **véase §11, riesgo 1** |
| número, fecha, hora | la nativa de Excel con su operador | personalizada: `=AND(habilitada, ISNUMBER(B2), comparación)`; en `entero`, además `B2=INT(B2)` |

Estilo de error siempre «Detener». `obligatoria_si` no genera validación:
Excel no valida una celda que nadie toca. Es sólo color, y la pantalla lo dice.

**Formato condicional** (por columna, con `stopIfTrue` y por delante del que ya
tuviera el archivo):

1. color de error si `OR(AND(bloqueada, B2<>""), AND(alguna obligatoria_si, B2=""))`, o
   si la regla de valores no se cumple en una celda no vacía (lo que se pegó);
2. color de bloqueo si `bloqueada`.

**Hoja de listas:** los valores de las listas van en una hoja oculta propia,
`Reglas_listas` (con un número detrás si ese nombre ya existe), una columna por
lista. Nunca dentro de la fórmula: así una coma o unas comillas en un valor no
rompen nada y no se choca con el límite de 255 caracteres de la lista escrita.

**Lo que ya traía el archivo:** una validación previa sobre las celdas de una
columna con reglas nuevas se **sustituye** (Excel no admite dos) y se avisa en
el resumen; las de otras columnas, el formato condicional, los comentarios con
hilo y las «x14» se conservan como en las demás copias (`_restaurar_x14`,
`restaurar_hilos`).

## 5. La tarea nueva

Tres pasos, como las demás:

1. **Archivo.** Subida a la ranura `a` de su sesión (como Limpiar y Duplicados)
   y elección de hoja. Un `.csv` o `.xls` sale como `.xlsx` sólo con los datos
   (no se pueden escribir con formato), y se avisa desde este paso.
2. **Reglas.** Las columnas de la hoja con el editor (`componentes/EditorReglas.tsx`).
   Cargar y guardar configuración. La casilla «columna de captura» por columna
   (para desbloquearla al proteger aunque no tenga reglas).
3. **Resultado.** Resumen («7 columnas con reglas, 3 dependencias; 2 validaciones
   del original sustituidas»), la casilla **Proteger la hoja** con la contraseña
   escrita dos veces y el aviso «la protección evita errores, no guarda secretos»,
   y **Descargar**.

API (`rutas/reglas.py`, sólo traduce; la lógica en el servicio):

* `POST /api/sesion/{id}/reglas/revisar`: comprueba las reglas sin generar nada y
  devuelve el resumen y los avisos; si algo no vale, el primer error (véase §3.4;
  la spec decía «los errores por regla», cambio aceptado). No se apunta (es una
  vista previa).
* `POST /api/sesion/{id}/reglas/generar`: lanza la generación en segundo plano
  con `rutas/generacion.py` (`lanzar_generacion`: 202, `/progreso`, `/resultado`,
  huella, `RESULTADO_CADUCADO` si el archivo cambió). Una sola fase,
  `preparando_descarga`, la de `lanzar_generacion` (la spec decía `abriendo`,
  `escribiendo` y `guardando`, como Limpiar; se aceptó el cambio durante la
  implementación para que las seis descargas generadas se sigan igual).

## 6. En Separar

`SolicitudSeparar` admite `reglas` (opcional): las mismas `OpcionesReglas` de la
tarea, con la protección (`proteger` y `contrasena`) dentro, no en un campo
`proteccion` aparte como decía la spec (cambio aceptado durante la implementación:
un solo esquema para las dos). Se comprueban antes de lanzar, igual que en la tarea. Cada archivo separado recibe
las reglas sobre sus propias filas, después de copiar las celdas y las
validaciones del original, en `separar_por_columna`. Con protección, todos con la
misma contraseña. La hoja oculta de listas es la propia de reglas, distinta de la
`Listas` que Separar ya crea para las validaciones del original.

Separar sigue sin escribir sobre el base (regla de la consolidación): las reglas
sólo van en los archivos nuevos. Cuando vuelven llenos a Consolidar no estorban:
la cabecera sigue en la primera fila y no se añaden columnas.

## 7. Protección

* La hoja: `sheet=1`, sólo las celdas desbloqueadas se pueden seleccionar (como
  en el formato semanal y mensual), y el autofiltro sigue funcionando si la hoja
  tenía uno. Se desbloquean las celdas de datos de las columnas con reglas y de
  las marcadas como de captura; el resto de la hoja queda bloqueado, también lo
  que el original tuviera desbloqueado.
* El libro: estructura protegida con la misma contraseña, para que no se pueda
  mostrar la hoja de listas.
* El hash, como Excel: **SHA-512, sal aleatoria de 16 bytes (`secrets`) y 100 000
  vueltas** (ECMA-376, `algorithmName`/`hashValue`/`saltValue`/`spinCount`),
  calculado con `hashlib`. Nunca el hash antiguo de 16 bits que openpyxl pone con
  `protection.password`.
* La contraseña: de 1 a 255 caracteres, en el cuerpo de `generar` (o de separar)
  como `SecretStr`. Sólo vive en memoria mientras se genera. No va a la sesión, ni
  al registro del servidor, ni al de actividad, ni a la configuración guardada, ni
  a ninguna respuesta.

## 8. Configuraciones guardadas

* `Tarea` gana `reglas`; `ConfiguracionReglas` lleva `reglas`,
  `columnas_captura` y `proteger` (sólo la casilla, nunca la contraseña). Sin
  `hoja`, como decía la spec (cambio aceptado durante la implementación: ninguna
  otra configuración guarda la hoja, y la hoja se elige al subir el archivo).
* `ConfiguracionSeparar` gana `reglas` (una `ConfiguracionReglas`, con su
  `proteger` dentro), opcional: un archivo de configuración anterior sigue siendo
  válido.
* Al cargarla, cada columna que nombra una regla se empareja como las demás
  (`servicios/configuraciones.py`: igual salvo la forma; si no, la más parecida).
  Una regla con alguna columna ausente queda fuera y se dice cuál; una sugerida
  se confirma en su paso.

Sólo nombres de columnas, valores de las listas, mensajes y colores: no son datos
de las filas, pero sí lo que escribió la persona usuaria, como en las demás
configuraciones.

## 9. Registro de actividad y del servidor

* Tarea nueva: `ARCHIVO_SUBIDO`, `TRABAJO_LANZADO` y `TRABAJO_TERMINADO`
  (trabajo `reglas`) y `RESULTADO_DESCARGADO`, con el mismo fallo cerrado que las
  demás (sin apunte no se genera ni se entrega). Cifras nuevas en
  `CLAVES_DETALLE`: `reglas`, `columnas_con_reglas`, `protegida` (0 o 1).
* Separar: las mismas cifras en sus apuntes cuando lleva reglas.
* Nunca nombres de columna, valores de listas, mensajes ni la contraseña; en el
  registro del servidor, sólo cifras y milisegundos (regla 4).
* `reglas` se añade a los trabajos de `tipos/actividad.ts`.

## 10. Límites (en `config.py`)

| Ajuste | Por defecto |
|---|---|
| `max_reglas_validacion` | 200 por archivo |
| `max_condiciones_regla` | 10 |
| `max_valores_lista` | 500 |
| Mensajes | los de Excel: título 32, error 225, ayuda 255 |
| Contraseña de la hoja | de 1 a 255 caracteres |

Las celdas que se tocan son las de la copia del libro; se aplica el mismo tope
que a Unir con formato (`max_celdas_formato`) y el de filas de Excel.

## 11. Riesgos y cómo se comprueban

1. **Lista con dependencia.** Que Excel acepte como origen de una lista
   `IF(habilitada, rango, celda vacía)` y rechace lo escrito cuando la columna está
   bloqueada no está comprobado. **Es lo primero del plan**: una prueba con Excel
   real (abajo). Si no funciona, la alternativa es una validación personalizada
   `=AND(habilitada, COUNTIF(rango, B2)>0)`, que rechaza igual pero **pierde el
   desplegable** en esas columnas; se le diría a la persona usuaria antes de seguir.
2. **Que Excel abra el archivo sin «reparar».** openpyxl no lo garantiza (ya pasó
   con «x14»).
3. **El hash de la protección.** Un error en el cálculo dejaría una hoja que nadie
   puede desproteger.

**Comprobación con Excel, en este equipo** (script aparte, fuera de pytest, porque
necesita Excel instalado): abrir por COM cada archivo de prueba; comprobar que abre
sin reparar; escribir valores y leer `Range.Validation.Value` para ver qué acepta
y qué rechaza, celda por celda; leer los colores del formato condicional
(`DisplayFormat.Interior.Color`); y desproteger la hoja y el libro con la
contraseña (y que con otra falle).

## 12. Pruebas (pytest)

* `test_reglas_validacion.py` (servicio): la fórmula de cada condición y de Y/O,
  los tres efectos y su combinación en «habilitada», lista con y sin dependencia,
  números, fechas y horas con cada operador, el escape de comillas, el tope de
  255 caracteres y cada rechazo de §3.4.
* `test_escritura_base.py`: que el archivo lleve las validaciones, el formato
  condicional (en orden, con `stopIfTrue`), la hoja oculta de listas (sin chocar
  con una `Listas` existente), la protección con el hash comparado con un caso
  conocido, las celdas desbloqueadas justas, que se sustituya la validación previa
  de una columna con reglas y se conserve lo demás (también «x14» y comentarios
  con hilo); y Separar con reglas sobre las filas de cada archivo.
* `test_api_reglas.py`: de punta a punta (subir, revisar, generar, progreso,
  resultado, descargar), `.csv` y `.xls` como `.xlsx` de datos, errores con su
  envoltorio, `RESULTADO_CADUCADO`, y que la contraseña no aparezca en ningún
  registro ni respuesta.
* `test_api_actividad_apuntes.py`: los apuntes de la tarea con sus cifras y que,
  con la base ocupada, no se genera ni se entrega nada.
* `test_configuraciones.py` y `test_api_configuracion.py`: la sección `reglas`,
  la de `separar` con y sin reglas, el emparejamiento y que nunca lleve contraseña.

## 13. Interfaz

* `frontend/src/reglas/` (asistente y un componente por paso), `estado/` con su
  reductor y `tipos/reglas.ts` (espejo de los esquemas).
* `componentes/EditorReglas.tsx`, compartido por la tarea y por
  `SepararPorColumnas.tsx`.
* Color propio de la tarea, con el criterio de las anteriores: 4,5:1 como mínimo
  con texto blanco y al menos 30° de matiz del rojo de «Borrar» (#d70015) y de los
  siete colores existentes; variante para el tema oscuro.

## 14. Lo que se actualiza además

`CLAUDE.md` y `README.md`: ocho trabajos, la tabla de servicios y rutas, la tabla
de pruebas (en los dos sitios), las decisiones nuevas de esta spec y los límites
de `config.py`.

## 15. Lo que queda sin cubrir

LibreOffice y Excel en la web o en el teléfono pueden tratar las reglas y la
protección de otra forma; aquí sólo se prueba Excel de escritorio. La protección de
una hoja la puede quitar quien edite el archivo por dentro: evita errores, no guarda
secretos, y así se dice en la pantalla.

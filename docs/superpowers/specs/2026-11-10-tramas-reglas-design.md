# Tramas en las reglas de captura

Fecha: 10-11-2026. Trabajo: «Poner reglas de captura» (y Separar con reglas, que usa el mismo
planificador). Spec de partida: `2026-11-06-reglas-de-captura-design.md`.

## 1. Qué se pide

Lo que dijo la persona usuaria: poner **trama** a las celdas de los campos con reglas y poder
elegir el tipo de trama «y demás». Precisado en la conversación:

1. **Marca de «campo pendiente»**: una trama en las celdas de las columnas con reglas que se ve
   **sólo mientras la celda está vacía** (señala lo que falta por llenar). Se elige **por
   columna**, en la presentación de la regla, y viene **apagada por defecto**.
2. **Trama en los avisos que ya existen**: la celda con error (hoy, relleno sólido `#FF9999`) y
   la celda bloqueada por una dependencia (hoy, sólido `#D9D9D9`) pueden llevar trama además del
   color.

Supuestos (no los dijo; se pueden corregir): «y demás» es el color de la trama y el color de
fondo; Separar con reglas recibe lo mismo; un archivo, una petición o una configuración guardada
de antes da **exactamente** el mismo resultado que hoy.

Criterio de éxito: en Excel de escritorio, la trama elegida se ve en cada caso; la de pendiente
desaparece al escribir un valor; el error y el bloqueo la tapan; lo de antes no cambia.

## 2. Enfoque elegido

Campos nuevos en `Presentacion`, con valores por defecto que reproducen lo de hoy (enfoque A).

Descartados:

* **Un objeto `Relleno` {trama, color_trama, color_fondo} en lugar de cada color** (B): más
  ordenado, pero cambia la forma de la API y de los archivos de configuración guardados y
  obligaría a traducir los viejos.
* **La marca de pendiente como estilo fijo de la celda** (C): pisaría el relleno que trae el
  original y no desaparecería al llenar la celda. Va como formato condicional.

## 3. Modelo (`backend/modelos/reglas.py`)

Las 18 tramas de Excel, con nombre propio en español (no son los textos exactos del menú de
Excel) y su `patternType`:

| Nombre | `patternType` | Nombre | `patternType` |
|---|---|---|---|
| `solida` | `solid` | `horizontal_fina` | `lightHorizontal` |
| `gris_75` | `darkGray` | `vertical_fina` | `lightVertical` |
| `gris_50` | `mediumGray` | `diagonal_baja_fina` | `lightDown` |
| `gris_25` | `lightGray` | `diagonal_sube_fina` | `lightUp` |
| `gris_12` | `gray125` | `cuadricula_fina` | `lightGrid` |
| `gris_6` | `gray0625` | `enrejado_fino` | `lightTrellis` |
| `horizontal_gruesa` | `darkHorizontal` | `diagonal_baja_gruesa` | `darkDown` |
| `vertical_gruesa` | `darkVertical` | `diagonal_sube_gruesa` | `darkUp` |
| `cuadricula_gruesa` | `darkGrid` | `enrejado_grueso` | `darkTrellis` |

`Trama = Literal[...]` con esos 18; `TramaPendiente = Literal["ninguna", ...los 18]`. La tabla
de traducción vive en `servicios/reglas_validacion.py` (el planificador ya entrega colores sin
`#`; ahora entrega también el `patternType`), no en el modelo.

Campos nuevos de `Presentacion` (los colores, con el `_PATRON_COLOR` de siempre):

| Campo | Por defecto | Qué es |
|---|---|---|
| `color_error` (ya existe) | `#FF9999` | Fondo de la celda con error |
| `trama_error` | `solida` | Trama de la celda con error |
| `color_trama_error` | `#C00000` | Color de la trama (no se usa con `solida`) |
| `color_bloqueada` (ya existe) | `#D9D9D9` | Fondo de la celda bloqueada |
| `trama_bloqueada` | `solida` | Trama de la celda bloqueada |
| `color_trama_bloqueada` | `#7F7F7F` | Color de la trama (no se usa con `solida`) |
| `trama_pendiente` | `ninguna` | Trama del campo pendiente; `ninguna` = sin marca |
| `color_trama_pendiente` | `#A6A6A6` | Color de la trama de pendiente |
| `color_pendiente` | `#FFFFFF` | Fondo de la celda pendiente |

Cada campo nuevo entra en `_CAMPOS` con su nombre en español («la trama de la celda con error»,
«el color de la trama de pendiente»…), para que el 400 `CONFIGURACION_INVALIDA` diga cuál falla.
Una trama desconocida da un mensaje propio: «Una trama no es válida: elija una de la lista.»
(nunca repite el valor recibido).

No hace falta un tope nuevo: la marca de pendiente es un formato condicional más por columna, y
las columnas ya las acota `max_reglas_validacion`. No hay datos del usuario en estos campos, así
que no cambia nada del registro de actividad (`TRABAJO_LANZADO` sigue con sus cifras).

## 4. Planificador (`servicios/reglas_validacion.py`)

`ColumnaPlan` sustituye `color_error` y `color_bloqueada` por tres rellenos (`RellenoPlan`:
`tipo` de openpyxl, `color_trama`, `color_fondo`, sin `#`): `relleno_error`,
`relleno_bloqueada` y `relleno_pendiente` (este último `None` con `ninguna`), y añade
`formula_pendiente`.

* Cada columna toma la presentación de su **primera** regla, como hoy los colores (el editor ya
  avisa de que los de las demás no se usan).
* `formula_pendiente = LEN({celda})=0`, no `ISBLANK`: una celda con `""` (de una fórmula o
  pegada) también está pendiente. Sólo si `trama_pendiente` no es `ninguna`.
* La marca de pendiente se pone en **toda** columna con reglas que la pida, tenga o no
  validación o dependencia (una columna con sólo `obligatoria_si` también).

## 5. Escritura (`servicios/escritura_reglas.py`)

`_relleno` recibe un `RellenoPlan`:

* `solid`: exactamente lo de hoy, `PatternFill(fill_type="solid", start_color="FF"+fondo,
  end_color="FF"+fondo)`. Así una petición sin tramas escribe **el mismo XML** que hoy.
* Otra trama: `PatternFill(fill_type=tipo, fgColor="FF"+color_trama, bgColor="FF"+fondo)`.

`_poner_formato_condicional`, por columna y en este orden, todas con `stopIfTrue=True`:
**error → bloqueada → pendiente**, y todas por delante de las que ya traía el libro (como hoy).
Efecto: una celda vacía obligatoria se ve con el aviso de error; una bloqueada vacía, con el de
bloqueo; sólo la que de verdad toca llenar lleva la trama de pendiente, y desaparece al
escribirla.

**Riesgo sin comprobar**: en un formato condicional (DXF), Excel trata los colores de un relleno
con trama distinto que en un estilo de celda (en el sólido usa `bgColor`). Que la trama y sus
dos colores se vean como se pidieron se comprueba con Excel real (§7) antes de dar esto por
bueno; si Excel los intercambia, se corrige en `_relleno` y se deja escrito.

## 6. Interfaz

* `frontend/src/componentes/reglas/ElegirRelleno.tsx` (nuevo): trama (lista con nombres
  legibles: «Sólido», «Gris 12,5 %», «Diagonal fina hacia arriba», «Cuadrícula gruesa»…), color
  de la trama, color de fondo y una **muestra** de la celda: un SVG con el dibujo aproximado de
  la trama (`<pattern>` dentro del propio SVG; sin script nuevo, la CSP no cambia). Con «Sólido»
  se oculta el color de la trama. Con `permitirNinguna`, la primera opción es «Sin marca» y oculta
  los colores.
* `EditorPresentacion.tsx`: los dos selectores de color pasan a ser tres `ElegirRelleno`:
  «Celda con error», «Celda que no se debe llenar» (sólo donde hoy sale su color) y «Campo
  pendiente (mientras esté vacío)». El aviso de `coloresIgnorados` pasa a decir «Los colores y
  tramas de la columna son los de su primera regla: éstos no se usarán.»
* Al elegir por primera vez una trama de pendiente, toma `gris_12` con los colores por defecto
  (puntos grises sobre blanco) si la persona no había cambiado nada.
* `tipos/reglas.ts`: los campos nuevos en `Presentacion` y en `PRESENTACION_INICIAL`, con los
  mismos valores por defecto que el servidor. Separar usa el mismo editor.

## 7. Pruebas

* `test_reglas_validacion.py`: los valores por defecto dan los rellenos de hoy; una trama
  desconocida se rechaza con su campo y sin repetir el valor; `formula_pendiente` es `LEN(..)=0`
  en la fila 2 de la columna; `ninguna` no da marca; cuenta la presentación de la primera regla;
  una columna sólo con `obligatoria_si` también lleva su marca.
* `test_escritura_reglas.py`: el formato condicional lleva el `patternType` y los colores
  pedidos; el orden error → bloqueada → pendiente con `stopIfTrue`, por delante del que traía el
  libro y con prioridades sin repetir; **una petición sin tramas da el mismo XML de formato
  condicional y los mismos estilos (`dxf`) que antes del cambio**.
* `test_configuraciones.py`: ida y vuelta con tramas; un archivo de configuración de antes (sin
  los campos) se carga y da los valores por defecto.
* `test_api_reglas.py`: una descarga con tramas de punta a punta, y la trama inválida como 400
  con su motivo en español; `test_api_consolidacion.py`: Separar con reglas que llevan trama.
* `backend/tests/excel_real/`: casos nuevos en `casos_reglas.py` y lectura en
  `comprobar_reglas.ps1` de `FormatConditions(n).Interior.Pattern`, `PatternColor` y `Color`:
  la trama de error y de bloqueo se ven, la de pendiente se ve con la celda vacía y no con un
  valor, y el error la tapa. Es a mano y necesita Excel (la persona usuaria lo lanza).
* Al terminar: pytest, ruff, mypy y `npm run verificar` en verde; el benchmark no aplica (no es
  ruta caliente).

## 8. Documentación

* CLAUDE.md, «Decisiones ya tomadas»: una fila (formato condicional y no estilo fijo; el orden
  error → bloqueada → pendiente; `LEN` y no `ISBLANK`; los valores por defecto que no cambian lo
  de antes; lo comprobado con Excel). Y las cifras de la tabla de pruebas, en CLAUDE.md y en el
  README.
* README, «Poner reglas de captura»: la opción nueva.

## 9. Fuera de alcance

* Tramas en las demás copias (limpiar, comparar, unir): no se pidió.
* Una trama distinta por regla dentro de la misma columna: Excel pinta la celda una vez; manda
  la primera regla, como hoy con los colores.
* Una vista previa exacta de Excel: la muestra del editor es aproximada.

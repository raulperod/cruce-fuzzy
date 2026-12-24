# Elegir la fila de los nombres de columna: plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** usar en los nueve trabajos archivos cuya cabecera no está en la fila 1, sin tocar lo que hay encima.

**Architecture:** la lectura decide `fila_cabecera` (propuesta o pedida) y la guarda en `ArchivoSesion`; todo lo
que numera filas o escribe por posición la recibe como parámetro. Una puerta (`exigir_fila_uno`) cierra cada
trabajo hasta que está adaptado, y desaparece al terminar.

**Tech Stack:** fastexcel 0.21, polars, openpyxl 3.1.5, Pillow (nueva), FastAPI, React.

**Spec:** `docs/superpowers/specs/2026-12-24-fila-cabecera-design.md`

## Global Constraints

* Todo en español; mensajes para personal no técnico. Datos de prueba inventados.
* `fila_cabecera` se cuenta desde 1. Primera fila de datos: `fila_cabecera + 1`.
* `max_filas_cabecera = 30` en `config.py`. Primeras filas: 30 filas, 12 columnas, 60 caracteres por celda.
* Subir un `.xlsx` normal de 100 000 × 10: como mucho un 5 % más que en `main`.
* Antes de escribir por posición, `verificar_correspondencia` en la fila elegida; si no cuadra, no se escribe.
* Ninguna celda va a los registros ni al de actividad.
* Los escritores reciben `fila_cabecera: int = 1`, sólo por nombre: con 1, el resultado es el de hoy.
* Por tarea: pruebas primero, vistas en rojo; al cerrarla, pytest, ruff, format y mypy, y `npm run verificar` si
  toca la interfaz. Un commit por tarea, con el trabajo que nombra. Sin unir ni subir.

## Review Focus

1. **Un archivo normal que cambia de cabecera solo**: tablas de dos columnas, cabecera con huecos, primera fila
   de datos toda de texto. Tiene que seguir leyéndose igual (tarea 1).
2. **Una ruta que olvida pasar la fila**: con el valor por defecto escribiría en la fila de otro. Cada trabajo se
   prueba por la API con el mismo archivo con y sin título (tareas 4 a 10).
3. **Celdas combinadas, listas y formato condicional que empiezan en el título** y llegan a los datos (tareas 5 a
   7).
4. **Cambiar la fila con algo en marcha o ya calculado**: 409 o resultado caducado, nunca números de la lectura
   anterior (tareas 2 y 10).
5. **Una imagen hostil**: enorme declarada, dañada o de otro formato. La copia sale sin ella (tarea 9).

---

### Task 1: Lectura y propuesta

**Files:** Modify `backend/servicios/lectura_archivos.py`, `backend/config.py`, `backend/servicios/sesiones.py`,
`backend/rutas/archivos.py` (`procesar_archivo`), `backend/modelos/archivos.py`. Test
`backend/tests/test_lectura_archivos.py`.

**Interfaces — Produces:**
* `ResultadoLectura.fila_cabecera: int = 1`, `ArchivoSesion.fila_cabecera: int = 1`, `InfoArchivo.fila_cabecera: int`
* `leer_archivo(ruta, hoja=None, validar_extension=True, fila_cabecera: int | None = None) -> ResultadoLectura`
  (`None` = proponer); lo mismo en `leer_excel` y `leer_csv`
* `primeras_filas(ruta: Path, hoja: str | None, cuantas: int) -> list[list[str | None]]`, desde la fila 1, también las vacías
* `proponer_cabecera(filas: list[list[str | None]]) -> int`
* `procesar_archivo(..., fila_cabecera: int | None = None)`

- [ ] **Paso 1: pruebas de `proponer_cabecera`**, parametrizadas:

```python
T = ["ID", "NOMBRE", "CORREO", "ALTA"]
D = ["1", "Ana", "a@ejemplo.mx", "01/02/2020"]
N = [None] * 4
[
    ([T, D, D], 1),
    ([["PADRÓN 2026", None, None, None], T, D], 2),
    ([N, N, T, D], 3),
    ([["PADRÓN", None, None, None], ["Corte: enero", None, None, None], N, T, D], 4),
    ([["DATOS", None, "CONTACTO", None], T, D], 2),
    ([["ID", None, "CORREO", "ALTA"], D, D], 1),          # cabecera con un hueco
    ([["ID", None], ["ana", "x"], ["luis", "y"]], 1),     # dos columnas: nunca sola
    ([["TÍTULO"], ["ana"], ["luis"]], 1),
    ([["PADRÓN", None, None, None], D, D], 1),            # sin cabecera debajo
    ([["PADRÓN", None, None, None], ["A", "A", "B", "C"], D], 1),  # repetidos
    ([["PADRÓN", None, None, None], T], 1),               # nada debajo
    ([N, ["PADRÓN", None, None, None], D], 2),            # ninguna cumple: la primera con dato
]
```

- [ ] **Paso 2: pruebas de lectura**, en `.xlsx` y en CSV: título en la fila 1 y nombres en la 4 → `fila_cabecera
  == 4`, los mismos `datos` (valores y tipos) que el archivo sin título, y el aviso «Los nombres de las columnas
  se tomaron de la fila 4. Si no es ésa, cámbiela.»; `fila_cabecera=2` pedida se respeta y no lleva aviso; fila
  vacía, sin datos debajo o fuera de `1..30` → `ConfiguracionInvalida`. En CSV además: `"T\nU"` encima cuenta una
  fila, líneas vacías encima cuentan, BOM, cp1252, y un título con menos campos que la tabla. Un `.xls` no se puede
  crear en las pruebas: se dice en el README.
- [ ] **Paso 3: prueba de que no se lee dos veces**: con un `.xlsx` normal, `load_sheet` se llama una sola vez
  (espiar `lectura._abrir_libro`).
- [ ] **Paso 4: en rojo.** `pytest tests/test_lectura_archivos.py -q`. Esperado: fallan sólo las nuevas.
- [ ] **Paso 5: implementar.** `_comprobar_area_xlsx` devuelve además la primera fila con celdas con dato
  (`int | None`). `leer_excel` sin fila pedida: si esa fila es 1 y la lectura normal nombra más de la mitad de las
  columnas, se queda; si no, `primeras_filas` + `proponer_cabecera` y relee con `header_row=fila - 1`. CSV:
  primeras filas con `csv.reader` sobre la muestra, y `skip_rows` con el número de registros. Se conserva
  `hay_filas_vacias_arriba` hasta la tarea 4.
- [ ] **Paso 6: toda la batería en verde** sin cambiar ninguna prueba anterior de lectura. Commit.

### Task 2: API y puerta

**Files:** Modify `backend/modelos/archivos.py`, `backend/rutas/archivos.py`, `backend/rutas/consolidacion.py`
(base), `backend/rutas/union.py`, `backend/rutas/dependencias.py`. Test `backend/tests/test_api_cabecera.py` (nuevo),
`backend/tests/test_api_acceso.py`.

**Interfaces — Consumes:** tarea 1. **Produces:**
* `SolicitudHoja(hoja: str | None, fila_cabecera: int | None)`, 1 a 30, al menos una de las dos (422 si ninguna)
* `RespuestaPrimerasFilas(filas: list[list[str | None]], columnas_fuera: int, fila_cabecera: int)`
* `responder_primeras_filas(sesion: Sesion, archivo: ArchivoSesion) -> RespuestaPrimerasFilas` en `rutas/archivos.py`
* `GET /archivos/{ranura}/primeras-filas`, `GET /consolidacion/base/primeras-filas`,
  `GET /union/archivos/{ranura}/primeras-filas`
* `exigir_fila_uno(*archivos: ArchivoSesion) -> None` en `rutas/dependencias.py`: `ConfiguracionInvalida` «En esta
  tarea, los nombres de las columnas tienen que estar en la fila 1. Quite lo que hay encima y vuelva a subirlo.»

- [ ] **Paso 1: pruebas**: cambiar sólo la fila conserva la hoja; cambiar de hoja sin fila vuelve a proponer; una
  fila imposible da 400 y `GET` del archivo sigue igual, con el mismo Parquet; 0, 31 y cuerpo vacío dan 422; las
  primeras filas recortan a 12 columnas y 60 caracteres y dicen `columnas_fuera`; los resultados calculados antes
  responden 409 `RESULTADO_CADUCADO`; el cambio de fila del base con otra operación en curso da 409; otra persona
  recibe 404 en las tres rutas nuevas; nada de lo leído sale en `caplog`.
- [ ] **Paso 2: prueba de la puerta**: con título, 400 en lanzar o descargar de Duplicados, Limpiar, Comparar
  (informe y copia), Unir con formato, Reglas, Revisar, Separar y Consolidar. Cruzar y Unir sólo datos sí pasan.
- [ ] **Paso 3: rojo, implementar, verde.** La relectura fallida no debe tocar el Parquet: se lee antes de guardar.
  Commit.

### Task 3: Pantalla

**Files:** Create `frontend/src/componentes/FilaNombres.tsx`. Modify `frontend/src/pasos/Paso1Carga.tsx`
(`ResumenArchivo`), `frontend/src/tipos/api.ts`, `frontend/src/servicios/api.ts` y los pasos de archivo que usan
`ResumenArchivo` (cruzar, comparar, consolidar, separar, duplicados, limpiar, reglas, revisar, unir).

**Interfaces — Produces:**
* `InfoArchivo.fila_cabecera: number`; `cambiarHoja(sesion, ranura, cambio: { hoja?: string; fila_cabecera?: number })`
  en `api`, `apiConsolidacion` y `apiUnion`; `primerasFilas(sesion, ranura)` en los tres
* `<FilaNombres fila cargando pedir={() => Promise<PrimerasFilas>} onUsar={(fila: number) => void} />`

- [ ] **Paso 1:** `ResumenArchivo` recibe `onCambiarFila` y `pedirFilas`, y enseña «Nombres de las columnas: fila N ·
  Cambiar la fila». Al abrir: tabla con `radio` por fila, la actual marcada, «Usar la fila N» y «Cancelar». Los
  errores se ven ahí mismo y la tabla sigue abierta.
- [ ] **Paso 2:** cambiar la fila pasa por el mismo aviso de descarte y la misma acción del reductor que cambiar de
  hoja. Una respuesta que llega tarde, de otro archivo, se ignora.
- [ ] **Paso 3:** `npm run verificar` y `npm run build`. En el navegador, con un archivo con título: aviso, cambiar a
  otra fila y volver, doble clic, teclado, 375 px, claro y oscuro. Commit.

### Task 4: Números de fila

**Files:** Modify `servicios/duplicados.py`, `servicios/depuracion.py`, `servicios/comparacion.py`,
`servicios/revision_archivo.py`, `rutas/duplicados.py`, `rutas/comparacion.py`, `rutas/revision.py`. Test: los de cada
servicio y `test_api_cabecera.py`.

**Interfaces — Produces:** parámetro por nombre `fila_cabecera: int = 1` en `construir_salida`, `tabla_quitadas`,
`tabla_filas`, `revisar` y `tablas_del_informe`; `cabeceras: tuple[int, int] = (1, 1)` (original, nueva) en
`tabla_cambios` y `hojas_del_informe`.

- [ ] **Paso 1: pruebas**: por la API, la misma tabla con 3 filas encima da los mismos resultados y cada número de fila
  más 3: `FILA_ORIGINAL` de duplicados y de quitadas (también dentro de `SE_CONSERVO`), `FILA_ORIGINAL` y
  `FILA_NUEVA` de Comparar **con títulos de distinto alto en cada versión**, las incidencias, la vista de la pantalla,
  y en Revisar la fila, la lista y «está también en la fila…».
- [ ] **Paso 2:** implementar, quitar `_DESPLAZAMIENTO_FILA`, `PRIMERA_FILA`, `hay_filas_vacias_arriba` y
  `_comprobar_cabecera` con sus pruebas, y la puerta de Duplicados, del informe de Comparar y de la revisión y su
  lista. Las copias marcadas siguen cerradas. Commit.

### Task 5: Copias del mismo libro

**Files:** Modify `servicios/escritura_base.py` (`_cabeceras_de_la_hoja`, `verificar_correspondencia`,
`escribir_limpieza`, `escribir_version_marcada`, `escribir_revision_marcada`), `servicios/escritura_reglas.py`,
`rutas/limpieza.py`, `rutas/comparacion.py`, `rutas/revision.py`, `rutas/reglas.py`. Test: los de escritura y
`test_api_cabecera.py`.

**Interfaces — Produces:** `fila_cabecera: int = 1`, por nombre, en esos escritores, en `verificar_correspondencia`,
`aplicar_reglas`, `contar_validaciones_previas` y `escribir_con_reglas`; en los auxiliares de reglas,
`primera_fila: int`. En `tests/conftest.py`, `con_titulo(filas, arriba=3)`.

- [ ] **Paso 1: pruebas**: por cada copia, un libro con título combinado `A1:D1`, estilo, alto de fila, una fórmula y una
  validación en `B2`: todo lo de encima igual, la celda marcada o cambiada en su fila, y las demás intactas. Con los
  nombres en otra fila que la elegida, `ConfiguracionInvalida` y ningún archivo. Reglas: rangos `C5:C{última}`, una
  validación previa `C1:C100` se recorta a `C1:C4`, y con protección el título y la cabecera quedan bloqueados.
- [ ] **Paso 2:** implementar; quitar la puerta de Limpiar (`.xlsx`), Comparar, Revisar y Reglas. Commit.

### Task 6: Unir con formato

**Files:** Modify `escribir_union_con_formato`, `_alargar_rangos`, `rutas/union.py`. Test `test_escritura_union.py` (o el
que hoy la cubre) y `test_api_cabecera.py`.

- [ ] **Paso 1: pruebas**: el primero con 3 filas encima y el segundo con 1: datos seguidos, columna nueva con su
  nombre en la fila 4, columna de origen, estilo modelo de la fila 5, listas y formato `C5:C{fin}` y `C4:C{fin}`
  alargados, un rango `A1:D1` igual, y el autofiltro `A4:D{fin}`.
- [ ] **Paso 2:** implementar con `fila_cabecera` del primero; quitar la puerta. Commit.

### Task 7: Separar

**Files:** Modify `separar_por_columna`, `_remapear_rango`, `_aplicar_validaciones`, `rutas/consolidacion.py` (separar).
Test: los de separar y `test_api_cabecera.py`.

**Interfaces — Produces:** `separar_por_columna(..., fila_cabecera: int = 1)`.

- [ ] **Paso 1: pruebas**: cada archivo lleva las filas 1 a 4 con valores, estilos, notas, altos y `A1:D1` combinada;
  una combinación que entra en los datos no se copia; datos desde la 5; autofiltro `A4:D{fin}`; listas y formatos en
  sus filas; un rango sólo del título se conserva; comentario con hilo del título y de un dato en su sitio; paneles
  fijos; con reglas y protección. Los archivos separados se vuelven a leer con `fila_cabecera == 4`.
- [ ] **Paso 2:** implementar; quitar la puerta de Separar. Commit.

### Task 8: CSV limpio

**Files:** Modify `servicios/generacion_salida.py` (`escribir_csv_limpio`), `rutas/limpieza.py`. Test: los del CSV.

- [ ] **Paso 1: pruebas**: con `PADRÓN; 2026`, una línea vacía y una celda entre comillas con salto dentro encima, los
  bytes hasta la cabecera son idénticos, en UTF-8 con BOM y en cp1252, con CRLF y LF. Sin nada encima, igual que hoy.
  Con sólo líneas vacías, ahora también se conservan (cambia la prueba que esperaba que se quitaran).
- [ ] **Paso 2:** implementar: se localiza el byte donde empieza la fila elegida respetando comillas, se copia lo
  anterior y se procesa el resto; quitar la puerta del CSV. Commit.

### Task 9: Imágenes

**Files:** Create `backend/servicios/imagenes.py`. Modify `escritura_base._abrir_libro`, `separar_por_columna`,
`requirements*.txt`, avisos de las rutas con copia. Test `backend/tests/test_imagenes.py`, `test_dependencias.py`.

**Interfaces — Produces:** `dibujos_que_se_pierden(ruta: Path, hoja: str) -> bool` (formas, cuadros de texto o imágenes
de otro formato, leyendo el XML); `preparar_imagenes(libro) -> None` (descarta las no admitidas);
`copiar_imagenes(origen_hoja, destino_hoja, ultima_fila: int) -> None`.

- [ ] **Paso 1:** añadir Pillow siguiendo `docs/convenciones/dependencias.md` entero, con la comprobación de la rueda ARM.
- [ ] **Paso 2: pruebas**: un PNG encima del título sale con los mismos bytes, tamaño y ancla en cada copia y en cada
  archivo separado; uno anclado en los datos no va a los separados; BMP, imagen dañada y PNG que declara
  60 000 × 60 000 no impiden la copia y dan el aviso «Este libro tiene dibujos que la copia no conserva»; sin
  imágenes no hay aviso.
- [ ] **Paso 3:** implementar. Sólo se registran PNG, JPEG y GIF; `DecompressionBombError` se captura, porque openpyxl
  sólo captura `OSError`. Medir la copia marcada de 40 000 filas: sin cambio apreciable. Commit.

### Task 10: Consolidar

**Files:** Modify `rutas/consolidacion.py`, `escribir_base_actualizada`, `servicios/consolidacion.py` (incidencias por
archivo), `frontend/src/consolidacion/*`, `servicios/api.ts`. Test `test_api_consolidacion.py`, `test_api_cabecera.py`,
`test_api_acceso.py`.

**Interfaces — Produces:** `escribir_base_actualizada(..., fila_cabecera: int = 1)`;
`POST /consolidacion/aportaciones/{ranura}/hoja` y `GET /consolidacion/aportaciones/{ranura}/primeras-filas`;
`Incidencia.ranura: str | None` para numerar cada devuelto con su cabecera.

- [ ] **Paso 1: pruebas**: separar un base con título, llenar, devolver, informe (`fila_excel` real del base, y la de cada
  devuelto en las repetidas), aplicar, descargar con lo de encima intacto, deshacer, y otra ronda sobre la versión 1.
  Los nombres movidos en el libro: 400 y nada escrito. Cambiar la fila de un devuelto descarta el informe; con un
  aplicar en curso, 409, y si falla la lectura el devuelto sigue como estaba. Tras cambiarla, sigue en la ronda con
  la misma huella de archivo repetido.
- [ ] **Paso 2:** implementar rutas y pantalla de los devueltos; quitar la puerta y `exigir_fila_uno`.
- [ ] **Paso 3:** en el navegador, la ronda entera con un archivo con título. Commit.

### Task 11: Medición y documentación

- [ ] `tests/benchmark.py --cabecera`: subir 100 000 × 10 normal y con título. Comparar la normal con `main` en la misma
  máquina, tres veces cada una; tope, 5 %.
- [ ] README (requisitos del archivo, cada trabajo, dependencias, pruebas), `estructura.md`, `rendimiento.md`,
  `dependencias.md`, `seguridad.md` (Pillow) y `decisiones.md`: sustituir «La cabecera va en la primera fila» y la de
  Revisar con filas vacías, añadir las nuevas y actualizar la cuenta de `CLAUDE.md`. Commit.

## Al terminar

- [ ] `grep -rnE '_FILA_PRIMER_DATO|_PRIMERA_FILA_DATOS|exigir_fila_uno|hay_filas_vacias_arriba' backend --include=*.py`
  no devuelve nada fuera de `.venv`.
- [ ] Toda la batería, y los nueve trabajos con y sin título en `test_api_cabecera.py`.
- [ ] Revisión independiente de la rama entera y una sola pasada de arreglos.

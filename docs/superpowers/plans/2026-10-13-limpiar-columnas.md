# Limpiar columnas — plan de implementación

> **Para agentes:** SUB-HABILIDAD OBLIGATORIA: usar superpowers:subagent-driven-development
> (recomendada) o superpowers:executing-plans para ejecutar este plan tarea a tarea. Los
> pasos usan casillas (`- [ ]`) para seguir el avance.

**Objetivo:** una séptima tarea que limpia una o varias columnas de un archivo
(espacios, mayúsculas, acentos), cada una con sus opciones, y entrega el mismo
archivo con sólo esas celdas cambiadas.

**Arquitectura:**
- **Motor:** `servicios/limpieza.py` limpia con expresiones de polars sobre el
  Parquet y devuelve sólo las celdas que cambian, más un resumen por columna.
- **Escritura:** `escritura_base.escribir_limpieza` escribe esas celdas en una
  copia del `.xlsx` (con fórmulas y celdas discordantes protegidas);
  `generacion_salida.escribir_csv_limpio` reescribe el CSV desde el original;
  un `.xls` sale como `.xlsx` de datos.
- **Rutas:** finas, en `rutas/limpieza.py`, ranura «a» de su propia sesión.
- **Interfaz:** un asistente de tres pasos en `frontend/src/limpiar/`.

**Tecnologías:** FastAPI, pydantic v2, polars 1.44, openpyxl, xlsxwriter,
React 18 + TypeScript + Tailwind v4.

**Especificación:** [docs/superpowers/specs/2026-10-13-limpiar-columnas-design.md](../specs/2026-10-13-limpiar-columnas-design.md)

**El proyecto no es un repositorio git.** Antes de empezar, se hace un
respaldo con `empaquetar.ps1`; el avance se apunta en el registro del
scratchpad. Donde el formato de plan diría «commit», se apunta la tarea en el
registro.

## Restricciones globales

- **Idioma:** todo en español; mensajes para personal no técnico.
- **Capas:** `servicios/` no importa FastAPI; rutas finas.
- **Constantes:** sólo en `config.py`: `max_columnas_limpieza = 30`,
  `ejemplos_limpieza = 4`, `particulas_titulo = ("de", "del", "la", "las",
  "los", "y", "e")`.
- **Registros:** sólo cifras (filas, columnas, celdas, ms). Ni nombres de
  columna ni valores.
- **Rendimiento:** nada de bucles por fila sobre los datos en el motor; los de
  openpyxl al escribir son inevitables y avisan del progreso. Objetivo del
  motor: 100 000 filas × 5 columnas < 0,5 s.
- **El archivo subido nunca se escribe.** Antes de escribir por posición,
  `verificar_correspondencia` (o su equivalente en CSV).
- **Orden de las limpiezas:** espacios → acentos → mayúsculas.
- **Nombre de la descarga:** `<nombre original saneado sin extensión>_limpio.<ext>`
  (`.xls` → `.xlsx`).
- **Patrones heredados:** `RESULTADO_CADUCADO` (409) por huella del Parquet;
  `isinstance` del resultado de cada tarea; no ofrecer una descarga ya
  borrada; sondeo con tres fallos tolerados que se detiene ante error,
  cancelación o 404; barra de pasos bloqueada mientras corre la tarea.
- **Al terminar cada tarea:** pytest, ruff (check y format) y mypy en el
  backend; `npm run verificar` y `npm run build` si tocó la interfaz.

## Puntos de revisión

1. **CSV con campos entre comillas** que contienen el delimitador o un salto
   de línea: el CSV reescrito los conserva y se vuelve a leer con las mismas
   filas y columnas. Prueba en la tarea 3.
2. **CSV en UTF-8 con BOM:** sale con BOM y la primera cabecera intacta (sin
   `﻿` duplicado ni perdido). Prueba en la tarea 3.
3. **Tipo Título sin la limpieza de espacios** («juan  de la cruz», con dos
   espacios): no pierde ni añade espacios y aplica las partículas.
   Prueba en la tarea 1.
4. **Libro cuya hoja elegida no es la primera:** se escribe en esa hoja y las
   demás quedan intactas. Prueba en la tarea 2.
5. **Cancelar mientras se escribe el `.xlsx`:** la tarea queda cancelada sin
   archivo en la sesión. Prueba en la tarea 4.

---

### Tarea 1: el motor

**Archivos:**
- Crear: `backend/servicios/limpieza.py`
- Modificar: `backend/config.py` (las tres constantes)
- Modificar: `backend/tests/benchmark.py` (`--limpiar`)
- Pruebas: `backend/tests/test_limpieza.py`

**Interfaces:**
- Produce:
  - `OpcionesLimpieza(espacios: bool = True, mayusculas: Literal["sin_cambio",
    "mayusculas", "minusculas", "titulo"] = "sin_cambio", quitar_acentos: bool
    = False, conservar_enie: bool = True)`, `frozen`; propiedad
    `hace_algo -> bool`.
  - `ColumnaALimpiar(nombre: str, opciones: OpcionesLimpieza)`, `frozen`.
  - `expresion_limpieza(columna: str, opciones: OpcionesLimpieza) -> pl.Expr`.
  - `motivo_no_limpiable(tipo: pl.DataType) -> str | None`: `None` si es
    `pl.String`; si no, «es de números», «es de fechas», «es de verdadero o
    falso», «no tiene texto» (columna `Null`), «no es texto» (otro).
  - `ResumenColumna(nombre: str, cambian: int, quedan_vacias: int, ejemplos:
    list[tuple[str, str | None]])`.
  - `ResultadoLimpieza(columnas: list[ResumenColumna], cambios: pl.DataFrame,
    limpias: pl.DataFrame)`. `cambios` tiene `fila: UInt32`, `columna:
    pl.Enum(nombres pedidos)`, `antes: String`, `despues: String` (nulo = queda
    vacía). `limpias` tiene las columnas pedidas ya limpias, todas las filas,
    en el orden del archivo (lo usa el CSV).
  - `limpiar(datos: pl.DataFrame, columnas: list[ColumnaALimpiar]) ->
    ResultadoLimpieza`. Lanza `ConfiguracionInvalida` si una columna no existe,
    no es limpiable (con su motivo), está repetida o no hace nada.

- [ ] **Paso 1: escribir las pruebas que fallan** (`tests/test_limpieza.py`)
  - `test_espacios`: `["  Ana  ", "Ana Ruiz", "Ana\tRuiz", "Ana\nRuiz", "Ana   Ruiz"]`
    → `["Ana", "Ana Ruiz", "Ana Ruiz", "Ana Ruiz", "Ana Ruiz"]`.
  - `test_solo_blancos_queda_vacia`: `["   ", " "]` → ambos nulos;
    `quedan_vacias == 2`.
  - `test_quitar_acentos_conservando_enie`: `["José Núñez", "Pingüino"]` →
    `["Jose Nuñez", "Pinguino"]`; con `conservar_enie=False` → `"Jose Nunez"`;
    también con `Ñ` mayúscula.
  - `test_mayusculas_y_minusculas`: «José» → «JOSÉ» / «josé».
  - `test_titulo_con_particulas`: «JUAN DE LA CRUZ» → «Juan de la Cruz»;
    «DE LA O» → «De la O»; «MARÍA-JOSÉ Y LUIS» → «María-José y Luis».
  - `test_titulo_sin_espacios_conserva_los_dobles`: espacios `False`,
    «juan  de la cruz» → «Juan  de la Cruz» (punto de revisión 3).
  - `test_orden_espacios_acentos_mayusculas`: « josé  pérez » con todo y
    Título → «Jose Perez».
  - `test_solo_salen_las_que_cambian`: `["ANA", "ana", None]` con
    `mayusculas` → un cambio (fila 1, «ana» → «ANA»); el nulo no sale.
  - `test_resumen_y_ejemplos`: 10 valores con 6 distintos que cambian →
    `cambian` = filas que cambian, `ejemplos` 4, distintos, por orden de
    aparición.
  - `test_columna_no_limpiable`: `motivo_no_limpiable(pl.Int64)` == «es de
    números»; `pl.Date` y `pl.Datetime` → «es de fechas»; `limpiar` sobre
    ella lanza `ConfiguracionInvalida` que nombra la columna y el motivo.
  - `test_columna_mezclada_no_cambia_numeros_ni_fechas`: texto `["  a ", "123",
    "2026-10-01 00:00:00"]` con todo → sólo cambia la fila 0.
  - `test_rechaza_repetida_inexistente_y_sin_limpieza`.
  - `test_varias_columnas_cada_una_a_su_modo`: dos columnas con opciones
    distintas; los cambios llevan su `columna` y `limpias` ambas.
- [ ] **Paso 2: ejecutarlas** — `.venv\Scripts\python.exe -m pytest tests/test_limpieza.py -q`.
  Esperado: fallan al importar `servicios.limpieza`.
- [ ] **Paso 3: implementar** `servicios/limpieza.py`.
  - Espacios: `str.replace_all(r"\s+", " ")` (el `\s` de polars es Unicode e
    incluye U+00A0), `str.strip_chars()`, y `""` → nulo.
  - Acentos: con `conservar_enie`, ñ/Ñ → marcadores privados (``,
    ``) antes; `str.normalize("NFD")`, `str.replace_all(r"\p{Mn}", "")`;
    restaurar después.
  - Título (comprobado en polars 1.44):
    ```python
    palabra = pl.element()
    expr.str.to_lowercase().str.split(" ").list.eval(
        pl.when(palabra.is_in(ajustes.particulas_titulo) & (palabra.cum_count() > 1))
        .then(palabra)
        .otherwise(palabra.str.to_titlecase())
    ).list.join(" ")
    ```
  - Cambios: por columna, `with_row_index("fila")`, filtrar
    `antes.is_not_null() & antes.ne_missing(despues)`, apilar.
- [ ] **Paso 4: ejecutarlas** — esperado: todas pasan.
- [ ] **Paso 5: benchmark** — `--limpiar`: 100 000 filas × 5 columnas de
  nombres sucios, todas las limpiezas con Título; imprime el tiempo de
  `limpiar`. Esperado < 0,5 s; si no, se busca la causa antes de seguir.
- [ ] **Paso 6: registro** — pytest, ruff y mypy en verde; apuntar la tarea.

### Tarea 2: escribir el `.xlsx`

**Archivos:**
- Modificar: `backend/servicios/escritura_base.py`
- Pruebas: `backend/tests/test_escritura_base.py`

**Interfaces:**
- Consume: `ResultadoLimpieza.cambios` (tarea 1).
- Produce:
  - `ResultadoEscrituraLimpieza(escritas: int, con_formula: int,
    no_coinciden: int)`, dataclass.
  - `escribir_limpieza(ruta_origen: Path, hoja_activa: str, columnas_base:
    list[str], cambios: pl.DataFrame, destino: Path, progreso:
    Callable[[str, int, int], None] | None = None) ->
    ResultadoEscrituraLimpieza`.

- [ ] **Paso 1: pruebas que fallan**
  - `test_limpieza_conserva_formato_y_solo_cambia_lo_limpiado`: con
    `libro_con_estilo` y una lista desplegable; tras escribir dos cambios, esas
    dos celdas tienen el valor nuevo y conservan su estilo; todas las demás
    celdas, idénticas en valor; listas y formato condicional siguen; también
    con `libro_como_excel` (x14).
  - `test_limpieza_vacia_la_celda_si_despues_es_nulo`.
  - `test_limpieza_no_toca_formulas`: una celda `="  a  "` con un cambio
    pedido → sigue con la fórmula; `con_formula == 1`.
  - `test_limpieza_no_toca_celdas_que_no_coinciden`: el `antes` no es lo que
    hay en la celda (o la celda es un número) → no se toca; `no_coinciden == 1`.
  - `test_limpieza_aborta_si_las_cabeceras_no_cuadran` (`ConfiguracionInvalida`
    de `verificar_correspondencia`).
  - `test_limpieza_en_una_hoja_que_no_es_la_primera` (punto de revisión 4):
    la otra hoja queda idéntica.
  - `test_limpieza_informa_el_progreso`: llamadas con fase `"escribiendo"`,
    la última con `hechas == total`.
- [ ] **Paso 2: ejecutarlas** — esperado: fallan al importar `escribir_limpieza`.
- [ ] **Paso 3: implementar** como `escribir_base_actualizada` (rechaza lo que
  no sea `.xlsx`, `_abrir_libro`, hoja, `verificar_correspondencia`,
  `_restaurar_x14`, guardar), recorriendo `cambios.iter_rows()`. Fórmula:
  `celda.data_type == "f"`. Discordante: `not isinstance(celda.value, str) or
  celda.value != antes`. Progreso cada 5 000 cambios, y al cargar y al guardar.
- [ ] **Paso 4: ejecutarlas** — esperado: pasan.
- [ ] **Paso 5: registro** — pytest, ruff, mypy; apuntar la tarea.

### Tarea 3: escribir el `.csv`

**Archivos:**
- Modificar: `backend/servicios/generacion_salida.py`
- Pruebas: `backend/tests/test_generacion_salida.py`

**Interfaces:**
- Consume: `ResultadoLimpieza.limpias` (tarea 1); `sanear_cabeceras`
  (`lectura_archivos`).
- Produce: `escribir_csv_limpio(ruta_origen: Path, codificacion: str,
  delimitador: str, columnas_sesion: list[str], limpias: pl.DataFrame,
  destino: Path) -> None`.

- [ ] **Paso 1: pruebas que fallan**
  - `test_csv_limpio_conserva_delimitador_codificacion_y_cabecera`: original
    cp1252 con `;`, cabecera `NOMBRE;NOMBRE;CIUDAD` (la sesión la tiene como
    `NOMBRE`, `NOMBRE_2`, `CIUDAD` o lo que devuelva `sanear_cabeceras`); se
    limpia `CIUDAD`; el resultado decodifica en cp1252, usa `;`, su cabecera es
    la original y la otra columna sale byte a byte igual de texto.
  - `test_csv_limpio_con_comillas_delimitador_y_saltos` (punto de revisión 1):
    un campo `"Ruiz; Ana"` y otro con salto de línea; el resultado vuelve a
    leerse con polars con las mismas filas y columnas.
  - `test_csv_limpio_conserva_el_bom` (punto de revisión 2): original UTF-8
    con BOM → resultado con un solo BOM y la primera cabecera sin `﻿`.
  - `test_csv_limpio_escapa_formulas`: un valor limpio `=SUMA(1)` sale
    escapado como en `escapar_formulas`.
  - `test_csv_limpio_aborta_si_no_cuadra`: distinto número de filas o
    cabeceras → `ConfiguracionInvalida`.
- [ ] **Paso 2: ejecutarlas** — esperado: fallan al importar.
- [ ] **Paso 3: implementar.** Leer los bytes; si empiezan por BOM UTF-8,
  quitarlo y recordarlo; decodificar con `codificacion`; `pl.read_csv(...,
  separator=delimitador, has_header=False, infer_schema=False,
  quote_char='"')`; comprobar filas y `sanear_cabeceras(fila 0) ==
  columnas_sesion`; sustituir por posición las columnas de `limpias` (filas
  1…n), con escape de fórmulas; `write_csv(separator=delimitador,
  include_header=False)` a texto, codificar (con BOM si lo tenía). Un
  `UnicodeEncodeError` → `ConfiguracionInvalida` que sugiere guardar en UTF-8.
- [ ] **Paso 4: ejecutarlas** — esperado: pasan.
- [ ] **Paso 5: registro** — pytest, ruff, mypy; apuntar la tarea.

### Tarea 4: la API

**Archivos:**
- Crear: `backend/modelos/limpieza.py`, `backend/rutas/limpieza.py`
- Modificar: `backend/main.py` (registrar el enrutador)
- Pruebas: `backend/tests/test_api_limpieza.py`

**Interfaces:**
- Consume: tareas 1–3; `registro_tareas`, `Sesion.ruta_parquet`,
  `ruta_origen`, `ruta_descarga`, `archivo("a")` (con `extension`,
  `hoja_activa`, `codificacion`, `delimitador`); `ResultadoCaducado`;
  `generacion_salida.escribir_xlsx` (para `.xls`).
- Produce (prefijo `/sesion/{id_sesion}/limpieza`):
  - `GET /columnas` → `RespuestaColumnasLimpieza(columnas:
    list[ColumnaLimpiable(nombre: str, limpiable: bool, motivo: str | None)],
    sale_sin_formato: bool)` (`True` si es `.xls`).
  - `POST /vista_previa` (`SolicitudLimpieza`) → `RespuestaVistaPreviaLimpieza
    (columnas: list[ResumenColumnaSalida(nombre, cambian, quedan_vacias,
    ejemplos: list[EjemploLimpieza(antes: str, despues: str | None)])],
    total_cambian: int)`.
  - `POST ""` (`SolicitudLimpieza`) → 202 `RespuestaLanzamientoLimpieza(id_tarea,
    estado)`.
  - `DELETE /{id_tarea}`, `GET /{id_tarea}/progreso` (`Progreso`).
  - `GET /{id_tarea}/resultado` → `RespuestaResultadoLimpieza(**RespuestaSalida,
    escritas: int, con_formula: int, no_coinciden: int)`; registra la
    descarga en `sesion.descargas` y se sirve con `GET /descargas/{id}`.
  - `SolicitudLimpieza(columnas: list[ColumnaSolicitada])`, `min_length=1`,
    `max_length=ajustes.max_columnas_limpieza`, nombres sin repetir;
    `ColumnaSolicitada(nombre: NombreColumna, espacios: bool, mayusculas:
    Literal[...], quitar_acentos: bool, conservar_enie: bool)`.

- [ ] **Paso 1: pruebas que fallan** (`TestClient`, con `gestor.raiz` en
  `tmp_path` como el resto de pruebas de API)
  - `test_columnas_marca_las_no_limpiables`: un `.xlsx` con una columna de
    números y otra de fechas → `limpiable False` con su motivo.
  - `test_vista_previa`: cifras y ejemplos por columna y `total_cambian`.
  - `test_xlsx_de_extremo_a_extremo`: lanzar → progreso hasta `completada` →
    resultado (`escritas`, `con_formula`) → descarga: nombre
    `…_limpio.xlsx`, celdas cambiadas y formato intacto; segunda descarga del
    mismo id → 404.
  - `test_csv_de_extremo_a_extremo`: cp1252 con `;` → `…_limpio.csv` con el
    mismo delimitador y codificación.
  - `test_xls_sale_como_xlsx_de_datos`: `sale_sin_formato True`; la descarga
    es `…_limpio.xlsx`.
  - `test_validacion`: columna inexistente, no limpiable, repetida, sin
    limpieza, más de 30 → 422 con el envoltorio de error y un mensaje que
    nombra el problema.
  - `test_resultado_caducado_al_volver_a_subir`: se vuelve a subir a la ranura
    «a» antes de pedir el resultado → 409 `RESULTADO_CADUCADO`; también si se
    sube mientras la tarea espera en cola.
  - `test_cancelar_mientras_escribe` (punto de revisión 5): la tarea queda
    cancelada y `resultado` no ofrece descarga.
  - `test_registros_sin_datos`: con `caplog`, ni nombres de columna ni valores.
- [ ] **Paso 2: ejecutarlas** — esperado: 404 (rutas sin registrar).
- [ ] **Paso 3: implementar** siguiendo `rutas/duplicados.py` y `rutas/union.py`:
  - la huella de la ranura «a» como `rutas/comparacion._huella`; se guarda al
    lanzar y se comprueba al empezar la tarea y en `resultado`;
  - el cálculo de la vista previa y la lectura del Parquet en
    `asyncio.to_thread`; la tarea recalcula `limpiar` (no reutiliza la vista
    previa);
  - el trabajo elige por `extension`: `.xlsx` → `escribir_limpieza`; `.csv` →
    `escribir_csv_limpio`; `.xls` → los datos del Parquet con las columnas de
    `limpias` sustituidas, a `escribir_xlsx`;
  - `resultado` comprueba `isinstance` del resultado de la tarea y que el
    archivo aún exista.
- [ ] **Paso 4: ejecutarlas** — esperado: pasan.
- [ ] **Paso 5: registro** — suite completa, ruff, mypy; repasar la lista de
  seguridad de CLAUDE.md; apuntar la tarea.

### Tarea 5: configuración guardada

**Archivos:**
- Modificar: `backend/modelos/configuracion.py`, `backend/servicios/configuraciones.py`
- Pruebas: `backend/tests/test_configuraciones.py`, `backend/tests/test_api_configuracion.py`

**Interfaces:**
- Produce: `Tarea` con `"limpiar"`; `ColumnaConfigLimpiar` y
  `ConfiguracionLimpiar` (spec §6) y el campo `limpiar` en
  `ArchivoConfiguracion` (también en `_solo_su_tarea`); `_campos` devuelve
  `("columnas", i, nombre, "a")`; `opciones_de` devuelve
  `{"columnas": [opciones de cada una, sin el nombre]}` en el mismo orden.

- [ ] **Paso 1: pruebas que fallan**
  - `test_configuracion_limpiar_valida`, `test_limpiar_rechaza_repetidas_y_mas_de_30`,
    `test_limpiar_mayusculas_fuera_de_lista` (mensaje que nombra el campo).
  - `test_api_resolver_limpiar`: con el archivo en «a», una columna igual salvo
    la forma → `encontrada`; sin archivo → `pendiente`.
- [ ] **Paso 2: ejecutarlas** — esperado: fallan.
- [ ] **Paso 3: implementar.**
- [ ] **Paso 4: ejecutarlas** — esperado: pasan.
- [ ] **Paso 5: registro** — suite, ruff, mypy; apuntar la tarea.

Ruling ya tomado: «una columna emparejada que no es limpiable queda como
ausente» (spec §6) se hace en la interfaz, que ya tiene `limpiable` de
`/columnas`; así el resolvedor común no necesita saber de tipos.

### Tarea 6: la interfaz

**Archivos:**
- Crear: `frontend/src/tipos/limpieza.ts`, `frontend/src/estado/limpiar.ts`,
  `frontend/src/limpiar/AsistenteLimpiar.tsx`, `PasoArchivoLimpiar.tsx`,
  `PasoColumnasLimpiar.tsx`, `PasoResultadoLimpiar.tsx`
- Modificar: `frontend/src/servicios/api.ts` (`apiLimpieza`), `App.tsx`,
  `index.css`, el tipo de tarea de las configuraciones en el frontend

**Interfaces:**
- Consume: las rutas de la tarea 4 y la configuración de la tarea 5.
- Produce: `Modo` con `"limpiar"`; `apiLimpieza.columnas(sesion)`,
  `.vistaPrevia(sesion, solicitud)`, `.lanzar(sesion, solicitud)`,
  `.cancelar(sesion, id)`, `.progreso(sesion, id)`, `.resultado(sesion, id)`.

- [ ] **Paso 1: tipos y cliente** — `tipos/limpieza.ts` como espejo de
  `modelos/limpieza.py`; `apiLimpieza`. El archivo se sube con
  `api.subirArchivo(sesion, "a", archivo)`.
- [ ] **Paso 2: reductor** `estado/limpiar.ts`, guardado en `sessionStorage`
  como `cruce_fuzzy.limpiar`: paso, sesión, archivo, columnas y opciones por
  columna (por defecto espacios sí, sin cambio, acentos no, Ñ sí), vista
  previa, id de tarea, resultado, `descargado`. Cambiar el archivo o una
  opción tras generar descarta el resultado (con confirmación si no se
  descargó, como Unir).
- [ ] **Paso 3: pasos.**
  - `PasoArchivoLimpiar`: como `duplicados/PasoArchivo.tsx`; con
    `sale_sin_formato`, `Alerta`: «Los .xls no se pueden escribir en su
    formato: el archivo limpio saldrá como .xlsx, sin colores ni listas.»
  - `PasoColumnasLimpiar`: casillas por columna (las no limpiables
    desactivadas con su motivo); por cada marcada, «Quitar espacios de más»,
    `ControlSegmentado` «Sin cambio · MAYÚSCULAS · minúsculas · Tipo Título»,
    «Quitar acentos» y, si está marcada, «Conservar la Ñ»; a su lado «Cambian
    N celdas» (o «No cambia nada») y los ejemplos «antes → después» (vacía se
    muestra «(vacía)»). Vista previa 500 ms después del último cambio, una
    petición en vuelo, respuesta vieja descartada. `CargarConfiguracion` /
    `GuardarConfiguracion` con tarea `limpiar`; una columna resuelta que no es
    limpiable se trata como ausente con su motivo. «Siguiente» desactivado sin
    ninguna columna con algo que cambiar.
  - `PasoResultadoLimpiar`: «Se cambiarán N celdas en M columnas»; «Generar
    archivo limpio», `BarraProgreso`, sondeo con el patrón común, descarga;
    avisos: «N celdas con fórmula no se cambiaron» y «N celdas no se
    cambiaron porque en el archivo no coincidían con lo leído».
    `EncabezadoPaso` con naturaleza de sólo lectura sobre el subido.
- [ ] **Paso 4: `App.tsx`** — séptima tarjeta «Limpiar columnas» con el texto
  de la spec §7.1; sesión propia; `trabajoPendiente` para `limpiar`
  (generado y no descargado); rejilla `md:grid-cols-2 xl:grid-cols-4` (y la
  de 3 actual pasa a esa).
- [ ] **Paso 5: color** en `index.css` con `data-tarea="limpiar"`: ámbar
  oscuro con contraste ≥ 4,5:1 sobre blanco y ≥ 25° de matiz respecto al rojo
  de «Borrar» y a `#a3266f`; también su variante oscura como las demás.
  Apuntar en el registro el tono, el contraste y las distancias medidas.
- [ ] **Paso 6: verificar** — `npm run verificar` y `npm run build`, sin
  errores.
- [ ] **Paso 7: navegador** — servidor de prueba en un puerto 81xx con los
  ejemplos copiados a `dist`: recorrido completo con `.xlsx`, `.csv` y una
  configuración guardada y vuelta a cargar; inicio 4 + 3 en ancho y móvil en
  modo oscuro; recargar a mitad conserva el estado. Parar el servidor y
  reconstruir para dejar `dist` limpio.
- [ ] **Paso 8: registro** — apuntar la tarea.

### Tarea 7: ejemplo, documentación y entrega

**Archivos:**
- Modificar: `ejemplos/crear_ejemplos.py`, `iniciar.bat`, `README.md`, `CLAUDE.md`

- [ ] **Paso 1: ejemplo** — `crear_padron_sucio(destino: Path) -> Path` crea
  `ejemplos/padron_sucio.xlsx` con lo que pide la spec §9 (espacios dobles y
  finales, un espacio duro, minúsculas y mayúsculas con partículas, acentos y
  Ñ, una celda con fórmula, una columna de fechas, cabecera de color y lista
  desplegable), y `main` imprime qué probar. Comprobar por la API que limpiar
  `NOMBRE` con Título y acentos da las cifras impresas.
- [ ] **Paso 2: `iniciar.bat`** — comprueba `ejemplos\padron_sucio.xlsx` y su
  mensaje nombra las siete tareas. Sólo ASCII y CRLF
  (`tests/test_scripts.py` lo vigila).
- [ ] **Paso 3: documentación** — README (tabla de tareas, índice, apartado
  «Limpiar columnas», ejemplo, rendimiento con la cifra medida, tabla de
  pruebas) y CLAUDE.md (estructura, tabla de trabajos, decisiones de la spec
  §9 y el color, cifra de referencia, tabla de pruebas con el total real).
- [ ] **Paso 4: control final** — pytest completo, ruff check y format, mypy,
  `npm run verificar`, `npm run build`; `dist` sin ejemplos.
- [ ] **Paso 5: revisión final** — un revisor nuevo con el modelo más capaz
  sobre todo lo cambiado, con este plan, la spec y los puntos de revisión; se
  le indica **redirigir `gestor.raiz` a una carpeta temporal** en cualquier
  prueba que escriba (la vez anterior borró `%TEMP%\cruce_fuzzy`).
- [ ] **Paso 6: entrega** — `empaquetar.ps1` y verificar el zip (sin carpetas
  excluidas, sin ejemplos en `dist`, `iniciar.bat` con CRLF, los archivos
  nuevos dentro).

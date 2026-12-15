# Comparar dos versiones — plan de implementación

> **Para agentes:** SUB-HABILIDAD OBLIGATORIA: usar superpowers:subagent-driven-development
> (recomendada) o superpowers:executing-plans para ejecutar este plan tarea a tarea. Los
> pasos usan casillas (`- [ ]`) para seguir el avance.

**Objetivo:** una quinta tarea que compara la versión original y la nueva de un
archivo por una columna clave, y entrega dos cosas:
- un informe de diferencias en Excel;
- una copia de la versión nueva con los cambios marcados.

**Arquitectura:**
- **Motor:** `servicios/comparacion.py`, sólo lectura. Reutiliza de
  Consolidar `normalizar_clave`, el índice por clave (que pasa a ser público)
  y `canonizar_par`.
- **Informe:** se escribe con una función nueva de varias hojas en
  `generacion_salida.py`.
- **Copia marcada:** una función nueva en `escritura_base.py` con openpyxl,
  que verifica la correspondencia de las cabeceras antes de marcar.
- **Rutas:** finas, en `rutas/comparacion.py`.
- **Interfaz:** un asistente de tres pasos en `frontend/src/comparar/`.

**Tecnologías:** FastAPI, pydantic v2, polars, xlsxwriter, openpyxl, React 18 +
TypeScript + Tailwind v4.

**Especificación:** [docs/superpowers/specs/2026-10-09-comparar-versiones-design.md](../specs/2026-10-09-comparar-versiones-design.md)

**El proyecto no es un repositorio git.** Antes de empezar, se hace un
respaldo con `empaquetar.ps1`. Donde un plan diría «commit», aquí se apunta la
tarea en el registro de avance del scratchpad.

## Restricciones globales

- **Idioma:** todo en español.
- **Mensajes:** para personal no técnico.
- **Capas:** `servicios/` no importa FastAPI.
- **Constantes:** sólo en `config.py`.
- **Registros:** sólo cifras, nunca nombres de columna ni valores.
- **Rendimiento:** nada de bucles por fila sobre los datos; todo con
  expresiones de polars.
- **Lectura del Parquet:** sólo las columnas necesarias.
- **Los archivos subidos no se modifican nunca.** La copia marcada se escribe
  en un archivo nuevo y sólo tras `verificar_correspondencia`.
- **Números de fila de Excel:** índice + 2.
- **Colores de la copia marcada:**
  - `#FFF2CC` para las celdas cambiadas;
  - `#E2F0D9` para las filas añadidas.
- **Tope de comentarios:** `ajustes.max_comentarios_marcado = 5000`.
- **Nombres de las descargas:**
  - `<nombre de la nueva>_comparacion.xlsx`;
  - `<nombre de la nueva>_marcado.xlsx`.
- **Configuración guardada:** tarea `"comparar"`; `version` sigue en 1; se
  guardan las columnas **excluidas**.
- **Al terminar cada tarea del backend:** pytest, ruff y mypy en verde.
- **Al terminar cada tarea del frontend:** `npm run verificar` y
  `npm run build`.

## Puntos de revisión

1. **Clave numérica en una versión y texto en la otra:**
   - caso: un Excel lee `007` como 7 y el CSV como `"007"`;
   - lo esperado: con «ignorar ceros a la izquierda» las filas se emparejan;
     sin esa opción, son una añadida y una quitada, nunca un error;
   - prueba: tarea 1, `test_clave_numero_contra_texto`.
2. **Número que Excel guarda como `5.0` frente a `"5"`:**
   - lo esperado: no es un cambio, porque `a_texto` iguala los enteros
     flotantes;
   - prueba: tarea 1, `test_entero_flotante_no_es_cambio`.
3. **Valores con fórmula (`=SUMA`) en «Antes» o «Después» del informe:**
   - lo esperado: se escapan;
   - prueba: tarea 5, en `test_informe_hojas`.
4. **La hoja de la nueva cambió de cabeceras entre la subida y la descarga
   marcada, o tiene un título encima:**
   - lo esperado: error claro y ningún archivo generado;
   - prueba: tarea 4, `test_marcado_rechaza_cabeceras_distintas`.
5. **Resultado caducado:**
   - caso: cambiar un archivo, una hoja, una clave, sus opciones o las
     columnas excluidas;
   - lo esperado: se borran `idTarea` y el resumen;
   - se comprueba en el reductor (tarea 7) y a mano (tarea 11).

---

### Tarea 1: Motor de comparación

**Archivos:**
- Modificar: `backend/servicios/consolidacion.py`
  - `_indice_por_clave` pasa a llamarse `indice_por_clave`, con un argumento
    nuevo, `tipo_repetida: str | None = None`;
  - si se indica, es el `tipo` de la incidencia de claves repetidas; si no,
    se mantiene la lógica actual («archivo base» → BASE, el resto →
    APORTACION);
  - se actualizan sus usos, sin cambiar el comportamiento.
- Crear: `backend/servicios/comparacion.py`
- Crear: `backend/tests/test_comparacion.py`

**Interfaces:**
- **Usa:**
  - de `consolidacion`: `normalizar_clave`, `indice_por_clave`,
    `OpcionesClave`, `Incidencia`, `INCIDENCIA_CLAVE_VACIA`;
  - de `normalizacion`: `canonizar_par` y `a_texto`;
  - de `configuraciones`: `forma_canonica`.
- **Produce:**
  - **Constantes:**
    - `TIPO_RELLENO = "relleno"`, `TIPO_BORRADO = "borrado"`,
      `TIPO_MODIFICADO = "modificado"`;
    - `INCIDENCIA_CLAVE_REPETIDA_ORIGINAL = "CLAVE_REPETIDA_ORIGINAL"`,
      `INCIDENCIA_CLAVE_REPETIDA_NUEVA = "CLAVE_REPETIDA_NUEVA"`;
    - `ORIGEN_ORIGINAL = "versión original"`, `ORIGEN_NUEVA = "versión nueva"`.
  - **`Columnas`** (dataclass) y su cálculo:
    - campos: `comunes: list[tuple[str, str]]` (original, nueva; en el orden
      de la nueva), `solo_original: list[str]`, `solo_nueva: list[str]`,
      `chocan: list[str]`;
    - `columnas_de(original: list[str], nueva: list[str]) -> Columnas`:
      empareja por `forma_canonica`. Si dos columnas de una misma versión
      dan la misma forma, van a `chocan` y no a `comunes`.
  - **`ConfiguracionComparacion`** (dataclass congelada):
    - `columna_clave_original: str`, `columna_clave_nueva: str`;
    - `opciones_clave: OpcionesClave`;
    - `columnas_excluidas: frozenset[str] = frozenset()`, con nombres de la
      original.
  - **`EstadisticasComparacion`** (dataclass), con `como_dict()`:
    - `filas_original`, `filas_nueva`, `emparejadas`, `anadidas`, `quitadas`;
    - `filas_con_cambios`, `celdas_cambiadas`, `rellenos`, `borrados`,
      `modificados`;
    - `cambios_por_columna: list[tuple[str, int]]`, de más a menos y, en
      empate, en el orden de la nueva;
    - `segundos_total`.
  - **`ResultadoComparacion`** (dataclass):
    - `cambios: pl.DataFrame`, con `clave` (String, la original de la nueva),
      `fila_original` (Int64), `fila_nueva` (Int64), `columna` (nombre en la
      nueva), `tipo`, `antes` (String), `despues` (String);
    - `filas_anadidas: list[int]` y `filas_quitadas: list[int]`, índices
      desde 0;
    - `columnas: Columnas`;
    - `comparadas: list[tuple[str, str]]`, las comunes menos las claves y
      las excluidas;
    - `incidencias: list[Incidencia]`;
    - `estadisticas`;
    - `config`.
  - **`comparar_versiones`**:
    `(original: pl.DataFrame, nueva: pl.DataFrame, config: ConfiguracionComparacion, progreso: CallbackProgreso | None = None) -> ResultadoComparacion`.

- [ ] **Paso 1: Pruebas que fallan.** Función auxiliar `comparar(filas_original, filas_nueva, **config)`, que construye los marcos desde listas con cabecera.
  - **`test_identicas_sin_cambios`:** cero cambios, añadidas y quitadas; `emparejadas == filas`.
  - **`test_tres_tipos_de_cambio`:**
    - una fila con `""→"x"` (relleno), `"y"→""` (borrado) y `"a"→"b"` (modificado);
    - `antes` y `despues` tal como venían, incluidos espacios internos.
  - **`test_anadidas_y_quitadas`:** las claves que sólo están en una versión, en orden de fila.
  - **`test_clave_con_opciones`:** `" 007 "` contra `"007"` y `"abc"` contra `"ABC"` se emparejan con las opciones por defecto.
  - **`test_clave_numero_contra_texto`:**
    - entero `7` en la original y `"007"` en la nueva;
    - con `ignorar_ceros_izquierda=True` se emparejan;
    - sin la opción, salen 1 añadida y 1 quitada.
  - **`test_fecha_no_es_cambio`:** `pl.Date(2026,9,1)` contra `"01/09/2026"` no es un cambio.
  - **`test_entero_flotante_no_es_cambio`:** `5.0` (Float64) contra `"5"` no es un cambio.
  - **`test_espacios_extremos_no_son_cambio`:** `"Ana "` contra `"Ana"` no es un cambio.
  - **`test_claves_vacias_y_repetidas`:**
    - en cada versión: sus filas no se comparan;
    - incidencias `CLAVE_VACIA` y `CLAVE_REPETIDA_ORIGINAL` / `_NUEVA` con `origen` correcto;
    - una clave repetida en la nueva no cuenta como añadida.
  - **`test_clave_inservible`:** clave con un único valor en más de una fila → `ConfiguracionInvalida` con «mismo valor en todas las filas».
  - **`test_columnas_de`:**
    - `["NOMBRE","Fecha Nac"]` contra `["nombre","FECHA_NAC","NUEVA"]` → comunes `[("NOMBRE","nombre"),("Fecha Nac","FECHA_NAC")]` y `solo_nueva == ["NUEVA"]`;
    - `["A","a"]` contra `["A"]` → `chocan == ["A"]` y ninguna común.
  - **`test_excluidas`:** una columna excluida no produce cambios, ni figura en `comparadas`.
  - **`test_orden_de_cambios`:** por `fila_nueva` y luego por el orden de las columnas en la nueva.
  - **`test_cambios_por_columna`:** ordenados de más a menos.
  - **`test_cancelar`:** `progreso` que lanza `TareaCancelada` → se propaga.
- [ ] **Paso 2:** `pytest tests/test_comparacion.py -q`. Debe fallar con un error de importación.
- [ ] **Paso 3:** Hacer público `indice_por_clave` y comprobar que `tests/test_consolidacion.py` y `tests/test_api_consolidacion.py` siguen en verde.
- [ ] **Paso 4:** Implementar el motor.
  1. **Leer la clave original** de cada fila: `a_texto(serie).str.strip_chars()`.
  2. **Montar los índices:** `indice_por_clave(normalizar_clave(...), originales, etiqueta, incidencias, tipo_repetida=...)` en cada versión.
  3. **Clave inservible:** si una versión tiene más de una fila y `n_unique` de su clave normalizada no vacía es ≤ 1, se lanza el error.
  4. **Emparejar:** `join(how="full", coalesce=True)` de los dos índices por `clave`.
     - `fila_nueva` nula → quitada;
     - `fila_original` nula → añadida;
     - las dos → emparejada.
  5. **Comparar cada columna** de `comparadas`:
     - tomar las dos series reordenadas por las filas emparejadas (`gather`);
     - aplicar `canonizar_par`;
     - máscara de distintas;
     - clasificar con `pl.when` (`""`→relleno, →`""` borrado, resto modificado);
     - `antes` y `despues` con `a_texto` de las series originales;
     - informar `progreso("comparando", i, total)`.
  6. **Unir los cambios:** `pl.concat` de los marcos por columna y ordenar por `fila_nueva` y la posición de la columna.
  7. **Registrar:** filas, columnas, cambios y milisegundos.
- [ ] **Paso 5:** Las pruebas pasan. Después, pytest completo, ruff, `ruff format` y mypy.
- [ ] **Paso 6:** Apuntar en el registro de avance.

### Tarea 2: Medición

**Archivos:** Modificar `backend/tests/benchmark.py`.

- [ ] **Paso 1:** Añadir la opción `--comparar`.
  - Genera una original de N filas × 10 columnas (clave `F000001`…).
  - La nueva copia la original con:
    - un 5 % de celdas cambiadas;
    - un 1 % de filas quitadas y un 1 % añadidas;
    - el orden barajado.
  - Mide `comparar_versiones` con N = 10 000, 100 000 y 300 000, e imprime filas, cambios y segundos.
- [ ] **Paso 2:** Ejecutarlo y apuntar las cifras en el registro de avance.
  - Se espera que 100 000 filas tarden **pocos segundos**.
  - Si pasa de 10 s, revisar el paso 5 del motor antes de seguir; por ejemplo, un `gather` por columna repetido.
- [ ] **Paso 3:** Apuntar en el registro de avance.

### Tarea 3: Escritura de un libro de varias hojas

**Archivos:**
- Modificar: `backend/servicios/generacion_salida.py`
- Modificar: `backend/tests/test_generacion_salida.py`

**Interfaces:**
- **Produce:**
  `escribir_libro_xlsx(hojas: list[tuple[str, pl.DataFrame]], ruta: Path, max_filas: int = 1_048_575) -> Path`.
  - **Formato de cada hoja:** el mismo que `escribir_xlsx` (cabecera, fila fija, autofiltro, anchos, escape de fórmulas, `default_date_format`, memoria constante).
  - **Tope de filas:** si una hoja tiene más de `max_filas`, lanza `DemasiadasFilas` **antes de crear el archivo**, nombrando la hoja.
  - **Código común:** `escribir_xlsx` pasa a usar el mismo código para su única hoja; sin el sombreado, que sigue siendo sólo suyo.

- [ ] **Paso 1: Pruebas que fallan.**
  - **`test_libro_varias_hojas`:** dos hojas con sus nombres, cabeceras y filas (leídas con openpyxl).
  - **`test_libro_escapa_formulas`:** `"=SUMA(A1)"` → `"'=SUMA(A1)"`.
  - **`test_libro_tope_por_hoja`:** `max_filas=2` y una hoja de 3 filas → `DemasiadasFilas` con el nombre de la hoja en el mensaje, y el archivo no existe.
- [ ] **Paso 2:** Las pruebas fallan.
- [ ] **Paso 3:** Implementar.
- [ ] **Paso 4:** Las pruebas pasan; pytest, ruff y mypy en verde.
- [ ] **Paso 5:** Apuntar en el registro de avance.

### Tarea 4: Versión nueva marcada

**Archivos:**
- Modificar: `backend/servicios/escritura_base.py`
  - `verificar_correspondencia` recibe `nombre_archivo: str = "archivo base"`, usado en sus dos mensajes en lugar del texto fijo;
  - función nueva para la copia marcada.
- Modificar: `backend/config.py`: `max_comentarios_marcado: int = 5000`.
- Modificar: `backend/tests/test_escritura_base.py`

**Interfaces:**
- **Produce:**
  `escribir_version_marcada(ruta_origen: Path, hoja_activa: str, columnas: list[str], cambios: pl.DataFrame, filas_anadidas: list[int], quitadas: int, destino: Path, max_comentarios: int) -> Path`.
  - **Entrada:** `cambios` con las columnas del motor; la posición de cada columna sale de `columnas`, que son los nombres leídos de la nueva.
  - **Cuándo se rechaza:**
    - si `ruta_origen` no es `.xlsx` → `ConfiguracionInvalida` («La versión nueva no es un libro de Excel (.xlsx): sólo se puede generar el informe.»);
    - si la hoja no existe → `ConfiguracionInvalida`.
  - **Antes de marcar:** `verificar_correspondencia(hoja, columnas, nombre_archivo="la versión nueva")`.
  - **Celda cambiada:** relleno sólido `FFF2CC`.
    - Comentario (`openpyxl.comments.Comment`, autor «CruceFuzzy»), sólo si `cambios.height <= max_comentarios`:
      - modificado: «Antes: X»;
      - relleno: «Antes: (vacía)»;
      - borrado: «Antes: X (ahora vacía)».
  - **Fila añadida:** relleno `E2F0D9` en las columnas 1…`len(columnas)`.
  - **Hoja «Leyenda»** al final. Si el nombre ya existe, «Leyenda (CruceFuzzy)». Contiene:
    - las dos muestras de color con su significado;
    - «N filas de la versión original no están en esta: véalas en el informe (hoja «Quitadas»).»;
    - si se omitieron los comentarios, una línea que lo dice.
  - **Extensión x14:** se restaura en todas las hojas, como en `escribir_base_actualizada`. Se extrae a una función privada `_restaurar_x14(libro, ruta_origen)`, compartida por las dos.

- [ ] **Paso 1: Pruebas que fallan.**
  - **`test_marcado_celda_y_comentario`:**
    - con un `.xlsx` de 3 filas, cambiar la celda B3;
    - fondo `FFF2CC` y comentario «Antes: …»;
    - el resto sin fondo;
    - el valor de la celda es el de la nueva, sin tocar.
  - **`test_marcado_fila_anadida`:** las celdas de la fila en `E2F0D9`.
  - **`test_marcado_leyenda`:** existe la hoja «Leyenda» con el número de quitadas.
  - **`test_marcado_tope_comentarios`:** con `max_comentarios=1` y 2 cambios, sin comentarios y con la línea en la Leyenda.
  - **`test_marcado_conserva_formato_y_listas`:**
    - con `libro_como_excel`, siguen el color de cabecera, la validación normal y la x14;
    - el archivo origen queda idéntico byte a byte.
  - **`test_marcado_rechaza_cabeceras_distintas`:** columnas con un nombre distinto → `ConfiguracionInvalida` que menciona «la versión nueva»; el destino no existe.
  - **`test_marcado_rechaza_csv`:** un origen `.csv` da el mensaje del contrato.
- [ ] **Paso 2:** Las pruebas fallan.
- [ ] **Paso 3:** Implementar y comprobar que `test_escritura_base.py` entero y las pruebas de consolidación siguen en verde.
- [ ] **Paso 4: Medir.**
  - Un `.xlsx` de 100 000 filas × 10 columnas con 5 000 cambios y 1 000 añadidas: medir `escribir_version_marcada` desde un script en el scratchpad.
  - Si tarda **más de 5 s**, la ruta de la tarea 5 la lanza como tarea en segundo plano. Se apunta como decisión en el registro de avance y en `CLAUDE.md` (tarea 11).
- [ ] **Paso 5:** pytest, ruff y mypy en verde, y apuntar en el registro de avance.

### Tarea 5: API de comparación

**Archivos:**
- Crear: `backend/modelos/comparacion.py`
- Crear: `backend/rutas/comparacion.py`
- Crear: `backend/tests/test_api_comparacion.py`
- Modificar: `backend/main.py` (registrar el router)

**Interfaces:** prefijo `/api/sesion/{id_sesion}/comparacion`. La original va a la ranura `a` y la nueva a la `b`.

| Método y ruta | Entrada → salida |
|---|---|
| `GET /columnas` | → `RespuestaColumnasComparacion` |
| `POST ""` (202) | `SolicitudComparacion` → `RespuestaLanzamientoComparacion {id_tarea, estado}` |
| `GET /{id_tarea}/progreso` | → `Progreso` |
| `DELETE /{id_tarea}` (204) | — |
| `GET /{id_tarea}/resumen` | → `ResumenComparacion` |
| `POST /{id_tarea}/vista_previa` | `SolicitudVistaPreviaComparacion` → `RespuestaVistaPrevia` |
| `POST /{id_tarea}/informe` | → `RespuestaSalida` |
| `POST /{id_tarea}/marcado` | → `RespuestaSalida`, o, si la tarea 4 lo decidió, lanzamiento + `GET /marcado/{id}/progreso` + `GET /marcado/{id}/resultado` |

**`RespuestaColumnasComparacion`:**
- `comunes: list[ParColumnas{original, nueva}]`;
- `solo_original`, `solo_nueva`, `chocan`;
- `clave_original: str | None`, `clave_nueva: str | None`.

La clave propuesta sale de `proponer_clave(columnas: Columnas, descripcion_original, descripcion_nueva) -> tuple[str | None, str | None]` en `servicios/comparacion.py`:
- usa `describir_columnas` sobre el Parquet de cada versión;
- elige la común con más distintos, sin vacíos y única en las dos;
- si no hay ninguna así, la de más distintos.

**`SolicitudComparacion`:**
- `columna_clave_original`, `columna_clave_nueva`: `NombreColumna`;
- `opciones_clave: OpcionesClaveEntrada`;
- `columnas_excluidas: list[NombreColumna]`, `max_length=500`.

**`ResumenComparacion`:**
- los campos de `EstadisticasComparacion`, con `cambios_por_columna` como `list[{columna, cantidad}]`;
- `solo_original`, `solo_nueva`;
- `incidencias: list[{tipo, origen, cantidad, detalle}]`;
- `admite_marcado: bool`, verdadero si la nueva es `.xlsx`;
- `columnas_comparadas: int`.

**`SolicitudVistaPreviaComparacion`:**
- `vista: Literal["cambios","anadidas","quitadas"] = "cambios"`;
- `columna: NombreColumna | None = None`, que sólo filtra la vista de cambios;
- `limite: int = Field(50, ge=1, le=200)`;
- `desplazamiento: int = Field(0, ge=0)`.

**Columnas de la vista previa:**
- `cambios`: `CLAVE, COLUMNA, TIPO, ANTES, DESPUES, FILA_ORIGINAL, FILA_NUEVA`;
- `anadidas`: `FILA_NUEVA` + las de la nueva;
- `quitadas`: `FILA_ORIGINAL` + las de la original.

**Informe:** se genera con `escribir_libro_xlsx`. Las hojas «Resumen», «Cambios», «Añadidas», «Quitadas» e «Incidencias» se construyen en `servicios/comparacion.py` con `hojas_del_informe(resultado, original: pl.DataFrame, nueva: pl.DataFrame, nombres: tuple[str, str]) -> list[tuple[str, pl.DataFrame]]`:
- **Resumen:** dos columnas, `DATO` y `VALOR`, en filas legibles: «Filas en la versión original», …, «Cambios en NOMBRE», …;
- **Incidencias:** `VERSION`, `TIPO`, `CLAVE`, `FILA` (fila + 2), a partir de los `detalles`;
- las hojas sin filas no se incluyen, salvo «Resumen».

**Marcado:**
- `escribir_version_marcada` con `sesion.ruta_origen("b", info.extension)`, `info.hoja_activa` e `info.nombres_columnas`;
- la nueva que no sea `.xlsx` → `ConfiguracionInvalida` con el mensaje del contrato.

**Lo de siempre:**
- los dos archivos y su clave se validan como en duplicados (`ColumnaInexistente`; `RecursoNoEncontrado` si falta una versión);
- la clave y las excluidas, contra los nombres de cada versión;
- todo el trabajo de CPU en `asyncio.to_thread`;
- registros sólo con cifras.

- [ ] **Paso 1: Pruebas que fallan** en `tests/test_api_comparacion.py`, con las fixtures del patrón de `test_api_duplicados.py`. Datos: original (CSV) con `FOLIO, NOMBRE, ESTATUS, FECHA`; nueva (`.xlsx` hecho con openpyxl) con un cambio de cada tipo, una añadida, una quitada, una clave repetida, `ESTATUS="=SUMA(A1)"` en un cambio y una columna nueva `OBS`.
  - **`test_columnas_y_clave_propuesta`:** clave `FOLIO`, `solo_nueva == ["OBS"]`.
  - **`test_recorrido_completo`:** lanzar, esperar y resumen con las cifras esperadas, `admite_marcado` verdadero e incidencia de clave repetida.
  - **`test_vista_previa`:** las tres vistas y el filtro por columna.
  - **`test_informe_hojas`:**
    - hojas presentes y en orden;
    - en «Cambios», `DESPUES` escapado (`'=SUMA(A1)`);
    - nombre `*_comparacion.xlsx`;
    - el GET de la descarga sirve el archivo y lo borra.
  - **`test_informe_sin_hojas_vacias`:** dos versiones idénticas → sólo «Resumen».
  - **`test_marcado`:** genera, se descarga y la celda cambiada tiene el fondo.
  - **`test_marcado_rechaza_csv`:** con la nueva en CSV, 400 `CONFIGURACION_INVALIDA`.
  - **`test_errores`:**
    - clave inexistente → `COLUMNA_INEXISTENTE`;
    - excluida inexistente → `COLUMNA_INEXISTENTE`;
    - sin la versión nueva → 404;
    - `opciones_clave` con texto → 422.
  - **`test_resumen_antes_de_terminar`:** 409.
  - **`test_demasiadas_filas`:** `max_filas_excel=1` → `DEMASIADAS_FILAS`.
  - **`test_registros_sin_datos`:** ni `FOLIO`, ni `NOMBRE`, ni los valores.
- [ ] **Paso 2:** Las pruebas fallan con 404.
- [ ] **Paso 3:** Implementar. Repasar la lista de seguridad de `CLAUDE.md`.
- [ ] **Paso 4:** pytest, ruff y mypy en verde, y apuntar en el registro de avance.

### Tarea 6: Configuraciones guardadas (servidor)

**Archivos:**
- Modificar: `backend/modelos/configuracion.py`
- Modificar: `backend/servicios/configuraciones.py`
- Modificar: `backend/tests/test_configuraciones.py`
- Modificar: `backend/tests/test_api_configuracion.py`

**Interfaces:**
- **`Tarea`:** se le añade `"comparar"`.
- **Clase nueva `ConfiguracionComparar`:**
  - `columna_clave_original`, `columna_clave_nueva`: `NombreColumna`;
  - `opciones_clave: OpcionesClaveEntrada`;
  - `columnas_excluidas: list[NombreColumna]`, `max_length=500`.
- **`ArchivoConfiguracion`:** campo `comparar`, incluido en `_solo_su_tarea`.
- **`_NOMBRE_TAREA["comparar"]`:** «Comparar dos versiones».
- **`_campos`:** `("columna_clave_original", None, …, "a")` y `("columna_clave_nueva", None, …, "b")`. Las excluidas **no** se emparejan aquí.
- **`opciones_de`:**
  - `opciones_clave`;
  - `columnas_excluidas`, tal cual; la interfaz las cruza con las comunes por forma canónica.

- [ ] **Paso 1: Pruebas que fallan.**
  - **`test_comparar_valida`:** un archivo válido y otro con 501 excluidas, con el mensaje «admite como mucho 500 elementos».
  - **`test_comparar_en_otra_tarea`:** los mensajes de tarea equivocada.
  - **`test_resolver_comparar`:** las claves se buscan en `a` y `b`, quedan pendientes sin archivos, y las excluidas no aparecen en `columnas`.
  - **`test_resolver_tarea_comparar`** (API).
- [ ] **Paso 2:** Las pruebas fallan.
- [ ] **Paso 3:** Implementar.
- [ ] **Paso 4:** pytest, ruff y mypy en verde, y apuntar en el registro de avance.

### Tarea 7: Interfaz, la base de la tarea

**Archivos:**
- Crear: `frontend/src/tipos/comparacion.ts`, espejo de la tarea 5.
- Crear: `frontend/src/estado/comparar.ts`
- Modificar: `frontend/src/servicios/api.ts` (`apiComparacion`)
- Modificar: `frontend/src/tipos/configuracion.ts`
- Modificar: `frontend/src/App.tsx`
- Modificar: `frontend/src/index.css`
- Modificar: `iniciar.bat`

**Interfaces:**
- **`apiComparacion`:** `columnas`, `lanzar`, `cancelar`, `progreso`, `resumen`, `vistaPrevia`, `generarInforme`, `generarMarcado`. Si la tarea 4 eligió segundo plano, también `progresoMarcado` y `resultadoMarcado`.
- **Estado (`estado/comparar.ts`):**
  - `PASOS`: «Archivos», «Clave y columnas», «Diferencias».
  - **`EstadoComparar`:**
    - `paso: 1|2|3`, `sesion`;
    - `archivos: {a, b}`, con su `InfoArchivo`;
    - `columnas: RespuestaColumnasComparacion | null`;
    - `claveOriginal`, `claveNueva`;
    - `opcionesClave` (las de Consolidar);
    - `excluidas: string[]`, nombres de la original;
    - `idTarea`, `progreso`, `resumen`;
    - `vista`, `filtroColumna`;
    - `descargado` (el informe);
    - `configuracion`, `error`.
  - **Acciones:** como las de duplicados, con `archivo` (por ranura), `columnas`, `clave` (por lado), `opcionClave`, `alternarExcluida`, `excluirTodas` y `incluirTodas`.
  - **Al llegar `columnas`:** se proponen las claves si no hay ninguna elegida ni configuración en uso. Las excluidas que ya no están entre las comunes se descartan.
  - **Invalidación** (punto de revisión 5):
    - `archivo`, `columnas`, `clave`, `opcionClave` y los cambios de excluidas borran el resultado;
    - `archivo` también borra `columnas` y las claves del lado que cambia.
  - **`configuracionCargada`:**
    - toma `opciones_clave` del servidor;
    - guarda las excluidas de la configuración en `excluidasConfiguracion: string[]`;
    - al llegar `columnas`, se aplican cruzándolas por forma canónica, con la misma función que el servidor portada a TS (`formaCanonica` en `servicios/configuracion.ts`: minúsculas, sin acentos, `_` a espacio y espacios colapsados).
- **`App.tsx`:**
  - `Modo` incluye `"comparar"`;
  - subtítulo «Comparar dos versiones»;
  - `ASPECTO.comparar = { color: "bg-violeta", icono: GitCompare }`;
  - `trabajoPendiente`: con resumen y sin `descargado`, «Todavía no ha descargado el informe de diferencias.» y descarga del informe;
  - tarjeta con el texto de la especificación (6.1) y `orden={6}`;
  - rejilla `md:grid-cols-2 lg:grid-cols-3`.
- **`index.css`:**
  - `--color-violeta` y bloques `[data-tarea="comparar"]` en claro y oscuro;
  - valores de partida: claro `#8a3ab9`, activo `#74309c`, suave `#f3e8fa`; oscuro `#c58af0`, `#d7aaf5`, sólido `#8a3ab9`, suave `rgb(197 138 240 / 0.16)`;
  - **comprobar el contraste ≥ 4,5** contra la superficie, el suave y el texto blanco, con el mismo cálculo del scratchpad que en duplicados, y oscurecer si no llega.
- **`iniciar.bat`:** el mensaje nombra las cinco tareas.

- [ ] **Paso 1:** Escribir tipos, API y reductor, con un `AsistenteComparar` provisional.
- [ ] **Paso 2:** `App.tsx`, `index.css` e `iniciar.bat`.
- [ ] **Paso 3:** `npm run verificar` y `npm run build`.
- [ ] **Paso 4:** Apuntar en el registro de avance.

### Tarea 8: Interfaz, pasos 1 y 2

**Archivos:**
- Crear: `frontend/src/comparar/AsistenteComparar.tsx`, `PasoArchivos.tsx`, `PasoClave.tsx`
- Crear o extraer: `frontend/src/componentes/OpcionesClave.tsx`, con las casillas de la clave.
  - Si `consolidacion/PasoColumnas.tsx` ya las tiene en línea, se extraen sin cambiar lo que ve Consolidar.
  - Si no, se escriben con `Interruptor` y los mismos textos.

**Interfaces:**
- **`AsistenteComparar({asegurarSesion, onInicio})`:** con la forma de `AsistenteDuplicados`.
  - Persistencia con la clave `"comparar"`.
  - Configuración guardada con `CAMPOS_COMPARAR = ["columna_clave_original","columna_clave_nueva"]`.
  - Mientras corre la comparación, la barra de pasos no deja salir y el sondeo tolera fallos sueltos (tres seguidos).
  - Pide `GET /columnas` cuando están las dos versiones y cambia alguna, por huella de nombre y hoja.
- **`PasoArchivos`:** dos columnas con «Versión original» (ranura `a`) y «Versión nueva» (ranura `b`), `ZonaCarga` y `ResumenArchivo`, y un diálogo al cambiar un archivo si hay resultado.
- **`PasoClave`:**
  - **Clave de cada versión:** selector, `MarcaColumna`, perfil (con dato, distintos, vacíos) y, si `vacios > 0` o hay repetidos, el aviso de la especificación.
  - **«Opciones de la clave»:** plegadas.
  - **«Columnas que se comparan»:**
    - casillas de `columnas.comunes` (rótulo con el nombre de la nueva; si difiere, «original → nueva»), menos las claves;
    - «Desmarcar todas / Marcar todas»;
    - las líneas «Sólo en la original: …», «Sólo en la nueva: …» y, si hay, «Con el nombre repetido, no se comparan: …».
  - **Botón principal «Comparar»:**
    - desactivado sin las dos claves o sin ninguna columna marcada;
    - barra de progreso y «Cancelar»;
    - al terminar, pasa al paso 3.

- [ ] **Paso 1:** Implementar.
- [ ] **Paso 2:** `npm run verificar` y `npm run build`.
- [ ] **Paso 3:** Apuntar en el registro de avance.

### Tarea 9: Interfaz, paso 3 «Diferencias»

**Archivos:**
- Crear: `frontend/src/comparar/PasoDiferencias.tsx`

**Interfaces:**
- **Encabezado:** `EncabezadoPaso naturaleza="lectura"`, con el texto propio «Sólo lectura: los archivos que subió no se modifican».
  - Se añade a `EncabezadoPaso` una prop opcional `textoLectura?: string`.
  - Sin ella, el texto de siempre.
- **Veredicto:** los textos exactos de la especificación (6.3), sin las partes que valen cero.
  - **Ejemplo con cambios:** «El archivo nuevo cambió 37 celdas en 12 filas, añadió 3 filas y quitó 1».
  - **Sin cambios:** «Las dos versiones son iguales en las K columnas comparadas».
  - **Incidencias:** un `Alerta` aparte por cada una.
- **Cifras:** Emparejadas, Añadidas, Quitadas y Celdas cambiadas, en `Cifra` sueltas.
- **«Qué columnas cambiaron»:**
  - botones pequeños «NOMBRE · 12», de más a menos, y «Todas»;
  - pulsar uno fija `filtroColumna` y pone `vista = "cambios"`.
- **Vista previa:**
  - `ControlSegmentado`: Cambios / Añadidas / Quitadas, con sus cuentas;
  - `TablaVistaPrevia` con la prop nueva `cambios?: boolean`. Con ella:
    - ANTES y DESPUES se muestran como una celda «antes → después»;
    - TIPO va como `Etiqueta` (relleno en éxito, borrado en alerta, modificado en acento).
  - «Ver más» hasta 200.
- **Descargas:**
  - `AccionPrincipal` «Descargar el informe» → `generarInforme` + `api.descargar` + `descargado`;
  - secundario «Descargar la versión nueva marcada», desactivado si `!resumen.admite_marcado`, con la explicación de la especificación;
  - `GuardarConfiguracion`, con nombre «Comparar por {claveOriginal}» y sección `comparar` (claves, opciones y excluidas);
  - pie: «¿Quiere aplicar estos cambios a su base? Use «Consolidar un archivo base».»

- [ ] **Paso 1:** Implementar.
- [ ] **Paso 2:** `npm run verificar` y `npm run build`.
- [ ] **Paso 3:** Apuntar en el registro de avance.

### Tarea 10: Ejemplos

**Archivos:**
- Modificar: `ejemplos/crear_ejemplos.py`, con `crear_versiones(destino) -> tuple[Path, Path]`.
- Modificar: `iniciar.bat`, que comprueba `ejemplos\version_devuelta.xlsx`.

- [ ] **Paso 1:** Generar los dos archivos.
  - **`version_original.xlsx`:**
    - unas 15 filas con `FOLIO`, `NOMBRE`, `AREA`, `ESTATUS` y `FECHA_LIMITE` (fecha);
    - cabecera de color;
    - lista desplegable en `ESTATUS` (`Pendiente`, `En proceso`, `Concluido`).
  - **`version_devuelta.xlsx`**, la misma con:
    - 3 modificados, 1 relleno y 1 borrado;
    - una fila añadida y otra quitada;
    - una fecha escrita como texto `"15/10/2026"` igual a la original, que no debe salir como cambio;
    - un folio repetido;
    - una columna nueva, `OBSERVACIONES`.
  - Comprobar con `comparar_versiones` desde un script del scratchpad que salen las cifras que anuncia `main()`.
- [ ] **Paso 2:** Apuntar en el registro de avance.

### Tarea 11: Documentación, verificación y cierre

**Archivos:**
- Modificar: `README.md`
- Modificar: `CLAUDE.md`

- [ ] **Paso 1: Documentación.**
  - **README:**
    - la quinta tarea en la tabla inicial y en el índice;
    - la sección «Comparar dos versiones»: recorrido, qué cuenta como cambio, el informe, la copia marcada y sus límites;
    - los ejemplos;
    - el rendimiento medido;
    - el «Repetir un trabajo»;
    - la tabla de pruebas.
  - **`CLAUDE.md`:**
    - «cinco trabajos», la estructura y la tabla de trabajos;
    - las decisiones de la especificación (9) y la de la tarea 4;
    - las cifras de referencia;
    - la tabla de pruebas.
- [ ] **Paso 2: Verificación completa.**
  - pytest, ruff, mypy, `npm run verificar` y `npm run build`.
  - Un servidor de prueba en el puerto 81xx, con la ruta absoluta del Python.
  - Copiar los ejemplos a `dist` y probar en el navegador:
    - claro, oscuro y móvil;
    - el recorrido completo, con la clave propuesta;
    - desmarcar una columna;
    - las tres vistas y el filtro por columna;
    - las descargas, por la API, sin descargar en el equipo;
    - el botón de la marcada desactivado con un CSV;
    - cambiar la clave tras tener un resultado, que debe borrarlo;
    - guardar y cargar la configuración;
    - recargar a mitad;
    - las cinco tarjetas en 3 + 2.
  - Después, parar el servidor, reconstruir y dejar `dist` limpio.
- [ ] **Paso 3:** Revisión final con un subagente nuevo, modelo «opus». Corregir lo importante con su prueba; anotar los menores.
- [ ] **Paso 4:** Empaquetar y comprobar el `.zip`.

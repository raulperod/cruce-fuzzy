# Encontrar duplicados — plan de implementación

> **Para agentes:** SUB-HABILIDAD OBLIGATORIA: usar superpowers:subagent-driven-development
> (recomendada) o superpowers:executing-plans para ejecutar este plan tarea a tarea. Los
> pasos usan casillas (`- [ ]`) para seguir el avance.

**Objetivo:** una cuarta tarea que recibe un archivo y devuelve sus filas con posibles
duplicados agrupadas, numeradas y marcadas, también las escritas de forma distinta.

**Arquitectura:** motor propio en `servicios/duplicados.py` que reutiliza la limpieza
y deduplicación del cruce y `rapidfuzz.process.cdist` por bloques, y encadena con
unión-buscar vectorizada. Rutas finas en `rutas/duplicados.py`, lanzadas como
tarea en segundo plano (`servicios/tareas.py`). En la interfaz, un asistente de
cuatro pasos en `frontend/src/duplicados/` con su propia sesión.

**Tecnologías:** FastAPI, pydantic v2, polars, numpy, rapidfuzz, xlsxwriter;
React 18 + TypeScript + Tailwind v4.

**Especificación:** [docs/superpowers/specs/2026-10-09-encontrar-duplicados-design.md](../specs/2026-10-09-encontrar-duplicados-design.md)

**El proyecto no es un repositorio git:** donde un plan normal diría «commit»,
aquí se marca la tarea en el registro de avance (ledger) del scratchpad y se
pasa a la siguiente. Antes de empezar, hacer un respaldo con `empaquetar.ps1`.

## Restricciones globales

- **Idioma:** todo en español (código, comentarios, mensajes, documentación), según `CLAUDE.md`.
- **Mensajes de error:** para personal no técnico; dicen qué pasó y qué hacer.
- **`servicios/`:** no importa nada de FastAPI.
- **`config.py`:** constantes nuevas sólo ahí.
- **Registros:** sólo cifras, nunca nombres de columna ni valores de celda.
- **Rendimiento:** nunca iterar fila a fila en Python sobre los datos; `cdist` con `workers=-1`, `dtype=np.uint8`, por bloques de `ajustes.tamano_bloque`.
- **Lectura del Parquet:** sólo las columnas necesarias, salvo donde el resultado necesita todas (vista previa y descarga).
- **Umbral por defecto: 90.** Grupo grande: **más de 50 filas** (`ajustes.max_filas_grupo_duplicados = 50`).
- **Columnas añadidas:** `GRUPO`, `PARECIDO`, `REVISAR` («sí» o vacío), `FILA_ORIGINAL` (índice + 2); sufijo `_DUP` si chocan.
- **Nombre de la descarga:** `<nombre>_duplicados.xlsx` / `.csv`.
- **Configuraciones:** `version` sigue en **1**; se añade la tarea `"duplicados"`.
- **Al terminar cada tarea del backend:** pytest, ruff y mypy en verde. **En las del frontend:** `npm run verificar` y `npm run build`.
- **Al terminar todo:** dejar `frontend/dist` limpio (sin ejemplos copiados) y parar los servidores de prueba.

## Puntos de revisión

1. **Columna exacta con fechas o números de un Excel tipado:** dos filas con la misma fecha deben compararse como iguales. Prueba en la tarea 1 (`test_exacta_con_fechas`).
2. **Columna a comparar toda vacía, o archivo de una sola fila:** el resultado debe salir con 0 grupos y las filas contadas como «sin dato», sin error. Sólo un archivo de **0 filas** da `ColumnaSinDatos`. Pruebas en la tarea 1.
3. **Cadena larga (umbral bajo):** cientos de valores encadenados deben quedar en **un solo** grupo. La unión-buscar vectorizada converge, y se prueba con 1 000 parejas desordenadas (tarea 1, `test_componentes_cadena_larga`).
4. **Resultado caducado en la interfaz:** cambiar archivo, hoja, columna, exacta, umbral o una opción debe borrar `idTarea` y el resumen, para no descargar un resultado de otros ajustes. Se comprueba en el reductor (tarea 6) y a mano (tarea 10).
5. **«Todas las filas» con más filas de las que admite Excel:** se debe ver el `DemasiadasFilas` de siempre, con su mensaje. Prueba de API en la tarea 4.

---

### Tarea 1: Motor de duplicados

**Archivos:**
- Modificar: `backend/servicios/cruce_fuzzy.py` — renombrar `_LadoPreparado` → `LadoPreparado`, `_preparar_lado` → `preparar_lado` e `_indices_no_vacios` → `indices_no_vacios`, y actualizar sus usos. No cambia el comportamiento.
- Modificar: `backend/config.py` — `max_filas_grupo_duplicados: int = 50`, `umbral_duplicados_por_defecto: int = 90`.
- Crear: `backend/servicios/duplicados.py`
- Crear: `backend/tests/test_duplicados.py`

**Interfaces:**
- Consume: `preparar_lado(serie, opciones) -> LadoPreparado` (`crudos`, `id_norm_por_fila`, `textos`, `unicos_crudos`), `ALGORITMOS`, `CallbackProgreso`, `OpcionesNormalizacion`, `a_texto` y `ajustes`.
- Produce:
  - `ConfiguracionDuplicados` (dataclass congelada):
    - campos: `umbral: int = 90`, `algoritmo: str = "token_sort_ratio"`, `normalizacion: OpcionesNormalizacion`, `tamano_bloque: int = 2_000`, `max_filas_grupo: int = 50`;
    - `validar() -> None` con los mismos mensajes que `ConfiguracionCruce.validar`.
  - `EstadisticasDuplicados` (dataclass):
    - campos: `filas`, `grupos`, `filas_en_grupos`, `filas_sin_dato`, `grupos_revisar`, `grupos_grandes`, `mayor_grupo`, `unicos`, `comparaciones` (int) y `segundos_total` (float);
    - `como_dict() -> dict[str, Any]`, que redondea los float a 3 decimales.
  - `ResultadoDuplicados` (dataclass):
    - `tabla: pl.DataFrame` con `fila` (UInt32), `grupo` (Int64, nulo sin grupo), `parecido` (UInt8, nulo sin grupo) y `revisar` (Boolean);
    - además `estadisticas`, `config`, `columna: str = ""` y `columna_exacta: str | None = None`.
  - `buscar_duplicados(serie: pl.Series, serie_exacta: pl.Series | None, config: ConfiguracionDuplicados | None = None, progreso: CallbackProgreso | None = None) -> ResultadoDuplicados`
  - `componentes(total: int, origen: np.ndarray, destino: np.ndarray) -> np.ndarray`: la etiqueta de componente (el índice mínimo del componente) de cada nodo 0…total−1.
  - `estimar_comparaciones(unicos: int) -> int`, que da `unicos * (unicos - 1) // 2`.

- [ ] **Paso 1: Pruebas que fallan** en `tests/test_duplicados.py`. Función auxiliar: `buscar(valores, exactos=None, **config)`, que construye las `pl.Series` y devuelve el resultado.
  - **`test_exactos_y_escritos_distinto_mismo_grupo`:**
    - entrada: `["José Pérez López", "Ana Ruiz", "JOSE PEREZ LOPEZ", "Jose Peres Lopez"]`;
    - las filas 0, 2 y 3 tienen `grupo == 1`; la fila 1, `grupo` nulo;
    - `parecido` de la fila 0 == 100 (la 2 es idéntica tras limpiar).
  - **`test_numeracion_por_primera_aparicion`:**
    - entrada: `["B", "A", "B", "A"]` escritos como nombres largos distintos (`"Beatriz Soto"`, `"Arturo Vega"`…);
    - el grupo de la fila 0 es 1 y el de la fila 1 es 2;
    - repetir la llamada da una tabla idéntica (`.equals`).
  - **`test_exacta_separa_homonimos`:**
    - nombres `["Juan Lopez", "Juan Lopez", "Juan Lopez"]`, exactos `["1990-01-01", "1985-05-05", " 1990-01-01 "]`;
    - las filas 0 y 2 van juntas y la 1 sin grupo.
  - **`test_exacta_sin_distinguir_mayusculas`:** exactos `["SONORA", "sonora"]` → mismo grupo.
  - **`test_exacta_con_fechas`:**
    - la serie exacta es de tipo `pl.Date`, con dos fechas iguales y una distinta;
    - las filas con la misma fecha van en el mismo grupo.
  - **`test_cadena_marcada_revisar`:**
    - tres valores con A≈B≥90, B≈C≥90 y A≉C<90 con `ratio`, por ejemplo `"abcdefghij"`, `"abcdefghiz"`, `"abcdefgxyz"` (comprobar las puntuaciones en la propia prueba con `fuzz.ratio` y ajustar si hace falta);
    - quedan en un grupo con `revisar` verdadero y `grupos_revisar == 1`.
  - **`test_grupo_que_se_parece_entero_no_se_marca`:** tres variantes casi idénticas → `revisar` falso.
  - **`test_vacios_sin_grupo_y_contados`:**
    - entrada: `["Ana Ruiz", None, "  ", "Ana Ruiz"]` → `filas_sin_dato == 2`, y las filas 1 y 2 sin grupo;
    - con exacta `[None, "x", "x", "x"]` en otra llamada, la fila 0 cuenta como sin dato.
  - **`test_columna_toda_vacia`:** `[None, ""]` → `grupos == 0`, `filas_sin_dato == 2`, sin error.
  - **`test_una_fila`:** `["Ana"]` → `grupos == 0`.
  - **`test_sin_filas_es_error`:** una serie vacía lanza `ColumnaSinDatos`.
  - **`test_nunca_consigo_misma`:** valores todos distintos y lejanos → `grupos == 0`; ninguna fila con `parecido` no nulo.
  - **`test_grupo_grande_marcado`:**
    - 60 filas idénticas, con `max_filas_grupo=50`;
    - un grupo con `revisar` verdadero, `grupos_grandes == 1` y `mayor_grupo == 60`.
  - **`test_umbral_100_solo_identicos_tras_limpiar`:** `["Pérez", "PEREZ", "Peres"]` con umbral 100 → sólo las filas 0 y 1.
  - **`test_cinco_algoritmos`:** se parametriza sobre `ALGORITMOS`; los dos escritos distinto de la primera prueba quedan juntos con umbral 80.
  - **`test_cancelar`:**
    - un `progreso` que lanza `TareaCancelada` en la fase `"comparando"`;
    - la excepción se propaga.
  - **`test_componentes_cadena_larga`:**
    - parejas `(i, i+1)` para i en 0…999, desordenadas con una permutación fija;
    - `componentes(1001, …)` da todo 0.
  - **`test_componentes_sin_parejas`:** `componentes(3, vacío, vacío)` da `[0, 1, 2]`.
  - **`test_estadisticas`:** `filas`, `filas_en_grupos` y `grupos` cuadran en el caso de la primera prueba.

- [ ] **Paso 2:** `.venv\Scripts\python.exe -m pytest tests/test_duplicados.py -q`. Se espera un error de importación (el módulo no existe).

- [ ] **Paso 3:** Renombrar en `cruce_fuzzy.py` y comprobar que `tests/test_cruce_fuzzy.py` sigue en verde.

- [ ] **Paso 4:** Implementar `servicios/duplicados.py`. Algoritmo, con decisiones que la prueba no fija:
  1. **Preparar.** `lado = preparar_lado(serie, config.normalizacion)`; un único vacío es el de texto `""`.
  2. **Exacta.**
     - Se calcula `a_texto(serie_exacta).str.strip_chars().str.to_lowercase()`. Una fecha se convierte con `a_texto`, igual en todas sus filas.
     - Vacía o nula → fila sin dato.
     - Su código por fila sale con `pl.Enum` sobre sus únicos, como en `preparar_lado`.
  3. **Unidad** = par (código exacto, id normalizado), o sólo el id normalizado sin exacta.
     - `clave = exacto * len(lado.textos) + id_norm`, en int64;
     - `unidades, unidad_por_fila = np.unique(clave_de_filas_validas, return_inverse=True)`;
     - las filas sin dato quedan con unidad −1.
  4. **Conjuntos.** Unidades ordenadas por código exacto. `np.unique(..., return_index=True, return_counts=True)` da los límites; se saltan los conjuntos de tamaño 1.
  5. **Comparar cada conjunto** de textos `t` (lista):
     - para `inicio` en pasos de `tamano_bloque` se llama a `process.cdist(t[inicio:fin], t[inicio:], scorer=ALGORITMOS[...], score_cutoff=umbral, workers=-1, dtype=np.uint8)`;
     - se descarta la parte con columna ≤ fila con `np.triu(matriz, k=1)`, ajustado al desplazamiento `inicio`;
     - de `np.nonzero(matriz)` salen las parejas (índices globales de unidad) y su puntuación;
     - se informa `progreso("comparando", hechas, total)` tras cada bloque, con `total` = unidades en conjuntos de 2 o más;
     - `comparaciones` = suma de `n·(n−1)/2` por conjunto.
  6. **`componentes`**, vectorizada y sin bucle por pareja:
     - `etiqueta = np.arange(total)`;
     - repetir: `m = np.minimum(etiqueta[origen], etiqueta[destino])`, `np.minimum.at(etiqueta, origen, m)`, `np.minimum.at(etiqueta, destino, m)`, `etiqueta = etiqueta[etiqueta]` (salto de punteros), hasta que no cambie.
  7. **Grupos.**
     - Es grupo una componente con 2 o más filas: varias unidades, o una unidad con varias filas.
     - `parecido` por unidad: 100 si la unidad tiene 2 o más filas; si no, el máximo de sus parejas, con `np.maximum.at`.
     - Número de grupo: se ordenan las componentes por su primera fila (`np.minimum.at` sobre el índice de fila) y se numeran 1…
  8. **Revisar.**
     - Grupos de más de `max_filas_grupo` filas: `revisar = True`, sin comparar.
     - Grupos de 3 o más unidades y hasta ese tope: `cdist` de sus textos contra sí mismos sin `score_cutoff`; `revisar` si el mínimo fuera de la diagonal es menor que el umbral.
     - Es un bucle sobre **grupos**, no sobre filas: está permitido.
  9. **Volver a filas** con indexado de numpy y construir `tabla`.
  - Se registra en el log: filas, únicos, grupos y milisegundos.

- [ ] **Paso 5:** `pytest tests/test_duplicados.py tests/test_cruce_fuzzy.py -q` → todo PASA. Después, pytest completo, `ruff check .`, `ruff format .` y `mypy .` en verde.

- [ ] **Paso 6:** Marcar la tarea 1 en el registro de avance.

### Tarea 2: Medición de rendimiento

**Archivos:**
- Modificar: `backend/tests/benchmark.py`

**Interfaces:** consume `buscar_duplicados` y `ConfiguracionDuplicados(umbral=90)`. Los datos salen de `generar_datos` (se usa una de las dos series).

- [ ] **Paso 1:** Añadir la opción `--duplicados`, que mide 10 000, 50 000 y 100 000 únicos, sin exacta y con una exacta de 5 000 valores al azar (semilla fija). Imprime únicos, comparaciones, segundos y millones de comparaciones por segundo, en el mismo formato de `_fila`.
- [ ] **Paso 2:** Ejecutar `.venv\Scripts\python.exe tests\benchmark.py --duplicados` y guardar las cifras en el registro de avance.
  - Se espera, sin exacta, del orden de 150 millones de comparaciones por segundo.
  - Si va más de un 20 % por debajo, o el caso con exacta tarda más que el caso sin ella, **parar y revisarlo** antes de seguir: bloques demasiado pequeños o el bucle de conjuntos.
  - Remedio previsto para el bucle de conjuntos: juntar los conjuntos de tamaño menor que 64 en un mismo `cdist` y filtrar las parejas cuyo código exacto no coincide.
- [ ] **Paso 3:** Volver a ejecutar el benchmark del cruce (sin opción) para comprobar que el renombrado no lo ha empeorado.
- [ ] **Paso 4:** Marcar en el registro de avance.

### Tarea 3: Salida del resultado (servicio)

**Archivos:**
- Modificar: `backend/servicios/duplicados.py`
- Modificar: `backend/servicios/generacion_salida.py`
- Modificar: `backend/tests/test_duplicados.py`, `backend/tests/test_generacion_salida.py`

**Interfaces:**
- Produce:
  - `filas_ordenadas(tabla: pl.DataFrame, *, solo_duplicados: bool, solo_revisar: bool = False) -> pl.DataFrame`: ordena por `grupo` (nulos al final) y después por `fila`.
  - `construir_salida(originales: pl.DataFrame, filas: pl.DataFrame) -> pl.DataFrame`:
    - `originales` ya viene en el orden y con la altura de `filas`;
    - delante pone `GRUPO`, `PARECIDO`, `REVISAR` («sí» o nulo) y `FILA_ORIGINAL` (`fila + 2`);
    - si un nombre ya existe en `originales`, la columna añadida lleva el sufijo `_DUP`.
  - `escribir_xlsx(..., columna_grupo: str | None = None)` y `escribir(..., columna_grupo: str | None = None)`:
    - si se indica, las filas de **un grupo sí y otro no** (por cambio de valor, no por paridad del número) llevan el fondo `#F2F2F2`;
    - las filas sin grupo van sin fondo;
    - el CSV lo ignora.

- [ ] **Paso 1: Pruebas que fallan.**
  - **`test_filas_ordenadas`:** grupos 2, 1 y nulos → orden 1, 1, 2, nulos; con `solo_duplicados` no salen los nulos; con `solo_revisar`, sólo los marcados.
  - **`test_construir_salida_columnas_y_fila_original`:** las columnas empiezan por `["GRUPO", "PARECIDO", "REVISAR", "FILA_ORIGINAL"]`; la fila con índice 0 da `FILA_ORIGINAL == 2`; `REVISAR` vale `"sí"` o nulo.
  - **`test_construir_salida_colision`:** con una columna original `GRUPO`, la añadida es `GRUPO_DUP` y la original no cambia.
  - **`test_xlsx_sombrea_grupos_alternos`** (en `test_generacion_salida.py`):
    - se escribe con `columna_grupo="GRUPO"` un marco con grupos 1, 1, 3, 3 y una fila nula;
    - con openpyxl: las filas del primer grupo tienen fondo `F2F2F2`, las del segundo no y la nula no.
  - **`test_xlsx_sin_columna_grupo_no_sombrea`:** el comportamiento anterior no cambia.
- [ ] **Paso 2:** Ejecutar esas pruebas → FALLAN.
- [ ] **Paso 3:** Implementar.
  - En `escribir_xlsx` se crea un formato con `bg_color` y se pasa a `write_row` en las filas que tocan (sigue en `constant_memory`).
  - La alternancia se calcula con polars antes del bucle de escritura: `(pl.col(c) != pl.col(c).shift()).cum_sum() % 2`.
- [ ] **Paso 4:** Pruebas → PASAN; pytest, ruff y mypy en verde.
- [ ] **Paso 5:** Marcar en el registro de avance.

### Tarea 4: API de duplicados

**Archivos:**
- Crear: `backend/modelos/duplicados.py`, `backend/rutas/duplicados.py`, `backend/tests/test_api_duplicados.py`
- Modificar: `backend/main.py`: registrar `duplicados.router` junto a los demás.

**Interfaces:**
- Consume: lo de las tareas 1 y 3; `SesionActual`; `registro_tareas`; `Progreso` y `RespuestaSalida`; `Descarga`, `sesion.ruta_descarga` y el `GET /descargas/{id}` que ya existe.
- Produce (prefijo `/api/sesion/{id_sesion}/duplicados`):

  | Método y ruta | Entrada → salida |
  |---|---|
  | `POST ""` (202) | `SolicitudDuplicados` → `RespuestaLanzamientoDuplicados {id_tarea, estado, unicos, segundos_estimados, aviso}` |
  | `DELETE /{id_tarea}` (204) | — |
  | `GET /{id_tarea}/progreso` | → `Progreso` (el del cruce) |
  | `GET /{id_tarea}/resumen` | → `ResumenDuplicados` (los campos de `EstadisticasDuplicados`, más `umbral` y `columna_exacta: bool`) |
  | `POST /{id_tarea}/vista_previa` | `SolicitudVistaPreviaDuplicados {filtro: Literal["todos", "revisar"] = "todos", limite: 1–200 = 50, desplazamiento ≥ 0}` → `RespuestaVistaPrevia` (la de `modelos/salida.py`, sin `detalles`) |
  | `POST /{id_tarea}/salida` | `SolicitudSalidaDuplicados {formato: Literal["xlsx", "csv"] = "xlsx", filas: Literal["duplicados", "todas"] = "duplicados"}` → `RespuestaSalida` |

  - `SolicitudDuplicados`:
    - `columna: NombreColumna`;
    - `columna_exacta: NombreColumna | None = None`;
    - `umbral: StrictInt` (0–100, 90);
    - `algoritmo: Algoritmo = "token_sort_ratio"`;
    - `normalizacion: OpcionesNormalizacionEntrada`;
    - un `model_validator` rechaza `columna_exacta == columna` con el mensaje «La columna exacta debe ser distinta de la columna a comparar.».
- **Ajuste respecto a la especificación**, que hablaba de un `POST …/descarga` que genera y sirve: se sigue el patrón del cruce. `POST …/salida` genera el archivo y devuelve el identificador, y se descarga con el `GET /descargas/{id}` de siempre, que lo borra al servirlo.
- **El archivo se sube a la ranura `a`** con el endpoint que ya existe.
- **Lectura de las filas:**
  - para el lanzamiento se leen sólo las dos columnas;
  - para la vista previa y la salida, todas: `pl.scan_parquet(...).with_row_index("__fila")`, filtrando las filas pedidas y reordenando según `filas_ordenadas`;
  - todo el trabajo de CPU va en `asyncio.to_thread`.
- **Aviso de lentitud:** si `unicos > ajustes.umbral_aviso_lentitud`, con `estimar_comparaciones(unicos) / COMPARACIONES_POR_SEGUNDO`.
- **Nombre de la descarga:** `f"{stem[:60] or 'archivo'}_duplicados.{formato}"`, a partir de `nombre_mostrado`.
- **Registros:** filas, únicos, grupos y segundos; nada más.

- [ ] **Paso 1: Pruebas que fallan** en `tests/test_api_duplicados.py`. Fixtures copiadas del patrón de `test_api.py`: `cliente`, `crear_sesion`, `subir` y una función `esperar(cliente, sesion, tarea)`. Datos: un CSV con `NOMBRE, FECHA, NOTA`, con tres variantes de «José Pérez» (dos con la misma fecha), un «Ana Ruiz» y `NOTA="=SUMA(A1)"` en una fila.
  - **`test_recorrido_completo`:**
    - lanzar → 202; el progreso llega a `completado`;
    - en el resumen: `grupos == 1` con exacta FECHA; sin exacta, las tres de José en un grupo;
    - la vista previa con `filtro="todos"` empieza por las columnas añadidas, y `total` coincide.
  - **`test_vista_previa_por_revisar`:** con una cadena dudosa sólo salen sus filas.
  - **`test_descarga_xlsx_y_csv`:**
    - `filas="duplicados"` y `"todas"` → cuentas de filas correctas;
    - el `GET /descargas/{id}` sirve el archivo y una segunda petición da 404;
    - el nombre termina en `_duplicados.xlsx`;
    - la celda de `NOTA` empieza por `'=` (escape de fórmulas).
  - **`test_errores`**, todos con el envoltorio de error (código y mensaje en español):
    - columna inexistente → 400 `COLUMNA_INEXISTENTE`;
    - exacta igual a la comparada → 422 o el envoltorio de validación del proyecto;
    - umbral 101 o `"90"` → error de validación;
    - sin archivo subido → el error de «archivo no cargado» que ya existe;
    - sesión con `..` → 4xx.
  - **`test_resumen_antes_de_terminar`:** `TareaNoTerminada` (se reutiliza el patrón de `test_api.py` que fuerza `ESTADO_EJECUTANDO`).
  - **`test_cancelar`:** `DELETE` → 204.
  - **`test_demasiadas_filas_excel`:** con `ajustes.max_filas_excel` parcheado a 2, `filas="todas"` en xlsx → `DEMASIADAS_FILAS`.
  - **`test_registros_sin_datos`:** con `caplog`, ningún registro contiene `"NOMBRE"`, `"José"` ni `"FECHA"`.
- [ ] **Paso 2:** Ejecutar → FALLAN (404).
- [ ] **Paso 3:** Implementar `modelos/duplicados.py` y `rutas/duplicados.py`, y registrar el router.
- [ ] **Paso 4:** Pruebas → PASAN; pytest, ruff y mypy completos en verde. Repasar la lista de seguridad de `CLAUDE.md`.
- [ ] **Paso 5:** Marcar en el registro de avance.

### Tarea 5: Configuraciones guardadas (servidor)

**Archivos:**
- Modificar: `backend/modelos/configuracion.py`, `backend/servicios/configuraciones.py`
- Modificar: `backend/tests/test_configuraciones.py`, `backend/tests/test_api_configuracion.py`

**Interfaces:**
- **Tipo `Tarea`:** pasa a `Literal["cruce", "consolidar", "separar", "duplicados"]`.
- **Clase nueva `ConfiguracionDuplicados(BaseModel)`:**
  - `columna: NombreColumna`;
  - `columna_exacta: NombreColumna | None = None`;
  - `umbral: int = Field(ge=0, le=100)`;
  - `algoritmo: Algoritmo`;
  - `normalizacion` como en el cruce.
- **`ArchivoConfiguracion`:**
  - nuevo campo `duplicados: ConfiguracionDuplicados | None = None`;
  - `_solo_su_tarea` incluye `"duplicados"`.
- **`_NOMBRE_TAREA["duplicados"]`:** `"Encontrar duplicados"`.
- **`_campos`:** `("columna", None, columna, "a")`, y, si hay exacta, `("columna_exacta", None, columna_exacta, "a")`.
- **`opciones_de`:** `umbral`, `algoritmo` y `normalizacion`.

- [ ] **Paso 1: Pruebas que fallan.**
  - **`test_duplicados_valida`:**
    - un archivo completo pasa;
    - sin `columna_exacta` también pasa;
    - con umbral 101 → «duplicados.umbral: debe ser como mucho 100».
  - **`test_duplicados_en_otra_tarea`:**
    - un archivo de duplicados cargado en `cruce` → «Este archivo es una configuración de Encontrar duplicados, no de Cruzar.»;
    - uno de cruce cargado en `duplicados` → «… de Cruzar, no de Encontrar duplicados.».
  - **`test_duplicados_con_dos_secciones`:** se rechaza.
  - **`test_resolver_duplicados`:**
    - sin archivo en la ranura `a`, los campos quedan `pendiente`;
    - con columnas `["NOMBRE COMPLETO", "FECHA NAC"]` y una configuración `columna="Nombre completo"`, `columna_exacta="FECHA_NAC"` → las dos `encontrada`;
    - `opciones` lleva `umbral`.
  - En la API: **`test_resolver_tarea_duplicados`**, de extremo a extremo con un archivo en la ranura `a`.
- [ ] **Paso 2:** Ejecutar → FALLAN.
- [ ] **Paso 3:** Implementar.
- [ ] **Paso 4:** pytest, ruff y mypy en verde.
- [ ] **Paso 5:** Marcar en el registro de avance.

### Tarea 6: Interfaz — base de la tarea (tipos, API, estado, inicio)

**Archivos:**
- Crear: `frontend/src/tipos/duplicados.ts`, `frontend/src/estado/duplicados.ts`
- Modificar: `frontend/src/servicios/api.ts`, `frontend/src/tipos/configuracion.ts`, `frontend/src/App.tsx`, `frontend/src/index.css`, `iniciar.bat` (líneas 129–131)

**Interfaces:**
- **Tipos:** `tipos/duplicados.ts`, espejo de los modelos de la tarea 4: `SolicitudDuplicados`, `RespuestaLanzamientoDuplicados`, `ResumenDuplicados`, `FiltroDuplicados = "todos" | "revisar"` y `FilasSalida = "duplicados" | "todas"`.
- **`apiDuplicados`** en `servicios/api.ts`: `lanzar`, `cancelar`, `progreso`, `resumen`, `vistaPrevia(sesion, tarea, {filtro, limite, desplazamiento})` y `generarSalida(sesion, tarea, {formato, filas})`. Para descargar se usa `api.descargar`.
- **`tipos/configuracion.ts`:** `Tarea` incluye `"duplicados"`; `ConfiguracionDuplicados`; y `duplicados?` en `ArchivoConfiguracion`.
- **Estado (`estado/duplicados.ts`):**
  - `PASOS`: «Cargar archivo», «Columnas», «Similitud», «Resultado».
  - `EstadoDuplicados`:
    - `paso`, `sesion` y `archivo: InfoArchivo | null`;
    - `columna: string | null` y `columnaExacta: string | null`;
    - `perfil: PerfilColumna | null` y `perfilExacta: PerfilColumna | null`;
    - `umbral` (90), `algoritmo` y `normalizacion` (los valores por defecto del cruce);
    - `idTarea`, `progreso`, `aviso` y `resumen: ResumenDuplicados | null`;
    - `filtro: FiltroDuplicados` y `descargado: boolean`;
    - `configuracion: ConfiguracionEnUso | null` y `error`.
  - Las acciones siguen el patrón de `estado/asistente.ts`.
  - **Invalidación** (punto de revisión 4): `archivo`, `columna`, `columnaExacta`, `umbral`, `algoritmo` y `normalizacion` ponen `idTarea`, `progreso` y `resumen` a `null` y `descargado` a `false`.
  - `configuracionCargada` toma las opciones del servidor, como en el cruce.
- **`App.tsx`:**
  - `Modo` incluye `"duplicados"`;
  - `SUBTITULOS.duplicados = "Encontrar duplicados"`;
  - `ASPECTO.duplicados = { color: "bg-verdeazulado", icono: CopyCheck }` (lucide);
  - `trabajoPendiente("duplicados")`: con resumen y `!descargado`, «Todavía no ha descargado el resultado de los duplicados.», con la descarga del xlsx de sólo duplicados;
  - una cuarta tarjeta `Opcion`, con el texto de la especificación (6.1) y `orden={5}`;
  - la rejilla pasa a `md:grid-cols-2` (sin `lg:grid-cols-3`);
  - el texto de introducción menciona la cuarta tarea.
- **`index.css`:**
  - `--color-verdeazulado` en `@theme`;
  - bloques `[data-tarea="duplicados"]` claro y oscuro, como los de separar.
  - Valores de partida: claro `#0e7c86`, activo `#0b6870`, suave `#e0f4f5`; oscuro `#40c8d4`, `#6fd8e1`, sólido `#0e7c86`, suave `rgb(64 200 212 / 0.16)`.
  - **Comprobar contraste ≥ 4,5:1** del acento sobre `--color-superficie` y del texto blanco sobre el sólido, con un cálculo en el scratchpad; si no llega, oscurecer.
- **`iniciar.bat`:** el mensaje nombra las cuatro tareas.

- [ ] **Paso 1:** Escribir tipos, API y reductor. Un `AsistenteDuplicados` provisional que sólo pinta el paso 1 vacío, para poder montar la tarea en `App`.
- [ ] **Paso 2:** `App.tsx`, `index.css` e `iniciar.bat`.
- [ ] **Paso 3:** `npm run verificar` y `npm run build` sin errores.
- [ ] **Paso 4:** Marcar en el registro de avance.

### Tarea 7: Interfaz — pasos 1 a 3

**Archivos:**
- Crear: `frontend/src/duplicados/AsistenteDuplicados.tsx`, `PasoArchivo.tsx`, `PasoColumnas.tsx`, `PasoSimilitud.tsx`
- Modificar: `frontend/src/pasos/Paso3Similitud.tsx`: extraer a `frontend/src/componentes/OpcionesSimilitud.tsx` la tarjeta del umbral, «Opciones avanzadas» (fórmula y limpieza) y `OpcionTarjeta`, sin cambiar lo que ve el cruce. El cruce conserva «Repetición de coincidencias» como hijo propio.

**Interfaces:**
- `OpcionesSimilitud` (props):
  - `umbral`, `algoritmo` y `normalizacion`, con `onUmbral`, `onAlgoritmo` y `onNormalizacion(clave, valor)`;
  - `textoUmbral: ReactNode` (la ayuda bajo el deslizador);
  - `descripcionUmbral: string`, `descripcionLimpieza: string` y `extra?: ReactNode` (dentro de las avanzadas).
- `AsistenteDuplicados({ asegurarSesion, onInicio })`, con la misma forma que `AsistenteCruce`:
  - se persiste con `guardar("duplicados", …)`;
  - `IndicadorPasos` y `EncabezadoPaso`.
- Los pasos:
  - **`PasoArchivo`:**
    - `ZonaCarga` y la elección de hoja, reutilizando `ResumenArchivo` de `Paso1Carga`, que se exporta;
    - sube a la ranura `"a"`;
    - debajo, `CargarConfiguracion`.
  - **`PasoColumnas`:**
    - un selector «Columna a comparar» con sus ejemplos y cifras, reutilizando `PanelColumna`/`Cifra` de `Paso2Columnas` si se pueden exportar sin cambiarlos; si no, una versión mínima;
    - el selector «Además, que coincida exacta (opcional)», con la opción «Ninguna» y la línea «Así no se juntan dos personas distintas con el mismo nombre»;
    - sin exacta, una `pie` suave: «Si tiene una columna como la fecha de nacimiento, úsela para no juntar homónimos.»;
    - `MarcaColumna` en los dos selectores.
  - **`PasoSimilitud`:**
    - `OpcionesSimilitud` con la ayuda «Más alto: sólo los casi idénticos. Más bajo: encuentra más, pero con más falsos duplicados.»;
    - el botón principal «Buscar duplicados», sondeo del progreso cada 500 ms como en el cruce, `BarraProgreso` y «Cancelar»;
    - al terminar, pasa al paso 4.

- [ ] **Paso 1:** Extraer `OpcionesSimilitud` y comprobar en el navegador que el paso 3 del cruce se ve igual (captura antes y después).
- [ ] **Paso 2:** Escribir el asistente y los tres pasos.
- [ ] **Paso 3:** `npm run verificar` y `npm run build`.
- [ ] **Paso 4:** Marcar en el registro de avance.

### Tarea 8: Interfaz — paso 4 (resultado)

**Archivos:**
- Crear: `frontend/src/duplicados/PasoResultado.tsx`
- Modificar: `frontend/src/componentes/TablaVistaPrevia.tsx`

**Interfaces:**
- **`TablaVistaPrevia`:** nueva prop opcional `columnaGrupo?: string`.
  - Sombrea las filas grupo sí, grupo no (por cambio de valor), con `bg-relleno`.
  - Pone delante `GRUPO`, `PARECIDO` y `REVISAR`, con las cabeceras «Grupo», «Parecido» y «Revisar».
  - `REVISAR = "sí"` se muestra con `Etiqueta tono="alerta"`.
  - Sin la prop, el cruce no cambia.
- **`PasoResultado`:**
  - `EncabezadoPaso naturaleza="lectura"`, con «Sólo lectura: el archivo que subió no se modifica».
  - El veredicto, con los textos exactos de la especificación 6.3:
    - «Ver los grupos por revisar» pone `filtro = "revisar"`;
    - «Ajustar el umbral» vuelve al paso 3.
  - El aviso de grupo grande: «Un grupo tiene {mayor_grupo} filas: puede que el umbral sea demasiado bajo o que la columna tenga un valor genérico».
  - Las cifras: Filas, Grupos, Filas en grupos y Filas sin dato. Van en `Cifra` sueltas, sin signos ni totales que sugieran que suman.
  - La vista previa: 50 filas, `ControlSegmentado` «Todos los grupos» / «Por revisar», y «Ver más» con el desplazamiento.
  - La tarjeta de descarga:
    - `ControlSegmentado` Excel / CSV, y «Sólo las filas con duplicados» / «Todas las filas»;
    - `AccionPrincipal` «Descargar», que llama a `generarSalida` y luego a `api.descargar`, y marca `descargado`;
    - `GuardarConfiguracion`.

- [ ] **Paso 1:** Implementar.
- [ ] **Paso 2:** `npm run verificar` y `npm run build`.
- [ ] **Paso 3:** Marcar en el registro de avance.

### Tarea 9: Interfaz — configuraciones en la tarea

**Archivos:**
- Modificar: `frontend/src/duplicados/AsistenteDuplicados.tsx`, `PasoColumnas.tsx`, `PasoResultado.tsx` y `frontend/src/servicios/configuracion.ts` (el nombre de la tarea en los mensajes, si los tiene).

**Interfaces:**
- Consume `apiConfiguracion.resolver(sesion, "duplicados", datos)`, `fusionarResolucion`, `porConfirmar`, `propuesta`, `FranjaConfiguracion`, `MarcaColumna` y `GuardarConfiguracion`.
- **Campos que se confirman:** `["columna", "columna_exacta"]`.
- **Cuándo se resuelve:** al cargar la configuración y cada vez que llega un archivo, como en `AsistenteCruce`.
- **Lo que se aplica:**
  - una columna `encontrada` se aplica sola;
  - una `sugerida` se aplica y espera confirmación;
  - el paso 2 no deja avanzar mientras quede alguna por confirmar.
- **«Dejar de usarla»** quita la franja sin borrar lo elegido.
- **Al guardar:**
  - el nombre propuesto es «Duplicados por {columna}», o «Duplicados por {columna} y {columnaExacta}»;
  - el archivo lleva `tarea: "duplicados"` y su sección.

- [ ] **Paso 1:** Implementar.
- [ ] **Paso 2:** `npm run verificar` y `npm run build`.
- [ ] **Paso 3:** Marcar en el registro de avance.

### Tarea 10: Ejemplo, documentación y verificación final

**Archivos:**
- Modificar: `ejemplos/crear_ejemplos.py` (`crear_padron_con_duplicados(destino) -> Path`, llamada desde `main`)
- Modificar: `iniciar.bat` (paso 5: comprobar `ejemplos\padron_con_duplicados.xlsx`)
- Modificar: `README.md`, `CLAUDE.md`

- [ ] **Paso 1:** Ejemplo `padron_con_duplicados.xlsx`, unas 25 filas con `NOMBRE`, `FECHA_NACIMIENTO` y `MUNICIPIO`:
  - tres escrituras de una misma persona con la misma fecha;
  - dos homónimos con distinta fecha;
  - una cadena dudosa;
  - un vacío;
  - el resto, únicos.
  - Generarlo y comprobar el resultado esperado con `buscar_duplicados` en un script del scratchpad.
- [ ] **Paso 2: Documentación.**
  - **README:**
    - la cuarta tarea, en la sección de uso;
    - las cifras medidas en la tarea 2, en «Rendimiento»;
    - la tabla de pruebas.
  - **`CLAUDE.md`:**
    - la estructura (`duplicados/`) y la tabla de trabajos (`duplicados.py`, `rutas/duplicados.py`);
    - las decisiones: umbral 90, cadenas juntas y marcadas, sólo datos sin la copia con formato, ranura `a` en una sesión propia, unión-buscar vectorizada;
    - las cifras de referencia;
    - la tabla de pruebas y su total, con la misma tabla en los dos sitios;
    - «tres trabajos» pasa a «cuatro».
- [ ] **Paso 3: Verificación completa.**
  - pytest, ruff y mypy, `npm run verificar` y `npm run build`.
  - Un servidor de prueba en un puerto 81xx, con la ruta absoluta del Python del entorno.
  - Copiar el ejemplo a `frontend/dist` y hacer el recorrido completo en el navegador integrado:
    - claro, oscuro y móvil (375 px);
    - lanzar, cancelar y relanzar;
    - el filtro «Por revisar»;
    - las descargas xlsx y csv;
    - cambiar el umbral tras el resultado: el resultado debe desaparecer (punto de revisión 4);
    - guardar la configuración, «Terminar y borrar», empezar otra vez y cargarla;
    - recargar la página a mitad.
  - Después: parar el servidor, `npm run build` para dejar `dist` limpio y comprobar que no quedan ejemplos en `dist`.
- [ ] **Paso 4:** Revisión final de todo el trabajo con un subagente nuevo, modelo «opus». Corregir lo que encuentre, con su prueba.
- [ ] **Paso 5:** Empaquetar (`empaquetar.ps1`) y comprobar que el `.zip` no contiene carpetas generadas.

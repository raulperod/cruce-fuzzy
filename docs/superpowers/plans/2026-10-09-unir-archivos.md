# Unir varios archivos — plan de implementación

> **Para agentes:** SUB-HABILIDAD OBLIGATORIA: usar superpowers:subagent-driven-development
> (recomendada) o superpowers:executing-plans para ejecutar este plan tarea a tarea. Los
> pasos usan casillas (`- [ ]`) para seguir el avance.

**Objetivo:** una sexta tarea que apila de 2 a 50 archivos con casi las mismas
columnas, emparejadas por el nombre, y los entrega en uno de dos formatos:
- sólo los datos;
- una copia con el formato del primero.

**Arquitectura:**
- **Plan y unión:** `servicios/union.py` hace el plan de columnas (por
  `forma_canonica`, con las reglas de tipo) y la unión con polars.
- **Copia con formato:** una función nueva en `escritura_base.py` escribe en
  una copia del primer libro, que conserva su formato y alarga sus rangos.
- **Rutas:** finas, en `rutas/union.py`, con su propio estado en la sesión.
- **Interfaz:** un asistente de tres pasos en `frontend/src/unir/`.

**Tecnologías:** FastAPI, pydantic v2, polars, xlsxwriter, openpyxl, React 18 +
TypeScript + Tailwind v4.

**Especificación:** [docs/superpowers/specs/2026-10-09-unir-archivos-design.md](../specs/2026-10-09-unir-archivos-design.md)

**El proyecto no es un repositorio git.** Antes de empezar, se hace un
respaldo con `empaquetar.ps1`; el avance se apunta en el registro del
scratchpad.

## Restricciones globales

- **Idioma:** todo en español.
- **Mensajes:** para personal no técnico.
- **Capas:** `servicios/` no importa FastAPI.
- **Constantes:** sólo en `config.py`.
- **Registros:** sólo cifras.
- **Rendimiento:** nada de bucles por fila sobre los datos; los de openpyxl
  son inevitables y se avisa del progreso.
- **Los archivos subidos no se modifican nunca.** La copia con formato se
  escribe en un archivo nuevo, tras `verificar_correspondencia`.
- **Tope de archivos:** `ajustes.max_aportaciones` (50); como mínimo, 2 para
  unir.
- **Columna de origen:** se llama `ARCHIVO`, o `ARCHIVO_DUP` si ya existe; se
  añade por defecto.
- **Nombres de las descargas:**
  - `<primero>_unido.xlsx` o `.csv`;
  - `<primero>_unido_formato.xlsx`.
- **Errores aprendidos en Comparar, que se aplican aquí:**
  - `RESULTADO_CADUCADO` (409) si los archivos cambiaron;
  - `isinstance` del resultado de cada tarea;
  - no ofrecer una descarga ya borrada;
  - un sondeo que tolera fallos sueltos y se detiene ante error o 404.
- **Al terminar cada tarea:** pytest, ruff y mypy en el backend; `npm run
  verificar` y `npm run build` en la interfaz.

## Puntos de revisión

1. **Una columna vacía en un archivo** (el lector la tipa como `Null` o
   texto):
   - lo esperado: no convierte a texto la columna de fechas o números de los
     demás;
   - prueba: tarea 1, `test_columna_vacia_no_fuerza_texto`.
2. **La misma columna en otro orden en cada archivo:**
   - lo esperado: los valores caen en su columna, no por posición;
   - prueba: tarea 1, `test_orden_distinto_por_nombre`, y la tarea 3 con
     formato.
3. **Rangos de listas desplegables más largos que los datos** (`C2:C100`
   con 3 filas):
   - lo esperado: si las filas nuevas pasan de la 100, se alargan; si no,
     quedan igual;
   - prueba: tarea 3, `test_union_formato_alarga_listas`.
4. **Un CSV como primer archivo:**
   - lo esperado: la versión con formato se rechaza con su mensaje, y la de
     datos funciona;
   - prueba: tarea 4.
5. **Cambiar el orden después de unir:**
   - lo esperado: el resultado anterior se quita en la interfaz y el
     servidor responde 409;
   - pruebas: tarea 4, y a mano en la tarea 9.

---

### Tarea 1: Motor de unión

**Archivos:**
- Crear: `backend/servicios/union.py`
- Crear: `backend/tests/test_union.py`

**Interfaces:**
- **Usa:**
  - `configuraciones.forma_canonica`;
  - `normalizacion.texto_para_mostrar`;
  - `CallbackProgreso` de `cruce_fuzzy`.
- **Produce:**
  - **`ColumnaUnion`** (dataclass):
    - `nombre: str`;
    - `origenes: dict[int, str]`;
    - `tipo: pl.DataType`;
    - `convertida_a_texto: bool = False`;
    - `motivo: str | None = None`.
  - **`PlanUnion`** (dataclass):
    - `columnas: list[ColumnaUnion]`;
    - `faltan: dict[str, list[int]]`;
    - `chocan: list[tuple[int, list[str]]]`.
  - **`planificar(archivos: list[tuple[str, list[str], dict[str, pl.DataType]]]) -> PlanUnion`**, con las tuplas (nombre mostrado, columnas, tipos).
  - **`ResultadoUnion`** (dataclass):
    - `datos: pl.DataFrame`;
    - `nombres: list[str]`;
    - `filas_por_archivo: list[int]`;
    - `plan: PlanUnion`;
    - `nombre_origen: str | None`;
    - `segundos: float`;
    - `huella: tuple[Any, ...] = ()`.
  - **`unir(datos: list[pl.DataFrame], nombres: list[str], plan: PlanUnion, con_origen: bool = True, progreso: CallbackProgreso | None = None) -> ResultadoUnion`**.
- **Reglas de tipo** (especificación 3.1):
  - todos iguales → ese tipo;
  - sólo enteros y decimales → `Float64`;
  - sólo `Date` y `Datetime` → `Datetime("us")`;
  - cualquier otra mezcla → `String` y `convertida_a_texto`, con el motivo
    «en {nombre} es {texto|fecha|número}»;
  - las columnas `Null`, o de texto con todos los valores vacíos, **no
    cuentan**. La segunda comprobación necesita los datos, así que
    `planificar` recibe los tipos ya filtrados: la ruta pasa `pl.Null` para
    esas columnas, calculado con una función `tipos_utiles(marco) -> dict[str, pl.DataType]` de este mismo módulo.

- [ ] **Paso 1: Pruebas que fallan.**
  - **`test_empareja_por_forma`:** `["NOMBRE","Fecha_Nac"]` + `["nombre","FECHA NAC"]` dan dos columnas, con los nombres del primero y `origenes` con los dos nombres.
  - **`test_orden_de_columnas`:** las del primero, y después las nuevas de cada archivo en su orden de aparición.
  - **`test_orden_distinto_por_nombre`:** el archivo 2 trae `B, A` y sus valores caen en `A` y `B` del resultado.
  - **`test_faltan_vacias`:** una columna sólo en el archivo 2; en `faltan`, `[0]`; y las filas del archivo 1 quedan nulas.
  - **`test_chocan_en_un_archivo`:** `["Nombre","NOMBRE"]` en un archivo dan dos columnas distintas y una entrada en `chocan`.
  - **`test_tipos`:** se parametriza con los cuatro casos (Int64+Int64; Int64+Float64 → Float64; Date+Datetime → Datetime; Date+String → String con motivo).
  - **`test_columna_vacia_no_fuerza_texto`:** `Date` en el 1 y la columna toda `None` (String) en el 2 → `Date`, sin conversión.
  - **`test_texto_de_fechas_sin_microsegundos`:** Date+String → `"2026-10-01"`, no `"2026-10-01 00:00:00.000000"`.
  - **`test_columna_origen`:** `ARCHIVO` con los nombres; si ya existe una `ARCHIVO`, `ARCHIVO_DUP`; con `con_origen=False`, ninguna.
  - **`test_archivo_sin_filas`:** un archivo de 0 filas cuenta 0 y no rompe nada.
  - **`test_cancelar`:** `progreso` que lanza `TareaCancelada` → se propaga.
- [ ] **Paso 2:** Las pruebas fallan con un error de importación.
- [ ] **Paso 3:** Implementar.
  - Cada archivo se convierte con `select` de expresiones:
    - `pl.col(origen).alias(nombre)`;
    - `pl.lit(None).alias(nombre)` si falta;
    - la conversión de tipo de cada columna.
  - Texto con `texto_para_mostrar`.
  - Después, `pl.concat(how="vertical")`.
- [ ] **Paso 4:** pytest, ruff y mypy en verde, y apuntar en el registro de avance.

### Tarea 2: Medición

**Archivos:** Modificar `backend/tests/benchmark.py`.

- [ ] **Paso 1:** Añadir `--unir`.
  - 10 archivos, con 10 000, 50 000 y 100 000 filas en total y 10 columnas.
  - La mitad lleva una columna más, y uno tiene las columnas en otro orden.
  - Mide `planificar` + `unir`.
- [ ] **Paso 2:** Ejecutarlo y apuntar las cifras. Se espera **menos de 1 s** con 100 000 filas; si no, revisar las conversiones.

### Tarea 3: Unión con el formato del primero

**Archivos:**
- Modificar: `backend/servicios/escritura_base.py`
- Modificar: `backend/tests/test_escritura_base.py`

**Interfaces:**
- **Produce:**
  `escribir_union_con_formato(ruta_primero: Path, hoja_activa: str, columnas_primero: list[str], filas_primero: int, resultado: ResultadoUnion, destino: Path, progreso: Callable[[str, int, int], None] | None = None) -> Path`.
  - Las filas del primero son `resultado.datos[:filas_primero]`, y las de los
    demás, el resto. Para escribir se usa `escapar_formulas(resultado.datos)`
    de `generacion_salida`.
  - **Primero no `.xlsx`** → `ConfiguracionInvalida` («Para conservar el formato, ponga primero un libro de Excel (.xlsx).»).
  - **Comprobación:** `verificar_correspondencia(hoja, columnas_primero, de_que="del primer archivo")`.
  - **Columnas:** las del plan que no son del primero, más `ARCHIVO`, se
    añaden como cabeceras a la derecha. La posición de cada columna sale de
    un mapa nombre → número de columna: las del primero por su orden y las
    nuevas a continuación.
  - **Filas del primero:** sólo se escribe la columna `ARCHIVO`; nada más.
  - **Filas nuevas:** desde `filas_primero + 2`.
    - Estilo copiado con `copy()` de `font`, `fill`, `border`,
      `number_format` y `alignment` de la celda de la fila 2 de su columna,
      si existe.
    - Una fecha en una columna nueva lleva `number_format = "yyyy-mm-dd"`.
  - **Alargar rangos:** con `_alargar_rangos(texto_sqref: str, ultima_original: int, nueva_ultima: int) -> str`.
    - Cada rango que empieza en la fila 2 o antes y termina en
      `ultima_original` o después pasa a terminar en
      `max(fin, nueva_ultima)`.
    - Se aplica a `hoja.data_validations`, `hoja.conditional_formatting`
      (reconstruido), `hoja.auto_filter.ref` y las `hoja.tables`.
  - **Extensión x14:** `_restaurar_x14` recibe un parámetro opcional
    `ajustar: Callable[[str, str], str] | None` (título de hoja, sqref →
    sqref) para alargar también las validaciones y los formatos recuperados
    de la hoja activa.
  - **Progreso:** `progreso("escribiendo", i, total_archivos)`.

- [ ] **Paso 1: Pruebas que fallan.** El primero es `libro_como_excel`
  (hoja «Datos», columnas `AREA, ESTATUS, RESPONSABLE`, 3 filas, validación
  `C2:C100` y formato condicional `C2:C100` en la x14). El
  `ResultadoUnion` se construye con `unir` sobre marcos de prueba.
  - **`test_union_formato_filas_nuevas`:**
    - las filas 5 y siguientes llevan los valores de los otros archivos;
    - el estilo de A5 es igual que el de A2 (fuente y relleno).
  - **`test_union_formato_columna_nueva_y_archivo`:**
    - `OBS` (sólo en el 2) va en la columna D;
    - `ARCHIVO` va en la E, también en las filas 2 a 4 con el nombre del
      primero.
  - **`test_union_formato_alarga_listas`:**
    - con 200 filas nuevas, la validación de la x14 pasa a `C2:C203` y el
      formato condicional también;
    - con 2 filas nuevas, siguen en `C2:C100`.
  - **`test_union_formato_otras_hojas_intactas`:** «Catalogos» igual.
  - **`test_union_formato_escapa`:** `"=SUMA(A1)"` en una fila nueva →
    `"'=SUMA(A1)"`.
  - **`test_union_formato_rechaza_cabeceras`:** con columnas distintas,
    `ConfiguracionInvalida` que menciona «del primer archivo», y el destino
    no existe.
  - **`test_union_formato_rechaza_csv`.**
  - **`test_union_formato_original_intacto`:** igual byte a byte.
  - **`test_alargar_rangos`:**
    - `"C2:C100 E5:E9"` con (4, 150) → `"C2:C150 E5:E9"`;
    - `"A1:F4"` con (4, 10) → `"A1:F10"`.
- [ ] **Paso 2:** Las pruebas fallan.
- [ ] **Paso 3:** Implementar. Comprobar que `test_escritura_base.py` entero
  y las pruebas de Consolidar y de Comparar siguen en verde.
- [ ] **Paso 4:** Medir con 100 000 filas (10 columnas, el primero de
  10 000 y otros 9 de 10 000) desde un script del scratchpad. Apuntar la
  cifra.
- [ ] **Paso 5:** pytest, ruff y mypy en verde, y apuntar en el registro de avance.

### Tarea 4: API de unión

**Archivos:**
- Modificar: `backend/servicios/sesiones.py`
  - dataclass `EstadoUnion` con `archivos: list[str]` y `huellas: dict[str, str]`, de ranura a SHA-256;
  - `Sesion.union: EstadoUnion = field(default_factory=EstadoUnion)`.
- Crear: `backend/modelos/union.py`
- Crear: `backend/rutas/union.py`
- Crear: `backend/tests/test_api_union.py`
- Modificar: `backend/main.py`

**Interfaces** (prefijo `/api/sesion/{id_sesion}/union`):

| Método y ruta | Entrada → salida |
|---|---|
| `POST /archivos` | multipart `archivo` + `hoja` opcional → `InfoArchivo`. Ranura `un_{token}`; tope de 50; aviso «Ya cargó un archivo idéntico: X.» en `avisos` |
| `POST /archivos/{ranura}/hoja` | `{hoja}` → `InfoArchivo` (se reutiliza `procesar_archivo`) |
| `DELETE /archivos/{ranura}` (204) | Quita el archivo, su Parquet y su huella |
| `POST /orden` | `{ranuras: list[str]}`. Si no es una permutación exacta → `ConfiguracionInvalida` |
| `GET /plan` | → `RespuestaPlanUnion {columnas: [{nombre, en_todos, faltan_en: [nombres], convertida_a_texto, motivo}], chocan: [{archivo, columnas}], admite_formato}`. Con menos de 2 → `ConfiguracionInvalida` («Cargue al menos dos archivos para unir.») |
| `POST ""` (202) | `{con_origen: bool = true}` → `{id_tarea, estado}` |
| `GET /{id}/progreso` | → `Progreso` |
| `DELETE /{id}` (204) | Cancela |
| `GET /{id}/resumen` | → `ResumenUnion {archivos: [{nombre, filas}], filas, columnas, faltan: [{columna, faltan_en}], convertidas: [{columna, motivo}], chocan, admite_formato, segundos}` |
| `POST /{id}/vista_previa` | `{limite: 1–200 = 50, desplazamiento}` → `RespuestaVistaPrevia`, con `ARCHIVO` (o su nombre) delante |
| `POST /{id}/salida` | `{formato: "xlsx" \| "csv"}` → `RespuestaSalida` |
| `POST /{id}/formato` (202) | → `{id_tarea, estado}` |
| `GET /formato/{id}/progreso` y `/resultado` | Como el marcado de Comparar |

- **Resultado y huella:** el trabajo de `POST ""` lee los Parquet en orden,
  hace `planificar` + `unir` y guarda en el resultado
  `huella = tuple((ranura, mtime_ns, size) for cada ranura en orden)`. Cada
  ruta que usa el resultado lo comprueba con `isinstance(..., ResultadoUnion)`
  y la huella actual, y responde `RecursoNoEncontrado` o `ResultadoCaducado`
  si no cuadran.
- **`admite_formato`:** el primero es `.xlsx`.
- **Nombres de descarga:** con el `stem[:60]` del primero.
- **Registros:** número de archivos, filas, columnas y segundos.

- [ ] **Paso 1: Pruebas que fallan**, con las fixtures del patrón de `test_api_comparacion.py`. Datos: tres partes, la primera `.xlsx` (openpyxl, con color de cabecera), la segunda CSV con una columna más y la tercera `.xlsx` con las columnas en otro orden.
  - **`test_subir_varios_orden_y_quitar`:**
    - subir los tres;
    - reordenar;
    - permutación inválida → 400;
    - quitar uno → el plan tiene 2 archivos.
  - **`test_aviso_de_repetido`.**
  - **`test_tope_de_archivos`:** con `max_aportaciones` = 2.
  - **`test_plan`:** columnas, `faltan_en` y `admite_formato`; con un solo archivo → 400.
  - **`test_recorrido_completo`:** unir, esperar, resumen (filas por archivo y total) y vista previa con `ARCHIVO` delante.
  - **`test_descarga_datos`:** xlsx y csv; nombre `*_unido.xlsx`; las filas suman el total; escape de fórmulas.
  - **`test_descarga_formato`:** en segundo plano; nombre `*_unido_formato.xlsx`; el color de cabecera se conserva.
  - **`test_formato_rechaza_csv_primero`:** se reordena con el CSV primero → 400 al pedir el formato, y `admite_formato` falso.
  - **`test_resultado_caducado`:** tras reordenar o quitar un archivo, el resumen da 409.
  - **`test_ids_de_otra_tarea`** y **`test_resultado_formato_dos_veces`**: 404.
  - **`test_registros_sin_datos`.**
- [ ] **Paso 2:** Las pruebas fallan con 404.
- [ ] **Paso 3:** Implementar y repasar la lista de seguridad.
- [ ] **Paso 4:** pytest, ruff y mypy en verde, y apuntar en el registro de avance.

### Tarea 5: Interfaz, la base de la tarea

**Archivos:**
- Crear: `frontend/src/tipos/union.ts` y `frontend/src/estado/unir.ts`
- Modificar: `frontend/src/servicios/api.ts` (`apiUnion`)
- Modificar: `frontend/src/App.tsx` y `frontend/src/index.css`
- Modificar: `iniciar.bat`

**Interfaces:**
- **`apiUnion`:** una función por cada ruta de la tarea 4.
- **`EstadoUnir`:**
  - `paso: 1|2|3`, `sesion`;
  - `archivos: InfoArchivo[]`, en orden;
  - `plan: RespuestaPlanUnion | null`;
  - `conOrigen: boolean`, verdadero por defecto;
  - `idTarea`, `progreso`, `resumen`;
  - `formato: "formato" | "xlsx" | "csv"`;
  - `descargado`, `error`.
- **Acciones:**
  - `archivoAnadido`, `archivoCambiado` (hoja), `archivoQuitado`;
  - `mover(ranura, direccion)`;
  - `plan`, `conOrigen`;
  - `lanzado`, `progreso`, `cancelado`, `resumen`;
  - `formato`, `descargado`, `paso`, `error`.
- **Invalidación:** todo cambio de archivos, de orden o de `conOrigen`
  borra `plan`, `idTarea`, `progreso` y `resumen`.
- **Formato por defecto:** el resumen lo pone en `"formato"` si
  `admite_formato`; si no, en `"xlsx"`.
- **`App.tsx`:**
  - `Modo` incluye `"unir"`;
  - subtítulo «Unir varios archivos»;
  - `ASPECTO.unir = { color: "bg-frambuesa", icono: Combine }` (lucide);
  - `trabajoPendiente`: con resumen y sin `descargado`, «Todavía no ha descargado el archivo unido.» y descarga de los datos en xlsx;
  - tarjeta con el texto de la especificación (6.1) y `orden={7}`.
- **`index.css`:**
  - `--color-frambuesa` y `[data-tarea="unir"]`, en claro y en oscuro;
  - valores de partida: claro `#b4245d`, activo `#981e4f`, suave `#fbe9f0`; oscuro `#f27aa8`, `#f6a0c2`, sólido `#b4245d`;
  - **comprobar el contraste ≥ 4,5** y que se distinga del `--color-fallo`, por la diferencia de matiz, con el script del scratchpad.

- [ ] **Paso 1:** Implementar, con un `AsistenteUnir` provisional.
- [ ] **Paso 2:** `npm run verificar` y `npm run build`, y apuntar en el registro de avance.

### Tarea 6: Interfaz, pasos 1 y 2

**Archivos:**
- Crear: `frontend/src/unir/AsistenteUnir.tsx`, `PasoArchivosUnir.tsx` y `PasoColumnasUnir.tsx`

**Interfaces:**
- **`AsistenteUnir({asegurarSesion, onInicio})`:**
  - con el patrón de `AsistenteComparar`, sin configuraciones guardadas;
  - persistencia con `"unir"`;
  - pide `GET /plan` al entrar en el paso 2 si no lo tiene;
  - bloquea la barra de pasos con la tarea en marcha.
- **`PasoArchivosUnir`:**
  - `ZonaCarga multiple`; las subidas van en serie, en el orden en que se
    eligieron;
  - una lista con cada archivo:
    - número de orden, nombre, filas y columnas;
    - selector de hoja si tiene varias;
    - botones con `aria-label`: «Subir {nombre}», «Bajar {nombre}» y «Quitar {nombre}»;
  - avisos de cada archivo (`InfoArchivo.avisos`) y aviso si el primero no
    es `.xlsx`;
  - pista sobre el orden;
  - un diálogo al quitar o reordenar si hay resultado.
- **`PasoColumnasUnir`:**
  - tabla del plan: columna, «En todos» (`Etiqueta` éxito) o «Falta en: …»
    (alerta), y «Se unirá como texto: motivo»;
  - aviso de las columnas que chocan;
  - `Interruptor` «Añadir la columna ARCHIVO con el nombre de cada archivo»;
  - botón «Unir», con barra, «Cancelar» y el sondeo con la tolerancia y la
    detención de las otras tareas.

- [ ] **Paso 1:** Implementar.
- [ ] **Paso 2:** `npm run verificar` y `npm run build`, y apuntar en el registro de avance.

### Tarea 7: Interfaz, paso 3 «Resultado»

**Archivos:**
- Crear: `frontend/src/unir/PasoResultadoUnir.tsx`

**Interfaces:**
- **Encabezado:** `EncabezadoPaso naturaleza="lectura" textoLectura="Sólo lectura: los archivos que subió no se modifican"`.
- **Veredicto:** «Se unieron N archivos en uno de F filas y C columnas»
  (`plural`), y un `Alerta` aviso por cada columna que falta o se convirtió
  a texto, agrupados en uno solo si son más de 3.
- **Filas por archivo:** una lista; un archivo con 0 filas va en
  `text-alerta` con «vacío».
- **Vista previa:** `TablaVistaPrevia` y «Ver más» hasta 200.
- **Descarga:**
  - `ControlSegmentado` con «Excel con el formato del primero», «Excel, sólo
    datos» y «CSV»; el primero, si `!admite_formato`, sale como opción
    desactivada con su explicación debajo;
  - `AccionPrincipal` «Descargar»: para «formato», lanza, sondea (500 ms,
    tres fallos) y descarga, con `BarraProgreso`; para el resto,
    `salida` + `api.descargar`; en los dos casos marca `descargado`;
  - con «formato», la línea «Las fórmulas del primer archivo no se copian a
    las filas nuevas: llevan los valores tal como venían».
- **Pie:** la sugerencia de «Encontrar duplicados».

Si `ControlSegmentado` no admite opciones desactivadas, se le añade
`desactivada?: boolean` por opción, sin cambiar su uso actual.

- [ ] **Paso 1:** Implementar.
- [ ] **Paso 2:** `npm run verificar` y `npm run build`, y apuntar en el registro de avance.

### Tarea 8: Ejemplos

**Archivos:**
- Modificar: `ejemplos/crear_ejemplos.py`, con `crear_partes_union(carpeta) -> list[Path]` en `ejemplos/partes_union/`.
- Modificar: `iniciar.bat`, que comprueba `ejemplos\partes_union\parte_3_archivo.xlsx`.

- [ ] **Paso 1:** Generar tres partes del seguimiento de Comparar.
  - **`parte_1_juridico.xlsx`:** con cabecera de color y lista desplegable en `ESTATUS`; 5 filas.
  - **`parte_2_archivo.csv`:** con una columna más, `OBSERVACIONES`; 4 filas.
  - **`parte_3_archivo.xlsx`:** con las columnas en otro orden y una fecha escrita como texto; 6 filas.
  - Comprobar con `planificar` + `unir` las cifras que anuncia `main()`: 15 filas y las columnas.
- [ ] **Paso 2:** Apuntar en el registro de avance.

### Tarea 9: Documentación, verificación y cierre

**Archivos:**
- Modificar: `README.md`
- Modificar: `CLAUDE.md`

- [ ] **Paso 1: Documentación** (especificación, apartado 8):
  - **README:**
    - la tabla inicial y el índice;
    - la sección «Unir varios archivos»;
    - los ejemplos y el rendimiento;
    - la tabla de pruebas.
  - **`CLAUDE.md`:**
    - «seis trabajos», la estructura y la tabla de trabajos;
    - las decisiones (las de la especificación y la medida en la tarea 3);
    - las cifras;
    - la tabla de pruebas.
- [ ] **Paso 2: Verificación completa.**
  - pytest, ruff, mypy, `npm run verificar` y `npm run build`.
  - Un servidor de prueba y los ejemplos copiados a `dist`, para probar en
    el navegador:
    - subir las tres partes y reordenarlas;
    - el plan y unir;
    - el resultado y las tres descargas por la API;
    - poner el CSV primero, que debe desactivar el formato;
    - cambiar el orden tras unir, que debe quitar el resultado;
    - recargar a mitad;
    - claro, oscuro y móvil;
    - el inicio en 3 + 3.
  - Después, parar el servidor y dejar `dist` limpio.
- [ ] **Paso 3:** Revisión final con un subagente nuevo, modelo «opus».
  Corregir lo importante con su prueba y anotar los menores.
- [ ] **Paso 4:** Empaquetar y comprobar el `.zip`.

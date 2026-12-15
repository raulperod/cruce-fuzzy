# Reglas de captura — plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Que la aplicación ponga en un `.xlsx` reglas de captura definidas desde la pantalla
(listas, números y fechas, dependencias entre columnas con su mensaje y sus colores, protección
opcional con contraseña), como tarea propia y al separar.

**Architecture:** Un modelo pydantic de reglas (`modelos/reglas.py`) y un planificador puro
(`servicios/reglas_validacion.py`) que lo traduce a fórmulas y colores de Excel; un escritor
(`servicios/escritura_reglas.py`, más `servicios/proteccion_excel.py` para el hash) que aplica el
plan a una hoja de openpyxl. Lo usan la ruta nueva `rutas/reglas.py` (generación en segundo plano
con `lanzar_generacion`) y `separar_por_columna`. La interfaz comparte `componentes/EditorReglas.tsx`.

**Tech Stack:** Python 3.13/3.14, FastAPI, pydantic 2, openpyxl, polars, `hashlib`; React + TypeScript.
Comprobación real con Excel de escritorio por COM desde PowerShell (sin dependencias nuevas).

**Spec:** `docs/superpowers/specs/2026-11-06-reglas-de-captura-design.md`

**Sin git:** la carpeta no es un repositorio. Cada «Punto de control» sustituye al commit: pytest,
ruff y mypy en verde desde `backend/` antes de pasar a la tarea siguiente.

## Global Constraints

- Todo en español: código, nombres, comentarios, mensajes, documentación (CLAUDE.md, «Idioma»).
- Mensajes de error para personal no técnico: qué pasó y qué hacer, con `ConfiguracionInvalida` u otra excepción de `errores.py`.
- `servicios/` no importa nada de FastAPI.
- Límites en `config.py`: `max_reglas_validacion = 200`, `max_condiciones_regla = 10`, `max_valores_lista = 500`.
- Excel: título de error ≤ 32, mensaje de error ≤ 225, título de ayuda ≤ 32, mensaje de ayuda ≤ 255; fórmula de validación ≤ 255 caracteres; valor de lista ≤ 255.
- Colores `#RRGGBB`; por defecto bloqueada `#D9D9D9`, error `#FF9999`.
- Contraseña de 1 a 255 caracteres, `SecretStr`; nunca en sesión, registros, actividad, configuración ni respuestas.
- Hash: SHA-512, sal de 16 bytes (`secrets.token_bytes`), 100 000 vueltas, contraseña en UTF-16LE (ECMA-376). Nunca `protection.password` de openpyxl.
- Reglas sólo en las filas existentes: de la 2 a `1 + filas de datos`.
- `verificar_correspondencia` antes de escribir por posición; nunca se escribe sobre el archivo subido.
- Sin apunte de actividad, la acción no ocurre (regla de seguridad 12); los apuntes llevan sólo cifras, nunca nombres de columna ni valores de listas.
- Color de la tarea: `#5f6b00` (oliva; 5,85:1 con blanco, 30° del ámbar de Limpiar); en oscuro, un tono claro con 4,5:1 como mínimo sobre el fondo oscuro, comprobado.
- Antes de dar por terminado: pytest, ruff y mypy en verde; `npm run verificar` y `npm run build` en `frontend/`.

## Review Focus

1. **Comillas, comas, punto y coma o acentos en los valores de lista y de condición** (`SI, señor`, `"A"`): deben llegar intactos al desplegable y a la comparación, sin romper la fórmula. Prueba en la tarea 3 (`test_valor_con_comillas_y_comas`) y en la 5 (`test_lista_con_comas_llega_entera`).
2. **Un número guardado como número en la columna de condición** (`5` frente a la condición `igual_a "5"`): debe cumplirse. Prueba en la tarea 3 (`test_condicion_compara_como_texto`) y en la comprobación con Excel (tarea 12).
3. **Una contraseña con ñ, acentos o emoji**: el hash debe coincidir con el de Excel. Prueba en la tarea 4 (`test_hash_con_caracteres_no_ascii`), con un vector sacado de Excel en la tarea 1.
4. **Un libro que ya tiene una hoja `Reglas_listas`, o columnas renombradas por el lector** (cabeceras repetidas): no pisar la hoja existente y resolver la columna por su posición. Pruebas en la tarea 5 (`test_hoja_de_listas_no_pisa_una_existente`, `test_cabecera_repetida_por_posicion`).
5. **Un archivo sin filas de datos, o un grupo de Separar con una sola fila**: el primero se rechaza en español; el segundo lleva las reglas en su única fila. Pruebas en la tarea 6 (`test_sin_filas_de_datos`) y en la 7 (`test_grupo_de_una_fila`).

---

### Task 1: Comprobación previa con Excel real (lista con dependencia y vector del hash)

Es el riesgo 1 de la spec (§11). **Si falla, se para y se informa a la persona usuaria antes de seguir.**

**Files:**
- Create: `backend/tests/excel_real/comprobar_reglas.ps1` (se queda: lo reutiliza la tarea 12)
- Create (de usar y tirar): un generador en el scratchpad, nunca en el proyecto

**Interfaces:**
- Produces: `comprobar_reglas.ps1 -Libro <ruta.xlsx> -Casos <ruta.json>`. El JSON es una lista de `{"hoja": str, "celda": "B2", "escribir": str|null, "espera_valida": bool|null, "espera_color": "#RRGGBB"|null, "contrasena": str|null}`. Escribe el valor, lee `Range.Validation.Value` y `DisplayFormat.Interior.Color`, intenta `Unprotect` con la contraseña y sale con 0 sólo si todo cuadra; si no, una línea por fallo, en español. Abre con `Workbooks.Open(ruta, UpdateLinks=0, ReadOnly=$true)`, `DisplayAlerts=$false`, y cierra Excel en `finally`.
- Produces: el vector del hash (`contrasena`, `saltValue`, `hashValue`) que usa la tarea 4.

- [ ] **Step 1:** Generar con openpyxl, en el scratchpad, un libro con A (lista SI/NO) y B con una lista cuyo origen es `IF($A2="SI",Reglas_listas!$Z$1,Reglas_listas!$A$1:$A$2)` (Z1 vacía), en las filas 2-3.
- [ ] **Step 2:** Correr el script con estos casos: A2=SI y B2=SI debe dar `espera_valida: false`; A3=NO y B3=SI debe dar `true`; A3=NO y B3=XX debe dar `false`. Además, abrir el libro y comprobar que el desplegable de B3 muestra SI y NO.
- [ ] **Step 3:** Si algún caso falla, repetir con la alternativa de la spec, la validación personalizada `=AND(NOT($A2="SI"),COUNTIF(Reglas_listas!$A$1:$A$2,B2)>0)`, y anotar el resultado. **Parar y avisar a la persona usuaria** de que esas columnas se quedan sin desplegable; seguir sólo cuando ella lo confirme.
- [ ] **Step 4:** Con Excel por COM, proteger una hoja con la contraseña `Peña✓2026` y con `prueba`, guardar, y leer de `xl/worksheets/sheet1.xml` el `saltValue` y el `hashValue` de cada una. Guardarlos para la tarea 4.
- [ ] **Step 5:** Escribir en el plan, debajo de esta tarea, qué variante quedó (`IF` u origen personalizado) y los dos vectores.

**Resultado de la tarea 1** (Excel de escritorio real, por COM, 2026-11-06):

- Variante que funciona: **la lista con `IF`**, sin necesidad del origen personalizado. Origen exacto: `IF($A2="SI",Reglas_listas!$Z$1,Reglas_listas!$A$1:$A$2)` (Z1 vacía; hoja `Reglas_listas` oculta). Excel la guarda y la muestra como `=SI(...)` (su idioma); en el archivo sigue siendo `IF`. Con A=SI, B=SI da no válido; con A=NO, B=SI da válido; con A=NO, B=XX da no válido; `InCellDropdown` es verdadero. Mismos casos con la variante personalizada: también cuadran (no hace falta).
- Aviso: con la celda A **vacía**, Excel da por válido cualquier valor de B (comportamiento de «Omitir blancos» con origen por fórmula); con A rellena funciona como se espera.
- `comprobar_reglas.ps1` (en `backend/tests/excel_real/`) comprobado también en negativo (sale con 1 si un caso no cuadra).
- Vectores del hash de protección de hoja (SHA-512, `spinCount` 100000; reproducidos en Python con SHA-512(sal + UTF-16LE) y 100000 vueltas de SHA-512(H + i en 4 bytes little-endian)):
  - `prueba`: saltValue `v7c93h6FcnfCUGKTsTXFXA==`, hashValue `sE1jIGR/pjlhGEe8pPRVQWE0SK5L8I6iKAAQmAMPWhtxz6yDSwgtvgexB2r60LtLMtxapHD/gDPnXCWKsuo0bw==`
  - `Peña✓2026` (U+00F1, U+2713): saltValue `kc9pRTKmYO5vz9WqwLvCEw==`, hashValue `nWBuH5+mm/c5eUF9de3wN+FCjp7avlAiB0CydHXgjfC0xOkt46aJuigxqPLAAFiqsuTBpxWQdFJXWrdWl3sGxg==`


---

### Task 2: Modelo de reglas y límites

**Files:**
- Create: `backend/modelos/reglas.py`
- Modify: `backend/config.py` (los tres límites, junto a `max_columnas_limpieza`)
- Test: `backend/tests/test_reglas_validacion.py`

**Interfaces:**
- Produces (en `modelos/reglas.py`; `NombreColumna` viene de `modelos.configuracion`):
  - `OperadorValor = Literal["entre","mayor_que","menor_que","mayor_o_igual","menor_o_igual","igual_a"]`
  - `class Presentacion(BaseModel)`: `titulo_error: str = Field("", max_length=32)`, `mensaje_error` (225), `titulo_ayuda` (32), `mensaje_ayuda` (255), `color_bloqueada: str = "#D9D9D9"`, `color_error: str = "#FF9999"` (patrón `^#[0-9A-Fa-f]{6}$`).
  - `class ReglaValores(BaseModel)`: `clase: Literal["valores"]`, `columna: NombreColumna`, `tipo: Literal["lista","entero","decimal","fecha","hora"]`, `valores: list[Annotated[str, Field(min_length=1, max_length=255)]] | None`, `operador: OperadorValor | None`, `valor_1: str | None`, `valor_2: str | None`, `presentacion: Presentacion`. Método `limites_excel() -> tuple[float, float | None]`: la fecha como número de serie de Excel (días desde 1899-12-30), la hora como fracción del día.
  - `class Condicion(BaseModel)`: `columna: NombreColumna`, `operador: Literal["igual_a","distinto_de","vacia","no_vacia"]`, `valor: str | None` (≤ 255).
  - `class ReglaDependencia(BaseModel)`: `clase: Literal["dependencia"]`, `columna`, `efecto: Literal["solo_si","no_si","obligatoria_si"]`, `condiciones: list[Condicion]` (de 1 a `ajustes.max_condiciones_regla`), `combinar: Literal["todas","alguna"] = "todas"`, `presentacion`.
  - `Regla = Annotated[ReglaValores | ReglaDependencia, Field(discriminator="clase")]`
  - `class OpcionesReglas(BaseModel)`: `reglas: list[Regla]` (de 1 a `ajustes.max_reglas_validacion`), `columnas_captura: list[NombreColumna] = []` (≤ 500), `proteger: bool = False`, `contrasena: SecretStr | None` (de 1 a 255).

- [ ] **Step 1:** Escribir las pruebas que fallan:
  - `test_lista_exige_valores_sin_repetir` (`["SI","SI"]` → `ValidationError`);
  - `test_entre_exige_minimo_menor_o_igual` (`entero`, `entre`, `"10"`, `"5"` → error);
  - `test_fecha_a_numero_de_serie` (`"2026-01-01"` → `46023.0`);
  - `test_hora_a_fraccion` (`"18:00"` → `0.75`);
  - `test_condicion_igual_exige_valor` y `test_condicion_vacia_no_lleva_valor`;
  - `test_color_mal_escrito` (`"rojo"` → error);
  - `test_proteger_exige_contrasena` y `test_contrasena_sin_proteger_se_rechaza`;
  - `test_tope_de_condiciones` (11 → error).
- [ ] **Step 2:** `.venv\Scripts\python.exe -m pytest tests/test_reglas_validacion.py -v`. Esperado: FAIL al importar `modelos.reglas`.
- [ ] **Step 3:** Implementar los modelos y los límites. Validadores `model_validator(mode="after")` con mensajes en español: `valores` sólo y obligatorio con `lista`; `operador` y `valor_1` obligatorios en los demás tipos; `valor_2` sólo con `entre`.
- [ ] **Step 4:** Volver a correr la prueba. Esperado: PASS.
- [ ] **Step 5 — Punto de control:** pytest, ruff y mypy.

---

### Task 3: Planificador (de reglas a fórmulas)

**Files:**
- Create: `backend/servicios/reglas_validacion.py`
- Test: `backend/tests/test_reglas_validacion.py`

**Interfaces:**
- Consumes: los modelos de la tarea 2.
- Produces:
  - `@dataclass(frozen=True) class ValidacionPlan`: `tipo: Literal["list","whole","decimal","date","time","custom"]`, `operador: str | None` (nombre de openpyxl: `between`, `greaterThan`…), `formula1: str`, `formula2: str | None`, `titulo_error`, `mensaje_error`, `titulo_ayuda`, `mensaje_ayuda: str`.
  - `@dataclass(frozen=True) class ColumnaPlan`: `indice: int` (base 1), `letra: str`, `validacion: ValidacionPlan | None`, `formula_error: str | None`, `formula_bloqueada: str | None`, `color_error: str`, `color_bloqueada: str` (sin `#`, en mayúsculas, como `RRGGBB`).
  - `@dataclass(frozen=True) class PlanReglas`: `columnas: list[ColumnaPlan]`, `listas: list[list[str]]` (la *i*-ésima va en la columna *i*+1 de la hoja de listas), `reglas: int`, `columnas_con_reglas: int`, `avisos: list[str]` (mensajes que no se usarán, «obligatoria» sólo color).
  - `planificar(reglas: Sequence[Regla], cabeceras: Sequence[str], hoja_listas: str) -> PlanReglas`. Lanza `ConfiguracionInvalida` en español: columna inexistente, que depende de sí misma, dos reglas de valores en la misma columna, o una fórmula de más de 255 caracteres (citando la columna).

Las fórmulas son las de la spec, §4, relativas a la fila 2, sin `=` delante (openpyxl lo pone), con funciones en inglés y comillas duplicadas. El origen de una lista con dependencias es la variante que fijó la tarea 1. Una columna se resuelve por su **posición** en `cabeceras` (la primera aparición).

- [ ] **Step 1:** Escribir las pruebas que fallan (los valores exactos salen de la spec, §4):
  - `test_condicion_igual` → `$A2&""="SI"`;
  - `test_condicion_compara_como_texto` (la misma fórmula sirve para `5` numérico; se comprueba la forma `&""`);
  - `test_combinar_todas_y_alguna` → `AND(…)` / `OR(…)`;
  - `test_solo_si_y_no_si_juntos` → `AND(AND(…),NOT(OR(…)))`;
  - `test_lista_sin_dependencia` → `tipo == "list"` y `formula1 == "'Reglas_listas'!$A$1:$A$2"`;
  - `test_lista_con_dependencia` (la variante de la tarea 1);
  - `test_entero_con_dependencia_es_personalizada` (contiene `ISNUMBER(B2)` y `B2=INT(B2)`);
  - `test_fecha_sin_dependencia_es_nativa` → `tipo == "date"`, `operador == "greaterThan"`, `formula1 == "46023"`;
  - `test_obligatoria_solo_color` (`validacion is None` y `formula_error` contiene `B2=""`) más su aviso;
  - `test_valor_con_comillas_y_comas` (`'"A", B'` → `"""A"", B"`);
  - `test_columna_inexistente`, `test_depende_de_si_misma`, `test_dos_reglas_de_valores`, `test_formula_demasiado_larga` (cada uno con su mensaje);
  - `test_mensaje_de_la_primera_regla` (dos reglas en B: gana la de valores y la otra sale en `avisos`);
  - `test_mensaje_por_defecto` (`«Esta columna sólo se puede llenar si "A" es "SI" y "C" es "NO".»`).
- [ ] **Step 2:** Correrlas. Esperado: FAIL (`planificar` no existe).
- [ ] **Step 3:** Implementar `planificar`. La letra sale de `openpyxl.utils.get_column_letter`.
- [ ] **Step 4:** Correrlas. Esperado: PASS.
- [ ] **Step 5 — Punto de control.**

---

### Task 4: Hash y protección

**Files:**
- Create: `backend/servicios/proteccion_excel.py`
- Test: `backend/tests/test_proteccion_excel.py`

**Interfaces:**
- Produces:
  - `hash_excel(contrasena: str, sal: bytes, vueltas: int = 100_000) -> str` (base64). Es `H = SHA512(sal + utf16le(contrasena))` y después, `vueltas` veces, `H = SHA512(H + i.to_bytes(4, "little"))`.
  - `proteger_hoja(hoja: Any, contrasena: str) -> None`: `sheet=True`, `selectLockedCells=True` (no se seleccionan las bloqueadas), `selectUnlockedCells=False`, `autoFilter=False` (se puede filtrar), `algorithmName="SHA-512"`, `saltValue`, `hashValue`, `spinCount=100000`.
  - `proteger_libro(libro: Any, contrasena: str) -> None`: `lockStructure=True` y los `workbook…` equivalentes.

- [ ] **Step 1:** Pruebas que fallan: `test_hash_coincide_con_excel` (el vector `prueba` de la tarea 1), `test_hash_con_caracteres_no_ascii` (el vector `Peña✓2026`), `test_sal_distinta_cada_vez`, y `test_proteger_hoja_escribe_sha512` (guardar con openpyxl, releer el XML: `algorithmName="SHA-512"`, sin atributo `password`).
- [ ] **Step 2:** Correrlas. Esperado: FAIL.
- [ ] **Step 3:** Implementar con `hashlib.sha512`, `base64` y `secrets.token_bytes(16)`.
- [ ] **Step 4:** Correrlas. Esperado: PASS.
- [ ] **Step 5 — Punto de control.**

---

### Task 5: Escritor de reglas sobre una hoja

**Files:**
- Create: `backend/servicios/escritura_reglas.py`
- Test: `backend/tests/test_escritura_reglas.py`

**Interfaces:**
- Consumes: `planificar`, `PlanReglas` (tarea 3); `proteger_hoja` y `proteger_libro` (tarea 4); de `escritura_base`: `_abrir_libro`, `verificar_correspondencia`, `_restaurar_x14`, `_xml_de_hoja` y `_validaciones_x14`; `leer_hilos` y `restaurar_hilos` de `comentarios_hilo`.
- Produces:
  - `@dataclass(frozen=True) class Proteccion`: `contrasena: str`, `columnas_captura: frozenset[int]` (índices base 1).
  - `nombre_hoja_listas(libro: Any) -> str`: `Reglas_listas`, o `Reglas_listas2`, `Reglas_listas3`… si ya existe.
  - `aplicar_reglas(libro: Any, hoja: Any, plan: PlanReglas, ultima_fila: int, proteccion: Proteccion | None) -> int`: crea la hoja oculta de listas (`sheet_state="hidden"`); quita de `hoja.data_validations` lo que cae en las columnas con validación nueva, en las filas 2 a `ultima_fila`; añade cada validación (`showErrorMessage=True`, `errorStyle="stop"`, `allow_blank=True`); añade el formato condicional (`FormulaRule` con relleno sólido, `stopIfTrue=True`, el de error antes que el de bloqueo) y lo coloca **por delante** del que ya había; con `proteccion`, desbloquea las celdas de datos de las columnas con reglas o de captura, bloquea el resto del rango usado, y protege la hoja y el libro. Devuelve cuántas validaciones previas se sustituyeron.
  - `contar_validaciones_previas(ruta: Path, hoja: str, indices: Iterable[int], ultima_fila: int) -> int`: leyendo el XML (normales y «x14»), sin cargar el libro.
  - `@dataclass(frozen=True) class ResultadoReglas`: `sustituidas: int`, `plan: PlanReglas`.
  - `escribir_con_reglas(ruta_origen: Path, hoja_activa: str, columnas_base: list[str], total_filas: int, opciones: OpcionesReglas, destino: Path) -> ResultadoReglas`: abre la copia, verifica la correspondencia, aplica, guarda en `destino`, y restaura «x14» e hilos como `escribir_limpieza`.

- [ ] **Step 1:** Pruebas que fallan, con libros hechos en la prueba (y `libro_como_excel` de `test_escritura_base.py` donde haga falta «x14»):
  - `test_valida_y_colorea` (las validaciones y el formato condicional esperados, por su `sqref` `B2:B4`);
  - `test_lista_con_comas_llega_entera` (la celda de la hoja de listas vale `SI, señor`);
  - `test_hoja_de_listas_oculta`;
  - `test_hoja_de_listas_no_pisa_una_existente` (con una `Reglas_listas` previa sale `Reglas_listas2`);
  - `test_sustituye_validacion_previa_y_conserva_otras`;
  - `test_conserva_x14_y_comentarios`;
  - `test_formato_condicional_por_delante`;
  - `test_desbloqueo_y_proteccion` (`B2` desbloqueada, `A1` bloqueada, la hoja y el libro protegidos);
  - `test_cabecera_repetida_por_posicion` (cabeceras `["X","X_2"]` del lector);
  - `test_aborta_si_cabeceras_no_cuadran`.
- [ ] **Step 2:** Correrlas. Esperado: FAIL.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Correrlas. Esperado: PASS.
- [ ] **Step 5 — Punto de control.**

---

### Task 6: Ruta de la tarea y apuntes

**Files:**
- Create: `backend/rutas/reglas.py`
- Modify: `backend/main.py` (incluir el enrutador como los demás), `backend/servicios/actividad.py` (`"reglas"` en `TRABAJOS`; `reglas`, `columnas_con_reglas` y `protegida` como cifras en `CLAVES_DETALLE` de `TRABAJO_LANZADO`), `backend/modelos/reglas.py` (las respuestas)
- Test: `backend/tests/test_api_reglas.py`, `backend/tests/test_api_actividad_apuntes.py`

**Interfaces:**
- Consumes: `escribir_con_reglas`, `contar_validaciones_previas`, `planificar` y `lanzar_generacion`, `progreso_generacion`, `resultado_generacion` y `huella_parquets` de `rutas.generacion`.
- Produces: enrutador `prefix="/sesion/{id_sesion}/reglas"`, ranura `"a"`:
  - `GET /columnas` → `RespuestaColumnasReglas{columnas: list[str], filas: int, sale_sin_formato: bool}` (`True` con `.csv` y `.xls`);
  - `POST /revisar` (`OpcionesReglas` sin contraseña) → `RespuestaRevisarReglas{reglas, columnas_con_reglas, sustituidas, avisos}`, en `asyncio.to_thread`, sin apunte;
  - `POST /generar` (`OpcionesReglas`) → 202 `RespuestaLanzamientoTarea`: `lanzar_generacion(trabajo="reglas", extension=".xlsx", nombre=f"{base}_con_reglas.xlsx", detalle={"archivos":[…], "formato":"xlsx", "reglas": n, "columnas_con_reglas": k, "protegida": 0|1})`. Con `.csv` o `.xls`, primero `escribir_xlsx` de los datos a un temporal de la sesión (`sesion.ruta_descarga(token, ".xlsx")`), después `escribir_con_reglas(origen=temporal, destino=destino)`, y el temporal se borra en un `finally`. Antes de encolar se rechaza (`ConfiguracionInvalida`) si `filas × columnas` pasa de `ajustes.max_celdas_formato` o si `filas` pasa de `ajustes.max_filas_excel`;
  - `GET /generar/{id_generacion}/progreso` y `GET /generar/{id_generacion}/resultado`.
- La contraseña se saca con `get_secret_value()` sólo dentro de `generar` (la clausura que recibe `lanzar_generacion`).

- [ ] **Step 1:** Pruebas que fallan en `test_api_reglas.py`:
  - `test_de_punta_a_punta_xlsx` (subir, revisar, generar, sondear el progreso, el resultado y descargar; el `.xlsx` lleva la validación);
  - `test_csv_y_xls_salen_como_xlsx`;
  - `test_sin_filas_de_datos` (422 en español);
  - `test_regla_invalida_con_envoltorio`;
  - `test_resultado_caducado_al_resubir`;
  - `test_tope_de_celdas` (con `max_celdas_formato` bajado en la prueba → 422 en español, sin encolar);
  - `test_contrasena_no_aparece` (`caplog`, la respuesta y la tabla `actividad` sin el texto de la contraseña).

  En `test_api_actividad_apuntes.py`: `test_reglas_apunta_con_cifras` y `test_reglas_sin_apunte_no_genera` (base ocupada → 503, sin tarea ni archivo).
- [ ] **Step 2:** Correrlas. Esperado: FAIL (404).
- [ ] **Step 3:** Implementar la ruta y los cambios de `main.py` y `actividad.py`.
- [ ] **Step 4:** Correrlas, y también `test_api_acceso.py`, que comprueba que la ruta nueva lleva `verificar_acceso`. Esperado: PASS.
- [ ] **Step 5 — Punto de control.**

---

### Task 7: Reglas al separar

**Files:**
- Modify: `backend/modelos/consolidacion.py` (`SolicitudSeparar.reglas: OpcionesReglas | None = None`), `backend/servicios/escritura_base.py` (`separar_por_columna(..., reglas: OpcionesReglas | None = None)`), `backend/rutas/consolidacion.py` (la ruta que lanza separar: comprobar con `planificar` antes de encolar y pasar las cifras al apunte)
- Test: `backend/tests/test_escritura_base.py`, `backend/tests/test_api_consolidacion.py`

**Interfaces:**
- Consumes: `planificar`, `aplicar_reglas`, `nombre_hoja_listas` y `Proteccion`.
- En cada grupo, después de `_aplicar_validaciones`: `aplicar_reglas(libro, hoja, plan, len(grupo.filas) + 1, proteccion)`. El plan se calcula **una vez**, con el nombre de la hoja de listas de un libro nuevo (lo crea `Workbook()`; la `Listas` de Separar se respeta porque `nombre_hoja_listas` la evita).

- [ ] **Step 1:** Pruebas que fallan:
  - `test_separar_con_reglas` (cada archivo lleva la validación en `B2:B{n+1}`);
  - `test_grupo_de_una_fila`;
  - `test_separar_con_reglas_y_listas_del_original` (conviven `Listas` y `Reglas_listas`);
  - `test_separar_protegido` (todos protegidos);
  - por la API, `test_separar_con_regla_invalida` (422 antes de encolar).
- [ ] **Step 2:** Correrlas. Esperado: FAIL.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Correrlas, y también toda `test_escritura_base.py`. Esperado: PASS.
- [ ] **Step 5 — Punto de control.**

---

### Task 8: Configuraciones guardadas

**Files:**
- Modify: `backend/modelos/configuracion.py`, `backend/servicios/configuraciones.py`, `backend/rutas/configuracion.py` (la tarea `reglas` usa el origen `"a"`)
- Test: `backend/tests/test_configuraciones.py`, `backend/tests/test_api_configuracion.py`

**Interfaces:**
- `Tarea` gana `"reglas"`. `class ConfiguracionReglas(BaseModel)`: `reglas: list[Regla]`, `columnas_captura: list[NombreColumna]`, `proteger: bool`. **Sin contraseña** (`extra="forbid"`: un archivo con `contrasena` se rechaza). Método `columnas_nombradas() -> list[str]`: las columnas que aparecen en las reglas, sus condiciones y las de captura, sin repetir y en orden de aparición.
- `ConfiguracionSeparar` gana `reglas: ConfiguracionReglas | None = None`.
- `_campos`: para `reglas`, `("reglas.columnas", i, nombre, "a")` por cada `columnas_nombradas()`; para `separar` con reglas, lo mismo con el origen `"base"`, después de sus `columnas`. La interfaz cambia cada nombre resuelto en todas las reglas que lo usan.
- `opciones_de`: para `reglas`, el `model_dump()` entero de la sección.

- [ ] **Step 1:** Pruebas que fallan: `test_reglas_ida_y_vuelta`, `test_reglas_con_contrasena_se_rechaza`, `test_separar_antiguo_sigue_valido`, `test_columnas_nombradas_sin_repetir`, `test_resolver_reglas_sugiere_parecida` y, por la API, `test_resolver_reglas`.
- [ ] **Step 2:** Correrlas. Esperado: FAIL.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Correrlas. Esperado: PASS.
- [ ] **Step 5 — Punto de control.**

---

### Task 9: Tipos, cliente y editor de reglas (interfaz)

**Files:**
- Create: `frontend/src/tipos/reglas.ts` (el espejo de `modelos/reglas.py`), `frontend/src/componentes/EditorReglas.tsx`
- Modify: `frontend/src/servicios/api.ts` (`columnasReglas`, `revisarReglas`, `generarReglas` y la generación por `useGeneracion`), `frontend/src/tipos/actividad.ts` (el trabajo `reglas` y su texto), `frontend/src/tipos/configuracion.ts`

**Interfaces:**
- `EditorReglas({ columnas: string[]; reglas: Regla[]; columnasCaptura: string[]; onCambiar(reglas, columnasCaptura): void; avisos: string[]; errores: Record<number, string> })`. Una fila por columna, con la casilla «columna de captura», «Añadir regla de valores» (como mucho una) y «Añadir dependencia»; en cada dependencia, el efecto, Y/O y sus condiciones; los mensajes, el selector de color (`<input type="color">`) y la ayuda.
- Textos fijos: «Obligatoria sólo pinta la celda: Excel no avisa de una celda que nadie llenó.» y, junto a un mensaje que no se usará, «Esta columna ya muestra el mensaje de su primera regla.»

- [ ] **Step 1:** Implementar los tipos y el cliente.
- [ ] **Step 2:** Implementar `EditorReglas`, con los componentes que ya existen (`Etiqueta`, `ControlSegmentado`, `Boton`, `Interruptor`).
- [ ] **Step 3:** `npm run verificar`. Esperado: sin errores.

---

### Task 10: Asistente de la tarea

**Files:**
- Create: `frontend/src/reglas/AsistenteReglas.tsx`, `PasoArchivoReglas.tsx`, `PasoReglas.tsx`, `PasoResultadoReglas.tsx`; `frontend/src/estado/reglas.ts`
- Modify: `frontend/src/App.tsx` (la octava tarea, con su `ASPECTO`, su nombre «Poner reglas de captura» y la restauración desde `sessionStorage`), `frontend/src/index.css` (`[data-tarea="reglas"]` con `#5f6b00` y su variante oscura)

**Interfaces:**
- Siguen el patrón de `limpiar/`: `enMarcha` en `estado/reglas.ts`; la configuración guardada con `componentes/Configuracion.tsx`; la descarga con `useGeneracion` y `EsperaGeneracion`. La contraseña vive **sólo en el estado del componente** del paso 3, nunca en el reductor ni en `sessionStorage`.

- [ ] **Step 1:** Implementar el reductor y los pasos. El paso 3 muestra el aviso «La protección evita errores, no guarda secretos.» y pide la contraseña dos veces.
- [ ] **Step 2:** Integrarlo en `App.tsx` e `index.css`.
- [ ] **Step 3:** `npm run verificar` y `npm run build`. Esperado: sin errores.
- [ ] **Step 4:** Arrancar la aplicación (habilidad `run`) y recorrer la tarea con un `.xlsx` de prueba hasta descargar. Comprobar que recargar la pestaña no conserva la contraseña.

---

### Task 11: Reglas en Separar (interfaz)

**Files:**
- Modify: `frontend/src/componentes/SepararPorColumnas.tsx` (la sección plegable «Reglas para cada archivo» con `EditorReglas` y la protección; envía `reglas` en la solicitud), `frontend/src/tipos/consolidacion.ts`

- [ ] **Step 1:** Implementar la sección. Plegada y vacía por defecto: sin reglas, la solicitud no cambia.
- [ ] **Step 2:** `npm run verificar` y `npm run build`.
- [ ] **Step 3:** Recorrer «Separar un archivo» con reglas y protección hasta descargar el `.zip`.

---

### Task 12: Comprobación con Excel, documentación y cierre

**Files:**
- Create: `backend/tests/excel_real/casos_reglas.py` (genera por la API, con `TestClient`, los libros de prueba en una carpeta temporal y escribe el JSON de casos), y amplía `comprobar_reglas.ps1` si hace falta
- Modify: `CLAUDE.md` y `README.md` (ocho trabajos, las tablas de servicios y rutas, la tabla de pruebas en los dos sitios, las decisiones nuevas, los límites de `config.py`, «Qué se ha probado y qué no»); en la spec, §5, cambiar las fases «abriendo/escribiendo/guardando» por la fase única `preparando_descarga` de `lanzar_generacion`

- [ ] **Step 1:** Generar los libros: una lista, una dependencia con Y, otra con O, una obligatoria, un entero, una fecha, un número guardado como número en la condición, valores con comas y comillas, la tarea con protección y un `.zip` de Separar con reglas.
- [ ] **Step 2:** Correr `comprobar_reglas.ps1` sobre cada uno. Esperado: código 0, sin aviso de reparar, cada celda acepta y rechaza lo esperado, los colores son los esperados, la contraseña desprotege y otra no.
- [ ] **Step 3:** Abrir uno a mano en Excel y comprobar que el mensaje de error y el desplegable se ven como se pidieron.
- [ ] **Step 4:** Actualizar la documentación.
- [ ] **Step 5 — Cierre:** pytest, ruff y mypy desde `backend/`; `npm run verificar` y `npm run build` desde `frontend/`. Todo en verde. Decir a la persona usuaria lo que quedó sin probar (LibreOffice, Excel en la web y en el teléfono).

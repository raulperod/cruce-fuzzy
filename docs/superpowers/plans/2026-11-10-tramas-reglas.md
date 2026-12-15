# Tramas en las reglas de captura: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objetivo:** que la presentación de cada regla permita elegir la trama y sus colores para la celda
con error y la bloqueada, y una marca de «campo pendiente» (trama mientras la celda está vacía).

**Arquitectura:** campos nuevos en `Presentacion` con valores por defecto que reproducen lo de
hoy; el planificador los traduce a `RellenoPlan` (tipo de openpyxl y colores sin `#`) y a una
fórmula `LEN(..)=0`; la escritura pone tres formatos condicionales por columna (error →
bloqueada → pendiente, `stopIfTrue`). En la interfaz, un componente `ElegirRelleno` con muestra
SVG, usado tres veces en `EditorPresentacion`.

**Tecnologías:** pydantic, openpyxl (`PatternFill`, `FormulaRule`), React + TypeScript; Excel de
escritorio por COM para la comprobación a mano.

**Spec:** `docs/superpowers/specs/2026-11-10-tramas-reglas-design.md`

## Restricciones globales

* Todo en español: código, nombres, mensajes, commits (CLAUDE.md, «Idioma»).
* Una petición o configuración **sin** los campos nuevos produce el mismo formato condicional que
  hoy: dos reglas por columna como mucho, relleno `PatternFill(fill_type="solid",
  start_color="FF"+color, end_color="FF"+color)`.
* Valores por defecto (spec §3): `trama_error="solida"`, `color_trama_error="#C00000"`,
  `trama_bloqueada="solida"`, `color_trama_bloqueada="#7F7F7F"`, `trama_pendiente="ninguna"`,
  `color_trama_pendiente="#A6A6A6"`, `color_pendiente="#FFFFFF"`; los de siempre:
  `color_error="#FF9999"`, `color_bloqueada="#D9D9D9"`.
* Nombres de trama y su `patternType`: la tabla de la spec §3, tal cual (18 nombres; `ninguna`
  sólo en `trama_pendiente`).
* Los errores de estos campos nunca repiten el valor recibido (regla de `_motivo`).
* Ningún script en línea en la interfaz (CSP, regla 8 de seguridad): la muestra es SVG puro.
* Antes de cada commit: `pytest`, `ruff check .`, `ruff format .` y `mypy .` desde `backend/`
  (`.venv\Scripts\python.exe -m …`); en las tareas de interfaz, además `npm run verificar` desde
  `frontend/`.

## Puntos de revisión

1. **Una columna bloqueada por dependencia y vacía, con marca de pendiente**: se ve el gris de
   bloqueo, no la trama de pendiente (prueba en la tarea 3:
   `test_bloqueada_tapa_a_la_pendiente`).
2. **Un libro que ya traía formato condicional**: las tres reglas nuevas van delante y ninguna
   prioridad se repite (tarea 3: `test_tramas_por_delante_del_formato_previo`).
3. **Colores escritos en minúscula** (`#aabbcc`): salen en mayúscula en el plan, igual que hoy
   (tarea 2: `test_rellenos_en_mayuscula`).
4. **Una configuración guardada antes de este cambio**: se carga sin error y con los valores por
   defecto (tarea 1: `test_configuracion_sin_tramas_se_carga`).
5. **Separar con reglas que llevan trama**: cada archivo separado lleva sus tres formatos
   condicionales (tarea 4: `test_separar_con_reglas_lleva_las_tramas`).

---

### Tarea 1: el modelo

**Archivos:**
- Modificar: `backend/modelos/reglas.py` (`Presentacion`, `_CAMPOS`; tipos nuevos junto a
  `TipoValor`)
- Pruebas: `backend/tests/test_reglas_validacion.py`, `backend/tests/test_configuraciones.py`

**Interfaces:**
- Produce: `Trama = Literal["solida", "gris_75", "gris_50", "gris_25", "gris_12", "gris_6",
  "horizontal_gruesa", "vertical_gruesa", "diagonal_baja_gruesa", "diagonal_sube_gruesa",
  "cuadricula_gruesa", "enrejado_grueso", "horizontal_fina", "vertical_fina",
  "diagonal_baja_fina", "diagonal_sube_fina", "cuadricula_fina", "enrejado_fino"]`;
  `TramaPendiente = Literal["ninguna", <los 18 de Trama>]` (escrito con `Literal[Literal["ninguna"], Trama]` o repitiendo la lista, lo que acepte mypy); los siete campos
  nuevos de `Presentacion` con los valores de las restricciones globales. Los colores, con
  `Field(default=..., pattern=_PATRON_COLOR)` como los de siempre.

- [ ] **Paso 1: pruebas que fallan**

En `test_reglas_validacion.py`:

```python
def test_presentacion_con_tramas_por_defecto() -> None:
    p = Presentacion()
    assert (p.trama_error, p.color_trama_error) == ("solida", "#C00000")
    assert (p.trama_bloqueada, p.color_trama_bloqueada) == ("solida", "#7F7F7F")
    assert (p.trama_pendiente, p.color_trama_pendiente, p.color_pendiente) == (
        "ninguna", "#A6A6A6", "#FFFFFF")

def test_trama_desconocida_se_rechaza_sin_repetirla() -> None:
    # Por el mismo camino que las pruebas de motivo que ya hay en el archivo
    # (OpcionesReglasPeticion): trama_error="rayitas" → ConfiguracionInvalida cuyo mensaje
    # contiene "La trama de la celda con error no es válida." y no contiene "rayitas".
    # Y un literal inválido en un campo masculino (efecto="otro") dice "El efecto no es válido."
    # Ojo: las pruebas que hoy esperan "no es válido." en campos femeninos (p. ej. «la
    # columna», «cómo se combinan…») cambian a "válida"; revisar que la frase quede bien y,
    # si «cómo se combinan las condiciones» no concuerda, marcar ese campo como masculino.

def test_color_de_trama_mal_escrito() -> None:
    with pytest.raises(ValidationError):
        Presentacion(color_trama_pendiente="gris")
```

(Para la segunda, copiar la forma de la prueba de motivo que ya exista en el archivo para
`color_error`; buscar `"#FF9999"` en las pruebas de motivo.)

En `test_configuraciones.py`:

```python
def test_configuracion_sin_tramas_se_carga() -> None:
    # Un archivo de configuración «reglas» escrito antes del cambio (presentación sólo con
    # los cuatro textos y los dos colores) se carga, y su presentación tiene
    # trama_pendiente == "ninguna" y trama_error == "solida".

def test_configuracion_con_tramas_ida_y_vuelta() -> None:
    # trama_error="diagonal_sube_fina", trama_pendiente="gris_12": se guarda y se lee igual.
```

- [ ] **Paso 2:** `.venv\Scripts\python.exe -m pytest tests/test_reglas_validacion.py tests/test_configuraciones.py -k "trama" -v` → FALLAN (no existen los campos).

- [ ] **Paso 3: implementar** los tipos y los campos en `modelos/reglas.py`, y en `_CAMPOS`:

| Clave | Nombre | Femenino |
|---|---|---|
| `trama_error` | «la trama de la celda con error» | True |
| `color_trama_error` | «el color de la trama de la celda con error» | False |
| `trama_bloqueada` | «la trama de la celda bloqueada» | True |
| `color_trama_bloqueada` | «el color de la trama de la celda bloqueada» | False |
| `trama_pendiente` | «la trama del campo pendiente» | True |
| `color_trama_pendiente` | «el color de la trama del campo pendiente» | False |
| `color_pendiente` | «el color del campo pendiente» | False |

El mensaje sale del genérico `literal_error`, que hoy dice «{Campo} no es válido.» y no
concuerda con «la trama…». En `_motivo`, añadir a `datos` `"valido": "válida" if femenino else
"válido"` y cambiar en `_MOTIVOS_GENERICOS` `literal_error` y `union_tag_invalid` a
`"{Campo} no es {valido}. Elija una de las opciones de la lista."`. Desviación aceptada de la
spec (§3 decía «Una trama no es válida: elija una de la lista.»): así el mensaje dice además
cuál de las tres tramas falla.

- [ ] **Paso 4:** el mismo comando → PASAN; después la suite entera, ruff y mypy.

- [ ] **Paso 5: commit** `Reglas: tramas en la presentación (modelo)`.

---

### Tarea 2: el planificador

**Archivos:**
- Modificar: `backend/servicios/reglas_validacion.py` (`ColumnaPlan`, `_planificar_columna`
  —la función que termina en `return ColumnaPlan(...)`—, docstring del módulo)
- Pruebas: `backend/tests/test_reglas_validacion.py` (la prueba de la línea ~344 que mira
  `color_error`/`color_bloqueada` pasa a mirar los rellenos)

**Interfaces:**
- Consume: los campos de la tarea 1.
- Produce:

```python
@dataclass(frozen=True)
class RellenoPlan:
    tipo: str          # patternType de openpyxl: "solid", "lightUp", …
    color_trama: str   # RRGGBB, sin «#», en mayúscula
    color_fondo: str   # RRGGBB, sin «#», en mayúscula

TRAMAS_EXCEL: dict[str, str]  # nombre de la spec §3 → patternType (18 entradas)

@dataclass(frozen=True)
class ColumnaPlan:
    indice: int
    letra: str
    validacion: ValidacionPlan | None
    formula_error: str | None
    formula_bloqueada: str | None
    formula_pendiente: str | None
    relleno_error: RellenoPlan
    relleno_bloqueada: RellenoPlan
    relleno_pendiente: RellenoPlan | None
```

`formula_pendiente = f"LEN({celda})=0"` (con la `celda` relativa que ya usa la función, p. ej.
`B2`) sólo si `primera.presentacion.trama_pendiente != "ninguna"`; pasa por
`_comprobar_longitud` como las demás. Los rellenos salen siempre de la **primera** regla, con
`_color`.

- [ ] **Paso 1: pruebas que fallan**

```python
def test_rellenos_por_defecto_son_los_de_hoy() -> None:
    col = _col(planificar(...una lista en B...), "B")
    assert col.relleno_error == RellenoPlan("solid", "C00000", "FF9999")
    assert col.relleno_bloqueada == RellenoPlan("solid", "7F7F7F", "D9D9D9")
    assert col.relleno_pendiente is None and col.formula_pendiente is None

def test_rellenos_en_mayuscula() -> None:
    # color_error="#ff0000", color_bloqueada="#aabbcc", trama_error="diagonal_sube_fina",
    # color_trama_error="#00ff00" → relleno_error == RellenoPlan("lightUp", "00FF00", "FF0000"),
    # relleno_bloqueada.color_fondo == "AABBCC"   (sustituye la prueba de la línea ~344)

def test_marca_de_pendiente() -> None:
    # trama_pendiente="gris_12" en una regla de B → formula_pendiente == "LEN(B2)=0",
    # relleno_pendiente == RellenoPlan("gray125", "A6A6A6", "FFFFFF")

def test_pendiente_en_columna_solo_obligatoria() -> None:
    # Una ReglaDependencia efecto="obligatoria_si" en C con trama_pendiente="gris_25":
    # la columna C tiene formula_pendiente == "LEN(C2)=0"

def test_pendiente_es_la_de_la_primera_regla() -> None:
    # Dos reglas en B: la primera sin marca, la segunda con "gris_12" → sin marca.

def test_tabla_de_tramas_completa() -> None:
    assert set(TRAMAS_EXCEL) == set(get_args(Trama))
    assert TRAMAS_EXCEL["gris_12"] == "gray125" and TRAMAS_EXCEL["enrejado_fino"] == "lightTrellis"
```

- [ ] **Paso 2:** `pytest tests/test_reglas_validacion.py -v` → FALLAN.
- [ ] **Paso 3: implementar** lo de *Interfaces* (la tabla, tal cual la de la spec §3).
- [ ] **Paso 4:** `pytest tests/test_reglas_validacion.py -v` → PASAN. `test_escritura_reglas.py`
  fallará hasta la tarea 3 (usa `color_error`): hacer las tareas 2 y 3 en el mismo commit, o
  dejar en `escritura_reglas` el cambio mínimo `_relleno(columna.relleno_error.color_fondo)`
  para mantener la suite en verde. Elegir lo segundo.
- [ ] **Paso 5: commit** `Reglas: el planificador entrega rellenos y la marca de pendiente`.

---

### Tarea 3: la escritura

**Archivos:**
- Modificar: `backend/servicios/escritura_reglas.py` (`_relleno`, `_poner_formato_condicional`)
- Pruebas: `backend/tests/test_escritura_reglas.py`

**Interfaces:**
- Consume: `RellenoPlan`, `ColumnaPlan` de la tarea 2.
- Produce: `_relleno(relleno: RellenoPlan) -> PatternFill`. Con `tipo == "solid"`, exactamente
  `PatternFill(fill_type="solid", start_color="FF"+fondo, end_color="FF"+fondo)`; si no,
  `PatternFill(fill_type=tipo, fgColor="FF"+color_trama, bgColor="FF"+color_fondo)`.
  `_poner_formato_condicional` recorre por columna `(formula_error, relleno_error)`,
  `(formula_bloqueada, relleno_bloqueada)`, `(formula_pendiente, relleno_pendiente)`, saltando
  las de fórmula `None`; el resto (renumerar, previas detrás) no cambia.

- [ ] **Paso 1: pruebas que fallan** (con `_escribir` y `_opciones` del archivo; leer las reglas
  con `load_workbook(...)["Datos"].conditional_formatting` y su `rule.dxf.fill`)

```python
def test_sin_tramas_el_formato_es_el_de_siempre(tmp_path: Path) -> None:
    # Lista en B sin presentación: una sola regla de formato en B (la de error, o las que
    # dé hoy); su dxf.fill.fill_type == "solid" y su color de inicio termina en "FF9999";
    # ninguna regla con fórmula que empiece por "LEN(".

def test_trama_en_el_error(tmp_path: Path) -> None:
    # trama_error="diagonal_sube_fina", color_trama_error="#00FF00": dxf.fill.fill_type ==
    # "lightUp", fgColor.rgb termina en "00FF00", bgColor.rgb termina en "FF9999".

def test_marca_de_pendiente_al_final(tmp_path: Path) -> None:
    # Regla con dependencia en C y trama_pendiente="gris_12": las reglas de C, por prioridad,
    # son error, bloqueada, pendiente ("LEN(C2)=0"), todas stopIfTrue, y la de pendiente con
    # fill_type "gray125".

def test_bloqueada_tapa_a_la_pendiente(tmp_path: Path) -> None:
    # Misma columna: la prioridad de la bloqueada es menor (va antes) que la de pendiente y
    # ambas stopIfTrue.

def test_tramas_por_delante_del_formato_previo(tmp_path: Path) -> None:
    # Como test_formato_condicional_por_delante (línea ~189) pero con marca de pendiente: las
    # tres nuevas tienen las prioridades 1..n y las previas siguen detrás, sin repetir ninguna.
```

- [ ] **Paso 2:** `pytest tests/test_escritura_reglas.py -v` → FALLAN las nuevas.
- [ ] **Paso 3: implementar** `_relleno` y el recorrido de *Interfaces*.
- [ ] **Paso 4:** `pytest tests/test_escritura_reglas.py tests/test_reglas_validacion.py -v` →
  PASAN; suite entera, ruff, mypy.
- [ ] **Paso 5: commit** `Reglas: tramas en el formato condicional`.

---

### Tarea 4: la API y Separar, de punta a punta

**Archivos:**
- Pruebas: `backend/tests/test_api_reglas.py`, `backend/tests/test_api_consolidacion.py`
- (Código sólo si una prueba lo pide; no se espera.)

- [ ] **Paso 1: pruebas** (copiar el recorrido de la descarga `.xlsx` y el de separar con reglas
  que ya existen en cada archivo)

```python
def test_descarga_con_tramas(...) -> None:
    # Presentación con trama_error="cuadricula_fina" y trama_pendiente="gris_6": el .xlsx
    # descargado tiene en la columna una regla con fill_type "lightGrid" y otra "LEN(..)=0"
    # con "gray0625".

def test_trama_invalida_da_400(...) -> None:
    # trama_pendiente="nada": 400 CONFIGURACION_INVALIDA, el mensaje contiene
    # "La trama del campo pendiente no es válid" y no contiene "nada".

def test_separar_con_reglas_lleva_las_tramas(...) -> None:  # en test_api_consolidacion.py
    # Separar con una regla con trama_pendiente="gris_12": en cada .xlsx del .zip la columna
    # tiene la regla "LEN(..)=0" con fill_type "gray125".
```

- [ ] **Paso 2:** `pytest tests/test_api_reglas.py tests/test_api_consolidacion.py -k "trama" -v` → PASAN (si alguna falla, es una falla real de las tareas 1-3: arreglarla ahí).
- [ ] **Paso 3: commit** `Reglas: pruebas de las tramas por la API y en Separar`.

---

### Tarea 5: la interfaz

**Archivos:**
- Modificar: `frontend/src/tipos/reglas.ts` (`Presentacion`, `PRESENTACION_INICIAL`; tipos
  `Trama`, `TramaPendiente` y `NOMBRES_TRAMA`)
- Crear: `frontend/src/componentes/reglas/ElegirRelleno.tsx`
- Modificar: `frontend/src/componentes/reglas/EditorPresentacion.tsx`

**Interfaces:**
- `tipos/reglas.ts`: `type Trama` y `type TramaPendiente` (los mismos 18 + `"ninguna"`); los
  siete campos con los valores por defecto del servidor; `NOMBRES_TRAMA: Record<TramaPendiente,
  string>`, en el orden de la tabla de la spec, con «Sin marca», «Sólido», «Gris 75 %»,
  «Gris 50 %», «Gris 25 %», «Gris 12,5 %», «Gris 6,25 %», «Horizontal gruesa», «Vertical
  gruesa», «Diagonal hacia abajo gruesa», «Diagonal hacia arriba gruesa», «Cuadrícula gruesa»,
  «Enrejado grueso», «Horizontal fina», «Vertical fina», «Diagonal hacia abajo fina», «Diagonal
  hacia arriba fina», «Cuadrícula fina», «Enrejado fino».
- `ElegirRelleno` (export default), props:

```ts
interface Props {
  etiqueta: string;             // «Celda con error», …
  trama: TramaPendiente;
  colorTrama: string;           // #RRGGBB
  colorFondo: string;           // #RRGGBB
  permitirNinguna?: boolean;    // sólo la pendiente
  onCambiar: (cambio: { trama: TramaPendiente; colorTrama: string; colorFondo: string }) => void;
}
```

  Un `<select>` con `NOMBRES_TRAMA` (sin «Sin marca» si no `permitirNinguna`), dos `<input
  type="color">` con `aria-label` propio (el de la trama oculto con «Sólido», los dos ocultos con
  «Sin marca») y la muestra: `<svg width="40" height="24" aria-hidden="true">` con un `<pattern>`
  de 4×4 u 8×8 por trama (id único con `useId()`) y un `<rect>` de fondo; misma clase de borde
  que los selectores de color de hoy.
- `EditorPresentacion`: tres `ElegirRelleno` en el lugar de los dos `<label>` de color: «Celda
  con error» (`trama_error`…), «Celda que no se debe llenar» (sólo con `conColorBloqueada`) y
  «Campo pendiente (mientras esté vacío)» con `permitirNinguna`. Al elegir una trama de
  pendiente se usa la que se eligió con los colores que ya tiene (por defecto, gris sobre
  blanco); se simplifica así el «toma `gris_12`» de la spec §6, porque la lista ya obliga a
  elegir una trama concreta. El aviso de `coloresIgnorados`: «Los colores y tramas de la columna
  son los de su primera regla: éstos no se usarán.»

- [ ] **Paso 1:** `npm run verificar` y `npm run build` desde `frontend/` → verdes.
- [ ] **Paso 2: comprobar en el navegador** (preview de `iniciar.bat` o el que haya en
  `.claude/launch.json`): en «Poner reglas de captura», abrir la presentación de una regla, elegir
  tramas en los tres, ver que la muestra cambia, que «Sólido» oculta el color de la trama, que
  «Sin marca» oculta los dos, y descargar: el `.xlsx` lleva las tramas (abrirlo con openpyxl en un
  script del scratchpad). Sin errores en la consola ni violaciones de la CSP.
- [ ] **Paso 3: commit** `Reglas: elegir la trama en el editor`.

---

### Tarea 6: comprobación con Excel real (a mano)

**Archivos:**
- Modificar: `backend/tests/excel_real/casos_reglas.py`, `backend/tests/excel_real/comprobar_reglas.ps1`

**Interfaces:**
- `caso(...)` admite `trama: int | None` y `color_trama: str | None` (claves `espera_trama`,
  `espera_color_trama` del JSON).
- `comprobar_reglas.ps1`: si el caso trae `espera_trama`, compara con
  `$celda.DisplayFormat.Interior.Pattern`, y `espera_color_trama` con
  `DisplayFormat.Interior.PatternColor` (con `ConvertTo-ColorHex`).

- [ ] **Paso 1:** un libro nuevo en `main()` con: error con `diagonal_sube_fina` (color de
  trama `#00B050`), bloqueada con `gris_25`, pendiente con `gris_12`. Casos: celda con error
  (trama 14, `xlPatternLightUp`), celda bloqueada vacía (−4124, `xlPatternGray25`), celda
  pendiente vacía (17, `xlPatternGray16`), la misma con un valor válido (sin color:
  `SIN_COLOR`), obligatoria vacía (el error tapa a la pendiente). Los números de `XlPattern`
  salen de la documentación de Excel; si Excel da otro en `gris_12`, lo que se corrige es el
  caso, no el código.
- [ ] **Paso 2:** `python -m py_compile tests/excel_real/casos_reglas.py` y ruff/mypy.
- [ ] **Paso 3: lo lanza la persona usuaria** (necesita Excel; README «comprobar las reglas con
  Excel»): `casos_reglas.py` y luego `comprobar_reglas.ps1`. Si Excel intercambia el color de la
  trama y el de fondo en el formato condicional (riesgo de la spec §5), se corrige `_relleno` y
  su prueba, y se escribe en CLAUDE.md.
- [ ] **Paso 4: commit** `Reglas: casos de tramas para Excel real`.

---

### Tarea 7: documentación

**Archivos:** `CLAUDE.md`, `README.md`

- [ ] **Paso 1:** CLAUDE.md, «Decisiones ya tomadas»: fila «Reglas: tramas en el formato
  condicional (error → bloqueada → pendiente)» con: formato condicional y no estilo fijo (no pisa
  el relleno del original y la pendiente desaparece al llenar), `LEN` y no `ISBLANK`, valores por
  defecto que no cambian lo de antes, la presentación de la primera regla, y el resultado de la
  tarea 6 (o «sin comprobar con Excel» si aún no se lanzó).
- [ ] **Paso 2:** README, «Poner reglas de captura»: un párrafo de la opción nueva.
- [ ] **Paso 3:** recontar las pruebas (`pytest --co -q`) y poner las cifras de
  `test_reglas_validacion.py`, `test_escritura_reglas.py`, `test_configuraciones.py`,
  `test_api_reglas.py`, `test_api_consolidacion.py` y el total en las dos tablas (CLAUDE.md y
  README), y añadir a sus «Qué cubre» lo de las tramas.
- [ ] **Paso 4:** pytest, ruff, mypy, `npm run verificar`; commit `Documentación de las tramas`.

# Plan: «Revisar un archivo»

> **Para quien lo ejecute:** SUBSKILL OBLIGATORIA: superpowers:subagent-driven-development o
> superpowers:executing-plans, tarea por tarea. Los pasos llevan casilla (`- [ ]`).

**Objetivo:** un trabajo nuevo que señala las celdas mal capturadas de un padrón y las devuelve marcadas.

**Arquitectura:** dos servicios sin FastAPI: `claves_oficiales.py` (una clave o un nombre, en Python puro) y
`revision_archivo.py` (columnas enteras, con polars y sobre valores únicos). Una tarea en segundo plano deja
una tabla de problemas y la huella del archivo; de ahí salen el resumen, la lista y las descargas, con
`lanzar_generacion`. El asistente sigue al de Limpiar.

**Tecnología:** FastAPI, pydantic, polars, openpyxl; React y TypeScript. Ninguna dependencia nueva.

**Especificación:** [2026-12-23-revisar-archivo-design.md](../specs/2026-12-23-revisar-archivo-design.md). Manda ella.

## Condiciones de todo el plan

* Todo en español; los mensajes, para personal no técnico: qué pasó y qué hacer.
* Repositorio público: las claves de las pruebas son inventadas o los ejemplos públicos de las fuentes
  (`BOXW310820HNERXN09`, `GODE561231GR8`, `XAXX010101000`, `XEXX010101000`).
* `servicios/` no importa FastAPI. La configuración, sólo en `config.py`. El trabajo de CPU de una ruta, en
  `asyncio.to_thread`.
* Los registros y el de actividad llevan cifras: nunca valores, columnas ni motivos.
* Antes de cada commit: pytest, ruff (check y format) y mypy en verde; con interfaz, además
  `npm run verificar` y `npm run build`. Commits locales: ni unir ni subir sin que se pida.
* El trabajo se llama `revisar` en todas partes (`TRABAJOS`, `TrabajoRanuras`, `Tarea`, `App.tsx`).

## Puntos de atención

1. **Un dato correcto señalado como error** (CURP con `X` de sexo, nacida en el extranjero, RFC de empresa con
   `&`, fecha de Excel de verdad, teléfono con +52): nunca (tareas 1 y 2).
2. **Columnas que Excel guarda como número** (código postal, teléfono): `83000` no es `83000.0`, y `1000` es un
   código postal de cuatro cifras, por confirmar (tarea 2).
3. **La `M` de la columna de sexo** cuando no se puede saber qué significa: no se compara y se avisa (tarea 3).
4. **Otro archivo subido entre revisar y descargar**, también justo al pedirlo: 409 o tarea caducada, nunca
   una copia con otras celdas marcadas (tareas 5 y 6).
5. **Todo mal**: una columna equivocada da un problema por fila, y con varias la lista no cabe en Excel. Sale
   recortada y lo dice (tarea 6).

---

### Tarea 1: Una clave y un nombre

**Archivos:** crear `backend/servicios/claves_oficiales.py` y `backend/tests/test_claves_oficiales.py`.

**Produce** (las claves llegan ya en mayúsculas y sin espacios en los extremos):

```python
ENTIDADES: frozenset[str]  # las 32, con DF, y NE
def motivos_curp(clave: str, hoy: dt.date) -> list[str]
def motivos_rfc(clave: str) -> list[str]
def nacimiento_de_curp(clave: str) -> dt.date | None
def letras_del_nombre(nombre: str, paterno: str, materno: str) -> str  # 7: posiciones 1-4 y 14-16
def nombre_cuadra(curp: str, nombre: str, paterno: str, materno: str) -> bool
def nombre_junto_cuadra(curp: str, completo: str) -> bool | None  # None: una sola palabra
```

Motivos: `curp_longitud`, `curp_estructura`, `curp_fecha`, `curp_futura`, `curp_entidad`,
`curp_entidad_desconocida` (`XX`), `curp_homonimia`, `curp_digito`; `rfc_longitud`, `rfc_estructura`, `rfc_fecha`,
`rfc_generico`, `rfc_separadores`, `rfc_digito`.

- [ ] **Paso 1: prueba que falla.** Casos parametrizados:

```python
BUENA = "BOXW310820HNERXN09"
assert motivos_curp(BUENA, HOY) == []
assert motivos_curp(BUENA[:-1] + "8", HOY) == ["curp_digito"]
assert motivos_curp(BUENA[:-1], HOY) == ["curp_longitud"]
assert motivos_curp("BOXW311320HNERXN09", HOY) == ["curp_fecha"]      # mes 13
assert motivos_curp("BOXW310820HZZRXN09", HOY)[0] == "curp_entidad"
assert "curp_estructura" in motivos_curp("B0XW310820HNERXN09", HOY)   # un cero por una O
assert motivos_curp(con_digito("BOXW310820XNERXN0"), HOY) == []       # sexo X
assert motivos_curp(con_digito("BOXW300820HNERXNA"), HOY) == ["curp_futura"]  # letra: 2030
assert motivos_curp(con_digito("BOXW010820HNERXNK"), HOY) == ["curp_homonimia"]
assert nacimiento_de_curp(BUENA) == dt.date(1931, 8, 20)
assert motivos_rfc("GODE561231GR8") == []
assert motivos_rfc("GODE561231GR7") == ["rfc_digito"]
assert motivos_rfc("GODE-561231-GR8") == ["rfc_separadores"]
assert motivos_rfc("GODE560231GR8") == ["rfc_fecha"]                  # 31 de febrero
assert motivos_rfc("XAXX010101000") == ["rfc_generico"]
assert motivos_rfc(rfc_con_digito("Ñ&A000229AB")) == []               # empresa; 2000 fue bisiesto
```

`con_digito` y `rfc_con_digito` son ayudantes de la prueba con la fórmula escrita aparte. `letras_del_nombre`, con
los ejemplos de las reglas de RENAPO (nombre, paterno, materno → 1 a 4 o 14 a 16):

| Nombre | Paterno | Materno | Letras |
|---|---|---|---|
| ALBERTO | ÑANDO | RODRIGUEZ | XARA |
| LUCERO BEATRIZ ALONDRA | PEREZ | GARCIA | PEGL, RRC |
| MARIA LUISA | PEREZ | HERNANDEZ | PEHL |
| MA. GUADALUPE | ESTRADA | LOPEZ | EALG |
| JUAN JOSE | D/AMICO | ALVAREZ | DXAJ |
| DALIA | ARGÜELLO | PEREZ | AUPD |
| CARLOS | MC GREGOR | LOPEZ | GELC |
| VAN ROB | PEREZ | GALEAZI | PEGR |
| ANDRES | ICH | RODRIGUEZ | IXRA |
| YAZBEK | SMRZ | JAROSVAL | SXJY |
| JULIO TOMAS | GARDUÑO | | GAXJ |
| JUAN | | | XXXJ |
| ALBERTO | OÑATE | RODRIGUEZ | XDL |
| MANUEL | PEDROZA | UEIA | DXN |
| MA. DE LOS ANGELES | MORENO | SANCHEZ | RNN |
| JUAN JOSE | O’HARA | ALVAREZ | XLN |

Cuatro ejemplos del documento oficial contradicen su propia regla (`J RICARDO` → M, `JUAN ANGEL` → A, y las
consonantes de `MARIA JOSE` y `JOSE MARIA`): no se usan, y un comentario lo dice.

`nombre_cuadra` acepta `X` en la segunda posición (`PXDO`). `nombre_junto_cuadra`: los dos órdenes, un apellido
compuesto (`DE LAS LOMAS`), con coma, uno que no cuadra → `False`, `ANA` → `None`.

- [ ] **Paso 2:** `pytest tests/test_claves_oficiales.py -q` → falla: el módulo no existe.
- [ ] **Paso 3: implementar.** Las tres partes del nombre se calculan aparte y con `lru_cache`; los cortes de
  `nombre_junto_cuadra` empiezan por los corrientes (dos últimas palabras, o dos primeras, como apellidos).
- [ ] **Paso 4:** pasa. **Paso 5:** commit «Revisar: CURP, RFC y nombre».

### Tarea 2: Revisar columnas

**Archivos:** crear `backend/servicios/revision_archivo.py` y `backend/tests/test_revision_archivo.py`; en
`config.py`, `max_columnas_revision: int = 50`.

**Produce:**

```python
TipoRevision = Literal["curp", "rfc", "fecha", "correo", "telefono", "cp"]
Nivel = Literal["error", "confirmar"]

@dataclass(frozen=True)
class ColumnaARevisar:
    nombre: str
    revision: TipoRevision | None = None
    obligatoria: bool = False
    sin_repetir: bool = False
    desde: dt.date | None = None
    hasta: dt.date | None = None
    permitir_futuras: bool = False

@dataclass
class ResultadoRevision:
    problemas: pl.DataFrame  # fila (UInt32, desde 0), columna, otra_columna, nivel, motivo, detalle
    filas: int
    columnas: list[str]
    avisos: list[str]
    huella: tuple[object, ...] = ()

NIVEL_DE: Mapping[str, Nivel]  # todos los motivos
def validar(columnas, comparacion, existentes: Sequence[str]) -> None  # ConfiguracionInvalida / ColumnaInexistente
def revisar(datos, columnas, comparacion, hoy, progreso=None) -> ResultadoRevision
def explicar(motivo: str, detalle: str, otra_columna: str | None) -> str
```

Motivos nuevos: `fecha_ilegible`, `fecha_futura`, `fecha_fuera`, `fecha_ano_corto`, `correo`, `telefono`,
`telefono_varios`, `telefono_extension`, `telefono_iguales`, `cp`, `cp_corto`, `vacia`, `repetida`. Orden de los
problemas: por fila y, dentro, por la columna en el archivo.

- [ ] **Paso 1: pruebas que fallan.** Un ayudante `motivos(valores, **opciones) -> list[list[str]]`, uno por fila:

```python
def test_fechas():  # HOY = 2026-12-23
    assert motivos(["31/02/2020", "03/25/2020", "24/12/2026", "23/12/2026", "01/01/1899", "05/03/21", "S/D", None],
                   revision="fecha", desde=date(1900, 1, 1)) == [
        ["fecha_ilegible"], ["fecha_ilegible"], ["fecha_futura"], [], ["fecha_fuera"], ["fecha_ano_corto"], [], []]
def test_fecha_de_excel_vale()          # columna pl.Date y pl.Datetime
def test_futuras_permitidas()
def test_telefonos():
    # 6621234567, 662-123-45-67, (662) 123 4567, +52 662 123 4567, 5216621234567 → []
    # 662123456 → telefono; «6621234567 / 6627654321» → telefono_varios
    # «6621234567 ext. 12» → telefono_extension; 0000000000 → telefono_iguales
def test_cp():      # "83000" y 83000 → []; "1000" y 1000 → cp_corto; "830000", "8300A", "00000" → cp
def test_correos(): # a@b.mx → []; "a@b", "a b@c.mx", "a@@b.mx", "a@b.mx, c@d.mx", "@b.mx" → correo
def test_obligatoria_cuenta_los_rellenos()  # "", None, "S/D", "-" → vacia
def test_repetidas():
    # "a1", " A1 ", "b" → las dos primeras; detalle «3» y «2»: filas de Excel de las otras
    # con 25 iguales, 20 filas y «y 4 más»; las vacías no se repiten
def test_varias_marcas_en_una_celda()       # curp mal escrita y repetida: dos problemas
def test_minusculas_y_espacios()            # la CURP buena en minúsculas y con espacios → []
def test_validar()  # nada que revisar, columna repetida, inexistente, desde > hasta, 51 columnas
def test_cada_motivo_tiene_nivel_y_texto()  # NIVEL_DE y explicar cubren los mismos códigos
def test_cancelar()                         # progreso que lanza TareaCancelada
```

- [ ] **Paso 2:** fallan por el módulo. **Paso 3: implementar.** `a_texto` para el texto, `sin_dato` para los
  huecos, `fechas_de` para las fechas; por valores únicos y luego `join`. **Paso 4:** pasan.
- [ ] **Paso 5:** commit «Revisar: las revisiones por columna».

### Tarea 3: La CURP contra la fila

**Archivos:** los de la tarea 2.

**Produce:**

```python
@dataclass(frozen=True)
class Comparacion:
    curp: str
    nacimiento: str | None = None
    sexo: str | None = None
    rfc: str | None = None
    nombre: str | None = None
    paterno: str | None = None
    materno: str | None = None
```

`revisar(..., comparacion)` añade `no_es_nacimiento` y `no_es_sexo` (error), `no_es_rfc` y `no_es_nombre` (por
confirmar), con `otra_columna`. `validar` exige que las columnas existan y sean distintas, al menos una aparte de la
CURP, y `nombre` si hay `paterno` o `materno`.

- [ ] **Paso 1: pruebas que fallan.** Nacimiento que coincide y que no, con el siglo de la posición 17; sexo con
  `H/M`, con `F/M`, con palabras, con sólo `M` y con `H`, `F` y `M` (no se comparan las `M` y sale un aviso); `X` no
  se compara; RFC de persona distinto, igual y de empresa; nombre en una y en tres columnas; una CURP con error de
  estructura no se compara, pero con `curp_digito` sí; un dato ilegible no da problema; la columna de la CURP puede
  no estar entre las revisadas.
- [ ] **Paso 2:** fallan. **Paso 3:** implementar sobre combinaciones únicas, con progreso cada 5 000.
  **Paso 4:** pasan. **Paso 5:** commit «Revisar: la CURP contra los datos de su fila».

### Tarea 4: Lo que se propone

**Produce:** `proponer(datos: pl.DataFrame) -> tuple[list[ColumnaARevisar], Comparacion | None]`, una entrada por
columna del archivo, en su orden (`revision=None` si no se propone nada).

- [ ] **Paso 1: pruebas que fallan.** Por nombre: `CURP`, `R.F.C.`, `Fecha de Nacimiento`, `Teléfono`, `Celular`,
  `C.P.`, `Código Postal`, `Correo electrónico`, `E-mail`; no proponen nada `Descripción`, `Tel_responsable_nombre`,
  `CPU` ni `Fechado por`. `Vigencia` permite futuras. Toda fecha lleva `desde` 01/01/1900. Por contenido:
  una columna `CLAVE` con 80 % de CURP bien formadas; con 79 %, no. Un número de 10 dígitos en `FOLIO`, no. Sólo
  la CURP lleva `sin_repetir`. La comparación: con `NOMBRE`, `PRIMER APELLIDO`, `SEGUNDO APELLIDO`, `SEXO`, `RFC` y
  `FECHA NACIMIENTO`; con `NOMBRE COMPLETO`; dos columnas `CURP` (`CURP` y `CURP TUTOR`) → la primera; sin CURP o
  sin nada que comparar → `None`. Una fecha que no es de nacimiento no se usa. Más de 50 columnas revisables:
  sólo se proponen las 50 primeras.
- [ ] **Pasos 2 a 4:** falla, implementar, pasa. **Paso 5:** commit «Revisar: propuesta por columna».

### Tarea 5: API de la revisión

**Archivos:** crear `backend/modelos/revision.py`, `backend/rutas/revision.py`, `backend/tests/test_api_revision_archivo.py`;
modificar `main.py`, `modelos/archivos.py` (`TrabajoRanuras`), `servicios/actividad.py` (`TRABAJOS`; `errores` y
`por_confirmar` en `_TRABAJO` y `_CIFRAS`), `tests/test_api_actividad_apuntes.py`, `tests/test_api_acceso.py`.

**Produce**, en `/sesion/{id}/revision`:

* `GET /columnas` → `{columnas: [{nombre, ejemplos, revision, obligatoria, sin_repetir, desde, hasta,
  permitir_futuras}], comparacion | null, copia: bool, motivo_sin_copia: str | null}`
* `POST` con `SolicitudRevision {columnas: [...], comparacion | null}` → 202 `RespuestaLanzamientoTarea`
* `GET /{tarea}/progreso`, `DELETE /{tarea}`
* `GET /{tarea}/resumen` → `{filas, filas_con_problema, errores, por_confirmar, avisos, columnas: [{nombre,
  errores, por_confirmar}], motivos: [{motivo, texto, nivel, cuantos}]}`
* `POST /{tarea}/problemas` con `{nivel?, columna?, motivo?, limite ≤ 200, desplazamiento}` → `{total, filas: [{fila,
  columna, otra_columna, valor, nivel, motivo, texto}]}` (`fila`, la de Excel)

- [ ] **Paso 1: pruebas que fallan.** Recorrido entero con un CSV y un `.xlsx`; cada filtro y el paginado; sin nada
  que revisar, columna inexistente, repetida y rango al revés → 400 con mensaje propio; `desde` mal escrito →
  422; tarea ajena → 404; antes de acabar → 409; otro archivo subido después → 409 `RESULTADO_CADUCADO` en resumen y
  problemas; una sesión ajena → 404; el apunte lleva `columnas`, `errores` y `por_confirmar` y ni un valor ni
  un nombre de columna; sin poder apuntar, 503 y no se lanza; un valor que empieza por `=` llega tal cual en JSON.
- [ ] **Pasos 2 a 4:** falla, implementar (huella con `huella_parquets`, tomada antes de leer; peso `LIGERO`),
  pasa. **Paso 5:** commit «Revisar: la API de la revisión».

### Tarea 6: Las descargas

**Archivos:** `servicios/escritura_base.py` (`escribir_revision_marcada`), `servicios/revision_archivo.py`,
`rutas/revision.py`, `tests/test_escritura_revision.py`, `tests/test_api_revision_archivo.py`.

**Produce:**

```python
def tablas_del_informe(datos, resultado, max_filas) -> tuple[pl.DataFrame, pl.DataFrame]  # problemas, resumen
def escribir_revision_marcada(ruta_origen, hoja_activa, columnas, problemas, tablas, destino, max_comentarios) -> Path
```

y `POST /{tarea}/salida` con `{formato: "copia" | "lista"}` más `/salida/{generacion}/progreso` y `/resultado`.

- [ ] **Paso 1: pruebas que fallan.** Copia: rojo y amarillo en su celda, y rojo si hay de los dos; la celda de
  `otra_columna` también; comentario con el motivo; el que ya había se respeta; por encima del máximo, sólo
  color; fórmulas, anchos, validaciones y otras hojas intactas; con una hoja «Problemas» ya en el libro, «Problemas (2)»;
  cabeceras que no corresponden → aborta sin dejar archivo; el original no cambia. Lista: columnas de la
  especificación, fórmula escapada, recorte a `max_filas` dicho en el resumen. API: `copia` de un `.csv` o un
  `.xls` → 400; libro de más de `max_celdas_formato` → 400 y `motivo_sin_copia` ya lo decía; sin problemas → 400;
  archivo cambiado justo al pedirla (como en `test_otro_archivo_subido_mientras_se_depura`) → `RESULTADO_CADUCADO`;
  peso y exclusiva de la copia.
- [ ] **Pasos 2 a 4:** falla, implementar, pasa. La copia abre y guarda como `escribir_version_marcada`: lo común
  (abrir, comprobar la hoja, restaurar x14, hilos y vínculos) se comparte sólo si no cambia aquélla.
- [ ] **Paso 5:** commit «Revisar: copia marcada y lista de problemas».

### Tarea 7: Configuración guardada

**Archivos:** `modelos/configuracion.py` (`ConfiguracionRevisar`, `Tarea`), `servicios/configuraciones.py`,
`tests/test_configuraciones.py`.

**Produce:** sección `revisar: {columnas: [ColumnaRevisionEntrada], comparacion | null}`. Campos que se resuelven:
`columnas` con índice, y `comparacion.curp`, `comparacion.nacimiento`…; `opciones.columnas` sin el nombre.

- [ ] **Paso 1: pruebas que fallan.** Ida y vuelta, columna ausente y parecida, comparación parcial, rango al
  revés, columna repetida, y una configuración de otra tarea con su mensaje.
- [ ] **Pasos 2 a 4** y **paso 5:** commit «Revisar: configuración guardada».

### Tarea 8: Estado de la interfaz

**Archivos:** crear `frontend/src/tipos/revision.ts`, `frontend/src/estado/revisar.ts`; modificar `servicios/api.ts`
(`apiRevision`), `tipos/api.ts`, `tipos/configuracion.ts`, `tipos/actividad.ts`.

**Produce:** `EstadoRevisar`, `reductor`, `estadoInicial`, `puedeAvanzar`, `peticion`, `enMarcha`,
`construirConfiguracion`, `nombreConfiguracion`, con las formas de `estado/limpiar.ts`.

- [ ] **Paso 1:** guion de comprobación con esbuild y node (fuera del repositorio), que falla: la propuesta se
  aplica al llegar las columnas, pero no pisa una configuración cargada; tocar una columna le quita «Propuesta»;
  cambiar archivo, hoja, columna o comparación descarta el resultado; el progreso de otra tarea se ignora; sin
  nada elegido no se avanza; quitar la revisión CURP de una columna no quita la comparación; una
  sugerida de la configuración hay que confirmarla.
- [ ] **Pasos 2 a 4:** implementar hasta que pase, con `npm run verificar`. El commit va con la tarea 9.

### Tarea 9: Pantalla

**Archivos:** crear `frontend/src/revisar/{AsistenteRevisar,PasoArchivoRevisar,PasoQueRevisar,PasoProblemas}.tsx`;
modificar `App.tsx` (tarjeta, pestaña, «Descargar y terminar»), los textos de `scripts/iniciar.bat` e
`iniciar.sh`.

- [ ] **Paso 1:** arnés con Edge sin ventana y `fetch` simulado, que falla: respuesta vieja de otro filtro que llega
  tarde, «Ver más», dos clics en «Revisar», lista vacía, veredicto con cero, uno y varios.
- [ ] **Paso 2:** implementar según el apartado 7 de la especificación. La lista usa `useVistaPorPartes` y las
  descargas `useGeneracion`; `despachar` estable en los efectos.
- [ ] **Paso 3:** `npm run verificar` y `npm run build`; en el navegador, con archivos inventados: `.xlsx` y `.csv`, la
  propuesta, los filtros, las dos descargas, recargar, configuración, terminar sin descargar, 375 px y teclado.
- [ ] **Paso 4:** commit «Revisar: asistente».

### Tarea 10: Medición y documentación

- [ ] `tests/benchmark.py --revisar`: 100 000 filas y 10 columnas revisadas, con comparación y nombre junto. Metas:
  la revisión, menos de 5 s; la lista `.xlsx`, menos de 2 s; resumen y página, menos de 0,3 s. La copia, sólo se
  anota. Si no se cumple, se busca la causa antes de tocar la meta.
- [ ] README (tabla, índice, apartado, medición, pruebas y su cifra), `estructura.md` (nueve trabajos), `decisiones.md`
  (niveles, dígito por confirmar, `M` ambigua, sin catálogo de altisonantes, sin consulta externa) y su cuenta en
  `CLAUDE.md`, `rendimiento.md`. `seguridad.md`: repasar la lista entera para las rutas nuevas.
- [ ] Verificación completa y commit «Revisar: medición y documentación».

## Al terminar

* `git grep -nE '[A-Z]{4}[0-9]{6}[HMX][A-Z]{5}[0-9A-Z][0-9]'`: sólo salen claves inventadas o de las fuentes.
* Una sesión con usuarios activados: otra persona no ve la tarea ni la descarga.
* Revisión independiente de toda la rama y una pasada de arreglos.

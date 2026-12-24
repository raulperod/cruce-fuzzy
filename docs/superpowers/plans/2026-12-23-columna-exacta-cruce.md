# Columna exacta en «Cruzar dos archivos»: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objetivo:** que un cruce pueda exigir, además del parecido, que otra columna coincida exacta, para no
confundir homónimos.

**Arquitectura:** `clave_exacta` da el texto comparable de cada valor; `ejecutar_cruce` agrupa las filas
por esa clave y compara los nombres sólo dentro de cada grupo; la API valida, prevé las comparaciones y
explica en la vista previa por qué una fila no cruzó. Sin columna exacta se sigue el camino de hoy.

**Tecnologías:** Python 3.13, polars, numpy, rapidfuzz, FastAPI, pydantic; React + TypeScript.

**Spec:** `docs/superpowers/specs/2026-12-23-columna-exacta-cruce-design.md`

## Restricciones globales

* Todo en español (CLAUDE.md, «Idioma»); los errores dicen qué pasó y qué hacer.
* Sin columna exacta, la tabla del resultado es idéntica a la de hoy.
* Las dos columnas exactas o ninguna.
* `canonizar_par` y `_texto_a_fecha` no cambian: los usan Comparar y Consolidar.
* Ningún registro (servidor ni actividad) lleva nombres de columna ni valores.
* `servicios/` no importa nada de FastAPI. Sin dependencias nuevas.
* El archivo descargado no cambia.
* Datos ficticios en las pruebas: el repositorio es público.
* Antes de cada commit, desde `backend/`: `.venv\Scripts\python.exe -m pytest`, `ruff check .`,
  `ruff format --check .` y `mypy .`; si se tocó la interfaz, `npm run verificar` y `npm run build` desde
  `frontend/`. Los commits son locales: no se sube ni se une nada sin que se pida.

## Puntos de atención

1. **El mismo nombre en dos fechas:** el orden de aparición de los textos en todo B no es el de cada
   grupo; en un empate tiene que ganar la primera fila **del grupo** (tarea 2).
2. **Volver a subir B sin la columna exacta** con el resultado abierto: la vista previa responde 200, sin
   motivo, no un error interno (tarea 4).
3. **Columna exacta casi única (un folio):** decenas de miles de grupos de una fila; el progreso no se
   informa una vez por grupo (tarea 2) y se mide (tarea 7).
4. **Años de dos cifras:** «05/03/80» es igual a «05/03/80» pero no a «05/03/1980»; no se adivina el siglo
   y no falla (tarea 1).
5. **Resultado viejo con columnas nuevas:** hoy, cambiar una columna del paso 2 no descarta el resultado
   y se podría guardar una configuración que no corresponde a él (tarea 6).

---

### Tarea 1: `clave_exacta`

**Archivos:** `backend/servicios/normalizacion.py`; pruebas en `backend/tests/test_normalizacion.py`.

**Interfaces — produce:** `clave_exacta(serie: pl.Series) -> pl.Series`: texto, misma longitud, sin nulos;
`""` es «sin dato».

- [ ] **Paso 1: pruebas que fallan**

```python
@pytest.mark.parametrize(
    ("valores", "esperado"),
    [
        ([dt.date(1980, 3, 5), None], ["1980-03-05", ""]),
        ([dt.datetime(1980, 3, 5), dt.datetime(1980, 3, 5, 9)], ["1980-03-05", "1980-03-05 09:00:00"]),
        (["05/03/1980", "1980-03-05", "05-03-1980", "1980-03-05 00:00:00"], ["1980-03-05"] * 4),
        # Una celda ilegible no estropea las demás.
        (["05/03/1980", "S/D", "30/02/1980"], ["1980-03-05", "s/d", "30/02/1980"]),
        ([5.0, 5.5, None], ["5", "5.5", ""]),
        (["  AbC ", "007", "   ", None, "Ñandú"], ["abc", "007", "", "", "ñandú"]),
    ],
)
def test_clave_exacta(valores: list[Any], esperado: list[str]) -> None:
    assert clave_exacta(pl.Series(valores)).to_list() == esperado


def test_clave_exacta_no_adivina_el_siglo() -> None:
    corta, igual, larga = clave_exacta(pl.Series(["05/03/80", "05/03/80", "05/03/1980"])).to_list()
    assert corta == igual != larga


def test_clave_exacta_vacia() -> None:
    assert clave_exacta(pl.Series([], dtype=pl.String)).to_list() == []
```

- [ ] **Paso 2:** `.venv\Scripts\python.exe -m pytest tests/test_normalizacion.py -q` falla por no poder
  importar `clave_exacta`.
- [ ] **Paso 3: implementar.** Fechas y decimales, con `a_texto_canonico`. En texto: espacios de los
  extremos fuera, se prueban `_FORMATOS_FECHA` y `_FORMATOS_FECHA_HORA` con `strict=False`, y el valor que
  no encaja en ninguno queda en minúsculas. Las candidatas que hoy arma `_texto_a_fecha` salen a una
  función común, `_leer_fechas(texto: pl.Series) -> pl.Series`, que usan las dos; `_texto_a_fecha`
  conserva su resultado.
- [ ] **Paso 4:** la misma orden pasa, también las pruebas anteriores de `canonizar_par`.
- [ ] **Paso 5: commit** `Cruzar: clave_exacta, el dato exacto comparable valor a valor`.

---

### Tarea 2: el motor

**Archivos:** `backend/servicios/cruce_fuzzy.py`, `backend/servicios/duplicados.py`; pruebas en
`backend/tests/test_cruce_fuzzy.py`.

**Interfaces — consume:** `clave_exacta`. **Produce:**

* `ejecutar_cruce(serie_a, serie_b, config=None, progreso=None, *, exacta_a: pl.Series | None = None, exacta_b: pl.Series | None = None, hilos_por_bloque=todos_los_nucleos) -> ResultadoCruce`
* `hilos_segun_celdas(filas: int, columnas: int, hilos_por_bloque: Callable[[], int]) -> int`: es
  `duplicados._hilos`, mudada; `duplicados.py` la importa.
* `EstadisticasCruce.sin_exacta_a: int = 0`, `.sin_exacta_b: int = 0`.
* `ResultadoCruce.columna_exacta_a: str | None = None`, `.columna_exacta_b: str | None = None` y
  `.desplazadas: np.ndarray | None = None` (booleano por fila de A: tenía coincidencia y el uno a uno la
  dejó sin pareja; `None` si se permiten múltiples).

- [ ] **Paso 1: pruebas que fallan.** Ayudante `cruzar_exacta(a, b, **config)`, con `a` y `b` listas de
  `(nombre, exacto)`, que devuelve el `ResultadoCruce`.

```python
def test_exacta_elige_al_homonimo_de_la_misma_fecha() -> None:
    # El mejor nombre (100) tiene otra fecha: cruza con el segundo, que sí la tiene.
    r = cruzar_exacta([("JUAN PEREZ LOPEZ", "05/03/1980")],
                      [("JUAN PEREZ LOPEZ", "01/01/1990"), ("JUAN PERES LOPEZ", "1980-03-05")])
    assert r.tabla["indice_b"].to_list() == [1]
    assert 85 <= r.tabla["puntuacion"][0] < 100


def test_exacta_distinta_o_sin_dato_no_cruza() -> None:
    r = cruzar_exacta([("ANA RUIZ", "1"), ("ANA RUIZ", None), ("ANA RUIZ", "3")],
                      [("ANA RUIZ", "2"), ("ANA RUIZ", " ")])
    assert r.tabla["estado"].to_list() == ["SIN_CRUCE"] * 3
    assert (r.estadisticas.sin_exacta_a, r.estadisticas.sin_exacta_b) == (1, 1)
    assert r.estadisticas.comparaciones == 0


def test_exacta_en_un_empate_gana_la_primera_fila_del_grupo() -> None:
    # «ANA RUIX» aparece antes en B, pero con otra fecha; en el grupo 2 va después.
    r = cruzar_exacta([("ANA RUIZ", "2")],
                      [("ANA RUIX", "1"), ("ANA RUIS", "2"), ("ANA RUIX", "2")])
    assert r.tabla["indice_b"].to_list() == [1]


def test_exacta_uno_a_uno_reparte_dentro_del_grupo() -> None:
    r = cruzar_exacta([("ANA RUIZ", "1"), ("ANA RUIZ", "1"), ("ANA RUIZ", "2")],
                      [("ANA RUIZ", "2"), ("ANA RUIZ", "1")], permitir_multiples=False)
    assert r.tabla["indice_b"].to_list() == [1, None, 0]
    assert r.desplazadas is not None and r.desplazadas.tolist() == [False, True, False]


def test_exacta_pide_las_dos_columnas() -> None:
    with pytest.raises(ConfiguracionInvalida):
        ejecutar_cruce(serie("a", ["X"]), serie("b", ["X"]), exacta_a=serie("e", ["1"]))
```

  Además, con estas afirmaciones:
  * `test_exacta_da_lo_mismo_que_fila_a_fila`: 20 semillas; 60 filas por lado, nombres de un vocabulario
    corto, 6 datos exactos y un 10 % vacíos; umbrales 0, 70 y 85; bloques de 1, 7 y 2 000. La referencia
    recorre cada fila de A, puntúa (`cdist` de 1 × 1, con el umbral y `dtype=np.uint8`, como el motor) las de B con igual `clave_exacta` y texto no
    vacío, y se queda con la mayor y, en empate, la de índice menor. `indice_b` y `puntuacion` iguales.
  * `test_exacta_se_cancela_entre_bloques`: un `progreso` que lanza en la segunda llamada de
    `"comparando"` corta el cruce con esa misma excepción.
  * `test_exacta_no_informa_por_cada_grupo`: 5 000 grupos de una fila y `tamano_bloque=1_000` dan como
    mucho 10 avisos de `"comparando"`, y el último es `(5000, 5000)`.
  * `test_sin_exacta_todo_igual`: sin columnas exactas, `sin_exacta_a == sin_exacta_b == 0` y la misma
    tabla que si las dos traen el mismo valor en todas las filas.

- [ ] **Paso 2:** `.venv\Scripts\python.exe -m pytest tests/test_cruce_fuzzy.py -q` falla por el
  argumento `exacta_a`.
- [ ] **Paso 3: implementar.** La preparación y la resolución se comparten; sólo cambia de qué son los
  índices: textos (hoy) o unidades. La forma de armar unidades, que las pruebas no fijan del todo:

```python
@dataclass
class _Unidades:
    """Parejas (dato exacto, texto) de un lado, ordenadas por dato y primera fila."""
    por_fila: np.ndarray   # unidad de cada fila; len(textos) si la fila no entra
    textos: list[str]
    datos: np.ndarray      # código del dato exacto de cada unidad, ascendente

# clave = código_del_dato * total_textos + id_norm, sólo de las filas con dato y con texto
_, primera, inversa = np.unique(clave, return_index=True, return_inverse=True)
orden = np.lexsort((primera, codigo[primera]))   # dentro del dato, por primera aparición
```

  Los códigos del dato salen de los únicos de A y B juntos (`pl.Enum`). Cada dato común se localiza con
  `np.searchsorted` y se compara por bloques, con `hilos_segun_celdas`. Se avisa al acumular
  `tamano_bloque` unidades y al final; el total son las unidades de A con dato común. Las filas que no
  entran apuntan a una unidad centinela sin coincidencia, al final de los arreglos.
- [ ] **Paso 4:** pasan `tests/test_cruce_fuzzy.py` y `tests/test_duplicados.py`.
- [ ] **Paso 5: commit** `Cruzar: columna exacta en el motor, comparando dentro de cada dato`.

---

### Tarea 3: lanzar el cruce

**Archivos:** `backend/servicios/cruce_fuzzy.py`, `backend/modelos/cruce.py`, `backend/rutas/cruce.py`;
pruebas en `backend/tests/test_cruce_fuzzy.py`, `backend/tests/test_api.py` y
`backend/tests/test_api_actividad_apuntes.py`.

**Interfaces — consume:** tarea 2. **Produce:**

* `prever_comparaciones(serie_a, serie_b, exacta_a, exacta_b) -> tuple[int, int]`: comparaciones (por cada
  dato común, textos distintos **sin limpiar** de A por los de B) y cuántos datos hay en común.
* `SolicitudCruce.columna_exacta_a` y `.columna_exacta_b`: `str | None = Field(default=None, min_length=1, max_length=300)`.
* `ResumenCruce.sin_exacta_a: int = 0`, `.sin_exacta_b: int = 0`.

Mensajes, todos `ConfiguracionInvalida` (400):

| Caso | Mensaje |
|---|---|
| Sólo una | «Elija la columna que debe coincidir exacta en los dos archivos, o en ninguno.» |
| La misma que se compara | «La columna que debe coincidir exacta tiene que ser distinta de la que se compara en el Archivo {A o B}.» |
| Nada en común | «Las columnas «{a}» y «{b}» no tienen ningún valor en común, así que no habría ningún cruce. Revise que sean las que quería o quítelas.» |

- [ ] **Paso 1: pruebas que fallan.** Archivos `NOMBRE`, `NACIMIENTO` (A) y `NOMBRE`, `FECHA` (B).
  * `test_prever_comparaciones`: A `[("X","1"),("Y","1"),("Y","1"),("Z","2"),("W",None)]` contra B
    `[("X","1"),("Q","3"),("R","2"),("S","2")]` da `(4, 2)`.
  * `test_cruce_con_columna_exacta`: dos homónimos con fechas cambiadas de orden en B y una fila sin fecha;
    el resumen da `cruzadas == 2`, `sin_exacta_a == 1`.
  * `test_columna_exacta_que_no_vale`, parametrizada: los tres mensajes de la tabla y una columna que no
    existe (`COLUMNA_INEXISTENTE`). En todos, 400 y `capturar_pesos` vacío (nada en cola). En
    `test_api_actividad_apuntes.py`, `test_un_cruce_rechazado_por_la_exacta_no_se_apunta`: sin valores en
    común, el registro de actividad queda con los mismos apuntes que antes.
  * `test_la_columna_exacta_decide_la_cola_y_el_tiempo`: `cifra` de `capturar_pesos` es la de
    `prever_comparaciones`, no el producto; con `ligero_max_comparaciones` justo por encima, `ligero`.
  * `test_aviso_de_lentitud_con_columna_exacta`: con `umbral_aviso_lentitud = 1` y 4 comparaciones hay
    aviso; con `2` no lo hay.
  * `test_los_registros_no_contienen_datos` se amplía: el dato exacto y su columna tampoco salen.
- [ ] **Paso 2:** `.venv\Scripts\python.exe -m pytest tests/test_api.py tests/test_api_actividad_apuntes.py tests/test_cruce_fuzzy.py -q`
  falla en las nuevas.
- [ ] **Paso 3: implementar.** Validar antes de leer; leer y prever en `asyncio.to_thread`. Con columna
  exacta: `segundos_estimados = comparaciones / COMPARACIONES_POR_SEGUNDO`, y hay aviso si
  `comparaciones > umbral_aviso_lentitud ** 2`: «El cruce hará {comparaciones} comparaciones y puede
  tardar alrededor de {minutos} minutos.», con el mismo formato de miles. `trabajo` pone
  `columna_exacta_a` y `columna_exacta_b` en el resultado. El detalle del apunte no cambia.
- [ ] **Paso 4:** la misma orden pasa.
- [ ] **Paso 5: commit** `Cruzar: la API admite la columna exacta y prevé sus comparaciones`.

---

### Tarea 4: el motivo en la vista previa

**Archivos:** `backend/servicios/cruce_fuzzy.py`, `backend/modelos/salida.py`, `backend/rutas/salida.py`;
pruebas en `backend/tests/test_cruce_fuzzy.py` y `backend/tests/test_api.py`.

**Interfaces — consume:** `ResultadoCruce.desplazadas`, `.columna_exacta_a/b`. **Produce:**

* `MotivoSinCruce = Literal["sin_dato_a", "sin_dato_b", "exacto_distinto"]`
* `motivo_sin_cruce(clave_a: str, clave_b: str | None, puntuacion: int | None, umbral: int, desplazada: bool) -> MotivoSinCruce | None`
* `ExactosLado(claves: list[str], textos: list[str | None])` y `preparar_exactos(serie: pl.Series) -> ExactosLado`
  (`textos` con `texto_para_mostrar`).
* `ResultadoCruce.exactos_b: tuple[object, ExactosLado] | None`, con la huella de B, como `candidatos_b`.
  Va aparte: la firma de `preparar_candidatos_b` no cambia, porque una prueba la sustituye.
* `DetalleFilaPrevia.motivo: MotivoSinCruce | None`, `.exacto_a: str | None`, `.exacto_b: str | None`. Los
  dos valores sólo van con `exacto_distinto`.

- [ ] **Paso 1: pruebas que fallan**

```python
@pytest.mark.parametrize(
    ("clave_a", "clave_b", "puntuacion", "desplazada", "motivo"),
    [
        ("", "x", 100, False, "sin_dato_a"),
        ("", None, None, False, "sin_dato_a"),
        ("x", "", 85, False, "sin_dato_b"),
        ("x", "y", 85, False, "exacto_distinto"),
        ("x", "y", 84, False, None),   # el nombre no alcanzó el umbral
        ("x", "x", 100, True, None),   # sin pareja por el uno a uno
        ("x", "y", 100, True, None),
        ("x", None, None, False, None),
    ],
)
def test_motivo_sin_cruce(...) -> None:
    assert motivo_sin_cruce(clave_a, clave_b, puntuacion, 85, desplazada) == motivo
```

  En la API:
  * `test_la_vista_previa_dice_por_que_no_cruzo`: una fila de cada motivo; en `exacto_distinto`,
    `exacto_a == "05/03/1980"` y `exacto_b == "03/05/1980"`, tal como venían; en las cruzadas, los tres nulos.
  * `test_sin_columna_exacta_no_hay_motivo`: los tres campos nulos.
  * `test_la_vista_previa_aguanta_un_b_sin_la_columna_exacta`: se vuelve a subir B sin ella; 200 y motivo
    nulo en las filas con dato en A.
  * `test_los_datos_exactos_de_b_se_preparan_una_vez`: dos páginas, una llamada a `preparar_exactos` para B.
- [ ] **Paso 2:** `.venv\Scripts\python.exe -m pytest tests/test_api.py tests/test_cruce_fuzzy.py -q`
  falla en las nuevas.
- [ ] **Paso 3: implementar** en `_detalles_de_filas`, sólo para las filas sin cruce de la página. Si la
  columna exacta ya no está en el archivo de la sesión, no se calcula motivo.
- [ ] **Paso 4:** la misma orden pasa, también `test_la_vista_previa_no_prepara_b_en_cada_pagina`.
- [ ] **Paso 5: commit** `Cruzar: la vista previa dice por qué una fila no cruzó`.

---

### Tarea 5: configuraciones guardadas

**Archivos:** `backend/modelos/configuracion.py`, `backend/servicios/configuraciones.py`; pruebas en
`backend/tests/test_configuraciones.py` y `backend/tests/test_api_configuracion.py`.

**Interfaces — produce:** `ConfiguracionCruce.columna_exacta_a` y `.columna_exacta_b`
(`NombreColumna | None = None`); los campos `"columna_exacta_a"` (origen `a`) y `"columna_exacta_b"`
(origen `b`) en `resolver`, cada uno tras su `columna_a` o `columna_b`, sólo si se guardaron.

- [ ] **Paso 1: pruebas que fallan**
  * `test_cruce_admite_columnas_exactas`: ida y vuelta con las dos; `archivo_cruce()` de siempre las da
    `None` y sus campos resueltos son los de hoy.
  * `test_cruce_rechaza_una_sola_columna_exacta`: con cualquiera de las dos sola, `mensaje_de` contiene
    `"cruce"`.
  * `test_cruce_empareja_las_columnas_exactas`: una `encontrada`, otra parecida `sugerida`, y `ausente` si
    no hay nada parecido; cada una se busca sólo en su archivo.
- [ ] **Paso 2:** `.venv\Scripts\python.exe -m pytest tests/test_configuraciones.py tests/test_api_configuracion.py -q`
  falla en las nuevas.
- [ ] **Paso 3: implementar**, con un `model_validator(mode="after")` para las dos o ninguna. `version`
  sigue en 1, como al añadir la columna exacta de Duplicados.
- [ ] **Paso 4:** la misma orden pasa.
- [ ] **Paso 5: commit** `Configuraciones: el cruce guarda sus columnas exactas`.

---

### Tarea 6: la interfaz

**Archivos:** `frontend/src/tipos/api.ts`, `frontend/src/tipos/configuracion.ts`,
`frontend/src/estado/asistente.ts`, `frontend/src/pasos/{AsistenteCruce,Paso2Columnas,Paso3Similitud,Paso4Salida}.tsx`,
`frontend/src/componentes/TablaVistaPrevia.tsx`.

**Interfaces — consume:** los campos de las tareas 3, 4 y 5, con los mismos nombres. **Produce:**
`EstadoAsistente.columnasExactas: Record<Ranura, string | null>`, la acción
`{ tipo: "columnaExacta"; ranura: Ranura; valor: string | null }` y `faltaUnaExacta(estado): boolean`.

- [ ] **Paso 1: tipos y estado**
  * `columnaExacta` y `columna` descartan el resultado (`idTarea`, `progreso`, `avisoCruce`, `resumen`).
    Que lo haga `columna` es nuevo (punto de atención 5).
  * Elegir como comparada la que era exacta en ese lado quita la exacta. Un archivo nuevo quita la suya.
  * `CAMPOS_CRUCE` y `olvidarLado` incluyen las dos; `configuracionResuelta` las aplica, y si coincide con
    la comparada queda en `null`.
  * `puedeAvanzar(…, 2)` exige `!faltaUnaExacta(estado)`.
  * Un estado guardado en el navegador por la versión anterior no trae `columnasExactas`:
    `AsistenteCruce` lo completa con `{ ...estadoInicial, ...guardado }`.
- [ ] **Paso 2: paso 2.** Bajo las columnas a comparar, una tarjeta «Además, que coincida exacta
  (opcional)», con el texto «Así no se confunden dos personas con el mismo nombre: por ejemplo, la fecha
  de nacimiento.», un selector por archivo («Ninguna» y las columnas menos la que se compara),
  `MarcaColumna` y sus ejemplos. Los ejemplos salen de sacar a un componente la parte del perfil de
  `PanelColumna`. Con una sola: «Elija también la del Archivo {A o B}, o quite esta.».
- [ ] **Paso 3: paso 3.** `lanzar` envía las dos (o `null`), y antes del botón: «Sólo cruzarán las filas
  con el mismo valor en «{a}» y «{b}».».
- [ ] **Paso 4: resultado.** En la línea de cifras, si no son cero: «{n} filas de A y {m} de B sin dato
  en la columna exacta». En la tabla, junto al candidato: «sin dato en {columna de A}», «la de B no tiene
  dato en {columna de B}» o «{columna de A} no coincide: {exacto_a} y {exacto_b}», y el texto completo
  también en el `title`. Si hay motivo, la puntuación del candidato no dice «no llegó a {umbral}» cuando
  sí llegó. `TablaVistaPrevia` recibe `columnasExactas?: { a: string; b: string }`; sin ella nada cambia
  en las otras tareas. «Guardar configuración» incluye las dos sólo si están elegidas.
- [ ] **Paso 5:** `npm run verificar` y `npm run build`, sin errores.
- [ ] **Paso 6: recorrido en el navegador** con dos archivos ficticios, sin errores en la consola:
  homónimos cruzados bien; los tres motivos; una sola columna no deja seguir; sin valores en común sale el
  mensaje; cambiar una columna descarta el resultado; guardar y cargar la configuración; un cruce sin
  columna exacta, como siempre; y el paso 2 a 375 px de ancho.
- [ ] **Paso 7: commit** `Cruzar: elegir la columna exacta y ver por qué no cruzó una fila`.

---

### Tarea 7: medir y documentar

**Archivos:** `backend/tests/benchmark.py`, `README.md`, `docs/convenciones/{rendimiento,decisiones}.md`.

- [ ] **Paso 1: `benchmark.py --exacta`**, `ejecutar_exacta(tamanos: list[int]) -> None`, con la tabla de
  `ejecutar_duplicados`: sin exacta, con 5 000 datos al azar y con un dato distinto por fila (el mismo dato
  en la fila de B de la que salió el nombre).
- [ ] **Paso 2: medir**, sin nada más en marcha: `.venv\Scripts\python.exe tests\benchmark.py --exacta --tamanos 100000`,
  y `--tamanos 50000 --sin-escritura` en esta rama y en `main`, alternando tres veces. Pasa si 5 000 datos
  tarda **menos de 2 s** y si el cruce sin exacta no empeora más que la variación entre repeticiones. Si
  no se cumple, se dice y se busca la causa antes de seguir.
- [ ] **Paso 3: documentar** con las cifras medidas. README: el recorrido de Cruzar, «Cómo se comporta el
  cruce», «Revisar antes de descargar», rendimiento, y la tabla de pruebas con su total. `decisiones.md`:
  una fila «Cruzar: columna exacta…», con las opciones B y C descartadas y el coste aceptado, y el total de
  filas que cita CLAUDE.md. `rendimiento.md`: las cifras de referencia.
- [ ] **Paso 4:** la verificación completa de las restricciones globales, en verde.
- [ ] **Paso 5: commit** `Cruzar: medición y documentación de la columna exacta`.

# Decidir las parejas a mano en «Cruzar»: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objetivo:** confirmar, cambiar o quitar la pareja de cualquier fila antes de descargar el resultado.

**Arquitectura:** la tabla del cruce no se toca. El navegador guarda las decisiones y las envía; un
servicio nuevo calcula con ellas una tabla revisada, de la que salen la vista previa y el archivo. Una
ruta nueva da los candidatos de una fila.

**Tecnologías:** Python 3.13, polars, numpy, rapidfuzz, FastAPI, pydantic; React + TypeScript.

**Spec:** `docs/superpowers/specs/2026-12-23-revisar-parejas-design.md`

## Restricciones globales

* Todo en español; los errores dicen qué pasó y qué hacer.
* Sin decisiones, la vista previa y el archivo son idénticos a los de hoy.
* Como máximo 5 000 decisiones por petición y una por fila de A.
* `ejecutar_cruce` y `resultado.tabla` no cambian.
* REVISION: `CONFIRMADA`, `CAMBIADA A MANO`, `QUITADA A MANO`.
* Ningún registro lleva la búsqueda, filas ni valores: sólo cuántas decisiones.
* `servicios/` no importa nada de FastAPI. Sin dependencias nuevas. Datos ficticios en las pruebas.
* Antes de cada commit: pytest, `ruff check .`, `ruff format --check .` y `mypy .` desde `backend/`; si se
  tocó la interfaz, `npm run verificar` y `npm run build`. Los commits son locales.

## Puntos de atención

1. **Homónimos en B:** `CandidatosB` guarda una fila por texto distinto; el panel necesita todas (tarea 2).
2. **Redondeo:** un 84,6 no puede verse como 85 con umbral 85, ni al elegirlo a mano (tarea 1).
3. **Un archivo más corto subido después**, con el resultado abierto: un índice fuera de rango es un 400,
   nunca un error interno (tareas 3 y 4).
4. **Deshacer con la fila de B ya ocupada**, en uno a uno: el servidor lo rechaza y la decisión anterior se
   queda como estaba (tareas 1 y 5).
5. **Dos clics seguidos:** la segunda decisión no puede pisar a la primera con una lista vieja (tarea 6).

---

### Task 1: Aplicar las decisiones

**Files:**
- Create: `backend/servicios/revision_cruce.py`
- Modify: `backend/errores.py`, `backend/servicios/cruce_fuzzy.py` (`mejores_candidatos` usa la misma
  regla de redondeo)
- Test: `backend/tests/test_revision_cruce.py`

**Interfaces:**
- Produces:
  - `errores.DecisionNoValida` (`DECISION_NO_VALIDA`) y `errores.ParejaOcupada` (`PAREJA_OCUPADA`), 400.
  - `Decision(indice_a: int, accion: Literal["confirmar", "usar", "quitar"], indice_b: int | None = None)`,
    dataclass congelada.
  - `puntuar_parejas(valores_a: pl.Series, valores_b: pl.Series, config: ConfiguracionCruce) -> np.ndarray`
    (`uint8`, elemento a elemento).
  - `aplicar_decisiones(tabla: pl.DataFrame, decisiones: Sequence[Decision], leer_a: Callable[[], pl.Series], leer_b: Callable[[], pl.Series], config: ConfiguracionCruce) -> pl.DataFrame`:
    la tabla con las mismas columnas y una más, `revision` (texto o nulo). `leer_a` y `leer_b` sólo se
    llaman si hay algún `usar`.

- [ ] **Paso 1: pruebas que fallan.** Con A = `["Ana Ruiz", "Luis Gil", "Rosa Nava"]`, B =
  `["ANA RUIZ", "LUIS GIL", "ANA RUIS"]` y umbral 85:

```python
def test_sin_decisiones_la_tabla_es_la_misma():
    assert revisar([]).drop("revision").equals(resultado.tabla)
    assert revisar([])["revision"].to_list() == [None, None, None]

def test_usar_pone_la_pareja_y_su_parecido_real():
    fila = revisar([Decision(2, "usar", 1)]).row(2, named=True)
    assert (fila["indice_b"], fila["estado"], fila["valor_comparado_b"]) == (1, "CRUZADO", "LUIS GIL")
    assert 0 < fila["puntuacion"] < 85 and fila["revision"] == "CAMBIADA A MANO"

def test_usar_la_del_programa_es_confirmar():
    assert revisar([Decision(0, "usar", 0)])["revision"][0] == "CONFIRMADA"

def test_quitar_deja_la_fila_sin_cruce():
    fila = revisar([Decision(0, "quitar")]).row(0, named=True)
    assert (fila["indice_b"], fila["puntuacion"], fila["estado"]) == (None, 0, "SIN_CRUCE")
    assert fila["valor_comparado_b"] == "" and fila["revision"] == "QUITADA A MANO"

def test_confirmar_vale_en_una_sin_cruce():
    fila = revisar([Decision(2, "confirmar")]).row(2, named=True)
    assert (fila["estado"], fila["revision"]) == ("SIN_CRUCE", "CONFIRMADA")

@pytest.mark.parametrize("decisiones", [
    [Decision(3, "confirmar")], [Decision(0, "usar", 3)], [Decision(0, "usar")],
    [Decision(2, "quitar")], [Decision(0, "confirmar"), Decision(0, "quitar")],
    [Decision(0, "confirmar", 1)],
])
def test_decision_no_valida(decisiones):
    with pytest.raises(DecisionNoValida):
        revisar(decisiones)

def test_uno_a_uno_no_repite_la_fila_de_b():
    with pytest.raises(ParejaOcupada):
        revisar([Decision(2, "usar", 1)], permitir_multiples=False)

def test_uno_a_uno_deja_usar_la_que_se_libero():
    tabla = revisar([Decision(1, "quitar"), Decision(2, "usar", 1)], permitir_multiples=False)
    assert tabla["indice_b"].to_list() == [0, None, 1]
```

  Y `test_el_parecido_a_mano_no_llega_al_umbral_por_redondeo`: una pareja de 84,6 da 84 con umbral 85
  (los mismos textos que `test_el_mejor_candidato_no_llega_al_umbral_por_redondeo`).

- [ ] **Paso 2:** `pytest tests/test_revision_cruce.py -q`. Esperado: falla al importar.
- [ ] **Paso 3: implementar.** `puntuar_parejas` normaliza los dos lados y usa `rapidfuzz.process.cpdist`
  con `score_cutoff=umbral`; lo que no llega se repite sin corte y se limita a umbral − 1. El uno a uno se
  comprueba sobre la tabla **ya revisada**, así el orden de las decisiones no importa.
- [ ] **Paso 4:** la misma orden. Esperado: todas pasan, y `tests/test_cruce_fuzzy.py` también.
- [ ] **Paso 5: commit** «Cruzar: aplicar las decisiones tomadas a mano».

### Task 2: Candidatos de una fila

**Files:**
- Modify: `backend/servicios/cruce_fuzzy.py` (`CandidatosB`), `backend/servicios/revision_cruce.py`
- Test: `backend/tests/test_revision_cruce.py`

**Interfaces:**
- Consumes: `CandidatosB`, `preparar_candidatos_b`, `clave_exacta`.
- Produces:
  - `CandidatosB.posicion_por_fila: np.ndarray` (posición en `opciones` de cada fila de B; −1 si vacía).
  - `buscar_candidatos(valor_a: str | None, preparado: CandidatosB, config: ConfiguracionCruce, *, clave_a: str | None = None, claves_b: Sequence[str] | None = None, busqueda: str | None = None, limite: int) -> tuple[list[tuple[int, int]], bool]`:
    parejas `(indice_b, puntuacion)` y si hay más.

- [ ] **Paso 1: pruebas que fallan.**

```python
def test_los_homonimos_salen_por_separado_y_primero_el_del_mismo_dato():
    # B: dos «ANA RUIZ», 1990-01-01 y 1985-05-05
    parejas, _ = candidatos("Ana Ruiz", clave_a="1985-05-05")
    assert [indice for indice, _ in parejas[:2]] == [1, 0]

def test_da_los_mas_parecidos_de_mas_a_menos():
    parejas, hay_mas = candidatos("Ana Ruiz", limite=2)
    assert len(parejas) == 2 and hay_mas and parejas[0][1] >= parejas[1][1]

def test_la_busqueda_pide_todas_las_palabras_en_cualquier_orden():
    assert indices("Ana Ruiz", busqueda="pérez josé") == [indice_de("JOSE PEREZ")]

@pytest.mark.parametrize("busqueda", ["(", ".*", "[a", "\\"])
def test_la_busqueda_no_es_una_expresion_regular(busqueda):
    assert candidatos("Ana Ruiz", busqueda=busqueda) == ([], False)
```

  Más: B vacío o sin valores da `([], False)`; un valor de A vacío, con búsqueda, encuentra con parecido 0
  y, sin ella, no da ninguno; con la limpieza de signos apagada, `"a.b"` busca el punto literal.

- [ ] **Paso 2:** ejecutarlas. Esperado: falla, `buscar_candidatos` no existe.
- [ ] **Paso 3: implementar.** `cdist` de 1 × opciones; la puntuación se reparte a las filas con
  `posicion_por_fila` y se ordena con `np.lexsort` por parecido, mismo dato exacto y número de fila. La
  búsqueda se normaliza como el cruce y se filtra con `str.contains(palabra, literal=True)`.
- [ ] **Paso 4:** pasan éstas y `tests/test_api.py::test_la_vista_previa_no_prepara_b_en_cada_pagina`.
- [ ] **Paso 5: commit** «Cruzar: buscar otra pareja para una fila».

### Task 3: Vista previa, archivo y registro con decisiones

**Files:**
- Modify: `backend/modelos/salida.py`, `backend/rutas/salida.py`, `backend/rutas/generacion.py`,
  `backend/servicios/generacion_salida.py`, `backend/servicios/sesiones.py`, `backend/servicios/actividad.py`
- Test: `backend/tests/test_api_revision.py` (nuevo), `backend/tests/test_generacion_salida.py`,
  `backend/tests/test_api_actividad_apuntes.py`

**Interfaces:**
- Consumes: `Decision`, `aplicar_decisiones`.
- Produces:
  - `DecisionEntrada` (pydantic): `indice_a: int ≥ 0`, `accion`, `indice_b: int ≥ 0 | None`;
    `decisiones: list[DecisionEntrada]`, `max_length=5000`, en `SolicitudVistaPrevia` y `SolicitudSalida`.
  - `SolicitudVistaPrevia.fila: int | None`: devuelve sólo esa fila de A, sin mirar el filtro. Es lo que usa
    la pantalla tras decidir, para no recargar la lista ni mover las demás.
  - `FiltroEstado` con `"REVISADO"`; `DetalleFilaPrevia.indice_a: int` y `.revision: str | None`;
    `RespuestaVistaPrevia.conteos: ConteosCruce` (`cruzadas`, `sin_cruce`, `dudosas`,
    `dudosas_revisadas`, `revisadas`).
  - `construir_resultado(..., con_revision: bool = False)` y `resolver_nombres(..., con_revision=False)`:
    añaden `REVISION` al final y la reservan. La vista previa no la pide: va en `detalles`.
  - `Descarga.decisiones: int = 0`; clave `decisiones` en `_TRABAJO`, `RESULTADO_DESCARGADO` y `_CIFRAS`.

- [ ] **Paso 1: pruebas que fallan.** Con el mismo cruce de la tarea 1:
  * `test_sin_decisiones_la_respuesta_es_la_de_siempre`: columnas y filas iguales con `decisiones` ausente
    y con `[]`.
  * `test_los_conteos_siguen_a_las_decisiones`: tras quitar una dudosa, `cruzadas` baja 1, `sin_cruce` sube
    1, `dudosas` no cambia y `dudosas_revisadas == 1`.
  * `test_una_dudosa_decidida_sigue_en_su_filtro`, `test_el_filtro_revisado_da_solo_las_decididas`,
    `test_fila_devuelve_solo_esa`.
  * `test_decision_no_valida_es_400_en_lenguaje_llano`: código `DECISION_NO_VALIDA`, y `PAREJA_OCUPADA` con
    uno a uno. `test_5001_decisiones_es_422`.
  * `test_un_b_mas_corto_subido_despues_no_es_un_error_interno`: 400 en vista previa, y la generación acaba
    en `RESULTADO_CADUCADO`, como hoy, o en 400 al lanzarla.
  * `test_el_archivo_lleva_revision_solo_con_decisiones`, en `.csv` y `.xlsx`; `solo_sin_cruce` incluye la
    quitada; una columna propia `REVISION` sale como `A_REVISION` sólo si hay decisiones.
  * Registro: `TRABAJO_LANZADO` y `RESULTADO_DESCARGADO` llevan `"decisiones": 2`; sin decisiones no llevan
    la clave; con la base ocupada, 503 y no se entrega.
- [ ] **Paso 2:** ejecutarlas. Esperado: fallan por campos desconocidos o ausentes.
- [ ] **Paso 3: implementar.** `_tabla_revisada(sesion, resultado, decisiones)` en `rutas/salida.py`
  comprueba que los archivos sigan teniendo las filas del cruce y llama a `aplicar_decisiones`. Las dudosas
  se calculan siempre con `resultado.tabla`. Las decisiones no válidas se rechazan **antes** de encolar la
  salida, no dentro de la tarea.
- [ ] **Paso 4:** pasan éstas, `test_api.py` y `test_actividad.py` enteros.
- [ ] **Paso 5: commit** «Cruzar: la vista previa y el archivo siguen las decisiones».

### Task 4: Ruta de candidatos

**Files:**
- Modify: `backend/modelos/salida.py`, `backend/rutas/salida.py`
- Test: `backend/tests/test_api_revision.py`

**Interfaces:**
- Consumes: `buscar_candidatos`, `_tabla_revisada`, `_exactos_de_la_pagina`, `resultado.candidatos_b`.
- Produces: `POST /api/sesion/{id_sesion}/cruce/{id_tarea}/candidatos`
  * `SolicitudCandidatos(SeleccionColumnas)`: `indice_a: int ≥ 0`, `busqueda: str | None` (2 a 200),
    `decisiones`.
  * `RespuestaCandidatos`: `valor_a`, `exacto_a`, `celdas_a: list[str | None]`,
    `actual: CandidatoSalida | None`, `candidatos: list[CandidatoSalida]`, `hay_mas: bool`.
  * `CandidatoSalida`: `indice_b`, `valor`, `puntuacion`, `celdas: list[str | None]`, `exacto: str | None`,
    `situacion_exacta: Literal["igual", "distinto", "sin_dato"] | None`, `usada_por: str | None`.

- [ ] **Paso 1: pruebas que fallan:** da 5 sin búsqueda y hasta 20 con ella; la pareja actual va en `actual`
  y no se repite en la lista; `situacion_exacta` en sus tres valores y `null` sin columna exacta;
  `usada_por` sigue a las decisiones (al quitar la otra, queda libre); una búsqueda de 1 carácter es 422;
  un `indice_a` inexistente es 400; la sesión de otra persona da lo mismo que en las demás rutas; la
  búsqueda no aparece en ningún registro (`caplog`).
- [ ] **Paso 2:** ejecutarlas. Esperado: 404.
- [ ] **Paso 3: implementar** en `asyncio.to_thread`. La preparación de B guardada con el resultado se saca
  de `_detalles_de_filas` a `_b_preparado(sesion, resultado)`, que usan las dos.
- [ ] **Paso 4:** pasan; repasar la lista de `docs/convenciones/seguridad.md`.
- [ ] **Paso 5: commit** «Cruzar: ruta con los candidatos de una fila».

### Task 5: Estado y lista en la pantalla

**Files:**
- Modify: `frontend/src/tipos/api.ts`, `servicios/api.ts`, `estado/asistente.ts`,
  `componentes/useVistaPorPartes.ts`, `componentes/TablaVistaPrevia.tsx`, `pasos/Paso4Salida.tsx`,
  `pasos/AsistenteCruce.tsx`

**Interfaces:**
- Produces:
  * `EstadoAsistente.decisiones: Decision[]`; acción `{ tipo: "decisiones"; valor: Decision[] }`, que pone
    `descargado: false`. `sinResultado()`, `cruceLanzado` y `archivo` la vacían. Un estado guardado antes
    del cambio, sin el campo, se lee como lista vacía.
  * `conDecision(actuales, nueva)` y `sinDecision(actuales, indiceA)`: puras, dejan una por fila.
  * `useVistaPorPartes(clave, pedir, alFallar, maximo?)`, con `reemplazar(posicion, pagina)`; `maximo` es
    200 por defecto y 5 000 en el cruce.
  * `TablaVistaPrevia`: `onRevisar?: (posicion: number) => void` y la etiqueta de `revision`.

- [ ] **Paso 1: guion que falla** (esbuild + node, en la carpeta temporal): una decisión por fila; las
  cuatro formas de descartar la vacían; decidir pone `descargado` en falso.
- [ ] **Paso 2: implementar.** Los filtros toman las cifras de `conteos`; el aviso de arriba pasa a «Faltan
  N de M por revisar» y luego a verde. «Ver más» bajo la tabla. Si hay decisiones, volver a cruzar o cambiar
  archivo, columna o configuración abre antes `Dialogo`: «Se perderán N decisiones».
- [ ] **Paso 3:** el guion pasa; `npm run verificar` y `npm run build`.
- [ ] **Paso 4: commit** «Cruzar: ver más filas y saber cuántas faltan por revisar».

### Task 6: El panel

**Files:**
- Create: `frontend/src/componentes/PanelRevision.tsx`
- Modify: `frontend/src/pasos/Paso4Salida.tsx`, `frontend/src/servicios/api.ts`

**Interfaces:**
- Consumes: `api.candidatos`, `api.vistaPrevia({ …, fila })`, `conDecision`, `sinDecision`, `reemplazar`.

- [ ] **Paso 1: implementar.** `<dialog>` nativo; buscador con espera de 300 ms que descarta las respuestas
  viejas. Al decidir: se apagan los botones, se pide la vista previa con `fila` y las decisiones nuevas y,
  **sólo si responde bien**, se guardan, se cambia la fila en la lista y se pasa a la siguiente sin
  decidir. Si falla, el mensaje sale en el panel y nada cambia. Al final de lo cargado pide más filas si las
  hay.
- [ ] **Paso 2: recorrido en el navegador** con archivos ficticios: confirmar, usar, buscar, quitar,
  deshacer; ocupada en uno a uno; deshacer con la fila ya dada; homónimos con columna exacta; recargar la
  página; volver a cruzar con decisiones; descargar y abrir el archivo; 375 px; sólo con teclado; consola
  sin errores nuevos.
- [ ] **Paso 3: commit** «Cruzar: panel para revisar cada fila».

### Task 7: Medir y documentar

**Files:**
- Modify: `backend/tests/benchmark.py` (`--revision`), `README.md`, `CLAUDE.md`,
  `docs/convenciones/decisiones.md`, `rendimiento.md`, `estructura.md` y la spec

- [ ] **Paso 1:** `benchmark.py --revision --tamanos 100000`: vista previa sin decisiones y con 5 000, panel
  la primera vez y las siguientes, y búsqueda. Metas: 0,3 s más, 1,5 s, 0,5 s y 0,5 s. La vista previa sin
  decisiones, alternando con `main`.
- [ ] **Paso 2:** README (uso, columna `REVISION`, pruebas y cifras) y una fila por decisión: en el
  navegador, tope de 5 000, las dudosas no se mueven, la fila se cambia en su sitio, uno a uno sin
  reasignar. En la spec, `fila` y que la lista llega a 5 000.
- [ ] **Paso 3:** verificación completa.
- [ ] **Paso 4: commit** «Cruzar: medición y documentación de la revisión a mano».

## Al terminar

Una revisión independiente de toda la rama y una sola pasada de arreglos, cada uno con su prueba. No se une
ni se sube nada sin que se pida.

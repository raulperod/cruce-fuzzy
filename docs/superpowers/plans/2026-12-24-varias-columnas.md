# Cruzar por varias columnas: plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** comparar en Cruzar hasta 4 datos a la vez, cada uno con su importancia y hecho de 1 a 4 columnas.

**Architecture:** unir columnas es sólo otra forma de leer la serie: con un dato por lado sigue corriendo el
cálculo de hoy. Con más, un módulo nuevo (`cruce_varios.py`) compara el principal con un corte que no puede
perder parejas y completa las que pasan. Devuelve el mismo `ResultadoCruce`, con el parecido de cada dato en
columnas de más de la tabla, y lo que ya existe (dudosas, decisiones, descarga) se apoya en ellas.

**Tech Stack:** polars, numpy, rapidfuzz (`cdist`, `cpdist`), FastAPI, React, Playwright. Nada nuevo.

**Spec:** `docs/superpowers/specs/2026-12-24-varias-columnas-design.md`

## Global Constraints

* Todo en español; mensajes para personal no técnico. Datos de prueba inventados.
* Pesos: principal 4, `alta` 3, `media` 2 (la inicial), `baja` 1. Total: división entera `Σ(p·s) // Σp`.
* De 1 a 4 columnas por lado y dato; hasta 3 datos además del principal. Una columna, una vez por archivo,
  contando la exacta.
* Con sólo el principal comparado, el umbral se mira sin redondear (84,6 no llega a 85).
* Con un dato por lado: misma tabla, misma respuesta y mismo archivo que en `main`.
* `config.py`: `max_parejas_por_tanda = 2_000_000`, `max_celdas_tabla_dato = 20_000_000`.
* Con dos datos de importancia media, como mucho 1,5 veces el tiempo del cruce por nombre (20 000 filas).
* Ni columnas ni valores en los registros; en el de actividad, sólo cuántos datos.
* Por tarea: pruebas primero, vistas en rojo; al cerrarla, pytest, ruff, format y mypy en verde, y
  `npm run verificar` y `npm run probar` si toca la interfaz. Un commit por tarea. Sin unir ni subir.

## Review Focus

1. **Un umbral bajo o un nombre repetido miles de veces**: la memoria no puede crecer con el número de parejas
   que pasan (tarea 1, `test_las_tandas_no_pasan_del_tope`).
2. **Columna exacta con un grupo por fila (folio) o con pocos grupos enormes (municipio)**: ninguno de los dos
   extremos puede tardar mucho más que hoy (tareas 1 y 8).
3. **Decidir a mano sobre un cruce de varios datos**: el total y los parecidos mostrados son los de la pareja
   elegida, también si a ella le falta un dato (tarea 2).
4. **Cambiar un archivo o cargar una configuración a la que le falta una columna**: nunca se cruza en silencio
   con menos datos de los que se ven en pantalla (tareas 5 y 6).
5. **Nombres de columna difíciles** en `PARECIDO_…`: repetidos, larguísimos, o que chocan con una columna de la
   persona llamada `DATOS_COMPARADOS` (tarea 4).

---

### Task 1: El cálculo

**Files:** Create `backend/servicios/cruce_varios.py`, `backend/tests/test_cruce_varios.py`. Modify
`backend/config.py`, `backend/servicios/cruce_fuzzy.py` (`ResultadoCruce`, `_asignar_uno_a_uno`,
`_construir_tabla`).

**Interfaces — Produces:**
* `PESO_PRINCIPAL = 4`; `PESOS: dict[Importancia, int]`; `Importancia = Literal["baja", "media", "alta"]`
* `unir_textos(columnas: Sequence[pl.Series], *, principal: bool) -> pl.Series`: una sola columna principal sale
  **sin tocar**; en lo demás, `a_texto`, los rellenos (los de `clave_exacta`) como vacío, y unidas con un espacio.
* `@dataclass(frozen=True) class DatoComparado: columnas_a: tuple[str, ...]; columnas_b: tuple[str, ...]; peso: int`
* `@dataclass class Parecidos: total: np.ndarray; por_dato: list[np.ndarray]; presentes: list[np.ndarray]; comparados: np.ndarray`
* `puntuar_parejas_varios(datos_a: Sequence[pl.Series], datos_b: Sequence[pl.Series], pesos: Sequence[int], config: ConfiguracionCruce) -> Parecidos`:
  fila con fila, ya alineadas. Sin principal, total 0 y comparados 0.
* `ejecutar_cruce_varios(datos_a, datos_b, pesos, config, progreso=None, *, exacta_a=None, exacta_b=None, hilos_por_bloque=todos_los_nucleos) -> ResultadoCruce`
* `prever_varios(datos_a, datos_b, pesos, config, exacta_a=None, exacta_b=None) -> tuple[int, int]`:
  comparaciones equivalentes y datos exactos en común (como `prever_comparaciones`).
* `ResultadoCruce.datos: tuple[DatoComparado, ...] = ()`. La tabla gana, sólo con varios datos,
  `parecido_0`…`parecido_n` (UInt8, nulo si faltó o no hay pareja) y `comparados` (UInt8, nulo sin pareja).

- [ ] **Paso 1: pruebas con ejemplos**

```python
def _cruzar(a, b, importancias=("media",), umbral=85, **opciones):
    """``a`` y ``b``: una tupla por fila, el principal primero."""
    pesos = [PESO_PRINCIPAL, *(PESOS[i] for i in importancias)]
    config = ConfiguracionCruce(umbral=umbral, **opciones)
    return ejecutar_cruce_varios(_series(a), _series(b), pesos, config).tabla

def test_entre_homonimos_gana_el_domicilio_parecido():
    tabla = _cruzar([("Ana Ruiz", "Calle Roble 10")],
                    [("Ana Ruiz", "Av. Hidalgo 900"), ("Ana Ruiz", "C. Roble 10")])
    assert tabla["indice_b"].to_list() == [1]

def test_el_total_es_la_media_con_pesos_hacia_abajo():
    p = puntuar_parejas_varios(*_par(("abcde", "abcde"), ("abcd", "abxy")), [4, 2], CONFIG)
    assert p.por_dato[1][0] == 50 and p.total[0] == (4 * 100 + 2 * 50) // 6 == 83

def test_lo_que_falta_no_cuenta_y_se_dice():
    tabla = _cruzar([("Ana Ruiz", None)], [("Ana Ruiz", "Calle Roble 10")])
    assert tabla.select("puntuacion", "parecido_0", "parecido_1", "comparados").row(0) == (100, 100, None, 1)

def test_sin_principal_no_hay_pareja():
    assert _cruzar([("", "Centro")], [("", "Centro")])["estado"].to_list() == ["SIN_CRUCE"]

def test_dos_sd_no_son_un_parecido():
    assert _cruzar([("Ana Ruiz", "S/D")], [("Ana Ruiz", "S/D")])["comparados"].to_list() == [1]

def test_a_igual_total_gana_la_de_mas_datos_y_despues_la_primera():
    b = [("Ana Ruiz", None), ("Ana Ruiz", "Centro"), ("Ana Ruiz", "Centro")]
    assert _cruzar([("Ana Ruiz", "Centro")], b)["indice_b"].to_list() == [1]
```

Además: `test_solo_el_principal_no_llega_por_redondeo` (los textos de 84,6 de
`test_el_mejor_candidato_no_llega_al_umbral_por_redondeo`, con el domicilio vacío: sin cruce),
`test_uno_a_uno_atiende_antes_a_la_de_mas_datos`, `test_exacta_dentro_de_cada_dato`,
`test_unir_textos` (orden, partes vacías, «N/A», números, una sola principal devuelta tal cual).

- [ ] **Paso 2: la referencia**, en el archivo de pruebas: doble bucle fila a fila con las reglas 1 a 5 de la
  spec §3, sin usar nada de `cruce_varios`. `test_da_lo_mismo_que_la_referencia`, parametrizada: 6 semillas ×
  umbral (0, 40, 85, 100) × (sin exacta, exacta de 3 valores, exacta casi única) × múltiples sí o no; pesos al
  azar entre 1 y 3 datos más; 25 % de vacíos; textos cortos y repetidos para forzar empates; `tamano_bloque=7`,
  `max_parejas_por_tanda=50` y `max_celdas_tabla_dato` 0 o 10 000. Se compara la tabla entera. Aparte, los
  cinco algoritmos con una semilla.

- [ ] **Paso 3:** `.venv\Scripts\python.exe -m pytest tests/test_cruce_varios.py -q`. Esperado: error al importar
  `servicios.cruce_varios`.

- [ ] **Paso 4: implementar.** Lo que la firma no decide:
  * **Unidades**: combinaciones distintas (dato exacto, texto limpio de cada dato), sólo con principal,
    ordenadas por dato exacto y primera fila, como `_armar_unidades`.
  * **Corte** del principal, entero:
    `C = max(0, ceil((U·Σp − 100·(Σp − 4)) / 4))`. A `cdist` (uint8) se le pasa `max(0, C − 1)` y después se
    filtra `≥ C`, porque rapidfuzz corta antes de redondear.
  * **De dónde salen las parejas**: por grupo de dato exacto (sin exacta, uno solo). Los de
    `celdas_minimas_paralelo` celdas o más, con `cdist` sobre los principales distintos del grupo; los pequeños,
    juntos, enumerando sus parejas y comparando con `cpdist`: con un folio hay un grupo por fila y una llamada
    por grupo sería lo que más tarda.
  * **Tandas**: un bloque se recorre por filas hasta `max_parejas_por_tanda`, y la expansión de textos a unidades
    se parte por posición, no por fila: un solo nombre repetido puede dar miles de millones.
  * **Completar**: del dato que más pesa al que menos. Tras cada uno sigue sólo la pareja con
    `Σ(p·s hechos) + 100·Σ(p por hacer) ≥ U·Σ(p presentes)`. Si los distintos de A × B caben en
    `max_celdas_tabla_dato`, la tabla entera una vez; si no, `cpdist` sobre las parejas distintas de textos.
  * **Sólo el principal**: a las que alcanzan justo el umbral se les vuelve a pasar `cpdist` con
    `score_cutoff=U`.
  * **Elegir**: clave entera `(total, comparados, −unidad de B)` y `np.maximum.at` por unidad de A.
  * `_asignar_uno_a_uno` gana `orden: np.ndarray | None = None` (la clave por la que se atiende); sin ella, como
    hoy.
  * Progreso y cancelación: `avisar` como `_comparar_por_dato`, por bloque y no por grupo.

- [ ] **Paso 5: pruebas de límites.** `test_las_tandas_no_pasan_del_tope`: espía de `_completar` con 300 filas de
  un mismo nombre por lado y `max_parejas_por_tanda=1000`; ninguna llamada recibe más de 1000 parejas y el
  resultado es el de la referencia. `test_se_cancela_entre_bloques`, como `test_exacta_se_cancela_entre_bloques`.
  `test_prever_varios`: con umbral 50 prevé más que con 95; sin exactas en común, `(0, 0)`.

  `prever_varios`: 200 principales distintos de A repartidos por igual contra todos los de B; cuenta las que
  pasan `C`, las extrapola y suma `100 ×` esa cifra a las celdas del principal (medido: completar una pareja
  cuesta como unas 100 comparaciones; se ajusta en la tarea 8).

- [ ] **Paso 6:** las pruebas del archivo y `tests/test_cruce_fuzzy.py`. Esperado: verde.
- [ ] **Paso 7: commit** «Cruzar: el cálculo con varios datos».

---

### Task 2: Decisiones y candidatos

**Files:** Modify `backend/servicios/revision_cruce.py`, `backend/servicios/cruce_varios.py`. Test
`backend/tests/test_revision_cruce.py`.

**Interfaces — Consumes:** `Parecidos`, `puntuar_parejas_varios`. **Produces:**
* `@dataclass class VariosB: datos: list[CandidatosB]`; `preparar_varios_b(datos_b, config) -> VariosB`
* `parecidos_con_todo_b(valores_a: Sequence[str | None], preparado: VariosB, pesos, config) -> Parecidos`: una fila de
  A contra todas las filas de B.
* `mejores_candidatos_varios(datos_a, preparado, pesos, config) -> list[tuple[int, int] | None]`
* `buscar_candidatos_varios(valores_a, preparado, pesos, config, *, clave_a=None, claves_b=None, busqueda=None, limite) -> tuple[list[tuple[int, int]], bool]`
* `aplicar_decisiones(..., pesos: Sequence[int] | None = None)`: con `pesos`, `leer_a` y `leer_b` devuelven
  `list[pl.Series]`.

- [ ] **Paso 1: pruebas.** `test_varios_usar_pone_total_y_parecidos`, `test_varios_usar_una_sin_dato` (la elegida
  no tiene domicilio: `parecido_1` nulo, `comparados` 1), `test_varios_quitar_deja_los_parecidos_nulos`,
  `test_varios_los_candidatos_van_por_el_total` (el homónimo del mismo domicilio, primero),
  `test_varios_la_busqueda_mira_todos_los_datos` («roble» encuentra por domicilio; «ana roble», con cada palabra
  en un dato, también), `test_varios_sin_principal_no_hay_candidatos`, y
  `test_el_candidato_da_lo_mismo_que_el_cruce`: con umbral 0 y 30 filas al azar, el primer candidato de cada fila
  es la pareja que puso `ejecutar_cruce_varios`, con el mismo total.
- [ ] **Paso 2:** ejecutarlas. Esperado: fallan por nombres que no existen.
- [ ] **Paso 3: implementar.** La búsqueda reutiliza el filtro de palabras de `buscar_candidatos`, sacado a
  `filas_que_contienen(preparado, palabra, config) -> np.ndarray`, por fila de B: cada palabra vale en cualquiera
  de los datos.
- [ ] **Paso 4:** pruebas en verde, con las de antes. **Paso 5: commit** «Cruzar: decidir a mano con varios datos».

---

### Task 3: API

**Files:** Modify `backend/modelos/cruce.py`, `backend/modelos/salida.py`, `backend/rutas/cruce.py`,
`backend/rutas/salida.py`. Create `backend/tests/test_api_varias_columnas.py`.

**Interfaces — Produces:**
* `OtroDato {columnas_a: list[str] 1–4, columnas_b: list[str] 1–4, importancia: Importancia = "media"}`
* `SolicitudCruce.unir_a`, `unir_b: list[str]` (máx. 3), `otros_datos: list[OtroDato]` (máx. 3); todos vacíos por
  defecto. Cada nombre, de 1 a 300 caracteres.
* `DetalleFilaPrevia.parecidos: list[int | None] | None`, `CandidatoSalida.parecidos: list[int | None] | None`: nulos con
  un solo dato; si no, uno por dato, el principal primero.
* `ConteosCruce.incompletas: int = 0`; `FiltroEstado` admite `INCOMPLETO`: sale de la tabla original, como
  `DUDOSO`, para que la lista no se mueva al decidir.
* En `rutas/salida.py`, `_leer_dato(sesion, ranura, columnas, principal) -> pl.Series`, con `unir_textos`.

- [ ] **Paso 1: pruebas** por `TestClient`: el homónimo correcto con domicilio; `PATERNO` + `MATERNO` + `NOMBRES`
  contra `COMPLETO` (cruza con 100, y `parecidos` nulo: es un solo dato); vista previa con `parecidos` y filtro
  `INCOMPLETO` con su cuenta; candidatos con `parecidos` y búsqueda por domicilio; decidir y ver el total nuevo.
  Rechazos 400 que nombran la columna: repetida dentro de un dato, entre dos datos, igual a la exacta,
  inexistente, y un dato sin ningún valor en un archivo («La columna «DOMICILIO» no tiene ningún valor en el
  Archivo B: no se podría comparar. Quite ese dato o elija otra.»). 422: 4 datos más, 5 columnas, `importancia:
  "mucha"`. Sin campos nuevos, la respuesta de `vista_previa` es la de hoy salvo los nulos.
- [ ] **Paso 2: prueba del registro.** En actividad `detalle["datos"] == 2`, sólo con más de uno; ni las columnas
  ni los valores aparecen en actividad ni en `caplog`.
- [ ] **Paso 3:** ejecutarlas. Esperado: rojo (422 o sin campo).
- [ ] **Paso 4: implementar.** `lanzar_cruce`: con un dato, el camino de hoy con las series de `_leer_dato`; con
  más, `prever_varios` y `ejecutar_cruce_varios`. El aviso de lentitud con varios sale de la previsión, con el
  texto y el límite de la rama de la columna exacta.
- [ ] **Paso 5:** pruebas y `test_api_revision.py`, en verde. **Paso 6: commit** «Cruzar: varios datos en la API».

---

### Task 4: Descarga

**Files:** Modify `backend/servicios/generacion_salida.py`, `backend/rutas/salida.py` (`_celdas_salida` y las dos
llamadas a `construir_resultado`). Test `backend/tests/test_generacion_salida.py`, `test_api_varias_columnas.py`.

**Interfaces — Produces:** `construir_resultado(..., nombres_datos: Sequence[str] = ())` y
`resolver_nombres(..., otras_finales: Sequence[str] = ())`. `nombres_datos` es la primera columna de A de cada dato;
vacío con un solo dato.

- [ ] **Paso 1: pruebas.** Orden exacto de cabeceras:
  `[…, "PUNTUACION", "ESTADO", "VALOR_COMPARADO_B", "PARECIDO_NOMBRE", "PARECIDO_DOMICILIO", "DATOS_COMPARADOS", "REVISION"]`;
  «1 de 2» y la celda vacía del que faltó; sin pareja, vacías todas; las columnas propias `DATOS_COMPARADOS` y
  `PARECIDO_NOMBRE` salen con `A_`; una columna `=1+1` da la cabecera `PARECIDO_=1+1`, que no es fórmula; con un
  dato, el `.csv` es byte a byte el de antes. Por la API, `.csv` y `.xlsx`, y la vista previa **no** lleva esas
  columnas (van en `parecidos`).
- [ ] **Paso 2:** rojo. **Paso 3:** implementar. **Paso 4:** verde.
- [ ] **Paso 5: commit** «Cruzar: el parecido de cada dato en la descarga».

---

### Task 5: Configuraciones guardadas

**Files:** Modify `backend/modelos/configuracion.py`, `backend/servicios/configuraciones.py`. Test
`backend/tests/test_configuraciones.py`, `test_api_configuracion.py`.

**Interfaces — Produces:** `ConfiguracionCruce` (modelo) con `unir_a`, `unir_b` y `otros_datos`, iguales que en la
API. Campos resueltos: `unir_a`, `unir_b` con su `indice`; `otros_datos.<n>.columnas_a` y `…columnas_b`, con `n`
desde 0 y el `indice` de la columna. La versión sigue en 1, como al añadir la columna exacta.

- [ ] **Paso 1: pruebas.** Una configuración sin los campos se abre y devuelve los de siempre; una completa resuelve
  cada columna en su campo; una columna ausente sale `ausente` en `otros_datos.0.columnas_b`; columna repetida y 4
  datos se rechazan en lenguaje llano.
- [ ] **Paso 2:** rojo. **Paso 3:** implementar. **Paso 4:** verde.
- [ ] **Paso 5: commit** «Configuraciones: varios datos al cruzar».

---

### Task 6: Estado y paso 2

**Files:** Modify `frontend/src/tipos/api.ts`, `frontend/src/tipos/configuracion.ts`,
`frontend/src/estado/asistente.ts`, `frontend/src/servicios/configuracion.ts`,
`frontend/src/pasos/{Paso2Columnas,Paso3Similitud,Paso4Salida,AsistenteCruce}.tsx`. Create
`frontend/src/pasos/PanelOtrosDatos.tsx`, `frontend/src/servicios/datosCruce.ts`. Test
`frontend/pruebas/logica/estados.spec.ts`, `frontend/pruebas/pantallas/tareas.spec.ts`.

**Interfaces — Produces:**
* Estado: `unir: Record<Ranura, string[]>` y `otrosDatos: OtroDatoElegido[]`, con
  `{id: number; a: string[]; b: string[]; importancia: Importancia}`; `""` es una columna sin elegir.
* Acciones: `{tipo: "unir"; ranura; valor: string[]}`, `{tipo: "otrosDatos"; valor: OtroDatoElegido[]}`.
* `datosCruce.ts`: `PESOS`; `reparto(importancias: Importancia[]): number[]` (enteros que suman 100: el resto se da a
  los decimales mayores); `columnasLibres(estado, ranura, actual): string[]`;
  `nombresDatos(estado): string[]`; `datosParaEnviar(estado): Pick<SolicitudCruce, "unir_a" | "unir_b" | "otros_datos">`.

- [ ] **Paso 1: pruebas de lógica.** `reparto(["media"])` = `[67, 33]`; `["baja"]` = `[80, 20]`; `["alta"]` = `[57, 43]`;
  `["media", "media", "media"]` suma 100. Unir, cambiar un dato o su importancia quita resultado y decisiones;
  mover el umbral, no. Elegir como principal o exacta una columna usada en otro sitio la quita de allí. Un
  archivo nuevo en A deja vacías sus columnas de cada dato, y `puedeAvanzar(…, 2)` es falso hasta elegirlas o
  quitar el dato. Lo mismo con una configuración a la que le falta una columna. Cargar otra configuración
  sustituye los datos.
- [ ] **Paso 2: prueba de pantalla.** Con archivos propios: unir dos columnas, «Comparar también» el domicilio, ver
  «Nombre 67 % · Domicilio 33 %», pasar a Alta y ver 57 %, quitarlo y volver a ponerlo; aviso con una columna de
  fechas; cruzar, y que gane el homónimo correcto; guardar la configuración, usarla en otra sesión y dar lo
  mismo. En 375 px, `cabe`.
- [ ] **Paso 3:** `npm run probar`. Esperado: fallan las nuevas.
- [ ] **Paso 4: implementar.** «Dato principal» con «Unir otra columna» y un botón para quitar cada unida.
  `PanelOtrosDatos`: por dato, sus columnas de A y de B, `Ejemplos` y `ControlSegmentado` de importancia; al
  añadir o quitar, el foco pasa al dato nuevo o al botón «Comparar otro dato». Textos de la spec §6. Paso 3
  nombra los datos que se comparan. `Paso4Salida` guarda la configuración con ellos. `AsistenteCruce.tsx:97`
  trata las dos acciones nuevas como `columna`.
- [ ] **Paso 5:** `npm run verificar` y `npm run probar`, en verde. **Paso 6: commit** «Cruzar: elegir varios datos».

---

### Task 7: Resultado y revisión

**Files:** Modify `frontend/src/pasos/Paso4Salida.tsx`, `frontend/src/componentes/{TablaVistaPrevia,PanelRevision}.tsx`.
Test `frontend/pruebas/pantallas/tareas.spec.ts`, `trabajo.spec.ts`.

**Interfaces — Consumes:** `parecidos`, `conteos.incompletas`, `nombresDatos`.

- [ ] **Paso 1: pruebas de pantalla.** Bajo la fila, «NOMBRE 100 · DOMICILIO 40» y «DOMICILIO: faltó»; el filtro
  «Faltó un dato» con su cuenta y su lista, y que no salga con un solo dato; en el panel, el parecido por dato en
  la actual y en los candidatos; buscar por el domicilio; «Usar ésta» cambia los parecidos de la fila; el `.csv`
  descargado lleva las columnas nuevas, y el texto de encima de la descarga las menciona.
- [ ] **Paso 2:** rojo. **Paso 3:** implementar con un componente `Parecidos({nombres, valores})` usado en los tres
  sitios. **Paso 4:** verde, también en `celular`.
- [ ] **Paso 5: ver la aplicación** en el navegador (servidor `cruce-fuzzy`) a tamaño normal, en 375 px y en oscuro.
- [ ] **Paso 6: commit** «Cruzar: el parecido de cada dato en el resultado».

---

### Task 8: Medición y documentación

**Files:** Modify `backend/tests/benchmark.py`, `backend/servicios/cruce_varios.py` (el factor de `prever_varios`),
`docs/convenciones/{decisiones,rendimiento,estructura}.md`, `README.md`, `CLAUDE.md`.

- [ ] **Paso 1:** `ejecutar_varios(tamanos)` en el benchmark, opción `--varios`: 20 000 filas con el nombre solo, con
  dos medios y con dos altos; y con columna exacta, 100 000 filas por folio y por fecha, frente a la exacta de
  hoy. Todo en un minuto o poco más.
- [ ] **Paso 2: comprobar los topes.** Dos medios ≤ 1,5 × el nombre solo. Exacta con dos medios ≤ 3 × la exacta de
  hoy. El cruce de siempre, alternando con `main`, sin diferencia fuera del ruido. Si uno no se cumple, se busca
  la causa; el tope no se cambia.
- [ ] **Paso 3:** ajustar el factor con lo medido: la previsión queda entre la mitad y el doble del tiempo real en
  las tres combinaciones.
- [ ] **Paso 4: documentar.** README (Cruzar, descarga, cifras y pruebas); `decisiones.md`, una fila por: pesos
  fijos, lo que falta no cuenta, principal obligatorio, total hacia abajo, corte sin pérdida frente a todo con
  todo, tandas, «S/D», columna una sola vez, versión 1; `rendimiento.md` con las cifras; y el número de decisiones
  en `CLAUDE.md`.
- [ ] **Paso 5:** todas las comprobaciones. **Paso 6: commit** «Cruzar por varias columnas: cifras y documentación».

## Al terminar

* Suite completa, `npm run verificar`, `npm run probar`; después, la revisión independiente de la rama.
* No se comprueba aquí: el tiempo en la Raspberry.

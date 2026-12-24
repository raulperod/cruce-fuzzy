# Depurar el archivo en «Encontrar duplicados»: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objetivo:** descargar el archivo sin las filas repetidas, eligiendo cuál se conserva en cada grupo.

**Arquitectura:** la tabla de grupos no se toca. El navegador guarda la regla y las decisiones y las envía;
un servicio nuevo calcula con ellas qué filas se conservan, y de ahí salen la vista previa y el archivo. No
hay rutas nuevas.

**Tecnologías:** Python 3.13, polars, numpy, FastAPI, pydantic; React + TypeScript.

**Spec:** `docs/superpowers/specs/2026-12-23-depurar-duplicados-design.md`

## Restricciones globales

* Todo en español; los errores dicen qué pasó y qué hacer.
* Las descargas `duplicados` y `todas` son idénticas a las de hoy. `buscar_duplicados` y `resultado.tabla`
  no cambian.
* Reglas: `completa` (por defecto), `primera`, `ultima`, `reciente`.
* Como máximo 5 000 decisiones por petición, una por grupo, y 1 000 filas en `conservar`.
* Un grupo «revisar» sin decidir conserva todas sus filas. Un grupo nunca se queda sin filas.
* Los registros llevan cuántas (`quitadas`, `decisiones`), nunca cuáles ni nombres de columna.
* `servicios/` no importa nada de FastAPI. Sin dependencias nuevas. Datos ficticios en las pruebas.
* Antes de cada commit: pytest, `ruff check .`, `ruff format --check .` y `mypy .` desde `backend/`; si se
  tocó la interfaz, `npm run verificar` y `npm run build`. Los commits son locales.

## Puntos de atención

1. **Otro archivo con las mismas filas y columnas**, subido con el resultado abierto: 400, nunca depurar a
   otras personas (tareas 3 y 4).
2. **Fechas mezcladas** (de Excel, en texto, con hora, ilegibles) en la misma columna: se leen valor a valor
   y una ilegible no gana nunca (tarea 1).
3. **La fila de la regla fuera de la primera página** de un grupo grande: el panel la conserva marcada al
   guardar (tareas 3 y 7).
4. **Cambiar la regla con grupos decididos**, o con una respuesta en camino: lo decidido no se mueve y una
   respuesta vieja no pisa a la nueva (tareas 1 y 7).
5. **Una columna del archivo llamada `GRUPO`, `DECISION`…**: ni se pierde ni se confunde (tarea 2).

---

### Task 1: Qué filas se conservan

**Files:**
- Create: `backend/servicios/depuracion.py`
- Modify: `backend/servicios/normalizacion.py`
- Test: `backend/tests/test_depuracion.py`, `backend/tests/test_normalizacion.py`

**Interfaces:**
- Consumes: `ResultadoDuplicados.tabla` (`fila`, `grupo`, `parecido`, `revisar`), `errores.DecisionNoValida`.
- Produces:
  - `normalizacion.sin_dato(serie: pl.Series) -> pl.Series` (booleana, sin nulos) y
    `normalizacion.fechas_de(serie: pl.Series) -> pl.Series` (`Datetime("us")`, nula si no se lee).
    `clave_exacta` pasa a apoyarse en las dos, sin cambiar lo que da.
  - `Regla = Literal["completa", "primera", "ultima", "reciente"]`
  - `DecisionGrupo(grupo: int, conservar: tuple[int, ...] = (), todas: bool = False)`, dataclass congelada.
  - `contar_vacias(marco: pl.DataFrame) -> pl.Series` (`UInt32`, celdas sin dato por fila).
  - `Depuracion`: `tabla` (`fila`, `grupo`, `revisar`, `conserva`, `propuesta`, `a_mano`; las tres últimas,
    booleanas sin nulos) y `quitadas`, `quedan`, `pendientes`, `decididos`, `sin_fecha` (enteros).
  - `depurar(tabla, decisiones: Sequence[DecisionGrupo], regla: Regla, vacias: pl.Series, fechas: pl.Series | None) -> Depuracion`.
    `vacias` y `fechas` van alineadas con las filas del archivo.
  - `siguiente_por_revisar(depuracion: Depuracion, grupo: int | None) -> int | None`

- [ ] **Paso 1: pruebas que fallan de `normalizacion`.** Para texto, enteros, decimales con `NaN`, fechas y
  una columna toda nula: `sin_dato(s)` es igual a `clave_exacta(s) == ""`. `fechas_de(["05/03/1980",
  "1980-03-05 00:00:00", "05/03/1980 14:30", "05/03/80", "S/D", "31/02/1980", None])` da 5 de marzo a las
  00:00, lo mismo, las 14:30 y cuatro nulos. Una columna `Date` se convierte; una de números, toda nula.
- [ ] **Paso 2: verlas fallar.** `pytest tests/test_normalizacion.py -q` → `ImportError`.
- [ ] **Paso 3: escribir las dos funciones** sacándolas de `clave_exacta`. Verde, con las pruebas de siempre
  de `clave_exacta` sin tocar.
- [ ] **Paso 4: pruebas que fallan de `depurar`.** Tabla de 8 filas: grupo 1 = filas 0, 2, 5; grupo 2 =
  filas 1, 3 (`revisar`); filas 4, 6, 7 sin grupo. Vacías: `[2, 0, 1, 0, 0, 1, 0, 0]`.
  - `test_completa_y_su_empate`: del grupo 1 queda la 2 (empata con la 5; gana la primera).
  - `test_primera_y_ultima`: quedan la 0 y la 5.
  - `test_reciente`: con fechas 1990, 2001 y 2001 en las filas 0, 2 y 5, queda la 2; si la 2 es nula, la 5.
  - `test_grupo_sin_ninguna_fecha`: decide `completa` y `sin_fecha == 1`.
  - `test_por_revisar_no_se_toca`: el grupo 2 conserva la 1 y la 3, `pendientes == 1`, y su `propuesta` es
    la 1.
  - `test_decidir`: `DecisionGrupo(2, (3,))` quita la 1; con `(1, 3)` o `todas=True` no quita ninguna; en
    los tres, `pendientes == 0` y `a_mano` verdadero en las filas del grupo.
  - `test_cambiar_la_regla_no_mueve_lo_decidido`: con `DecisionGrupo(1, (0,))`, las cuatro reglas dejan la 0.
  - `test_no_validas`: grupo 9, grupo repetido, `conservar` vacío sin `todas`, fila de otro grupo, fila
    repetida: `DecisionNoValida`.
  - `test_siguiente_da_la_vuelta`: con grupos por revisar 2, 5 y 7, tras 5 va 7, tras 7 va 2, sin grupo va 2;
    decididos todos, `None`.
  - `test_al_azar_contra_una_version_ingenua`: 200 casos con semilla fija; `quitadas + quedan` da las filas,
    ningún grupo queda vacío, y `conserva` es igual a la de una referencia fila a fila escrita en la prueba.
- [ ] **Paso 5: verlas fallar, escribir `servicios/depuracion.py`, verde.** Sin bucles por fila: la propuesta
  sale de ordenar (`grupo`, fecha descendente con nulos al final si toca, vacías, fila) y tomar la primera de
  cada grupo. Con `ultima`, fila descendente.
- [ ] **Paso 6: commit** «Duplicados: qué filas se conservan en cada grupo».

### Task 2: Los archivos

**Files:**
- Modify: `backend/servicios/depuracion.py`
- Test: `backend/tests/test_depuracion.py`

**Interfaces:**
- Consumes: `Depuracion`; `escribir_libro_xlsx` y `escribir_csv` de `generacion_salida`.
- Produces:
  - `tabla_depurada(originales: pl.DataFrame, depuracion: Depuracion) -> pl.DataFrame`
  - `tabla_quitadas(originales: pl.DataFrame, depuracion: Depuracion) -> pl.DataFrame`

- [ ] **Paso 1: pruebas que fallan.**
  - `test_depurada`: mismas columnas, tipos y orden que el original, sin las filas quitadas; las filas sin
    grupo siguen.
  - `test_quitadas`: columnas `FILA_ORIGINAL`, `GRUPO`, `SE_CONSERVO`, `DECISION` y las del archivo; por
    grupo y fila. Con el grupo 1 de la tarea 1 y `completa`: filas `2` y `7` (la 1 es la cabecera),
    `SE_CONSERVO == "4"`, `DECISION == "REGLA"`. Decidido a mano, `A MANO`; conservando dos, `"2, 4"`.
  - `test_quitadas_con_muchas_conservadas`: con 23 conservadas, los 20 primeros números y « y 3 más».
  - `test_quitadas_con_choque_de_nombre`: una columna `GRUPO` del archivo queda igual y la añadida es
    `GRUPO_DUP`.
  - `test_sin_nada_que_quitar`: `tabla_quitadas` tiene 0 filas.
- [ ] **Paso 2: verlas fallar, implementar, verde.** El sufijo `_DUP` sale de la misma función que
  `construir_salida` (se saca a nivel de módulo en `duplicados.py`).
- [ ] **Paso 3: commit** «Duplicados: el archivo depurado y las filas quitadas».

### Task 3: Vista previa

**Files:**
- Modify: `backend/modelos/duplicados.py`, `backend/rutas/duplicados.py`, `backend/servicios/duplicados.py`
  (campos `huella: object` y `vacias: pl.Series | None` en `ResultadoDuplicados`)
- Test: `backend/tests/test_api_depuracion.py`

**Interfaces:**
- Produces:
  - `DecisionGrupoEntrada`: `grupo: Posicion`, `conservar: list[Posicion]` (máx. 1 000), `todas: bool`.
  - `ConDepuracion` (base de las dos solicitudes): `regla`, `columna_fecha: NombreColumna | None`,
    `decisiones` (máx. 5 000). Con `reciente` y sin columna, 422.
  - `SolicitudVistaPreviaDuplicados` añade `grupo: Posicion | None`.
  - `RespuestaVistaPreviaDuplicados(RespuestaVistaPrevia)`: `detalles: list[DetalleFilaDuplicada]` (`fila`,
    `grupo`, `conserva`, `decidido`), `conteos: ConteosDepuracion` (`quitadas`, `quedan`, `pendientes`,
    `decididos`, `sin_fecha`), `siguiente: int | None`, `propuesta: int | None`.
  - `_depurar(sesion, resultado, solicitud) -> Depuracion` en la ruta, que también usa la tarea 4.

- [ ] **Paso 1: pruebas que fallan.** Con un archivo de 9 filas, un grupo normal y dos por revisar:
  - `test_sin_nada_elegido_propone_la_mas_completa`: `columnas`, `filas` y `total` como hoy, `conteos` y
    `detalles` de la regla.
  - `test_cada_regla`, `test_reciente_con_fechas_mezcladas`, `test_columna_sin_fechas` (400, dice que elija
    otra), `test_columna_de_fecha_que_no_existe` (400).
  - `test_un_solo_grupo`: `grupo` da sólo sus filas, `propuesta` y `siguiente`; con `limite=1`, `propuesta`
    sigue viniendo. Un grupo que no existe, 404.
  - `test_decidir_no_mueve_la_lista`: el filtro `revisar` da las mismas filas y en el mismo orden.
  - `test_otro_archivo_subido_despues`: con las mismas filas y columnas, 400 `DECISION_NO_VALIDA`, con y sin
    decisiones.
  - `test_no_validas`: 5 001 decisiones, 1 001 filas, `reciente` sin columna: 422.
  - En `test_api_acceso.py`, la lista de «sesión de otra persona» incluye la vista previa de duplicados; si
    falta, se añade.
- [ ] **Paso 2: verlas fallar, implementar, verde.** La huella se toma antes de leer el archivo, como en
  `rutas/cruce.py`. `vacias` se cuenta una vez, sólo en las filas con grupo (0 en las demás), y se guarda en el
  resultado. Todo en `asyncio.to_thread`.
- [ ] **Paso 3: commit** «Duplicados: la vista previa dice qué fila se conserva».

### Task 4: Descarga y registro

**Files:**
- Modify: `backend/modelos/duplicados.py`, `backend/rutas/duplicados.py`, `backend/rutas/generacion.py`,
  `backend/rutas/salida.py` (la entrega), `backend/servicios/sesiones.py`, `backend/servicios/actividad.py`
- Test: `backend/tests/test_api_depuracion.py`, `backend/tests/test_api_actividad_apuntes.py`

**Interfaces:**
- Consumes: `_depurar`, `tabla_depurada`, `tabla_quitadas`.
- Produces: `SolicitudSalidaDuplicados(ConDepuracion)` con `filas: Literal["duplicados", "todas", "depurado",
  "quitadas"]`; `lanzar_generacion(..., quitadas: int = 0)` y `Descarga.quitadas`, como `decisiones`.

- [ ] **Paso 1: pruebas que fallan.**
  - `test_depurado_xlsx`: hojas `Resultado` y `Quitadas`; sin nada que quitar, sólo la primera.
  - `test_depurado_csv` y `test_quitadas_csv`: nombres `padron_depurado.csv` y `padron_quitadas.csv`.
  - `test_las_descargas_de_hoy_no_miran_la_regla`: `duplicados` y `todas` dan los mismos bytes en `.csv` con y
    sin regla y decisiones.
  - `test_formulas_escapadas_en_quitadas`, `test_tope_de_excel` (con el tope bajado, error de la tarea y no
    un archivo a medias), `test_otro_archivo_subido_despues` (400 sin encolar).
  - `test_nada_que_quitar_en_quitadas`: 400 que lo dice.
  - Registro: `TRABAJO_LANZADO` y `RESULTADO_DESCARGADO` con `quitadas` y `decisiones`, sólo cifras; con la
    base ocupada, 503 y ni se encola ni se entrega.
- [ ] **Paso 2: verlas fallar, implementar, verde.** El peso se calcula con las celdas de las dos hojas.
- [ ] **Paso 3: commit** «Duplicados: descargar el archivo depurado».

### Task 5: Configuraciones guardadas

**Files:**
- Modify: `backend/modelos/configuracion.py`, `backend/servicios/configuraciones.py`,
  `frontend/src/tipos/configuracion.ts`
- Test: `backend/tests/test_api_configuracion.py`, `backend/tests/test_configuraciones.py`

**Interfaces:**
- Produces: `ConfiguracionDuplicados` añade `regla: Regla = "completa"` y `columna_fecha: NombreColumna |
  None = None`; con `reciente` y sin columna, no vale. `columna_fecha` se resuelve como campo de la ranura `a`.

- [ ] **Paso 1: pruebas que fallan**: una configuración sin los campos nuevos da `completa`; con `reciente`
  resuelve la columna; si falta en el archivo, el campo sale como no encontrado; `reciente` sin columna se
  rechaza.
- [ ] **Paso 2: verlas fallar, implementar, verde, commit** «Duplicados: la regla va en las configuraciones».

### Task 6: Estado y llamadas de la interfaz

**Files:**
- Modify: `frontend/src/tipos/duplicados.ts`, `frontend/src/servicios/api.ts`,
  `frontend/src/estado/duplicados.ts`, `frontend/src/componentes/useVistaPorPartes.ts`, `frontend/src/App.tsx`

**Interfaces:**
- Produces:
  - Estado: `regla`, `columnaFecha: string | null`, `decisiones: DecisionGrupo[]`, `formato`, `filasSalida`,
    `avisoRegla: string | null`. Acciones `regla` (con su columna), `decisiones` (con `idTarea`: se ignora si
    no es la actual) y `salida`.
  - `sinResultado()` borra `decisiones` y conserva la regla; un archivo nuevo la devuelve a `completa` si la
    columna de fecha ya no está.
  - `conDecision(lista, decision)` y `sinDecision(lista, grupo)`; `MAX_DECISIONES = 5000`.
  - `useVistaPorPartes` devuelve además `actualizar(cambio: (datos: T) => T)`.

- [ ] **Paso 1: guion del reductor que falla**, en el scratchpad (esbuild y node): cada acción; un estado
  guardado por la versión anterior, sin los campos nuevos; `decisiones` de otra tarea; `descargado` pasa a
  falso con regla, decisión o elección de descarga; configuración con la columna ausente.
- [ ] **Paso 2: implementar, guion en verde, `npm run verificar`.** «Descargar y terminar» usa `formato`,
  `filasSalida`, la regla y las decisiones del estado.

### Task 7: Pantalla

**Files:**
- Create: `frontend/src/duplicados/PanelGrupo.tsx`, `frontend/src/duplicados/ReglaConservar.tsx`
- Modify: `frontend/src/duplicados/PasoResultado.tsx`, `frontend/src/duplicados/AsistenteDuplicados.tsx`,
  `frontend/src/componentes/TablaVistaPrevia.tsx`

**Interfaces:**
- Consumes: todo lo de la tarea 6; `useClicFuera`, `useVistaPorPartes`, `Etiqueta`, `Dialogo`.
- Produces: el comportamiento de la sección 6 de la spec.

- [ ] **Paso 1: arnés que falla**, en el scratchpad (la pantalla real en Edge sin ventana, `fetch` simulado que
  retiene respuestas): decidir y pasar al siguiente; decidir un grupo normal cierra; dos clics seguidos;
  intentar cerrar con la decisión en camino; cambiar la regla con una respuesta vieja en camino; la propuesta
  fuera de la primera página se conserva al guardar; decisión rechazada; ningún bucle de peticiones en reposo.
- [ ] **Paso 2: implementar.** «Revisar» se apaga mientras llega otra página o lista. El panel lleva la clave
  por número de grupo. Buscar de nuevo, o cambiar algo que descarta el resultado, pregunta antes si hay
  decisiones; `despachar` hacia los pasos es estable (`useCallback`): en «Cruzar», uno nuevo en cada dibujo
  causó un bucle de peticiones.
- [ ] **Paso 3: arnés en verde, tipos y build.** Recorrido en el navegador con datos ficticios: las cuatro
  reglas, el panel, las tres descargas, recargar la página, configuración guardada, 375 px y sólo teclado.
- [ ] **Paso 4: commit** de las tareas 6 y 7: «Duplicados: elegir qué fila se conserva y descargar depurado».

### Task 8: Medición y documentación

**Files:**
- Modify: `backend/tests/benchmark.py` (`--depurar`), `README.md`, `CLAUDE.md` (cuenta de decisiones),
  `docs/convenciones/decisiones.md`, `docs/convenciones/rendimiento.md`, `docs/convenciones/estructura.md`

- [ ] **Paso 1: medir** 100 000 filas × 10 columnas por la API, dos rondas. Metas de la spec: menos de 1,5 s la
  primera vista previa y de 0,5 s las siguientes, también con 5 000 decisiones; la búsqueda, como en `main`,
  alternando. Si no se cumple, se perfila antes de seguir.
- [ ] **Paso 2: documentar** según la sección 10 de la spec, con las cifras medidas y la cuenta de pruebas.
- [ ] **Paso 3: verificación completa y commit** «Duplicados: medición y documentación de la depuración».

## Al terminar

Revisión independiente de toda la rama, una sola pasada de arreglos con su prueba en rojo, y se pregunta antes
de unir o subir nada.

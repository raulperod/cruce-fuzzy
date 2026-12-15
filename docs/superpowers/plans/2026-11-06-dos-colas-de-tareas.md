# Dos colas de tareas — plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** sustituir el grupo de un hilo de las tareas por dos colas («pesada» de 2 hilos y «ligera» de 1), con turnos justos por persona, para que lo rápido no espere, dos personas crucen a la vez y nadie acapare.

**Architecture:** el cambio vive en `servicios/tareas.py`, donde un planificador propio con un solo cerrojo sustituye al `ThreadPoolExecutor`. `RegistroTareas.lanzar` recibe dueño y peso. El dueño lo pone `lanzar_trabajo` (`rutas/dependencias.py`) a partir de la sesión. El peso lo estima cada ruta con una función pequeña y los umbrales de `config.py`. Una medición decide, con reglas fijadas en la spec, si cada cruce limita sus núcleos y si las copias grandes con openpyxl son exclusivas.

**Tech Stack:** Python 3.13/3.14, `threading`, FastAPI, pytest, rapidfuzz, openpyxl.

**Spec:** `docs/superpowers/specs/2026-11-06-dos-colas-de-tareas-design.md`

## Global Constraints

* Todo en español (CLAUDE.md, «Idioma»). Los registros del servidor sólo llevan metadatos (regla de seguridad 4).
* Al terminar cada tarea, desde `backend/`: `pytest`, `ruff check .`, `ruff format --check .` y `mypy .`, todo en verde. Si se toca la ruta caliente, también `tests/benchmark.py`, comparado con las cifras de referencia de CLAUDE.md.
* Sin dependencias nuevas. Un solo proceso.
* El proyecto **no es un repositorio git**: cada tarea termina con una foto del árbol y su línea en el ledger.
* **No empezar** mientras la sesión de las «reglas de captura» siga cambiando `config.py`, `errores.py`, `modelos/` o `rutas/consolidacion.py`, ni mientras `mypy` no esté en verde (spec §9).
* Valores fijados por la spec:
  * `hilos_pesados = 2` y `hilos_ligeros = 1`, los dos con `ge=1`;
  * `ligero_max_comparaciones = 50_000_000`;
  * `ligero_max_celdas_xlsx = 500_000`;
  * `ligero_max_celdas_openpyxl = 100_000`;
  * «trabajo ligero lento» a partir de 5 s;
  * memoria: tope de 4,5 GB; exclusiva a partir de 1 000 000 de celdas;
  * núcleos: la opción (b) si el `.csv` tarda más del doble o el total empeora más de un 10 %.
* Nunca usar ni borrar `%TEMP%\cruce_fuzzy`, ni escribir en `backend/datos`. Servidores de prueba sólo en 81xx.

## Review Focus

1. **Un trabajo que termina con excepción, o que se cancela antes de empezar.** La cuenta de «en marcha» de su dueño baja siempre; si no, esa persona quedaría sin turno para siempre (Tarea 1, `test_un_fallo_no_deja_al_dueno_sin_turno`).
2. **Muchos trabajos de una sesión que se retira a la vez.** Ninguno queda en cola para siempre ni bloquea el apagado (Tarea 1, `test_cerrar_con_trabajos_en_las_dos_colas`).
3. **Un ligero lanzado justo cuando un hilo pesado queda libre.** No se duplica (lo ejecuta un solo hilo) ni se pierde (Tarea 1, `test_cada_trabajo_se_ejecuta_una_sola_vez`, con 200 trabajos y los tres hilos).
4. **Estimaciones con cifras que faltan:** una ranura sin columna o un base sin leer. Cuentan como pesado, sin lanzar un error (Tarea 2, `test_sin_cifras_es_pesado`).
5. **El control de usuarios apagado con varias pestañas.** Cada sesión es un dueño distinto, y una pestaña con muchos trabajos no deja sin turno a otra (Tarea 1, `test_con_el_control_apagado_cada_sesion_es_un_dueno`).

---

### Task 1: el planificador de dos colas

**Files:**
- Modify: `backend/servicios/tareas.py`, `backend/config.py` (`hilos_tareas` → `hilos_pesados`, `hilos_ligeros`), `backend/rutas/dependencias.py` (`lanzar_trabajo`)
- Create: `backend/tests/test_tareas.py`
- Modify (sólo si dependían del hilo único): las pruebas que lo asuman, diciendo en el informe por qué.

**Interfaces:**
- Produces:
  - `Peso = Literal["pesado", "ligero"]` en `servicios/tareas.py`.
  - `RegistroTareas(hilos_pesados: int = 1, hilos_ligeros: int = 1)`.
  - `RegistroTareas.lanzar(sesion, funcion, etiqueta="tarea", al_terminar=None, *, dueno: str, peso: Peso = "pesado") -> Tarea`.
  - `lanzar_trabajo(..., peso: Peso = "pesado")` pasa `dueno=sesion.propietario or sesion.identificador`.
  - `registro_tareas = RegistroTareas(ajustes.hilos_pesados, ajustes.hilos_ligeros)`.
  - Constante `SEGUNDOS_LIGERO_LENTO = 5.0`.

- [ ] **Step 1: Escribir las pruebas que fallan** en `test_tareas.py`. Usan trabajos que esperan a un `threading.Event` (sin `sleep` largos) y un `RegistroTareas` propio de cada prueba, que se cierra al final:
  - `test_turnos_justos_entre_personas`: con 2 hilos pesados, Ana lanza 5 pesados que esperan y Luis lanza 1. Al soltar un trabajo de Ana, el siguiente en empezar es el de Luis.
  - `test_una_persona_sola_usa_los_dos_hilos`: Ana lanza 2 pesados y los dos están en `ejecutando` a la vez.
  - `test_orden_de_lanzamiento_dentro_de_una_persona`.
  - `test_ligero_no_espera_a_los_pesados`: con los 2 hilos pesados ocupados, un ligero pasa a `ejecutando` en menos de 1 s.
  - `test_un_pesado_nunca_entra_en_el_hilo_ligero`: con los 2 pesados ocupados y el ligero libre, un tercer pesado sigue `pendiente`.
  - `test_un_ligero_usa_un_hilo_pesado_libre`: con el hilo ligero ocupado, un segundo ligero empieza en un hilo pesado.
  - `test_un_fallo_no_deja_al_dueno_sin_turno`: un trabajo que lanza una excepción y otro cancelado en cola. Después, los siguientes de ese dueño se ejecutan.
  - `test_cerrar_con_trabajos_en_las_dos_colas`: `cerrar()` vuelve, los que estaban en cola no se ejecutan y `al_terminar` se llamó en los que corrieron.
  - `test_cada_trabajo_se_ejecuta_una_sola_vez`: 200 trabajos cortos mezclados, de 3 dueños, con un contador por trabajo; todos valen 1.
  - `test_con_el_control_apagado_cada_sesion_es_un_dueno`: a través de `lanzar_trabajo`, con dos sesiones sin `propietario`.
  - `test_ligero_lento_queda_en_el_registro`: con `SEGUNDOS_LIGERO_LENTO` parcheada a 0,05 s, un ligero que tarda 0,1 s deja «trabajo ligero lento» con la etiqueta y los segundos, y ningún dato (`caplog`).

- [ ] **Step 2: Ver que fallan**
  Run: `.venv\Scripts\python.exe -m pytest tests/test_tareas.py -v`
  Expected: FAIL por el argumento `dueno` y el constructor nuevo.

- [ ] **Step 3: Implementar el planificador** en `servicios/tareas.py`:
  - Hilos propios con `threading.Thread(daemon=True)`: `hilos_pesados` de clase pesada y `hilos_ligeros` de clase ligera, que se crean al primer uso y se recrean tras `cerrar()`, como hoy `_obtener_ejecutor`.
  - Un `threading.Condition` como único cerrojo.
  - Las colas, como un `dict[Peso, list[_Encargo]]`, con el instante de llegada.
  - `en_marcha: dict[tuple[Peso, str], int]`.
  - La elección sigue spec §3.3. El trabajo se ejecuta fuera del cerrojo; la cuenta baja en un `finally`.
  - `cerrar()` marca el cierre, despierta a todos los hilos y espera a que acaben los que están en marcha. Lo que quedó en cola se descarta sin ejecutarse y sin `al_terminar`, como hoy.
  - El cuerpo de `envoltorio` no cambia. Sólo se añade el aviso de «ligero lento», con `registro.warning("trabajo ligero lento: %s, %.1f s", etiqueta, segundos)`.

- [ ] **Step 4: Ver que pasan, y la suite**
  Run: `.venv\Scripts\python.exe -m pytest -q` (más ruff y mypy)
  Expected: todo en verde. Las pruebas que dependían de un hilo único, ajustadas y explicadas en el informe.

- [ ] **Step 5: Foto y ledger.**

---

### Task 2: el peso de cada trabajo

**Files:**
- Modify: `backend/config.py` (los tres umbrales), `backend/rutas/generacion.py` (`lanzar_generacion` gana `peso`), y las rutas que lanzan: `cruce.py`, `duplicados.py`, `comparacion.py` (cálculo, copia marcada, informe), `union.py` (datos y con formato), `limpieza.py`, `consolidacion.py` (separar y descarga), `salida.py`.
- Create: `backend/servicios/peso.py`, con las estimaciones puras.
- Test: `backend/tests/test_peso.py`, y una prueba por ruta en su `test_api_*.py`.

**Interfaces:**
- Consumes: `Peso` y `lanzar_trabajo(..., peso=)` de la Tarea 1.
- Produces, en `servicios/peso.py`, sin importar FastAPI:
  - `peso_por_comparaciones(comparaciones: int | None) -> Peso`
  - `peso_xlsx(celdas: int | None) -> Peso`
  - `peso_openpyxl(celdas: int | None) -> Peso`
  - `LIGERO: Peso = "ligero"`, para lo que es siempre ligero.

  `None` da `"pesado"`. Los umbrales se leen de `ajustes` en cada llamada.

- [ ] **Step 1: Pruebas que fallan**
  - `test_peso.py`: cada función justo por debajo del umbral (umbral − 1) da ligero, en el umbral da pesado, y `None` da pesado; con los tres umbrales de la spec.
  - En cada `test_api_*.py`, una prueba que parchea `registro_tareas.lanzar` (o `lanzar_trabajo`) para capturar el `peso` y comprueba:
    - el cruce y duplicados, con datos pequeños, dan ligero; con el umbral de comparaciones parcheado a 1, pesado;
    - la descarga generada en `.csv` es ligera; en `.xlsx`, según las celdas;
    - las de openpyxl, según las celdas;
    - comparar (el cálculo) y unir (sólo datos) son ligeros;
    - `test_sin_cifras_es_pesado`: una ruta cuya estimación recibe `None` da pesado.
- [ ] **Step 2: Ver que fallan.**
- [ ] **Step 3: Implementar.**
  - La cifra de cada trabajo, tal como dice spec §4:
    - **cruce:** únicos de A × únicos de B, de lo que ya se calcula al preparar el cruce o de `describir_columnas`; si no está a mano sin leer datos, filas × filas, que es una cota superior y tiende a pesado;
    - **duplicados:** n·(n−1)/2;
    - **xlsx:** filas × columnas de salida;
    - **openpyxl:** filas × columnas del libro.
  - Nunca leer el Parquet entero para estimar (regla de rendimiento 4).
  - `lanzar_generacion(..., peso: Peso)` pasa el peso a `lanzar_trabajo`.
- [ ] **Step 4: Ver que pasan, y la suite.**
- [ ] **Step 5: Foto y ledger.**

---

### Task 3: medir la concurrencia

**Files:**
- Modify: `backend/tests/benchmark.py` (opción `--concurrencia`)

**Interfaces:**
- Consumes: el `registro_tareas` de la Tarea 1 y las funciones reales del cruce, de `generacion_salida.escribir` y de `escritura_base`.

- [ ] **Step 1: Escribir `--concurrencia`.** Mide los cuatro puntos de spec §5.1 con datos sintéticos y `time.perf_counter`:
  - la memoria, como el total del proceso: el pico de `psutil` si ya está instalado; si no, en Windows `ctypes` con `GetProcessMemoryInfo().PeakWorkingSetSize` y en Linux `resource.getrusage(...).ru_maxrss`, porque no hay dependencias nuevas;
  - las dos opciones de núcleos, con un parámetro interno del cruce que permite fijar `workers` sólo para la medición.

  Imprime una línea por medida.
- [ ] **Step 2: Ejecutar**
  Run: `.venv\Scripts\python.exe tests\benchmark.py --concurrencia`
  Expected: las cifras. Copiarlas al informe tal cual.
- [ ] **Step 3: Aplicar las reglas de spec §5.2** y escribir en el informe y en el ledger qué sale:
  - núcleos (a) o (b);
  - memoria por encima o por debajo de 4,5 GB.

  Según eso, la Tarea 4, la 5, las dos o ninguna se hacen o se marcan como «no hace falta», con la cifra que lo justifica.
- [ ] **Step 4: Las cifras a CLAUDE.md** («Cifras de referencia»), con la fecha y la versión de Python.
- [ ] **Step 5: Foto y ledger.**

---

### Task 4 (sólo si la Tarea 3 elige la opción b): los núcleos de cada cruce

**Files:**
- Modify: `backend/servicios/tareas.py` (`pesados_en_marcha() -> int`, público), `backend/servicios/cruce_fuzzy.py` (los `workers=-1` de las líneas ~253 y ~453), `backend/servicios/duplicados.py` (`_hilos`)
- Test: `backend/tests/test_cruce_fuzzy.py`, `test_duplicados.py`

**Interfaces:**
- Produces: `hilos_para_un_bloque() -> int`, igual a `max(1, os.cpu_count() // max(1, pesados_en_marcha()))`, recalculado en cada bloque. Los servicios la reciben como función inyectada (un parámetro con valor por defecto que devuelve −1), para no importar `servicios.tareas` desde el motor.

- [ ] **Step 1: Pruebas que fallan:** con 2 pesados en marcha simulados, el `workers` que recibe `cdist` es `cpu_count // 2`; con 1, `cpu_count`. Los resultados del cruce son idénticos con cualquier `workers` (la misma prueba de determinismo de siempre).
- [ ] **Step 2: Ver que fallan.**
- [ ] **Step 3: Implementar.**
- [ ] **Step 4: Suite y `tests\benchmark.py`** (el cruce de 50 000), comparado con una medición del mismo momento (CLAUDE.md): sin un empeoramiento de más del 20 % con un solo cruce.
- [ ] **Step 5: Foto y ledger.**

---

### Task 5 (sólo si la Tarea 3 mide más de 4,5 GB): las copias grandes, exclusivas

**Files:**
- Modify: `backend/servicios/tareas.py` (`lanzar(..., exclusiva: bool = False)`; la elección se salta las exclusivas mientras haya otra exclusiva en marcha), las rutas de openpyxl de la Tarea 2 (`exclusiva = celdas > 1_000_000`, ajuste `celdas_exclusiva_openpyxl` en `config.py`)
- Test: `backend/tests/test_tareas.py`, y una prueba por ruta en su `test_api_*.py`

- [ ] **Step 1: Pruebas que fallan:**
  - `test_dos_exclusivas_nunca_a_la_vez`: con 2 hilos pesados libres, la segunda exclusiva espera y un pesado normal lanzado después sí entra.
  - El umbral, en cada ruta.
- [ ] **Step 2: Ver que fallan.**
- [ ] **Step 3: Implementar.**
- [ ] **Step 4: Repetir el punto 3 de la medición** con la marca: el pico, por debajo de 4,5 GB. Suite.
- [ ] **Step 5: Foto y ledger.**

---

### Task 6: `comprobar.sh --pruebas` y la documentación

**Files:**
- Modify: `comprobar.sh` (en `--pruebas`, después del benchmark de siempre, `tests/benchmark.py --concurrencia` en el mismo venv aislado, con su `if` y su mensaje), `backend/tests/test_scripts.py`, `README.md`, `CLAUDE.md`

- [ ] **Step 1: Prueba de texto que falla** en `test_scripts.py`: `comprobar.sh` lanza `benchmark.py --concurrencia` dentro del bloque de `--pruebas`, cuenta su fallo con `if`, y no compara con las cifras del PC.
- [ ] **Step 2: Ver que falla.**
- [ ] **Step 3: Implementar y documentar:**
  - **CLAUDE.md:**
    - en «Decisiones ya tomadas»: las dos colas, los turnos, el préstamo de lo ligero, los umbrales, lo que decidió la medición con su cifra, y que `hilos_tareas` desaparece;
    - la tabla de configuración;
    - la fila «Sondeo del progreso» y la de las generaciones (que hoy hablan de «la cola de un hilo»), al día;
    - las tablas de pruebas.
  - **README:** «Configuración», la sección de rendimiento y las tablas de pruebas, iguales a las de CLAUDE.md.
- [ ] **Step 4: Suite, ruff, mypy y `bash -n comprobar.sh`.** Que las dos tablas coincidan.
- [ ] **Step 5: Foto y ledger.**

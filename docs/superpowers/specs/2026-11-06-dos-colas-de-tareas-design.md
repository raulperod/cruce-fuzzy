# Dos colas de tareas — especificación

Pieza 4 del servidor de la oficina en la Raspberry Pi 5 (1, usuarios y acceso; 2, despliegue; 3, registro
de actividad; con el acceso desde fuera por Cloudflare entre medias). Fecha: 6 de noviembre de 2026.
Enfoque aprobado: **A, dos colas («pesada» y «ligera») con turnos justos por persona**.

---

## 1. Para qué

Hoy todos los trabajos en segundo plano (cruce, duplicados, comparar, unir, limpiar, separar, las dos
copias con formato y las cinco descargas generadas) comparten **un grupo de un hilo**
(`hilos_tareas = 1`, `servicios/tareas.py`). Un cruce de un minuto hace esperar a cualquier otra cosa de
cualquier persona, también un `.csv` que tarda un cuarto de segundo.

### Lo que dijo la persona usuaria

* Lo rápido (una descarga `.csv`, un resultado pequeño) no debe esperar detrás de un cruce largo.
* Si dos personas lanzan un cruce, la segunda empieza sin esperar a que termine la primera.
* Nadie acapara la cola: quien lanza muchos trabajos no deja a los demás detrás de todos ellos.
* En un momento de mucho uso coinciden **2 o 3 personas**.
* «Ver la cola» (el puesto y lo que falta) **no** entra.

### Lo que se supone

* Se sigue en **un solo proceso** (`--workers 1`, decisión ya tomada): el estado vive en memoria.
* La Pi 5 tiene 4 núcleos y 8 GB; el servicio, `MemoryMax=6G`.
* «Aplicar» de Consolidar sigue dentro de la petición, fuera de las colas (decisión ya tomada).

### Éxito

1. Con dos cruces grandes en marcha, un `.csv` que se pide empieza a generarse en menos de 1 s.
2. Dos personas que lanzan un cruce a la vez ven las dos barras avanzar desde el principio.
3. Si una persona tiene cinco trabajos pesados en cola y otra lanza uno, el de la segunda empieza en
   cuanto quede libre un hilo pesado.
4. Ningún hilo está parado mientras haya un trabajo que pueda hacer.
5. La memoria total del proceso, en el peor caso medido, no pasa de 4,5 GB (deja 1,5 GB de los 6).

---

## 2. Alcance

**Entra:** el planificador de dos colas en `servicios/tareas.py`; quién es el dueño y cuánto pesa cada
trabajo, al lanzarlo; los umbrales y los hilos en `config.py`; la medición `benchmark.py --concurrencia`
y su paso en `comprobar.sh --pruebas`; lo que la medición decida (§5); pruebas y documentación.

**No entra:** mostrar el puesto en la cola; procesos separados; mover «aplicar» de Consolidar a una
cola; cambiar la interfaz (el progreso, «en cola», cancelar y el sondeo siguen igual).

---

## 3. El planificador

### 3.1 Colas e hilos

| Cola | Hilos (`config.py`) | Para |
|---|---|---|
| Pesada | `hilos_pesados = 2` (`ge=1`) | lo que tarda segundos o minutos |
| Ligera | `hilos_ligeros = 1` (`ge=1`) | lo que tarda menos de unos 2 s |

`hilos_tareas` desaparece (su único uso es el grupo de hoy). Los dos ajustes van con su variable
`CRUCE_…` en las tablas de configuración de README y CLAUDE.md.

### 3.2 Lo que lleva cada trabajo

`RegistroTareas.lanzar` gana dos argumentos con nombre:

* `dueno: str`: la persona que entró (su usuario). Con el control de usuarios apagado, el identificador
  de la sesión de trabajo. Lo pone `lanzar_trabajo` (`rutas/dependencias.py`), que ya conoce la sesión
  y la persona; las rutas no lo pasan a mano.
* `peso: Literal["pesado", "ligero"]`: lo decide la ruta al lanzar (§4). Por defecto `"pesado"`.

### 3.3 Cómo se elige el siguiente

Cuando un hilo queda libre (o llega un trabajo y hay un hilo libre), bajo **un solo cerrojo** del
planificador:

1. Un hilo **pesado** toma de la cola pesada; si está vacía, de la ligera (préstamo).
2. Un hilo **ligero** toma sólo de la cola ligera. Un trabajo pesado nunca entra en el hilo ligero.
3. Dentro de una cola se elige la persona con **menos trabajos en marcha en esa cola**; a igualdad, la
   que tiene el trabajo que **lleva más tiempo esperando**. De esa persona, su trabajo más antiguo.

El trabajo se ejecuta **fuera** del cerrojo. Sale de la cola al tomarlo, y la cuenta de «en marcha» de
su dueño baja al terminar (bien, fallo o cancelado), en un `finally`.

Consecuencia: una persona sólo tiene dos pesados a la vez si nadie más espera; si sólo hay trabajo
suyo, usa los dos hilos.

### 3.4 Lo que no cambia

`Tarea`, sus estados (`pendiente` = «en cola»), el progreso, la estimación por fase, `al_terminar`, el
registro de actividad, la cancelación y `cerrar`. Cancelar un trabajo en cola lo marca y el hilo que lo
tome lo da por cancelado sin ejecutarlo (como hoy); retirar una sesión cancela los suyos de las dos colas.

---

## 4. Qué es pesado y qué es ligero

El objetivo: lo ligero tarda menos de unos **2 s** en el PC de desarrollo. La cifra que se mide la
conoce la ruta al lanzar. Los umbrales viven en `config.py` y se confirman midiendo (§5).

| Trabajo | Cifra | Ligero si | Ajuste |
|---|---|---|---|
| Cruce | únicos de A × únicos de B | < 50 000 000 | `ligero_max_comparaciones` |
| Encontrar duplicados | únicos × (únicos − 1) / 2 | < 50 000 000 | el mismo |
| Comparar dos versiones (el cálculo) | — | siempre | |
| Unir, sólo datos | — | siempre | |
| Limpiar: el cálculo y la salida `.csv` | — | siempre | |
| Descargas generadas en `.csv` | — | siempre | |
| Descargas generadas en `.xlsx` | filas × columnas de la salida | < 500 000 | `ligero_max_celdas_xlsx` |
| Con openpyxl celda a celda: separar, la copia marcada, unir con formato, la copia de limpiar (`.xlsx`), la descarga de Consolidar con formato | filas × columnas del libro | < 100 000 | `ligero_max_celdas_openpyxl` |

Reglas:

* Lo que la ruta no estime cuenta como **pesado**.
* Un ligero que tarda más de lo previsto termina en su hilo. Si pasa de 5 s, el registro del servidor
  anota «trabajo ligero lento» con la etiqueta, la cifra y los segundos (sólo metadatos, regla 4).
* La estimación de cada trabajo es una función pequeña junto a la ruta que lo lanza.

---

## 5. Medir y decidir

### 5.1 La medición

`tests/benchmark.py --concurrencia` (no es una prueba de pytest), en el PC de desarrollo:

1. Dos cruces de 50 000 únicos por lado a la vez, frente a uno detrás de otro: tiempo total.
2. Mientras corren, un `.csv` de 100 000 filas: lo que tarda en empezar y en terminar, frente a solo.
3. Dos copias con openpyxl de 2 000 000 de celdas (el tope `max_celdas_formato`) a la vez: la memoria
   **total** del proceso en su pico (CLAUDE.md, «Sobre medir la memoria»).
4. Las dos opciones de núcleos de §5.2.

### 5.2 Reglas fijadas antes de medir

* **Núcleos por cruce.** (a) `workers=-1` como hoy; (b) cada bloque usa
  `max(1, núcleos // pesados_en_marcha)`, recalculado en cada bloque. Se elige **(b)** si con (a) el
  `.csv` del punto 2 tarda más del doble que solo o el tiempo total del punto 1 empeora más de un 10 %
  respecto a (b); si no, **(a)**.
* **Memoria.** Si el pico del punto 3 pasa de **4,5 GB**, las copias con openpyxl de más de
  **1 000 000 de celdas** se marcan **exclusivas**: nunca dos a la vez; la segunda espera aunque haya un
  hilo pesado libre (el planificador la salta y elige otra). Si no pasa, no hay marca.

### 5.3 En la Pi

`comprobar.sh --pruebas` lanza también `--concurrencia` y muestra sus cifras, sin compararlas con las del
PC. Si en la Pi sale peor, se cambian `CRUCE_HILOS_PESADOS` o los umbrales en `/etc/cruce_fuzzy/entorno`.

Las cifras de 5.1 van a «Cifras de referencia» de CLAUDE.md.

---

## 6. Errores y casos límite

| Situación | Lo que pasa |
|---|---|
| Un trabajo lanza una excepción | Su `Tarea` queda en error como hoy; el hilo sigue y toma el siguiente |
| Cancelar un trabajo en cola | No llega a ejecutarse; queda cancelado |
| Retirar una sesión (terminar, salir, baja, caducidad) | Sus trabajos de las dos colas se cancelan; los de cola no cuentan para los turnos |
| Apagar el servidor | No arranca nada nuevo; lo en marcha termina o se cancela; lo de cola no avisa (como hoy); todo dentro de `TimeoutStopSec=90` |
| Un trabajo sin peso | Pesado |
| Sólo trabajo ligero y el hilo ligero ocupado | Lo toman los hilos pesados libres |

---

## 7. Pruebas

Nuevo `tests/test_tareas.py`, con trabajos de prueba que esperan a una señal (sin `sleep` largos):

* Ana lanza 5 pesados y Luis 1: el de Luis empieza en cuanto se libera el segundo hilo pesado.
* Sólo trabajo de Ana: los dos hilos pesados trabajan a la vez.
* Los trabajos de una persona, en el orden en que los lanzó.
* Un ligero con los dos pesados ocupados empieza enseguida; un pesado nunca entra en el hilo ligero;
  un ligero usa un hilo pesado libre.
* Cancelar en cola, retirar la sesión y cerrar con trabajos en las dos colas: nada se queda colgado y
  `al_terminar` se llama en los que corrieron.
* Con el control apagado, dos sesiones son dos dueños.
* Un fallo en un trabajo no detiene el hilo.
* «Trabajo ligero lento» en el registro, sin datos.

En las pruebas de cada ruta: la estimación del peso justo por debajo y justo por encima de su umbral, y
que lo que no se estima es pesado. Si la medición lo pide, la marca de exclusiva y los núcleos por cruce.

Las pruebas actuales siguen pasando; las que dependían de un hilo único se ajustan y se dice por qué.

---

## 8. Documentación

* CLAUDE.md: «Decisiones ya tomadas» (dos colas, turnos, préstamo de lo ligero, umbrales, lo que decida
  la medición), los ajustes nuevos en la tabla de configuración, las cifras de §5 y las tablas de pruebas.
* README: «Configuración» y la sección de rendimiento con las cifras de concurrencia.

## 9. Condición para implementar

Otra sesión está cambiando ahora `config.py`, `errores.py`, `modelos/` y `rutas/consolidacion.py` (reglas
de captura). La implementación de esta pieza **empieza cuando esa sesión termine** y la suite, ruff y mypy
estén en verde sobre su trabajo.

# Reglas de rendimiento

Parte de las convenciones de [CLAUDE.md](../../CLAUDE.md).

El tiempo de ejecución es un requisito de primer orden, no un adorno.

1. **Deduplicar antes de comparar.** Nunca comparar filas: comparar los valores
   únicos ya normalizados y mapear el resultado de vuelta. El coste es
   cuadrático, así que la deduplicación se nota al cuadrado.
2. **Nunca iterar fila a fila en Python** sobre los datos. Ni
   `process.extractOne` en un bucle, ni `for` sobre un DataFrame. Se usa
   `rapidfuzz.process.cdist` con `dtype=np.uint8` y los `workers` que dé
   `hilos_por_bloque` en cada bloque (desde una ruta, `hilos_para_un_bloque`: los
   núcleos repartidos entre los trabajos pesados en marcha), y numpy para el
   máximo por fila.
3. **Por bloques** de `ajustes.tamano_bloque` consultas: acota la memoria
   (bloque × opciones bytes) y permite informar del progreso.
4. **Leer del Parquet sólo las columnas necesarias.** Nunca cargar el archivo
   entero para mirar una columna.
5. **Normalizar con expresiones de polars**, nunca con un bucle de Python.
6. `pl.Enum`, no `pl.Categorical`: en polars 1.x las categorías de `Categorical`
   viven en una **caché global compartida entre series**, así que los códigos no
   son locales al dato. Esto ya provocó una falla real.
7. Todo lo que sea trabajo de CPU dentro de una ruta va en `asyncio.to_thread`,
   para no bloquear el bucle de eventos.
8. **Un trabajo nuevo en segundo plano se lanza con su peso** (`servicios/peso.py`),
   calculado con lo que ya se sabe, sin leer el Parquet: si no, va a la cola pesada
   y lo rápido de los demás espera detrás. Si escribe con openpyxl, además el tope de
   celdas antes de lanzar y la marca de exclusiva. Lo que tarde menos de unos 2 s
   en la PC puede ir a la ligera; el aviso «trabajo ligero lento» (más de 5 s) dice
   si un umbral se quedó corto.

### Cifras de referencia

No están aquí para documentar la aplicación —de eso se encarga el
[README](../../README.md#rendimiento)— sino para **detectar regresiones**. Si toca la
ruta caliente, ejecute `tests\benchmark.py` y compare:

| Únicos por lado | Comparaciones | Tiempo del cruce |
|---|---|---|
| 10 000 | 100 millones | 0,5 s |
| 50 000 | 2 500 millones | 13 s |
| 100 000 | 10 000 millones | 62 s |

Medido en Python 3.14.7 con `token_sort_ratio` y umbral 85. Son 160-195 millones
de comparaciones por segundo. **Un 20 % de desviación no es ruido**: si el
benchmark empeora así, algo se rompió; búsquelo antes de seguir.

El cruce con columna exacta (`--exacta`, 100 000 filas por lado): con 5 000 fechas, entre
0,9 y 1,9 s; con un folio por fila (tantos grupos como filas), entre 1,1 y 2,5 s, según lo ocupada
que estuviera la máquina: compare siempre alternando con la versión anterior. La previsión de
comparaciones, antes de lanzar, entre 0,08 y 0,35 s. El cruce sin ella
no cambió: 20 000 filas, seis rondas alternadas con la versión anterior, 5,8 s de media frente a
5,7 (ese día la máquina iba más lenta que en la tabla de arriba, con las dos versiones).

El cruce por varios datos (`--varios`). 20 000 filas por lado: sólo el nombre, 5,5 s; con dos datos de
importancia media, 1,4 veces eso (cuatro rondas alternadas; el tope es 1,5); con dos de alta, 2,5 veces; con dos
medios y el umbral en 70, 4 veces, que es el peor caso (se combinan las matrices enteras). Con columna exacta y
100 000 filas, dos medios frente a sólo el nombre (el tope es 3 veces): un folio por fila, 1,5 y 1,5 s;
5 000 fechas, 2,4 y 0,9 s (cinco rondas alternadas); 500 claves, 4,1 y 4,1 s; 72 municipios, 5,2 y 2,8 s. La previsión tarda entre 0,2 y 2,4 s; sin columna exacta queda por la mitad del
tiempo real en una máquina ocupada, y con ella se queda corta. El cruce de un solo
dato no cambió: cuatro rondas alternadas con la versión anterior.

Decidir las parejas a mano (`--revision`, 100 000 filas por lado, por la API): el panel, 0,7 s la
primera vez (prepara B), 0,3 s las siguientes, 0,1 s buscando y 0,45 s con 5 000 decisiones. La vista
previa sin decisiones no cambió (de 0,10 a 0,21 s, tres rondas alternadas con la versión anterior); con
5 000, hasta 0,15 s más.

«Encontrar duplicados» tiene su propia medición (`tests\benchmark.py
--duplicados`), con umbral 90 y una columna exacta de 5 000 valores:

| Únicos | Comparaciones | Sin exacta | Con exacta |
|---|---|---|---|
| 10 000 | 50 millones | 0,34 s | 0,06 s |
| 50 000 | 1 250 millones | 9,0 s | 0,26 s |
| 100 000 | 5 000 millones | 39 s | 0,42 s |

Depurar los duplicados (`--depurar`, 100 000 filas de 10 columnas, 12 500 grupos, por la API): la vista previa,
0,1 s la primera vez (cuenta las celdas sin dato) y entre 0,03 y 0,1 s las siguientes, también con 5 000
decisiones; el archivo, 0,1 s en `.csv` y entre 1,2 y 1,9 s en `.xlsx`.

Las abreviaturas equivalentes cuestan 0,05 s por cada 100 000 valores distintos (de 0,07 a 0,12 s en preparar
la columna), también con 200 propias; el tiempo del cruce no cambia (24-12-2026).

«Unir varios archivos» (`--unir`, 10 archivos de 10 columnas): 100 000 filas,
0,07 s. La versión con el formato del primero no está en el benchmark: con
100 000 filas tarda unos 10 s (openpyxl, celda a celda).

«Comparar dos versiones» (`--comparar`, 10 columnas y un 5 % de celdas
cambiadas): 10 000 filas, 0,05 s; 100 000, 0,14 s; 300 000, 0,33 s. La copia
marcada no está en el benchmark: con 100 000 filas tarda unos 17 s (openpyxl).

El mismo día, el cruce de 50 000 midió 17 s en vez de 13 (también la versión
anterior, sin tocar): compare siempre con una medición del cruce hecha en el
mismo momento, no sólo con esta tabla.

«Limpiar columnas» (`--limpiar`, 5 columnas con espacios, acentos y Tipo
Título): 100 000 filas, 0,25 s (medio millón de celdas que cambian); 300 000,
entre 0,8 y 1,1 s. La copia del `.xlsx` no está en el benchmark: con 80 000
filas tarda unos 7-8 s (abrir 0,8 s, escribir 3,3 s, guardar 4,3 s; medido en el
navegador).

«Revisar un archivo» (`--revisar`, por la API, 10 columnas revisadas y un 5 % de datos mal; 23-12-2026):
100 000 filas, 1,7 s sin comparar la CURP y 3,1 s con ella (el nombre completo en una columna, lo
más lento: 1,4 s; el peor caso, sin ningún nombre que cuadre, 4,7 s en total); la propuesta, 0,5 s;
el resumen y una página, 0,02 s; la lista `.xlsx` con 221 000 problemas, 1,0 s. La copia marcada,
con 40 000 filas y 88 000 problemas, 13 s (openpyxl). Con 100 000 filas y 10 columnas de textos
distintos el libro pasa ya del tope por su tamaño estimado, y sólo se ofrece la lista. Todo mal, con 25 columnas sin repetir: 100 000 filas, 1,4 s y 0,9 GB;
300 000 filas, 15 millones de problemas, 4,3 s y 1,0 GB (guardándolos todos eran 25 s y 4,6 GB).

Leer un archivo (`--cabecera`, 100 000 × 10, el mejor de tres; 24-12-2026): `.xlsx`, de 0,9 a 1,4 s según el
momento, lo mismo que antes de poder elegir la fila de los nombres (medidas alternadas: 0,94, 1,29 y 0,95 s
frente a 0,97, 1,32 y 0,88 s); con un título encima, cerca del doble, porque hay que mirar las primeras filas
y fastexcel vuelve a recorrer la hoja. `.csv`, 0,02 y 0,03 s.

Del recorrido completo con 100 000 filas por lado, sólo el cruce tarda: subir y
leer cada archivo cuesta 0,09 s, la vista previa 0,01 s y generar el `.xlsx` de
100 000 filas 3,5 s.

La descarga del cruce en el peor caso (`--descarga`, `--columnas N` por lado; 1 048 575
filas, el tope de Excel; sólo `escribir`, sin el cruce; datos sintéticos, todo texto):

| Formato | Columnas de salida | Tiempo | Tamaño |
|---|---|---|---|
| `.xlsx` | 23 (10 por lado) | 85,5 s | 129 MB |
| `.xlsx` | 13 (5 por lado) | 47,4 s | 72 MB |
| `.csv` | 23 | 0,26 s | 566 MB |
| `.csv` | 13 | 0,16 s | 290 MB |

Con el escritor de Rust (`--escritor rust`, 22-11-2026, en la PC), el mismo `.xlsx` de 23 columnas
tarda **21,1-21,5 s**; con xlsxwriter (`--escritor xlsxwriter`) midió 113 s en esa misma sesión,
con la PC cargada: los 85,5 s de arriba son de otro día, y las dos vías sólo se comparan medidas
juntas (unas 5 veces menos). El objetivo era menos de 20 s: se aceptó con 21 s porque la condición
de parada (menos de 3 veces) se supera con holgura. Las demás filas de la tabla son de xlsxwriter y
no se han repetido con Rust. En la Pi (22-11-2026, `comprobar.sh --pruebas`): **35,3 s** con Rust
frente a 195,1 s con xlsxwriter (unas 5,5 veces menos; xlsxwriter pasaba del corte de 100 s), y
50 000 filas del benchmark, de 2,1 a 0,39 s. El cruce no cambió (374 s el de 50 000).

Por esos 85 s, frente al corte de 100 s de Cloudflare, las siete descargas van en segundo
plano (véase «Decisiones ya tomadas»). El benchmark marca las dos cosas: «> 80 s» (el margen) y
«> 100 s» (el corte); también en `--aplicar`.

Aplicar de Consolidar (`--aplicar`: 100 000 filas × 10 columnas más la clave, 5 % de las
celdas cambiadas): el libro con openpyxl, 18-19 s; los datos con polars, 0,09 s. Es **cota
inferior**: no mide la copia para deshacer ni los comentarios con hilo. Sin medir en la Pi.

Las dos colas (`--concurrencia`, spec `2026-11-06-dos-colas-de-tareas-design.md`, §5; 6-11-2026,
Python 3.14.7, 32 núcleos, 2 hilos pesados y 1 ligero, medianas de 2 rondas que alternan (a) y (b)).
(a) es `workers=-1` en cada cruce; (b), `max(1, núcleos // pesados en marcha)` en cada bloque.
La primera medición (19:24) decidió las reglas de §5.2; la segunda (20:03), ya con (b) en el
código, es la referencia:

| Medida | Al decidir (19:24) | Con (b) en el código (20:03) |
|---|---|---|
| Dos cruces de 50 000 únicos, uno detrás de otro | 27,5 s | 30,9 s |
| Los dos a la vez, (a) / (b) | 29,7 s / 29,1 s: (a) un 1,8 % peor | 32,7 s / 30,8 s: (a) un 5,9 % peor |
| `.csv` de 100 000 filas × 23 columnas, solo | 0,058 s | 0,060 s |
| El mismo `.csv` con los dos cruces, (a) / (b) | 0,181 s (×3,1) / 0,125 s (×2,2) | 0,232 s (×3,9) / 0,115 s (×1,9) |
| Lo que tarda en empezar ese `.csv` | 0,1 ms | 0,1 ms |

La memoria (pico total residente del proceso; cada caso en un proceso nuevo, porque el pico es
del proceso entero desde que arrancó). Sin la marca de exclusiva es `--sin-exclusiva`; con ella,
lo que hace el servidor desde que las copias son exclusivas (y lo que mide `--concurrencia` por defecto):

| Copias con openpyxl de 2 000 000 de celdas | Una sola | Dos, sin la marca (a la vez) | Dos, con la marca (una detrás de otra) |
|---|---|---|---|
| Unir con formato | 957-966 MB, 17 s | 1 691-1 719 MB, 31-32 s | 1 023-1 033 MB, 32-33 s |
| La copia de limpiar | 2 903-2 904 MB, 35 s | 3 955-3 968 MB, 68 s | 2 903 MB, 70,7 s |

Desde la optimización del 7-11-2026 (`_xml_de_hoja` sin cargar las celdas), en la PC de casa
(16 núcleos, Python 3.14.7, 20:41): la copia de limpiar, **1 282 MB** y 39,5 s una sola, y
1 358 MB dos con la marca (antes, 2 903 MB); unir con formato no cambia (954 MB una, 1 019 MB
dos). Lo que pesaba en limpiar era el árbol XML de la hoja entera, sumado al libro de openpyxl.
Los cruces de esa medición (34-38 s el de 50 000 suelto) no se comparan con la tabla de arriba:
otra máquina, con la mitad de núcleos.

Con las reglas de §5.2: núcleos **(b)**, porque con (a) el `.csv` tarda más del doble que solo
(×3,1); el total sólo empeoraba un 1,8 %, por debajo del 10 %. Memoria: la regla **no** pedía
la marca (3 955 MB residentes frente a 4,5 GB, 4 608 MB), pero la privada comprometida de Windows
sí pasaba (4 881 MB), el margen residente era de 650 MB y en la Pi no se ha medido: **la persona
usuaria decidió la marca por prudencia** y, además, el tope de celdas en todas las
copias. La regla es la residente (la de `ru_maxrss` en Linux), lo más cercano a lo que
cuenta `MemoryMax`, que no cobra la memoria reservada sin tocar. En la Pi lo mide
`comprobar.sh --pruebas`, sin compararlo con esto. Si toca el planificador o las copias, repita
`--concurrencia` y compare con la columna de las 20:03, mirando también sus cruces sueltos de
ese momento (el turbo de la CPU movió los dos cruces seguidos de 24,8 a 30,2 s entre dos rondas).

### Sobre medir la memoria

El tamaño de la matriz de un bloque es `tamano_bloque × únicos de B` bytes: con
los valores por defecto y 100 000 únicos, **200 MB**. Pero medir el *incremento*
del proceso durante el cruce da sólo 22 MB, porque esa memoria ya estaba
reservada y se reutiliza bloque a bloque.

Las dos cifras son ciertas y ninguna sirve sola. Para dimensionar un servidor
sirve **el total del proceso**, que medido fue de 550 MB con datos incluidos. Al
medir memoria aquí, mida el total, no la diferencia.

Bajar `tamano_bloque` reduce la matriz pero cuesta tiempo: de 2 000 a 500, el
cruce de 100 000 pasó de 63 a 76 segundos.

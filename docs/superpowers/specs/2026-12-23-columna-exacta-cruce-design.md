# Columna exacta en «Cruzar dos archivos»

Fecha: 23-12-2026. Toca el motor del cruce (`servicios/cruce_fuzzy.py`, `servicios/normalizacion.py`),
su API (`rutas/cruce.py`, `rutas/salida.py`, `modelos/`), las configuraciones guardadas y el
asistente de cruce.

## 1. Qué se pide

Que el cruce no confunda homónimos: además de que el nombre se parezca, otra columna tiene que
coincidir **exacta** (por ejemplo, la fecha de nacimiento). «Encontrar duplicados» ya lo tiene.

Decidido por la persona usuaria:

1. Una fila **sin dato** en la columna exacta no cruza; se cuenta en el resumen.
2. Si el nombre se parece pero el dato exacto es distinto, se dice **sólo en pantalla**, para las
   filas de la página que se ve. Ni columna en el archivo descargado ni total en el resumen: saberlo
   obliga a comparar contra todo B, que es el trabajo que la columna exacta ahorra.

Criterio de éxito: con homónimos de fechas distintas, cada persona cruza con la suya o con ninguna;
sin columna exacta, el resultado es idéntico al de hoy.

Fuera de esta pieza: varias columnas exactas por archivo, el total del punto 2 y corregir fechas con
el día y el mes invertidos (se muestran, no se adivinan).

## 2. Enfoque elegido

**A. Agrupar por el dato exacto y comparar los nombres sólo dentro de cada grupo.** Correcto y con
muchas menos comparaciones; es lo que hace «Encontrar duplicados».

Descartados:

* **B. Cruzar por nombre y descartar después** las parejas con dato distinto: si el mejor nombre es un
  homónimo de otra fecha, se descarta y se pierde el correcto, que era el segundo.
* **C. Unir el dato al texto que se compara**: una fecha distinta sólo bajaría la puntuación.

## 3. Cuándo dos valores exactos son iguales

Función nueva en `normalizacion.py`, `clave_exacta(serie)`, que da el texto comparable de cada valor:

* fechas y fechas con hora de Excel, en ISO (sin la hora si es medianoche);
* decimales enteros sin «.0» («5.0» es «5»);
* un texto que se lee como fecha en alguno de los formatos conocidos, en ISO; el resto, sin espacios en
  los extremos y en minúsculas.

Los acentos y los ceros a la izquierda cuentan. Vacío, nulo o sólo espacios es «sin dato».
También lo es un relleno («S/D», «N/A», «-», «00/00/0000»…): añadido el 23-12-2026, tras la revisión, a
petición de la persona usuaria.

**La lectura de fechas es valor a valor, sin exigir que toda la columna lo sea.** `_texto_a_fecha`
devuelve `None` si un solo valor no encaja, y una celda «S/D» o «30/02/1980» dejaría sin cruce a todo
el archivo. Aquí el valor ilegible se queda como texto y los demás se comparan como fechas. Como se
aplica igual en los dos lados, dos textos iguales siguen siendo iguales. `canonizar_par` y
`_texto_a_fecha` no cambian: los usan Comparar y Consolidar.

Las fechas ambiguas se leen con el orden de formatos que ya usa la aplicación (día/mes).

## 4. Motor

`ejecutar_cruce` recibe dos series opcionales, `exacta_a` y `exacta_b`: las dos o ninguna.

* **Sin ellas**, el camino actual, sin tocar.
* **Con ellas**, la unidad pasa a ser la pareja (dato exacto, texto limpio) en cada lado. Los códigos
  del dato exacto son comunes a los dos lados. Por cada dato presente en ambos se comparan sus unidades
  de A con las de B, por bloques de `tamano_bloque`, y se guarda la mejor de cada una.
* Una fila sin dato exacto, o sin texto tras la limpieza, no entra en ninguna unidad: `SIN_CRUCE`.
* La resolución es la de hoy sobre unidades: empates por el índice menor de B, primera aparición de un
  repetido, y uno a uno (`_asignar_uno_a_uno`) repartiendo dentro de cada unidad.
* Las matrices pequeñas van en un hilo, con la regla de `celdas_minimas_paralelo` que hoy está en
  `duplicados._hilos`: pasa a `cruce_fuzzy` y la usan los dos.
* El progreso cuenta unidades de A ya comparadas; cancelar se atiende entre bloques, como hoy.

`EstadisticasCruce` añade `sin_exacta_a` y `sin_exacta_b`: filas sin dato exacto en cada lado.
`comparaciones` es la suma real. `ResultadoCruce` añade `columna_exacta_a` y `columna_exacta_b`, y las
filas de A que el uno a uno dejó sin pareja (§6).

## 5. API

`SolicitudCruce` añade `columna_exacta_a` y `columna_exacta_b`, opcionales. Se responde 400 en español
y sin encolar nada si:

* sólo viene una de las dos;
* alguna es la misma columna que ya se compara en ese archivo;
* alguna no existe (`ColumnaInexistente`);
* **no hay ningún dato en común** entre las dos columnas exactas. El resultado sería cero cruces, y casi
  siempre es que se eligió la columna equivocada: el mensaje nombra las dos y pide revisarlas.

**Comparaciones previstas.** Con columna exacta se suman, por cada dato en común, los nombres distintos
de A por los de B (con polars, en `asyncio.to_thread`, sobre los valores sin limpiar: cota superior).
De ahí salen el tiempo estimado, el aviso de lentitud y el peso de la cola. El aviso, que hoy mira los
valores distintos de cada lado, con columna exacta mira si esas comparaciones pasan de
`umbral_aviso_lentitud` al cuadrado.

`ResumenCruce` añade las dos cuentas. Ningún registro cambia: ni el del servidor ni el de actividad
llevan nombres de columna o valores (reglas 4 y 12).

## 6. Vista previa

`DetalleFilaPrevia` añade `motivo`, `exacto_a` y `exacto_b`. Sólo en filas sin cruce, con columna exacta:

| `motivo` | Cuándo |
|---|---|
| `sin_dato_a` | La fila de A no tiene dato exacto |
| `sin_dato_b` | El candidato alcanza el umbral y su fila de B no tiene dato exacto |
| `exacto_distinto` | El candidato alcanza el umbral y su dato exacto es otro |
| nulo | El nombre no alcanzó el umbral, o la fila quedó sin pareja por el uno a uno |

El candidato sigue siendo el nombre más parecido de **todo** B. Las filas que el uno a uno dejó sin
pareja se excluyen de forma expresa: sí tenían una coincidencia válida, y decir que la fecha no coincide
sería falso. Los valores exactos se muestran como venían (`texto_para_mostrar`). El dato exacto de B se
guarda junto a `candidatos_b`, atado a la misma huella.

## 7. Interfaz

* **Paso 2:** bajo las dos columnas a comparar, «Además, que coincida exacta (opcional)», con un selector
  por archivo y sus ejemplos. Con una sola elegida no se puede continuar y se dice por qué. No ofrece la
  columna que ya se compara. No se propone ninguna por cuenta propia.
* **Paso 3:** recuerda qué columnas tienen que coincidir.
* **Resultado:** cuántas filas de A y de B no tenían dato exacto, si las hay. En las filas sin cruce, el
  motivo junto al candidato: «sin dato en FECHA_NAC» o «FECHA_NAC no coincide: 05/03/1980 y 03/05/1980».
* Cambiar una columna exacta descarta el resultado, como cambiar las que se comparan. Volver a subir un
  archivo quita la suya.

## 8. Configuraciones guardadas

La sección `cruce` añade las dos columnas, opcionales: un archivo de antes se carga igual. El archivo con
sólo una de las dos se rechaza. Se emparejan como las demás: una sugerida se confirma, y si una no está,
hay que elegirla o quitar la otra.

## 9. Pruebas

Cada una se escribe antes que su código.

* **Motor:** homónimos con fechas distintas, incluido el mejor nombre con la fecha equivocada; sin dato en
  A, en B y en los dos; dato que sólo está en un lado; repetidos, empates y uno a uno dentro de un grupo;
  cancelar a mitad. Con datos al azar, el mismo resultado que una referencia sencilla fila a fila.
  Sin columna exacta, la misma tabla que hoy.
* **`clave_exacta`:** Excel contra texto, dos textos en formatos distintos, una celda ilegible que no
  estropea las demás, decimales, espacios, mayúsculas y ceros a la izquierda.
* **API:** cada 400 de §5 sin tarea ni apunte, el peso y el tiempo con las comparaciones previstas, los
  cuatro motivos (también el uno a uno) y registros sin datos.
* **Configuraciones:** ida y vuelta, un archivo de antes, uno con una sola columna y una sugerida.
* **Interfaz:** `npm run verificar` y un recorrido en el navegador con archivos ficticios; no hay pruebas
  automáticas del frontend.

**Rendimiento:** `benchmark.py --exacta`, con 5 000 datos exactos distintos. Objetivo: 100 000 × 100 000
en menos de 2 s en la PC, y el cruce sin columna exacta sin empeorar, medido en el mismo momento.

## 10. Documentación

README (el recorrido, «Cómo se comporta el cruce», rendimiento y la tabla de pruebas), una fila en
`docs/convenciones/decisiones.md` y las cifras en `rendimiento.md`.

## 11. Riesgos aceptados

* Un dato exacto mal capturado deja fuera un cruce real. Es el precio de que sea exacta: se ve en la
  vista previa, y la columna es opcional.
* Un texto que no es fecha pero lo parece («01-02-2003») se compara como fecha; sólo se iguala a otra
  escritura de esa misma fecha.
* Con un dato poco variado (sexo, municipio) los grupos son grandes y se ahorra menos; nunca se compara
  más que hoy.

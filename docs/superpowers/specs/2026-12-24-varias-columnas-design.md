# Cruzar por varias columnas, cada una con su importancia

Fecha: 24-12-2026. Cambia el cálculo de Cruzar, sus pantallas, su descarga y sus configuraciones guardadas.
Encontrar duplicados no cambia.

## 1. Qué se pide

Comparar varios datos a la vez en Cruzar, para distinguir homónimos, comparar nombres que vienen en partes y
cruzar registros que no son personas (escuelas, bienes, domicilios).

Decidido por la persona usuaria:

1. Un dato que falta en una de las dos filas no cuenta, y la fila se marca.
2. Lo que cuenta cada dato se elige con palabras: baja, media o alta.
3. Sólo en Cruzar.

Criterio de éxito: con el mismo nombre en dos filas de B, gana la del domicilio parecido; y un cruce de una
sola columna por lado da el mismo resultado y el mismo archivo que antes.

Fuera de esta pieza: un parecido mínimo por dato, un algoritmo o una limpieza por dato, y partir en dos una
columna que trae varios datos juntos.

## 2. Los datos

Un **dato** es lo que se compara entre los dos archivos: de 1 a 4 columnas de A contra 1 a 4 de B.

* **Dato principal**: obligatorio. Es la columna que se elige hoy, sola o unida a otras.
* **Otros datos**: hasta 3, cada uno con su importancia. Media es la inicial.
* Una columna se usa una sola vez por archivo, contando también la columna exacta.

**Unir columnas**: los textos con dato se juntan con un espacio, en el orden elegido. Si falta una parte se
unen las demás; el dato falta sólo si faltan todas.

**Qué es faltar**: celda vacía o que se queda vacía al limpiarla. En los otros datos y en las partes unidas,
también los rellenos de la columna exacta («S/D», «N/A»…): dos «S/D» iguales no son un parecido. Un principal
de una sola columna sigue como hoy.

## 3. El parecido

Pesos: principal 4, alta 3, media 2, baja 1.

| Un dato más, de importancia | Principal | Ese dato |
|---|---|---|
| Baja | 80 % | 20 % |
| Media | 67 % | 33 % |
| Alta | 57 % | 43 % |

1. El parecido de cada dato es un entero de 0 a 100, con el algoritmo y la limpieza del cruce.
2. El total es `Σ(peso × parecido) / Σ(peso)` sobre los datos presentes en las dos filas, sin decimales y
   **hacia abajo**. Así alcanza el umbral si, y sólo si, la media lo alcanza, y se puede comprobar a mano.
3. Sin el principal en alguna de las dos filas no hay pareja: dos filas del mismo municipio darían 100.
4. Si sólo se pudo comparar el principal, el umbral se mira sin redondear, como hoy: un 84,6 no llega a 85.
5. A igual total gana la pareja con más datos comparados y, después, la primera fila de B.

Ejemplo: nombre 100 y domicilio 40, de importancia media, da 80; de importancia baja, 88.

**Uno a uno**: las filas de A se atienden por total, después por datos comparados y después por orden. Como
hoy, la que encuentra ocupada a su mejor pareja queda sin cruce.

**Columna exacta**: las reglas valen dentro de cada dato exacto, como hoy.

## 4. El cálculo

Con un solo dato de una columna por lado se ejecuta el código de hoy, sin cambios.

Con más, sobre las **combinaciones distintas** de textos limpios de cada lado:

1. Se comparan los principales distintos con `cdist`, por bloques, con el corte más bajo con el que una pareja
   aún llegaría al umbral si todo lo demás diera 100: `U − (100 − U) × (peso de los demás) / 4`. Suponer
   presentes todos los datos da el corte más bajo, así que tampoco se pierde una pareja a la que le falten.
2. Las parejas que pasan se completan dato por dato, del que más pesa al que menos. Tras cada uno se descartan
   las que ya no pueden llegar.
3. Cada dato se compara sólo sobre parejas de textos distintas (`cpdist`). Si tiene pocos valores (un
   municipio), se compara todo una vez y se consulta.

No es una preselección aproximada: el corte es una cota, y el resultado es el de comparar todo con todo.

**Memoria**: las parejas que pasan se tratan por tandas con un tope fijo en `config.py`. Con un umbral bajo
pasan casi todas, y sin tope un bloque ocuparía varios GB.

**Medido** con un prototipo, datos ficticios, 10 % de vacíos y umbral 85:

| 20 000 filas por lado | Tiempo |
|---|---|
| Sólo el nombre | 5,9 s |
| Más dos datos de importancia baja o media | 6,8 a 8,0 s |
| Más dos datos de importancia alta | 12,5 s |

Todo con todo tardó unas 5 veces más que sólo el nombre. Con 5 000 filas se comparó con él y no se perdió
ninguna pareja. Tope para esta pieza: con dos datos de importancia media, 1,5 veces el cruce por nombre.

**Descartado**: comparar todo con todo (lento) y unir todo en un solo texto (no deja dar pesos, y un domicilio
largo pesaría más que el nombre).

**Aviso de tiempo y cola**: cuántas parejas pasan depende de los datos. Se estima con una muestra de hasta 200
principales de A contra todo B, y de ahí salen el aviso y el peso del trabajo.

## 5. API

`POST …/cruce` conserva `columna_a` y `columna_b` y gana, todos opcionales:

* `unir_a`, `unir_b`: hasta 3 columnas que se unen a la principal.
* `otros_datos`: hasta 3 de `{columnas_a, columnas_b, importancia}`, con 1 a 4 columnas por lado e
  `importancia` en `baja`, `media` o `alta`.

Una columna repetida o que no existe da 400 y dice cuál. Un dato sin ningún valor en uno de los archivos
también: no se compararía nunca.

La vista previa y los candidatos devuelven, por fila, el parecido de cada dato (nulo si faltó) y cuántos se
compararon. `estado` admite `INCOMPLETO`: las cruzadas a las que les faltó algún dato.

## 6. Pantalla

**Paso 2.** La columna de cada lado pasa a llamarse «Dato principal» y gana «Unir otra columna». Debajo, el
panel «Comparar también (opcional)»: cada dato con sus columnas de A y de B, su importancia, los ejemplos que
ya se muestran y un botón para quitarlo. Una línea dice cómo queda el reparto: «Nombre 67 % · Domicilio 33 %».

Si alguna columna del dato es una fecha se avisa: «Dos fechas distintas se escriben casi igual. Para fechas y
claves use la columna exacta.»

Cambiar las columnas o la importancia descarta el resultado, como hoy al cambiar una columna.

**Resultado.** Con más de un dato:

* Bajo cada fila, «Nombre 100 · Domicilio 40», o «Domicilio: faltó».
* El filtro «Faltó un dato», con su cuenta.
* El panel de revisión ordena los candidatos por el total y enseña el parecido de cada dato. Su buscador busca
  en todos los datos comparados.
* La pareja elegida a mano lleva su total y sus parecidos reales.

Todo cabe en 375 px y se maneja con teclado.

## 7. Descarga

Con más de un dato, tras las columnas de hoy y antes de `REVISION`:

* `PARECIDO_<columna>` por dato, el principal incluido, con el nombre de su primera columna de A. Vacía si
  faltó.
* `DATOS_COMPARADOS`: «2 de 3». Vacía sin pareja.

`PUNTUACION` es el total y `VALOR_COMPARADO_B`, el principal. Una columna de la persona que choque con estos
nombres se prefija con `A_` o `B_`, como hoy. Con un solo dato no se añade nada, aunque una varias columnas.

## 8. Configuraciones guardadas

Guardan los campos nuevos. Las de antes se abren igual. Cada columna se empareja por su nombre como las demás;
si falta alguna de otro dato, se puede elegir otra o seguir sin ese dato.

## 9. Seguridad

* Entradas con pydantic: listas con tope, nombres de hasta 300 caracteres e importancia con `Literal`.
* Ni nombres de columna ni valores en los registros. En el de actividad consta cuántos datos se compararon.
* Los nombres nuevos de la descarga pasan por el escape de fórmulas, como los demás.
* No hay rutas nuevas ni dependencias nuevas.

## 10. Pruebas

* **El cálculo contra uno de referencia** que compara todo con todo, con datos al azar: pesos, umbrales (0,
  bajos, 85, 100), vacíos, repetidos, columna exacta, uno a uno, los cinco algoritmos y tandas pequeñas.
* Con un dato por lado, la misma tabla y el mismo archivo que antes.
* Homónimos con distinto domicilio, empates, principal vacío, partes que faltan, «S/D» en los dos lados y un
  84,6 sin más datos.
* Decidir a mano y ver candidatos: el parecido mostrado es el que habría dado el cruce.
* API: columna repetida, inexistente o vacía, topes, el filtro nuevo, el registro sin nombres de columna.
* Configuraciones: de antes, con todo, y con una columna que falta.
* Interfaz: los estados, el recorrido completo y el ancho de un celular.
* `tests/benchmark.py`: varios datos frente al nombre solo, y el cruce de siempre frente a `main`.

## 11. Orden

Cálculo con su referencia; revisión a mano y candidatos; API; descarga; configuraciones; pantalla; benchmark y
documentación. La pantalla no ofrece los datos nuevos hasta que todo lo demás los entiende.

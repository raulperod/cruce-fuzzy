# Elegir la fila de los nombres de columna

Fecha: 24-12-2026. Cambia la lectura de archivos y todo lo que numera filas o escribe por posición, en los
nueve trabajos. No añade un trabajo nuevo. Sustituye la decisión «La cabecera va en la primera fila».

## 1. Qué se pide

Usar tal cual los archivos con título, logotipo o filas vacías encima de los nombres de las columnas.

Decidido por la persona usuaria:

1. La aplicación propone la fila, la usa y lo avisa; la persona puede cambiarla.
2. Vale en los nueve trabajos, también en Consolidar.
3. En las copias con formato, lo que hay encima se deja igual y los datos siguen en sus mismas filas.
4. Las imágenes se conservan, con Pillow (hoy se pierden en todas las copias, sin aviso).

Criterio de éxito: un archivo con título da los mismos resultados que el mismo sin él, y cada número de
fila que se muestra o se descarga es el que se ve en Excel.

Fuera de esta pieza: juntar nombres repartidos en dos filas, quitar totales o notas del final, elegir en qué
columna empieza la tabla, y recordar la fila en las configuraciones guardadas (se detecta en cada archivo).

## 2. La fila de la cabecera

* `fila_cabecera`: número de fila de Excel, desde 1, en `ResultadoLectura`, `ArchivoSesion` e `InfoArchivo`.
  La primera fila de datos es siempre `fila_cabecera + 1`; ninguna otra constante lo supone.
* Se puede elegir entre las **30 primeras filas** del archivo (`max_filas_cabecera` en `config.py`).
* Las filas de encima no son datos: no se cuentan ni entran en ningún resultado.
* Una fila elegida que está vacía o sin nada debajo se rechaza en lenguaje llano, y el archivo sigue como
  estaba.

En un CSV, el número es el de la **fila**, no el de la línea del texto: una celda con un salto de línea
dentro cuenta como una, igual que al abrirlo en Excel. Las líneas vacías de encima también cuentan.

### 2.1 La propuesta

Con las 30 primeras filas como texto. `llenas(f)` son las celdas con dato de la fila `f`; `p`, la primera
fila con algún dato; `M`, el mayor `llenas` de las filas que siguen a `p`.

1. Si `M < 3` o `llenas(p) > M / 2`, la cabecera es `p`. Es lo que se lee hoy.
2. Si no, la primera fila posterior a `p` que cumple todo: `llenas ≥ 0,8 · M`; textos distintos entre sí;
   ninguno es un número ni una fecha; y tiene alguna fila con datos debajo.
3. Si ninguna cumple, `p`.

Ante la duda no se aparta de `p`. Si la fila usada no es la 1, el archivo lleva el aviso «Los nombres de las
columnas se tomaron de la fila N. Si no es ésa, cámbiela.» La vista previa enseña los nombres leídos.

### 2.2 Lectura

* Excel: `load_sheet(header_row=fila − 1, schema_sample_rows=None)`. CSV: `skip_rows` sobre filas, con las
  comillas respetadas. La cabecera se comprueba (tope de columnas) en la fila elegida.
* **Un archivo normal no se lee dos veces.** Que la primera fila con dato sea la 1 se sabe al recorrer el XML
  en `_comprobar_area_xlsx`, que ya se hace. Las primeras filas en crudo sólo se leen aparte cuando no es la 1,
  o cuando la lectura normal deja columnas sin nombre en más de la mitad. Un `.xls` no tiene ese recorrido:
  se lee aparte siempre.
* Tope: subir un `.xlsx` normal de 100 000 × 10 no puede tardar más de un 5 % más que en `main`.

## 3. API

* `POST /sesion/{id}/archivos/{ranura}/hoja` y sus iguales de Consolidar (base) y de Unir admiten
  `fila_cabecera` (entero de 1 a 30, opcional) junto a `hoja`, que pasa a ser opcional. Al menos una de las
  dos. Con otra hoja y sin fila, se propone de nuevo.
* Los archivos devueltos de Consolidar, que hoy no pueden cambiar de hoja, ganan la misma ruta. Descarta el
  informe, como subir o quitar un devuelto.
* `GET …/{ranura}/primeras-filas` en los cuatro sitios: hasta 30 filas en crudo, con 12 columnas y 60
  caracteres por celda como mucho, y cuántas columnas quedan fuera. Es una consulta: no se apunta.
* Todas usan `SesionActual` y validan la ranura como las que hay. Cambiar la fila, como cambiar la hoja,
  reescribe el Parquet: la huella cambia y los resultados de antes caducan (409).
* Las mismas reglas de exclusión que el cambio de hoja: `cerrojo_publicar`, y 409 con otra operación sobre el
  base.

## 4. Pantalla

`ResumenArchivo`, que ya comparten los trabajos, gana:

* La línea «Nombres de las columnas: fila N», con el botón «Cambiar la fila».
* Al pulsarlo, una tabla con las primeras filas numeradas y la actual marcada. Se elige una fila con el ratón
  o el teclado (grupo de opciones) y se confirma con «Usar la fila N».
* Lo elegido y los resultados se descartan con el mismo aviso y por el mismo camino que al cambiar de hoja.

Los devueltos de Consolidar muestran la fila en su lista, con el mismo botón.

## 5. Números de fila

Usan `fila_cabecera` del archivo del que hablan: Encontrar duplicados y las filas quitadas (`FILA_ORIGINAL`),
Comparar (`FILA_ORIGINAL` y `FILA_NUEVA`, cada una con la suya), Limpiar, Consolidar (`fila_excel`, y la de cada
devuelto en las claves repetidas) y Revisar (pantalla, lista y «está también en la fila…»). Hoy, con filas
vacías encima, señalan otra fila.

Revisar deja de rechazar esos archivos, y se quita `hay_filas_vacias_arriba`.

## 6. Escritura

`verificar_correspondencia` lee los nombres en `fila_cabecera`. Si no son los que se leyeron, no se escribe.

| Copia | Con título encima |
|---|---|
| Limpiar, Comparar, Revisar, Consolidar, Poner reglas | Es el mismo libro: sólo cambia desde qué fila se escribe, se marca, se valida o se desbloquea |
| Unir con formato | Lo de encima del primer archivo. Las columnas nuevas se añaden en su fila de nombres |
| Separar | Cada archivo lleva las filas de encima: valores, estilos, notas, altos de fila, celdas combinadas e imágenes. Autofiltro, listas, formato condicional y comentarios con hilo se trasladan desde la fila elegida |
| CSV limpio | Las líneas de encima salen byte a byte como venían, también las vacías |
| Descargas de sólo datos | Sin lo de encima: los nombres en la fila 1 |

Con «proteger la hoja», lo de encima queda bloqueado, como la cabecera.

**Fórmulas** de encima (un total, un `HOY()`): en las copias del mismo libro quedan iguales. Al separar se
copian tal cual, como las de los datos hoy: una que sume un rango suma lo que haya en el archivo nuevo.

Al consolidar, los archivos separados con título vuelven con él: cada devuelto propone su propia fila.

## 7. Imágenes

* `Pillow` en `requirements.txt` y en los dos bloqueados, con rueda para Linux ARM.
* Se conservan PNG, JPG y GIF, con su tamaño y su sitio, y se copian los bytes originales: no se decodifican.
  Los demás formatos no se abren.
* Una imagen que no se puede leer, o con un tamaño declarado excesivo, se descarta; nunca impide la copia.
* Al separar, cada archivo lleva las ancladas encima de los datos. Las ancladas en filas de datos no.
* Formas, cuadros de texto e imágenes de otros formatos se siguen perdiendo. Si la hoja las tiene, se avisa en
  la descarga: «Este libro tiene dibujos que la copia no conserva».

## 8. Seguridad

* El entero se valida con pydantic (1 a 30); no se usa para construir rutas.
* Las primeras filas son datos: no van a los registros ni al de actividad. De la fila elegida puede constar el
  número.
* Cambiar la fila se trata, a efectos del registro de actividad, igual que cambiar la hoja hoy.
* Pillow abre archivos de las personas: sólo se registran los tres formatos admitidos, y se mantiene al día
  como las demás dependencias.

## 9. Pruebas

* **La misma tabla, con y sin título**, en los nueve trabajos: mismos resultados, y filas desplazadas
  exactamente en lo que ocupa el título.
* Detección: título en una celda, título combinado, dos líneas de título, filas vacías, encabezado agrupado
  («DATOS», «CONTACTO»), dos columnas, una columna, todo texto, cabecera con huecos, archivo sin cabecera. Los
  archivos de las pruebas que ya hay tienen que seguir leyéndose igual.
* CSV: líneas vacías, comillas con saltos dentro, BOM, cp1252 y títulos con menos campos que la tabla.
* Escritura: por cada copia, lo de encima intacto (valores, estilos, combinadas, altos) y los rangos de listas,
  formato condicional, autofiltro y bloqueo en sus filas.
* Consolidar: separar con título, llenar, devolver, aplicar y deshacer. Con los nombres en otra fila que la
  elegida, no se escribe nada.
* Imágenes: PNG que sale con los mismos bytes, formato no admitido, imagen dañada y tamaño excesivo.
* `tests/benchmark.py`: la subida normal frente a `main`, y con título.

## 10. Orden

Lectura y propuesta; API y pantalla; números de fila; copias del mismo libro; unir; separar; CSV; imágenes; y
Consolidar al final. Hasta que un trabajo no esté adaptado, rechaza con un mensaje claro los archivos cuya
cabecera no está en la fila 1. Ninguna versión intermedia escribe en filas equivocadas. Al terminar no queda
ningún rechazo de éstos.

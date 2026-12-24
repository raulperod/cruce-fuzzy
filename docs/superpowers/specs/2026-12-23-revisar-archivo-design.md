# «Revisar un archivo»

Fecha: 23-12-2026. Trabajo nuevo, el noveno. Servicios, rutas y asistente propios; se apoya en la lectura de
fechas y rellenos de `normalizacion.py`, en la escritura con formato de `escritura_base.py`, en la
generación de descargas y en las configuraciones guardadas. Los otros trabajos no cambian.

## 1. Qué se pide

Saber qué celdas de un padrón están mal capturadas antes de usarlo o de devolverlo a quien lo llenó.

Decidido por la persona usuaria:

1. Se revisan CURP y RFC, fechas, celdas vacías y repetidas, y correo, teléfono y código postal.
2. La CURP se compara con las demás columnas de la fila que haya.
3. La aplicación propone qué revisar en cada columna; la persona confirma, quita o cambia.
4. Se descarga una copia con las celdas en color y una hoja con la lista de problemas.
5. Hay dos niveles: **error** (no puede ser correcto) y **por confirmar** (raro, pero a veces legítimo).

Criterio de éxito: quien recibe un padrón de 100 000 filas ve en minutos qué está mal, dónde y por qué, y
puede devolverlo marcado. Un dato correcto no se señala nunca como error.

Fuera de esta pieza: corregir celdas, detectar valores raros en una lista («HERMOSILO»), comprobar que el
código postal sea del municipio y consultar a RENAPO o al SAT. La pantalla dice que una clave bien formada
puede no existir.

## 2. Qué se revisa

Cada columna lleva como mucho una **revisión** (`curp`, `rfc`, `fecha`, `correo`, `telefono`, `cp`) y, aparte,
puede ser **obligatoria** y **sin repetir**. Las dos marcas valen también solas.

* Una celda sin dato (vacía, `S/D`, `N/A`, `-`…; el criterio de `sin_dato`) sólo es problema si la columna
  es obligatoria. Las demás revisiones la saltan.
* No se tienen en cuenta mayúsculas ni espacios en los extremos: una CURP en minúsculas es válida.
* Una celda puede tener varios problemas. De la estructura de una clave se dice sólo el primero que
  impide seguir: con 17 caracteres no se habla además del dígito verificador.

| Revisión | Error | Por confirmar |
|---|---|---|
| `curp` | No tiene 18 caracteres; estructura; fecha que no existe o es futura; entidad que no está en el catálogo | Dígito verificador; posición 17 con una letra posterior a la J; entidad `XX` |
| `rfc` | No tiene 12 ni 13 caracteres; estructura; fecha que no existe | Dígito verificador; genérico (`XAXX010101000`, `XEXX010101000`); escrito con guiones o espacios |
| `fecha` | No se lee como fecha o no existe; futura, salvo que se permitan; fuera del rango | Año de una o dos cifras |
| `correo` | Sin una sola `@`, con espacios, o sin dominio con punto | |
| `telefono` | No quedan 10 dígitos | Extensión; los diez dígitos iguales |
| `cp` | No son 5 dígitos; `00000` | 4 dígitos: Excel pudo quitarle el cero inicial |
| Obligatoria | Sin dato | |
| Sin repetir | El valor está en otra fila; se dicen cuáles (20 como mucho y «y N más») | |

### 2.1 CURP

Reglas tomadas del Instructivo Normativo (DOF 18-06-2018 y 18-10-2021) y de las Reglas para la ejecución de
los procedimientos, de RENAPO.

* Posiciones 1 a 4, letras; 5 a 10, fecha `AAMMDD`; 11, `H`, `M` o `X` (personas no binarias); 12 y 13,
  entidad; 14 a 16, consonantes (`X` si no hay); 17, homonimia y siglo; 18, dígito.
* **Siglo**: un número en la 17 es hasta 1999, y una letra, desde 2000. Con él se comprueba la fecha.
* **Entidad**: las 32 y `NE` (nacida en el extranjero). La Ciudad de México es `DF`.
* **Dígito**: suma de cada valor en `0-9A-NÑO-Z` por su peso, de 18 a 2; `(10 − suma mod 10) mod 10`.
  La fórmula no está publicada en el DOF: coincide en las implementaciones consultadas. Por eso, y porque la
  clave la asigna RENAPO, no cuadrar es «por confirmar».

### 2.2 RFC

* Persona, 13: cuatro letras (`A-Z`, `Ñ`, `&`), fecha `AAMMDD` y tres de homoclave. Empresa, 12: tres letras.
* La fecha no dice el siglo: basta con que exista en 19AA o en 20AA.
* **Dígito**: valores en `0-9A-N&O-Z`, espacio y `Ñ`; pesos de 13 a 2, con un espacio delante en las empresas;
  `(11 − suma mod 11) mod 11`, y 10 es `A`. Alrededor del 1,5 % de los RFC en uso no lo cumplen, según
  python-stdnum: siempre «por confirmar».

### 2.3 Fecha

* Los formatos de `fechas_de`, valor a valor y como día/mes. Una fecha de Excel vale tal cual.
* Opciones: `desde` y `hasta` (incluidas) y `permitir_futuras`. Viene puesto `desde` 01/01/1900.
* «Hoy» es la fecha del servidor al lanzar la revisión, la misma para todo el archivo.
* `03/25/2020` se dice como «no existe: se lee como día/mes».

### 2.4 Teléfono

Se quitan espacios, guiones, puntos, paréntesis y el prefijo de México (`52`, `521`, `+52`) sólo si después
quedan 10 dígitos. Dos teléfonos en una celda son un error, y se dice.

## 3. La CURP contra la misma fila

Una sola comparación por archivo: una columna `curp` y, de las que haya, `nacimiento`, `sexo`, `rfc` y el
nombre, en una columna (`nombre`) o en tres (`nombre`, `paterno`, `materno`). La aplicación las propone y se
pueden cambiar o quitar.

Sólo se comparan filas con una CURP sin errores y con el otro dato legible. Un dato que no se entiende no se
señala aquí: ya lo hace su propia revisión.

| Dato | Nivel | Regla |
|---|---|---|
| Nacimiento | Error | Fecha completa, con el siglo de la posición 17 |
| Sexo | Error | Sólo si la CURP dice `H` o `M` y el valor se reconoce |
| RFC | Por confirmar | Los diez primeros caracteres, si es de persona |
| Nombre | Por confirmar | Posiciones 1 a 4 y 14 a 16 |

* **Sexo**: `H`, `HOMBRE`, `MASCULINO`, `M`, `MUJER`, `F`, `FEMENINO`. La `M` sola es ambigua, y se decide por
  la columna: si hay `H`, es mujer; si hay `F`, es masculino; si están las dos o ninguna, las `M` no se
  comparan, y se avisa.
* **Nombre**: con las reglas oficiales. Ñ y caracteres especiales dan `X`; se usa la primera palabra, saltando
  las preposiciones y artículos del catálogo (`DE`, `DEL`, `LA`, `VON`…); con dos nombres, `MARIA`, `MA`, `M`,
  `JOSE` y `J` (con punto o sin él) ceden el sitio al segundo; sin segundo apellido, vocal o consonante
  interna, `X`. Los acentos no cuentan.
* La segunda posición puede ser siempre `X`: es como RENAPO evita las palabras altisonantes. No se guarda ese
  catálogo.
* **En una sola columna** no se sabe qué palabras son apellidos: se prueban los dos órdenes (nombre primero o
  apellidos primero) y todos los cortes. Si alguno cuadra, no se señala. Con una sola palabra no se compara.
* El problema es de la celda de la CURP y se marcan las dos. El texto dice que no coinciden, no cuál está mal.

## 4. Qué propone la aplicación

Por el nombre de la columna (sin acentos ni mayúsculas, por palabras) y, si no dice nada, por el contenido:
al menos el 80 % de una muestra de 1 000 valores con dato que cumplan la estructura de `curp`, `rfc` o
`correo`. Teléfono, código postal y fecha sólo se proponen por el nombre o por el tipo de la columna, porque
un número de 5 o de 10 dígitos puede ser cualquier cosa.

«Obligatoria» no se propone nunca. «Sin repetir» se propone sólo en la CURP: un RFC o un teléfono se pueden
repetir con razón. Las fechas futuras se permiten de entrada si el nombre dice vencimiento, vigencia o
caducidad.

## 5. Funcionamiento

* `servicios/revision_archivo.py`: las revisiones y la propuesta, sin FastAPI ni openpyxl. Con polars por
  columna y sobre valores únicos; el nombre contra la CURP, que no se puede así, sobre combinaciones únicas.
* El resultado es una tabla con `fila`, `columna`, `otra_columna`, `nivel`, `motivo` (un código cerrado) y
  `detalle`, y la huella del archivo tomada antes de leerlo.
* Es una tarea en segundo plano, con progreso y cancelable.
* Hasta 50 columnas (`max_columnas_revision`).

### API, en `/sesion/{id}/revision`

| Ruta | Qué hace |
|---|---|
| `GET /columnas` | Las columnas, con la revisión propuesta y la comparación propuesta |
| `POST` | Lanza la revisión; 202 |
| `GET /{tarea}/progreso`, `DELETE /{tarea}` | Como en los demás |
| `GET /{tarea}/resumen` | Filas, filas con algún problema, y cuántos por nivel, columna y motivo |
| `POST /{tarea}/problemas` | La lista por páginas, con filtro de nivel, columna y motivo |
| `POST /{tarea}/salida` y sus dos de seguimiento | `formato`: `copia` o `lista` |

Errores en lenguaje llano: columna que no existe, sin nada que revisar, la misma columna dos veces, rango al
revés. Si el archivo cambió después de revisar, 409 `RESULTADO_CADUCADO` en resumen, lista y descargas.

## 6. Archivos descargados

* **Copia** (`…_revisado.xlsx`, sólo de un `.xlsx`): el libro con su formato, las celdas en rojo o amarillo
  (con las dos cosas, rojo) y dos hojas nuevas, «Problemas» y «Resumen de la revisión». Hasta
  `max_comentarios_marcado` celdas llevan además un comentario con el motivo; no sustituye a uno que ya
  hubiera. Nada más cambia: ni valores ni fórmulas. Antes de marcar se comprueban las cabeceras.
* **Lista** (`…_problemas.xlsx`): sólo esas dos hojas. Es lo que sale de un `.csv`, un `.xls` o un libro de más
  de `max_celdas_formato` celdas, y se avisa antes de revisar. En un `.xlsx` normal se puede elegir también.
* **Hoja «Problemas»**: `FILA` (la de Excel), `COLUMNA`, `VALOR`, `NIVEL`, `MOTIVO` y `OTRA_COLUMNA`, por fila. Si no
  caben en Excel van los primeros, y el resumen dice cuántos faltan.
* Si el libro ya tiene una hoja con ese nombre, la nueva se numera. Fórmulas escapadas, como siempre.
* Sin problemas no hay nada que descargar, y se dice.

## 7. Pantalla

1. **Archivo**. Como en Limpiar, con su configuración guardada.
2. **Qué revisar**. Una fila por columna: ejemplo de valores, selector de revisión, «Obligatoria» y «Sin
   repetir»; en las fechas, el rango y las futuras. Debajo, «La CURP contra sus datos». Lo propuesto lleva
   la etiqueta «Propuesta».
3. **Resultado**. El veredicto primero («312 errores y 40 por confirmar en 298 de 10 000 filas»), las cifras por
   columna, y la lista con filtros y «Ver más». El nivel se dice con texto, no sólo con color.

Cambiar el archivo, la hoja o lo que se revisa descarta el resultado. «Descargar y terminar» baja la copia o,
si no la hay, la lista.

## 8. Privacidad y registro

* Todo se calcula en el servidor. Ninguna clave sale a consultarse fuera.
* El registro de actividad apunta el archivo, cuántas columnas se revisaron y cuántos errores y por
  confirmar hubo. Nunca valores, nombres de columna ni qué motivo. Falla cerrado, como los demás.
* Los registros del servidor llevan sólo cifras.
* La configuración guardada lleva nombres de columna y opciones, como las otras; nunca datos.

## 9. Pruebas

* Cada revisión con casos buenos, malos y límite, y cada motivo al menos una vez. Todas las claves de las
  pruebas son inventadas o los ejemplos públicos de las fuentes; el repositorio es público.
* Los ejemplos de las reglas oficiales para nombres (Ñ, compuestos, preposiciones, un solo apellido…).
* La `M` ambigua, los dos órdenes del nombre y un dato ilegible que no se señala dos veces.
* La API entera: errores, caducado, registro que falla cerrado, límites y que no se filtran datos.
* La copia: colores, comentario existente respetado, fórmulas y formato intactos, cabeceras que no
  corresponden.
* En el navegador, con archivos inventados: los tres pasos, descargas, recargar, configuración, 375 px y
  teclado.
* Medición con 100 000 filas y 10 columnas revisadas. Metas: la revisión, menos de 5 s; la lista, menos de 2 s.
  La copia tarda lo que openpyxl, como la marcada de Comparar.

## 10. Documentación

README (tabla de trabajos, apartado propio, medición, pruebas), `estructura.md`, `decisiones.md`,
`rendimiento.md`, `seguridad.md` si algo lo pide, y `.gitignore` y `empaquetar.ps1` sin cambios.

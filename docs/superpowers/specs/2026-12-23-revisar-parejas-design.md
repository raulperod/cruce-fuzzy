# Decidir las parejas a mano en «Cruzar dos archivos»

Fecha: 23-12-2026. Toca la salida del cruce (`rutas/salida.py`, `modelos/salida.py`,
`servicios/generacion_salida.py`), un servicio nuevo (`servicios/revision_cruce.py`), el registro de
actividad y el paso 4 del asistente. El motor del cruce no cambia.

## 1. Qué se pide

Corregir el resultado antes de descargarlo, en vez de arreglarlo después en Excel.

Decidido por la persona usuaria:

1. Se puede decidir en **todas las filas**, no sólo en las dudosas.
2. La otra pareja se elige entre **los 5 más parecidos** o con un **buscador**.
3. El archivo lleva una columna **REVISION**, sólo si hubo alguna decisión.
4. Las decisiones se guardan **en el navegador** y se envían con cada petición, como en Consolidar.

Criterio de éxito: una dudosa se confirma, se cambia o se queda sin pareja sin salir de la pantalla, y
el archivo sale con eso. Sin decisiones, la vista previa y el archivo son idénticos a los de hoy.

Fuera de esta pieza: decidir varias filas de una vez, aplicar una decisión a todas las que tengan el
mismo nombre, recordarlas para otro cruce y hacer lo mismo en «Encontrar duplicados».

## 2. Enfoque

La tabla del cruce no se toca. Cada petición trae sus decisiones y el servidor calcula con ellas una
**tabla revisada**, de la que salen la vista previa y el archivo. Deshacer es quitar la decisión.

Descartado: guardarlas en el servidor. Quitaría el tope de decisiones, pero cada clic cambiaría algo:
necesitaría su apunte en el registro (regla 12) y un cerrojo contra dos pestañas a la vez.

## 3. Las decisiones

`Decision`: `indice_a`, `accion` (`"confirmar" | "usar" | "quitar"`) e `indice_b` (sólo con `usar`).
Como máximo **5 000** por petición y una por fila de A.

| Acción | Qué hace | REVISION |
|---|---|---|
| `confirmar` | Deja lo que hizo el programa. Vale también en una sin cruce: «es correcto que no tenga pareja» | `CONFIRMADA` |
| `usar` | Pone esa fila de B, `CRUZADO`, con el **parecido real** de las dos, aunque no llegue al umbral | `CAMBIADA A MANO` |
| `quitar` | Deja la fila en `SIN_CRUCE`, con parecido 0. Sólo en una que cruzó | `QUITADA A MANO` |

* `usar` con la misma fila de B que puso el programa se guarda como `confirmar`.
* El parecido se calcula con el algoritmo y la limpieza del cruce. Uno que por redondeo parecería
  alcanzar el umbral se queda en umbral − 1, como en `mejores_candidatos`.
* Quitar o cambiar una pareja no reasigna ninguna otra fila.
* **Columna exacta**: se puede elegir una fila de B con otro dato o sin él; el panel lo advierte.
* **Uno a uno** (`permitir_multiples` apagado): en la tabla revisada ninguna fila de B puede estar dos
  veces. Si se permiten múltiples, repetir sólo se avisa, con la etiqueta «Repetido» de siempre.

Errores (400, en lenguaje llano):

* `DECISION_NO_VALIDA`: una fila que no existe, dos decisiones para la misma, `usar` sin fila de B o
  `quitar` en una sin cruce.
* `PAREJA_OCUPADA`: el uno a uno no se cumple. Dice qué hacer: liberar antes la otra fila.

## 4. API

**`POST …/vista_previa`** y **`POST …/salida`** aceptan `decisiones` (vacía por defecto).

La vista previa añade:

* en cada detalle, `indice_a` y `revision` (`null` si no se ha decidido);
* `conteos`: cruzadas, sin cruce, dudosas, dudosas revisadas y revisadas, ya con las decisiones;
* el filtro `REVISADO`.
* `fila` (opcional en la petición): devuelve sólo esa fila de A. Tras decidir se cambia esa fila en su
  sitio, sin recargar la lista ni mover las demás.

Las **dudosas son las del programa**, según la tabla original: decidir una no la saca de ese filtro.
«Cruzadas» y «Sin cruce» van con la tabla revisada.

**`POST …/candidatos`** (nueva): recibe `indice_a`, `busqueda` (opcional, de 2 a 200 caracteres),
`decisiones` y las columnas elegidas. Devuelve la fila de A y una lista de filas de B, cada una con
`indice_b`, valor comparado, parecido, sus columnas elegidas, el dato exacto con su situación (igual,
distinto o sin dato) y, si ya tiene pareja, el valor de la fila de A que la usa.

* Sin búsqueda: la pareja actual, si la hay, y las **5 filas** de B más parecidas. Son filas y no
  textos, para que dos homónimos salgan por separado; a igual parecido, primero la del mismo dato exacto.
* Con búsqueda: las que contienen **todas las palabras**, con la limpieza del cruce, ordenadas por
  parecido. Hasta 20 y, con «Ver más», hasta 1 000: con nombres idénticos no se puede acotar.
* Se apoya en `candidatos_b` y `exactos_b`, ya guardados con el resultado y atados a la huella de B.
* Es una consulta: no se apunta en el registro (regla 12). Va en `asyncio.to_thread`.

Si se volvió a subir un archivo y tiene menos filas que el cruce, da el error de siempre: volver a cruzar.

## 5. Archivo descargado

* `REVISION` va al final, después de las tres columnas de siempre, vacía en las filas sin decidir.
* Es un nombre reservado sólo cuando va a salir: una columna del usuario llamada así pasa entonces a
  `A_REVISION` o `B_REVISION`. Sin decisiones conserva su nombre, como hoy.
* «Sólo las sin cruce» usa la tabla revisada.
* `RESULTADO_DESCARGADO` y `TRABAJO_LANZADO` llevan `decisiones`, **cuántas** hubo: ni filas ni valores.
  Para que llegue a la descarga, `Descarga` guarda la cifra.

## 6. Pantalla

**Tabla.** Botón «Revisar» en cada fila y una etiqueta con lo decidido. Hoy sólo se ven las primeras 20
filas, así que se añade **«Ver más»**: sin él, con 40 dudosas no se llegaría a la mitad. Llega a 5 000 filas,
el mismo tope que las decisiones.

**Panel** (`componentes/PanelRevision.tsx`, un `<dialog>` nativo propio: `Dialogo` se reserva para
confirmar lo que no tiene vuelta atrás). Muestra la fila de A, la pareja actual, los
candidatos y el buscador. Acciones: «Es correcta» (o «Es correcto que no tenga pareja»), «Usar ésta»,
«Dejar sin pareja» y «Deshacer». Al decidir pasa a la siguiente sin revisar de la lista que se veía al
abrirlo; al acabar esa lista lo dice y se cierra. Todo se puede usar con el teclado.

**Avisos.**

* Arriba: «Revise 40 filas» pasa a «Faltan 28 de 40 por revisar» y, al terminar, a un aviso verde.
  Descargar nunca se bloquea.
* Una fila de B ocupada, en uno a uno, sale con «Usar ésta» apagado y el nombre de quien la tiene.
* Si el servidor rechaza una decisión, no se guarda y se muestra el motivo. Pasa, por ejemplo, al
  deshacer una quitada cuya fila de B ya se dio a otra.
* Al llegar a 5 000 se dice, y no se admiten más.

**Estado.** `decisiones` vive en `estado/asistente.ts` y se guarda con lo demás en `sessionStorage`:
sobrevive a recargar la página. Se borra con lo que descarta el resultado: volver a cruzar, cambiar un
archivo o una columna, o cargar una configuración. Si hay decisiones, **antes se pide confirmarlo**. Una
decisión nueva pone `descargado` en falso. Las configuraciones guardadas no las llevan.

## 7. Seguridad

* `decisiones` se valida con pydantic: tope de lista, enteros ≥ 0 y acciones cerradas. Los índices se
  comprueban además contra las filas del cruce.
* La ruta nueva se incluye como las demás, con `SesionActual`, que comprueba el dueño.
* La búsqueda es texto literal, nunca una expresión regular, y no se escribe en ningún registro.
* `REVISION` sale de una lista cerrada y no necesita escape. Los datos de A y B, como siempre.

## 8. Rendimiento

Con 100 000 filas por lado, en la PC:

| Qué | Meta |
|---|---|
| Vista previa sin decisiones | Como hoy, sin diferencia medible |
| Vista previa con 5 000 decisiones | Menos de 0,3 s más |
| Panel, la primera vez (prepara B) | Menos de 1,5 s |
| Panel, las siguientes, y el buscador | Menos de 0,5 s |

Se añade `benchmark.py --revision`. En la Raspberry no se puede medir desde aquí: se dirá.

## 9. Pruebas

* **Servicio** (`test_revision_cruce.py`): cada acción; el parecido real y el redondeado; confirmar una
  sin cruce; uno a uno (ocupada, liberada, dos decisiones a la misma fila de B); cada decisión no válida;
  sin decisiones, la misma tabla.
* **Candidatos**: homónimos por separado, el mismo dato exacto primero, búsqueda con acentos y varias
  palabras, signos de expresión regular tomados como texto, B vacío.
* **API**: conteos y filtros, las dudosas no se mueven, 400 con su mensaje, 5 001 decisiones, la sesión de
  otra persona.
* **Archivo**: `REVISION` sólo con decisiones, choque de nombre, «sólo sin cruce», `.xlsx` y `.csv`.
* **Registro**: el número de decisiones, y que con la base ocupada no se entrega el archivo.
* **Pantalla**: no hay pruebas automáticas de la interfaz. El reductor se comprueba con un guion y el
  recorrido, en el navegador, también a 375 px y sólo con teclado.

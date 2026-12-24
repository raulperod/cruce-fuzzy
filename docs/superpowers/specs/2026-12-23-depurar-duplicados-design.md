# Depurar el archivo en «Encontrar duplicados»

Fecha: 23-12-2026. Toca `servicios/duplicados.py`, `rutas/duplicados.py`, `modelos/duplicados.py`, un
servicio nuevo (`servicios/depuracion.py`), las configuraciones guardadas, el registro de actividad y el
paso 4 del asistente. La búsqueda de duplicados no cambia.

## 1. Qué se pide

Descargar el archivo ya sin las filas repetidas, en vez de borrarlas a mano en Excel.

Decidido por la persona usuaria:

1. Qué fila se conserva lo propone **una regla que ella elige**, y puede cambiarlo grupo por grupo.
2. A los grupos marcados **«revisar»** no se les quita nada hasta que alguien decida. No impiden descargar.
3. El archivo depurado lleva **los datos, y aparte las filas quitadas**, para poder comprobarlo.

Criterio de éxito: un padrón con duplicados sale depurado sin abrir Excel, y de cada fila quitada se puede
saber cuál se conservó en su lugar. Lo que hoy se descarga sigue saliendo idéntico.

Fuera de esta pieza: combinar filas (copiar a la conservada un dato que sólo tiene la quitada), conservar
el formato del Excel original y volver a formar grupos a mano (partir uno en dos o juntar dos).

## 2. Enfoque

La tabla de grupos no se toca. Cada petición trae la regla y las decisiones, y el servidor calcula con
ellas qué filas se conservan; de ahí salen la vista previa y el archivo. Es lo mismo que en «Cruzar».

Descartado: guardarlas en el servidor. Cada clic cambiaría algo: necesitaría su apunte en el registro
(regla 12) y un cerrojo contra dos pestañas a la vez.

## 3. Qué fila se conserva

**Regla**, una para todo el archivo:

| `regla` | Conserva |
|---|---|
| `completa` (por defecto) | La que tiene menos celdas sin dato |
| `primera` / `ultima` | La primera o la última del archivo |
| `reciente` | La de fecha mayor en `columna_fecha` |

* «Sin dato» es lo mismo que en la columna exacta: vacía, `S/D`, `N/A`, `-`, `00/00/0000`…
* Cuentan todas las columnas del archivo.
* **Empates**: gana la más completa y, si siguen iguales, la primera del archivo.
* **Fechas**: se leen con los formatos de la columna exacta, valor a valor, como día/mes y con su hora. Un
  año de dos cifras no se lee como fecha. Una fila sin fecha legible pierde contra cualquiera que la tenga;
  si no la tiene ninguna del grupo, decide `completa`, y se dice en cuántos grupos pasó.
* Si la columna no tiene ninguna fecha legible, 400: elija otra.

**Decisión** de una persona sobre un grupo: `grupo` y `conservar`, las filas que se quedan (al menos una),
o `todas: true` («No son duplicados»).

* Fija las filas: **cambiar después la regla no altera un grupo ya decidido**. Aceptar la propuesta guarda
  la fila propuesta en ese momento.
* Se pueden conservar varias, si el grupo juntó a dos personas.
* Como máximo **5 000** grupos, uno por decisión, y 1 000 filas en `conservar`.

**Qué se quita**: en cada grupo decidido, las filas que no se conservan; en uno sin decidir y sin
«revisar», todas menos la de la regla; en uno «revisar» sin decidir, ninguna. Las filas sin grupo y las que
no tenían dato se conservan siempre. Un grupo nunca se queda sin filas.

Errores (400, en lenguaje llano): `DECISION_NO_VALIDA` si el grupo no existe, está dos veces, no conserva
ninguna fila o cita una que no es suya; y también si el archivo cambió después de buscar. Las decisiones son
posiciones: sobre otro archivo borrarían a otra persona. Para saberlo, el resultado guarda la huella del
archivo, tomada antes de leerlo. Se comprueba, haya o no decisiones, en la vista previa y al generar
`depurado` o `quitadas`.

## 4. API

**`POST …/vista_previa`** acepta `regla` (sin ella, `completa`), `columna_fecha`, `decisiones` y `grupo`
(opcional: sólo las filas de ese grupo, que es lo que enseña el panel). Añade a la respuesta:

* `detalles`, uno por fila: `fila`, `grupo`, `conserva` y `decidido`;
* `conteos`: filas quitadas, filas que quedan, grupos por revisar pendientes, grupos decididos y grupos sin
  fecha legible;
* `siguiente`: el próximo grupo «revisar» sin decidir después de `grupo` y, al llegar al final, desde el
  principio; sin `grupo`, el primero. Nulo si no queda ninguno;
* con `grupo`, `propuesta`: la fila que elige la regla, que en un grupo grande puede no estar en la página.

El filtro «Por revisar» es siempre el del programa: decidir un grupo no lo saca de la lista.

**`POST …/salida`**: `filas` admite además `depurado` y `quitadas`, con la regla y las decisiones. Los
valores de hoy (`duplicados` y `todas`) no las miran y dan el mismo archivo.

No hay rutas nuevas.

## 5. Archivos descargados

* **Depurado** (`…_depurado.xlsx` o `.csv`): las columnas del archivo, con su nombre y su orden, y las filas
  que quedan, en su orden original. Sin columnas añadidas.
* **Hoja «Quitadas»** en el `.xlsx`, sólo si se quitó alguna; o `…_quitadas.csv` como descarga aparte,
  porque un CSV no tiene hojas. Lleva `FILA_ORIGINAL`, `GRUPO`, `SE_CONSERVO` (los números de fila que
  quedaron; con más de 20, los primeros y «y N más»), `DECISION` (`REGLA` o `A MANO`) y las columnas del
  archivo. Un nombre que choque lleva `_DUP`, como hoy.
* El tope de filas de Excel se comprueba antes, en las dos hojas.
* `TRABAJO_LANZADO` y `RESULTADO_DESCARGADO` llevan cuántas filas se quitaron (`quitadas`) y cuántos grupos
  se decidieron (`decisiones`). Nunca cuáles.

## 6. Pantalla

**Regla**: un selector encima de la vista previa y, con `reciente`, el de la columna. Al cambiarla, la vista
previa y las cifras se actualizan.

**Vista previa**: cada fila dice «Se conserva» o «Se quita»; las de un grupo por revisar, «Sin decidir». No
depende sólo del color. Un botón «Revisar» por grupo, en su primera fila. «Ver más» llega a 5 000 filas (hoy,
200), y el aviso de arriba abre el primer grupo por revisar aunque no esté en la lista.

**Panel** (`<dialog>` propio, como el de Cruzar): las filas del grupo, con las celdas que difieren
resaltadas y una casilla «Conservar» en cada una, marcada según la propuesta. En un grupo por revisar se
marca también la que propone la regla, y se dice que aún no se ha aplicado.

* «Guardar» (apagado sin ninguna marcada), «No son duplicados», «Deshacer» y «Siguiente por revisar».
* Al decidir un grupo por revisar pasa al siguiente; al decidir otro, se cierra.
* Grupos grandes: 50 filas y «Ver más», hasta 1 000. En uno mayor sólo se puede decidir entre lo que se ve o
  «No son duplicados», y se dice.
* Mientras guarda no se cierra, y sigue al grupo por su número, nunca por su posición en la lista. Si el
  servidor rechaza la decisión, no se guarda y se dice por qué.

**Avisos**: el veredicto dice «Se quitarán 120 de 5 000 filas. Faltan 8 grupos por revisar: conservan todas
sus filas». Descargar nunca se bloquea.

**Descarga**: «Archivo depurado» se suma a las dos opciones de hoy, y sigue elegida la de siempre. Con CSV
aparece también «Las filas quitadas». El formato y qué descargar pasan al estado del asistente, para que
«Descargar y terminar» (`App.tsx`) entregue lo elegido; hoy entrega siempre las filas con duplicados.

**Estado**: la regla y las decisiones viven en `estado/duplicados.ts` y en `sessionStorage`. Las decisiones
se borran con el resultado (buscar de nuevo, o cambiar el archivo, una columna o una opción), y **antes se
pide confirmarlo**. Un cambio de regla o de decisión pone `descargado` en falso.

**Configuraciones**: guardan la regla y, en su caso, la columna de fecha; nunca las decisiones. Las que ya
existen valen, con `completa`. Si la columna guardada no está en el archivo, se vuelve a `completa` y se
avisa en el paso 4.

## 7. Seguridad

* Todo se valida con pydantic: listas con tope, enteros con `Posicion` y la regla cerrada. Los grupos, las
  filas y la columna se comprueban contra el resultado.
* Las rutas son las de hoy, con `SesionActual`, que comprueba el dueño.
* Los datos pasan por el escape de fórmulas de siempre, también en «Quitadas». El archivo subido no se toca.
* Los registros llevan cifras, nunca celdas ni nombres de columna.

## 8. Rendimiento

Con 100 000 filas y 10 columnas, en la PC:

| Qué | Meta |
|---|---|
| Buscar duplicados | Como hoy |
| Vista previa, la primera vez (cuenta las celdas sin dato) | Menos de 1,5 s |
| Vista previa y panel, las siguientes, también con 5 000 decisiones | Menos de 0,5 s |

Las celdas sin dato se cuentan sólo en las filas con grupo y se guardan con el resultado, atadas a la
huella. Se añade `benchmark.py --depurar`. En la Raspberry no se puede medir desde aquí: se dirá.

## 9. Pruebas

* **Servicio** (`test_depuracion.py`): cada regla, sus empates, «S/D» como vacío; fechas de Excel, en texto,
  con hora, ilegibles y mezcladas; un grupo sin ninguna fecha; las decisiones y cada una no válida; cambiar
  la regla con un grupo decidido.
* **Al azar**: conservadas más quitadas dan siempre el archivo entero, ningún grupo queda vacío y uno
  «revisar» sin decidir queda intacto. Se compara con una versión ingenua, fila a fila.
* **API**: conteos, `siguiente` (también al dar la vuelta), otro archivo con las mismas filas y columnas,
  5 001 decisiones, la sesión de otra persona.
* **Archivo**: orden y columnas originales, «Quitadas» y su CSV, choque de nombres, fórmulas escapadas, sin
  nada que quitar, y las descargas de hoy sin cambios.
* **Registro**: las cifras, y que sin apunte no se entregue.
* **Pantalla**: no hay pruebas automáticas de la interfaz. El reductor y las carreras (dos clics, cerrar o
  cambiar la regla con una respuesta en camino) se comprueban con un guion, y el recorrido, en el navegador,
  también a 375 px y sólo con teclado.

## 10. Documentación

README (recorrido, archivo resultado y la frase «Marcar o borrar duplicados se hace en Excel», que deja de
ser cierta), `decisiones.md`, `rendimiento.md` y `estructura.md`.

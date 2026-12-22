# Reglas de la consolidación

Parte de las convenciones de [CLAUDE.md](../../CLAUDE.md).

Este módulo **escribe sobre datos oficiales**, así que sus reglas son más
estrictas que las del cruce, donde sólo se lee.

1. **Emparejamiento exacto, nunca difuso.** Una coincidencia equivocada corrompe
   un registro. La clave se normaliza (espacios, mayúsculas, acentos, ceros a la
   izquierda), pero después se compara exacta.
2. **Nunca sobrescribir con vacío** salvo que se pida expresamente. Que alguien
   no llenara su celda no puede borrar lo que ya había.
3. **Ante la ambigüedad, no adivinar.** Clave repetida en lo devuelto: esas
   filas se dejan fuera y se informa. Clave repetida en la base: igual por
   defecto, aunque se puede pedir explícitamente que se escriba el mismo dato
   en todas las filas que la comparten — nunca se elige por cuenta propia.
4. **Los conflictos no se resuelven solos.** Si dos archivos proponen valores
   distintos para la misma celda, no se aplica ninguno hasta que una persona
   elija. El orden de llegada no decide nada.
5. **Nada se aplica sin que se haya podido revisar.** El informe se calcula
   entero antes de tocar el archivo, y se puede excluir cambio a cambio.
6. **Se trabaja con exclusiones, no con inclusiones.** El caso normal es
   "aplícalo todo menos estos", y así la petición no lleva miles de
   identificadores.
7. **Filas nuevas no se añaden**, sólo se informan. Dar de alta registros es
   otra operación, con otros riesgos.
8. **Comparar es distinto de escribir.** Se compara en forma canónica —fechas
   como fechas, para que `01/09/2026` no salga como cambio frente a la misma
   fecha guardada— pero se escribe el valor tal y como venía.
9. **Una operación sobre el base cada vez.** Aplicar, deshacer, cargar otro base,
   cambiar su hoja y calcular el informe ponen su marca en `en_curso`
   («aplicar», «deshacer», «base», «hoja», «informe») bajo `estado.cerrojo`
   (`_ocupar` en `rutas/consolidacion.py`). Otra a la vez —también un segundo
   aplicar o un segundo «Calcular»— da 409 `CONSOLIDACION_EN_CURSO` con lo que
   está en curso («Se está aplicando la consolidación; espere a que termine.»).
   Quitar un devuelto con cualquiera de ellas en curso, 409: hay que esperar.
   Subir un devuelto, 409 durante «deshacer», «base» u «hoja»; durante «aplicar»
   o «informe» se admite. La lista de devueltos de la ronda sólo se cambia bajo
   `estado.cerrojo`. Véanse en «Decisiones ya tomadas» el porqué y lo que lee el
   informe.

Al tocar este módulo, repase esta lista y añada la prueba que corresponda.

**«Separar por columna» es la excepción**: no escribe sobre el base, sólo lo
lee para repartirlo en varios `.xlsx` dentro de un `.zip`. Por eso no sigue
esta lista de reglas de escritura ni necesita revisión previa; sí tiene su
propio tope (`MAX_GRUPOS_SEPARAR`) para no generar cientos de archivos con una
columna que en realidad es casi una clave. Admite una o dos columnas: con dos,
la primera es una carpeta dentro del `.zip` y la segunda, un archivo dentro de
ella (`GrupoSeparado.ruta` lleva un valor por columna, en ese orden). Se
lanza como una tarea en segundo plano igual que el cruce (`servicios/tareas.py`,
`GET .../separar/{id_tarea}/progreso`), no como una petición que espera a que
termine: con archivos grandes tarda varios segundos, y así la interfaz puede
mostrar una barra de progreso en vez de quedarse a ciegas.

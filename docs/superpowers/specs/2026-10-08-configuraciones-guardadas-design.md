# Configuraciones guardadas — especificación

Fecha: 8 de octubre de 2026 · Estado: **pendiente de revisión**

## 1. Para qué

En la oficina se repiten cada semana o cada mes los mismos trabajos —el mismo
cruce, la misma consolidación, la misma separación— con archivos nuevos pero
del mismo formato. Hoy hay que volver a elegir columnas, umbral, limpieza,
claves y parejas cada vez.

Esta función permite **guardar la configuración** de una tarea en un archivo y
**cargarla** la vez siguiente, de modo que todo lo que coincida con los
archivos nuevos venga ya elegido, y la persona sólo revise y confirme.

**Éxito** es que repetir el trabajo del mes consista en: subir los archivos,
cargar la configuración, recorrer los pasos confirmando y ejecutar; sin
volver a elegir nada que no haya cambiado, y sin que nada se aplique sin
haberse visto.

### Lo que dijo la persona usuaria / lo que se supone

| Dicho | Supuesto |
|---|---|
| Echa en falta poder repetir trabajo repetitivo | Los archivos de cada mes tienen casi las mismas columnas, a veces con el nombre escrito distinto |
| Al cargar: rellenar y **repasar paso a paso** (no ir directo al final, no ejecutar solo) | Varias personas de la misma oficina se pasan las configuraciones |
| Guardar como **archivo que se descarga** | |
| Columnas con nombre distinto: tolerar la forma **y sugerir parecidas** | |
| Enfoque: el **servidor valida y empareja**, la interfaz aplica | |

## 2. Alcance

**Dentro:** guardar y cargar la configuración de las tres tareas (Cruzar,
Consolidar, Separar); emparejar las columnas guardadas con las del archivo
nuevo; mostrar lo encontrado, lo sugerido y lo que falta al recorrer los pasos.

**Fuera de esta versión:** ejecutar una configuración desde el inicio con un
solo botón; editar una configuración sin pasar por la tarea; combinar dos
configuraciones; guardar configuraciones en el navegador o en el servidor
(decidido: sólo archivo descargado).

## 3. El archivo de configuración

### 3.1 Qué es

Un archivo JSON pequeño de **una sola tarea**, que se descarga con «Guardar
configuración» y se llama `<nombre>.crucefuzzy.json`. Contiene **sólo nombres
de columnas y opciones, nunca datos**: ni valores de celda ni nombres de
archivo. Se puede pasar a otra persona sin exponer información de los
registros.

No guarda las decisiones de cada informe (exclusiones, qué archivo gana cada
conflicto): son decisiones sobre los datos de ese mes, y repetirlas a ciegas
iría contra «nada se aplica sin poder revisarlo» (reglas de la
consolidación, 5).

### 3.2 Forma

Campos comunes:

| Campo | Tipo | Regla |
|---|---|---|
| `formato` | texto | Exactamente `"crucefuzzy-configuracion"` |
| `version` | entero | `1`. Mayor que la que conoce la aplicación → se rechaza |
| `tarea` | texto | `"cruce"`, `"consolidar"` o `"separar"` |
| `nombre` | texto, opcional | 1–120 caracteres |
| `guardada` | fecha `AAAA-MM-DD`, opcional | Sólo informativa |
| `cruce` / `consolidar` / `separar` | objeto | Exactamente el de su `tarea`; los otros dos ausentes |

`cruce` (reutiliza los modelos de `modelos/cruce.py`):

| Campo | Tipo | Regla |
|---|---|---|
| `columna_a`, `columna_b` | texto | 1–300 caracteres |
| `umbral` | entero | 0–100 |
| `algoritmo` | texto | Uno de `Algoritmo` (`ratio`, `partial_ratio`, `token_sort_ratio`, `token_set_ratio`, `WRatio`) |
| `normalizacion` | objeto | `OpcionesNormalizacionEntrada` (`minusculas`, `quitar_acentos`, `colapsar_espacios`, `quitar_puntuacion`) |
| `permitir_multiples` | booleano | |
| `salida_a`, `salida_b` | lista de textos | Hasta 500 nombres de 1–300 caracteres |

`consolidar` (reutiliza los modelos de `modelos/consolidacion.py`):

| Campo | Tipo | Regla |
|---|---|---|
| `columna_clave_base`, `columna_clave_aportacion` | texto | 1–300 caracteres |
| `opciones_clave` | objeto | `OpcionesClaveEntrada` |
| `parejas` | lista de `{destino, origen}` | 1–200, como `ParejaEntrada` |
| `permitir_borrado` | booleano | |
| `aplicar_a_clave_repetida_base` | booleano | |

`separar`:

| Campo | Tipo | Regla |
|---|---|---|
| `columnas` | lista de textos | 1 o 2 nombres de 1–300 caracteres, distintos |

Ejemplo (cruce):

```json
{
  "formato": "crucefuzzy-configuracion",
  "version": 1,
  "tarea": "cruce",
  "nombre": "Padrón contra expedientes",
  "guardada": "2026-10-08",
  "cruce": {
    "columna_a": "NOMBRE",
    "columna_b": "NOMBRE COMPLETO",
    "umbral": 85,
    "algoritmo": "token_sort_ratio",
    "normalizacion": {
      "minusculas": true,
      "quitar_acentos": true,
      "colapsar_espacios": true,
      "quitar_puntuacion": true
    },
    "permitir_multiples": false,
    "salida_a": ["NOMBRE", "CLAVE"],
    "salida_b": ["FOLIO", "ESTATUS"]
  }
}
```

### 3.3 Validación

La autoridad sobre qué es un archivo válido es el modelo pydantic del
servidor (regla de seguridad 6). La interfaz sólo comprueba antes de enviar
que el archivo pesa como mucho **64 KB** y que es JSON; todo lo demás lo
decide el servidor. Mensajes, en lenguaje llano:

| Caso | Mensaje |
|---|---|
| No es JSON o falta `formato` | «Este archivo no es una configuración de CruceFuzzy.» |
| `version` mayor que la conocida | «Esta configuración se guardó con una versión más nueva de CruceFuzzy. Actualice la aplicación para usarla.» |
| `tarea` distinta de la abierta | «Este archivo es una configuración de Consolidar, no de Cruzar.» |
| Un valor fuera de sus límites | «La configuración tiene un valor que no es válido (umbral: debe estar entre 0 y 100).» — se nombra el campo, no el error técnico |
| Más de 64 KB | «El archivo es demasiado grande para ser una configuración.» |

Un archivo rechazado no toca nada de la tarea ni de la sesión.

## 4. Emparejar columnas (servidor)

### 4.1 Cuándo

La configuración se puede cargar en el paso 1 antes o después de subir los
archivos. La interfaz la conserva y pide el emparejamiento **cada vez que
llega un archivo que la configuración necesita** (y una vez al cargarla, con
los que ya estén). Cada llamada resuelve sólo lo que se puede resolver con los
archivos presentes; lo demás vuelve como `pendiente`.

### 4.2 Contra qué

| Tarea | Campos | Se buscan en |
|---|---|---|
| Cruzar | `columna_a`, `salida_a` | archivo A |
| | `columna_b`, `salida_b` | archivo B |
| Consolidar | `columna_clave_base`, cada `parejas[].destino` | archivo base |
| | `columna_clave_aportacion`, cada `parejas[].origen` | columnas **comunes a todos** los devueltos cargados (la misma lista que ofrece hoy el paso «Columnas») |
| Separar | cada `columnas[]` | el archivo subido (ranura base) |

### 4.3 Cómo se decide, para cada nombre guardado

1. **Igual salvo la forma.** Se comparan las formas canónicas: minúsculas,
   sin acentos, `_` `-` `.` como espacio, espacios colapsados y recortados
   (reutilizando la normalización existente). Si exactamente una columna del
   archivo coincide → **encontrada**. Si coinciden varias, se prefiere la
   escrita idéntica al nombre guardado (→ encontrada); si ninguna es
   idéntica → **sugerida**, con la primera en orden del archivo.
2. **Parecida.** Si el paso 1 no da nada, se compara la forma canónica con
   las de todas las columnas usando rapidfuzz (`token_sort_ratio`). Si la
   mejor alcanza `ajustes.umbral_sugerencia_columna` (**80**, en `config.py`)
   **y** supera a la segunda en al menos 5 puntos → **sugerida**, con su
   puntuación.
3. Si no → **ausente**.

Una columna del archivo puede ser la respuesta de más de un campo (p. ej. una
columna que es a la vez de comparación y de salida); no se impone
exclusividad.

### 4.4 Interfaz del servidor

`POST /api/sesion/{id}/configuracion/resolver`

Petición: `{ "configuracion": <contenido del archivo> }`.

Respuesta:

```json
{
  "tarea": "cruce",
  "nombre": "Padrón contra expedientes",
  "opciones": { "umbral": 85, "algoritmo": "token_sort_ratio", "...": "..." },
  "columnas": [
    { "campo": "columna_b", "indice": null, "guardada": "NOMBRE COMPLETO",
      "estado": "sugerida", "columna": "NOMBRE COMPL.", "parecido": 92 },
    { "campo": "parejas.destino", "indice": 3, "guardada": "ESTATUS",
      "estado": "encontrada", "columna": "Estatus", "parecido": null },
    { "campo": "columna_a", "indice": null, "guardada": "NOMBRE",
      "estado": "pendiente", "columna": null, "parecido": null }
  ]
}
```

- `estado`: `encontrada` | `sugerida` | `ausente` | `pendiente` (falta el
  archivo donde buscarla).
- `indice`: posición dentro de la lista (`salida_a`, `parejas`, `columnas`);
  `null` en los campos simples.
- `opciones`: las opciones que no dependen de los archivos, ya validadas.

### 4.5 Organización del código

| Archivo | Responsabilidad |
|---|---|
| `backend/modelos/configuracion.py` | Formato del archivo (pydantic, con unión discriminada por `tarea`) y modelos de la respuesta |
| `backend/servicios/configuraciones.py` | `forma_canonica(nombre)`, `emparejar_columna(guardada, columnas) -> Resolucion`, `resolver(configuracion, columnas_por_origen)`; funciones puras, sin FastAPI |
| `backend/rutas/configuracion.py` | El endpoint: obtiene las columnas de la sesión y llama al servicio; fino |
| `backend/config.py` | `umbral_sugerencia_columna: int = 80`, `max_bytes_configuracion: int = 65_536` |
| `frontend/src/tipos/configuracion.ts` | Espejo de los modelos |
| `frontend/src/servicios/configuracion.ts` | Construir el archivo desde el estado de cada asistente; leer el archivo elegido; llamar a `resolver` |
| `frontend/src/componentes/` | `FranjaConfiguracion` (franja fija), `DialogoGuardarConfiguracion`, `MarcaSugerida` (etiqueta + «Confirmar») |
| Reductores (`estado/`) | Acciones para aplicar una resolución y confirmar sugerencias |

Guardar **no** pasa por el servidor: la interfaz arma el archivo con la forma
de 3.2.

### 4.6 Seguridad y registros

- El cuerpo de la petición se limita a `max_bytes_configuracion`, medido sobre
  lo que llega (regla de seguridad 3).
- Ningún nombre del archivo de configuración se usa para construir rutas.
- Los registros llevan sólo cifras: tarea, cuántas columnas encontradas,
  sugeridas, ausentes y pendientes. Nunca nombres de columna (regla 4).

## 5. Interfaz

### 5.1 Guardar

| Tarea | Dónde aparece «Guardar configuración» |
|---|---|
| Cruzar | Paso «Resultado», en la tarjeta de descarga |
| Consolidar | Paso «Revisar y aplicar» (informe), y tras aplicar en «¿Y ahora?» como «¿Lo repetirá? Guardar configuración» |
| Separar | Paso «Separar», en cuanto hay columnas elegidas |

Abre un diálogo con un campo **Nombre** (relleno con una propuesta, p. ej.
«Cruce NOMBRE ↔ NOMBRE COMPLETO», «Consolidar por FOLIO», «Separar por AREA»)
y «Guardar». Descarga `<nombre saneado>.crucefuzzy.json` y confirma:
«Configuración guardada. Para repetir esta tarea, cárguela en el paso 1.»

### 5.2 Cargar

En el paso 1 de cada tarea, bajo la zona de carga: enlace «Usar una
configuración guardada» (selector de archivos `.json`). Mientras está en uso,
una franja fija bajo el indicador de pasos, en todos los pasos:

> Usando «Padrón mensual» · 6 de 7 columnas encontradas, 1 por confirmar ·
> **Dejar de usarla**

«Dejar de usarla» conserva lo elegido y quita marcas y franja. Cargar otra
configuración sustituye a la anterior.

### 5.3 Al recorrer los pasos

- **Encontrada:** viene elegida, sin marca.
- **Sugerida** (columnas que deciden el resultado: comparación A/B, claves,
  parejas, columnas de separar): preseleccionada, con etiqueta ámbar
  «Sugerida (92): la configuración decía NOMBRE COMPLETO» y botón
  **Confirmar**. Mientras quede alguna sin confirmar en el paso,
  «Continuar» se desactiva con la pista «Confirme 1 columna sugerida».
  Elegir otra en el selector cuenta como confirmación.
- **Ausente:** selector vacío y, debajo, «La configuración usaba
  “NOMBRE COMPLETO”, que no está en este archivo. Elija otra.» Para
  parejas de consolidar, la pareja se propone con el lado ausente vacío.
- **Columnas de salida del cruce:** encontradas y sugeridas se marcan solas,
  sin confirmar; en «Resultado», nota: «La configuración incluía 2 columnas
  que no están en este archivo: CURP, TELÉFONO» (y, si las hubo, «se usó
  Nombre compl. en lugar de NOMBRE COMPLETO»).
- **Opciones:** se aplican tal cual y se ven en su paso para revisarlas.
- Lo que la persona ya hubiera elegido a mano antes de cargar la
  configuración **se sustituye** por lo de la configuración sólo en los
  campos donde ésta da una columna encontrada o sugerida; los campos
  ausentes conservan lo elegido.

### 5.4 Persistencia y errores

- La configuración en uso y las sugerencias pendientes se guardan con el
  resto del estado del asistente en `sessionStorage` (decisión ya tomada):
  recargar no las pierde; cerrar la pestaña sí.
- Los errores de 3.3 se muestran con el aviso de error existente
  (`AvisoError`) en el paso 1, sin tocar lo hecho.
- Si `resolver` falla por red, se muestra «No se pudo leer la
  configuración; vuelva a intentarlo» y se puede seguir sin ella.

## 6. Pruebas (pytest)

- `forma_canonica`: mayúsculas, acentos, `_`, `-`, `.`, espacios dobles y de
  los bordes.
- `emparejar_columna`: exacta; igual salvo forma; ambigua con y sin la
  idéntica; parecida por encima de 80 con margen; por encima de 80 sin
  margen de 5 (→ ausente); por debajo de 80 (→ ausente).
- Modelo del archivo: cada fila de la tabla de 3.3; unión por `tarea`
  (objeto de otra tarea → rechazo); listas en sus límites.
- Endpoint, una por tarea: archivos presentes → estados correctos;
  archivo ausente → `pendiente`; consolidar con dos devueltos usa sólo las
  columnas comunes; cuerpo de más de 64 KB → rechazo; los registros no
  contienen nombres de columna.
- La interfaz se verifica a mano en el navegador (no hay pruebas de
  interfaz en el proyecto): guardar y volver a cargar en las tres tareas,
  con una columna renombrada y otra eliminada.

## 7. Documentación

- `CLAUDE.md`: fila en «Decisiones ya tomadas» (archivo descargado, servidor
  como autoridad del formato y del emparejamiento), estructura con los
  archivos nuevos y tabla de pruebas.
- `README.md`: sección breve de uso («Repetir un trabajo») y tabla de pruebas.

# CRUCE_FUZZY

[![Pruebas](https://github.com/raulperod/cruce-fuzzy/actions/workflows/pruebas.yml/badge.svg?branch=main)](https://github.com/raulperod/cruce-fuzzy/actions/workflows/pruebas.yml)

Aplicación web para trabajar con archivos tabulares (CSV o Excel). Hace nueve
cosas, y al abrirla se elige cuál:

| | Para qué sirve |
|---|---|
| **Cruzar dos archivos** | Encontrar qué filas de un archivo se corresponden con las de otro **aunque estén escritas de forma distinta** (coincidencia difusa), y generar un archivo con las columnas de ambos. |
| **Consolidar un archivo base** | Integrar en un archivo base lo que llenaron varias personas, revisando **cambio por cambio** antes de tocar nada y conservando el formato del libro original. |
| **Separar un archivo** | Repartir un libro de Excel en varios archivos según el valor de una o dos columnas, conservando su formato. Es la misma operación que ofrece la consolidación al terminar, pero sobre el archivo tal y como se sube. |
| **Encontrar duplicados** | Buscar dentro de un archivo las filas que parecen la misma **aunque estén escritas de forma distinta**, y devolverlas agrupadas y marcadas para decidir en Excel, o el archivo ya **sin las repetidas**. |
| **Comparar dos versiones** | Comparar la versión original de un archivo con la que le devuelven, por una columna clave: **qué filas se añadieron o quitaron y qué celdas cambiaron**, con un informe y una copia de la nueva marcada en color. Sólo lee. |
| **Unir varios archivos** | Juntar en uno solo las filas de varios archivos con casi las mismas columnas, **emparejadas por su nombre**, con una columna que dice de qué archivo viene cada fila. Se descarga con el formato del primero o sólo con los datos. |
| **Limpiar columnas** | Dejar presentables una o varias columnas de texto de un archivo (espacios de más, mayúsculas, acentos), **cada una a su modo**, viendo antes qué cambiará, y descargar **el mismo archivo** con esas celdas corregidas y el resto intacto. |
| **Revisar un archivo** | Saber **qué celdas están mal capturadas** antes de usar un archivo o de devolverlo: CURP, RFC, fechas, correos, teléfonos, códigos postales, vacías y repetidas, y si la CURP cuadra con el resto de la fila. Se descarga una copia con esas celdas en color y la lista. No corrige nada. |
| **Poner reglas de captura** | Preparar un archivo para que otras personas lo llenen **sin equivocarse**: listas desplegables, límites para números y fechas, y columnas que sólo se pueden llenar según lo que diga otra. Son reglas de Excel (sin macros), con color y mensaje de error, y se puede proteger la hoja con una contraseña. |

Todo el procesamiento ocurre en el servidor donde se instala. **Ningún dato sale
de esa máquina**: no hay servicios externos, ni telemetría, ni recursos
descargados en tiempo de ejecución. La única excepción es opcional y hay que
pedirla: el [acceso desde fuera de la oficina](#acceso-desde-fuera-cloudflare),
con el que los archivos **pasan** por Cloudflare al subirlos y descargarlos, sin
guardarse allí.

---

## Índice

1. [Qué resuelve](#qué-resuelve)
2. [Requisitos](#requisitos)
3. [Instalación en Windows](#instalación-en-windows)
4. [Instalación sin conexión a internet](#instalación-sin-conexión-a-internet)
5. [Ejecución](#ejecución)
6. [Configuración](#configuración)
7. [Los algoritmos de similitud](#los-algoritmos-de-similitud)
8. [Cómo se comporta el cruce](#cómo-se-comporta-el-cruce)
9. [Rendimiento](#rendimiento)
10. [El archivo resultado](#el-archivo-resultado)
11. [La fila de los nombres de las columnas](#la-fila-de-los-nombres-de-las-columnas)
12. [Consolidar un archivo base](#consolidar-un-archivo-base)
13. [Encontrar duplicados](#encontrar-duplicados)
14. [Comparar dos versiones](#comparar-dos-versiones)
15. [Unir varios archivos](#unir-varios-archivos)
16. [Limpiar columnas](#limpiar-columnas)
17. [Revisar un archivo](#revisar-un-archivo)
18. [Poner reglas de captura](#poner-reglas-de-captura)
19. [Repetir un trabajo](#repetir-un-trabajo)
20. [Servidor con usuarios](#servidor-con-usuarios)
21. [Registro de actividad](#registro-de-actividad)
22. [Estado del servidor](#estado-del-servidor)
23. [Servidor en la Raspberry](#servidor-en-la-raspberry)
24. [Acceso desde fuera (Cloudflare)](#acceso-desde-fuera-cloudflare)
25. [Seguridad y tratamiento de los datos](#seguridad-y-tratamiento-de-los-datos)
26. [Desarrollo](#desarrollo)
27. [Guardar una copia del proyecto](#guardar-una-copia-del-proyecto)
28. [Problemas frecuentes](#problemas-frecuentes)

---

## Qué resuelve

### Cruzar dos archivos

Cruzar dos listados que se refieren a las mismas personas o entidades pero que
no comparten una clave común y están escritos de forma distinta:

| Archivo A | Archivo B | Puntuación |
|---|---|---|
| `José Pérez Muñoz` | `JOSE PEREZ MUNOZ` | 100 |
| `María-José González` | `MARIA JOSE GONZALES` | 95 |
| `Luis Ramírez Ortiz` | *(sin equivalente)* | 0 → `SIN_CRUCE` |

El usuario recorre cuatro pasos: cargar los dos archivos, elegir las columnas a
comparar, ajustar la exigencia de la similitud y elegir las columnas del
resultado.

Si hay personas que se llaman igual, puede comparar también otros datos, como el
domicilio (véase [Comparar varios datos](#comparar-varios-datos-opcional)), o exigir
que otra columna coincida exacta, como la fecha de nacimiento (véase
[La columna exacta](#la-columna-exacta-opcional)).

---

## Requisitos

* **Python 3.11 o superior** (probado con 3.13.14 y 3.14.7).
* **Node.js 18 o superior** (probado con 24.15), sólo para *construir* el
  frontend. La máquina donde se despliega no necesita Node.
* Windows, Linux o macOS. Las instrucciones detallan Windows por ser el entorno
  de destino.

---

## Instalación en Windows

Desde la carpeta del proyecto, en PowerShell:

### 1. Backend

```powershell
cd CRUCE_FUZZY\backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements-bloqueado.txt
```

Hay tres listas de dependencias y cada una tiene su momento:

| Archivo | Cuándo se usa |
|---|---|
| `requirements-bloqueado.txt` | **Para instalar y desplegar.** Fija las versiones exactas con las que se probó, incluidas las indirectas |
| `requirements.txt` | Sólo para **actualizar dependencias a propósito**; después se regenera el bloqueado |
| `requirements-dev.txt` | Para desarrollar: agrega pytest, ruff y mypy |

> **Por qué hay un archivo bloqueado.** `requirements.txt` sólo fija lo que se
> usa directamente; las dependencias indirectas quedaban libres. Instalando de
> cero meses después, `anyio` subió de 4.14.2 a 4.15.1, dejó obsoleto un alias
> que usa starlette y la suite de pruebas dejó de arrancar. Con el archivo
> bloqueado, lo que se instala es exactamente lo que se probó.

### 2. Frontend

```powershell
cd ..\frontend
npm install
npm run build
```

`npm run build` deja el resultado en `frontend\dist`. El backend detecta esa
carpeta al arrancar y sirve la interfaz desde el mismo puerto, así que en
producción **no hace falta ningún servidor web adicional ni configurar CORS**.

---

## Instalación sin conexión a internet

En una máquina con internet y el mismo sistema operativo y versión de Python:

```powershell
.venv\Scripts\python.exe -m pip download -r requirements-bloqueado.txt -d paquetes
```

Copie la carpeta `paquetes` junto al proyecto a la máquina de destino y allí:

```powershell
.venv\Scripts\python.exe -m pip install --no-index --find-links paquetes -r requirements-bloqueado.txt
```

Todas las dependencias tienen ruedas precompiladas (`.whl`): no se compila nada
y no hace falta un compilador de C en la máquina de destino.

El frontend se construye una sola vez en la máquina con internet; a la de
destino sólo viaja la carpeta `frontend\dist` ya construida.

---

## Ejecución

### Forma rápida en Windows: `scripts\iniciar.bat`

Los scripts del proyecto están en la carpeta `scripts\`. Haga doble clic en
**`scripts\iniciar.bat`** (o ejecútelo desde una consola). El script
se encarga de todo:

1. Comprueba que Python está instalado.
2. La primera vez, crea el entorno virtual.
3. **Comprueba que no falte ninguna dependencia** y las instala si el proyecto
   ganó alguna desde la última vez.
4. **Reconstruye la interfaz si el código es más reciente que lo construido**,
   para que nadie se quede con una versión antigua sin enterarse.
5. Genera los archivos de ejemplo en `ejemplos\` que falten.
6. Elige un **puerto libre al azar**, distinto en cada ejecución, y arranca el
   servidor en él.
7. **Abre el navegador solo**, en la dirección correcta, en cuanto el servidor
   responde.

Las comprobaciones 3 y 4 cuestan menos de un segundo cuando todo está al día, y
son las que hacen que actualizar el proyecto sea copiar los archivos y volver a
ejecutar el script.

El puerto cambia en cada ejecución a propósito, así nunca choca con otra cosa
que ya esté usando el equipo sin que haya que pensarlo. Si necesita uno fijo
(por ejemplo, para anotarlo en un acceso directo o en una regla del
cortafuegos), indíquelo como argumento: `scripts\iniciar.bat 8080`. Se detiene con
Ctrl+C o cerrando la ventana.

> El script escucha sólo en `127.0.0.1`, es decir **únicamente desde el propio
> equipo**. Para publicarlo en la red interna use el comando de la sección
> siguiente, con `--host 0.0.0.0`.

> **Si va a desarrollar en este equipo**, tenga en cuenta que el script instala
> sólo las dependencias de ejecución. Después de usarlo, reponga las
> herramientas con `pip install -r requirements-dev.txt`.

#### Los archivos de ejemplo

`ejemplos\padron_ejemplo.csv` (15 filas, separado por `;` y en cp1252) y
`ejemplos\expedientes_ejemplo.xlsx` (13 filas, libro de dos hojas). Están
construidos con las dificultades reales de un cruce de padrones: acentos
perdidos, apellidos intercambiados, errores de captura, nombres abreviados,
filas repetidas y filas sin equivalente.

Compare **NOMBRE** contra **NOMBRE COMPLETO** con umbral 80: cruzan 12 de las 15
filas. Entre ellas, `Ma. Guadalupe Torres Lara` con `MARIA GUADALUPE TORRES
LARA` (94) y `Elena Vázquez Domínguez` con `VAZQUEZ DOMINGUEZ ELENA` (100).

Para la **consolidación** se generan además `seguimiento_base.xlsx` (8 filas con
las columnas `RESPONSABLE` y `ESTATUS` vacías, cabecera azul y panel
inmovilizado) y dos archivos devueltos, `devuelto_juridico.xlsx` y
`devuelto_archivo.xlsx`. Cárguelos los dos a la vez, con clave `FOLIO`,
actualizando `RESPONSABLE` y `ESTATUS`: salen 9 rellenos, 2 conflictos (las dos
áreas llenaron `EXP-0004` con valores distintos), una fila sin correspondencia y
una celda vacía que no borra nada.

Para **encontrar duplicados** se genera `padron_con_duplicados.xlsx` (21 filas,
con fechas de nacimiento). Con la columna `NOMBRE`, `FECHA_NACIMIENTO` como
exacta y umbral 90 salen 3 grupos, uno de ellos por revisar (una cadena: «Ana
Lucia Torres Mendoza» se parece a «Ana Lucia Torres Mendosa», y ésta a «Ana
Luisa Tores Mendosa», pero la primera y la última no tanto), y los dos «Juan
Carlos López Martínez» quedan separados porque nacieron en fechas distintas.
Sin la columna exacta, éstos forman un cuarto grupo. Una fila no tiene nombre.

Para **comparar dos versiones** se generan `version_original.xlsx` y
`version_devuelta.xlsx` (un seguimiento de 15 expedientes con cabecera de color
y lista desplegable en `ESTATUS`). Con la clave `FOLIO` salen 5 celdas
cambiadas (3 modificadas, 1 rellenada y 1 borrada), una fila añadida
(`EXP-016`), una quitada (`EXP-014`), el folio `EXP-011` repetido en la
devuelta y la columna nueva `OBSERVACIONES`. La fecha de `EXP-006`, escrita en
la devuelta como texto, no sale como cambio.

Para **unir varios archivos** se genera la carpeta `partes_union` con tres
partes del mismo seguimiento: `parte_1_juridico.xlsx` (con cabecera de color y
lista desplegable), `parte_2_archivo.csv` (con una columna más,
`OBSERVACIONES`) y `parte_3_archivo.xlsx` (con las columnas en otro orden y una
fecha escrita a mano). Salen 15 filas y 8 columnas con `ARCHIVO`; `FECHA_LIMITE`
se une como texto porque en el CSV es texto. Con el formato del primero, el
resultado conserva su cabecera y su lista de `ESTATUS`.

Para **limpiar columnas** se genera `padron_sucio.xlsx` (8 filas, con cabecera
de color y una lista desplegable de municipios): nombres con espacios dobles y
finales, un espacio duro, minúsculas y mayúsculas, acentos y Ñ, una celda con
fórmula y una columna de fechas. Con `NOMBRE` en Tipo Título y sin acentos
(conservando la Ñ) y `MUNICIPIO` con sólo los espacios, salen 10 celdas por
cambiar: las 8 de `NOMBRE` y 2 de `MUNICIPIO`. Una de las de `NOMBRE` es una
fórmula y no se toca (sale el aviso), así que se escriben 9. `FECHA_ALTA` no se
ofrece, porque es de fechas.

Puede volver a generarlos en cualquier momento:

```powershell
backend\.venv\Scripts\python.exe ejemplos\crear_ejemplos.py
```

### Producción (un solo puerto)

```powershell
cd CRUCE_FUZZY\backend
.venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000
```

La aplicación queda en `http://<servidor>:8000`. La documentación interactiva de
la API está en `/docs` (con el [control de usuarios](#servidor-con-usuarios)
activado se apaga: quien no ha entrado no debe poder leer el catálogo de rutas).
Para que cada persona entre con su usuario, véase
[Servidor con usuarios](#servidor-con-usuarios); para dejarla como servidor de la
oficina, con HTTPS, [Servidor en la Raspberry](#servidor-en-la-raspberry).

> **Un solo proceso.** No use `--workers N`. El estado de las sesiones y el
> progreso de las tareas viven en memoria, y el trabajo pesado ya reparte carga
> entre los núcleos de la máquina (divididos entre los trabajos pesados en marcha) desde rapidfuzz: varios procesos no acelerarían nada y
> romperían el seguimiento del progreso.

### Desarrollo (dos procesos)

```powershell
cd CRUCE_FUZZY\backend
.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8000
```

Y en otra terminal:

```powershell
cd CRUCE_FUZZY\frontend
npm run dev
```

La interfaz queda en `http://localhost:5173` y Vite redirige `/api` al 8000.

---

## Configuración

Todo se ajusta en [`backend/config.py`](backend/config.py) o con variables de
entorno con el prefijo `CRUCE_`. También se admite un archivo `.env` junto a
`config.py`.

| Variable | Por defecto | Para qué sirve |
|---|---|---|
| `CRUCE_DIRECTORIO_TEMPORAL` | *(temporal del sistema)*`/cruce_fuzzy` | Dónde se guardan los archivos de las sesiones |
| `CRUCE_MINUTOS_EXPIRACION_SESION` | `30` | Inactividad tras la que se borra una sesión |
| `CRUCE_MAX_SESIONES_SIMULTANEAS` | `20` | Sesiones abiertas a la vez, entre todos; acota el disco que puede ocupar el servicio |
| `CRUCE_MAX_SESIONES_POR_PERSONA` | `10` | Sesiones abiertas a la vez por una misma persona (cada pestaña abre una por tarea). Sólo con el [control de usuarios](#servidor-con-usuarios) activado: así nadie ocupa solo todas las del servidor. Por encima, la aplicación pide terminar alguna. Mínimo 1 |
| `CRUCE_MAX_APORTACIONES` | `50` | Archivos devueltos que se pueden cargar a la vez al consolidar, y archivos que se pueden unir |
| `CRUCE_INTERVALO_BARRIDO_SEGUNDOS` | `300` | Cada cuánto se buscan sesiones caducadas |
| `CRUCE_MINUTOS_CONSERVAR_GENERADO` | `10` | Minutos que se guarda en el servidor una descarga ya preparada que nadie pidió (se recargó la página o se dejó de esperar); después la borra el barrido. Mínimo 1 |
| `CRUCE_TAMANO_MAXIMO_MB` | `100` | Tamaño máximo de cada archivo subido. Con el [acceso desde fuera](#acceso-desde-fuera-cloudflare), el instalador lo baja a **`95`**: Cloudflare no deja pasar nada de más de 100 MB, y así el aviso es el de la aplicación, igual dentro y fuera. La interfaz lo recibe del servidor y rechaza un archivo mayor antes de enviarlo |
| `CRUCE_MAX_BYTES_DESCOMPRIMIDO` | `1073741824` | Tope del contenido de un `.xlsx` una vez expandido |
| `CRUCE_MAX_AREA_HOJA_EXCEL` | `50000000` | Celdas que puede ocupar una hoja de un `.xlsx` contando las vacías de en medio (de la primera a la última fila y columna con algo). Se mira antes de leerla: un libro pequeño con algo escrito en la última celda de Excel agotaría la memoria. Mínimo 1 |
| `CRUCE_MAX_COLUMNAS_ARCHIVO` | `16384` | Columnas que puede tener un archivo (las de Excel). En un CSV se cuentan en la primera fila antes de leerlo, y una primera fila de más de 256 KB también se rechaza: ningún archivo real tiene una cabecera así. Mínimo 1 |
| `CRUCE_MAX_FILAS_CABECERA` | `30` | Entre cuántas filas del principio se busca, y se puede elegir, la de los nombres de las columnas. Mínimo 1, máximo 1000 |
| `CRUCE_UMBRAL_POR_DEFECTO` | `85` | Umbral de similitud inicial de la interfaz |
| `CRUCE_ALGORITMO_POR_DEFECTO` | `token_sort_ratio` | Algoritmo inicial |
| `CRUCE_TAMANO_BLOQUE` | `2000` | Consultas por bloque de comparación |
| `CRUCE_UMBRAL_AVISO_LENTITUD` | `100000` | Únicos por lado a partir de los cuales se avisa de que el cruce tardará |
| `CRUCE_MAX_FILAS_EXCEL` | `1048575` | Límite de filas de un `.xlsx` (lo impone Excel) |
| `CRUCE_HILOS_PESADOS` | `2` | Hilos de la cola pesada: los trabajos que tardan segundos o minutos (cruzar, encontrar duplicados, las copias con formato…). Mínimo 1 |
| `CRUCE_HILOS_LIGEROS` | `1` | Hilos de la cola ligera: los trabajos de menos de unos 2 s, que así no esperan detrás de un cruce. Un hilo pesado libre también los toma; uno ligero nunca toma un pesado. Mínimo 1 |
| `CRUCE_LIGERO_MAX_COMPARACIONES` | `50000000` | Un cruce o una búsqueda de duplicados con menos comparaciones va a la cola ligera. Véase [Dos colas de tareas](#dos-colas-de-tareas) |
| `CRUCE_LIGERO_MAX_CELDAS_XLSX` | `500000` | Una descarga `.xlsx` con menos celdas (filas × columnas), a la cola ligera |
| `CRUCE_LIGERO_MAX_CELDAS_OPENPYXL` | `100000` | Una copia con formato (separar, la copia marcada, unir con formato, la copia de limpiar, poner reglas) con menos celdas, a la cola ligera. Con `0` en cualquiera de los tres, nada de esa clase es ligero |
| `CRUCE_CELDAS_EXCLUSIVA_OPENPYXL` | `1000000` | Las copias con formato de **más** celdas nunca se hacen dos a la vez: cada una ocupa varios GB de memoria. Mínimo 1 |
| `CRUCE_MAX_CELDAS_FORMATO` | `2000000` | Lo más grande que se copia conservando el formato (también al aplicar una consolidación sobre un `.xlsx`), contando todas las hojas del libro. Por encima, la aplicación lo dice antes de empezar y ofrece la salida sin formato |
| `CRUCE_BYTES_MINIMOS_POR_CELDA` | `16` | Con qué se estiman las celdas de las hojas de un `.xlsx` por lo que ocupan, para el tope de arriba. Menos es más estricto. Con 16, el tope real queda cerca de 1 millón de celdas. Mínimo 1. Véase [Dos colas de tareas](#dos-colas-de-tareas) |
| `CRUCE_ORIGENES_CORS` | `localhost:5173` | Orígenes permitidos (sólo hacen falta en desarrollo) |
| `CRUCE_HOSTS_PERMITIDOS` | vacío | Lista JSON de direcciones (sin puerto) con las que se atiende; otra recibe 400. Vacío = cualquiera. Los IPv6 van entre corchetes (`[::1]`); si todas las escritas quedan vacías, se rechaza todo. Con el acceso desde fuera, lleva también el nombre de fuera (`cruce.sudominio.com`) |
| `CRUCE_NIVEL_LOG` | `INFO` | Nivel de registro |
| `CRUCE_AUTENTICACION_ACTIVADA` | `False` | Pide usuario y contraseña. Véase [Servidor con usuarios](#servidor-con-usuarios) |
| `CRUCE_DIRECTORIO_DATOS` | `backend\datos` | Dónde vive la base de usuarios. Es permanente (no se barre) y **no entra en el empaquetado** |
| `CRUCE_COPIAS_BASE_USUARIOS` | `7` | Cuántas copias diarias de la base de usuarios se conservan (`python -m herramientas.respaldo`); las más antiguas se borran |
| `CRUCE_COPIAS_ANTES_DE_ACTUALIZAR` | `3` | Cuántas copias de antes de actualizar se conservan (`--antes-de-actualizar`, las de `actualizar.sh`); se cuentan aparte de las diarias |
| `CRUCE_COPIAS_ANTES_DE_VOLVER` | `3` | Cuántas copias de antes de volver se conservan (`--antes-de-volver`, las de `actualizar.sh --volver`); se cuentan aparte de las diarias y de las de antes de actualizar |
| `CRUCE_COOKIE_SEGURA` | `True` | La cookie de entrada sólo viaja por HTTPS. Véase [los límites](#lo-que-todavía-no-hace) |
| `CRUCE_MINUTOS_INACTIVIDAD_ENTRADA` | `30` | Minutos sin usar la aplicación tras los que hay que volver a entrar |
| `CRUCE_DIAS_NAVEGADOR_CONFIANZA` | `7` | Días que vale la entrada si se marca «Confiar en este navegador» al entrar, aunque no se use ni se cierre el navegador. Entre 1 y 30 |
| `CRUCE_SEGUNDOS_RENOVAR_ENTRADA` | `60` | La entrada se renueva en la base como mucho una vez en este tiempo |
| `CRUCE_INTENTOS_ANTES_DE_BLOQUEAR` | `5` | Intentos fallidos seguidos que bloquean una cuenta **desde el equipo** (la dirección IP) en el que se fallaron; desde otro equipo se sigue entrando. Véase [Qué pasa al usar la aplicación](#qué-pasa-al-usar-la-aplicación) |
| `CRUCE_INTENTOS_POR_EQUIPO` | `20` | Intentos fallidos desde un mismo equipo, con cualquier usuario, tras los que ese equipo queda bloqueado para todos los usuarios. Mínimo 1 |
| `CRUCE_MINUTOS_BLOQUEO` | `15` | Cuánto dura el bloqueo (el de una cuenta y el de un equipo) |
| `CRUCE_LONGITUD_MINIMA_CONTRASENA` | `10` | Longitud mínima de una contraseña (la máxima, `CRUCE_LONGITUD_MAXIMA_CONTRASENA`, es 128). La interfaz las recibe del servidor (con la respuesta de «quién soy») para anunciarlas y comprobarlas antes de enviar: basta con cambiarlas aquí, sin recompilar nada |
| `CRUCE_SCRYPT_N`, `CRUCE_SCRYPT_R`, `CRUCE_SCRYPT_P` | `65536`, `8`, `1` | Coste de guardar y comprobar contraseñas. Sólo se tocan si comprobar una tarda más de 0,25 s en el servidor |
| `CRUCE_SCRYPT_N_MAXIMO`, `CRUCE_SCRYPT_R_MAXIMO`, `CRUCE_SCRYPT_P_MAXIMO` | `1048576`, `32`, `16` | Lo más que se acepta de una contraseña ya guardada, por si la base se corrompe. Si se suben los tres de arriba por encima, hay que subir éstos también, o nadie podrá entrar |
| `CRUCE_DIAS_CONSERVAR_ACTIVIDAD` | `730` | Días que se conserva el registro de actividad (2 años; mínimo 1). Lo más antiguo se borra solo y queda apuntado que se borró |
| `CRUCE_MAX_FILAS_CSV_ACTIVIDAD` | `100000` | Lo más que se descarga del registro de actividad de una vez (en la pantalla y con `exportar`); por encima, hay que afinar los filtros |
| `CRUCE_AVISO_PARTE_LIBRE` | `0.10` | Avisa en [Estado del servidor](#estado-del-servidor) si queda libre menos de esta parte del disco o de la memoria (0.10 es el 10 %) |
| `CRUCE_AVISO_TEMPERATURA` | `80` | Avisa si el procesador llega a estos grados |
| `CRUCE_AVISO_HORAS_SIN_COPIA` | `36` | Avisa si la última copia diaria tiene más de estas horas |
| `CRUCE_AVISO_MINUTOS_EN_COLA` | `30` | Avisa si un trabajo lleva más de estos minutos esperando |
| `CRUCE_MAX_REGLAS_VALIDACION` | `200` | Reglas que se pueden poner en un archivo con [Poner reglas de captura](#poner-reglas-de-captura) |
| `CRUCE_MAX_CONDICIONES_REGLA` | `10` | Condiciones de una regla que depende de otras columnas |
| `CRUCE_MAX_VALORES_LISTA` | `500` | Opciones de una lista desplegable |

---

## Los algoritmos de similitud

Todos devuelven una puntuación de 0 a 100 y se aplican **después** de la
limpieza previa (minúsculas, acentos, puntuación y espacios).

| Algoritmo | Cómo compara | Cuándo conviene |
|---|---|---|
| `ratio` | Carácter a carácter, en orden. | Claves y códigos, donde el orden es significativo. `JUAN PEREZ` vs `PEREZ JUAN` puntúa bajo. |
| `partial_ratio` | Busca el mejor fragmento coincidente. | Cuando un texto está contenido en el otro: `PEREZ` dentro de `JUAN PEREZ LOPEZ` da 100. |
| **`token_sort_ratio`** | Ordena alfabéticamente las palabras y después compara. | **Opción recomendada para nombres de persona**: tolera apellidos intercambiados. |
| `token_set_ratio` | Compara el conjunto de palabras, ignorando repeticiones y sobrantes. | Muy tolerante. `JUAN PEREZ` y `JUAN PEREZ DE LA CRUZ GARCIA` dan 100: genera coincidencias de más. |
| `WRatio` | Combina varias estrategias y se queda con la mejor. | Cuando los textos tienen longitudes muy dispares y no se sabe qué esperar. |

### Cómo elegir el umbral

* **95-100**: prácticamente exige coincidencia exacta tras la limpieza.
* **85** (por defecto): tolera errores de captura y letras cambiadas sin
  emparejar personas distintas.
* **75-80**: útil si hay abreviaturas que no están en
  [la lista](#las-abreviaturas), pero conviene revisar el resultado a mano.
* **Menos de 70**: produce falsos positivos con frecuencia.

Baje el umbral, mire la vista previa filtrada por `CRUZADO` y compruebe las
puntuaciones más bajas antes de dar por bueno un valor.

---

## Cómo se comporta el cruce

* Para **cada fila del Archivo A** se busca en el B la coincidencia con mayor
  puntuación. Si alcanza el umbral, la fila queda `CRUZADO`; si no, `SIN_CRUCE`.
* El resultado tiene **siempre una fila por cada fila del Archivo A**, ni más ni
  menos.
* **Empates**: gana la fila de B con el índice más bajo. El resultado es
  reproducible: los mismos archivos y la misma configuración dan siempre lo
  mismo.
* **Valores repetidos en B**: se devuelve la primera aparición.
* **Valores vacíos**: una fila cuyo valor quede vacío tras la limpieza nunca
  cruza; se cuenta aparte en el resumen.
* **Asignación uno a uno** (opcional): las parejas se reparten por puntuación
  descendente y cada fila de B se usa una sola vez. Las filas de A que se quedan
  sin pareja libre pasan a `SIN_CRUCE` con puntuación 0, y el resumen indica
  cuántas fueron.

### Comparar varios datos (opcional)

En el paso «Columnas a comparar», además del dato principal:

* **Unir columnas**, cuando un dato viene en partes: `PATERNO`, `MATERNO` y `NOMBRES` en un archivo contra
  `NOMBRE COMPLETO` en el otro. Se comparan como un solo texto. Hasta cuatro columnas por dato y archivo.
* **Comparar también otros datos**, hasta tres: el domicilio, la escuela, el municipio. Sirven para saber
  cuál de dos personas con el mismo nombre es. A cada uno se le da una **importancia**, y la pantalla dice
  cuánto cuenta cada dato:

| | Principal | Alta | Media | Baja |
|---|---|---|---|---|
| Peso | 4 | 3 | 2 | 1 |

El parecido de la pareja es el promedio con esos pesos, sin decimales y sin redondear al alza. Por ejemplo,
nombre 100 y domicilio 40, de importancia media: `(4 × 100 + 2 × 40) / 6` = 80.

* **Un dato que falta no cuenta**, ni a favor ni en contra: si a una de las dos filas le falta el domicilio,
  la pareja se juzga con los demás. La fila queda marcada: en pantalla dice «DOMICILIO: faltó», el filtro
  «Faltó un dato» las reúne, y el archivo dice cuántos se compararon.
* **El principal es obligatorio.** Una fila sin él no cruza.
* En los otros datos, y en las columnas que se unen, `S/D`, `N/A` y los demás rellenos de
  [la columna exacta](#la-columna-exacta-opcional) son también «sin dato».
* Si dos filas de B empatan, gana la que tiene más datos comparados y, si siguen igual, la primera.
* Todos se comparan con el mismo algoritmo y la misma limpieza, y cada columna se usa una sola vez.
* Con otros datos el parecido baja: un domicilio escrito muy distinto resta aunque el nombre sea idéntico.
  Revise el umbral, o déle importancia baja.
* **Para fechas y claves use la columna exacta.** `05/03/1980` y `06/03/1980` se parecen un 90 %, y son dos
  fechas distintas. La pantalla lo avisa.

### La columna exacta (opcional)

En el paso «Columnas a comparar» se puede elegir, en cada archivo, otra columna que además tiene que
**coincidir exacta**: por ejemplo, la fecha de nacimiento. Así no se confunden dos personas que se
llaman igual. Se eligen las dos o ninguna, y pueden tener nombres distintos.

* Una fila sólo se compara con las del Archivo B que tienen **el mismo dato**. Si el nombre más
  parecido es de un homónimo con otra fecha, cruza con el siguiente que sí la tenga.
* Las reglas de arriba (umbral, empates, repetidos, uno a uno) valen dentro de cada dato.
* No importan las mayúsculas ni los espacios de los extremos. Los acentos y los ceros a la izquierda
  sí: `007` no es `7`.
* Las fechas se comparan como fechas, valor a valor: la de Excel, `05/03/1980` y `1980-03-05` son la
  misma. Se leen como día/mes. Con el año de dos cifras no se leen como fecha: `05/03/80` sólo es igual
  a `05/03/80`.
* **Una fila sin dato en esa columna no cruza**; el resumen dice cuántas hay en cada archivo. Es «sin
  dato» la celda vacía, la que sólo tiene rayas, puntos o interrogaciones (`-`, `?`), una fecha de ceros
  (`00/00/0000`) y estas formas: `S/D`, `N/D`, `N/A`, `S/N`, `Sin dato`, `Sin datos`, `Sin fecha`,
  `No aplica`, `No disponible` y `NULL`. `NA`, `SD` o `0` sí son un dato.
* **Una fecha con hora se lee como fecha** (`05/03/1980 00:00`, `05/03/1980 12:00:00 a. m.`,
  `1980-03-05T00:00:00`). A medianoche es la misma que la fecha sola; con otra hora, no.
* Si las dos columnas no tienen ningún valor en común, el cruce no se lanza y se avisa: casi siempre es
  que se eligió la columna equivocada.

Un dato mal capturado deja fuera un cruce bueno. La vista previa lo enseña (véase
[Revisar antes de descargar](#revisar-antes-de-descargar)).

### Las abreviaturas

En Cruzar y en Encontrar duplicados, «Tratar igual las abreviaturas» (en las opciones avanzadas, activado)
compara cada abreviatura conocida como su palabra completa: `FCO. HDEZ. GLEZ.` y `Francisco Hernández
González` pasan de 63 a 100. Sólo afecta a la comparación: los datos se muestran y se descargan como vienen.

* **La lista incluida** trae nombres y apellidos (`Ma.`, `Fco.`, `Gpe.`, `Hdez.`), domicilios (`Av.`, `Col.`,
  `Blvd.`) y escuelas y dependencias (`Sec.`, `Prim.`, `Gral.`). Se ve en «Ver la lista incluida». Cada una
  tiene un solo significado: `Sec.` es Secundaria y `Col.`, Colonia.
* **Las suyas** (hasta 200) mandan sobre la lista. El significado puede tener varias palabras: `SEP` →
  `Secretaría de Educación Pública`. Para que una de la lista no se use, escríbala igual en los dos lados:
  `sec` → `sec`. Se combinan: con `Profesor` → `Maestro`, `Prof.` también es Maestro.
* Revise en la lista las que en sus archivos puedan ser otra cosa: `Loc.` (Localidad o Local), `Tec.` (Técnica
  o Tecnológico), `Cto.` (Circuito o Cuarto).
* Sólo cambian **palabras enteras**. `No.` y `N°` cuentan como Número sólo delante de una cifra. Las iniciales
  sueltas (`J.`) y `C.` no cambian, porque no se sabe qué significan; tampoco una abreviatura con puntos en
  medio (`S.E.P.`).
* Más parejas llegan a 100, también las de **homónimos**: para separarlos están los
  [otros datos](#comparar-varios-datos-opcional) y la columna exacta.
* Las configuraciones guardan el interruptor y sus abreviaturas. Una guardada antes de que existieran las deja
  apagadas, para que dé lo mismo que entonces.

### Sobre la letra ñ

La opción «quitar acentos» convierte `ñ` en `n`, de modo que `MUÑOZ` y `MUNOZ`
cruzan. Es lo deseable en padrones, donde la ñ se pierde con frecuencia al
capturar. Si en sus datos la ñ es distintiva, desactive esa opción en el paso 3.

---

## Rendimiento

El tiempo de ejecución es un requisito de primer orden. La implementación:

1. **Deduplica antes de comparar.** Las filas se reducen a sus valores únicos ya
   normalizados. Como el coste es cuadrático, reducir a la mitad los valores
   distintos divide el trabajo por cuatro.
2. **Compara en matriz**, con `rapidfuzz.process.cdist` usando los núcleos de la máquina (repartidos entre los trabajos pesados en marcha)
   y enteros de un byte. No hay ningún bucle de comparación en Python.
3. **Trabaja por bloques** de 2 000 consultas, lo que acota la memoria y permite
   informar del progreso.

### Tiempos medidos

Con `tests/benchmark.py`, sobre nombres completos sintéticos de unas 35 letras,
`token_sort_ratio` y umbral 85, en Python 3.14.7:

| Filas por lado | Comparaciones | Tiempo del cruce |
|---|---|---|
| 1 000 | 1 millón | 0,02 s |
| 10 000 | 100 millones | 0,5 s |
| 50 000 | 2 500 millones | 13 s |
| 100 000 | 10 000 millones | 62 s |

Entre 160 y 195 millones de comparaciones por segundo, algo más lento por
comparación a medida que crece la matriz. Extrapolando desde el caso de 100 000,
doscientos mil únicos por lado rondarían los cuatro minutos.

### Cruzar con columna exacta

Sólo se comparan los nombres que comparten el dato, así que apenas tarda. Medido con
`tests\benchmark.py --exacta`, 100 000 filas por lado, en diciembre de 2026 (varias rondas, según lo
ocupada que estuviera la máquina):

| Columna exacta | Comparaciones | Tiempo del cruce |
|---|---|---|
| 5 000 fechas distintas | 2 millones | entre 0,9 y 1,9 s |
| Un folio distinto por fila | 80 000 | entre 1,1 y 2,5 s |

Con un dato poco variado (el sexo, el municipio) los grupos son grandes y se ahorra menos.

### Cruzar por varios datos

Con todo contra todo se compara el nombre, y los otros datos sólo en las parejas que con ellos podrían llegar
al umbral. No se pierde ninguna. Medido con `tests\benchmark.py --varios`, en diciembre de 2026:

| Caso | Sólo el nombre | Y dos datos de importancia media | Y dos de importancia alta |
|---|---|---|---|
| 20 000 filas por lado | 5,5 s | 8 s | 12,8 s |
| 20 000 filas por lado, umbral 70 | | 26 s | |
| 100 000 filas, columna exacta con 5 000 fechas | 0,9 s | 2,4 s | |
| 100 000 filas, columna exacta con 72 municipios | 3 s | 6 s | |

Cuanto más pesan los otros datos y más bajo es el umbral, más parejas hay que completar: en lo medido,
hasta unas cuatro veces lo que tarda sólo el nombre. No se ha medido en la Raspberry.

### Decidir a mano

Con `tests\benchmark.py --revision`, 100 000 filas por lado y columna exacta, por la API: el panel tarda
unos 0,7 s la primera vez y 0,3 s las siguientes (0,1 s buscando; 0,45 s con 5 000 decisiones tomadas).

### Encontrar duplicados

Comparar un archivo consigo mismo sólo calcula la mitad de la matriz: cada
pareja una vez y nunca un valor contra sí mismo. Medido con
`tests\benchmark.py --duplicados`, umbral 90, en Python 3.14.7:

| Valores distintos | Comparaciones | Sin columna exacta | Con columna exacta |
|---|---|---|---|
| 10 000 | 50 millones | 0,3 s | 0,06 s |
| 50 000 | 1 250 millones | 9 s | 0,3 s |
| 100 000 | 5 000 millones | 39 s | 0,4 s |

Entre 130 y 150 millones de comparaciones por segundo, el mismo ritmo que el
cruce. La columna exacta del ejemplo reparte las filas en 5 000 valores (como
una fecha de nacimiento), y entonces sólo se comparan las filas que comparten
valor: por eso apenas tarda.

Depurar no añade espera (`tests\benchmark.py --depurar`, 100 000 filas de 10 columnas y 12 500 grupos): la
vista previa, unos 0,1 s, también con 5 000 grupos decididos; el archivo `.csv`, 0,1 s, y el `.xlsx`, entre 1 y 2 s.

### Comparar dos versiones

Es un cruce exacto por clave y una comparación por columnas, sin parecido: con
`tests\benchmark.py --comparar` (10 columnas, un 5 % de celdas cambiadas),
10 000 filas tardan 0,05 s, 100 000 filas 0,14 s y 300 000 filas 0,33 s.

Lo que tarda es la **copia marcada**: openpyxl abre y guarda el libro entero.
Con 100 000 filas y 10 columnas, unos 17 s. Por eso se genera en segundo plano,
con su barra de progreso.

### Unir varios archivos

Apilar es inmediato: con `tests\benchmark.py --unir`, 10 archivos que suman
100 000 filas se unen en 0,07 s. Lo que tarda es la versión **con el formato del
primero**, porque openpyxl escribe celda a celda: 100 000 filas y 10 columnas,
unos 10 s. Por eso se genera en segundo plano, con su barra de progreso.

### Limpiar columnas

El motor trabaja sobre los datos ya leídos, con expresiones de polars y sin
recorrer filas: con `tests\benchmark.py --limpiar`, 100 000 filas con 5
columnas, todas las limpiezas y Tipo Título, tardan 0,25 s (medio millón de
celdas que cambian). Lo que tarda es la **copia del `.xlsx`**: openpyxl abre,
escribe celda a celda y guarda el libro entero. Esa parte no está en el
benchmark: medida en el navegador con 80 000 filas, unos 7-8 s (abrir, 0,8 s;
escribir, 3,3 s; guardar, 4,3 s). Por eso se genera en segundo
plano, con su barra de progreso y el tiempo restante de cada fase.

### Revisar un archivo

Cada columna se revisa sobre sus valores distintos. Con `tests\benchmark.py --revisar`
(100 000 filas, 10 columnas revisadas): 1,7 s, y 3,1 s si además se compara la CURP con el
nombre completo, el sexo, la fecha de nacimiento y el RFC. Con todo mal (300 000 filas y 25
columnas), 4 s y 1 GB de memoria. La lista en `.xlsx`, con 221 000
problemas, 1 s. Lo que tarda es la **copia marcada**, por openpyxl: 40 000 filas y 10 columnas,
13 s. Un libro que pase del [tope de celdas](#dos-colas-de-tareas) no se
puede marcar, y entonces se descarga la lista.

### El recorrido completo con 100 000 filas por lado

El cruce es lo único que tarda; todo lo demás es inmediato. Medido de extremo a
extremo por la API, con dos CSV de 6 MB:

| Fase | Tiempo |
|---|---|
| Subir, leer y convertir a Parquet cada archivo | 0,09 s |
| Perfilar una columna (100 000 valores distintos) | 0,02 s |
| **El cruce** | **62 s** |
| Vista previa de 20 filas | 0,01 s |
| Generar el `.xlsx` de 100 000 filas (6,4 MB) | 3,5 s |
| Generar el `.csv` de 100 000 filas (13,1 MB) | inmediato |

Dos cosas que conviene saber de ese minuto de espera:

* **La aplicación sigue respondiendo.** El cruce corre en un hilo aparte, así que
  la barra de progreso se actualiza cada segundo y el resto de la interfaz no se
  queda bloqueada.
* **La estimación previa acierta.** La aplicación anunció 67 s antes de empezar y
  tardó 62: un 8 % de diferencia. El tiempo restante que muestra la barra se
  ajusta según avanza.

Por encima de `CRUCE_UMBRAL_AVISO_LENTITUD` valores distintos por lado, la
interfaz avisa además antes de lanzar el cruce. Con el valor por defecto de
100 000 el aviso aparece justo cuando el cruce empieza a pasar del minuto.

### Las descargas más grandes, y aplicar

Preparar el archivo que se descarga es casi siempre cuestión de segundos, salvo
un `.xlsx` enorme. Con `tests\benchmark.py --descarga`, la descarga del cruce con
1 048 575 filas (el máximo de Excel), sobre datos de prueba que son todo texto:

| Formato | Columnas | Tiempo | Tamaño |
|---|---|---|---|
| `.xlsx` | 23 (10 de cada archivo y 3 del cruce) | 85,5 s | 129 MB |
| `.xlsx` | 13 (5 de cada archivo y 3 del cruce) | 47,4 s | 72 MB |
| `.csv` | 23 | 0,3 s | 566 MB |

Con el escritor de Rust, que se usa siempre que su módulo está instalado, el `.xlsx` de 23
columnas tarda 21,1-21,5 s (medido el 22-11-2026 en la PC; con xlsxwriter, el respaldo, midió
113 s esa misma sesión, con la PC cargada: la cifra de 85,5 s es de otro día). Las demás filas de
la tabla son de xlsxwriter y no se han repetido con Rust. En la Raspberry (22-11-2026, con
`comprobar.sh --pruebas`): **35,3 s** con Rust frente a 195,1 s con xlsxwriter, unas 5,5 veces
menos; con xlsxwriter pasaba del corte de 100 s de Cloudflare, con Rust queda lejos.

Desde fuera de la oficina, Cloudflare corta una petición que tarda más de
100 segundos en empezar a responder. Por eso las siete descargas que se preparan
(la del cruce, la de duplicados, la de unir, el informe de comparar, la de
consolidar, la copia con reglas de «Poner reglas de captura» y la de Revisar) se preparan en segundo plano: la barra dice «Preparando el archivo…»
y la descarga empieza sola al terminar.

**Aplicar** los cambios de una consolidación sigue siendo de una vez: con
`tests\benchmark.py --aplicar`, un archivo base de 100 000 filas y 10 columnas con
el 5 % de las celdas cambiadas tarda 18-19 s (casi todo, abrir y guardar el libro).
En la realidad algo más, porque la medición no incluye la copia para deshacer. Con
un base de varios cientos de miles de filas, desde fuera podría pasar de los
100 segundos (véase [Lo que puede pasar](#lo-que-puede-pasar)).

### Dos colas de tareas

Lo que se hace en segundo plano (cruzar, encontrar duplicados, comparar, unir,
limpiar, separar, las copias con formato y las descargas que se preparan) pasa por
**dos colas**:

* La **pesada**, con dos hilos (`CRUCE_HILOS_PESADOS`), para lo que tarda segundos
  o minutos. Si dos personas lanzan un cruce a la vez, las dos barras avanzan desde
  el principio.
* La **ligera**, con un hilo (`CRUCE_HILOS_LIGEROS`), para lo que tarda menos de
  unos 2 segundos. Así una descarga `.csv` no espera detrás de un cruce largo. Si la
  pesada no tiene nada que hacer, sus hilos también toman trabajo ligero; el hilo
  ligero nunca toma uno pesado.

Dentro de cada cola, el turno es de la persona con menos trabajos en marcha en ella
y, a igualdad, de la que lleva más tiempo esperando: quien lanza cinco cruces no
deja a los demás detrás de todos. Con el [control de usuarios](#servidor-con-usuarios)
apagado, cada pestaña cuenta como una persona.

Qué es ligero lo decide la aplicación al lanzar, con lo que ya sabe del archivo:

| Trabajo | Va a la cola ligera si |
|---|---|
| Cruzar, encontrar duplicados | hace menos de 50 millones de comparaciones (`CRUCE_LIGERO_MAX_COMPARACIONES`) |
| Comparar, revisar, unir (sólo los datos), limpiar un `.csv` y cualquier descarga `.csv` | siempre |
| Una descarga `.xlsx` | tiene menos de 500 000 celdas (`CRUCE_LIGERO_MAX_CELDAS_XLSX`) |
| La descarga del archivo base de Consolidar | es la «con su formato» (la de sólo datos va por sus celdas, como una descarga `.xlsx`) |
| Una copia con formato: separar, las copias marcadas de Comparar y de Revisar, unir con formato, la copia de limpiar y poner reglas | tiene menos de 100 000 celdas (`CRUCE_LIGERO_MAX_CELDAS_OPENPYXL`) |

Lo que no se puede estimar va a la pesada. Un trabajo ligero que tarda más de 5 s
queda anotado en el registro del servidor («trabajo ligero lento», sólo con
cifras): es la pista para cambiar un umbral. Además:

* **Los núcleos se reparten.** Cada cruce y cada búsqueda de duplicados usan, bloque
  a bloque, los núcleos divididos entre los trabajos pesados en marcha. Medido: con
  dos cruces en marcha, un `.csv` tarda el doble que solo, y no casi cuatro veces.
* **Las copias grandes, de una en una.** Las copias con formato de más de 1 000 000
  de celdas (`CRUCE_CELDAS_EXCLUSIVA_OPENPYXL`) nunca se hacen dos a la vez:
  openpyxl guarda cada celda en memoria, y la copia de limpiar de un libro de 2
  millones de celdas ocupa casi 3 GB.
  La segunda espera, y mientras tanto ese hilo hace otro trabajo.
* **Un tope para cada copia.** Ninguna copia con formato pasa de 2 000 000 de
  celdas (`CRUCE_MAX_CELDAS_FORMATO`), tampoco «Aplicar» de Consolidar. Por encima
  se dice antes de empezar y se ofrece la salida sin formato: en Limpiar, el botón
  «Descargar sólo los datos»; en Unir, la descarga sólo con los datos; en Comparar,
  el informe de cambios; en Separar y en Poner reglas, dividir el archivo antes; en
  Aplicar, guardar el base como `.csv` o dividirlo.
* **El tope cuenta el libro entero.** Para copiar un `.xlsx` hay que abrir todas
  sus hojas, no sólo la que se eligió, así que cuentan también las demás. Como no
  se puede saber cuántas celdas tienen sin abrirlas, se estiman por lo que ocupan
  (16 bytes por celda, `CRUCE_BYTES_MINIMOS_POR_CELDA`, por debajo de todo lo
  medido), y manda la mayor de las dos cifras, la de la hoja o la del libro. En la
  práctica, el tope real de un libro de Excel queda **cerca de 1 millón de
  celdas** (unas 50 000 filas × 20 columnas) y de unas 500 000 si sus textos van
  dentro de la hoja. Por encima, «sólo los datos» o dividir el archivo; si son
  otras hojas las que pesan, el aviso pide quitarlas del libro y volver a subirlo.

Medido en la PC con `tests\benchmark.py --concurrencia` (Python 3.14.7, 32
núcleos, noviembre de 2026; las cifras de dos copias «a la vez» salen de ejecutar
`--concurrencia --sin-exclusiva`):

| Medida | Cifra |
|---|---|
| Dos cruces de 50 000 valores distintos por lado, uno detrás de otro / a la vez | 30,9 s / 30,8 s |
| Un `.csv` de 100 000 filas, solo / con los dos cruces en marcha | 0,06 s / 0,12 s; empieza a los 0,1 ms |
| Dos copias de limpiar de 2 millones de celdas: memoria del proceso | 2 903 MB, lo mismo que una (van una detrás de otra; a la vez serían 3 955 MB) y 71 s. Desde el 7-11-2026, 1 358 MB (una sola, 1 282 MB; medido en otra PC, de 16 núcleos): ya no se carga el XML de la hoja entera |
| Dos copias de unir con formato de 2 millones de celdas: memoria del proceso | 1 023 MB (a la vez, 1 717 MB) y 32 s |

En la Raspberry, sin medir: lo mide `comprobar.sh --pruebas` (véase
[Rendimiento en la Raspberry Pi 5](#rendimiento-en-la-raspberry-pi-5)).

### Memoria

La comparación se hace por bloques, así que lo que ocupa la matriz no depende del
tamaño total de los archivos sino del bloque: `CRUCE_TAMANO_BLOQUE × valores
distintos del Archivo B` bytes. Con los valores por defecto y 100 000 únicos en
B son 200 MB por bloque, que se reutilizan bloque a bloque en vez de acumularse.

**Medido**: el proceso completo llegó a **550 MB** haciendo el cruce de 100 000
contra 100 000, datos incluidos. Para dimensionar el servidor cuente ese orden de
magnitud, no el tamaño de los archivos.

Con 500 000 valores distintos en el Archivo B la matriz de un bloque pasaría a
1 GB y conviene bajar `CRUCE_TAMANO_BLOQUE`. Tiene un coste: con bloques de 500
en lugar de 2 000, el mismo cruce de 100 000 pasó de 63 a 76 segundos, un 21 %
más lento.

Lo que más memoria pide no es el cruce sino las **copias con formato**: openpyxl
guarda cada celda, y la copia de limpiar de un libro de 2 millones de celdas llevó
el proceso a 2,9 GB. Por eso tienen un tope y las grandes van de una en una (véase
[Dos colas de tareas](#dos-colas-de-tareas)).

### Por qué no hay preselección aproximada

Se implementó y se midió una preselección de candidatos por n-gramas de
caracteres (TF-IDF más vecinos más cercanos), que en teoría debía acelerar los
volúmenes grandes. **Resultó el doble de lenta** que la comparación completa:

| | 10 000 | 50 000 |
|---|---|---|
| Comparación completa | 0,6 s | 16,6 s |
| Con preselección | 3,0 s | 34,7 s |
| Coincidencia con el resultado exacto | 99,90 % | 99,39 % |

La causa es estructural: la búsqueda de vecinos más cercanos con vectores
dispersos también es cuadrática, con una constante peor que la de rapidfuzz. Se
midió además un bloqueo por primera letra, que sí reduce las comparaciones al
11 % pero **pierde el 10 % de los cruces reales** sin avisar.

Se eliminó por completo, junto con las dependencias `scikit-learn` y `scipy`.
**El resultado del cruce es siempre exacto**: nunca se descarta un candidato sin
compararlo.

---

## El archivo resultado

Contiene las columnas elegidas del Archivo A, las elegidas del B y **siempre
estas tres al final**:

| Columna | Contenido |
|---|---|
| `PUNTUACION` | Similitud de 0 a 100 |
| `ESTADO` | `CRUZADO` o `SIN_CRUCE` |
| `VALOR_COMPARADO_B` | El valor del Archivo B con el que se cruzó, o vacío |

Si se [compararon varios datos](#comparar-varios-datos-opcional) lleva además una columna `PARECIDO_…` por
cada uno, con el nombre de su columna del Archivo A (vacía, si faltaba), y `DATOS_COMPARADOS` («2 de 3»).

Si se [decidió alguna pareja a mano](#decidir-las-parejas-a-mano) lleva una más, `REVISION`.

Las columnas que existen con el mismo nombre en los dos archivos se distinguen
con los prefijos `A_` y `B_`. Sólo se prefijan las que colisionan.

Formatos disponibles: `.xlsx` (por defecto) y `.csv` (UTF-8 con BOM, para que
Excel respete los acentos al abrirlo). Puede descargarse además un archivo
únicamente con las filas sin cruce.

### Revisar antes de descargar

La vista previa del resultado va antes de elegir columnas, para ver primero si
el cruce salió bien:

* **Dudosas:** las cruzadas por menos de 10 puntos sobre el umbral, de la menos
  parecida a la más. Son las primeras que conviene mirar.
* **Sin cruce:** cada fila muestra lo más parecido que había en el Archivo B y su
  puntuación. Si muchas se quedan cerca del umbral, conviene bajarlo; hay un
  atajo para volver a ajustarlo.
* **Con [columna exacta](#la-columna-exacta-opcional)**, cada fila sin cruce dice si fue por ella: no
  tiene dato, no lo tiene la de B, o los dos son distintos (y cuáles son). Sólo se ve en pantalla: el
  archivo descargado no lo lleva.
* **Con [varios datos](#comparar-varios-datos-opcional)**, cada pareja enseña el parecido de cada uno, y
  «Faltó un dato» reúne las cruzadas a las que no se les pudo comparar alguno.
* **Repetido:** se marca la fila cuando otra fila de A se cruzó con la misma de B.

Se ven 20 filas; «Ver más» añade otras, hasta 5 000.

El mejor candidato sólo se calcula para las filas que se ven en la página: la
comparación principal descarta todo lo que no llega al umbral (es parte de su
rapidez) y no se toca. Un cruce en marcha se puede cancelar; se detiene al
terminar el bloque que esté comparando.

### Decidir las parejas a mano

Cada fila de la vista previa lleva **Revisar**. Enseña la fila de A, su pareja, las cinco filas de B más
parecidas y un buscador por palabras (con varios datos, busca en todos). Al decidir se pasa a la siguiente sin revisar.

| Decisión | Qué hace | `REVISION` en el archivo |
|---|---|---|
| Es correcta (o «Es correcto que no tenga pareja») | Deja lo que hizo el programa | `CONFIRMADA` |
| Usar ésta | Cambia la pareja y pone su parecido real, aunque no llegue al umbral | `CAMBIADA A MANO` |
| Dejar sin pareja | La fila pasa a `SIN_CRUCE` | `QUITADA A MANO` |

* «Deshacer» devuelve la fila a como la dejó el programa.
* Los homónimos de B salen por separado, y «Ver más» los enseña todos (hasta 1 000). Con columna exacta, primero el del mismo dato; se puede elegir
  uno con otro dato, y el panel lo advierte.
* En uno a uno, una fila de B que ya tiene pareja no se puede usar hasta quitársela a la otra; «Revisar esa fila» lleva a ella y después se vuelve. Quitar una
  pareja no reasigna ninguna otra fila.
* Las dudosas ya decididas siguen en «Dudosas», marcadas, para que la lista no se mueva. Descargar nunca
  se bloquea, aunque falten.
* Las decisiones viven en la pestaña del navegador: sobreviven a recargar la página, no a cerrarla. Volver
  a cruzar, o cambiar un archivo, una columna o la configuración, las descarta; antes se pregunta. Como
  máximo son 5 000 por cruce, y no van en las configuraciones guardadas.
* Si un archivo cambió después de cruzar, no se aplican: se pide volver a cruzar.
* El registro de actividad apunta cuántas hubo en cada descarga, nunca cuáles.

---

## La fila de los nombres de las columnas

Un archivo puede traer un título, un logotipo o filas vacías **encima de los nombres de las columnas**. En
los nueve trabajos, la aplicación busca en qué fila están, la usa y lo avisa: «Los nombres de las columnas
se tomaron de la fila 4. Si no es ésa, cámbiela.» Con «Cambiar la fila» se ven las primeras filas del
archivo, numeradas como en Excel, y se elige otra entre las 30 primeras. En Consolidar, también en cada
archivo devuelto.

* **Cuándo se aparta de la primera fila con algo escrito:** si ésta tiene como mucho la mitad de las celdas
  que la tabla, y la primera fila casi completa que hay debajo son textos distintos, sin números ni fechas.
  Ante la duda no se aparta; tampoco con nombres repartidos en dos filas. En un Excel de sólo dos columnas no lo propone: hay que elegirla.
* **Los números de fila** que se muestran y se descargan son los que se ven en Excel.
* **En las copias con formato**, lo de encima se queda igual y los datos, en sus mismas filas. Al separar, cada
  archivo lleva también lo de encima. En las descargas de sólo los datos no va: los nombres quedan en la
  fila 1.
* Una **fórmula** de encima se copia tal cual: al separar, un total suma lo que haya en el archivo nuevo.
* La fila **no se guarda** en las configuraciones: se busca en cada archivo.

### Las imágenes del libro

Las copias con formato conservan las imágenes PNG, JPG y GIF, sin transformarlas, y las gráficas. Al separar
sólo van las imágenes que están encima de los datos, y ninguna gráfica. Se pierden las formas, los cuadros
de texto, las imágenes de otros formatos y las agrupadas; cuando pasa, la pantalla lo dice al descargar: «Este libro tiene
dibujos que la copia no conserva». El enlace que tuviera una imagen también se quita.

---

## Consolidar un archivo base

Es el segundo modo de la aplicación. Resuelve el caso de repartir un formato de
Excel para que varias personas lo llenen y tener que **integrar después** lo
que devuelven.

### El recorrido

1. **Archivo base.** Se carga una vez y se queda en la sesión. Puede actualizarse
   con tantos archivos devueltos como haga falta sin volver a subirlo, y se lleva
   registro de cada actualización.
2. **Archivos devueltos.** Uno o **varios a la vez**.
3. **Columnas.** Se indica qué columna empareja las filas y qué columnas se
   actualizan (`id_puesta ← ID PUESTA`, tantas como haga falta).
4. **Revisar y aplicar.** Se muestra cada cambio propuesto, fila a fila, con una
   casilla para dejar fuera los que no convenzan. Después se descarga la base
   actualizada.

Al terminar una tanda se puede seguir con la siguiente sobre la misma base: el
archivo se descarga cuando se quiera, no sólo al final.

### La columna clave

El emparejamiento es **exacto**, nunca aproximado: aquí se escribe sobre el
archivo base y una coincidencia equivocada corrompe un registro. Como la clave
salió del propio archivo base, debería coincidir exacta.

Se pueden tolerar las diferencias que introduce el trasiego de archivos:

| Opción | Arregla |
|---|---|
| Recortar espacios | `"00123 "` frente a `"00123"` |
| Ignorar mayúsculas | `"abc-1"` frente a `"ABC-1"` |
| Ignorar acentos | Claves que llevan nombres dentro |
| **Ignorar ceros a la izquierda** | `"007"` que Excel convirtió en `7` al abrir y guardar |

La interfaz **propone la columna clave** (la que tiene un valor distinto en cada
fila, dando más peso a nombres como `id_key` o `folio`) y avisa siempre de su
calidad: si identifica cada fila, si se repite en algunas, o si no sirve. Una
columna como `ENTIDAD`, con el mismo valor en todas las filas, no sirve como
clave y se advierte de ello.

### Qué se considera un cambio

| Tipo | Qué es | Marcado por defecto |
|---|---|---|
| `RELLENO` | La base estaba vacía y el archivo devuelto trae dato | Sí *(el caso normal)* |
| `MODIFICACION` | Los dos tienen dato y son distintos | Sí |
| `BORRADO` | La base tenía dato y lo devuelto viene vacío | **No**, y hay que activarlo aparte |
| `CONFLICTO` | Dos archivos proponen valores distintos para la misma celda | **No**, hasta elegir cuál se aplica |

**Una celda vacía nunca borra lo que ya había**, salvo que se active
expresamente: que alguien no llenara su celda no puede destruir un dato.

Las fechas se comparan como fechas: si la base tiene `2026-09-01` y alguien
devuelve `01/09/2026` escrito a mano, no aparece como un cambio que no existe.

### Varios archivos a la vez

Es el caso habitual del reparto: cada persona llena filas distintas, así que
los conflictos son raros. Cuando los hay:

* Si dos archivos proponen **el mismo valor**, es un solo cambio.
* Si proponen **valores distintos**, se marca como `CONFLICTO`, se muestran las
  alternativas con el archivo del que viene cada una, y **no se aplica ninguna**
  mientras nadie elija.

Cada cambio indica de qué archivo procede, lo que sirve además para auditar quién
llenó qué.

### Lo que no se hace solo

* **Filas que no están en la base.** Si un archivo devuelto trae claves que no
  existen en el base, se cuentan y se avisan, pero **no se agregan**: dar de alta
  filas es otra operación con sus propios riesgos.
* **Claves repetidas.** Si la clave se repite (en la base o en lo devuelto), esas
  filas se dejan fuera y se informa. No se adivina a cuál corresponde el dato.
* **Claves vacías.** Se cuentan y se avisan; no se pueden emparejar.

### Antes y después de aplicar

Dar clic en «Aplicar» abre primero un resumen: cuántas celdas se escribirán, qué
conflictos quedarán sin aplicar y un recordatorio de que **se modifica la copia
de trabajo de la sesión, no el archivo que el usuario tiene en su equipo**.

Justo después se puede **deshacer**: la copia vuelve a la versión anterior y
vuelven también los archivos devueltos de esa ronda, así que basta con corregir
la selección (o decidir el conflicto que quedó pendiente) y aplicar otra vez,
sin subir nada. Hay un solo nivel: se deshace la última actualización. Cargar
otro archivo base descarta esa copia.

Con un base `.xlsx`, aplicar abre el libro entero para escribir en él, así que
tiene el mismo tope que las copias con formato (2 millones de celdas contando
todas las hojas; en la práctica, cerca de 1 millón de celdas reales; véase
[Dos colas de tareas](#dos-colas-de-tareas)). Por encima se avisa antes de
escribir nada y no queda apuntado ningún cambio: hay que guardar el base como
`.csv` y subirlo de nuevo, o dividirlo.

### El formato del archivo

Al descargar hay dos opciones:

* **Conservando el formato** (recomendada): se abre el libro original y se
  escriben **sólo las celdas que cambian**. Verificado sobre un archivo real de
  trabajo: de 396 celdas, las 394 no tocadas quedaron idénticas, y se conservaron
  color y negrita de cabecera, anchos de columna, formato de fecha, autofiltro,
  formato condicional y la configuración de impresión. Lo único que se pierde es
  `printerSettings.bin`, un bloque binario con la impresora física; nada visible.
  Requiere que el archivo base sea **.xlsx**.
* **Sólo los datos**: regenera el archivo limpio, sin estilos. Sirve para
  cualquier formato de entrada.

El archivo se descarga como `<nombre original>_actualizado_v<versión>.xlsx`.

### Separar en varios archivos

Una vez aplicados los cambios, se puede repartir el archivo base en varios: se
elige una columna (por ejemplo, `ÁREA`) y se genera un `.xlsx` por cada valor
distinto que tenga, dentro de un `.zip`, conservando el formato del libro
igual que al descargar la base actualizada. Las filas sin valor en esa
columna van juntas en un archivo `(vacío)`.

Las **notas** de las celdas también se conservan: las de la cabecera van a
todos los archivos, y las de una fila, con esa fila. Los comentarios con
respuestas de Excel 365 se conservan como comentarios, con su hilo (también al
consolidar, limpiar, unir con formato y en la copia marcada de Comparar).

Se pueden elegir **dos columnas**: la primera se convierte en una carpeta
dentro del `.zip` por cada valor distinto, y la segunda en un archivo dentro
de cada carpeta. Por ejemplo, `ÁREA` y `ESTATUS` reparten el archivo en una
carpeta por área, cada una con un `.xlsx` por estatus.

También se puede separar un archivo **sin consolidar nada**: la tercera opción
de la pantalla de inicio, «Separar un archivo», pide el libro (sólo `.xlsx`,
porque es lo que permite conservar el formato), deja elegir la hoja si tiene
varias, y ofrece exactamente estas mismas opciones. Por dentro usa las mismas
rutas de la API: el archivo se sube como archivo base de la sesión.

Es una operación de **sólo lectura**: nunca escribe sobre el base, así que no
hace falta revisarla antes como con los cambios propuestos. No sirve para
columnas casi únicas por fila (un folio, una clave): si una columna tiene más
de 200 valores distintos, o sólo uno, o la combinación de las dos supera ese
tope, se avisa en vez de generar cientos de archivos de una fila.

Con archivos grandes puede tardar varios segundos: se ejecuta en segundo
plano y la interfaz muestra una barra de progreso, igual que en el cruce.

### Supuestos que conviene conocer

Funciona con **cualquier archivo**: no hay ningún nombre de columna fijado en el
código. Pero sí hay tres supuestos generales:

| Supuesto | Qué pasa si no se cumple |
|---|---|
| Los **nombres de las columnas ocupan una sola fila**, entre las 30 primeras | Un título encima no estorba (véase [La fila de los nombres de las columnas](#la-fila-de-los-nombres-de-las-columnas)); unos nombres repartidos en dos filas no se juntan |
| El archivo base es **.xlsx** para conservar el formato | Con .xls o .csv funciona igual, pero se descarga sin estilos |
| Se trabaja **una hoja cada vez**, la que se elija | — |

Antes de escribir sobre el libro se comprueba, columna por columna, que las
cabeceras siguen coincidiendo con las que se leyeron. Si no coinciden **no se
escribe nada** y se avisa, porque escribir por posición pondría los datos en la
columna equivocada.

---

## Encontrar duplicados

Para padrones y listados donde la misma persona aparece más de una vez,
capturada en momentos distintos y con el nombre escrito de otra forma
(«José Pérez López», «JOSE PEREZ LOPEZ», «Jose Peres Lopez»).

### El recorrido

1. **Archivo**: se sube un Excel o un CSV y se elige la hoja.
2. **Columnas**: la **columna a comparar** por parecido (normalmente el
   nombre) y, si se quiere, otra que además tiene que **coincidir exacta**,
   por ejemplo la fecha de nacimiento. Con ella no se juntan dos personas
   distintas que se llaman igual.
3. **Similitud**: el umbral, **90** por defecto (más alto que en el cruce:
   aquí un falso duplicado junta a dos personas del mismo archivo) y nunca
   por debajo de **50**: más abajo casi todo se parece a todo, los grupos no
   sirven y un archivo grande agotaría la memoria. Las opciones avanzadas son
   las mismas que en el cruce.
4. **Resultado**: cuántos grupos hay y cuáles conviene revisar, una vista
   previa grupo a grupo y la descarga.

### Cómo se forman los grupos

* Las filas con **el mismo valor tras la limpieza** son duplicados sin
  necesidad de compararse (parecido 100).
* Con columna exacta, sólo se comparan filas con el **mismo valor** en ella, sin
  distinguir mayúsculas ni espacios de los extremos. Las fechas se comparan
  como fechas.
* Las parejas **se encadenan**: si A se parece a B y B a C, las tres van en un
  grupo. Si A y C no llegan al umbral entre sí, el grupo se marca
  **«revisar»**: puede estar juntando a personas distintas. Es preferible un
  grupo de más señalado que perder un duplicado.
* Un grupo de **más de 50 filas** también se marca «revisar»: casi siempre es
  un umbral demasiado bajo o un valor genérico.
* Las filas **sin dato** en la columna a comparar (o en la exacta) no se
  comparan: se cuentan aparte. En la exacta también es «sin dato» lo que se
  escribe para decirlo (`S/D`, `N/A`, `-`, `00/00/0000`…), y las fechas escritas
  en formatos distintos son la misma, como en
  [Cruzar](#la-columna-exacta-opcional).
* Los grupos se numeran por su **primera fila** en el archivo: los mismos datos
  dan siempre los mismos números.

### El archivo resultado

Lleva primero cuatro columnas y después las del archivo, tal cual:

| Columna | Contenido |
|---|---|
| `GRUPO` | El número del grupo (vacío en las filas sin duplicados) |
| `PARECIDO` | Lo que más se parece esa fila a otra de su grupo, de 0 a 100 |
| `REVISAR` | «sí» si el grupo está marcado |
| `FILA_ORIGINAL` | El número de fila en el archivo subido, para encontrarla |

Si el archivo ya tenía una columna con uno de esos nombres, la añadida lleva
`_DUP` al final. Las filas van ordenadas por grupo y, en Excel, con un grupo sí
y otro no sombreado en gris. Se puede descargar **sólo las filas con
duplicados** o **todas** (las que no tienen duplicados, al final).

El archivo subido **no se modifica**, y el resultado lleva sólo los datos, no el
formato del original.

### Depurar el archivo

Para bajar el archivo ya sin las repetidas. Primero, qué fila se conserva en cada grupo:

| Regla | Conserva |
|---|---|
| La más completa (viene puesta) | La que tiene menos celdas vacías; `S/D`, `N/A` y parecidos cuentan como vacías |
| La primera, la última | La de más arriba o la de más abajo |
| La más reciente | La de fecha mayor en la columna que se elija, leída como día/mes |

* En un empate gana la más completa y, si siguen iguales, la primera.
* Una fila sin fecha legible pierde; con el año de dos cifras no se lee. Si en un grupo no la tiene ninguna,
  decide la más completa, y la pantalla dice en cuántos grupos pasó.
* **A un grupo «revisar» no se le quita nada** hasta que alguien decida. Descargar no se bloquea.

**Ver grupo**, en cada grupo, enseña sus filas con lo distinto resaltado. Se conserva una, varias (si juntó a
dos personas) o todas, con «No son duplicados». «Deshacer» lo devuelve a la regla. Cambiar la regla no mueve
un grupo ya decidido.

Se descarga:

* **Archivo depurado** (`…_depurado`): las columnas del archivo y su orden, sin las filas quitadas. En Excel, la
  hoja «Quitadas» lleva cada una con `FILA_ORIGINAL`, `GRUPO`, `SE_CONSERVO` (qué filas quedaron en su lugar)
  y `DECISION` (`REGLA` o `A MANO`).
* **Las filas quitadas** (`…_quitadas.csv`), aparte, porque un CSV no tiene hojas.

Los datos de una fila quitada **no se copian** a la que se conserva: si traía un teléfono que a la otra le
falta, está en «Quitadas».

Las decisiones viven en la pestaña del navegador, como [en Cruzar](#decidir-las-parejas-a-mano): sobreviven a
recargar, no a cerrarla; son 5 000 como máximo, y buscar de nuevo o cambiar algo las descarta, preguntando
antes. La regla sí va en las configuraciones guardadas. Si el archivo cambió después de buscar, no se depura.
El registro de actividad apunta cuántas filas se quitaron, nunca cuáles.

---

## Comparar dos versiones

Para saber qué tocó un área en un archivo que se le repartió, antes de
aceptarlo: qué filas añadió o quitó y qué celdas cambió. **Sólo lee**: ninguno
de los dos archivos se modifica. Para aplicar los cambios a la base está
«Consolidar».

### El recorrido

1. **Archivos**: la **versión original** (la que se repartió, o la del mes
   anterior) y la **nueva** (la devuelta), Excel o CSV.
2. **Clave y columnas**: la columna que identifica cada fila en cada versión
   (se propone una; puede llamarse distinto en cada una), las opciones de la
   clave (las de Consolidar) y qué columnas comunes se comparan. Por defecto,
   todas; se desmarcan las que no interesan, como una «fecha de captura» que
   cambia siempre. Después, **Comparar**.
3. **Diferencias**: el veredicto («El archivo nuevo cambió 37 celdas en 12
   filas, añadió 3 filas y quitó 1»), las cifras, qué columnas cambiaron (al
   dar clic en una se ven sólo sus cambios), una vista previa de los cambios, las
   añadidas y las quitadas, y las descargas.

### Qué cuenta como cambio

* Las filas se emparejan por la clave, con las mismas tolerancias que en
  Consolidar. Una clave **vacía o repetida** (en cualquiera de las dos
  versiones) deja sus filas fuera: no se sabe con cuál emparejarlas. Se
  informa como incidencia.
* Se comparan las columnas **comunes**: las que se llaman igual en las dos,
  sin contar mayúsculas, acentos, espacios ni `_`. Las que sólo están en una
  se informan y no se comparan.
* Cada celda distinta es un cambio: **rellenada** (estaba vacía),
  **borrada** (ahora está vacía) o **modificada**. A diferencia de Consolidar,
  una celda vaciada sí cuenta.
* No cuentan como cambio los espacios en los extremos, un número que Excel
  guarda como `5.0` frente a `5`, ni una fecha escrita de otra forma
  (`06/10/2026` frente a la misma guardada como fecha).

### Lo que se descarga

* **El informe de diferencias** (`…_comparacion.xlsx`): las hojas *Resumen*,
  *Cambios* (una fila por celda, con el valor de antes y el de después y el
  número de fila en cada versión), *Añadidas*, *Quitadas* e *Incidencias*. Las
  que no tienen nada no se crean.
* **La versión nueva marcada** (`…_marcado.xlsx`): una copia del archivo
  nuevo que conserva su formato y sus listas desplegables, con las celdas
  cambiadas en amarillo (y un comentario con el valor anterior) y las filas
  añadidas en verde. Una hoja *Leyenda* explica los colores y cuántas filas se
  quitaron. Sólo si la versión nueva es un `.xlsx`, y sólo si sus cabeceras
  siguen siendo las que se leyeron. Con más de 5 000 celdas cambiadas no lleva
  comentarios, para que se abra con agilidad.

## Unir varios archivos

Lo contrario de «Separar»: un listado que se repartió por áreas vuelve en
varias partes y hay que juntarlas en una sola, sin copiar y pegar. **Sólo
lee**: los archivos subidos no se modifican.

### El recorrido

1. **Archivos**: de 2 a 50, Excel o CSV, en el orden en que deben ir (se
   cambia con las flechas). El primero manda en el orden de las columnas y, si
   se conserva el formato, en el aspecto del resultado.
2. **Columnas**: el plan, antes de unir: cada columna del resultado, si está
   en todos los archivos o en cuáles falta, y si se unirá como texto. Una
   casilla para agregar la columna `ARCHIVO` con el nombre de cada uno. Después,
   **Unir los archivos**.
3. **Resultado**: cuántas filas aportó cada archivo, una vista previa y la
   descarga.

### Cómo se juntan las columnas

* Por **nombre**, sin contar mayúsculas, acentos, espacios ni `_`: «Fecha
  Nac» y «FECHA_NAC» son la misma. Donde un archivo no tiene una columna, sus
  celdas quedan vacías, y se avisa.
* Si dentro de un mismo archivo dos columnas se llaman igual salvo la forma
  («Nombre» y «NOMBRE»), no se mezclan: quedan como columnas distintas.
* Si el tipo no coincide, se toma el que no pierde nada: enteros y decimales,
  decimal; fechas y fechas con hora, fecha con hora; cualquier otra mezcla,
  texto (por ejemplo, una fecha en un Excel y en un CSV, que se lee como
  texto). Una columna vacía en un archivo no cuenta.

### Lo que se descarga

* **Con el formato del primero** (`…_unido_formato.xlsx`): una copia del
  primer libro con las filas de los demás debajo, cada celda con el formato
  de la primera fila de datos de su columna. Las columnas nuevas van a la
  derecha; las listas desplegables, el formato condicional, el autofiltro y
  las tablas que llegaban hasta el final de los datos se alargan. Las
  fórmulas del primero no se copian a las filas nuevas. Sólo si el primer
  archivo es un `.xlsx`; si tiene un título encima, se queda.
* **Sólo los datos** (`…_unido.xlsx` o `.csv`), con los encabezados en negrita.

Quitar las filas repetidas entre archivos no lo hace: para eso está «Encontrar
duplicados», con el archivo unido.

---

## Limpiar columnas

Un padrón llega con nombres escritos de cualquier manera: espacios dobles o al
final, un espacio duro pegado desde una web, unos en mayúsculas y otros en
minúsculas, con y sin acentos. Esta tarea deja presentables una o varias
columnas, **cada una con su propia limpieza**, y entrega **el mismo archivo**
(mismo formato, mismas listas, mismas columnas) en el que sólo cambiaron las
celdas limpiadas. El archivo subido no se modifica.

### El recorrido

1. **Cargar archivo**: un `.xlsx`, `.xls` o `.csv`, y la hoja. Con un `.xls` se avisa
   desde aquí de que saldrá como `.xlsx` sin formato.
2. **Columnas**: se marcan las columnas a limpiar (hasta 30) y, de cada una, lo
   que se le hace. Junto a cada una se lee **cuántas celdas cambian** y unos
   ejemplos «antes → después», que se recalculan al tocar una opción. Aquí
   también se carga y se guarda la configuración.
3. **Resultado**: el total de celdas y de columnas, **Generar archivo limpio**
   (en segundo plano, con barra de progreso) y la descarga. Si algo no se pudo
   tocar, se dice aquí.

### Qué se puede hacer a cada columna

Siempre en este orden: **espacios → acentos → mayúsculas.**

* **Quitar espacios de más**: cualquier blanco (espacio duro, tabulador, salto
  de línea) pasa a un espacio, se recortan los extremos y los espacios
  interiores quedan en uno. Una celda que sólo tenía blancos queda **vacía**.
* **Mayúsculas**: sin cambio, MAYÚSCULAS, minúsculas o **Tipo Título**
  («JUAN DE LA CRUZ» pasa a «Juan de la Cruz»). En Tipo Título cada palabra
  empieza con mayúscula, también tras un guion («MARÍA-JOSÉ» pasa a
  «María-José»), y las partículas `de, del, la, las, los, y, e` van en
  minúscula salvo al principio. Una palabra que empieza por número se queda en
  minúscula («5TA» pasa a «5ta»). Las partículas se cambian en
  `particulas_titulo` de `config.py`.
* **Quitar acentos**: Á→A, é→e, ü→u. Por defecto **se conserva la Ñ**;
  pasarla a N es una opción aparte (desmarcando «Conservar la Ñ»).

Una columna sin ninguna de las tres no se puede elegir: no haría nada.

### Qué columnas se ofrecen

Sólo las de **texto**. Las de números, fechas o verdadero y falso se muestran
desactivadas, con el motivo: limpiarlas no tiene sentido y convertirlas en texto
las estropearía. Una columna con números y texto mezclados llega como texto y
sí se ofrece; sus números no cambian con ninguna de estas limpiezas. En una
columna así, un **verdadero o falso** de Excel llega como el texto `true` o
`false`; en un `.xlsx` o `.xls` esos dos valores **no se cambian y no cuentan
como cambio** (ni salen en la vista previa ni se avisan como «no coincide»),
porque en el libro la celda es un booleano, no un texto. Coste: en un Excel, un
texto escrito a mano exactamente `true` o `false` en minúsculas tampoco se
cambia. En un `.xls` la salida es un `.xlsx` de datos y el booleano sale ahí
como el texto `true` o `false` (no como booleano). En un `.csv` todo es texto y `true` es un texto más: se limpia como
cualquier otro.

### Lo que se descarga

El nombre es el del original más `_limpio` (`padron.xlsx` →
`padron_limpio.xlsx`). Todo se **reemplaza en su sitio, sin marcas**: lo que
cambia se ve en pantalla antes, no dentro del archivo.

* **`.xlsx`**: una copia del libro en la que sólo cambian las celdas limpiadas.
  Se conservan los colores, anchos, listas desplegables y formato condicional
  (también los que Excel guarda en su extensión «x14»), y las demás hojas. Antes
  de escribir se comprueba que las cabeceras siguen siendo las que se leyeron;
  si no, no se escribe.
* **`.csv`**: se vuelve a escribir **a partir del original**, con su mismo
  delimitador, codificación, marca BOM y final de línea. Los campos entre
  comillas con el delimitador o un salto de línea se conservan, y los valores
  de las demás columnas no cambian (los ceros a la izquierda tampoco). Lo que
  sí se normaliza al reescribir (lo de encima de los nombres de las columnas sale
  igual, también las líneas vacías): las vacías intermedias salen como una fila de campos vacíos; el final
  de línea de la tabla es uno solo (el de la fila de los nombres) y siempre
  hay salto al final; y las comillas sólo aparecen donde hacen falta. Si la
  limpieza deja una celda empezando por `=`, `@`, `+` o `-` (y no es un
  número), se le antepone un apóstrofo para que la hoja de cálculo no la tome
  por fórmula; lo que ya venía así en el original y la limpieza no cambia sale
  tal cual.
* **`.xls`**: ese formato no se puede escribir. Sale como `.xlsx` con sólo los
  datos.
* **Un `.xlsx` de más de 2 millones de celdas** (contando todas sus hojas, por lo
  que ocupan: en la práctica, cerca de 1 millón de celdas reales) no se copia con
  su formato (véase
  [Dos colas de tareas](#dos-colas-de-tareas)): al dar clic en «Generar archivo limpio»
  se avisa, y el botón «Descargar sólo los datos» da un `.xlsx` sin el formato
  original, con otro nombre para no confundirlo con la copia
  (`padron_limpio_datos.xlsx`).

### Lo que no se toca y se avisa

* Una celda con **fórmula** no se cambia (escribir ahí el valor limpio borraría
  la fórmula): se cuenta y aparece en el aviso del último
  paso.
* Una celda cuyo valor **no coincide** con lo que se leyó tampoco se toca. El
  libro no cambia entre tanto (se escribe sobre la copia que se subió, y
  volver a subirlo invalida el resultado); lo que pasa es que el lector no
  entrega exactamente lo que guarda la celda, o que la celda no es un texto. Por
  ejemplo, un número guardado como número. (Un verdadero o falso de Excel en
  una columna mezclada ya no llega aquí: no se cambia ni se cuenta.)
* Una celda de sólo espacios se lee como vacía; se trata como coincidente y se
  vacía.

Si el archivo se vuelve a subir mientras la limpieza espera o antes de
descargarla, el resultado caduca y hay que generarlo de nuevo.

---

## Revisar un archivo

Llega un padrón y hay que saber si se puede usar: una CURP con una letra de menos, una fecha que no
existe, un teléfono incompleto, dos filas con la misma clave. Esta tarea **señala las celdas mal
capturadas** y dice por qué, fila por fila. **No corrige nada**: el archivo subido no se modifica y
lo que está mal lo arregla quien conoce el dato.

### El recorrido

1. **Cargar archivo**: un `.xlsx`, `.xls` o `.csv`.
2. **Qué revisar**: la aplicación propone, por el nombre de cada columna y sus datos, lo que
   reconoce (lleva la etiqueta «Propuesta»); usted lo confirma, lo quita o lo cambia. Cada
   columna puede llevar una revisión y, aparte, ser **obligatoria** o ir **sin repetir**. Hasta
   50 columnas a la vez.
3. **Problemas**: cuántos hay, en qué columnas, y la lista con filtros por nivel, columna y motivo.

### Los dos niveles

* **Error**: el dato no puede ser correcto tal y como está.
* **Por confirmar**: es raro, pero a veces está bien. Compruébelo con la persona o su documento.

| Revisión | Error | Por confirmar |
|---|---|---|
| CURP | No tiene 18 caracteres, está mal formada, o su fecha o su entidad no existen | El último número no cuadra con los demás; sin entidad (`XX`) |
| RFC | No tiene 13 caracteres (persona) ni 12 (empresa), está mal formado o su fecha no existe | El último carácter no cuadra; es genérico; va con guiones o espacios |
| Fecha | No existe o no se entiende (se lee como día/mes/año), es futura (salvo que se permita) o está fuera del rango | Le falta el siglo (`05/03/21`) |
| Correo | No tiene la forma `nombre@dominio.mx` | |
| Teléfono | No tiene 10 dígitos (se admiten espacios, guiones y el `52`), o hay dos en la celda | Lleva extensión; los diez dígitos son iguales |
| Código postal | No tiene 5 dígitos, o es `00000` | Tiene 4: Excel pudo quitarle el cero inicial |
| Obligatoria | Sin dato; «S/D», «N/A» o «-» cuentan como vacíos | |
| Sin repetir | El valor está en otra fila, y se dice en cuáles | |

Una celda sin dato sólo es un problema si la columna es obligatoria. Las mayúsculas y los espacios de
los extremos no cuentan.

### La CURP contra su propia fila

La CURP lleva la fecha de nacimiento, el sexo y letras del nombre. Si el archivo tiene esas columnas,
se comprueba que coincidan:

* **Fecha de nacimiento** y **sexo** distintos son un error. En la columna del sexo, «M» sola puede
  ser mujer o masculino: se decide por las demás (si hay «H», es mujer; si hay «F», masculino) y, si
  no se puede saber, no se compara y se avisa.
* **RFC** y **nombre** distintos quedan por confirmar. El nombre se compara con las reglas oficiales
  (nombres compuestos, «Ma.», «de la», la Ñ…). Si va todo en una columna, vale en cualquier orden.

Se señala que no coinciden, no cuál de los dos está mal. Una CURP que ya tiene un error no se compara.

### Qué se descarga

* **Copia en color** (`…_revisado.xlsx`): su libro tal cual, con los errores en rojo y lo que hay
  que confirmar en amarillo, el motivo en un comentario (hasta 5 000 celdas; no sustituye a uno
  que ya hubiera) y dos hojas al final, «Problemas» y «Resumen de la revisión». Sólo de un `.xlsx`.
* **Sólo la lista** (`…_problemas.xlsx`): esas dos hojas.

Se cuentan todos los problemas, pero se muestran y se descargan como mucho 1 048 575, los primeros
por orden de fila; si hay más, se avisa. Si en la copia no caben todos en «Problemas», el resumen lo
dice: están en «Sólo la lista».

### Lo que no hace

No consulta a RENAPO ni al SAT, ni a nadie: **una clave bien formada puede no existir**. Tampoco
comprueba que un código postal sea del municipio, ni que un correo o un teléfono funcionen.

---

## Poner reglas de captura

Una plantilla que va a llenar mucha gente acaba con «Si», «SI», «sí» y «s» en la
misma columna, fechas escritas de cinco maneras y datos en filas donde no
tocaba. Esta tarea **prepara el archivo antes de repartirlo**: le pone reglas
que Excel aplica solo al escribir, y entrega **el mismo archivo** (mismo formato,
mismas hojas) con esas reglas puestas. El archivo subido no se modifica.

Son validaciones y formato condicional **nativos de Excel**: no hay macros, ni
columnas auxiliares, ni nada que instalar en el equipo de quien lo llena.

### El recorrido

1. **Cargar archivo**: un `.xlsx`, `.xls` o `.csv`, y la hoja. Con un `.csv` o un
   `.xls` se avisa desde aquí de que saldrá como `.xlsx` con sólo los datos.
2. **Reglas**: por cada columna se agregan las reglas que se quieran. Las
   reglas se revisan solas al editarlas y el resumen dice cuántas validaciones
   y colores se escribirán, y si alguna columna ya tenía una validación (se
   **sustituye**; las demás del archivo se conservan). Aquí también se carga y
   se guarda la configuración.
3. **Resultado**: el resumen, la opción de **proteger la hoja con una
   contraseña** y **Descargar el archivo con reglas**, que lo prepara en segundo
   plano, con barra de progreso.

### Las reglas

**Qué se puede escribir en la columna** (lo que Excel aceptará):

* **Lista**: un desplegable con las opciones que se escriban (hasta 500). Las
  opciones pueden llevar comas, comillas o `<` sin problema.
* **Número entero** y **número decimal**, con «entre», «mayor que», «menor que»,
  «mayor o igual», «menor o igual» o «igual a».
* **Fecha** y **hora**, con los mismos operadores. Las fechas se escriben
  `AAAA-MM-DD` y las horas `HH:MM`.

**Cuándo se puede llenar** (reglas que dependen de **otras columnas**, con una o
varias condiciones —«es igual a», «es distinto de», «está vacía», «no está
vacía»— combinadas con **Y** («todas se cumplen») o con **O** («alguna se
cumple»)):

* **Sólo si**: la celda sólo admite datos cuando se cumplen las condiciones.
* **No si**: la celda se bloquea cuando se cumplen.
* **Obligatoria si**: la celda **se pone en rojo si queda vacía** cuando se
  cumplen.

Una columna lleva **una sola regla de valores** (lista, número, fecha u hora) y
cualquier número de reglas de dependencia.

### Colores y mensajes

* **Rojo** (`#FF9999`): lo que no cumple. Sale cuando alguien escribe algo que no
  se admite y también cuando algo así **se pega** (pegar se salta la validación de
  Excel, pero no el color).
* **Gris** (`#D9D9D9`): la celda está bloqueada por una dependencia; no toca
  llenarla todavía.
* Los dos colores se pueden cambiar en cada regla, y llevar además una **trama**
  (las 18 de Excel: grises, rayas, diagonales, cuadrícula, enrejado) con su color.
* **Campo pendiente**: una trama que marca la celda mientras está vacía, para que
  quien captura vea qué le falta. Se elige por columna, viene apagada y
  desaparece al escribir. El rojo y el gris se ven por encima de ella: una celda
  bloqueada u obligatoria y vacía muestra su aviso, no la marca. En una columna con
  «obligatoria si», las celdas que no son obligatorias no llevan la marca.
* En una columna con varias reglas, los colores y tramas son los de la primera.
* Cada regla puede llevar su **título y mensaje de error** y un **título y mensaje
  de ayuda**. Sin ellos, Excel muestra uno por defecto en español («Escriba un
  número entero entre 0 y 120.»). Una columna admite **un solo mensaje**: el de
  su primera regla que valida (valores, «sólo si» o «no si»), no el de una
  «obligatoria si». Si es el de los valores y no se escribió uno propio, el
  mensaje por defecto agrega también la dependencia («Escriba una de las
  opciones de la lista. Esta columna sólo se puede llenar si "A" es "SI".»). Un
  mensaje por defecto de más de 225 caracteres se corta entre dos palabras, con «…».

### Columnas de captura y filas

* Además de las columnas con reglas, se pueden marcar **columnas de captura**:
  las que se llenan a mano sin ninguna regla.
* Las reglas se escriben **sólo en las filas que ya tiene el archivo**: no
  se extienden a las filas vacías de debajo.

### Proteger la hoja

Con **Proteger la hoja con una contraseña**, sólo se pueden escribir las columnas
con reglas y las de captura; la cabecera y el resto quedan bloqueados, y no se
puede mostrar la hoja oculta de listas (`Reglas_listas`) ni agregar hojas sin la
contraseña. La contraseña se pide dos veces y **no se guarda en ninguna parte**:
ni en el servidor, ni en el navegador, ni en la configuración guardada, ni en
los registros; si se pierde, no se recupera.

**Esta protección evita errores, no guarda secretos.** Es la de Excel: quien
tenga el archivo y quiera quitarla puede hacerlo con herramientas ajenas a Excel.
Sirve para que nadie escriba donde no debe sin darse cuenta.

### Lo que se descarga

El nombre es el del original más `_con_reglas` (`plantilla.xlsx` →
`plantilla_con_reglas.xlsx`).

* **`.xlsx`**: una copia del libro con las reglas puestas. Se conservan los
  colores, anchos, listas desplegables y formato condicional que ya tenía (también
  los que Excel guarda en su extensión «x14») y los comentarios con hilo. Las
  opciones de las listas viven en una hoja oculta, `Reglas_listas`. Antes de
  escribir se comprueba que las cabeceras siguen siendo las que se leyeron; si
  no, no se escribe.
* **`.csv` y `.xls`**: esos formatos no pueden llevar reglas. Salen como un
  `.xlsx` con sólo los datos, con las reglas.

El archivo no puede pasar de las filas de Excel (1 048 575) ni de 2 millones de
celdas (`max_celdas_formato` de `config.py`, el mismo tope que todas las copias con
formato, contado sobre el libro entero: en la práctica, cerca de 1 millón de celdas
reales; véase [Dos colas de tareas](#dos-colas-de-tareas)). Si se vuelve a subir mientras se prepara o antes de
descargarlo, el resultado caduca y hay que generarlo de nuevo.

### En «Separar un archivo» y en Consolidar

Al separar (en la tarea **Separar un archivo** y al terminar Consolidar) hay una
sección opcional, **Reglas de captura**, con el mismo editor. Si se llena,
**cada archivo del `.zip` sale con las reglas**, con su propia hoja de listas.
Con protección, cada archivo lleva la misma contraseña y cuesta unos 0,1 s más
(el cálculo de la protección se repite en cada uno). Sin reglas, separar es
como siempre.

### Límites que conviene conocer

Qué se probó con Excel de verdad y qué no está en
[Qué se ha probado y qué no](#qué-se-ha-probado-y-qué-no).

* **«Obligatoria si» sólo pinta**: Excel no puede impedir dejar una celda vacía.
* **Pegar se salta la validación**: lo que se pega no se rechaza, pero queda en
  rojo. Con la hoja protegida, las celdas bloqueadas no admiten ni pegar.
* Una columna con regla «sólo si» rechaza lo que se escriba mientras la columna
  de la que depende esté vacía: primero hay que llenar esa.
* Si las reglas de una columna son demasiado largas para Excel (la fórmula pasa de
  255 caracteres), se rechazan con un mensaje que nombra la columna: hay que quitar
  condiciones.
* Las reglas nuevas **sustituyen** la validación que la columna tuviera.
* Lo que Excel compara en una lista no distingue mayúsculas: `si` se acepta donde la
  opción es `SI`.
* Un **`.csv` se lee como texto**: una regla de número entero, decimal, fecha u
  hora pinta de rojo **todos los valores que ya tiene** la columna, aunque sean
  correctos, porque Excel no los ve como números. Lo que se escriba después sí se
  comprueba bien. Al revisar las reglas se avisa.
* Una condición **«es igual a» o «es distinto de» sobre una columna de fechas o de
  números con decimales no funciona**: Excel compara el texto de la celda, y una
  fecha es para él un número de serie y un decimal se escribe con el separador decimal del equipo (punto o coma),
  así que `2026-01-31` o `2.5` pueden no coincidir. Use «está vacía» o «no está vacía»,
  o una columna de texto. Al revisar las reglas se avisa.

---

## Repetir un trabajo

Cuando el mismo cruce, la misma consolidación, la misma separación, la misma
búsqueda de duplicados, la misma comparación, la misma limpieza, la misma revisión o las mismas
reglas de captura se repiten cada mes con archivos nuevos, no hace falta volver a elegirlo todo. (Unir varios
archivos no las usa: no hay nada que elegir que se repita, salvo una casilla.)

**Guardar.** En el último paso de cada tarea («Resultado» en Cruzar y en
Encontrar duplicados, «Diferencias» en Comparar, el informe o «¿Y ahora?» en
Consolidar, «Separar» en Separar, «Columnas» o «Resultado» en Limpiar, «Qué revisar» o «Problemas» en Revisar) está el
botón **Guardar configuración**. Descarga un archivo `Nombre.crucefuzzy.json`
con las columnas elegidas y las opciones (umbral, limpieza, claves, parejas…).
**No lleva ningún dato** ni nombres de archivo: se puede pasar a un compañero.
Tampoco lleva las decisiones del informe (qué cambios se excluyeron, qué archivo
ganó un conflicto), porque son de los datos de ese mes.

**Cargar.** En el paso 1 de la tarea (en Limpiar, en el paso 1 o en el 2,
«Columnas»), **Usar una configuración guardada**, antes o después de subir los
archivos. Una franja bajo los pasos dice cuántas columnas se encontraron. Al
recorrer los pasos:

| Lo que verá | Qué significa |
|---|---|
| La columna ya elegida, sin más | Se encontró: el mismo nombre, aunque cambien mayúsculas, acentos, espacios o `_` |
| **Sugerida (89)** y un botón **Confirmar** | No había una igual, pero sí una muy parecida. No se puede continuar hasta confirmarla o elegir otra |
| «La configuración usaba “X”, que no está en este archivo» | No hay nada parecido: elija la columna a mano. Si es la columna exacta (Cruzar y Encontrar duplicados), elija otra o dé clic en «Seguir sin columna exacta»; hasta entonces no se puede continuar |

Las opciones se aplican tal cual y se ven en su paso para revisarlas. Nada se
ejecuta solo: hay que recorrer los pasos como siempre.

---

## Servidor con usuarios

Por defecto la aplicación **no pide contraseña**: es lo adecuado en una PC
personal con `iniciar.bat`, donde sólo entra quien está sentado delante. Si la
aplicación va a estar en un servidor y varias personas van a usarla desde sus
equipos, se activa el control de usuarios. Entonces:

* cada persona tiene **su usuario y su contraseña**;
* **cada persona sólo ve su propio trabajo**: nadie puede abrir ni descargar los
  archivos de otra, aunque conozca la dirección;
* un administrador da de alta y de baja a las personas desde la propia
  aplicación;
* «Salir» o una baja cortan el acceso al momento y borran del servidor los
  archivos que esa persona tenía en marcha;
* queda apuntado **quién hizo qué, cuándo y con qué archivo**, y los
  administradores lo consultan en la aplicación
  ([Registro de actividad](#registro-de-actividad)).

### Activarlo

Cree el archivo `backend\.env` (junto a `config.py`) con:

```
CRUCE_AUTENTICACION_ACTIVADA=true
```

o ponga esa variable de entorno antes de arrancar el servidor. Los demás ajustes
(tiempos, intentos, longitud de la contraseña) están en la
[tabla de configuración](#configuración).

**Antes de arrancar con el control activado hay que crear el primer
administrador**: sin él, nadie puede entrar y la aplicación lo dice
(«La aplicación aún no tiene administrador»). Se crea desde una consola en el
propio servidor, en la carpeta `backend`:

```powershell
cd CRUCE_FUZZY\backend
.venv\Scripts\python.exe -m herramientas.usuarios crear-administrador
```

Pide el usuario y la contraseña (dos veces, sin mostrarla en pantalla). El
nombre que se ve en la aplicación es «Administrador», salvo que se indique otro
con `--nombre "Ana Pérez"`; también se puede dar el usuario con `--usuario`. La
contraseña no se escribe en la orden a propósito: quedaría en el historial de la
consola. El comando funciona aunque la aplicación esté arrancada, y no hace
falta reiniciarla.

### Dar de alta a las personas

El administrador entra, abre el menú con su nombre (arriba a la derecha) y elige
**Usuarios**. Allí puede:

| Acción | Para qué |
|---|---|
| **Dar de alta** | Crea el usuario (3 a 40 letras minúsculas, números, punto, guion o guion bajo). La aplicación propone una **contraseña temporal** y la muestra **una sola vez**, con un botón para copiarla: hay que dársela a la persona |
| **Restablecer contraseña** | Para quien la olvidó: genera otra temporal, también mostrada una sola vez, y cierra sus entradas |
| **Desbloquear** | Levanta el bloqueo de una cuenta antes de que pase el tiempo |
| **Desactivar** / **Reactivar** | La baja. No se borra a nadie. Al desactivar se cortan sus entradas, se cancela lo que tuviera en marcha y se borran sus archivos del servidor |
| **Hacer administrador** / **Quitar administrador** | Cambia el papel |

La primera vez que entra con una contraseña temporal, la persona **tiene que
elegir la suya** (mínimo 10 caracteres, distinta de su usuario) antes de poder
hacer nada más. Después puede cambiarla cuando quiera desde su menú. Nunca
puede quedarse la aplicación sin administradores: no deja desactivar ni quitar
el papel al último, ni siquiera a uno mismo.

### Qué pasa al usar la aplicación

* **Caducidad por inactividad.** Si pasan 30 minutos sin usar la aplicación, la
  entrada caduca y hay que volver a entrar. Mientras se usa (aunque sea sólo
  esperar una barra de progreso) no caduca. Al volver a entrar con el mismo
  usuario se sigue donde se estaba, si el trabajo sigue en el servidor.
* **Confiar en este navegador.** Al entrar se puede marcar la casilla «Confiar en
  este navegador»: entonces la entrada vale **7 días** desde ese momento
  (`CRUCE_DIAS_NAVEGADOR_CONFIANZA`), aunque no se use y aunque se cierre el
  navegador; al séptimo día pide la contraseña otra vez. No la marque en una
  computadora compartida. «Salir», cambiar la contraseña, que un administrador la
  restablezca o dé de baja a la persona la cortan al momento. Sólo ahorra escribir
  la contraseña: los archivos de trabajo se siguen borrando a los 30 minutos sin
  uso. En el registro de actividad, esas entradas dicen «en un navegador de
  confianza».
* **Bloqueo de una cuenta.** Tras 5 contraseñas erróneas seguidas desde un mismo
  equipo (la misma dirección IP), la cuenta se bloquea 15 minutos **en ese
  equipo**: desde él ni la contraseña correcta entra, y se ve «Demasiados intentos
  fallidos. Por seguridad, la cuenta está bloqueada…» con los minutos que faltan.
  Desde otro equipo la persona entra con normalidad: quien conoce el nombre de
  otra persona no puede dejarla fuera a base de contraseñas malas. En «Usuarios»
  la cuenta sale como bloqueada si lo está desde algún equipo, y «Desbloquear» la
  libera en todos (también dar de alta, restablecer la contraseña y
  `poner-contrasena`).
* **Bloqueo de un equipo.** Tras 20 intentos fallidos desde un mismo equipo, con
  el usuario que sea, ese equipo queda bloqueado 15 minutos **para todos los
  usuarios**, y se ve «Demasiados intentos fallidos desde este equipo. Espere…
  e inténtelo de nuevo.». Frena a quien prueba un usuario distinto en cada
  intento. No es de ninguna cuenta, así que «Desbloquear» no lo quita: hay que
  esperar. Entrar bien desde ese equipo sólo descuenta ese intento, no borra los
  demás. **Ojo con las direcciones compartidas**: si varias personas salen a
  internet con la misma IP (la red de la oficina, o toda la oficina cuando entra
  por el [acceso desde fuera](#acceso-desde-fuera-cloudflare)), para la aplicación
  son un solo equipo, y 20 fallos de cualquiera de ellas bloquean 15 minutos a
  todas. Si pasa a menudo, suba `CRUCE_INTENTOS_POR_EQUIPO`.
* **Mensaje único.** Un usuario que no existe, una contraseña equivocada y una
  cuenta desactivada dan el mismo mensaje («Usuario o contraseña incorrectos»):
  no se puede averiguar qué usuarios existen.
* **Salir.** Siempre pide confirmación, porque borra del servidor los archivos
  de esa persona, también los de sus otras pestañas o equipos. Si hay algo sin
  descargar, la aplicación lo avisa y ofrece descargarlo antes.
  Las demás pestañas del mismo navegador se enteran y dejan de mostrar su trabajo.

### Si alguien pierde el acceso

* **Una persona olvidó su contraseña:** un administrador usa «Restablecer
  contraseña».
* **Nadie puede entrar** (el único administrador olvidó la suya, o se bloqueó):
  se recupera desde el servidor, en la carpeta `backend`:

```powershell
.venv\Scripts\python.exe -m herramientas.usuarios poner-contrasena <usuario>
```

Pone la contraseña elegida, desbloquea la cuenta y no exige cambiarla. **No
reactiva** una cuenta desactivada (el comando lo avisa): eso se hace desde
«Usuarios».

Recuperar el acceso, con este comando o con «Restablecer contraseña», **cierra
todas las entradas abiertas de esa cuenta**: si alguien había entrado con la
contraseña anterior (una cuenta comprometida), queda fuera en ese momento.

### Dónde están los datos de los usuarios

En `backend\datos\usuarios.sqlite3` (una base SQLite; junto a ella pueden verse
los archivos `-wal` y `-shm`, que forman parte de ella). Guarda usuarios,
contraseñas **con hash** (nunca en claro), las entradas vigentes y el
[registro de actividad](#registro-de-actividad), con los nombres de los archivos
subidos y descargados. No guarda datos de los archivos que se procesan.

* **Conviene respaldarla.** Si se pierde, hay que crear de nuevo el
  administrador y dar de alta a todas las personas. Cópiela con el servidor
  parado, o copie los tres archivos juntos.
* **No entra en el empaquetado** (`empaquetar.bat` deja fuera `backend\datos` y
  cualquier `*.sqlite3`, con sus `-wal` y `-shm`):
  una copia del proyecto no debe llevarse los hashes de las contraseñas.
* Reiniciar el servidor **no saca a nadie** (las entradas están en la base), pero
  el trabajo en curso sí se pierde, porque vive en memoria: la persona sigue
  dentro, y la aplicación le dice que su sesión de trabajo ya no existe.

### Lo que todavía no hace

Esta pieza resuelve quién entra y qué ve cada uno. Conviene saber:

* **La aplicación no pone el HTTPS por sí misma**: lo pone Caddy en la
  [Raspberry](#servidor-en-la-raspberry). La cookie de entrada lleva la marca
  «sólo por HTTPS» (`CRUCE_COOKIE_SEGURA=true`). Servida por HTTP desde otro
  equipo, el navegador la tiraría, así que **nadie podría entrar**: el servidor
  rechaza «Entrar» por `http://` antes de comprobar la contraseña, con un mensaje
  que dice qué hacer, y no deja abierta una entrada que nadie podría usar (en el
  propio servidor, con `localhost`, `127.0.0.1` o `[::1]`, sí se entra: ahí los
  navegadores aceptan la cookie). Fuera de la Raspberry hay dos salidas: ponerle
  delante un proxy con HTTPS como hace ella (con `--proxy-headers`, véase la
  sección), o poner `CRUCE_COOKIE_SEGURA=false`, **sólo en una red de
  confianza** (con HTTP plano, la contraseña y la cookie viajan sin cifrar y
  quien escuche la red las ve).
* No hay recuperación de contraseña por correo ni doble factor. El tope de
  intentos por equipo se basa en la dirección IP, así que no distingue a las
  personas que comparten una. Quién hizo qué sí queda apuntado: véase
  [Registro de actividad](#registro-de-actividad).
* Cada persona puede tener abiertas a la vez **hasta 10 tareas**
  (`CRUCE_MAX_SESIONES_POR_PERSONA`), contando todas sus pestañas. Al pasarlas,
  la aplicación pide terminar alguna con «Terminar y borrar» o esperar a que
  caduquen las que no usa.

---

## Registro de actividad

Con el [control de usuarios](#servidor-con-usuarios) activado, la aplicación
apunta cada acción que importa: quién la hizo, cuándo, desde qué equipo, en qué
trabajo y con qué archivos. Sirve para **rendir cuentas**: ante una incidencia
con datos oficiales, poder responder meses después «¿quién hizo esto, cuándo y
con qué archivo?», con un registro que nadie haya podido retocar sin que se note.

Con el control apagado (una PC con `iniciar.bat`) no se apunta nada, salvo lo
que se hace con `herramientas.usuarios` en la consola, y no hay pantalla de
actividad.

### Qué se apunta y qué no

| Grupo | Qué queda apuntado |
|---|---|
| Acceso | Entrar y salir; los intentos fallidos, el que bloquea la cuenta y el que bloquea un equipo para todos los usuarios («Equipo bloqueado por intentos fallidos con cualquier usuario», sin usuario y con la IP) (los que llegan mientras dura el bloqueo no se apuntan: así nadie puede llenar el disco a base de intentos); cambiar la propia contraseña |
| Administración | Dar de alta, desactivar y reactivar; cambiar el nombre o el papel (qué se cambió, no el valor); restablecer una contraseña; desbloquear. Siempre, a quién afecta |
| Consola de la Raspberry | Crear un administrador y poner una contraseña con `herramientas.usuarios` (aparecen como «consola») |
| Archivos | Cada archivo subido (su nombre, cuántas filas y columnas, su tamaño) y cada resultado descargado (su nombre y su formato) |
| Consolidar | Aplicar los cambios al archivo base y deshacerlos: se apunta **antes** de escribir y otra vez con lo que pasó (cuántas celdas y filas, qué archivos devueltos) |
| Trabajos | Cada trabajo que se lanza y cómo terminó (bien, con fallo o cancelado), con sus archivos de entrada y sus cifras |
| Sesión de trabajo | Cuándo se borraron los archivos de un trabajo («Terminar y borrar», «Salir», una baja) o caducaron por no usarse (aparece como «sistema») |
| El propio registro | Cada descarga del registro en CSV, con los filtros usados, y el borrado automático de lo antiguo |

En cada apunte se ve la fecha y la hora, la persona, el equipo (la dirección IP
de su PC), qué hizo, el trabajo, los archivos y el resultado.

**Nunca se apunta** el contenido de un archivo: ni un valor de celda ni el nombre
de una columna. Tampoco contraseñas ni rutas del servidor. Los archivos se
apuntan **por su nombre**, tal como se subieron. En un intento de entrada
fallido, el usuario sólo se guarda si la cuenta existe: lo escrito en ese campo
a veces es una contraseña. No se apuntan las vistas previas, las barras de
progreso ni consultar el registro en pantalla.

**Si no se puede apuntar, no se hace.** Si la base está tan ocupada que el
apunte no se puede escribir en 5 segundos, la acción no ocurre (el archivo no se
sube, el base no se toca, el trabajo no se lanza) y la aplicación dice «El
servidor está ocupado; vuelva a intentarlo en unos segundos». Basta con
repetirla. Lo que ya ocurrió y no tiene vuelta atrás (un trabajo que termina,
una sesión que caduca, salir, el borrado de lo antiguo, la cuenta o el equipo que se
bloquea, un archivo subido que después no se pudo guardar) se reintenta; si aun así se
pierde, se cuenta en `https://IP/api/salud` (`apuntes_perdidos`). Una subida que
no se pudo guardar queda apuntada dos veces: la subida y, después, su falla.

### Quién lo ve y cuánto dura

Sólo los **administradores**: en el menú con su nombre (arriba a la derecha),
**Actividad**, junto a «Usuarios». **Nadie, ni un administrador, puede borrar ni
cambiar un apunte** desde la aplicación.

Se conserva **2 años** (`CRUCE_DIAS_CONSERVAR_ACTIVIDAD`, en la
[tabla de configuración](#configuración)). Una vez al día se borra solo lo más
antiguo, y eso mismo queda apuntado («Se borraron los apuntes más antiguos»),
así que un borrado legítimo no parece una manipulación.

### La pantalla «Actividad»

* **Filtros**: Persona, Qué, Trabajo, «Desde el día» y «Hasta el día
  (incluido)». Los apuntes salen del más reciente al más antiguo, de 100 en 100:
  **Cargar más** trae los siguientes y **Actualizar**, los nuevos.
* **Las horas de la tabla son las de su PC; los días de los filtros, los del
  servidor.** Debajo de los filtros se dice cuál es la zona horaria del
  servidor. Si la Raspberry se quedó en UTC, los días se cortan a otra hora: el
  instalador lo avisa y dice cómo ponerle la zona de la oficina.
* **Descargar CSV** baja `actividad.csv` con lo que dicen los filtros, para abrir
  con Excel: número del apunte, fecha y hora (con su zona, «… UTC-06:00»),
  usuario, nombre, equipo, tipo, trabajo, archivos, resultado, sesión y el
  detalle. Un nombre de archivo que empiece por «=» sale como texto, no como
  fórmula. La descarga queda apuntada. Si salen más de 100 000 apuntes no se
  descarga: afine los filtros (por persona, tipo o fechas).

Arriba, la aplicación comprueba que el registro no se haya tocado:

| Se ve | Qué hacer |
|---|---|
| En verde, *«Registro íntegro desde el …»* | Nada. Ningún apunte se cambió, borró ni intercaló fuera de la aplicación |
| En rojo, *«Atención: el registro se modificó fuera de la aplicación desde el apunte #N»* | **Avise a quien instaló el servidor** y no borre ni sustituya las copias de seguridad: son las que permiten saber qué se cambió. La aplicación sigue apuntando con normalidad |
| En ámbar, *«No se pudo comprobar el registro»* | El servidor estaba ocupado o no respondió. Dé clic en **Comprobar** en unos segundos |

### Qué protege y qué no

Cada apunte lleva la huella del anterior, como los eslabones de una cadena. Así
se detecta que alguien con acceso al archivo de la base cambie, borre o meta
apuntes con un editor de bases de datos, también si borra los últimos.

Lo que **no** puede impedir es que alguien con acceso total a la Raspberry
(`root`) reescriba la cadena entera desde un punto. Contra eso están las
[copias de la base](#copias-de-la-base-de-usuarios): la comprobación de la
consola mira además que cada copia sea el principio del registro actual, así que
una reescritura hecha después de una copia se nota **mientras esa copia
exista**. Por eso conviene llevarse de vez en cuando una copia a otro sitio.

### Comprobarlo y sacarlo desde la Raspberry

`sudo bash scripts/comprobar.sh` ya lo comprueba, frente a todas las copias. Para
hacerlo a mano, en la terminal de la Raspberry:

```bash
cd /opt/cruce_fuzzy/backend
sudo -u cruce bash -c 'set -a; . /etc/cruce_fuzzy/entorno; set +a; exec ../venv/bin/python -m herramientas.actividad verificar'
```

Recorre el registro entero y lo compara con cada copia de
`/var/lib/cruce_fuzzy/respaldos` (otra carpeta, con `--copias CARPETA`). Sale
con 0 si todo cuadra, con 1 si hay un problema y con 3 si todavía no hay base
de usuarios (todavía no se crea el administrador). Si todo
cuadra dice «Registro de actividad: íntegro…» y, por cada copia, «cuadra con la
base». Si sale **«ATENCIÓN»** o **«PROBLEMA»**, dice en qué apunte o en qué
copia: no borre las copias y avise a quien instaló la Raspberry. Un **«Aviso»**
de que la cadena actual es más corta que la de una copia es lo normal después de
[volver a una copia](#al-volver-a-una-copia-de-la-base).

Para sacar el registro en CSV (el mismo de la pantalla) a un archivo de su
carpeta personal, por ejemplo del primer semestre:

```bash
cd /opt/cruce_fuzzy/backend
sudo -u cruce bash -c 'set -a; . /etc/cruce_fuzzy/entorno; set +a; exec ../venv/bin/python -m herramientas.actividad exportar --desde 2026-01-01 --hasta 2026-06-30' > ~/actividad.csv
```

Las fechas son días en la hora del servidor (`--hasta` entra entero), entre
2000-01-01 y 2999-12-31, como en la pantalla; sin ellas, sale todo. Con
`--salida ARCHIVO` lo guarda el propio comando, que nunca escribe encima de un
archivo que ya exista. Las dos órdenes **sólo leen**: no cambian la
base ni apuntan nada, y se pueden lanzar con la aplicación en marcha.

En un servidor Windows con usuarios, lo mismo desde `backend`:
`.venv\Scripts\python.exe -m herramientas.actividad verificar` (las copias se
buscan en `backend\respaldos`).

### Al volver a una copia de la base

El registro vive en la base de usuarios y viaja con sus copias. **Restaurar una
copia** ([Volver atrás](#volver-atrás)) **devuelve también el registro de
entonces**: lo apuntado después sólo queda en la base que se apartó y en las
copias más nuevas. Consérvelas.

Mientras no se apunte nada nuevo, `verificar` lo dice como un aviso («la cadena
actual es más corta que la de la copia»), no como una manipulación. Pero en
cuanto se vuelve a usar la aplicación, las copias **posteriores a la que
restauró** cuentan otra historia desde ese punto y salen como «PROBLEMA». Para
que no se confundan con una manipulación, después de restaurar apártelas junto
a la base apartada (cambie los nombres por los que vea en la primera orden):

```bash
sudo ls -l /var/lib/cruce_fuzzy/respaldos
sudo mv /var/lib/cruce_fuzzy/respaldos/usuarios-20261202-0315.sqlite3 /var/lib/cruce_fuzzy/apartada-20261203-101500/
```

Son las que tienen una fecha y una hora posteriores a la de la copia que puso,
de las tres clases (`usuarios-…`, `antes-de-actualizar-…` y `antes-de-volver-…`).
Mientras sigan ahí, `verificar` lo recuerda junto a cada «PROBLEMA» y, si otra
copia cuadra y termina justo antes del apunte donde deja de cuadrar, dice cuál
es lo normal que se restaurara.

---

## Estado del servidor

Con el [control de usuarios](#servidor-con-usuarios) activado, quien administra tiene en su menú **Estado del
servidor**. Sólo informa: no cambia nada, y mirarlo no se apunta en el registro.

* **Equipo:** disco libre, memoria disponible (la del equipo o, si el sistema aplica el tope del servicio, la
  que se acabe antes), temperatura, tiempo encendido y versión instalada: la fecha y el código del último cambio que
  llevaba el `.zip`.
* **Copias de la base:** la última diaria, cuántas hay y cuánto ocupan.
* **Trabajos:** de quién es cada uno, qué tarea y cuánto lleva o espera. Nunca nombres de archivo.
* **Trabajos que fallaron** en los últimos 7 días, por tarea y motivo. «Ver en Actividad» abre el registro
  con los trabajos terminados de esos días.

Si algo necesita atención, su cuenta lleva un punto y el menú dice cuántos avisos hay. Se comprueba al entrar y
al abrir el menú:

| Aviso | Cuándo |
|---|---|
| Disco casi lleno, o poca memoria | menos del 10 % libre |
| Procesador muy caliente | 80 °C o más |
| Copia atrasada | más de 36 horas desde la última diaria, o ninguna (es lo normal el primer día, hasta que se haga la primera) |
| Trabajos esperando | más de 30 minutos en la cola |
| Faltan apuntes en el registro | se perdió alguno desde que arrancó la aplicación |

La pantalla se actualiza cada 10 segundos y se detiene tras 10 minutos sin uso, para no mantener abierta una
cuenta olvidada. En Windows no hay memoria, temperatura ni tiempo encendido: dice «No disponible en este equipo».
Si el servidor se apaga, esta pantalla tampoco abre: no sustituye a una alerta externa.

---

## Servidor en la Raspberry

Para que la oficina entera use la aplicación desde el navegador, sin instalar
nada en cada PC, se deja funcionando en una **Raspberry Pi 5** siempre
encendida. Queda así:

* las PC entran por **`https://IP-de-la-Raspberry`**, con su usuario y su
  contraseña ([Servidor con usuarios](#servidor-con-usuarios), que aquí se
  activa solo);
* la aplicación **arranca sola** al encender la Raspberry y **se reinicia sola**
  si falla;
* hay una **copia diaria** de la base de usuarios (se guardan las 7 últimas);
* actualizar no toca datos ni ajustes, y si la versión nueva no arranca se
  **vuelve sola** a la anterior;
* si se quiere, también se entra **desde fuera de la oficina**, con Cloudflare
  ([Acceso desde fuera](#acceso-desde-fuera-cloudflare)).

Por dentro, delante de la aplicación está **Caddy**, un servidor web que pone el
HTTPS con un certificado propio de la oficina. Es un Caddy sólo para CRUCE_FUZZY
(el servicio `cruce-fuzzy-caddy`), aparte del `caddy` del sistema, así que la
Raspberry puede llevar otros proyectos con el suyo. La aplicación sólo escucha dentro
de la Raspberry; por `http://` (sin la «s») sólo se ofrece ese certificado, para
instalarlo en las PC, y todo lo demás se redirige a `https://`.

```
PC ──https──▶ Caddy (puerto 443) ──▶ aplicación (sólo dentro de la Raspberry)
PC ──http───▶ Caddy (puerto 80)  ──▶ el certificado de la oficina; lo demás, a https
```

> **Se probó por partes, no en una Raspberry.** Lo que se pudo comprobar
> desde aquí y lo que no está al final, en
> [Qué se ha probado y qué no](#qué-se-ha-probado-y-qué-no). La primera
> instalación conviene hacerla con la lista de
> [Comprobar la instalación](#comprobar-la-instalación) delante.

### Lo que hace falta

| | |
|---|---|
| **Raspberry Pi 5** de 8 GB | Mejor arrancando de un disco USB o NVMe que de una tarjeta SD: los archivos de trabajo escriben mucho en el disco. Con tarjeta también funciona |
| **Raspberry Pi OS de 64 bits**, el actual | Basado en Debian 13 «Trixie», con Python 3.13. El instalador lo comprueba y no sigue con otro |
| **Una IP fija** | Que el router o TI **reserve** una dirección para la Raspberry (por ejemplo `192.168.1.50`): es la que se escribe en los navegadores. Si cambiara, las PC dejarían de entrar |
| **Internet durante la instalación** | Para descargar Caddy y las bibliotecas de Python. El uso diario desde la oficina no lo necesita; el [acceso desde fuera](#acceso-desde-fuera-cloudflare) y las actualizaciones automáticas, sí |
| **La hora en punto** | Sin hora correcta, los navegadores rechazan el certificado y las entradas caducan cuando no toca. La Raspberry la toma de internet; si la oficina no deja salir, TI tiene que darle la dirección de su servidor de hora (NTP, en `/etc/systemd/timesyncd.conf`). Apagada, la Raspberry Pi 5 sólo conserva la hora si lleva la pila del reloj |
| **Entrar a la Raspberry** con teclado y pantalla, o por SSH | Las órdenes de esta sección se escriben en su terminal |
| **La PC de Windows con el proyecto** | Donde se hace el `.zip`. La Raspberry no necesita Node ni construir nada |

Los puertos 80 y 443 de la Raspberry tienen que estar libres **en la IP de la
oficina** (los usa Caddy); la aplicación no abre ningún otro hacia fuera. Caddy
sólo escucha en esa IP, así que puede convivir con otro programa que use el 443
en otra dirección de la Raspberry: por ejemplo Tailscale con `tailscale serve`,
que lo abre en la suya (100.x.y.z). Por eso, en el paso 5, escriba la IP de la
red de la oficina (la de `192.168…` o `10…`), nunca la de Tailscale.

**Si otro proyecto ya usa Caddy** en la Raspberry (el servicio `caddy` del
sistema, con su `/etc/caddy/Caddyfile`), el instalador no lo toca: CRUCE_FUZZY
usa el suyo, con su configuración (`/etc/cruce_fuzzy-caddy/Caddyfile`) y sus
certificados (`/var/lib/cruce_fuzzy-caddy`). Sólo tienen que no coincidir en el
80 o el 443 de la IP de la oficina. Si el `caddy` del sistema tiene la
configuración de serie de Debian (la que deja el paquete al instalarlo, que abre
el puerto 80 en todas las direcciones) o la que escribía una versión anterior de
CRUCE_FUZZY (reconocida por su primera línea exacta, no por mencionar
CRUCE_FUZZY), el instalador lo para y lo desactiva, y lo dice.

**El Caddy propio no corre como el usuario `caddy`**, sino con un usuario
efímero que systemd crea al arrancarlo (`DynamicUser`). La clave privada de la
autoridad de la oficina firma certificados en los que confían todas las PC; con
el usuario `caddy` la podía leer también el Caddy del sistema, el de otro
proyecto. Por eso sus certificados viven en la carpeta privada
`/var/lib/private/cruce_fuzzy-caddy` (sólo root y la propia unidad entran), y
`/var/lib/cruce_fuzzy-caddy` es un enlace a ella. En una Raspberry instalada
antes, systemd mueve la carpeta al arrancar con la unidad nueva y la autoridad es
la misma: las PC no tienen que volver a instalar el certificado. Si aun así
cambiara, el instalador y `actualizar.sh` lo dicen con las dos huellas, y
`comprobar.sh` avisa si la autoridad sigue fuera de la carpeta privada.

**Si la Raspberry tiene un cortafuegos** (UFW, que en Raspberry Pi OS no viene
activado de serie), tiene que dejar entrar al 80 y al 443 desde la red de la
oficina; si no, desde las PC no se llega aunque en la propia Raspberry todo
responda. El instalador y `comprobar.sh` lo miran y, si falta, dan la orden que
lo arregla, por ejemplo:

```bash
sudo ufw allow proto tcp from 192.168.1.0/24 to 192.168.1.50 port 80,443 comment 'CRUCE_FUZZY'
```

No cambian el cortafuegos por su cuenta: es de quien administra la Raspberry. Un
cortafuegos escrito a mano con `nftables` no se mira; ni los perfiles de
aplicación de UFW («WWW Full»): con uno de ésos, compruébelo desde una PC.

### 1. Preparar el .zip (en el PC de Windows)

La interfaz viaja ya construida dentro del `.zip`, así que primero se construye y
después se empaqueta. Lo mismo pasa con el escritor `.xlsx` rápido (Rust): sus dos ruedas
(Windows y Linux ARM) se compilan aquí y `empaquetar.bat` las compila solo si faltan o si el
crate cambió; hace falta Rust con el destino de la Raspberry
(`rustup target add aarch64-unknown-linux-gnu`) y `requirements-dev.txt` instalado (trae `maturin` y
`ziglang`). Si la compilación falla, no deja `.zip`. Para hacerlo antes, a mano:
`.\scripts\construir_rust.ps1`. Desde la carpeta del proyecto, en PowerShell:

```powershell
cd frontend ; npm run build ; cd ..
```

```powershell
.\scripts\empaquetar.bat
```

Deja `respaldos\CRUCE_FUZZY_<fecha>_<hora>.zip` (véase
[Guardar una copia del proyecto](#guardar-una-copia-del-proyecto)). Cópielo a la
Raspberry con una memoria USB o, por la red, con `scp` (viene con Windows); por
ejemplo, si el usuario de la Raspberry es `oficina` y su IP `192.168.1.50`:

```powershell
scp respaldos\CRUCE_FUZZY_2026-11-04_1332.zip oficina@192.168.1.50:
```

### 2. Instalar (en la Raspberry)

Descomprima el `.zip` **en una carpeta nueva** (una por cada `.zip`: encima de
uno anterior se quedarían archivos que la versión nueva ya no trae) y entre en
ella. Se usa Python para descomprimir porque viene con el sistema:

```bash
mkdir cruce-2026-11-04
python3 -m zipfile -e CRUCE_FUZZY_2026-11-04_1332.zip cruce-2026-11-04
cd cruce-2026-11-04/CRUCE_FUZZY
```

```bash
sudo bash scripts/instalar.sh
```

Con `bash` delante: el `.zip` no conserva el permiso de ejecución de los scripts.
Láncelo **en una terminal**, tal cual, sin `| tee` ni otra tubería: las órdenes
que corren como el usuario `cruce` ya no comparten la terminal de root (un
proceso de ese usuario podría leer lo que se teclea), y sólo con la entrada y la
salida en una terminal le dan una propia para pedir la contraseña del primer
administrador. Sin terminal, el paso 9 no puede pedirla y el instalador se detiene
diciendo que no se creó; basta con volver a lanzarlo en una terminal (no repite
lo ya hecho). El instalador va diciendo por qué paso va («Paso 3 de 10…») y tarda unos minutos:

| Paso | Qué hace |
|---|---|
| 1 | Comprueba el sistema: administrador, Raspberry de 64 bits, Debian 13, Python 3.13, la interfaz construida dentro del `.zip`, 2 GB libres, el reloj y la zona horaria. Si el reloj no está sincronizado, o la zona es UTC (el [registro de actividad](#registro-de-actividad) cortaría los días a otra hora), **avisa, dice cómo corregirlo y sigue** |
| 2 | Instala con `apt` Caddy, el entorno de Python, SQLite, curl y openssl |
| 3 | Crea el usuario del sistema `cruce` (sin contraseña ni consola), que es con el que corre la aplicación, y sus carpetas |
| 4 | Copia el código a `/opt/cruce_fuzzy` e instala las bibliotecas de Python con las versiones exactas probadas |
| 5 | **Pregunta la IP** y propone la que tiene ahora la Raspberry: presione Intro para aceptarla o escriba la reservada |
| 6 | **Pregunta si se quiere entrar desde fuera** de la oficina con Cloudflare (por defecto, no; véase [Acceso desde fuera](#acceso-desde-fuera-cloudflare)). Si se contesta que sí, pide el nombre de fuera y el token del túnel e instala `cloudflared`. Con el túnel instala además las actualizaciones automáticas de seguridad; sin él, las pregunta |
| 7 | Escribe los ajustes (control de usuarios activado; con el túnel, el nombre de fuera y el tope de 95 MB) y pone en marcha la aplicación, la copia diaria, Caddy y, si lo hay, el túnel. Si el `caddy` del sistema tiene la configuración de serie, lo para; si es de otro proyecto, lo deja |
| 8 | Espera a que `https://IP/api/salud` responda (hasta 60 s); si no, muestra las últimas líneas del registro. Si el cortafuegos (UFW) no deja entrar al 80 o al 443, **avisa** con la orden que lo arregla |
| 9 | Si todavía no hay administrador, **pide crear el primero**: usuario y contraseña (dos veces, sin que se vea al escribirla). Con él se da de alta a los demás desde la aplicación |
| 10 | Resume la dirección, **la huella del certificado** (anótela: hace falta en el paso siguiente), dónde está todo y las órdenes de uso diario. Con el túnel, además, lo que falta hacer en el panel de Cloudflare |

Al terminar, la aplicación está en `https://IP` y arranca sola con la Raspberry.

**Si algo falla**, el mensaje que empieza por `ERROR:` dice qué pasó y qué hacer;
casi siempre es corregir eso y volver a ejecutar `sudo bash scripts/instalar.sh`.
Repetirlo es seguro: no toca los datos, ni el archivo de ajustes, ni crea otro
administrador, ni sustituye el token del túnel sin preguntar, ni cambia el código
ya instalado (para eso está [actualizar](#actualizar)).

### 3. El certificado de la oficina, en cada PC

El certificado de la Raspberry lo firma una autoridad propia de la oficina, que
crea Caddy. Hasta que una PC no confía en ella, su navegador avisa de que «la
conexión no es privada». Se hace **una vez por PC** (la autoridad dura unos diez
años).

1. En la PC, abra en el navegador `http://IP/certificado-oficina.crt` (con
   `http`, sin la «s») y guarde el archivo.
2. **Compruebe la huella antes de instalarlo.** Por `http` cualquiera en la red
   podría cambiar el archivo por el camino; la huella dice si es el de la
   Raspberry. En PowerShell, en la PC (cambie la ruta si lo guardó en otro sitio):

   ```powershell
   (New-Object System.Security.Cryptography.X509Certificates.X509Certificate2 "$env:USERPROFILE\Downloads\certificado-oficina.crt").GetCertHashString('SHA256') -replace '(..)(?!$)', '$1:'
   ```

   Sale algo como `AA:92:EC:…:63:15`. Tiene que ser **idéntica** a la que dio el
   instalador al terminar (o `sudo bash scripts/comprobar.sh` en la Raspberry). Si no lo
   es, no lo instale y avise.

   > No sirve `certutil -hashfile`: calcula la huella del archivo de texto, no la
   > del certificado, y nunca coincide. Y la «Huella digital» que muestra Windows
   > en la pestaña «Detalles» y al instalar es otra, la SHA-1; si se prefiere
   > comparar ésa, en la Raspberry:
   > `openssl x509 -noout -fingerprint -sha1 -in /var/lib/cruce_fuzzy/publico/certificado-oficina.crt`
3. Doble clic en el archivo → **Instalar certificado…** → «Usuario actual» (o
   «Equipo local», para todas las personas de la PC; pide ser administrador) →
   **Colocar todos los certificados en el siguiente almacén** → Examinar →
   **Entidades de certificación raíz de confianza** → Siguiente → Finalizar, y
   «Sí» en el aviso de seguridad.
4. Cierre el navegador del todo y abra `https://IP`: ya no debe avisar.

Edge y Chrome usan el almacén de Windows. **Firefox tiene el suyo**: si sigue
avisando, en Ajustes → Privacidad y seguridad → Certificados → Ver
certificados → Autoridades → Importar, elija el mismo archivo y marque
«Confiar en esta CA para identificar sitios web».

Una PC sin el certificado ve el aviso del navegador y nada más: la aplicación
nunca se le sirve por `http`.

### 4. Instalarla como aplicación (opcional, en cada PC)

Desde Edge o Chrome, CRUCE se puede instalar como una aplicación más: con su
ícono en el escritorio y en el menú Inicio, y en su propia ventana, sin la barra
del navegador.

1. Abra la aplicación en Edge o Chrome (`https://IP`, o la dirección de fuera
   si hay [túnel](#acceso-desde-fuera-cloudflare)). Con la dirección de la red
   local, antes debe estar puesto el certificado del paso 3: sin él el navegador no
   confía en la página y no ofrece instalarla.
2. En Edge: menú **⋯ → Aplicaciones → Instalar este sitio como aplicación**. En
   Chrome: el ícono de instalar al final de la barra de direcciones, o menú **⋮ →
   Transmitir, guardar y compartir → Instalar página como aplicación**.
3. Para quitarla: en su ventana, menú **⋯ → Desinstalar CruceFuzzy** (o desde
   Configuración de Windows → Aplicaciones).

Es la misma aplicación del servidor en otra ventana: **no se guarda nada en el
equipo** (no hay *service worker* ni copia para trabajar sin conexión), se
actualiza sola cuando se actualiza la Raspberry y, sin conexión con el servidor,
la ventana muestra el error del navegador. Si se entra por el túnel y caduca el
código de Access, su página para entrar aparece dentro de la ventana, con una
barrita de dirección: es lo normal.

### Uso diario

No hay que hacer nada: la aplicación arranca con la Raspberry. Para mirar o
intervenir, en la terminal de la Raspberry:

| Para | Orden |
|---|---|
| Ver si está en marcha | `sudo systemctl status cruce-fuzzy` |
| Ver su registro (las últimas 50 líneas) | `sudo journalctl -u cruce-fuzzy -n 50` |
| Seguir el registro en directo (Ctrl+C para salir) | `sudo journalctl -u cruce-fuzzy -f` |
| Reiniciarla | `sudo systemctl restart cruce-fuzzy` |
| Caddy (el https): estado y registro | `sudo systemctl status cruce-fuzzy-caddy` y `sudo journalctl -u cruce-fuzzy-caddy -n 50` |
| El túnel de Cloudflare, si lo hay: estado y registro | `sudo systemctl status cruce-fuzzy-tunel` y `sudo journalctl -u cruce-fuzzy-tunel -n 50` |
| Comprobarlo todo de una vez | `sudo bash scripts/comprobar.sh` |

`comprobar.sh` (desde la carpeta del `.zip` o desde `/opt/cruce_fuzzy`) no cambia
nada: mira la aplicación, Caddy, la copia diaria, que responda por `https`, que
por `http` sólo redirija, que el certificado se descargue, que el cortafuegos
(UFW, si está activo) deje entrar al 80 y al 443 (lo demás lo pregunta desde la
propia Raspberry, sin pasar por él), su huella, el
[registro de actividad](#comprobarlo-y-sacarlo-desde-la-raspberry) (frente a las
copias), que el escritor `.xlsx` rápido (Rust) esté instalado (si no, `[MAL]`: la aplicación
funciona, más lenta, y dice cómo ponerlo) y el reloj; con el túnel, también que esté en marcha y que desde fuera
pida el código de Cloudflare ([Acceso desde fuera](#comprobarlo-y-uso-diario)).
Cada línea sale como `[bien]`, `[nota]` o `[MAL]`, y las `[MAL]` dicen qué hacer.
Si en el registro del servidor aparece «escritor xlsx de respaldo: tipo no admitido», «valor no admitido» o «contenido no admitido», es una falla del escritor de Rust que hay que reportar: el archivo sale bien, sólo más lento.

El registro del servidor (el de `journalctl`) lleva sólo cifras (filas, tiempos),
nunca datos de los archivos, ni sus nombres, ni nombres de usuario. Quién hizo
qué y con qué archivo está en el [registro de actividad](#registro-de-actividad),
dentro de la base de usuarios. Caddy no guarda registro de accesos, y el túnel
sólo apunta avisos y errores; se espera que no lleven las direcciones que se piden,
pero está sin comprobar (véase «Sin probar» en el acceso desde fuera).

**Reiniciar la Raspberry no saca a nadie**, pero el trabajo que estuviera a
medias se pierde, como al reiniciar cualquier servidor
([Dónde están los datos de los usuarios](#dónde-están-los-datos-de-los-usuarios)).

Las órdenes de la propia aplicación (las de
[Servidor con usuarios](#servidor-con-usuarios)) se lanzan como el usuario
`cruce` y con los ajustes del servicio. Por ejemplo, si nadie puede entrar
porque el único administrador olvidó su contraseña (cambie `ana` por su usuario):

```bash
cd /opt/cruce_fuzzy/backend
sudo -u cruce bash -c 'set -a; . /etc/cruce_fuzzy/entorno; set +a; exec ../venv/bin/python -m herramientas.usuarios poner-contrasena ana'
```

### Copias de la base de usuarios

Cada día se copia la base de usuarios a `/var/lib/cruce_fuzzy/respaldos`, con
nombres como `usuarios-20261104-0315.sqlite3`, y se guardan las **7 más
recientes** (`CRUCE_COPIAS_BASE_USUARIOS`). Si la Raspberry estaba apagada a esa
hora, la copia se hace al encenderla. La copia es coherente aunque alguien esté
usando la aplicación en ese momento. Una copia nunca sustituye a otra: si dos
caen en el mismo minuto, la segunda lleva también los segundos
(`usuarios-20261104-031540.sqlite3`).

Además, `actualizar.sh` hace una antes de empezar, con otro nombre:
`antes-de-actualizar-20261201-095810.sqlite3`. Ésas se cuentan aparte y se
guardan las **3 más recientes** (`CRUCE_COPIAS_ANTES_DE_ACTUALIZAR`): las
diarias no las empujan fuera, porque son las que hacen falta para
[volver atrás](#volver-atrás). Con `--volver` hace otra también, de otra clase:
`antes-de-volver-20261202-101500.sqlite3`, con sus **3 más recientes**
(`CRUCE_COPIAS_ANTES_DE_VOLVER`). Van aparte para que volver atrás varias veces
no empuje fuera la `antes-de-actualizar-…`, que es la que abre la versión
anterior.

| Para | Orden |
|---|---|
| Ver las copias | `sudo ls -l /var/lib/cruce_fuzzy/respaldos` |
| Cuándo fue la última y cuándo toca la siguiente | `systemctl list-timers cruce-fuzzy-respaldo.timer` |
| Si la copia falló, por qué | `sudo journalctl -u cruce-fuzzy-respaldo -n 20` |
| Hacer una ahora | `sudo systemctl start cruce-fuzzy-respaldo.service` |

Si el registro dice que la copia se hizo pero **no se pudieron borrar las
antiguas**, la copia es buena y la tarea no cuenta como fallida; sólo hay más de
7 hasta que se corrija lo que diga el mensaje.

Las copias se quedan en la propia Raspberry: si se estropea su disco, se pierden
con ella. Conviene llevarse la más reciente a otro sitio, de vez en cuando o cada día como en el apartado siguiente (tiene
los hashes de las contraseñas: guárdela con el mismo cuidado).

#### Sacar las copias de la base a otra PC

Cada día, una PC de Windows baja la copia diaria más reciente por SSH y conserva
las últimas 30. Son dos piezas: `cruce-copia-reciente`, en la Raspberry, entrega
la copia; `bajar-copia-base.ps1`, en la PC, la baja, comprueba que es una base
SQLite sana y borra las que sobran. Las copias pertenecen al usuario del servicio
(`cruce`, permiso 600): por eso el script de la Raspberry corre con sudo, y una
regla de sudo lo deja lanzar sin contraseña **sólo a él y sin argumentos**. No
escribe nada y lee la copia como `cruce`.

**En la Raspberry**, una vez, desde la carpeta del `.zip` (cambie `raulperod`
por su usuario de la Raspberry):

```bash
sudo install -o root -g root -m 755 despliegue/cruce-copia-reciente.sh /usr/local/sbin/cruce-copia-reciente
```

```bash
echo 'raulperod ALL=(root) NOPASSWD: /usr/local/sbin/cruce-copia-reciente ""' | sudo tee /etc/sudoers.d/cruce-fuzzy-copias
```

```bash
sudo chmod 440 /etc/sudoers.d/cruce-fuzzy-copias && sudo visudo -c
```

`visudo -c` tiene que decir que todo está bien («parsed OK»). Si no, borre el
archivo (`sudo rm /etc/sudoers.d/cruce-fuzzy-copias`) antes de cerrar la sesión.
El `""` del final es lo que impide pasarle argumentos.

**En la PC**, con la clave SSH con la que ya entra a la Raspberry sin contraseña.
La copia sólo viaja con un intercambio de claves poscuántico (`mlkem768x25519` o
`sntrup761x25519`), y el `ssh` que trae Windows (9.5) no tiene ninguno: con él, el
script no se conecta y apunta «FALLA: el ssh … no tiene intercambio de claves
poscuántico». Instale una vez Win32-OpenSSH 10 o posterior, como administrador:

```powershell
winget install Microsoft.OpenSSH.Preview
```

Queda en `C:\Program Files\OpenSSH`, y el de Windows sigue antes en el `PATH`: por
eso se le pasa al script con `-Ssh`. Trae su propio servicio `ssh-agent`: compruebe
que la clave sigue cargada (`& "C:\Program Files\OpenSSH\ssh-add.exe" -l`).
Pruébelo una vez a mano desde la carpeta del proyecto:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\bajar-copia-base.ps1 -Equipo usuario@IP-DE-LA-PI -Carpeta "D:\Copias CRUCE" -Ssh "C:\Program Files\OpenSSH\ssh.exe"
```

Debe decir «Copia guardada: usuarios-….sqlite3». Después, la tarea diaria. Va a
las 12:00 y, si la PC estaba apagada, en cuanto se encienda (las copias de la
Raspberry se hacen hacia medianoche):

```powershell
$accion = New-ScheduledTaskAction -Execute "powershell.exe" -Argument '-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "C:\ruta\de\CRUCE_FUZZY\scripts\bajar-copia-base.ps1" -Equipo usuario@IP-DE-LA-PI -Carpeta "D:\Copias CRUCE" -Ssh "C:\Program Files\OpenSSH\ssh.exe"'
$disparo = New-ScheduledTaskTrigger -Daily -At 12:00
$opciones = New-ScheduledTaskSettingsSet -StartWhenAvailable
Register-ScheduledTask -TaskName "CRUCE - copia de la base" -Action $accion -Trigger $disparo -Settings $opciones
```

Si la tarea ya existía de antes (sin `-Ssh`), cámbiele sólo la acción, con el mismo
`$accion` de arriba: `Set-ScheduledTask -TaskName "CRUCE - copia de la base" -Action $accion`.

Lo que pasó cada día queda en `bajar-copia.log`, en la carpeta de las copias
(«FALLA: …» si no se pudo). Si no tiene el entorno de Python del proyecto, sólo
se mira la cabecera de la copia (lo avisa); `-Python` dice cuál usar.

* **Esas copias llevan los hashes de las contraseñas y el registro de
  actividad**: la carpeta debe estar en un disco cifrado (BitLocker) y fuera de
  carpetas que se sincronizan con la nube (OneDrive, Google Drive).
* Si la PC está en el mismo sitio que la Raspberry, protege de que falle su
  disco, no de un robo o un incendio: para eso, la misma tarea en una PC de otro
  sitio.
* Para usar una de estas copias, véase [Al volver a una copia de la base](#al-volver-a-una-copia-de-la-base).
* Para quitarlo: `sudo rm /etc/sudoers.d/cruce-fuzzy-copias /usr/local/sbin/cruce-copia-reciente`
  en la Raspberry y `Unregister-ScheduledTask -TaskName "CRUCE - copia de la base"` en la PC.

### Actualizar

Con el `.zip` de la versión nueva, descomprimido **en una carpeta nueva** como en
el [paso 2](#2-instalar-en-la-raspberry):

```bash
mkdir cruce-2026-12-01
python3 -m zipfile -e CRUCE_FUZZY_2026-12-01_1000.zip cruce-2026-12-01
cd cruce-2026-12-01/CRUCE_FUZZY
```

```bash
sudo bash scripts/actualizar.sh
```

En cinco pasos: comprueba la instalación; **prepara la versión nueva aparte**
(`/opt/cruce_fuzzy.nueva`, el código y las bibliotecas de Python) con la aplicación
todavía en marcha; **copia la base de usuarios** (sin copia no sigue) y para la
aplicación; guarda la instalada en `/opt/cruce_fuzzy.anterior` y pone la nueva en su
sitio; y la arranca. La aplicación sólo está parada en esos tres últimos, unos
segundos (al final dice cuántos; en la Pi de casa, el 9-11-2026, **3 s**). Si las bibliotecas no cambian, se aprovechan las de
la instalada; si cambian, se descargan (hace falta internet) mientras la aplicación
sigue funcionando, algo más lenta esos minutos. Si algo falla al preparar la nueva,
la quita y dice que no se cambió nada. Avise antes a la oficina igualmente: quien
esté en mitad de una tarea la perderá (al arrancar, las sesiones de trabajo empiezan
de cero).

* **Si la versión nueva no arranca, vuelve sola a la anterior** y lo dice:
  «Volvió a la versión anterior…» y «La actualización NO se hizo». Lo
  mismo si fallan las bibliotecas. Guarde los mensajes y avise a quien preparó el
  `.zip`.
* **No toca los datos, los temporales, las copias ni los ajustes**
  (`/var/lib/cruce_fuzzy` y `/etc/cruce_fuzzy`). La versión nueva sí puede
  poner al día la base de usuarios la primera vez que arranca (la que trae el
  [registro de actividad](#registro-de-actividad) le agrega su tabla, y la de la
  revisión de seguridad del 7-11-2026 pasa la base a la versión 3, con los
  intentos fallidos por usuario y equipo): escribe en ella una vez y después ya
  no. Por eso la copia de antes, y por eso una versión anterior ya no la abre
  ([Volver atrás](#volver-atrás)).
* **Si se corta la conexión SSH** a mitad, la actualización sigue sola hasta el
  final (o hasta volver a la anterior). Lo que fue diciendo queda en
  `/var/log/cruce_fuzzy-actualizar.log`; para ver cómo terminó:
  `sudo tail -n 40 /var/log/cruce_fuzzy-actualizar.log`. Ese registro crece con
  cada actualización; si molesta, se vacía con
  `sudo truncate -s 0 /var/log/cruce_fuzzy-actualizar.log`.
* **Ctrl+C** cancela la actualización; si ya había parado la aplicación, vuelve a
  la anterior. Lo que no se deja interrumpir es la propia vuelta atrás (dice «no
  interrumpa»), ni `--volver` desde su paso 3 (los dos primeros sí): cortarlas
  dejaría la aplicación parada.
* La versión anterior se conserva hasta la siguiente actualización, para poder
  [volver atrás](#volver-atrás) a mano.
* **El túnel de Cloudflare**, si lo hay: nunca toca su token. Si la versión nueva
  trae cambiada la unidad del túnel, la pone y reinicia el túnel, pero sólo si
  estaba en marcha: un túnel parado a propósito no se vuelve a encender.
  Las actualizaciones automáticas no las cambia; para eso, `sudo bash scripts/instalar.sh`.

### Volver atrás

Si la versión nueva arrancó pero algo no funciona bien, desde la carpeta de cualquier
`.zip` descomprimido:

```bash
sudo bash scripts/actualizar.sh --volver
```

Pone otra vez la versión anterior (y deja la otra como «anterior»: repetir
`--volver` deshace el cambio). Si la anterior no arranca, deja la que había.

**Si `--volver` termina con «Tampoco responde la versión que había…»**, no
arranca ninguna de las dos: la anterior no respondió, se volvió a poner la que
había y tampoco responde. La aplicación puede estar parada. El script no
tocó los datos, las copias de la base ni los ajustes. Repetir `--volver` no lo
arregla, y no arranque el servicio a mano: guarde los mensajes, mire el registro
con `sudo journalctl -u cruce-fuzzy -n 100` y el final de
`/var/log/cruce_fuzzy-actualizar.log`, y avise a quien preparó el `.zip`. Si el
registro habla de la versión de la base de usuarios, quien lo atienda seguirá
los pasos de restaurar la copia `antes-de-actualizar-…` que vienen a
continuación.

**Si repetir `--volver` se detiene con «La versión instalada no sabe hacer la copia
de antes de volver…»**, la versión que quedó puesta es de antes de que existiera
esa copia (`--antes-de-volver`) y no sabe hacerla. No se cambió nada y la
aplicación sigue con la versión anterior. Para volver a la nueva, actualice como
siempre desde la carpeta de su `.zip` (la copia de antes de actualizar la saben
hacer todas las versiones):

```bash
sudo bash scripts/actualizar.sh
```

Si lo que falla es la base de usuarios, no repita `--volver`: restaure a mano la
copia `antes-de-actualizar-…`, como se explica a continuación; la versión puesta
es entonces la anterior, así que al final se arranca con
`sudo systemctl start cruce-fuzzy`.

**Si al volver el registro habla de la versión de la base de usuarios** («La base
de usuarios es de una versión más nueva de la aplicación…»), la versión nueva
llegó a cambiar la base y la anterior no sabe leerla. Pasa, por ejemplo, al volver
desde la versión con la base 3 (la de la revisión de seguridad del 7-11-2026, que
cuenta los intentos fallidos por usuario y equipo) a una con la 2: al pasar a la
3 se vacían los intentos fallidos guardados (como mucho, se pierde un bloqueo en
curso), y una versión de la 2 no abre una base 3. Hay que volver a poner,
además, la copia que `actualizar.sh` hizo justo antes de actualizar: la
`antes-de-actualizar-…` con la fecha y la hora de esa actualización (nunca una
`antes-de-volver-…` ni una diaria `usuarios-…`: ya tienen la base cambiada). Los usuarios y las
contraseñas volverán a como estaban entonces. Primero se para la aplicación y se
mira el nombre de la copia:

```bash
sudo systemctl stop cruce-fuzzy
sudo ls -l /var/lib/cruce_fuzzy/respaldos/antes-de-actualizar-*
```

Después se aparta la base actual, sin borrarla, a una carpeta
`/var/lib/cruce_fuzzy/apartada-<fecha>-<hora>` (la primera orden; muestra lo que
apartó), y se pone la copia, de `cruce` y sólo legible por él (en la segunda,
cambie el nombre de la copia por el que vio arriba). La tercera debe mostrar un
solo archivo, `usuarios.sqlite3`, de `cruce cruce` y con `-rw-------`:

```bash
sudo bash -c 'd=/var/lib/cruce_fuzzy/apartada-$(date +%Y%m%d-%H%M%S) && install -d -m 700 "$d" && mv /var/lib/cruce_fuzzy/datos/usuarios.sqlite3* "$d"/ && ls -l "$d"'
sudo install -m 600 -o cruce -g cruce /var/lib/cruce_fuzzy/respaldos/antes-de-actualizar-20261201-095810.sqlite3 /var/lib/cruce_fuzzy/datos/usuarios.sqlite3
sudo ls -l /var/lib/cruce_fuzzy/datos
```

Las órdenes llevan la ruta entera y `sudo` cada una porque la carpeta de datos
sólo la abre `cruce`. La primera aparta también los archivos `-wal` y `-shm` de
la base actual: no deben quedarse junto a la copia. Si da un error, no siga con
las demás: el servicio sigue parado y la base, donde estaba.

Para terminar, **no arranque el servicio sin mirar antes qué versión quedó
puesta**: si es la nueva, volvería a cambiar la base que acaba de poner y no se
habría vuelto a nada. Depende del mensaje que le trajo aquí:

* **«No se volvió a la versión anterior porque no arranca; sigue la que
  había…»** (lo dice `--volver`): sigue puesta la versión nueva. Vuelva a
  ejecutar, desde la carpeta de cualquier `.zip` descomprimido,
  `sudo bash scripts/actualizar.sh --volver`. Copia la base que acaba de poner, pone la
  versión anterior y la arranca; ahora sí la abre.
* **«Tampoco la versión anterior responde…»** (lo dice la vuelta sola de una
  actualización que falló): la versión puesta ya es la anterior. Arránquela con
  `sudo systemctl start cruce-fuzzy`.

La copia trae también el [registro de actividad](#registro-de-actividad) de
entonces: lo apuntado después sólo queda en la base apartada. **Conserve lo
apartado** mientras pueda hacer falta rendir cuentas de esos días, y aparte
también las copias posteriores a la que puso, como se explica en
[Al volver a una copia de la base](#al-volver-a-una-copia-de-la-base).

### Cambiar ajustes

Los ajustes de la Raspberry están en `/etc/cruce_fuzzy/entorno`, con las
variables de la [tabla de configuración](#configuración). Ni volver a instalar ni
actualizar lo tocan. Después de cambiar algo, reinicie:

```bash
sudo nano /etc/cruce_fuzzy/entorno
sudo systemctl restart cruce-fuzzy
```

Lo escrito ahí de serie: el control de usuarios activado, la cookie sólo por
https, las carpetas de datos y temporales en `/var/lib/cruce_fuzzy`, y
`CRUCE_HOSTS_PERMITIDOS`, las direcciones con las que se atiende (la IP,
`127.0.0.1` y `localhost`). Entrar con otra, por ejemplo con un nombre que
apunte a la Raspberry, da «Esta dirección no es la del servidor». Va entre
comillas simples, y así debe quedarse:

```
CRUCE_HOSTS_PERMITIDOS='["192.168.1.50","127.0.0.1","localhost"]'
```

Con el [acceso desde fuera](#acceso-desde-fuera-cloudflare), el instalador agrega
al final el nombre de fuera (`…,"localhost","cruce.sudominio.com"]`) y deja
`CRUCE_TAMANO_MAXIMO_MB=95`.

**Si la Raspberry cambia de IP**, cámbiela en esa línea y vuelva a ejecutar
`sudo bash scripts/instalar.sh` desde la carpeta del `.zip`, con la IP nueva: rehace la
configuración de Caddy.

**Si cambia `CRUCE_TAMANO_MAXIMO_MB`**, reiniciar no basta: Caddy tiene su propio
tope para las subidas, calculado con el tamaño que había al instalar, y seguiría
cortando las grandes con un error que la aplicación no explica. Vuelva a ejecutar
`sudo bash scripts/instalar.sh` desde la carpeta del `.zip` (presione Intro cuando pida la
IP): no cambia el código instalado, ni los datos, ni los ajustes, pero rehace la
configuración de Caddy con el tamaño nuevo y reinicia la aplicación y Caddy.
`actualizar.sh` también la rehace.

No edite `/etc/systemd/system/cruce-fuzzy.service`,
`/etc/systemd/system/cruce-fuzzy-caddy.service` ni `/etc/cruce_fuzzy-caddy/Caddyfile`:
`actualizar.sh` los vuelve a escribir. (`/etc/caddy/Caddyfile` es del Caddy del
sistema, no de CRUCE_FUZZY: ni instalar ni actualizar lo escriben.) Un ajuste propio del servicio (por
ejemplo, el tope de memoria, que de serie es 6 GB para que un cruce desbocado no
tumbe la Raspberry) se pone aparte, en un añadido que se conserva:

```bash
sudo systemctl edit cruce-fuzzy
```

En el editor que se abre, escriba `[Service]` y debajo, por ejemplo,
`MemoryMax=5G`; guarde y reinicie con `sudo systemctl restart cruce-fuzzy`.

### Lo que tarda una contraseña

Cada vez que alguien entra, el servidor hace un cálculo costoso a propósito (es
lo que protege las contraseñas). En la Raspberry debe tardar menos de 0,25
segundos; para medirlo:

```bash
cd /opt/cruce_fuzzy/backend
sudo -u cruce bash -c 'set -a; . /etc/cruce_fuzzy/entorno; set +a; exec ../venv/bin/python -m herramientas.medir_contrasena'
```

Mide 20 veces y dice la mediana. Si cumple, no hay nada que hacer. Si no,
**propone** un valor (no cambia nada por su cuenta), por ejemplo
`CRUCE_SCRYPT_N=8192`: escríbalo en `/etc/cruce_fuzzy/entorno` y reinicie.
Cambiarlo no deja a nadie fuera: cada contraseña se rehace con el valor nuevo la
próxima vez que su dueño entra. `comprobar.sh --pruebas` también lo mide.

### Rendimiento en la Raspberry Pi 5

Medido en la Pi de casa el 8-11-2026 (Raspberry Pi 5 de 8 GB, 4 núcleos, Python 3.13.5,
`CRUCE_HILOS_PESADOS=2`) con:

```bash
sudo bash scripts/comprobar.sh --pruebas
```

Pasa además la suite de pruebas completa, mide la contraseña, lanza el
benchmark y mide las [dos colas de tareas](#dos-colas-de-tareas)
(`benchmark.py --concurrencia`). Necesita internet y en la Pi tardó **unas 2 horas**
(casi todo, las dos colas: ocho cruces de 50 000); usa un entorno de Python y una
carpeta aparte, que borra al terminar, y nunca los datos ni los ajustes del
servicio. **Láncelo fuera de horas** y dentro de `tmux` (si se corta el SSH, sigue):
mientras tanto pone todos los núcleos al 100 % y la aplicación va lenta para quien
la esté usando. La suite: 1719 pasan y 4 se saltan, en 1 min 24 s. El 22-11-2026, ya con el
escritor de Rust, el cruce, la contraseña, las dos colas y la memoria repitieron estas cifras
(cruce de 50 000, 374 s; un `.csv` con dos cruces en marcha, 0,37 s; dos copias de limpiar,
1 324 MB); fallaron 4 pruebas que creaban programas falsos sin permiso de ejecución (un fallo de
las pruebas, no de la aplicación, ya corregido).

| Únicos por lado | Comparaciones | Tiempo del cruce |
|---|---|---|
| 1 000 | 1 millón | 0,19 s |
| 10 000 | 100 millones | 15 s |
| 50 000 | 2 500 millones | 6 min 13 s (372-374 s en cinco mediciones) |
| 100 000 | 10 000 millones | sin medir; por cálculo, unos 25 min |

Unos **6,7 millones de comparaciones por segundo**, unas 12 veces menos que la PC de casa
(16 núcleos: 80 millones) y unas 25 menos que la de la oficina (32 núcleos). Una parte son
los núcleos; el resto, probablemente, que rapidfuzz acelera con instrucciones de los
procesadores de PC (SIMD) y no con las de la Pi (sin comprobar). Un cruce grande se puede
hacer, pero tarda minutos: va en segundo plano, con su barra y su estimación.

| Otra medida | |
|---|---|
| Comprobar una contraseña (mediana de 20) | 0,047 s con `CRUCE_SCRYPT_N=16384`; con el valor de ahora, 65536, 0,195 s (mediana de 10, diciembre de 2026, con la Pi en reposo) (objetivo, menos de 0,25 s) |
| Escribir 50 000 filas en `.xlsx` | 0,39 s con el escritor de Rust (22-11-2026); antes, con xlsxwriter, 2,1 s (en la PC de casa, 1,4 s) |
| La descarga más grande (1 048 575 filas × 23 columnas, `.xlsx`; 22-11-2026) | 35,3 s con Rust; 195,1 s con xlsxwriter, que pasaría del corte de 100 s de Cloudflare. El `.csv`, 1,5-1,7 s |
| Memoria total del proceso durante un cruce de 100 000 | sin medir |
| Dos cruces de 50 000 a la vez, frente a uno detrás de otro | 750 s frente a 747 s: lo mismo en total, pero cada uno tarda el doble (se reparten los núcleos) |
| Un `.csv` de 100 000 filas × 23 columnas, solo / con los dos cruces en marcha | 0,16 s / 0,34 s (×2,2); empieza a los 5 ms como mucho |
| Memoria de dos copias con formato de 2 millones de celdas (con la marca de exclusiva) | Limpiar: 1 319 MB (una, 1 214 MB; 66 s cada una). Unir: 1 056 MB (una, 959 MB; 38 s cada una). Muy por debajo de los 6 GB del servicio |

Con esas cifras, en la Pi de casa se bajó el umbral de la cola ligera para los cruces y
las búsquedas de duplicados (8-11-2026): `CRUCE_LIGERO_MAX_COMPARACIONES=10000000` en
`/etc/cruce_fuzzy/entorno`. Los 50 millones de serie están pensados para menos de 2 s en la
PC, y en la Pi son unos 7,5 s; 10 millones, unos 1,5 s. Los cruces medianos van así a la
cola pesada.

Las cifras de las dos colas no se comparan con las de la PC: con 4 núcleos, dos
cruces a la vez tardarán más. Si un `.csv` tarda mucho más con los cruces en
marcha que solo, o la memoria se acerca a los 6 GB del servicio, se cambian
`CRUCE_HILOS_PESADOS` o los umbrales de [Configuración](#configuración) en
`/etc/cruce_fuzzy/entorno` (véase [Cambiar ajustes](#cambiar-ajustes)).

### Comprobar la instalación

Lo que no se puede probar fuera de la Raspberry, para hacerlo a mano en ella la
primera vez (y tras una actualización importante):

* [ ] Instalar desde cero con `sudo bash scripts/instalar.sh` y crear el administrador.
* [ ] `sudo bash scripts/comprobar.sh`: todo `[bien]`.
* [ ] Desde una PC **sin** el certificado: `https://IP` avisa y no deja seguir
  sin aceptar el riesgo; `http://IP` redirige a `https`.
* [ ] Instalar el certificado comparando la huella; desde esa PC, entrar sin
  avisos (Edge o Chrome, y Firefox si se usa).
* [ ] Reiniciar la Raspberry (`sudo reboot`): la aplicación vuelve sola y quien
  había entrado sigue dentro.
* [ ] Matar el proceso (`sudo systemctl kill -s KILL cruce-fuzzy`): en unos
  segundos vuelve a estar en marcha (`sudo systemctl status cruce-fuzzy`). Con
  `-s KILL` porque, según la documentación de systemd, sin él se le pide que
  pare, termina bien y `Restart=on-failure` no lo reinicia (razonado, sin
  comprobar en un systemd real: es lo que hay que ver aquí).
* [ ] Que el servicio recibe la IP en sus ajustes:
  `sudo cat /proc/$(systemctl show -p MainPID --value cruce-fuzzy)/environ | tr '\0' '\n' | grep CRUCE_HOSTS`
  debe mostrar la lista con las comillas dobles dentro.
* [ ] Las órdenes con `sudo -u cruce` de [Uso diario](#uso-diario) y de
  [Lo que tarda una contraseña](#lo-que-tarda-una-contraseña).
* [ ] Al día siguiente, que hay una copia en `/var/lib/cruce_fuzzy/respaldos`.
* [ ] La zona horaria de la Raspberry es la de la oficina
  (`timedatectl`); en la pantalla **Actividad** las horas cuadran con el reloj de la
  PC y salen la entrada, una subida y una descarga. «Descargar CSV» se abre bien
  con Excel.
* [ ] Con al menos una copia hecha, la orden `verificar` de
  [Comprobarlo y sacarlo desde la Raspberry](#comprobarlo-y-sacarlo-desde-la-raspberry)
  dice «íntegro» y que cada copia cuadra (y `comprobar.sh`, `[bien]` en «Registro
  de actividad»).
* [ ] Actualizar con un `.zip` nuevo; después, `sudo bash scripts/actualizar.sh --volver`
  y otra vez `--volver`.
* [ ] Actualizar con una versión que no arranque (por ejemplo, un `.zip` con un
  error a propósito): vuelve sola a la anterior y lo dice.
* [ ] `sudo bash scripts/comprobar.sh --pruebas`, y copiar las cifras en la tabla de
  arriba.
* [ ] Con el túnel, la lista de
  [Comprobarlo desde fuera](#comprobarlo-desde-fuera-la-primera-vez).

### Qué se ha probado y qué no

Comprobado desde aquí, en contenedores de Linux, no en una Raspberry:

* las bibliotecas de Python de la lista de Linux se instalan con sus versiones
  exactas en Linux ARM de 64 bits con Python 3.13, encajan entre sí (`pip check`)
  y la suite de pruebas pasa;
* el Caddy de Debian 13 (2.6.2) acepta la configuración (el de los backports, 2.11.2,
  que `instalar.sh` intenta instalar desde diciembre de 2026 para el intercambio de
  claves poscuántico, no: sólo está compilado para amd64, y en la Pi, que es arm64,
  sigue la 2.6.2 con el intercambio clásico en la red local, riesgo aceptado; véase
  «Sin probar» más abajo): por `https` y con la IP
  llega a la aplicación como `https`, por `http` redirige, el certificado se
  descarga y las peticiones con otro nombre no llegan a la aplicación;
* `iniciar.sh` arranca en Debian 13 con un usuario normal, recién descomprimido
  el `.zip` con `python3 -m zipfile -e`, sin avisar de la interfaz;
* el `.zip` lleva los scripts y `despliegue/` sin cambiar un byte, y no lleva la
  base de usuarios ni las configuraciones guardadas (lo vigila una prueba);
* la orden de PowerShell de la huella da la misma que la Raspberry (con un
  certificado de prueba);
* `sudo -u cruce bash -c '…'` lanza la orden como `cruce`, en su carpeta y con
  los ajustes de `/etc/cruce_fuzzy/entorno` (en Debian 13, sin la aplicación);
* las órdenes de [restaurar la copia de la base](#volver-atrás), copiadas tal
  cual por un usuario con `sudo` sobre carpetas con los mismos dueños y permisos
  (en Debian 13, con `systemctl` simulado).

**Sin probar hasta hacerlo en la Raspberry**: el Caddy de los backports de Debian
(2.11.2) con nuestro Caddyfile y la autoridad interna de siempre (que no cambien la
huella ni el certificado que tienen las PC), que negocie X25519MLKEM768
(`openssl s_client -connect IP:443 -groups X25519MLKEM768 -brief`, con OpenSSL 3.5 o
posterior) y que el Caddy del sistema de otro proyecto siga respondiendo con esa versión
(en la Pi real, el 5-12-2026, no había paquete para arm64: `instalar.sh` lo dice y sigue
con la 2.6.2, y `comprobar.sh` lo deja como nota);
systemd de verdad (el servicio, la
copia diaria, que arranque solo y se reinicie), Caddy creando su certificado con
su propio usuario, el Caddy propio (`cruce-fuzzy-caddy`, que llegó con la primera
Pi real: lo probado en contenedores era el `caddy` del sistema) junto al de otro
proyecto, y que tras un reinicio vuelva solo aunque la IP llegue después que él, la contraseña del administrador pedida durante la instalación,
los ajustes tal como los recibe el servicio, actualizar y volver atrás de verdad,
las órdenes con `sudo -u cruce` de esta sección con la aplicación instalada (también
las del registro de actividad, y `comprobar.sh` verificándolo frente a copias
reales), el aviso de la zona horaria y el rendimiento. Para eso es la
lista de [Comprobar la instalación](#comprobar-la-instalación).

**Comprobado en la Raspberry** (7-11-2026), de la revisión de seguridad: el
Caddy propio con su usuario efímero (`DynamicUser`). Al actualizar, systemd movió
la carpeta de la autoridad a `/var/lib/private/cruce_fuzzy-caddy` y, en la vuelta
atrás de un primer intento fallido, la devolvió a su sitio; en los dos sentidos,
la misma huella y la misma suma de `root.key`, así que las PC no reinstalan el
certificado. Después, el usuario `caddy` ya no puede leer la clave, la base pasó
a la versión 3 y `comprobar.sh` dice «Todo correcto». Ese primer intento falló
porque Caddy no arranca sin `HOME` y el usuario efímero no tiene carpeta personal
(«Error obtaining home directory»): la unidad le da la suya
(`Environment=HOME=/var/lib/cruce_fuzzy-caddy`). `actualizar.sh` volvió solo a
la versión anterior, como debe.

**Comprobado en la Raspberry** (8-11-2026): `como_usuario` sin terminal (con
`setsid`), en las pruebas aisladas de `comprobar.sh --pruebas` lanzadas con su
salida por `tee`; y con terminal (`runuser --pty`), pidiendo un texto con
`getpass` como `cruce`: la orden tuvo su propia terminal (`/dev/pts/4`, la de root
era `/dev/pts/3`), recibió lo escrito sin mostrarlo y terminó con estado 0. Lo
que no se ha visto es eso mismo dentro de una instalación nueva, pidiendo la
contraseña del primer administrador. Con terminal también se usó al actualizar:
la copia de la base y la verificación del registro de `comprobar.sh` corrieron
como `cruce` sin problemas.

**Comprobado en la Raspberry** (8-11-2026), los registros de errores con la
aplicación parada: una petición por Caddy (502) y otra por el túnel, con una
marca en la dirección, no dejaron ninguna línea en `journalctl -u
cruce-fuzzy-caddy` ni en `-u cruce-fuzzy-tunel`.

Del [acceso desde fuera](#acceso-desde-fuera-cloudflare), **comprobado en
contenedores** (Debian 13 «Trixie», en una PC; no en una Raspberry):

* la unidad del túnel, con `systemd-analyze verify` (systemd 257), sin errores;
* los dos archivos de las actualizaciones automáticas, con `apt-config dump`: se
  actualiza también lo de `pkg.cloudflare.com` y el reinicio queda a las 04:00;
* el paso 6 del instalador, el de verdad: instala `cloudflared` desde el
  repositorio de Cloudflare, guarda el token sólo para root (también pegando la
  orden entera del panel), deja el dominio y el tope de 95 MB en los ajustes,
  repetido no duplica nada y no pisa el token sin preguntar;
* con `pkg.cloudflare.com` bloqueado: el instalador se detiene con su mensaje y no
  deja el repositorio a medias;
* la herramienta que edita los ajustes, como administrador en Linux;
* con systemd de verdad (amd64, no ARM) y un token falso: el instalador **no** dice
  «conectado», sino el aviso de que no logró conectarse (sin dejar de instalar), y
  `comprobar.sh` lo marca `[MAL]`; `cloudflared` escucha sus métricas sólo en
  `127.0.0.1:20250` y su `/ready` responde 503 con `readyConnections: 0`;
  `actualizar.sh` con la unidad del túnel cambiada y en marcha la reinicia, avisa de
  que no conecta y no vuelve atrás;
* con una unidad ajena (`cloudflared.service` con `cloudflared tunnel run
  --token …`) y la lista de apt de otro proyecto: no se pide el token, no se instala
  la unidad propia, la ajena y su lista no cambian (misma huella), sale lo que hay
  que agregar en el panel y `comprobar.sh` mira la unidad ajena y la dirección; con
  la lista ajena ya puesta, instalar `cloudflared` no escribe otra;
* cambiar de nombre de fuera quita el anterior de `CRUCE_HOSTS_PERMITIDOS` (también
  en el entorno que recibe el servicio); contestar «no» al túnel en una
  reinstalación avisa de que sigue activo;
* Caddy 2.6.2 ya no avisa de que el Caddyfile «is not formatted», y `caddy fmt
  --diff` no propone ningún cambio.

**Sin probar** en un contenedor: que se apliquen los búferes de red del túnel
(`/etc/sysctl.d/60-cruce-fuzzy-tunel.conf`). Dentro de un contenedor esos ajustes
no existen (son del sistema entero, no de su red): el archivo se instala, `sysctl`
falla y el instalador lo avisa y sigue. En la Raspberry se aplican al instalarlo y
en cada arranque; `cloudflared` deja entonces de avisar de «receive buffer size».

**Comprobado en el navegador**, con un servidor de prueba que imita lo que responde
Cloudflare: el archivo demasiado grande (un 413 de Cloudflare, en HTML, y uno de
más de 100 MB que la interfaz rechaza sin enviarlo), la oficina sin responder (un
530) con su aviso, que se quita solo al volver, y el acceso caducado (una
redirección a otro sitio), con su aviso de recargar y el trabajo intacto después.

**Sin probar** hasta hacerlo con la cuenta de Cloudflare y en la Raspberry: el
túnel de verdad, Access de verdad (el código por correo, la comprobación de la
firma en el túnel), que `comprobar.sh` reciba de Access la redirección que espera
(302 o 303), systemd arrancando el túnel, el reinicio de las actualizaciones
automáticas, el arranque tras un corte de luz y el correo del aviso «Tunnel health».
Tampoco que una petición de la interfaz con Access caducado reciba de verdad una
redirección (si Access responde otra cosa, se verá «No se pudo completar la
operación» en vez del aviso de recargar), ni que `cloudflared` con `--loglevel warn`
no escriba direcciones en sus errores (por ejemplo, con la aplicación parada): hay
que mirarlo con `sudo journalctl -u cruce-fuzzy-tunel` en la prueba real.
Para eso es la lista de
[Comprobarlo desde fuera](#comprobarlo-desde-fuera-la-primera-vez).

De [Poner reglas de captura](#poner-reglas-de-captura), **comprobado con Excel de
escritorio de verdad** (Microsoft 365 en Windows 11, en español, manejado por COM;
`backend/tests/excel_real/`, que se lanza a mano y no forma parte de las pruebas):

* 83 casos sobre libros hechos con la API real (listas, dependencias con Y y con O,
  obligatoria, enteros, fechas, horas, valores con comas, comillas y `<18`, un
  número guardado como número en la condición, y los archivos de un `.zip` de
  Separar con reglas y protección): cada celda acepta y rechaza lo esperado y
  pinta el color esperado, y los libros se abren sin aviso de reparar;
* las tramas (10-11-2026): la del error, la de la celda bloqueada y la marca de
  campo pendiente se ven con su trama y sus dos colores; la marca desaparece al
  escribir un valor, y el error y el bloqueo se ven por encima de ella;
* la contraseña de la protección (con ñ y ✓) desprotege la hoja y el libro, una
  mala no, y con el libro protegido no se puede mostrar la hoja oculta de listas
  ni agregar hojas;
* una dependencia con la columna de la condición vacía rechaza lo que se escribe
  (con «Omitir blancos» marcado, Excel aceptaba cualquier cosa);
* una validación con una fórmula de más de 255 caracteres leída de un archivo la
  abre y la aplica, pero la aplicación se queda en 255 por prudencia.

**Sin probar**: LibreOffice, Excel en la web y en el celular, y un Excel anterior
a Microsoft 365 (podría ser más estricto con el largo de las fórmulas). Y dos
reservas de lo que sí se probó: el desplegable no se *vio* en pantalla (se leyeron
las propiedades de la validación: tipo lista, origen, `InCellDropdown`), y teclear
se simuló escribiendo por COM y evaluando la validación sobre el valor, no
tecleando en la celda.

De la revisión de los archivos de terceros, **comprobado con Excel de
escritorio** (8-11-2026, Microsoft 365, por COM). Una copia cuyas fórmulas usan
otro libro no se abría, ni reparándola: openpyxl no sabe guardar los vínculos como
los escribe Excel 365, y la revisión del 7-11 además los quitaba. Ahora la copia
los lleva tal como venían (`servicios/vinculos_externos.py`) y Excel la abre con
su valor, también un archivo separado. Y al elegir en el desplegable (Alt+↓) una
opción que parece fórmula (`=WEBSERVICE(…)`, `=1+1`, `#N/A`, `+1`, `@SUMA(A1)`),
queda como texto: ninguna se calcula. Sin revisar sigue el lector de Excel
(calamine): va compilado. Y la estimación de celdas del tope es cota superior
para los libros medidos, no para cualquiera: un libro hecho a mano con celdas sin
referencia (`<c/>`) daría unas 4 veces más celdas que la estimación, y no cuenta
los textos compartidos, las notas clásicas ni las cachés de tablas dinámicas.

De [instalarla como aplicación](#4-instalarla-como-aplicación-opcional-en-cada-pc)
(22-11-2026), **comprobado en el PC** con la aplicación en `localhost`: el
manifiesto se sirve con su tipo y `no-cache`, se pide con credenciales, la CSP lo
deja cargar, los dos íconos tienen el tamaño que dicen y Edge (sin ventana, por su
protocolo de depuración) lo encuentra y lo lee sin errores. **Sin probar**: el
clic en «Instalar» de un Edge o un Chrome de verdad, la instalación por la red
local con el certificado de la oficina y por el túnel con Access delante (el
manifiesto se pide con la cookie de Access; sin ella, Cloudflare lo mandaría a su
puerta).

### Probar en un PC con Linux, sin servicio

Para usarla uno mismo en una PC con Linux (o probarla en la Raspberry sin
instalar el servicio), está el equivalente de `iniciar.bat`, sin `sudo`:

```bash
bash scripts/iniciar.sh
```

Prepara su propio entorno de Python la primera vez (con internet), arranca en un
puerto al azar y sólo para ese equipo (`http://127.0.0.1:…`), sin usuarios. No
sustituye al servicio de la oficina, y lo dice al arrancar. Usa la interfaz que
trae el `.zip`; sólo la reconstruye (si hay npm) cuando se cambia su código
después de descomprimir.

---

## Acceso desde fuera (Cloudflare)

Para entrar desde casa o desde otra sede, la Raspberry de la oficina puede abrir un
**túnel** hacia Cloudflare. Quien está fuera abre `https://cruce.sudominio.com`,
escribe su correo, recibe un **código de un solo uso** (sólo si su correo está en
la lista de permitidos) y después entra con su usuario y su contraseña de la
aplicación, como en la oficina. Son dos puertas: la de Cloudflare y la de la
aplicación.

```
PC fuera ──https──▶ Cloudflare: el código por correo ──▶ túnel ──▶ Raspberry: aplicación
PC oficina ──https (red de la oficina)──▶ Raspberry: Caddy ──▶ aplicación
```

Es **opcional**: lo pregunta el instalador (paso 6) y, si no se pide, la
Raspberry queda como en [Servidor en la Raspberry](#servidor-en-la-raspberry).
Si en la misma Raspberry va otro proyecto con su propio túnel, los dos comparten ese túnel: véase
[Una Pi con varios proyectos](#una-pi-con-varios-proyectos).

### Qué es y qué no

* **Los datos no se guardan fuera.** Los archivos, los resultados, la base de
  usuarios y el registro de actividad siguen en el disco de la Raspberry. Al
  subir y descargar, los archivos **pasan** por Cloudflare: viajan cifrados hasta
  Cloudflare, y Cloudflare los reenvía a la Raspberry sin guardarlos (su caché
  queda anulada dos veces, en el panel y en la aplicación).
* **Con la Raspberry apagada, o sin internet en la oficina, desde fuera no
  funciona.** Desde la oficina sí: si cae internet, se sigue trabajando por la red
  local.
* **No se abre ningún puerto en el router.** Es la Raspberry la que llama hacia
  fuera y mantiene la conexión.
* **No cuesta nada**: el plan gratuito de Cloudflare Zero Trust admite hasta 50
  personas, y el túnel es gratuito.
* **Hace falta un dominio en Cloudflare** (por ejemplo `sudominio.com`). La
  aplicación se publica en un nombre dentro de él; aquí, `cruce.sudominio.com`.
* El tope de cada archivo subido baja a **95 MB** (también desde la oficina):
  Cloudflare no deja pasar nada de más de 100 MB.
* Una operación que tarde más de **100 segundos** en responder, Cloudflare la
  corta. Las largas ya van en segundo plano; la más probable que pase de ahí es
  aplicar una consolidación sobre un base muy grande (véase
  [Rendimiento](#las-descargas-más-grandes-y-aplicar)). Subir y leer un `.xlsx`
  muy grande y el informe de la consolidación no se han medido en la Pi.
* Si el cortafuegos de la oficina limita lo que sale a internet, TI tiene que
  dejar salir a `pkg.cloudflare.com` por https (para instalar y actualizar
  `cloudflared`) y las conexiones del túnel hacia Cloudflare (puerto 7844, según
  la documentación de Cloudflare). **Por UDP**: el túnel lleva `--post-quantum`
  (intercambio de claves híbrido poscuántico, X25519MLKEM768), que sólo funciona
  sobre QUIC, así que no se pasa a HTTP/2 por TCP si el UDP está cerrado: no conecta.
  Si una red no deja salir UDP y no se puede cambiar, hay que quitar `--post-quantum`
  con un añadido (`sudo systemctl edit cruce-fuzzy-tunel`: una línea `ExecStart=`
  vacía y debajo la orden de la unidad sin esa opción), que `actualizar.sh` no pisa.
  Así se pierde el poscuántico en ese tramo.

### 1. Crear el túnel (en el panel de Cloudflare)

Los nombres de las pantallas son los del panel de Cloudflare, en inglés, tal como
los da su documentación en noviembre de 2026. Cloudflare los cambia de vez en
cuando: si no encuentra uno, búsquelo por su nombre con el buscador del panel.

1. **El túnel y su token.** En **Networking → Tunnels**, dé clic en **Create a tunnel**,
   póngale de nombre `cruce-oficina` y créelo. Al elegir el sistema, el panel
   muestra una orden de instalación, que acaba en una línea larga de letras y
   números (`cloudflared service install eyJ…`): eso último es el **token**.
   Cópiela entera, **pero no la ejecute**: la instala el instalador de la
   aplicación, a su manera (el token queda guardado sólo para el administrador de
   la Raspberry). Puede cerrar esa pantalla: el túnel saldrá como conectado
   cuando el instalador lo ponga en marcha.

   **El token es una contraseña**: quien lo tenga puede hacerse pasar por la
   Raspberry. No lo mande por correo ni lo deje en un archivo; si se filtra,
   cámbielo ([Cambiar el token o quitar el túnel](#cambiar-el-token-o-quitar-el-túnel)).

### 2. Instalar (en la Raspberry)

Con la orden copiada, desde la carpeta del `.zip` (también si la aplicación ya
estaba instalada: repetir el instalador es seguro):

```bash
sudo bash scripts/instalar.sh
```

En el **paso 6** pregunta:

* «¿Quiere poder entrar desde fuera de la oficina con Cloudflare? [s/N]»: conteste
  `s`.
* El nombre con el que se entrará desde fuera: `cruce.sudominio.com`. Si se
  escribe con `https://`, con mayúsculas o con la barra del final, lo arregla; con
  un puerto o con espacios, lo rechaza y lo pide otra vez.
* El token: pegue la orden entera del panel y presione Intro. **No se ve nada al
  pegarla**, a propósito. Si ya había uno guardado, antes pregunta si sustituirlo
  (por defecto, no).

Después instala `cloudflared` desde el repositorio oficial de Cloudflare y las
**actualizaciones automáticas**: cada día, las de seguridad de Debian y las de
`cloudflared`, y si alguna lo necesita, un reinicio **a las 04:00**. Quien esté
trabajando a esa hora pierde el trabajo a medias (como al reiniciar cualquier
servidor); los usuarios, el registro y las copias no se pierden, y todo arranca
solo.

En el **paso 7** agrega el nombre de fuera a los ajustes (si se cambió, quita el
anterior), baja el tope de subida a 95 MB (si los ajustes ya existían, lo pregunta:
[S/n]), amplía los búferes de red que pide `cloudflared`
(`/etc/sysctl.d/60-cruce-fuzzy-tunel.conf`) y pone en marcha el túnel. Después espera
hasta 30 segundos a que **conecte** con Cloudflare y lo dice: «Túnel de Cloudflare
conectado.» o, si no conecta, un aviso («El túnel no logró conectarse con Cloudflare…»).
No conectar no hace fallar la instalación (la oficina no depende del túnel); lo normal
es que el token no sea el de este túnel o que el cortafuegos no deje salir al puerto
7844, y el aviso dice cómo mirar el registro.
El **paso 10** recuerda lo que falta en el panel: **hasta terminarlo, no dé la
dirección a nadie.**

Si al instalar `cloudflared` dice que no llega a `pkg.cloudflare.com`, casi
siempre es el cortafuegos de la oficina: el mensaje dice cómo comprobarlo. Si la
versión instalada es anterior al acceso desde fuera, el paso 6 se salta y lo dice:
primero `sudo bash scripts/actualizar.sh` y después otra vez `sudo bash scripts/instalar.sh`.

### 3. Terminar en el panel de Cloudflare

2. **La aplicación de Access (la puerta del código).** Primero el método: en
   **Zero Trust → Integrations → Identity providers**, **Add new identity
   provider** → **One-time PIN**. Después, en **Zero Trust → Access controls →
   Applications**, **Create new application** → **Self-hosted and private**:
   * **Add public hostname**: el subdominio `cruce` y su dominio.
   * La política: acción **Allow**, regla **Include**, selector **Emails**, con
     los correos de las personas que pueden entrar, uno a uno. No ponga
     «Everyone» ni un dominio de correo entero.
   * Los métodos de entrada: **sólo One-time PIN** (desmarque los demás). Puede
     activar **Apply instant authentication**, que lleva directo al código.
   * **Session Duration**: **24 hours**. Cada día se pide un código nuevo. Si
     quiere que desde fuera tampoco se pida cada día (como «Confiar en este
     navegador» dentro de la aplicación), puede subirla a **1 week**; tenga en
     cuenta que alarga la puerta de Cloudflare para cualquier navegador que haya
     pasado por ella, marque o no la casilla. Es decisión de quien administra.
   * Cree la aplicación. Ábrala otra vez y anote su **Application Audience
     (AUD) Tag**, y en los ajustes de Zero Trust, el **nombre del equipo** (lo que
     va delante de `.cloudflareaccess.com`): hacen falta en el paso siguiente.

   Se hace antes que el nombre público, como aconseja Cloudflare: así nada queda
   publicado sin la puerta delante.
3. **El nombre público del túnel, con el doble cerrojo.** En **Networking →
   Tunnels**, abra `cruce-oficina` → pestaña **Routes** → **Add route** →
   **Published application**:
   * Subdominio `cruce`, su dominio, y en **Service URL** exactamente
     `http://127.0.0.1:8000` (con `http`, sin la «s»: es la aplicación dentro de
     la Raspberry). **Ningún otro nombre** hacia la aplicación (en un túnel
     compartido con otro proyecto, los nombres de ése van a su propio servicio).
   * En **Additional application settings → Access**, active **Protect with
     Access** (en paneles anteriores, «Enforce Access JSON Web Token (JWT)
     validation») con el nombre del equipo y el AUD tag del paso anterior. Así,
     aunque la aplicación de Access se borre o se cambie por error, el túnel
     rechaza a quien no haya pasado por el código.
4. **Que Cloudflare no guarde nada.** En el dominio, **Caching → Cache Rules →
   Create rule**: de nombre «cruce sin caché»; **Custom filter expression**,
   **Hostname** **equals** `cruce.sudominio.com`; en **Cache eligibility**,
   **Bypass cache**; **Deploy**. Sin esta regla, Cloudflare guarda por defecto los
   `.xlsx`, `.csv` y `.zip` que pasan por él.
5. **Apagar lo que copia o reescribe páginas**, en el dominio: **Always Online**
   (guarda copias de las páginas), **Rocket Loader** y **Email Address
   Obfuscation** (reescriben la página). Búsquelos por su nombre en el panel. Si
   el dominio tiene otra web que los necesite, apáguelos sólo para
   `cruce.sudominio.com` con una regla de configuración.

   Y la **analítica de Cloudflare (RUM)**: en una zona gratuita viene activada en
   modo automático aunque **Web Analytics** no tenga ningún sitio, y mete en cada
   página un script suyo (`static.cloudflareinsights.com/beacon.min.js`, con
   `"spa":2`: apunta cada pantalla). En **Web Analytics → Mediciones de usuarios
   reales (RUM)**, dé clic en **«Desactivar completamente»** (no «Habilitar
   globalmente» ni «Excluir UE»). Para comprobarlo, con la sesión abierta, abra
   `view-source:https://cruce.sudominio.com/` y busque `cloudflareinsights`: no
   debe aparecer. Pasó en la primera instalación real (7-11-2026): sin apagarlo,
   el script estaba al final de la página.

   Además, la aplicación manda una **política de contenido** (CSP) que sólo deja
   ejecutar sus propios scripts: si una de estas opciones se vuelve a encender por
   error, el navegador no ejecuta lo que Cloudflare meta en la página (en F12 →
   Consola sale «violates the following Content Security Policy directive»). Es un
   segundo cerrojo; apagarlas en el panel sigue haciendo falta.
6. **El aviso si el túnel se cae.** En **Notifications**, agregue **Tunnel Health
   Alert**, por correo, a quien administre la Raspberry. Llega cuando el túnel
   deja de estar sano: la Raspberry se apaga, pierde internet o el token deja de ser válido.

### Comprobarlo y uso diario

En la Raspberry, `sudo bash scripts/comprobar.sh` hace tres comprobaciones más cuando hay
túnel:

* que el túnel esté en marcha (`cruce-fuzzy-tunel`) **y conectado** con Cloudflare.
  «En marcha» no es «conectado»: con un token que Cloudflare rechaza (o sin salida al
  puerto 7844), `cloudflared` sigue vivo reintentando y `systemctl status` lo da por
  bueno (`active (running)`). Por eso se pregunta a `cloudflared` (en
  `http://127.0.0.1:20250/ready`, sólo desde la propia Raspberry; no es el puerto de
  serie de `cloudflared`, que podría tomar el conector de otro proyecto, y se comprueba
  que quien responde es el nuestro), que responde bien sólo con alguna conexión con
  Cloudflare; si no, sale `[MAL] El túnel no logró conectarse
  con Cloudflare…`. Con una versión instalada de antes (sin esa dirección), sale una
  nota que pide actualizar;
* que `https://cruce.sudominio.com` **pida el código** de Cloudflare. Si responde
  sin pedirlo, sale `[MAL] PELIGRO…`: la puerta no está delante y cualquiera en
  internet llega a la pantalla de entrar. Revise el paso 2 del panel cuanto antes;
* que la hora esté sincronizada: con el reloj desfasado, Cloudflare rechazaría
  las entradas.

| Para | Orden |
|---|---|
| Ver si el túnel está en marcha (no si conecta: para eso, `comprobar.sh`) | `sudo systemctl status cruce-fuzzy-tunel` |
| Su registro (sólo avisos y errores) | `sudo journalctl -u cruce-fuzzy-tunel -n 50` |
| Reiniciarlo | `sudo systemctl restart cruce-fuzzy-tunel` |

Para dar acceso desde fuera a alguien más, agregue su correo a la política de la
aplicación de Access (y, como siempre, dele de alta en la aplicación). Para
quitárselo, quite su correo; su usuario de la aplicación es otra cosa.

### Comprobarlo desde fuera la primera vez

Desde fuera de la oficina (por ejemplo, una laptop con los datos del celular):

* [ ] `sudo bash scripts/comprobar.sh` en la Raspberry: las líneas del túnel, `[bien]`.
* [ ] `https://cruce.sudominio.com` pide el correo; con uno permitido llega el
  código, y con otro, no.
* [ ] Con el código, la pantalla de entrar de la aplicación; se entra con el
  usuario y se trabaja como en la oficina (un cruce, una descarga).
* [ ] Un archivo de más de 95 MB se rechaza al elegirlo, sin enviarlo.
* [ ] En el navegador (F12 → Red, con «Keep log» y `descargas` en el filtro), una
  descarga lleva `cf-cache-status` `BYPASS` o `DYNAMIC`, nunca `HIT`. Con el botón
  «Descargar» no aparece en la lista (es un enlace: Chrome la pasa a su gestor de
  descargas); sí con «Terminar y borrar» → «Descargar y terminar», que la pide con
  `fetch`. Comprobado el 7-11-2026: un `.xlsx` de Limpiar salió `DYNAMIC` y `no-store`.
* [ ] En la pantalla **Actividad**, la entrada de fuera lleva la IP pública de
  quien entró, no la de la Raspberry.
* [ ] Con la aplicación parada (`sudo systemctl stop cruce-fuzzy`), desde fuera
  sale «El servidor de la oficina no responde…»; arránquela otra vez
  (`sudo systemctl start cruce-fuzzy`). **Sin recargar**: con la aplicación ya
  abierta, dé clic en algo dentro de ella. Si se recarga la página, la sirve la propia
  aplicación, y en su lugar sale la página de Cloudflare «Bad gateway, Error code
  502» («Host Error»), que también es correcta.
* [ ] Con el túnel parado (`sudo systemctl stop cruce-fuzzy-tunel`) llega el
  correo de «Tunnel health»; arránquelo otra vez (`sudo systemctl start
  cruce-fuzzy-tunel`).
* [ ] Reiniciar la Raspberry (`sudo reboot`): el túnel vuelve solo.

### Cambiar el token o quitar el túnel

**Cambiar el token** (porque se filtró, o se revocó en el panel): saque uno nuevo
en el panel y vuelva a ejecutar `sudo bash scripts/instalar.sh`. En el paso 6 conteste `s`
al túnel, Intro al nombre, `s` a «¿Sustituir el token del túnel ya guardado?» y
pegue el nuevo. El túnel se reinicia con él.

**Cambiar el nombre de fuera**: lo mismo, con el nombre nuevo (y en el panel, la
aplicación de Access, la ruta del túnel y la regla de caché). El instalador quita
el nombre anterior de `CRUCE_HOSTS_PERMITIDOS` y pone el nuevo.

**Quitar el túnel**: contestar «no» en el instalador no quita nada (al final lo
recuerda, con estas órdenes). Se apaga y se borran la unidad, el token y el nombre de
fuera así:

```bash
sudo systemctl disable --now cruce-fuzzy-tunel
sudo rm /etc/systemd/system/cruce-fuzzy-tunel.service && sudo systemctl daemon-reload
sudo rm /etc/cruce_fuzzy/tunel.token
sudo rm /etc/cruce_fuzzy/tunel.dominio
```

Borrar la unidad importa si otro proyecto de la Raspberry pone después su propio
conector: si la encuentra, puede creer que ya hay un túnel (el de CRUCE_FUZZY) y no
poner el suyo.

**Si otro proyecto de la Raspberry usa este túnel** (agregó su dirección al de
CRUCE_FUZZY; véase [Una Pi con varios proyectos](#una-pi-con-varios-proyectos)),
apagarlo lo deja también a él sin acceso desde fuera: hable antes con quien lo
mantiene. Con el túnel compartido de otro proyecto, no hay nada que apagar aquí:
basta con borrar `tunel.dominio` y quitar la dirección de CRUCE_FUZZY en el panel.

Sin el token, `actualizar.sh` deja de mirar el túnel. `comprobar.sh` también, si se
borró `tunel.dominio`; si el nombre de fuera sigue guardado sin ningún túnel, lo marca
con `[MAL]` (no se puede entrar desde fuera) y dice que se borre si fue a propósito. Después,
en el panel, borre el túnel y la aplicación de Access. Si quiere volver al tope de
100 MB, cámbielo en los ajustes y repita `sudo bash scripts/instalar.sh`
([Cambiar ajustes](#cambiar-ajustes)). `cloudflared`, las actualizaciones
automáticas y los búferes de red (`/etc/sysctl.d/60-cruce-fuzzy-tunel.conf`) se
quedan instalados; no molestan.

### Una Pi con varios proyectos

En la misma Raspberry puede ir otro proyecto que también entre desde fuera con
Cloudflare (otro proyecto con su propio conector). Lo decidido es **un solo túnel por Raspberry, con
una dirección pública por proyecto**, y cada proyecto con su propia aplicación de
Access: dos conectores en la misma máquina no hacen falta y se estorbarían.

* **Si el otro proyecto se instaló antes**, el instalador de CRUCE_FUZZY lo ve en el
  paso 6 (una unidad de systemd **activada o en marcha**, como `cloudflared.service`,
  que lanza `cloudflared … tunnel` o lleva `--token`; una que sobró desactivada y
  parada no cuenta) y dice cuál es y si está en marcha: **no pide token, no instala
  otro conector y no toca el del otro proyecto**. Sí guarda el nombre de fuera, lo agrega
  a los ajustes y baja el tope a 95 MB. Al final dice qué falta en el panel, en el
  **túnel que ya existe**:
  1. una aplicación de Access para `cruce.sudominio.com` (la de CRUCE_FUZZY,
     aparte de la del otro proyecto), con sus correos y «One-time PIN»;
  2. en ese túnel, **Add route → Published application**: `cruce.sudominio.com`
     hacia `http://127.0.0.1:8000`, con **Protect with Access** y el AUD tag de
     esa aplicación;
  3. la regla de caché «Bypass» para `cruce.sudominio.com`, y lo demás de
     [Terminar en el panel de Cloudflare](#3-terminar-en-el-panel-de-cloudflare).

  Si el túnel del otro proyecto se gestiona en local (su orden es `cloudflared
  --config … tunnel run`, sin token), no se configura en el panel: la dirección se
  agrega como una regla más en su `config.yml`.
* **El registro del conector ajeno.** Las peticiones de CRUCE_FUZZY pasan por ese
  conector, y sus direcciones llevan el identificador de la sesión de trabajo. A nivel
  `info` (el de serie; lo que deja `cloudflared service install`) `cloudflared` las
  escribe en su registro, y la regla de CRUCE_FUZZY es que los registros lleven
  metadatos, nunca datos. Si su orden (o `TUNNEL_LOGLEVEL`) no lo baja a `warn`,
  `error` o `fatal`, el instalador lo avisa y `comprobar.sh` lo marca con `[MAL]`: pida
  a quien mantiene el otro proyecto que agregue `--loglevel warn` a su `ExecStart` (por
  ejemplo, con `sudo systemctl edit`). Lo que diga un `config.yml` no se ve desde aquí.
* **Si CRUCE_FUZZY se instaló antes**, el otro proyecto debería hacer lo mismo:
  agregar su dirección al túnel `cruce-oficina` en el panel, sin otro conector.
* **El repositorio de `cloudflared`** se comparte: si el otro proyecto ya puso su
  lista de `pkg.cloudflare.com` (una línea activa en un `.list` o `.sources`), el
  instalador no escribe otra (dos listas con distinta clave hacen fallar
  `apt-get update`). La clave va en la misma ruta
  (`/usr/share/keyrings/cloudflare-main.gpg`). Si aun así conviven la de CRUCE_FUZZY
  y otra con distinta clave, el instalador lo dice y cuál quitar.
* **`comprobar.sh`**, sin token propio pero con el nombre de fuera guardado, dice qué
  unidad sirve el túnel y si está en marcha (y su registro, arriba), y comprueba que
  `https://cruce.sudominio.com` redirija a Access: eso prueba el túnel del otro
  proyecto de punta a punta. Si conecta o no lo mira el otro proyecto. Si el conector
  ajeno desaparece, lo marca con `[MAL]`: desde fuera ya no se entra.
* Si ya tenía el túnel propio de CRUCE_FUZZY y después llega el del otro proyecto,
  al repetir el instalador avisa de que el propio sobra; quítelo como en
  [Cambiar el token o quitar el túnel](#cambiar-el-token-o-quitar-el-túnel) cuando la
  dirección funcione por el compartido.

### Qué ve Cloudflare y qué no

**Ve:**

* quién pasó por la puerta (su correo), cuándo y desde qué IP; el plan gratuito
  guarda esos registros 24 horas;
* lo que pasa por el túnel mientras lo reenvía (los archivos que se suben y se
  descargan), sin guardarlo.

**No ve:**

* nada de lo que se hace desde la oficina, que no pasa por Cloudflare;
* nada guardado: ni los archivos, ni los resultados, ni la base de usuarios, ni el
  registro de actividad, que siguen en la Raspberry.

### Lo que puede pasar

| Situación | Qué se ve desde fuera | Qué hacer |
|---|---|---|
| La Raspberry está apagada | «El servidor de la oficina no responde. Puede estar apagado o sin internet.» Dentro de la oficina tampoco hay aplicación | Encenderla. Arranca sola, con el túnel |
| La oficina se quedó sin internet | El mismo mensaje. Dentro, todo funciona | Esperar a que vuelva |
| La aplicación está parada y el túnel no | El mismo mensaje | `sudo systemctl status cruce-fuzzy` y `sudo bash scripts/comprobar.sh` |
| El correo no está entre los permitidos | Cloudflare no envía el código; nada llega a la Raspberry | Agregar el correo a la política de Access, si debe entrar |
| Pasaron las 24 horas de Cloudflare | «Su acceso por internet caducó. Recargue la página para pedir un código nuevo; su trabajo se conserva.» | Recargar la página y pedir el código. Un trabajo que estuviera en marcha sigue en el servidor |
| Una operación tarda más de 100 segundos (lo normal, aplicar una consolidación muy grande) | «La operación tardó demasiado para la conexión por internet y se cortó. Puede haber terminado en el servidor: recargue la página y compruebe el resultado antes de repetirla.» | Recargar y mirar si se hizo antes de repetirla. Si pasa a menudo, hacerlo desde la oficina |
| Un archivo de más de 95 MB | «El archivo pasa del máximo de 95 MB.», antes de enviarlo | Partirlo en archivos más pequeños |
| El token del túnel no es válido o se revocó | El mismo mensaje de «no responde»; el túnel no llega a conectar, aunque `systemctl status` diga «active (running)» | `sudo bash scripts/comprobar.sh` lo dice («El túnel no logró conectarse con Cloudflare…»); cambiar el token con `instalar.sh` |
| El cortafuegos de la oficina no deja salir al puerto 7844 (UDP: con `--post-quantum` el túnel no cae a TCP) | El mismo mensaje de «no responde» | `comprobar.sh` lo dice igual; pedir a TI que deje salir las conexiones del túnel por UDP |
| La puerta no está delante (la aplicación de Access se borró o se cambió) | La pantalla de entrar de la aplicación, sin código. El doble cerrojo del túnel debería impedirlo | `comprobar.sh` lo marca como `PELIGRO`. Revisar el paso 2 del panel enseguida |

### Recomendaciones de equipo

No hacen falta para funcionar, pero con el acceso desde fuera la Raspberry tiene
que estar siempre en marcha:

* **Arrancar desde un disco SSD** (por USB o NVMe) en vez de la tarjeta: dura más
  y es más rápido con los archivos de trabajo.
* **Un no-break pequeño** (una batería para cortes de luz). Sin él, la Raspberry
  arranca sola al volver la luz, pero un corte a mitad de una escritura puede
  dañar el disco.
* **Sacar las copias diarias de la base de la Raspberry**: viven en el mismo disco
  que la base. Cada día a otra PC, como en [Sacar las copias de la base a otra
  PC](#sacar-las-copias-de-la-base-a-otra-pc), o de vez en cuando a una memoria
  USB que se quede en otro sitio. Por
  ejemplo, con la memoria montada en `/media/usb`:
  `sudo cp /var/lib/cruce_fuzzy/respaldos/usuarios-*.sqlite3 /media/usb/`. Llevan
  los hashes de las contraseñas: guárdela con el mismo cuidado.

---

## Seguridad y tratamiento de los datos

* Los archivos se guardan en un **directorio por sesión**, con un identificador
  aleatorio de 256 bits. El identificador se valida antes de usarse para
  construir cualquier ruta.
* **Ningún nombre de archivo procede del usuario.** Dentro del directorio sólo
  se escriben nombres generados por la aplicación (`a.csv`, `a.parquet`,
  `resultado_<id>.xlsx`). El nombre original se guarda saneado y sólo se usa
  para mostrarlo y para proponer el nombre de la descarga.
* El **límite de tamaño** se aplica contando los bytes según llegan, sin confiar
  en lo que declare el cliente. En los `.xlsx` se comprueba además el tamaño ya
  descomprimido, que un zip puede multiplicar. Las **columnas** también tienen
  tope (`CRUCE_MAX_COLUMNAS_ARCHIVO`, 16 384): en un CSV se cuentan en la primera
  fila antes de leerlo, porque un archivo pequeño con una cabecera `a,a,a,…`
  tendría cientos de miles de columnas y ocuparía el servidor. Y en un `.xlsx`, lo
  que **ocupa la hoja** (`CRUCE_MAX_AREA_HOJA_EXCEL`): un libro de unos KB con una
  celda en la última fila y columna de Excel hacía que el lector pidiera 512 GB y
  tumbara el servidor; se mira en el archivo antes de leerlo. El lector de Excel se
  probó con 17 libros dañados o hechos a mano (9-11-2026): todos dan un error en
  español y el servidor sigue en pie.
* Una **subida que falla** (no se puede leer, no se pudo apuntar en el registro
  de actividad o se cortó a mitad) no deja nada en el servidor, tampoco en Unir
  ni en los devueltos de Consolidar.
* El **formato se valida por el contenido real** (firma binaria), no por la
  extensión; si se contradicen, se rechaza.
* Al consolidar y al limpiar, **nunca se escribe sobre el archivo que subió el
  usuario**: se genera una copia con los cambios. Y antes de escribir se comprueba que las
  cabeceras del libro siguen siendo las que se leyeron; si no, no se escribe.
* Los **registros del servidor no contienen datos**, sólo metadatos (número de
  filas, columnas, milisegundos), ni nombres de archivo ni de usuario. El
  identificador de sesión se depura del registro de accesos, y los errores de las
  bibliotecas se depuran de rutas del sistema antes de salir. De un error inesperado
  se apunta la clase y las líneas del código por las que pasó, no su texto.
* El [registro de actividad](#registro-de-actividad) sí guarda quién, desde qué
  equipo y con qué archivo (por su nombre), porque sirve para rendir cuentas;
  nunca un valor de celda ni un nombre de columna. Vive en la base de usuarios,
  sólo lo leen los administradores, nadie lo puede cambiar desde la aplicación y
  una manipulación directa de la base se detecta.
* Las celdas de texto que empiezan por `=`, `+`, `-`, `@`, tabulador o retorno
  de carro se prefijan con un apóstrofo para que una hoja de cálculo no las
  interprete como fórmulas. Los números con signo (`-1234,56`) se respetan.
* **Los libros que suben otras personas se tratan con desconfianza.** Las copias
  con formato tienen un tope de celdas que cuenta el libro entero, no sólo la hoja
  elegida, estimado por lo que ocupan sus hojas sin descomprimir nada: un libro
  con una primera hoja pequeña y otras enormes ya no puede agotar la memoria del
  servidor. Las copias llevan los vínculos a otros libros tal como venían en el
  original (sin ellos, Excel no abre un libro con fórmulas que los usan), y nunca
  sus macros. Los comentarios con hilo se leen en tiempo lineal y con
  un tope de 32 MB, y la extensión «x14» se convierte en objetos, no se copia
  como texto.
* **Poner reglas de captura** no deja meter nada en las fórmulas: las comillas
  se duplican, los nombres de columna no entran (sólo su letra) y las opciones de
  las listas van en celdas, no en la fórmula. Los textos que van al libro se
  rechazan si llevan un carácter que Excel no admite (suele colarse al pegar desde
  Word), con un mensaje que no repite el texto, y su longitud se cuenta como la
  cuenta Excel. Una opción que parece fórmula (`=…`, `#N/A`, `+1`) se guarda como
  texto.
* **Los datos se borran** al dar clic en «Terminar y borrar», al caducar la
  sesión, y al parar el servicio. El archivo de resultado se borra en cuanto se
  entrega.
* El **número de sesiones simultáneas está topado**, entre todos
  (`CRUCE_MAX_SESIONES_SIMULTANEAS`, 20) y, con el control de usuarios activado,
  por persona (`CRUCE_MAX_SESIONES_POR_PERSONA`, 10), para que nadie ocupe solo
  todas las del servidor. Eso acota el disco que puede llegar a ocupar el
  servicio: dos archivos por sesión en un cruce (con los valores por defecto,
  20 × 2 × 100 MB, 4 GB), pero hasta `CRUCE_MAX_APORTACIONES` + 1 (51) en Unir y
  en Consolidar, cada uno de hasta `CRUCE_TAMANO_MAXIMO_MB`, más sus Parquet
  (bastante menores que el original) y las descargas que se generan. Esa cota
  teórica es grande; en la práctica la pone antes el disco de la máquina. Antes
  de rechazar una sesión nueva se liberan las caducadas, para que una sesión
  abandonada no deje fuera a nadie.
* **Autenticación**: opcional, apagada por defecto. Con
  `CRUCE_AUTENTICACION_ACTIVADA` pide usuario y contraseña (véase
  [Servidor con usuarios](#servidor-con-usuarios)): las contraseñas se guardan con
  scrypt, la entrada es una cookie `HttpOnly` y `SameSite=Strict` cuyo código no
  se guarda (sólo su huella), caduca por inactividad y cada sesión de trabajo es
  de quien la creó. Los intentos fallidos se cuentan por usuario y equipo (5
  bloquean ese usuario sólo en ese equipo) y por equipo con cualquier usuario (20
  bloquean el equipo), guardados como HMAC, sin el nombre tecleado ni la IP en
  claro. El punto de control es la función `verificar_acceso` de
  [`backend/rutas/dependencias.py`](backend/rutas/dependencias.py), que se
  inyecta una sola vez sobre todas las rutas; una prueba recorre todas las de
  `/api` para comprobar que ninguna se lo salta. Además, sin entrar, cualquier
  dirección de `/api` (salvo entrar y la salud) responde 401 exista o no, para
  que no se puedan descubrir las rutas probando; y ninguna respuesta de la API
  (ni las descargas, ni los errores) se guarda en caché (`Cache-Control:
  no-store`), tampoco en la de Cloudflare.

> **No exponga este servicio a una red no controlada.** Con el control de
> usuarios apagado, cualquiera que alcance el puerto puede subir archivos y
> consumir CPU y disco. Incluso con él activado y el HTTPS de la
> [Raspberry](#servidor-en-la-raspberry), está pensado para la red interna de la
> oficina. Para entrar desde fuera, la única forma prevista es el
> [túnel de Cloudflare con su puerta del código](#acceso-desde-fuera-cloudflare),
> nunca abrir un puerto del router hacia la Raspberry.

---

## Desarrollo

El entorno de desarrollo necesita la tercera lista, que agrega pytest, ruff y
mypy sobre las versiones bloqueadas:

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

Desde `backend/`:

```powershell
.venv\Scripts\python.exe -m pytest
```

```powershell
.venv\Scripts\python.exe -m ruff check . ; .venv\Scripts\python.exe -m ruff format .
```

```powershell
.venv\Scripts\python.exe -m mypy .
```

```powershell
.venv\Scripts\python.exe tests\benchmark.py
```

Desde `frontend/`:

```powershell
npm run verificar
```

```powershell
npm run probar
```

Las pruebas tratan cualquier aviso de obsolescencia de las dependencias como un
error: es la forma de enterarse al actualizar y no meses después.

### Las pruebas de la interfaz

`npm run probar` construye la interfaz y la usa como una persona, con Playwright y el Edge
que ya trae Windows (`frontend/pruebas/`). Necesita `backend\.venv`. Levanta dos servidores de
verdad en los puertos 8123 y 8124, uno de ellos con usuarios, con carpetas que se tiran en
`node_modules\.pruebas`: nunca toca `backend\datos`. Son 154 pruebas:

| Carpeta | Qué comprueba |
|---|---|
| `pantallas/tareas.spec.ts` | Las nueve tareas, de cargar el archivo a leer lo que se descarga. Se recorren también a 375 px, el ancho de un celular: en cada paso, que nada se salga |
| `pantallas/trabajo.spec.ts` | Recargar conserva el resultado; un ajuste lo descarta; una configuración guardada deja la tarea igual; terminar sin descargar avisa; un archivo dañado y una abreviatura a medias se dicen y dejan seguir |
| `pantallas/consolidar.spec.ts`, `revisar.spec.ts` | Que la base ya aplicada se descargue también tras cargar más devueltos, y que cambiar de archivo en Revisar pregunte antes de tirar lo elegido |
| `pantallas/movimiento.spec.ts` | Que un paso no vuelva a entrar al cambiar algo, y que un diálogo cerrado no deje nada que se pueda usar |
| `usuarios/entrada.spec.ts` | Entrar, contraseña equivocada, salir, y que Usuarios, Actividad y Estado del servidor sean sólo de quien administra; que el estado se actualice solo y se detenga sin uso |
| `logica/estados.spec.ts` | Sin navegador: qué acciones descartan el resultado en cada tarea y cuáles no, y cuándo se puede seguir |
| `logica/consolidar.spec.ts` | Sin navegador: una carga que falló se recuerda, una columna sin origen no deja seguir y elegir un valor de un conflicto lo aplica |
| `logica/coherencia.spec.ts` | Sin navegador: que ninguna pantalla se salga del [ui-kit](docs/convenciones/diseno.md) (valores, botones y campos hechos a mano) y que las nueve tareas tengan contraste de 4,5:1, en claro y en oscuro |

`npm run capturas` guarda una imagen de cada pantalla (claro, oscuro y celular) en
`node_modules\.pruebas\capturas`, para mirarlas tras un cambio de diseño. No comprueba nada.

Las de `pantallas` y `usuarios` fallan además si la página da un error interno, aunque no se vea. No
cubren Safari, Firefox ni lectores de pantalla, ni comparan imágenes. Una sola se corre con
`npx playwright test -g "limpiar columnas"`, y lo que se vio en una falla queda en
`node_modules\.pruebas\fallas`.

### Las pruebas en GitHub

Con cada subida a `main` y en cada propuesta de cambio, GitHub corre la batería en equipos
limpios (`.github/workflows/pruebas.yml`): en Linux ARM con Python 3.13 y las versiones de la
Raspberry, y en Windows con las suyas. También ruff, los tipos, la compilación de la interfaz
las pruebas de la interfaz (en Linux) y las del escritor de Rust, que se compila allí porque `ruedas/` no va en git. Se puede
lanzar a mano desde la pestaña **Actions**.

Avisa, pero no impide subir. No sustituye a los hooks: la lista de lo privado no está en
GitHub, así que allí esa prueba se omite. Los resultados son públicos.

### Qué está cubierto por las pruebas

**2879 pruebas** a diciembre de 2026. La cifra cambia con cada prueba nueva; lo que
importa es el reparto, que dice qué comportamientos están fijados:

| Archivo | | Qué cubre |
|---|---|---|
| `test_api.py` | 92 | Toda la API del cruce, de extremo a extremo (incluidos los cruces dudosos, el mejor candidato, los repetidos y cancelar), más las de seguridad: rutas depuradas, registros sin datos (tampoco los valores de la consulta en el registro de accesos), límites de tamaño; el código exacto de cada identificador malicioso (404 o 422, según dónde se detiene) y que ninguna respuesta de error se guarde en caché (`no-store`, también la del error inesperado); y que si un archivo leído no se puede poner en su sitio (el disco) la ranura siga como estaba, sin mezcla ni restos y con un error en español; y que la salida se genere en segundo plano (202, su progreso y su resultado), que pedir el resultado antes de que termine responda como la copia marcada, que el id de otra clase de tarea no dé un error interno y que la salida se detenga si los archivos cambiaron mientras esperaba en cola; y que, sin enlaces duros, publicar una subida copie fuera del bucle de eventos; que el progreso y el resultado de las seis descargas generadas den 404 con el id de otra clase de tarea (un cruce en marcha, con error o terminado) o de otro trabajo; que el error de una generación conserve su detalle; y que el barrido (y lanzar otra del mismo trabajo) borre las descargas generadas que nadie pidió, nunca una que se está entregando; dos publicaciones a la vez en la misma ranura, que no mezclan archivos; que lanzar otra generación no toque la anterior en cola o en marcha; y que el barrido olvide las generaciones ya sin archivo; una doble falla al publicar, que vacía la ranura; cambiar de hoja con una subida a la vez; y una entrega cortada a mitad (la red o la parada del servidor), que borra igual el archivo; y que el barrido olvide también las generaciones canceladas en cola (pasado el mismo plazo), no las que esperan sin cancelar; y el peso del cruce (ligero por debajo de `ligero_max_comparaciones`, pesado en el umbral) y de su salida (`.csv` siempre ligera, `.xlsx` por sus celdas), y que el cruce toma los núcleos que dice el planificador; y lo de la revisión de seguridad: el tope de sesiones por persona (429 `DEMASIADAS_SESIONES_PROPIAS`; con el control apagado sólo cuenta el de todos) y el de columnas de un CSV (400 `DEMASIADAS_COLUMNAS`, también con una cabecera de más de 256 KB, que se rechaza sin leer el archivo; en el tope, se sube); y que la vista previa no prepare B en cada página, y lo prepare de nuevo si se vuelve a subir; y la columna exacta: los rechazos (una sola, la que ya se compara, una que no existe, sin nada en común) sin dejar nada en cola, su peso y su aviso por las comparaciones previstas, y el motivo de cada fila sin cruce en la vista previa, también si se vuelve a subir un archivo sin esa columna |
| `test_consolidacion.py` | 57 | El motor de consolidación: clave, tipos de cambio, incidencias con su detalle de filas, conflictos, aplicación; y que el informe calculado con polars (sin recorrer cada fila) sea idéntico al de fila a fila, con datos al azar, con y sin borrado y con y sin claves repetidas en el base |
| `test_lectura_archivos.py` | 127 | Codificaciones, delimitadores, Excel de varias hojas, cabeceras duplicadas, archivos corruptos; y `sanear_cabeceras`, que da lo mismo que el algoritmo de antes (casos fijos y al azar) y es lineal con 50 000 nombres iguales; y el tope de columnas (`max_columnas_archivo`): por encima y en el tope, mirado en la cabecera antes de que polars lea nada, una primera fila de más de 256 KB o con un campo enorme que se rechaza, la que termina justo al final de la muestra o un CSV pequeño sin salto que sí se leen, y el mismo tope y mensaje en Excel; y que un `.xlsx` con una cabecera normal se lea una sola vez, con el mismo resultado que leyendo la cabecera aparte en once cabeceras raras (repetidas, vacías, números, verdadero o falso, fechas, horas, errores, «1e3», «nan»); y el tope del área de una hoja (`max_area_hoja_excel`): una celda muy lejos de los datos (escrita como Excel, con prefijo de espacio de nombres y con «r» detrás de otro atributo) se rechaza con `HOJA_DEMASIADO_GRANDE` antes de que el lector la toque, en un proceso aparte por si el lector abortara, y el tope sale del ajuste |
| `test_cruce_fuzzy.py` | 72 | Umbrales, empates, uno a uno, valores vacíos, los cinco algoritmos, el mejor candidato por debajo del umbral; los hilos de cada bloque, que se consultan al empezar cada uno sin cambiar el resultado, `hilos_para_un_bloque` (los núcleos repartidos entre los pesados en marcha, nunca menos de uno) y que sólo cuenta los de la cola pesada; y la columna exacta: el homónimo de la misma fecha aunque otro se parezca más, sin dato, empates y uno a uno dentro del grupo, lo mismo que una comparación fila a fila con datos al azar, cancelar entre bloques y no avisar por cada grupo |
| `test_cruce_varios.py` | 177 | El cruce por varios datos: unir columnas, los pesos, lo que falta, los empates, el uno a uno y la columna exacta, contra una versión de referencia que compara todo con todo, con datos al azar; que el corte no pierda ninguna pareja, que las tandas no pasen de su tope y la previsión |
| `test_api_varias_columnas.py` | 27 | Lo mismo por la API: lo que se rechaza antes de lanzar (columnas repetidas, demasiadas, sin ningún valor), la vista previa con el parecido de cada dato, el filtro de las que no se pudieron comparar enteras y las columnas de la descarga |
| `test_sesiones.py` | 54 | Identificadores, saneado de nombres, caducidad, tope de sesiones, que no se lance una tarea en una sesión ya retirada, que el error genérico de una tarea no nombre otra, que la estimación del tiempo restante cuente desde el inicio de la fase en curso, que avisar varias veces de la misma fase no reinicie ese inicio, el aviso de fin de una tarea (después de publicar su estado, con bien, fallo o cancelado y el código del error; una falla del aviso no cambia la tarea) y el de las sesiones retiradas (borradas o caducadas, fuera del cerrojo; una falla no impide retirarlas), y que la tarea de una sesión retirada acabe cancelada aunque caiga con otro error; y el tope de sesiones por persona: una sola no las ocupa todas, sin dueño no hay tope propio, sus caducadas se barren antes de rechazar, el de todos sigue mandando y el tope sale del ajuste; y que la carpeta de una sesión retirada se borre sin el cerrojo del gestor (al eliminarla, al barrerla, al salir y al pedirla caducada) |
| `test_tareas.py` | 21 | El planificador de dos colas, con trabajos que esperan a una señal: turnos justos (Ana con 5 pesados y Luis con 1: el de Luis entra en cuanto queda libre un hilo, antes que los demás de Ana), una persona sola usa los dos hilos, el orden de lanzamiento de una persona, un ligero que no espera a los pesados, un pesado que nunca entra en el hilo ligero y un ligero que usa un hilo pesado libre; una falla o una `BaseException` que no dejan al dueño sin turno (la tarea queda en error y el hilo sigue), lanzar mientras se cierra (503), cerrar con trabajos en las dos colas y dentro del plazo de la unidad, 200 trabajos que se ejecutan una sola vez cada uno, cada sesión un dueño con el control apagado, «trabajo ligero lento» en el registro con su cifra y sin datos; y las exclusivas: nunca dos a la vez, una exclusiva y un pesado normal sí, una que falla libera el turno, entre ellas la más antigua, y la siguiente la recoge un hilo dormido, también dentro de la misma generación |
| `test_peso.py` | 21 | Los tres umbrales de la spec (por debajo ligero, en el umbral pesado, sin cifra pesado) leídos en cada llamada, la descarga `.csv` siempre ligera y la `.xlsx` por celdas, las celdas de un archivo (sin columnas descritas, sin cifra), la marca de exclusiva (más de 1 000 000 de celdas, y sin cifra) y el tope de celdas de las copias con su mensaje y su código; y la estimación del libro entero (`estimar_libro`): cuenta todas las hojas, no se queda corta (con números y con celdas vacías con formato), dos hojas sobre la misma parte cuentan dos veces, `zipfile` no entrega más que el tamaño declarado, sin zip o dañado da `None`, la estructura demasiado grande se rechaza, la cifra de la copia es la mayor de las dos y el tope con el libro entero y sus mensajes |
| `test_generacion_salida.py` | 82 | Prefijos de columnas, escape de fórmulas, escritura xlsx y csv, el sombreado alterno por grupos (sin perder el formato de las fechas), libros de varias hojas con su tope por hoja; y el CSV limpio: reescrito desde el original con su delimitador, codificación, BOM y final de línea, campos entre comillas, líneas vacías (también tras el BOM, y el final de línea que eligen), escape de fórmulas (sólo en lo que la limpieza cambió), un archivo que no se puede decodificar con su codificación y aborto si no cuadra; y el escritor de Rust (`cruce_xlsx`): equivalencia con xlsxwriter, celda a celda y formato a formato leídas con openpyxl (todos los tipos admitidos, nulos, caracteres de control y emojis, `#N/A`, `=1+1`, varias hojas, hoja sin filas, columna de grupo con nulos; se saltan si la rueda no está instalada), el respaldo con xlsxwriter sin el módulo y con un tipo no admitido (con su aviso una vez por motivo y sin datos), que una falla a mitad no deje ni el archivo ni el parcial, el texto de más de 32 767 caracteres (Rust lo conserva; xlsxwriter perdía el resto de la fila) y que openpyxl reabra lo escrito |
| `test_api_consolidacion.py` | 93 | La API de consolidación, incluidas dos rondas seguidas sobre la misma base, lo ya decidido en rondas anteriores, los devueltos repetidos, deshacer la última, la vista previa de lo que saldría al separar y nombres que Windows pueda descomprimir, y un devuelto subido mientras se aplica, que no se aparta ni se marca como aplicado; y la descarga del base en segundo plano: se detiene si el base cambió mientras esperaba en cola (también aplicando con ella en cola) y sin base da 404 sin lanzar nada; quitar un devuelto mientras se aplica (409; el aplicar termina y deshacer sigue); y que la descarga del base lleve en el nombre la versión que lleva dentro y se detenga si el base cambia mientras se genera; deshacer, cargar otro base o un segundo aplicar mientras se aplica (409), y que la marca se suelte siempre: tras un aplicar sin apunte, uno que falla al escribir, uno cuya espera se corta con el hilo en marcha y uno cuyo hilo no llega a empezar (que ya no escribe si arranca tarde); cambiar la hoja del base o calcular el informe durante un aplicar (409); un aplicar cuyo base o informe cambiaron antes de tomar la marca (`RESULTADO_CADUCADO`, sin escribir); aplicar y deshacer durante la carga de un base (409 con su mensaje); y que la marca se suelte tras un deshacer sin apunte y una carga de base fallida (sin apunte o sin guardar); un devuelto que llega mientras se calcula el informe (no se publica y no se da por aplicado) y aplicar con los devueltos que leyó el informe; que calcular el informe no caduque la descarga del base; y que una doble falla al cargar el base quite también su informe; un devuelto subido justo cuando aplicar aparta los suyos, que no se pierde (se fuerza el intercalado); subir un devuelto durante un deshacer, la carga de otro base o un cambio de hoja (409 con lo que está en curso, sin restos) y durante el informe (se admite); y Separar, que se detiene si el base cambió en cola o mientras separa (`RESULTADO_CADUCADO`, sin el .zip) y sale con el base quieto; y un devuelto rechazado en la segunda comprobación, que deja tras su `ARCHIVO_SUBIDO` otro en fallo con el código como motivo; y separar con reglas de captura por la API (cada archivo lleva las suyas; una columna que no existe y una regla mal formada dan 400, las dos antes de encolar nada); y que la documentación de la API describe las reglas de Separar con su forma; y el peso de la descarga (con formato, una copia: siempre ligera; datos, por sus celdas; sin cifras, pesada) y de separar (por las celdas del libro, exclusiva por encima del umbral), y el tope de celdas de separar (`DEMASIADAS_CELDAS`, «Divida»); y que un devuelto dañado o sin apunte no deje nada en la sesión (ni en la ronda, ni descrito, ni en el disco) y que el tope de devueltos se vuelva a mirar justo antes de añadirlo; y lo de la revisión de los archivos de terceros: el tope de separar cuenta las otras hojas del libro, y «Aplicar» tiene el tope de celdas (por encima, `DEMASIADAS_CELDAS` sin apunte, sin marca y sin cambiar el base; justo en el tope, se aplica), también por las otras hojas del libro; y Separar con reglas que llevan la marca de pendiente, en cada archivo |
| `test_configuraciones.py` | 70 | Configuraciones guardadas: el formato del archivo y sus mensajes (otra versión, también escrita como texto; otra tarea; qué campo falla y su límite; listas en su límite), y el emparejamiento de columnas (igual salvo la forma, ambiguas, parecidas con umbral y margen, nombres hechos sólo de signos); y la tarea «limpiar» (opciones por columna, límites, repetidas, emparejamiento y que un archivo de otra tarea con su sección se rechace); y la tarea «reglas» (ida y vuelta, sin contraseña: una con contraseña se rechaza), su emparejamiento con la columna parecida y la sección `reglas` de Separar, que usa las columnas del base; y las tramas: un archivo de antes, sin ellas, se carga con sus valores por defecto, y con ellas va y vuelve igual; y las columnas exactas del cruce: las dos o ninguna, y un archivo de antes sin ellas |
| `test_api_configuracion.py` | 14 | La API que empareja una configuración con los archivos de la sesión, en las ocho tareas (con las reglas de captura): pendientes, columnas comunes a los devueltos, la parecida que sale como sugerida (en «limpiar»), tamaño máximo y registros sin nombres de columna |
| `test_duplicados.py` | 42 | El motor de duplicados: escritos distinto, la columna exacta (también con fechas en varios formatos y con «S/D» como sin dato), cadenas marcadas «revisar» (sin redondear al alza), vacíos, grupos grandes, numeración estable, nunca una fila consigo misma, memoria acotada con umbral bajo, cadenas largas desordenadas; el orden y las columnas del archivo resultado; los hilos de cada bloque (también al revisar los grupos; las matrices pequeñas, en uno) y el valor por defecto común con el cruce (`todos_los_nucleos`) |
| `test_comparacion.py` | 20 | El motor de comparación: emparejar por clave con sus opciones, añadidas y quitadas, los tres tipos de cambio, fechas y enteros escritos de otra forma que no son cambios, claves vacías y repetidas (fuera de las dos versiones), columnas comunes por la forma del nombre, excluidas, la clave propuesta y las filas que quedan fuera por una clave repetida en la otra versión |
| `test_union.py` | 19 | El motor de unión: emparejar columnas por la forma del nombre y su orden, columnas que faltan (vacías), nombres que chocan dentro de un archivo, las reglas de tipo (y que una columna vacía no fuerce texto), fechas como texto sin microsegundos, la columna de origen (con un nombre libre), mezclas de verdadero o falso u horas con texto, y nombres hechos sólo de signos |
| `test_depuracion.py` | 32 | Qué fila se conserva en cada grupo de duplicados: cada regla, sus empates y las fechas que faltan, las decisiones y las que no valen, un grupo por revisar que no se toca, 200 casos al azar contra una versión fila a fila; y las tablas del archivo depurado y de las quitadas |
| `test_api_depuracion.py` | 29 | Lo mismo por la API: la vista previa con sus cifras, un solo grupo, la lista que no se mueve, otro archivo subido después, las tres descargas (con las fórmulas escapadas y el tope de Excel), y que las de siempre no miren la regla |
| `test_revision_cruce.py` | 42 | Las decisiones a mano sobre un cruce: qué hace cada una, el parecido real (sin redondear al alza, y cero con un vacío), las que no valen, el uno a uno sin importar el orden, y sin decisiones la misma tabla; y los candidatos de una fila: los homónimos por separado, primero el del mismo dato, y la búsqueda por palabras, literal |
| `test_api_revision.py` | 47 | Lo mismo por la API: los conteos y los filtros, las dudosas que no se mueven, una sola fila tras decidir, la columna `REVISION` en `.csv` y `.xlsx` sólo con decisiones (y sin chocar con una propia), los 400 antes de encolar, otro archivo subido después, quién usa ya cada fila de B, y que la búsqueda no llegue a los registros; y que ninguna vista por páginas acepte una posición desmesurada |
| `test_api_union.py` | 23 | La API de unión de extremo a extremo: subir varios, el aviso de repetido, el tope, ordenar (y rechazar un orden que no cuadra), quitar, el plan, el resumen y la vista previa, las descargas de datos y con formato, el rechazo del formato con un CSV primero, el resultado caducado al cambiar el orden, el tope de la copia con formato, una tarea que se detiene si los archivos cambiaron en cola y registros sin datos; y que la descarga de los datos, en segundo plano, se detenga si los archivos cambiaron en cola; y el peso: unir siempre ligero, los datos en `.csv` ligeros y en `.xlsx` por sus celdas, la copia con formato por las celdas del libro y exclusiva por encima del umbral; y que un archivo dañado o sin apunte no deje nada en la sesión y que el tope se vuelva a mirar justo antes de añadirlo; y que el tope con formato cuente las otras hojas del primero |
| `test_api_comparacion.py` | 27 | La API de comparación de extremo a extremo: columnas y clave propuesta, las tres vistas, el informe con sus hojas (sin las vacías), la copia marcada en segundo plano y su rechazo con un CSV, errores (también con el id de la otra clase de tarea), una versión resubida que invalida el resultado, el tope de Excel y registros sin datos; y el informe en segundo plano: se detiene si las versiones cambiaron en cola, y el id de la otra clase de tarea tampoco sirve en el informe; y el peso: comparar siempre ligero, el informe por sus celdas, la copia marcada por las del libro (pesada sin cifras, exclusiva por encima del umbral) y su tope de celdas (`DEMASIADAS_CELDAS`, que remite al informe), que cuenta también las otras hojas del libro |
| `test_api_duplicados.py` | 21 | La API de duplicados de extremo a extremo: vista previa con su filtro, descargas xlsx y csv con el escape de fórmulas, errores con su envoltorio, el tope de filas de Excel y registros sin datos; y que la descarga, en segundo plano, se detenga si el archivo cambió en cola (el tope de Excel llega como error de la tarea); y el peso de la búsqueda (por sus comparaciones) y de la descarga (`.csv` ligera, `.xlsx` por sus celdas), y que la búsqueda toma su parte de los núcleos |
| `test_despliegue.py` | 45 | Despliegue detrás de un proxy: sin `hosts_permitidos` pasa cualquier `Host`; uno ajeno da 400 `HOST_NO_PERMITIDO` con el envoltorio y `no-store` (también antes de la exigencia de entrada); el permitido pasa con puerto y en mayúsculas; un permitido que queda vacío (un IPv6 sin corchetes) no deja pasar un `Host` vacío; `X-Forwarded-Proto: https` cuenta sólo si llega desde 127.0.0.1 (cookie segura y `Origin`: «salir» con la cookie da 204), no desde otra IP; y lo del acceso por Cloudflare: una petición como la del túnel (desde 127.0.0.1, con el nombre de fuera, `https` y un `X-Forwarded-For` con una IP falsa delante) entra con la cookie `Secure`, sale con su `Origin` (204) y no con uno ajeno (403), y `ENTRADA` guarda la IP real, no la falsa; `Cache-Control: no-store` en toda respuesta de `/api` (también una ruta inexistente y las descargas de cada trabajo: el cruce en xlsx y csv, separar, duplicados, comparar, unir, limpiar y consolidar con y sin formato), y fuera de `/api` la caché de la interfaz construida (`/assets/` un año e `immutable`, `index.html` y `tema-inicial.js` con `no-cache` y su `ETag`, un 404 sin marcar); y que ninguna ruta de `/api` redirija (tampoco con barra final en rutas que responden, ni sin la interfaz montada; la guarda de texto mira también `main.py` y `HTTP_307`/`HTTP_308`); y la política de contenido (CSP): los scripts sólo de `/assets/` y `/tema-inicial.js` del origen de la petición (por IP, con puerto y por el nombre de fuera), sin `unsafe` ni `cdn-cgi`, `'self'` con un Host raro (IPv6, con «;», vacío), también en la interfaz y en los errores, no en la documentación, y la interfaz (fuente y construida) sin scripts ni manejadores en línea; y la aplicación instalable desde el navegador: el manifiesto (en la fuente y en la construida) con nombre, `start_url`, ventana propia y los íconos de 192 y 512 que existen y miden lo que dicen, sin service worker; `index.html` que lo enlaza con `crossorigin="use-credentials"` (por el túnel, sin la cookie de Access no se ofrecería instalar) y con `theme-color`; y que se sirve con `application/manifest+json`, `no-cache` y la CSP |
| `test_dependencias.py` | 3 | Que la lista bloqueada de Linux ARM tenga las mismas versiones que la de Windows, difiera sólo en `uvloop` (lo de plataforma) y no lleve marca de orden de bytes ni saltos de línea de Windows |
| `test_scripts.py` | 205 | Que los `.bat` de `scripts/` tengan saltos de línea de Windows y sólo ASCII: con los de Unix, `cmd` pierde la primera letra de cada línea y `iniciar.bat` no arrancaba; y que los `.sh` y las plantillas de `despliegue/` tengan saltos de Unix, sin BOM y con `set -euo pipefail`, sólo los marcadores que sustituye el instalador, Caddy que por http sólo sirva el certificado y redirija lo demás a https sin tocar el `Host`, el servicio y el temporizador como dice la spec, el entorno con el control activado, y que `instalar.sh` no reescriba los ajustes, ni cree otro administrador, ni borre datos; que `actualizar.sh` haga la copia `--antes-de-actualizar` y siga sin ella sólo con el código de «no hay base» (sin mirar una ruta fija), y que diga, como el README, qué copia restaurar; que `como_cruce` se detenga si falta el entorno o la carpeta; y que el `.zip` de `empaquetar.ps1` lleve los `.sh` y `despliegue/` sin cambiar un byte, deje fuera `backend/datos`, cualquier `*.sqlite3` y `saves/` (también con un proyecto de prueba que sí los tiene) y ponga `frontend/dist` al final, con su `index.html` el último; que `actualizar.sh` diga a quién avisar si el respaldo instalado no conoce la opción (código 2) y que `--volver` use su propia clase de copia, `--antes-de-volver` (el README manda restaurar una `antes-de-actualizar-…`, nunca una `antes-de-volver-…`, y dice qué hacer si la versión instalada no sabe hacer esa copia); y que `comprobar.sh` verifique el registro de actividad como `cruce`, con el entorno cargado y contando su falla con `if`; que tras restaurar la copia por un --volver que no arranca se repita --volver (no arrancar a mano la nueva), comprobar.sh sin base (una nota, no «puede haberse tocado») con --copias sólo si existe la carpeta, y el TimeoutStopSec por encima del plazo de la cola de apuntes; y lo del túnel: la unidad (`LoadCredential` con `--token-file`, `--no-autoupdate`, `--loglevel warn`, `--post-quantum`, `DynamicUser`, `ProtectSystem=strict`, `NoNewPrivileges`, sin depender de la aplicación) y los dos fragmentos de apt (cloudflared y el reinicio a las 04:00); que `instalar.sh` tenga 10 pasos, con el del túnel opcional ([s/N]) y las actualizaciones preguntadas sin él, el token pedido sin eco (nunca en un argumento, un `echo` ni una tubería, ni con `set -x`) y escrito sólo para root, sin pisar el guardado sin preguntar, el dominio y el tope de 95 MB con la herramienta de entorno y antes de calcular el de Caddy, el repositorio con `signed-by` y la clave por https, y que una falla de cloudflared quite la lista y la clave que añadió; que `comprobar.sh` mire el túnel si hay token o un nombre de fuera guardado (el servicio, que un 200 sin código sea una falla grave y la redirección a `*.cloudflareaccess.com`, el dominio leído como lo guarda el instalador, y la hora); que `actualizar.sh` no escriba ni borre el token y reinicie el túnel sólo si su unidad cambió y está en marcha (`try-restart`), sin arrancarlo ni activarlo; que el aviso final de `instalar.sh` dé el orden del panel del README (Access antes que el nombre público, con «Protect with Access»); y que el `.zip` no lleve ningún `*.token`; y lo de la «Pi simulada»: la unidad del túnel con `--metrics 127.0.0.1:20241` (sólo en el equipo), `tunel_conectado` que espera al 200 de `/ready`, el instalador que dice «conectado» sólo si conecta y si no avisa sin fallar, `comprobar.sh` con `[MAL]` si está en marcha pero no conectado, `actualizar.sh` que avisa tras reiniciarlo sin volver atrás; el túnel compartido con otro proyecto (el conector ajeno en las tres carpetas de systemd, sin token, ni cloudflared, ni unidad, ni búferes propios; el aviso del panel «en el túnel que ya existe»; `comprobar.sh` con la unidad ajena y la dirección), la lista de apt que no se duplica, «no responde» en vez de «000», el Caddyfile como lo deja `caddy fmt`, «Se sigue.» en vez de «con la instalación», el registro «íntegro» sin copias, los búferes de red en `/etc/sysctl.d` sólo con el túnel propio, el Python del entorno que no arranca antes de `pip check`, el dominio anterior que se quita (`quitar-host`) antes de guardar el nuevo, el túnel que sigue si se contesta «no», el aviso de lo quitado sólo si se quitó algo y el `|| return 1` al final de una orden partida en varias líneas; y la ronda 1: el puerto de métricas fuera de los de serie de cloudflared (20241-20245) y sólo el `/ready` de nuestro proceso (`metricas_nuestras`), la expresión de `conector_ajeno` probada en Python con el nuestro, `proxy-dns`, `--token-file`, `--token`, Docker y uno local, que sólo cuente una unidad activada o en marcha, el paso 6 que dice cuál y si está en marcha, el «Ojo» sólo con la ajena en marcha (y el `rm` del token sólo si existe), el `--loglevel` del conector ajeno (expresión probada; aviso al instalar y `[MAL]` al comprobar), `comprobar.sh` con nombre guardado y sin ningún túnel (`[MAL]`), la lista de apt sólo con líneas activas de `*.list` y `*.sources`, dos listas con distinta clave dichas como tales, y quitar el túnel con `tunel.dominio` y el aviso a otro proyecto que lo use; y la ronda 2: el `--loglevel` sin contar líneas comentadas y con la última `ExecStart=` no vacía (la de un añadido), `iproute2` en el paso 2 y un mensaje propio sin `ss`, y la redirección sin túnel que no cita un registro que no existe; y la ronda final: el `--loglevel` de la orden, que manda sobre el entorno, y si no la última `TUNNEL_LOGLEVEL=` (una callada seguida de otra que lo sube registra), el «Ojo» sólo con la unidad propia activada o en marcha, quitar el túnel con su unidad (`rm` y `daemon-reload`) en el README y en los dos avisos del instalador, `comprobar.sh` con túnel propio que marca la falta de una lista activa de `pkg.cloudflare.com/cloudflared` (en `*.list` o `*.sources`, sin «Enabled: no»), y ningún carácter de control (fuera del tabulador y los saltos) en los `.md` del proyecto; y que `comprobar.sh --pruebas` lance después del benchmark `benchmark.py --concurrencia` en el mismo entorno aislado, con su falla contada con `if` y sus cifras sin compararlas con las de la PC; y el Caddy propio (`cruce-fuzzy-caddy.service`, con su configuración y su autoridad aparte, que reintenta si la IP llega tarde): los dos sitios sólo en la IP (`bind`) y sin API (`admin off`), nunca se escribe el Caddyfile del sistema y `caddy.service` sólo se para si tiene la configuración de serie; y el cortafuegos: el awk que lee `ufw status`, ejecutado de verdad con 13 casos (las reglas de la primera Pi real con y sin la de CRUCE, sueltas, rango, todo desde la red, su interfaz y otra, udp, 8443, perfil, sólo v6, DENY), el aviso del instalador después de que responda y el `[MAL]` de comprobar.sh, y que ninguno cambie el cortafuegos; y lo de la revisión de seguridad: el Caddyfile antiguo reconocido sólo por su primera línea exacta (también ejecutando la función de `comun.sh` con bash), ninguna orden que comparta la terminal de root (`como_usuario`, y su rama sin terminal ejecutada con bash, que conserva las salidas y el estado), la unidad de Caddy con `DynamicUser` (sin `User=` ni `Group=`, sin nada que rebaje lo que implica, y ninguna unidad como `caddy`), y que `instalar.sh` y `actualizar.sh` avisen si la autoridad cambió y `comprobar.sh` mire la carpeta privada; y sacar las copias de la base a otra PC: `cruce-copia-reciente` (el de la regla de sudo) no admite argumentos, no escribe nada y lee como `cruce` sin terminal, ejecutado con bash (la diaria más reciente byte a byte, sin las de antes de actualizar ni las a medias; sin copias, código 3), y `bajar-copia-base.ps1` (con BOM y saltos de Windows, sin preguntar ni contraseñas) ejecutado de verdad con un `ssh` falso: guarda la copia byte a byte, no pisa la que ya estaba, conserva las últimas, no usa un nombre que venga de fuera, una falla no deja nada y funciona sin `-Python` (como en la tarea programada); sólo se conecta con un intercambio de claves poscuántico (`KexAlgorithms` con los que conozca ese `ssh`, también desde una ruta con espacios pasada con `-Ssh`) y, con un `ssh` que no tiene ninguno, no se conecta y el registro dice qué instalar; y que el `.zip` deje fuera `copias/`; y que Caddy comprima la interfaz y nunca `/api`; y actualizar con menos tiempo parado: la nueva se prepara en `.nueva` antes de parar (nada de copiar ni de `pip` después), un resto o una falla al prepararla no se queda, una falla al prepararla dice que no se cambió nada, se dice cuánto estuvo parada, y ningún script usa los ejecutables sueltos de `venv/bin`; y una instalación cortada con el entorno completo pero sin el servicio pone el código del paquete nuevo (aprovechando el entorno sólo si es de la misma lista, con `pip check`), y el filtro de la orden del conector ajeno que cuenta «ExecStart= …» con blancos tras el «=»; y las ruedas de Rust: `construir_rust.ps1` (con BOM y saltos de Windows, las dos ruedas y `SHA256SUMS`), el `.zip` con `ruedas/` y sin `backend/rust/cruce_xlsx/target/`, `empaquetar.ps1` que recompila si faltan las ruedas o el crate es más nuevo y que falla sin dejar `.zip` si la compilación falla, y en la Pi `instalar_rueda_rust` tras `sha256sum -c` con `--no-index --no-deps`, `actualizar.sh` que con la misma lista reinstala sólo la rueda si cambió su huella (marca escrita con temporal y `mv`), una rueda que falta o no cuadra como falla de bibliotecas, `comprobar.sh` con su línea del escritor rápido y `--pruebas` midiendo los dos escritores, e `iniciar.bat` e `iniciar.sh` que instalan la rueda si está; una rueda que se instala pero no carga (`import cruce_xlsx`) es falla y no deja marca, y `empaquetar.ps1` que no hace el .zip si tras compilar las ruedas siguen viejas; y el Caddy poscuántico: la lista de los backports de Debian con su clave y la suite del sistema (sin duplicar una que ya esté), sólo Caddy con `-t`, la versión comparada con `dpkg --compare-versions`, `instalar.sh` que avisa y sigue si no se puede, unattended-upgrades que actualiza desde los backports, y lo de la Pi real: sin paquete para su arquitectura (`apt-cache madison`) lo dice en vez de «ya está en su versión más reciente», el «Ojo» del otro proyecto sólo si la versión cambió y `comprobar.sh` con una nota, no `[MAL]`; y el instalador que sigue con el túnel propio (token y unidad activada o en marcha) aunque haya el de otro proyecto, sin aconsejar quitarlo; y los hooks de git de `.githooks/` (el repositorio es público), ejecutados de verdad con `git commit` y `git push` en un repositorio de mentira: con saltos de Unix y sin citar la lista de lo privado; un archivo, el nombre de un archivo o el mensaje con algo de la lista frenan el commit (diciendo el archivo y la línea, nunca el texto), lo limpio pasa, sin lista o con la lista vacía no se puede hacer commit, y `pre-push` frena un commit hecho con `--no-verify`; y que el propio repositorio no tenga nada de la lista (si está configurada) |
| `test_comentarios_hilo.py` | 30 | Que los comentarios con hilo de Excel 365 (con sus respuestas) sobreviven a las copias con openpyxl: al separar van con su fila a su nueva posición (los de la cabecera, a todos los archivos); al actualizar (también en dos rondas seguidas y en otra hoja), limpiar y unir con formato quedan donde estaban; la copia marcada no pone uno sobre su propia nota; atributos con comillas simples, una respuesta antes que su comentario, una falla al restaurar que deja el archivo con las notas en vez de tumbar la operación, y un libro sin ellos que sale sin partes de más. El libro inyecta las partes tal como las escribe Excel. Y lo de la revisión de seguridad: el recorrido lineal (`_elementos`) da lo mismo que la expresión regular de antes (15 casos fijos y 3 000 textos al azar), 20 000 aperturas sin cierre no tardan, y una parte de hilos o una lista de personas de más de `MAX_BYTES_PARTE_HILOS` se ignoran (el libro sale con las notas) |
| `test_normalizacion.py` | 77 | Cada paso de limpieza por separado y combinados; fechas escritas como texto en formatos mezclados, con y sin hora, y decimales enteros, decididos valor a valor; y `clave_exacta`: fechas en varios formatos valor a valor (una ilegible no estropea las demás), sin adivinar el siglo, y los rellenos («S/D», «00/00/0000») como sin dato |
| `test_abreviaturas.py` | 60 | Las abreviaturas equivalentes: cada clase con y sin limpieza, lo que no se toca, las propias y las que no valen, que la lista incluida no se contradiga, y su efecto al cruzar, en el buscador de parejas y en duplicados |
| `test_api_abreviaturas.py` | 5 | Lo mismo por la API: con ellas y sin ellas, las que no valen (sin lanzar nada), la lista, y las configuraciones guardadas, también las de antes |
| `test_escritura_base.py` | 81 | Que openpyxl conserva el formato al actualizar y al separar por columna (listas desplegables y formato condicional incluidos, también los que Excel guarda en su extensión «x14», y las notas de las celdas), y que se aborta si las cabeceras no cuadran; también, que los nombres dentro del .zip sean válidos en Windows; la versión nueva marcada de «Comparar» (color, comentarios con el valor anterior, su tope, la hoja Leyenda, y que se aborta si las cabeceras no cuadran); y la unión con el formato del primero (estilo copiado, columnas nuevas a la derecha, listas y formato condicional alargados, también los «x14»); y la limpieza en su sitio (estilos, listas y formato conservados, celdas vaciadas, una opción de lista «#N/A» de Separar que sigue siendo texto, fórmulas y celdas que no coinciden sin tocar y contadas, lo limpiado que parece fórmula o error guardado como texto, una hoja que no es la primera, el progreso, la cancelación sin dejar archivo y que no se recorra la hoja en cada celda); y que un texto que empieza por «=» o es «#N/A» se guarda como texto al actualizar, al separar y al unir, sin convertirse en fórmula ni en error; y separar con reglas de captura (cada archivo con su hoja de listas oculta y sus validaciones, también si el original ya tenía una hoja «Listas»); y que las copias (actualizar, limpiar, unir con formato) conserven los vínculos a otros libros del original (`xl/externalLinks`); y que `_xml_de_hoja` no cargue las celdas y dé lo mismo que el árbol entero (como lo escribe Excel, con prefijo de espacio de nombres, con un comentario que obliga a leer por partes, con `<sheetData/>` y con la etiqueta partida entre trozos), y que la caché de estilos dé los mismos archivos al separar y al unir con formato; y que cada archivo separado lleve el tema y la paleta de colores del original (si no, los colores del tema cambiaban) |
| `test_limpieza.py` | 20 | El motor de limpieza: espacios (también el duro y las celdas de sólo blancos, que quedan vacías), acentos con y sin Ñ, mayúsculas y Tipo Título con partículas y guiones (también sin quitar espacios, con espacios al principio o un espacio duro, y sin mayúscula tras un número), el orden espacios → acentos → mayúsculas, que sólo salgan las celdas que cambian, ejemplos distintos, columnas no limpiables y mezcladas, los verdadero o falso de Excel que no cambian (y en un CSV sí), y varias columnas cada una a su modo |
| `test_api_limpieza.py` | 30 | La API de limpieza de extremo a extremo: columnas con su motivo, vista previa, `.xlsx`, `.csv` (UTF-8 con y sin BOM, `;` y cp1252 con la Ñ) y `.xls` que sale como `.xlsx`, validación de lo pedido, celdas de sólo espacios, un verdadero o falso de Excel en una columna mezclada que ni se anuncia ni se avisa, lo limpiado que empieza por «=» guardado como texto, resultado caducado al volver a subir (también en cola), cancelar (también mientras se escribe), una falla al guardar que no deja archivo, el resultado de otra clase de tarea y registros sin datos; y el peso según lo que escribe (`.csv` ligero, la copia del `.xlsx` por openpyxl, el `.xls` como `.xlsx` de datos; sin cifras, pesada), la marca de exclusiva sólo en la copia grande de un `.xlsx`, el tope de celdas de la copia (`DEMASIADAS_CELDAS`, sin apunte ni tarea) y «sólo los datos» por encima de él (`{base}_limpio_datos.xlsx`, con el escape de fórmulas y nunca exclusiva), y el `formato` validado; y que el tope de la copia cuenta las otras hojas del libro |
| `test_api_cabecera.py` | 29 | La fila de los nombres de las columnas, por la API: elegirla, cambiarla y volver; y en los nueve trabajos, que la misma tabla con y sin un título encima da lo mismo, con los números de fila de Excel. Una ronda entera de Consolidar con título, cambiar la fila de un devuelto y el aviso de los dibujos que se pierden |
| `test_escritura_cabecera.py` | 18 | Las copias con formato con un título encima: lo de encima intacto (valores, estilos, altos, celdas combinadas y notas) y las listas, colores, autofiltro y bloqueo en sus filas |
| `test_imagenes.py` | 27 | Las imágenes de un libro en sus copias: salen los mismos bytes, una dañada, que falta o de otro formato no impide la copia, y cuándo se avisa de que se pierden dibujos |
| `test_claves_oficiales.py` | 71 | CURP, RFC y nombre: cada motivo con su caso, los dígitos verificadores contra ejemplos públicos, el siglo, y las reglas oficiales del nombre (Ñ, compuestos, preposiciones, un solo apellido, todo junto en cualquier orden) |
| `test_revision_archivo.py` | 162 | El motor de «Revisar un archivo»: cada revisión con casos buenos, malos y límite, las repetidas con sus filas, la CURP contra la fecha, el sexo (con la «M» ambigua), el RFC y el nombre, y lo que se propone por el nombre y el contenido de cada columna |
| `test_api_revision_archivo.py` | 25 | Lo mismo por la API: la propuesta, el resumen, la lista con filtros y páginas, lo que no es válido (sin apunte), el archivo que cambia antes o justo al pedir la descarga, y los pesos |
| `test_escritura_revision.py` | 8 | La copia marcada: colores, comentarios que se respetan, fórmulas y listas intactas, celdas combinadas, cabeceras que no corresponden, hojas numeradas si el nombre ya existe, y el recorte que se dice |
| `test_reglas_validacion.py` | 71 | El motor de las reglas de captura (sin openpyxl): lo que se rechaza al pedirlas (lista sin valores o repetida, tipo numérico sin operador, «entre» al revés, fecha u hora mal escrita, color mal escrito, contraseña sin proteger o al revés, tope de condiciones, reglas y valores, columna inexistente, que dependa de sí misma, dos reglas de valores en una columna), fechas y horas a número de serie y a fracción, los cuatro operadores de condición y combinarlas con Y y con O, las listas (con y sin dependencia, en la segunda columna de la hoja de listas, con nombre de hoja con comilla y con una opción como `<18`), el entero con dependencia como validación personalizada, las fórmulas de error que no fallan con texto, «obligatoria» que sólo colorea, valores con comas y comillas, el mensaje de la primera regla que valida y el por defecto (el de la lista con la frase de su «sólo si» o «no si», y el largo cortado entre palabras con «…»), una fecha anterior a 1900, y el tope de 255 caracteres; y `TextoExcel`: un carácter que Excel no admite (de control, U+FFFE o un sustituto suelto) se rechaza en cada texto que va al libro, con el campo y sin repetir el texto, los saltos de línea y el tabulador sí valen en los mensajes, y la longitud se cuenta como Excel (un emoji, dos); y las tramas: sus valores por defecto dan el relleno de siempre, una trama desconocida se rechaza nombrando el campo («La trama… no es válida») y sin repetirla, la marca de pendiente es `LEN(..)=0` (y en una columna con «obligatoria si», sólo donde es obligatoria), cuenta la primera regla de la columna y la tabla de las 18 tramas está completa |
| `test_proteccion_excel.py` | 6 | El hash de la contraseña de Excel (SHA-512 con sal y 100 000 vueltas): igual que el que escribió Excel de verdad (vectores medidos con él, también con ñ y ✓), sal distinta cada vez, lo que se escribe en la hoja y en el libro, y que un original ya protegido pierda el hash antiguo de 16 bits (`password=`, `workbookPassword=`) |
| `test_escritura_reglas.py` | 23 | La escritura de las reglas en una copia del libro: validaciones y colores, la dependencia sin «Omitir blancos», una lista con comas que llega entera, la hoja `Reglas_listas` oculta (sin pisar una existente), sustituir la validación previa de la columna y conservar las demás y las «x14», los comentarios con hilo, el formato condicional por delante del que ya había, el bloqueo y la protección (y sin ella no se toca; con ella, lo que el original dejaba desbloqueado —una celda, una columna o una fila enteras— vuelve a bloquearse), cabeceras repetidas por posición, abortar si las cabeceras no cuadran, una columna de captura desconocida, sin filas de datos, que la contraseña no salga en el `repr` y que una opción que parece fórmula («=WEBSERVICE(…)», «#N/A», «+1», «@SUMA(A1)») se guarde como texto en `Reglas_listas`; y las tramas en el formato condicional: sin ellas, el relleno sólido de siempre; la trama y sus dos colores; error, bloqueada y pendiente en ese orden, con «parar si es verdad» y por delante del formato que ya traía el libro |
| `test_api_reglas.py` | 27 | La API de reglas de extremo a extremo: las columnas, revisar (cuántas reglas y validaciones previas), la descarga `.xlsx` en segundo plano de punta a punta, `.csv` y `.xls` que salen como `.xlsx`, sin filas de datos, una regla inválida con el envoltorio (una mal puesta, 400 con su motivo en español y la columna delante, también en separar y en su vista previa), los avisos de una regla numérica en un `.csv` y de «igual a» sobre fechas o decimales, el resultado caducado al volver a subir, el tope de celdas, que la contraseña no aparezca en ninguna respuesta ni registro, registros sin datos, y que separar con reglas apunte cifras y no la contraseña; el peso por las celdas del libro, la marca de exclusiva por encima del umbral y el tope de celdas con el código de todas las copias (`DEMASIADAS_CELDAS`), que cuenta también las otras hojas del libro; y las tramas: una descarga con ellas de punta a punta y una trama no válida, 400 en español sin repetirla |
| `test_usuarios.py` | 89 | El motor de usuarios y su base SQLite (en WAL): reglas de usuario y de contraseña, que la base no guarde la contraseña en claro, el mismo error —y el mismo gasto de scrypt— para un usuario inexistente, desactivado o con la contraseña errónea, el usuario escrito con mayúsculas o espacios, el bloqueo al 5.º intento fallido (también con peticiones simultáneas; los intentos se guardan por HMAC del nombre, no por el nombre), desbloquear, nunca sin administrador, restablecer y poner contraseña (sin que una comprobación que se calculaba a la vez la deshaga) y el hash que se rehace si cambian los parámetros de scrypt; además, que un hash guardado ilegible gaste también un scrypt de relleno, el tope de los parámetros guardados como ajuste, la versión del esquema (`user_version`: la base nueva nace en la 3, una sin versión se marca, una más nueva no se abre) y que arrancar con la base retenida por otro proceso no necesite escribir (también los que scrypt no acepta: n que no es potencia de 2, o 1); y que al dar de alta sólo el usuario repetido sea «ya existe» (otra falla de integridad sube tal cual y no da de alta); y desde la versión 3, los intentos por nombre y equipo: el bloqueo de un nombre sólo frena al equipo que falló, bloqueada desde algún equipo se ve bloqueada, desbloquear y dar de alta limpian todos los equipos, el tope por equipo para cualquier nombre (el mismo mensaje exista o no, caduca, un acierto sólo le devuelve su intento, el mismo fallo puede bloquear nombre y equipo), el equipo guardado como HMAC, la migración de una base 2 (sus intentos se vacían) y una 3 que no se vuelve a migrar; y la segunda ronda de la revisión: la ventana de los dos topes cuenta desde el último fallo (los aciertos no la alargan), el equipo de una IPv6 es su red /64 (rotar dentro de ella no esquiva los topes) y una IPv4 mapeada es la IPv4, cambiar la contraseña no cuenta para el equipo y un fallo evaluado mientras otra petición bloquea el equipo se sabe; y la columna `caduca` de las entradas: una base nueva nace con ella, una de antes la recibe al abrirse sin cambiar `user_version` (y con sus filas), una al día no escribe al arrancar, y el ajuste `dias_navegador_confianza` fuera de 1-30 se rechaza; y el coste de scrypt por defecto (`2**16`, por debajo de su tope) |
| `test_vinculos_externos.py` | 7 | Los vínculos a otros libros en las copias con openpyxl, con un vínculo escrito como Excel 365: openpyxl solo deja colgando la relación que usa (la falla), la copia lleva la parte y las relaciones del original, separar las añade a cada archivo (con la lista y su tipo), sin vínculos no se toca nada, uno que apunta dentro del paquete o demasiado grande no se lleva, y una falla deja la copia como la guardó openpyxl |
| `test_entradas.py` | 27 | Las entradas: caducidad a los 30 minutos sin uso (también en el límite exacto), que renovar dentro del minuto no escriba, que sólo se guarde la huella, cerrar, `cerrar_de` con y sin `salvo`, que poner o restablecer la contraseña cierre las de esa persona, abrir con el sello de la contraseña comprobada (no se abre si cambió o se desactivó la cuenta), barrer, validar desde varios hilos, otro almacén sobre la misma base (el reinicio del servidor) y la base ocupada; además, que de dos renovaciones simultáneas sólo escriba una y que con la base ocupada al renovar se deje pasar sin renovar; y las de confianza: valen 7 días sin usarse y dejan de valer justo al cumplirlos (plazo fijo aunque se usen a diario), siguen tras horas sin uso y se renuevan, el barrido borra las dos clases y `cerrar_de` cierra también las de confianza |
| `test_api_acceso.py` | 85 | El control de acceso de extremo a extremo: sin administrador todo da 503, entrar / quién soy / salir con la cookie `HttpOnly` y `SameSite=Strict` (y `Secure` si toca), el usuario normalizado, el mensaje único de error, el bloqueo, **el recorrido de todas las rutas de `/api` sin entrada (401) y con el cambio de contraseña pendiente (403)**, la sesión de trabajo de otra persona (404, también en una descarga), salir que borra el trabajo, cambiar la contraseña que cierra las otras entradas (y entrar con la vieja mientras se cambia, que no deja ninguna abierta), el desactivado con la entrada abierta, `Origin` ajeno, el reinicio (sigue dentro, la sesión de trabajo no), la documentación apagada con el control, el control apagado como siempre y registros sin nombres; además, las variantes de la documentación (barra final, mayúsculas, consulta, `oauth2-redirect`), que sin entrar una ruta de `/api` inventada dé el mismo 401 que una real (503 sin administrador, 404 ya dentro), los errores con `no-store`, los `limites` de `yo` (también con el control apagado, con el tope de subida que anuncian, también el de 95 MB del túnel) y que con la cookie segura no se entre por `http://` fuera del propio equipo, sin abrir entrada ni gastar intento; que toda ruta no pública lleve `verificar_acceso` en su árbol de dependencias y que `RUTAS_PUBLICAS` coincida con la lista de la prueba, que un hash que scrypt no acepta dé credenciales incorrectas (no 500) y que arrancar con una base más nueva termine con su mensaje, sin traza; y el bloqueo por equipo: el de Ana en un equipo no la deja fuera en otro, el tope por equipo responde 429 para cualquier nombre y con el control apagado entrar no cuenta intentos; y que comprobar la entrada no espere al grupo de hilos por defecto cuando está lleno; y que con la cookie segura se llame `__Host-cruce_entrada` (con `Secure`, `Path=/` y sin `Domain`), que la del nombre antiguo no sirva y que salir borre la del prefijo; y «Confiar en este navegador»: con la casilla la cookie lleva `Max-Age` de 7 días (y el resto de atributos), sin ella no lleva ni `Max-Age` ni `expires`, entrar con ella reemplaza la anterior, cambiar la contraseña desde otro navegador la corta, un `confiar` que no es verdadero o falso da 422 y `limites` trae los días |
| `test_api_usuarios.py` | 21 | La administración de usuarios de extremo a extremo: sólo administradores (403) y 404 con el control apagado, listado, alta con contraseña temporal (propuesta o escrita, mostrada una vez), restablecer, desactivar (corta las entradas, borra las sesiones de trabajo y cancela sus tareas), cambiar nombre y papel, el último administrador (409), desbloquear, validación, el registro de accesos de uvicorn sin el usuario de la ruta y registros sin nombres ni contraseñas; y que desbloquear limpie todos los equipos y que la lista no muestre como bloqueada a nadie por el tope de un equipo |
| `test_herramienta_usuarios.py` | 22 | El comando de consola: crear el administrador y poner una contraseña sin interacción, que desbloquee, cierre las entradas abiertas y no reactive una cuenta desactivada, usuario repetido o inexistente, contraseñas que no coinciden o demasiado cortas, y las fallas (base inaccesible u ocupada, entrada cerrada, contraseña con eco visible) con mensaje en español, sin traza y con código de salida distinto de 0; y la ejecución real con `python -m herramientas.usuarios`: la ayuda en español y `poner-contrasena` de un inexistente, que sale 1 sin pedir la contraseña; y los errores de uso (sin orden, orden u opción desconocida, falta el usuario o un valor) en español, con cómo ver la ayuda y código 2; y que `poner-contrasena` desbloquee en todos los equipos de la red |
| `test_herramienta_respaldo.py` | 35 | La copia diaria de la base de usuarios: la copia se abre con sus usuarios y su versión de esquema, el nombre con fecha y hora, que se conserven sólo las 7 más recientes (nunca la recién hecha, ni con el reloj atrasado ni con un ajuste roto; el ajuste menor que 1 se rechaza) sin tocar archivos ajenos, una copia coherente con el servidor escribiendo (lo confirmado que sólo está en el WAL entra; lo no confirmado, no), que se pueda copiar una base de una versión más nueva sin escribir en la original, que una falla o una interrupción no dejen ningún `usuarios-*.sqlite3` nuevo ni borren las antiguas (se escribe en un `.parcial` con el pid y se renombra al final), los `.parcial` huérfanos de más de una hora, que una copia nunca sustituya a otra (las del mismo minuto llevan los segundos o un número, también sin enlaces duros, y se podan en su orden), la de antes de actualizar (`--antes-de-actualizar`), que no entra en la rotación de las diarias y conserva 3, la de antes de volver (`--antes-de-volver`), con su propia cuenta de 3 (las de volver no podan las de antes de actualizar, ni al revés; no se pueden pedir las dos a la vez; el ajuste menor que 1 se rechaza), una interrupción o una falla del reemplazo sin enlaces duros que no deje una reserva vacía, una falla al podar que no cuenta como falla de la copia, la carpeta nueva con permisos 700 (no en Windows), la carpeta por defecto y la indicada, base inexistente (sin crearla, con su código 3) u ocupada con mensaje en español y sin traza, y la ejecución real con `python -m herramientas.respaldo` |
| `test_herramienta_medir.py` | 19 | La medición de scrypt: la mediana de varias comprobaciones (con reloj simulado y una medición real mínima), «cumple» sin proponer nada, la propuesta de un `CRUCE_SCRYPT_N` menor con dónde cambiarlo, que la búsqueda baje hasta `2**12` y nunca suba del valor actual, «ningún valor cumple» con código 1 y argumentos inválidos |
| `test_herramienta_entorno.py` | 37 | La herramienta del entorno de la Raspberry: el dominio sin esquema, barra ni mayúsculas, y rechazado con puerto, espacios, una ruta, un guion delante o sin punto; añadir el host a `CRUCE_HOSTS_PERMITIDOS` (dos veces no lo repite; sin la línea, la crea), poner un ajuste sin tocar los comentarios (también si sólo estaba comentado) y rechazar una clave que no empieza por `CRUCE_`; y la ejecución real con `python -m herramientas.entorno`: escribe conservando el modo y los saltos de Unix, sin dejar temporales; un dominio inválido, un archivo que no existe o que no es UTF-8 salen con 1, en español, sin traza y sin tocar el archivo; los errores de uso, con 2; y la ayuda en español; los saltos de Windows (CRLF), que se conservan; una clave repetida, de la que cambia la última (la que aplica systemd); el dominio normalizado también por la propia función; y `sudo` sugerido sólo ante un permiso denegado; y `quitar-host` (al cambiar de nombre de fuera): deja la plantilla como estaba, normaliza, no cambia nada si no está, no quita la IP ni `localhost`, con CRLF, repetido y la clave repetida, una lista rota que no se toca, y por la línea de órdenes conservando el modo |
| `test_actividad.py` | 42 | El motor del registro de actividad: la base nace en la versión de hoy (la 3) con su tabla e índices (y `EQUIPO_BLOQUEADO` entre los tipos), una v1 con usuarios y entradas se migra sin perder nada y una v2 al día no escribe al abrir; la cadena (64 ceros al principio, la huella de la forma canónica), las claves y los valores que admite cada `tipo` (ninguna ajena, nada anidado, las cifras sólo números, los códigos sólo códigos y no mensajes, `cambios` una cuenta en un trabajo y los campos de la cuenta en la administración, 4 KB), que cambiar, borrar o intercalar una fila se detecte citando el apunte, también borrar los últimos o vaciar la tabla (y restaurar una copia no lo parece), con el número del apunte donde se rompe (el primero que falta o, si no falta ninguno, el que no cuadra; también tras una purga y frente a una copia), 8 hilos × 50 apuntes sin bifurcar la cadena, la purga a los 730 días (íntegra, con su apunte `PURGA` y su punto de partida en `meta`, también purgándolo todo y borrando después), purgar y verificar mientras se apunta, consultar con filtros y páginas, la copia que es prefijo (y la reescrita que no, la más larga que la base con su aviso, la de antes del registro, una en WAL que se lee sin dejar archivos al lado, y la que no existe o está dañada con su error en español), la base ocupada (`ServidorOcupado` y apuntes perdidos; también al comparar con una copia si la retenida es la base viva, sin achacárselo a la copia), que `apuntar_en` fuera de una transacción se rechace y que con el control apagado el registro no se usa ni crea la base, y que cerrar la cola de apuntes al parar tenga un plazo y cuente como perdido lo que no llegó a escribirse |
| `test_api_actividad_apuntes.py` | 133 | Lo que apuntan el acceso, la administración y la consola: `ENTRADA` con la IP (y sin apunte no se entra ni se pierde la entrada anterior: 503 y sin cookie), `SALIDA` (que con la base ocupada sale igual y cuenta el apunte perdido), `ENTRADA_FALLIDA` y `CUENTA_BLOQUEADA` con el usuario sólo si la cuenta existe —con el mismo número de consultas y de scrypt exista o no, también con la cuenta bloqueada—, sólo el intento que bloquea (50 más con la cuenta bloqueada no dejan filas), `CONTRASENA_CAMBIADA` (también sus intentos fallidos y el que bloquea), el alta, el cambio de nombre y papel con los campos y sin sus valores, la baja, la reactivación, restablecer y desbloquear, **que sin apunte no cambie nada** (ni el alta, ni la contraseña con las otras entradas, ni la baja con sus entradas, ni restablecer con la entrada abierta, ni el desbloqueo, ni en la consola), que las otras entradas al cambiar la contraseña y las de la baja se cierren en la misma transacción que el cambio (la baja borra además sus sesiones de trabajo aunque cerrar aparte fallara), que los apuntes de modificar se preparen antes de abrir la transacción, que lo que falla o no cambia nada no se apunte, los `CONSOLA_…` con autor «consola», que ninguna contraseña llegue a la tabla y que con el control apagado no se apunte nada; y lo que apuntan los archivos y los trabajos: `ARCHIVO_SUBIDO` en las tres vías de subida, `RESULTADO_DESCARGADO` (del cruce y de separar), `CONSOLIDAR_APLICAR` y `CONSOLIDAR_DESHACER` antes de escribir y con su resultado (también la falla, con su código), `TRABAJO_LANZADO` y `TRABAJO_TERMINADO` de cada trabajo (bien, cancelado y fallo con el código y no el mensaje; un fin sin apunte se cuenta como perdido), `SESION_BORRADA` (terminar, salir, baja; la de otra persona no) y `SESION_CADUCADA` del sistema (barrido y al pedirla); **que sin apunte no ocurra nada** (subida: el archivo no queda; descarga: no se entrega; consolidar: el base no cambia ni hay copia; trabajo: no se encola, por tres vías; terminar: la sesión sigue; subida a A, B o el base: la ranura, sus devueltos y la copia para deshacer siguen como estaban), que un trabajo de una sesión retirada se apunte cancelado, que un fin o una caducidad que no se pueden escribir por otra causa (cifras que fallan, apunte no válido, conexión cerrada) también cuenten como perdidos, que esos avisos (y las sesiones borradas al salir) no frenen la cola de tareas ni la respuesta y se escriban antes de parar el servidor, que aplicar cancelado a medias apunte lo que de verdad pasó, el trabajo de la pestaña en la subida (y el 422 de uno que no es suyo), los nombres que no caben como cifra aparte, que ninguna cabecera ni valor de celda llegue a la tabla y que con el control apagado los trabajos no apunten; y que el bloqueo con la base ocupada siga siendo un 403 con la cuenta bloqueada y el apunte perdido contado; y las seis descargas generadas (cruce, duplicados, unir, el informe de comparar, la de consolidar y la copia con reglas de «Poner reglas de captura»): `TRABAJO_LANZADO` y `TRABAJO_TERMINADO` con su trabajo, su formato y sus filas, y `RESULTADO_DESCARGADO` sólo al bajarla; sin apunte no se generan (503, sin tarea ni archivo), y la de otra persona no existe (404 al lanzarla, en el progreso y en el resultado); y que una subida apuntada que después no se pudo guardar apunte además su falla (`ARCHIVO_NO_GUARDADO`); y las reglas de captura: `TRABAJO_LANZADO` con sólo cuántas reglas y columnas y si hubo protección (0 o 1), nunca la contraseña, y sin apunte no se genera nada; y lo de la revisión de seguridad: una subida que ya no cabe en Unir apunta su fallo, el bloqueo de un equipo deja un `EQUIPO_BLOQUEADO` sin usuario y una sola vez, con el equipo bloqueado no se gasta scrypt (exista o no el nombre, mismas consultas), un fallo que bloquea nombre y equipo apunta los dos, cambiar la contraseña no cuenta para el equipo (204 aunque el equipo esté lleno por otros, sin `EQUIPO_BLOQUEADO`) y un fallo evaluado mientras otra petición bloquea el equipo se apunta (dos `ENTRADA_FALLIDA` y un `EQUIPO_BLOQUEADO`; el que se rechaza antes de evaluarse, nada); y `ENTRADA` con `confianza` (0 sin la casilla, 1 con ella), que sin apunte tampoco deja entrar con la casilla |
| `test_registro_servidor.py` | 9 | Que un error inesperado deje en el registro del servidor su clase y las líneas del código, nunca su texto (que puede citar celdas y columnas): en una ruta, en una tarea, en la copia que escribe uvicorn, en los avisos de asyncio y en errores encadenados o agrupados |
| `test_estado_servidor.py` | 27 | Lo que mide «Estado del servidor» sobre un `/proc` de mentira, cada aviso justo por debajo y por encima de su límite, lo que no se puede leer, las copias diarias y los trabajos en marcha y en cola |
| `test_api_estado.py` | 8 | Lo mismo por la API: sólo administradores, sin apuntarse, las fallas de la semana y que no salgan archivos, rutas ni sesiones |
| `test_api_actividad.py` | 52 | La consulta del registro de extremo a extremo: sólo administradores (403 a los demás, 401 sin entrar, 404 con el control apagado y sin crear la base), el listado con el nombre actual de cada persona, filtros (persona, tipo, trabajo, fechas con «hasta» entero, vacíos como sin filtro) y páginas por `antes_de`, la validación (límite 1-500, tipo, trabajo o usuario desconocidos, fechas al revés, parámetros de más: 422 y sin apunte); el CSV con BOM, sus cabeceras en español y una fila por apunte, **el escape de fórmulas y de saltos de línea** en nombres de archivo y de persona, el tope (413 «afine los filtros», sin apunte) y `ACTIVIDAD_EXPORTADA` con los filtros, obligatorio (sin apunte, 503 y no se entrega); la integridad íntegra y con un apunte cambiado con un editor (con su número en `apunte`); la purga en el barrido, fuera del bucle de eventos y una vez al día, y `apuntes_perdidos` en la salud sólo con el control activo; fechas fuera de 2000-01-01 a 2999-12-31 (422, no un 500 por el calendario) |
| `test_herramienta_actividad.py` | 33 | El comando de consola del registro: `verificar` (íntegro con copias `usuarios-*` y `antes-de-*` que cuadran, sin escribir en la base ni en las copias, una base manipulada con el apunte, una copia que no es prefijo con su nombre, una base más corta que una copia que sólo avisa y sale 0, una copia dañada, lo que no es copia, carpeta de copias ausente o indicada y que no existe), `exportar` (el CSV de la API con el escape de fórmulas, por días locales con `hasta` entero, sin apuntar nada, sin pisar un archivo, fechas mal puestas o al revés, el tope de filas), la base que falta, ilegible o anterior al registro con mensaje en español y sin traza, y la ejecución real con `python -m herramientas.actividad`: la ayuda y los errores de uso en español con código 2; la carpeta de copias que no se puede leer, la copia que lo normal es que se restaurara (dicha junto al PROBLEMA de las posteriores, y sólo si cuadra hasta justo antes, con el aviso de no apartar nada si nadie volvió a una copia), el código 3 sin base y las fechas fuera de lo admitido; y el plural según la cifra («1 apunte», «27 apuntes») |

Todo lo que la aplicación promete en este documento está respaldado por alguna de
ellas: que una celda vacía no borra, que las claves repetidas se dejan fuera, que
los conflictos no se aplican solos, que las fórmulas se neutralizan al escribir,
que los registros no llevan datos, que el formato del archivo base sobrevive y que, con el
control de usuarios activado, ninguna ruta de la API se puede usar sin haber entrado,
ninguna acción que importe ocurre sin su apunte en el registro de actividad y un
apunte cambiado, borrado o intercalado fuera de la aplicación se detecta.

Verificado sobre Python 3.13.14 y 3.14.7.

### Si añade o sube una dependencia

No basta con instalarla: hay que dejarla en las **dos** listas, o la siguiente
instalación limpia no la tendrá y la falla aparecerá en la máquina de destino.

1. Agréguela a `requirements.txt` con su versión exacta (`==`).
2. Instálela y pase pytest, ruff y mypy.
3. **Regenere `requirements-bloqueado.txt`** en un entorno limpio, porque el de
   trabajo tiene además las herramientas de desarrollo:

```powershell
python -m venv .tmp ; .tmp\Scripts\python.exe -m pip install -r requirements.txt
```

```powershell
.tmp\Scripts\python.exe -m pip freeze | Set-Content cierre.txt -Encoding ascii
```

Pegue el resultado bajo la cabecera de `requirements-bloqueado.txt` y borre
`.tmp`. Se usa `Set-Content -Encoding ascii` y no `>` porque PowerShell agrega
una marca de orden de bytes al redirigir, y esa marca deja la primera línea del
archivo ilegible para pip. El procedimiento completo está en [docs/convenciones/dependencias.md](docs/convenciones/dependencias.md).

---

## Guardar una copia del proyecto

Doble clic en `scripts\empaquetar.bat`, o desde una consola:

```
scripts\empaquetar.bat              deja el .zip en la carpeta respaldos\
scripts\empaquetar.bat D:\copias    lo deja en la carpeta indicada
```

Genera `CRUCE_FUZZY_<fecha>_<hora>.zip` con todo el proyecto dentro de una
carpeta `CRUCE_FUZZY\`. Ocupa alrededor de 1 MB porque deja fuera lo que se puede
volver a generar o instalar:

| Queda fuera | Por qué |
|---|---|
| `backend\.venv`, `frontend\node_modules` | Dependencias: las reinstala `iniciar.bat` |
| `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, `*.tsbuildinfo` | Cachés que se regeneran solas |
| `backend\.tmp`, `cierre.txt`, `paquetes\`, `.env` | Restos de trabajo y configuración local |
| `backend\datos\` | La base de usuarios: contraseñas con hash y entradas vigentes. Una copia del proyecto no debe llevárselas (respáldela aparte) |
| `*.sqlite3`, `*.sqlite3-wal`, `*.sqlite3-shm`, estén donde estén | La misma base, por si `CRUCE_DIRECTORIO_DATOS` la puso en otra carpeta del proyecto |
| `.csv`, `.xlsx`, `.xls`, `.parquet` fuera de `ejemplos\` | Pueden ser datos reales; la misma regla que en `.gitignore` |
| `backend\rust\cruce_xlsx\target\` | Lo que deja compilar Rust; las ruedas ya compiladas sí van, en `ruedas\` |
| Otros `.zip` y la carpeta `respaldos\` | Para que una copia no contenga a las anteriores |
| `saves\` | Configuraciones guardadas de quien usa la aplicación: llevan nombres de columna de sus archivos y, en la Raspberry, acabarían en el código instalado |

Sí van los archivos de `ejemplos\`, que son ficticios, y `frontend\dist`, la
interfaz ya construida: con ella la copia arranca en una máquina sin npm. Si
`dist` no existe, el script avisa.

Para restaurarla basta con descomprimir y ejecutar `scripts\iniciar.bat`, que vuelve a
crear el entorno e instala las dependencias desde `requirements-bloqueado.txt`.
El mismo `.zip` es el que se instala en la
[Raspberry](#servidor-en-la-raspberry): lleva sus scripts (`scripts\instalar.sh`,
`actualizar.sh`, `comprobar.sh`, `iniciar.sh` y `despliegue\`) tal cual, con los
saltos de línea de Linux.

### Antes del primer commit

El repositorio, [raulperod/cruce-fuzzy](https://github.com/raulperod/cruce-fuzzy), es
público: lo que entra en un commit se publica al hacer push, y borrarlo después no lo quita
del historial ni de las copias que otros hayan hecho. Por eso nada de una instalación
concreta (IPs, dominio, cuentas, nombres de otros proyectos, riesgos aceptados) va en
git: esas notas se guardan en una carpeta aparte, fuera del repositorio.

Los hooks de `.githooks\` frenan el commit (`pre-commit` y `commit-msg`) y la subida
(`pre-push`, para lo que se colara con `--no-verify`) si algo coincide con una lista de
lo que nunca debe publicarse, y pasan `gitleaks` si está instalado (`winget install
Gitleaks.Gitleaks`). La lista tampoco va en el repositorio, porque sería publicarla: es un
archivo de texto aparte, con una expresión regular extendida por línea (sin distinguir
mayúsculas; las líneas con `#` delante no cuentan). Sin lista, no se puede hacer commit.
Se activan una vez en cada clon:

```
git config core.hooksPath .githooks
git config cruce.listaPrivada "D:/ruta/fuera/del/repositorio/vigilar-publico.txt"
```

Si algo coincide, dicen el archivo y la línea, nunca el texto encontrado.

---

## Problemas frecuentes

| Mensaje | Qué ocurre |
|---|---|
| *«El contenido del archivo no corresponde a su extensión»* | El archivo se renombró en lugar de convertirse. Ábralo y use «Guardar como» con el formato correcto. |
| *«No se pudo interpretar el archivo CSV»* | El delimitador detectado no es el correcto o hay filas con más campos que la cabecera. Revise el archivo. |
| *«El archivo tiene cabecera pero ninguna fila de datos»* | El archivo sólo tiene la primera línea. |
| *«Se renombraron N columnas»* | Había cabeceras repetidas o vacías. Se renombraron a `NOMBRE_2`, `columna_3`… El aviso indica cuáles. |
| *«La sesión no existe o ya caducó»* | Pasaron más de 30 minutos sin actividad. Vuelva a cargar los archivos. |
| *«El resultado tiene N filas y Excel admite como máximo…»* | Descargue en formato CSV. |
| *«El servicio ya tiene N sesiones abiertas»* | Se alcanzó el tope de sesiones simultáneas. Espere a que alguien termine o suba `CRUCE_MAX_SESIONES_SIMULTANEAS` si el servidor tiene disco de sobra. |
| *«Esta columna no sirve como clave»* (al consolidar) | La columna elegida tiene el mismo valor en todas las filas. Elija una que identifique cada registro, como un folio o un identificador. |
| *«Las cabeceras del archivo base no coinciden»* | El archivo base cambió entre la carga y la escritura, o la hoja tiene la cabecera en otra fila. No se escribió nada. Vuelva a cargarlo. |
| *«Para conservar el formato, el archivo base debe ser .xlsx»* | Abra el archivo en Excel y use «Guardar como» eligiendo .xlsx, o descargue el resultado con la opción «sólo los datos». |
| *«DeprecationWarning»* al ejecutar las pruebas | Instaló desde `requirements.txt` en vez de `requirements-bloqueado.txt` y una dependencia indirecta subió de versión. Reinstale desde el archivo bloqueado. |
| Al consolidar no aparece ningún cambio | Compruebe que la columna clave es la correcta en los dos archivos y que las columnas emparejadas son las que se llenaron. Si el informe avisa de filas «sin correspondencia», las claves no están coincidiendo. |
| *«Usuario o contraseña incorrectos»* al entrar | Se dice igual para un usuario que no existe, una contraseña equivocada y una cuenta desactivada. Compruebe ambos; tras 5 intentos fallidos seguidos la cuenta se bloquea 15 minutos en ese equipo (desde otro se puede entrar), o pida a un administrador que la desbloquee. |
| *«Demasiados intentos fallidos desde este equipo»* | Desde ese equipo (esa dirección IP) hubo 20 intentos fallidos, con cualquier usuario, y queda bloqueado 15 minutos para todos. «Desbloquear» no lo quita: hay que esperar. Si varias personas comparten la dirección (la oficina por el acceso desde fuera), el bloqueo es para todas; véase [Qué pasa al usar la aplicación](#qué-pasa-al-usar-la-aplicación). |
| *«Ya tiene N tareas abiertas, que es el máximo por persona»* | Cada persona puede tener abiertas 10 tareas a la vez (`CRUCE_MAX_SESIONES_POR_PERSONA`), contando todas sus pestañas. Termine alguna con «Terminar y borrar», o cierre las pestañas que no use y espere a que caduquen. |
| Nadie puede entrar tras activar el control de usuarios | Si dice «aún no tiene administrador», créelo con `python -m herramientas.usuarios crear-administrador`. Si se sirve por HTTP desde otro equipo y no deja pasar de «Entrar», véase [los límites](#lo-que-todavía-no-hace). |
| El navegador avisa de que «la conexión no es privada» (Raspberry) | Esa PC no tiene instalado el certificado de la oficina ([paso 3](#3-el-certificado-de-la-oficina-en-cada-pc)), o el reloj de la PC o de la Raspberry no está en hora (`sudo bash scripts/comprobar.sh` lo mira). |
| *«Esta dirección no es la del servidor»* (Raspberry) | Se entró con una dirección que no está en `CRUCE_HOSTS_PERMITIDOS`: use `https://` y la IP que dio el instalador. Si la Raspberry cambió de IP, véase [Cambiar ajustes](#cambiar-ajustes). |
| *«El servidor está ocupado; vuelva a intentarlo en unos segundos»* | La base de usuarios estaba ocupada y no se pudo apuntar la acción en el [registro de actividad](#registro-de-actividad), así que no se hizo nada. Repítala; si pasa a menudo, avise a quien instaló el servidor. |
| *«Atención: el registro se modificó fuera de la aplicación…»* (pantalla Actividad) | Alguien tocó la base directamente. Avise a quien instaló el servidor y no borre ni sustituya las copias de la base. |
| *«Hay más de 100 000 apuntes con esos filtros…»* | La descarga del registro es demasiado grande. Afine los filtros (una persona, un tipo o menos días) y descargue por partes. |
| La Raspberry no responde tras actualizar | Mire el final de `/var/log/cruce_fuzzy-actualizar.log`: si no arrancó, volvió sola a la anterior. Si no, [Volver atrás](#volver-atrás). |
| El cruce tarda mucho | Mire el aviso previo: el tiempo crece con el **producto** de los valores distintos de cada lado. Reducir duplicados en el origen ayuda mucho. |

## Licencia

Copyright (c) 2026 raulperod. Se distribuye con la [licencia MIT](LICENSE): se puede
usar, cambiar y redistribuir, también con fines comerciales, conservando el aviso de
copyright y la licencia, y sin ninguna garantía.

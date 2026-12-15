# Escritor `.xlsx` en Rust

Fecha: 22-11-2026. Toca `servicios/generacion_salida.py` (por dentro, no su interfaz), una carpeta
nueva `backend/rust/cruce_xlsx/`, el empaquetado (`empaquetar.ps1`, un `construir_rust.ps1` nuevo),
la instalación (`instalar.sh`, `actualizar.sh`, `comprobar.sh`, `iniciar.bat`, `iniciar.sh`) y la
documentación.

## 1. Qué se pide

Lo que dijo la persona usuaria: analizar el proyecto a fondo, decir en qué partes conviene
reescribir en Rust para obtener una mejora, y añadir lo necesario para poder instalarlo.
Precisado en la conversación:

1. Se empieza por **las descargas `.xlsx`** y la infraestructura para compilar e instalar código de
   Rust. Las copias con formato (§2.2) quedan para otra spec, cuando ésta esté probada en la Pi.
2. Si el módulo de Rust falta o no carga en un equipo, **se escribe con xlsxwriter como hoy**
   (más lento) y `comprobar.sh` lo marca.
3. Enfoque **A** (§3): un módulo propio que recibe la tabla entera en formato Arrow.

Supuestos (dichos a la persona usuaria y no corregidos):

* El archivo descargado se ve igual que hoy; sólo cambia lo que tarda.
* La Pi sigue sin compilador y sin bajar nada al instalar: las ruedas se compilan en la PC de
  desarrollo y viajan en el `.zip`.

Criterio de éxito: el peor caso de la descarga (`benchmark.py --descarga`, 1 048 575 filas × 23
columnas) baja de 85,5 s a **menos de 20 s** en la PC, con todas las pruebas en verde; en la Pi lo
mide `comprobar.sh --pruebas`. Si la mejora medida en la PC fuera menor de 3 veces, se para y se
replantea antes de tocar la instalación.

## 2. El análisis

Medido el 22-11-2026 en la PC (Python 3.14.7), además de las cifras de referencia de CLAUDE.md.

### 2.1 Dónde Rust no aporta

| Parte | Con qué se hace | Por qué no |
|---|---|---|
| Cruce, duplicados (comparar textos) | `rapidfuzz.cdist`, C++ con SIMD; Python sólo reparte bloques | 160-195 millones de comparaciones por segundo: ya es el motor compilado. Entre 0 y 10 % |
| Normalizar, agrupar, Comparar, Unir sólo los datos, Limpiar (cálculo), CSV | polars (Rust) | Ya es Rust |
| Leer Excel | fastexcel / calamine (Rust) | Ya es Rust |
| Contraseñas, base de usuarios | `hashlib.scrypt` (OpenSSL), SQLite (C) | Compilados; scrypt es lento a propósito |

### 2.2 Dónde sí

1. **Las descargas `.xlsx`** (`escribir_xlsx` y `escribir_libro_xlsx`: la salida del cruce, la de
   duplicados, la de unir, el informe de comparar, consolidar «sólo los datos», el `.xlsx` de datos
   de Limpiar y el de Reglas para `.csv`/`.xls`). 85,5 s el peor caso. Con `cProfile` sobre
   200 000 × 23 (51,6 s con el perfilador): todo el tiempo está en xlsxwriter, en Python puro,
   celda a celda (`_write_cell`, `_write_string`, `_xml_inline_string`, y 18 millones de
   `re.search`). Con `rust_xlsxwriter` se espera **entre 5 y 10 veces menos**. Es una función,
   con el resultado conocido y pruebas que ya lo vigilan: **esta spec**.
2. **Las copias con formato** (openpyxl: Separar, Unir con formato, la copia de Limpiar, la copia
   marcada, «Aplicar» de Consolidar y Reglas). 100 000 × 10, cambiando el 10 % de las celdas:
   abrir 9,4 s, cambiar 0,1 s, guardar 6,8 s, y hasta 1,3 GB de memoria (la de Limpiar). Recorrer
   el XML de la hoja en flujo y cambiar sólo las celdas, copiando el resto de partes byte a byte,
   daría por estimación entre 10 y 30 veces menos tiempo y unas 10 veces menos memoria, y además
   haría innecesarias varias reparaciones de hoy (las «x14», los comentarios con hilo, los vínculos
   externos), porque no se reconstruye el libro. Pero son unas 2 300 líneas de reglas de formato
   (`escritura_base.py`, `escritura_reglas.py`, `comentarios_hilo.py`, `vinculos_externos.py`)
   sobre datos oficiales, y Separar y Unir no sólo cambian celdas: mueven filas y alargan rangos.
   **Fuera de esta spec**; la siguiente parte de este análisis y de la infraestructura de §5.

## 3. Enfoque elegido

**A. Un crate propio, `cruce_xlsx`, con PyO3, `rust_xlsxwriter` y `arrow`**, que recibe cada hoja
entera como flujo Arrow (`__arrow_c_stream__` de polars, que en 1.44.1 existe y no copia) y la
escribe completa en Rust. Ninguna celda pasa por Python. Arrow desacopla el crate de la versión de
polars; `abi3-py313` da una sola rueda por plataforma para Python 3.13 (Pi) y 3.14 (PC).

Descartados:

* **B. Un paquete de PyPI que envuelva `rust_xlsxwriter`**: sin Rust en el repositorio, pero de un
  tercero poco conocido, sin garantía de ruedas para Linux ARM ni de que cubra el formato de hoy.
* **C. Un módulo propio que recibe filas desde Python** (`iter_rows`): enlace más simple, pero
  cada fila sigue cruzando Python; unas 2-3 veces de mejora.

## 4. El módulo y su sitio

### 4.1 `backend/rust/cruce_xlsx/`

* `Cargo.toml` (crate `cdylib`, `pyo3` con `abi3-py313` y `extension-module`, `rust_xlsxwriter`,
  `arrow` sólo con lo necesario), `Cargo.lock` en git, `pyproject.toml` para maturin (nombre del
  paquete `cruce-xlsx`, módulo `cruce_xlsx`), `src/lib.rs`.
* Una función: `escribir_libro(ruta: str, hojas: list[tuple[str, objeto_arrow, objeto_arrow | None]])`.
  Cada hoja: su nombre, sus datos (cualquier objeto con `__arrow_c_stream__`) y, opcional, una
  columna booleana de sombreado de la misma longitud.
* Escribe, por hoja, lo mismo que `_escribir_hoja` hoy: cabecera en negrita con fondo `#EEF2F7` y
  borde 1; fila 1 fija; autofiltro de la fila 0 a `max(alto, 1)` y de la columna 0 a la última;
  ancho de cada columna `min(max(len(nombre) + 4, 12), 45)` (la longitud del nombre como la cuenta
  Python: puntos de código); filas sombreadas con fondo `#F2F2F2`; fechas y fechas con hora con
  `yyyy-mm-dd`, con y sin sombra. Modo de memoria constante de `rust_xlsxwriter`.
* Tipos admitidos: texto (`utf8`, `large_utf8`, `utf8_view`), enteros con y sin signo, decimales
  (`float32`, `float64`), booleanos, `date32`, `timestamp` (cualquier unidad, sin zona). Nulo:
  celda vacía. Un texto nunca se convierte en fórmula, número ni enlace.
* Cualquier otro tipo (duración, hora, listas, decimal de precisión fija, timestamp con zona…):
  no escribe nada y lanza `TipoNoAdmitido` (excepción propia del módulo) con el tipo Arrow, sin
  datos.
* Escribe en `ruta + ".parcial"` y lo renombra al terminar; ante cualquier error borra el parcial.
  Los errores de E/S suben como `OSError` de Python.

### 4.2 `servicios/generacion_salida.py`

`escribir_xlsx` y `escribir_libro_xlsx` no cambian de firma ni de comportamiento visible. Por
dentro:

1. Los topes de filas, antes de crear nada (como hoy).
2. Cada hoja se prepara en polars: `escapar_formulas` (sigue siendo el único sitio del escape,
   regla 7 de seguridad) y el sombreado, que pasa de una lista de Python a una expresión
   (`_filas_sombreadas` devuelve una `pl.Series` booleana; la regla, la misma: alterna al cambiar
   de valor la columna de grupo).
3. `_escribir_con_rust` si `cruce_xlsx` se importó al cargar el módulo; si no, o si lanza
   `TipoNoAdmitido`, `_escribir_con_xlsxwriter` (el código de hoy, sin cambios en lo que escribe).
4. El respaldo deja en el registro del servidor un aviso por proceso y motivo («escritor xlsx de
   respaldo: no instalado» / «tipo no admitido: duration[us]»), sólo metadatos (regla 4).

Nada fuera de este archivo sabe qué escritor se usó. Las rutas que lo usan (a través de
`generacion_salida.escribir`: el cruce, duplicados y unir; `comparacion.py`, `consolidacion.py`, `limpieza.py`, `reglas.py`)
no se tocan. El archivo de Rust lo abre openpyxl (Reglas lo abre así para un `.csv`): lo vigila una
prueba.

## 5. Compilar, empaquetar e instalar

### 5.1 Compilar (sólo en la PC de desarrollo)

* `construir_rust.ps1` (raíz; con BOM y saltos de Windows, como los `.ps1`): dos `maturin build
  --release` desde `backend/rust/cruce_xlsx`, uno para `x86_64-pc-windows-msvc` y otro para
  `aarch64-unknown-linux-gnu` con `--zig --compatibility manylinux_2_28`, a `ruedas/`, y después
  `ruedas/SHA256SUMS` (formato de `sha256sum`, saltos de Unix). Borra antes las ruedas viejas de
  `ruedas/`. Falla en español si falta `cargo`, el destino de Rust (`rustup target add …` como
  instrucción) o `maturin`/`zig`.
* `maturin` y `ziglang`, con versión exacta, en `requirements-dev.txt`. No van al bloqueado: no se
  usan al ejecutar.

### 5.2 Empaquetar

* `ruedas/` va en el `.zip` y no en git (como `frontend/dist`); `backend/rust/target/` en ninguno
  de los dos. Las dos reglas, en `.gitignore` y en `empaquetar.ps1`.
* `empaquetar.ps1` llama a `construir_rust.ps1` si falta alguna de las dos ruedas o si algún
  archivo de `backend/rust/cruce_xlsx` (fuera de `target/`) es más nuevo que ellas; si no puede
  compilar, falla y no deja `.zip`.

### 5.3 Instalar en la Pi

* `instalar.sh` y `actualizar.sh` (en `preparar_la_nueva`, con la aplicación aún en marcha), tras
  el bloqueado de Linux: comprobar la rueda `*_aarch64.whl` contra `SHA256SUMS` (`sha256sum -c`),
  `venv/bin/python -m pip install --no-index --no-deps` de ese archivo, y `pip check`. Nada se baja
  ni se compila.
* El venv se reutiliza con enlaces duros si no cambió la lista; si con la lista igual cambió la
  huella de la rueda (la instalada se guarda en el venv, `rueda-rust-instalada.txt`, junto a la
  lista), se reinstala **sólo la rueda**, sin internet (`--force-reinstall`, la marca escrita en
  otro archivo y renombrada encima: en el venv reutilizado es un enlace duro). Cambio aprobado
  por la persona usuaria (22-11-2026) sobre lo que decía esta sección: no reutilizar el venv si
  cambiaba la rueda, lo que obligaba a bajar de internet toda la lista por un cambio en Rust.
* Una rueda que falta, no cuadra con su huella o no instala es una falla de bibliotecas: en
  `actualizar.sh`, `fallar_preparando` (no se cambió nada); en `instalar.sh`, se detiene con el
  mensaje. No se instala «sin Rust» en silencio: el respaldo de §4.2 es para un fallo inesperado
  al cargar, no un modo de instalación.
* `comprobar.sh`: `[bien] El escritor .xlsx rápido (Rust) está instalado.` o `[MAL]` (la aplicación
  funciona, más lenta, y dice qué hacer: repetir `actualizar.sh` con un `.zip` que lleve
  `ruedas/`), comprobado con `import cruce_xlsx` como `cruce`. `--pruebas` instala la rueda en su
  entorno aparte, pasa la suite con ella y mide una descarga con los dos escritores.

### 5.4 Windows y Linux sin instalar

* `iniciar.bat`: tras el bloqueado, la rueda `win_amd64` con `--no-index --no-deps`; si no está,
  aviso y sigue (escribe con xlsxwriter).
* `iniciar.sh`: la `aarch64` si la máquina es `aarch64`; si no, aviso y sigue.

## 6. Pruebas y medición

* `test_generacion_salida.py`:
  * **Equivalencia**: el mismo DataFrame por las dos vías, abiertas con openpyxl y comparadas:
    valor y tipo de cada celda; fuente, relleno y borde de la cabecera; fila fija; autofiltro;
    anchos; relleno de las sombreadas; formato de número de las fechas con y sin sombra. Casos:
    todos los tipos admitidos, nulos, textos con caracteres de control y emojis, un texto de
    32 767 caracteres, fórmulas escapadas, `#N/A`, `=1+1`, varias hojas, hoja sin filas, sólo
    cabecera, columna de grupo con nulos.
  * **Respaldo**: sin el módulo (import simulado que falla) y con un tipo no admitido, la salida
    sale por xlsxwriter, igual, con su aviso y sin datos en el registro.
  * **Atómico**: un error a mitad no deja ni el archivo ni el parcial.
  * Si `cruce_xlsx` no está instalado donde corren las pruebas, las de equivalencia se saltan con
    `pytest.skip("cruce_xlsx no está instalado: construir_rust.ps1")`; las de respaldo, no.
* `test_scripts.py`: el `.zip` lleva `ruedas/` con las dos ruedas y `SHA256SUMS`, y no lleva
  `backend/rust/target/`; `instalar.sh` y `actualizar.sh` instalan con `--no-index --no-deps` tras
  `sha256sum -c`, y el venv reutilizado mira también la huella; `comprobar.sh` hace el import como
  `cruce`; `construir_rust.ps1` con BOM y saltos de Windows; `iniciar.bat` y `iniciar.sh` instalan
  la rueda si está.
* `cargo test` y `cargo clippy -- -D warnings` en el crate (lo propio de Rust: tipos, nulos,
  parcial). Lo importante lo cubre pytest.
* `benchmark.py --descarga --escritor rust|xlsxwriter`; las cifras de las dos vías a CLAUDE.md y
  al README.
* Al terminar: pytest, ruff, mypy, `npm run verificar` (sin cambios en la interfaz) y la Pi.

## 7. Documentación

* CLAUDE.md: `backend/rust/` y `construir_rust.ps1` en «Estructura»; en «Dependencias», la lista
  de Rust (`Cargo.lock`) y maturin/zig, y cómo añadir una dependencia de Rust (editar
  `Cargo.toml`, `cargo update -p`, reconstruir las dos ruedas, pruebas); una fila en «Decisiones ya
  tomadas» (Rust sólo aquí y por qué, Arrow y `abi3`, el respaldo, la rueda cruzada con zig); las
  cifras de pruebas y de la descarga.
* README: compilar las ruedas antes de empaquetar (requisitos: Rust con el destino de ARM,
  `requirements-dev.txt`), la línea nueva de `comprobar.sh` y las cifras.

## 8. Fuera de alcance

* Las copias con formato (§2.2, punto 2): otra spec.
* Reescribir en Rust el cruce, duplicados o la lectura (§2.1).
* Compilar en la Pi o bajar ruedas de internet al instalar.
* Quitar xlsxwriter: sigue como respaldo.

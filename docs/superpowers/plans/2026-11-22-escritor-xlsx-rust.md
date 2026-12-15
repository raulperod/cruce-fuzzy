# Escritor `.xlsx` en Rust — plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Que las descargas `.xlsx` (`escribir_xlsx`, `escribir_libro_xlsx`) se escriban con un módulo de Rust, de 5 a 10 veces más rápido, con xlsxwriter de respaldo, y que el módulo se compile en la PC y se instale en la Pi sin internet ni compilador.

**Architecture:** Un crate PyO3 (`backend/rust/cruce_xlsx`) recibe cada hoja ya preparada por polars (escape, sombreado, anchos) como flujo Arrow y la escribe con `rust_xlsxwriter` en memoria constante. `generacion_salida.py` lo usa si se importó y cae al código de hoy si no está o rechaza un tipo o valor. `construir_rust.ps1` compila dos ruedas `abi3-py313` (Windows y `manylinux_2_28_aarch64` con zig) a `ruedas/` con `SHA256SUMS`; el `.zip` las lleva y los scripts de la Pi las instalan con `--no-index --no-deps` tras comprobar la huella.

**Tech Stack:** Rust 1.99 (en la PC), PyO3 con `abi3-py313`, `pyo3-arrow` (lee `__arrow_c_stream__`), `rust_xlsxwriter`, maturin y `ziglang` (sólo desarrollo); Python 3.13/3.14, polars 1.44.1, xlsxwriter 3.2.9 (respaldo), pytest, bash de la Pi.

**Spec:** `docs/superpowers/specs/2026-11-22-escritor-xlsx-rust-design.md`

## Global Constraints

- Todo en español: código Rust y Python, nombres, comentarios, mensajes, commits. Excepción: nombres impuestos por bibliotecas.
- El archivo descargado se ve igual que hoy: cabecera negrita, fondo `#EEF2F7`, borde 1; fila 1 fija; autofiltro de (0,0) a (`max(alto, 1)`, ancho − 1); ancho de columna `min(max(len(nombre) + 4, 12), 45)`; sombreadas con fondo `#F2F2F2`; fechas y fechas con hora `yyyy-mm-dd`, también sombreadas; tope 1 048 575 filas comprobado antes de crear nada.
- `escapar_formulas` sigue siendo el único sitio del escape (regla 7 de seguridad); Rust nunca convierte un texto en fórmula, número ni enlace.
- Registros del servidor: sólo metadatos, nunca valores ni nombres de columna (regla 4).
- La Pi no compila ni baja nada para la rueda: `pip install --no-index --no-deps` de `ruedas/*_aarch64.whl` tras `sha256sum -c`.
- `ruedas/` va en el `.zip` y no en git; `backend/rust/cruce_xlsx/target/` en ninguno. Las dos reglas en `.gitignore` y en `empaquetar.ps1`.
- Versiones exactas: `=` en `Cargo.toml`, `Cargo.lock` en git; `maturin==` y `ziglang==` en `requirements-dev.txt` (no en los bloqueados).
- `.sh` con saltos de Unix, sin BOM, `set -euo pipefail`; `.ps1` con BOM y saltos de Windows.
- Antes de dar por terminada cada tarea: pytest, ruff y mypy en verde (desde `backend/`).
- Criterio de éxito: peor caso de `benchmark.py --descarga` (1 048 575 × 23) por debajo de 20 s en la PC (hoy 85,5 s). Si la mejora es menor de 3 veces, parar y avisar antes de la tarea 4.

## Review Focus

- **Un `NaN` o infinito en una columna decimal**: hoy xlsxwriter falla con ellos (`write_number` sin `nan_inf_to_errors`); el de Rust no debe escribir algo distinto en silencio. Esperado: Rust lanza `ValorNoAdmitido`, se cae al respaldo y el comportamiento es el de hoy. Prueba en la tarea 2.
- **Un texto de más de 32 767 caracteres**: xlsxwriter lo corta a 32 767 (caracteres de Python) con un aviso; `rust_xlsxwriter` da error. Esperado: Rust lo corta igual y el archivo sale igual. Prueba en las tareas 1 y 2.
- **Textos con caracteres de control o que parecen escapes de Excel** (`"\x0b"`, `"_x0041_"`): los dos escritores deben dejar en la celda el mismo texto al leerlo con openpyxl. Prueba de equivalencia en la tarea 2.
- **Una rueda nueva con la misma lista de bibliotecas**: `actualizar.sh` reutiliza el venv y, si no mira la huella, se quedaría con el módulo viejo. Esperado: reinstala sólo la rueda. Prueba en la tarea 4.
- **Un `.zip` hecho tras cambiar el Rust sin volver a compilar**: esperado, `empaquetar.ps1` recompila o falla, nunca empaqueta ruedas viejas. Prueba en la tarea 3.

---

### Task 1: El crate `cruce_xlsx` y su rueda de Windows en el entorno de desarrollo

**Files:**
- Create: `backend/rust/cruce_xlsx/Cargo.toml`, `backend/rust/cruce_xlsx/pyproject.toml`, `backend/rust/cruce_xlsx/src/lib.rs`, `backend/rust/cruce_xlsx/Cargo.lock` (lo genera cargo)
- Modify: `backend/requirements-dev.txt`, `.gitignore`

**Interfaces:**
- Produces (módulo de Python `cruce_xlsx`):
  - `escribir_libro(ruta: str, hojas: list[tuple[str, Any, Any | None, list[float]]]) -> None`. Cada hoja: `(nombre, datos, sombreado, anchos)`; `datos` y `sombreado` son objetos con `__arrow_c_stream__` (un `pl.DataFrame` y un `pl.Series` booleana de igual longitud, o `None`); `anchos` uno por columna.
  - Excepciones: `cruce_xlsx.NoAdmitido(Exception)` y sus hijas `TipoNoAdmitido`, `ValorNoAdmitido`. Mensaje: sólo el tipo Arrow o la clase de valor («decimal no finito»), nunca el dato. Errores de disco: `OSError`.

- [ ] **Step 1: Dependencias de desarrollo y exclusiones.** Añadir a `backend/requirements-dev.txt` `maturin==<última estable>` y `ziglang==<última estable>` (instalarlas en `backend/.venv` y fijar lo instalado). En `.gitignore`: `backend/rust/cruce_xlsx/target/` y `ruedas/`, con su comentario. `rustup target add aarch64-unknown-linux-gnu` (se usará en la tarea 3).

- [ ] **Step 2: Escribir las pruebas de Rust que fallan** (`#[cfg(test)]` en `src/lib.rs`, sobre una función interna `escribir_hojas(ruta: &Path, hojas: &[HojaArrow]) -> Result<(), ErrorEscritura>` que no toca Python), con `RecordBatch` construidos a mano:
  - `escribe_cabecera_y_tipos`: utf8, int64, uint32, float64, bool, date32, timestamp(µs) y nulos → archivo existe y no hay `.parcial`.
  - `corta_textos_largos`: un texto de 40 000 caracteres se escribe sin error (cortado a 32 767 caracteres Unicode).
  - `rechaza_tipo_desconocido`: una columna `duration` → `ErrorEscritura::TipoNoAdmitido("duration[µs]"…)` y no queda ni el archivo ni el `.parcial`.
  - `rechaza_decimal_no_finito`: `f64::NAN` → `ValorNoAdmitido`, sin archivo.
  - `hoja_sin_columnas`: ancho 0 no escribe autofiltro ni anchos y no falla.

- [ ] **Step 3: Comprobar que fallan.** Run: `cargo test` en `backend/rust/cruce_xlsx` → no compila / falla.

- [ ] **Step 4: Implementar.**
  - `Cargo.toml`: `crate-type = ["cdylib", "rlib"]`; `pyo3` (`abi3-py313`, `extension-module` como feature por defecto de maturin), `pyo3-arrow`, `rust_xlsxwriter` (con `constant_memory`), `arrow-array`/`arrow-schema` compatibles con `pyo3-arrow`; todas con `=versión`.
  - `pyproject.toml`: `[build-system] requires = ["maturin==<la del paso 1>"]`, `[project] name = "cruce-xlsx"`, `requires-python = ">=3.13"`, `[tool.maturin] features = ["pyo3/extension-module"]`.
  - Por hoja, en este orden: hoja con memoria constante; formato de cabecera (negrita, `#EEF2F7`, borde fino); `set_freeze_panes(1, 0)`; si hay columnas, autofiltro y `set_column_width` con `anchos`; cabecera con los nombres del esquema; filas recorriendo los lotes del flujo, cada celda según su tipo, con el formato sombreado (`#F2F2F2`; para fechas, `#F2F2F2` + `yyyy-mm-dd`) si `sombreado[i]`. Fechas sin sombra con un formato `yyyy-mm-dd`. Enteros y decimales como número (`f64`), booleanos como booleano, nulos sin escribir.
  - Textos con `write_string` (nunca `write`): sin conversión a fórmula ni enlace.
  - Escribe en `ruta + ".parcial"`, renombra al terminar; ante error, borra el parcial.
  - `#[pymodule] fn cruce_xlsx`: registra `escribir_libro` y las tres excepciones (`create_exception!`), traduce `ErrorEscritura` a ellas o a `PyOSError`. Suelta el GIL mientras escribe (`py.allow_threads`), porque la llamada va en un hilo de las colas.

- [ ] **Step 5: Pasan y sin avisos.** Run: `cargo test` y `cargo clippy --all-targets -- -D warnings` → verde.

- [ ] **Step 6: Instalar en el entorno de desarrollo.** Run desde `backend/rust/cruce_xlsx`: `..\..\.venv\Scripts\python.exe -m maturin build --release -o ..\..\..\ruedas` y `..\..\.venv\Scripts\python.exe -m pip install --no-index --no-deps --force-reinstall ..\..\..\ruedas\cruce_xlsx-*-win_amd64.whl`. Expected: `python -c "import cruce_xlsx; print(cruce_xlsx.escribir_libro)"` imprime la función.

- [ ] **Step 7: Commit** (`backend/rust/cruce_xlsx` sin `target/`, `requirements-dev.txt`, `.gitignore`): «Escritor .xlsx en Rust: el crate cruce_xlsx».

### Task 2: `generacion_salida.py` escribe con Rust y cae a xlsxwriter

**Files:**
- Modify: `backend/servicios/generacion_salida.py:359-477` (`_libro_xlsx`, `_escribir_hoja`, `escribir_xlsx`, `escribir_libro_xlsx`, `_filas_sombreadas`)
- Test: `backend/tests/test_generacion_salida.py`

**Interfaces:**
- Consumes: `cruce_xlsx.escribir_libro`, `cruce_xlsx.NoAdmitido` (tarea 1).
- Produces (internas, en `generacion_salida`):
  - `HojaPreparada` (dataclass congelada): `nombre: str`, `datos: pl.DataFrame` (ya escapado), `sombreado: pl.Series | None`, `anchos: list[float]`.
  - `_preparar_hoja(nombre: str, marco: pl.DataFrame, columna_grupo: str | None) -> HojaPreparada`.
  - `_filas_sombreadas(marco, columna_grupo) -> pl.Series | None` (antes `list[bool]`; misma regla: alterna al cambiar de valor; `None` sin grupo).
  - `_escribir_con_rust(ruta: Path, hojas: list[HojaPreparada]) -> None` y `_escribir_con_xlsxwriter(ruta: Path, hojas: list[HojaPreparada]) -> None` (el código de hoy, que lee de `HojaPreparada`).
  - `_cruce_xlsx: ModuleType | None`, importado al cargar el módulo con `try/except ImportError`.
  - Las públicas no cambian de firma.

- [ ] **Step 1: Escribir las pruebas que fallan** en `test_generacion_salida.py`, con un ayudante `_leer_todo(ruta) -> dict` que abre con openpyxl y devuelve, por hoja: valores y `data_type` de cada celda, fuente/relleno/borde de la cabecera, `freeze_panes`, `auto_filter.ref`, anchos de columna, relleno y `number_format` de cada celda de datos. Y un fixture `escritores` que escribe el mismo caso dos veces (forzando `_cruce_xlsx = None` con `monkeypatch` para la segunda) y se salta con `pytest.skip("cruce_xlsx no está instalado: construir_rust.ps1")` si el módulo falta.
  - `test_rust_y_xlsxwriter_dan_el_mismo_libro` (parametrizada): todos los tipos admitidos con nulos; textos `"\x0b"`, `"_x0041_"`, `"😀"`, `"=1+1"`, `"#N/A"`, `"+1"`; columna de grupo con nulos y sombreado; fechas con y sin sombra; hoja sin filas; sólo cabecera; marco sin columnas. Assert: `_leer_todo(rust) == _leer_todo(xlsxwriter)`.
  - `test_rust_y_xlsxwriter_cortan_igual_un_texto_largo`: 40 000 caracteres → misma celda en los dos (32 767).
  - `test_libro_de_varias_hojas_igual_por_las_dos_vias`: `escribir_libro_xlsx` con tres hojas.
  - `test_sin_modulo_escribe_con_xlsxwriter_y_avisa` (no se salta): `_cruce_xlsx = None`; el archivo sale; `caplog` tiene una vez «escritor xlsx de respaldo: no instalado» y ningún valor ni nombre de columna.
  - `test_tipo_no_admitido_cae_al_respaldo`: columna `pl.Duration` → archivo escrito, aviso con «tipo no admitido» (se salta sin módulo).
  - `test_decimal_no_finito_hace_lo_de_hoy`: `float("nan")` → la misma excepción que lanza hoy xlsxwriter (se salta sin módulo).
  - `test_error_a_mitad_no_deja_archivo`: un `OSError` del módulo (destino en una carpeta que no existe) → sin `ruta` ni `ruta.parcial`, sin respaldo.
  - `test_el_libro_de_rust_lo_abre_openpyxl_para_reglas`: `load_workbook` sobre la salida de Rust y guardar una copia no falla.

- [ ] **Step 2: Comprobar que fallan.** Run: `.venv\Scripts\python.exe -m pytest tests/test_generacion_salida.py -v` → fallan las nuevas (no existe `_cruce_xlsx`).

- [ ] **Step 3: Implementar.** `escribir_xlsx` y `escribir_libro_xlsx`: topes → `_preparar_hoja` por hoja → `_escribir_con_rust` si `_cruce_xlsx` no es `None`; `NoAdmitido` → aviso y `_escribir_con_xlsxwriter`; sin módulo → aviso y respaldo. El aviso con `logger.warning` una sola vez por proceso y motivo (un `set` de motivos ya avisados). Rust recibe `hoja.datos` y `hoja.sombreado` tal cual (tienen `__arrow_c_stream__`) y lo llama dentro del hilo de la generación, como hoy.

- [ ] **Step 4: Pasan.** Run: `.venv\Scripts\python.exe -m pytest tests/test_generacion_salida.py tests/test_api.py tests/test_api_duplicados.py tests/test_api_union.py tests/test_api_comparacion.py tests/test_api_consolidacion.py tests/test_api_limpieza.py tests/test_api_reglas.py -q` → verde; después la suite entera, ruff y mypy.

- [ ] **Step 5: Medir antes de seguir.** Añadir a `tests/benchmark.py` la opción `--escritor {rust,xlsxwriter}` (por defecto `rust`; con `xlsxwriter` fuerza `_cruce_xlsx = None`) para `--descarga`. Run: `.venv\Scripts\python.exe tests\benchmark.py --descarga --escritor rust` y `--escritor xlsxwriter`. Expected: Rust < 20 s y al menos 3 veces menos que xlsxwriter. **Si no, parar y avisar a la persona usuaria con las cifras.**

- [ ] **Step 6: Commit**: «Descargas .xlsx: con el escritor de Rust y xlsxwriter de respaldo».

### Task 3: Compilar las dos ruedas y empaquetarlas

**Files:**
- Create: `construir_rust.ps1` (raíz; BOM, saltos de Windows)
- Modify: `empaquetar.ps1`, `.gitattributes` si hiciera falta para `SHA256SUMS`
- Test: `backend/tests/test_scripts.py`

**Interfaces:**
- Produces: `ruedas/cruce_xlsx-<v>-cp313-abi3-win_amd64.whl`, `ruedas/cruce_xlsx-<v>-cp313-abi3-manylinux_2_28_aarch64.whl`, `ruedas/SHA256SUMS` (líneas `<hex>  <nombre>`, saltos de Unix, sin BOM), ordenadas por nombre.

- [ ] **Step 1: Escribir las pruebas que fallan** en `test_scripts.py`:
  - `test_construir_rust_tiene_bom_y_saltos_de_windows` y `test_construir_rust_compila_las_dos_ruedas` (texto: los dos `--target`, `--zig`, `--compatibility manylinux_2_28`, escribe `SHA256SUMS`, borra las ruedas viejas, mensajes en español si faltan `cargo`, el destino o maturin).
  - `test_zip_lleva_las_ruedas_y_no_target`: con el proyecto de prueba de las pruebas del `.zip` (ruedas y `SHA256SUMS` falsos en `ruedas/`, un archivo en `backend/rust/cruce_xlsx/target/`), el `.zip` lleva `ruedas/` byte a byte y no lleva `target/`. Al proyecto de prueba se le dan ruedas más nuevas que el código para que no compile.
  - `test_empaquetar_recompila_si_el_rust_es_mas_nuevo` y `test_empaquetar_falla_sin_poder_compilar`: con un `src/lib.rs` más nuevo que las ruedas y un `construir_rust.ps1` falso que (a) deja ruedas nuevas → se usan, (b) sale con 1 → `empaquetar.ps1` sale distinto de 0 y no deja `.zip`.

- [ ] **Step 2: Comprobar que fallan.** Run: `.venv\Scripts\python.exe -m pytest tests/test_scripts.py -k "rust or ruedas" -v` → FAIL.

- [ ] **Step 3: Implementar.** `construir_rust.ps1 [-Raiz <carpeta>]`: comprobaciones, borrar `ruedas\cruce_xlsx-*.whl`, `maturin build --release --target x86_64-pc-windows-msvc -o ruedas` y `--target aarch64-unknown-linux-gnu --zig --compatibility manylinux_2_28 -o ruedas`, `SHA256SUMS` con `Get-FileHash` en minúsculas y `[IO.File]::WriteAllText` con `\n` y UTF-8 sin BOM; sale con 1 ante cualquier falla. `empaquetar.ps1`: `target` a las carpetas excluidas (sólo bajo `backend\rust`), y antes de empaquetar, si falta alguna de las dos ruedas o `SHA256SUMS`, o algún archivo de `backend\rust\cruce_xlsx` fuera de `target` es más nuevo que la rueda más vieja, llama a `construir_rust.ps1` y para si falla. Actualizar la cabecera de `empaquetar.ps1` (qué va y qué no).

- [ ] **Step 4: Pasan.** Run: la misma orden → PASS; `test_scripts.py` entero, ruff, mypy.

- [ ] **Step 5: De verdad.** Run: `.\construir_rust.ps1` en la raíz. Expected: las dos ruedas y `SHA256SUMS`; `python -m zipfile -l ruedas\*aarch64.whl` lista `cruce_xlsx/cruce_xlsx.abi3.so`.

- [ ] **Step 6: Commit**: «Ruedas de Rust: construir_rust.ps1 y el .zip las lleva».

### Task 4: Instalar la rueda en la Pi, en Windows y en Linux

**Files:**
- Modify: `despliegue/comun.sh` (nueva `instalar_rueda_rust`, `MARCA_RUEDA`, `instalar_entorno_python`), `actualizar.sh` (`preparar_la_nueva`), `instalar.sh:145-155`, `comprobar.sh` (sección «Servicios»), `iniciar.sh:112-120`, `iniciar.bat:66`, `docs/superpowers/specs/2026-11-22-escritor-xlsx-rust-design.md` (§5.3, ver Step 3)
- Test: `backend/tests/test_scripts.py`

**Interfaces:**
- Consumes: `ruedas/*_aarch64.whl`, `ruedas/*win_amd64.whl` y `ruedas/SHA256SUMS` (tarea 3).
- Produces (en `comun.sh`):
  - `MARCA_RUEDA=rueda-rust-instalada.txt` (en `venv/`): la línea de `SHA256SUMS` de la rueda instalada.
  - `linea_rueda_arm DESTINO` → imprime la línea de `DESTINO/ruedas/SHA256SUMS` cuyo nombre acaba en `_aarch64.whl`, o devuelve 1 si no hay exactamente una.
  - `instalar_rueda_rust DESTINO` → `sha256sum -c` de esa línea (desde `DESTINO/ruedas`), `DESTINO/venv/bin/python -m pip install --disable-pip-version-check --no-input --no-index --no-deps --force-reinstall` de la rueda, `pip check`, y escribe la marca. Devuelve 1 con un mensaje en español en cada falla (no llama a `fallar`: la llaman desde subshells y desde `fallar_preparando`).

- [ ] **Step 1: Escribir las pruebas que fallan** en `test_scripts.py`:
  - `test_instalar_entorno_python_instala_la_rueda_tras_el_bloqueado`: en `comun.sh`, `instalar_entorno_python` llama a `instalar_rueda_rust` después del `pip install -r` y antes de copiar `MARCA_VENV`, y falla si devuelve 1.
  - `test_instalar_rueda_rust_comprueba_la_huella_y_no_baja_nada`: `sha256sum -c`, `--no-index --no-deps`, nunca `--index-url`/`pip download`; y ejecutada con bash (con un `python` falso que apunta sus argumentos): una huella que no cuadra devuelve 1 sin llamar a pip; una buena instala y escribe la marca.
  - `test_actualizar_reinstala_la_rueda_si_cambio_su_huella`: en `preparar_la_nueva`, con la lista igual, tras `reutilizar_venv` se compara la marca con `linea_rueda_arm DIR_NUEVA` y, si difieren, `instalar_rueda_rust "$DIR_NUEVA"` o `fallar_preparando`.
  - `test_instalacion_cortada_instala_la_rueda_en_el_entorno_aprovechado` (`instalar.sh`).
  - `test_comprobar_mira_el_escritor_de_rust`: `como_cruce "$DIR_CODIGO/venv/bin/python" -c 'import cruce_xlsx'` con `[bien] El escritor .xlsx rápido (Rust) está instalado.` y `mal` que dice que funciona más lento y que se repita `actualizar.sh` con un `.zip` que lleve `ruedas/`.
  - `test_comprobar_pruebas_mide_la_descarga_con_los_dos_escritores`: `--pruebas`, tras `--concurrencia` y en el mismo entorno aislado, lanza `benchmark.py --descarga --escritor rust` y `--escritor xlsxwriter`, con la falla de cada uno contada con `if` y sus cifras sin compararlas con las de la PC.
  - `test_iniciar_bat_instala_la_rueda_si_esta` y `test_iniciar_sh_instala_la_rueda_en_arm`: `--no-index --no-deps`; sin rueda, aviso y sigue; `iniciar.bat` sigue en ASCII con saltos de Windows.

- [ ] **Step 2: Comprobar que fallan.** Run: `.venv\Scripts\python.exe -m pytest tests/test_scripts.py -k "rueda or escritor_de_rust" -v` → FAIL.

- [ ] **Step 3: Implementar** según las Interfaces. Cambio sobre la spec (§5.3 decía reutilizar el venv sólo si no cambian ni la lista ni la rueda): con la lista igual se reutiliza el venv y se reinstala **sólo la rueda** si su huella cambió, sin internet; actualizar §5.3 de la spec con esta frase. En `iniciar.bat`, tras la línea 66: si existe `ruedas\cruce_xlsx-*-win_amd64.whl`, `pip install --no-index --no-deps --force-reinstall --quiet` (con un `for` de cmd para el comodín); si no, un aviso en ASCII y sigue. En `iniciar.sh`, lo mismo con la `aarch64` sólo si `uname -m` es `aarch64`.

- [ ] **Step 4: Pasan.** Run: `test_scripts.py` entero, la suite, ruff, mypy.

- [ ] **Step 5: Commit**: «Instalación: la rueda de Rust en la Pi, en iniciar.bat e iniciar.sh, y comprobar.sh».

### Task 5: Documentación y cifras

**Files:**
- Modify: `CLAUDE.md`, `README.md`

- [ ] **Step 1: CLAUDE.md.** «Estructura»: `backend/rust/cruce_xlsx` y `construir_rust.ps1`, y en el párrafo del `.zip` que `ruedas/` va en el `.zip` y no en git, como `frontend/dist`. «Dependencias»: una fila para `Cargo.lock` en la tabla (la quinta lista) y un apartado «Añadir o subir una dependencia de Rust» (editar `Cargo.toml` con `=`, `cargo update -p`, `cargo test`, `construir_rust.ps1`, la suite con la rueda nueva instalada en `.venv`). «Comandos»: `construir_rust.ps1`, `cargo test`/`clippy`. Trampa nueva junto a la de `iniciar.bat`: sin la rueda instalada en `.venv`, las pruebas de equivalencia se saltan. «Decisiones ya tomadas»: una fila «Las descargas `.xlsx` con un módulo de Rust (`cruce_xlsx`)» con el porqué (§2 de la spec: perfil, lo que no se reescribe y por qué), Arrow y `abi3-py313`, el respaldo, zig sin Docker, la rueda obligatoria al instalar, la reinstalación sólo de la rueda y las copias con formato pendientes. «Cifras de referencia»: la tabla de la descarga con las dos vías medidas en la tarea 2. Tabla de pruebas y total con `cuentas.py --arreglar` (scratchpad) y las filas de `test_generacion_salida.py` y `test_scripts.py` con lo nuevo.
- [ ] **Step 2: README.** Compilar las ruedas antes de empaquetar (requisitos: Rust con `aarch64-unknown-linux-gnu`, `requirements-dev.txt`), la línea nueva de `comprobar.sh`, las cifras de la descarga y la tabla de pruebas igual que en CLAUDE.md.
- [ ] **Step 3: Comprobar.** pytest (incluido el control de caracteres de los `.md` de `test_scripts.py`), ruff, mypy, `npm run verificar` en `frontend/`.
- [ ] **Step 4: Commit**: «Documentación del escritor .xlsx en Rust».

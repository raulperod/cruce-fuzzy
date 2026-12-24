# Dependencias

Parte de las convenciones de [CLAUDE.md](../../CLAUDE.md).

Hay **cinco** listas y cada una tiene su papel. Confundirlas es el error fácil:

| Archivo | Para qué | Quién lo edita |
|---|---|---|
| `requirements.txt` | Lo que se usa **directamente**, con su versión | A mano, al añadir o subir una dependencia |
| `requirements-bloqueado.txt` | Las versiones **exactas probadas** (Windows), indirectas incluidas | Se **regenera**, nunca se edita a mano |
| `requirements-bloqueado-linux.txt` | La de Raspberry Pi (Linux ARM, Python 3.13). Se deriva de la de Windows: mismas versiones, sólo cambia lo de plataforma (hoy, `uvloop`); se comprueba que todo tenga rueda ARM | Se **deriva** de la de Windows al cambiar ésta |
| `requirements-dev.txt` | Lo anterior más pytest, ruff y mypy, y `maturin` y `ziglang` (versiones exactas) para compilar las ruedas de Rust; no van al bloqueado: no se usan al ejecutar | A mano |
| `backend/rust/cruce_xlsx/Cargo.lock` | Las versiones exactas de las dependencias de Rust, indirectas incluidas | Lo escribe `cargo`; va en git |

**Se instala y se despliega desde el bloqueado** (el de Windows con
`iniciar.bat`, el de Linux en la Raspberry, con `pip install --no-deps` y
`pip check`), no desde `requirements.txt`. Eso hace `iniciar.bat` y eso dice el
README.

### Por qué existe el bloqueado

Fijar sólo las directas no basta. Las indirectas (`anyio`, `starlette`,
`click`…) quedaban libres, y una instalación limpia meses después trae otras
versiones. **Pasó de verdad**: al recrear el entorno desde cero, `anyio` subió
de 4.14.2 a 4.15.1, dejó obsoleto un alias que starlette todavía usa, y la suite
de pruebas dejó de arrancar. Con el bloqueado, lo que se instala es exactamente
lo que se probó.

### Añadir o subir una dependencia

En este orden, sin saltarse el último paso:

1. Editarla en `requirements.txt` con su versión exacta (`==`).
2. Instalarla en el entorno de trabajo.
3. **Pasar el control de calidad completo**: pytest, ruff y mypy.
4. **Regenerar el bloqueado en un entorno limpio**, porque en el de trabajo
   están además las herramientas de desarrollo:

```
python -m venv .tmp
.tmp\Scripts\python.exe -m pip install -r requirements.txt
.tmp\Scripts\python.exe -m pip freeze | Set-Content cierre.txt -Encoding ascii
```

Después se pega `cierre.txt` bajo la cabecera explicativa de
`requirements-bloqueado.txt` y se borra `.tmp`.

`Set-Content -Encoding ascii` y no `>`: PowerShell añade una marca de orden de
bytes al redirigir, y esa marca deja la primera línea ilegible para pip. Costó
descubrirlo porque el archivo *parece* correcto al mirarlo.

5. **Actualizar también `requirements-bloqueado-linux.txt`** con las mismas
   versiones (y, si la nueva dependencia arrastra algo propio de una
   plataforma, ese paquete; mírese su `METADATA`: líneas `Requires-Dist` con
   `sys_platform`). Pasar `tests\test_dependencias.py`, que exige mismas
   versiones y que la diferencia sea sólo la conocida.
6. **Volver a comprobar que todo tiene rueda para Linux ARM** (en la Raspberry
   no hay compilador). Desde `backend/`, en una carpeta que luego se borra:

```
.venv\Scripts\python.exe -m pip download --only-binary=:all: --no-deps --platform manylinux_2_28_aarch64 --platform manylinux_2_17_aarch64 --platform manylinux2014_aarch64 --python-version 3.13 --implementation cp -r requirements-bloqueado-linux.txt -d ruedas_arm
```

Debe bajarlo todo, sin ningún `.tar.gz`. Si un paquete sólo trae código fuente,
no se puede instalar en la Pi: se busca otra versión o se descarta.

> Nunca `pip install algo` y seguir adelante: si no está en los tres archivos
> (`requirements.txt` y los dos bloqueados), la siguiente instalación limpia no
> lo tendrá y la falla aparecerá en la máquina de destino, no aquí.

### Añadir o subir una dependencia de Rust

1. Editarla en `backend/rust/cruce_xlsx/Cargo.toml` con su versión exacta (`=`); las de Arrow,
   las mismas que usa `pyo3-arrow`.
2. `cargo update -p <paquete>` si es una subida, para que `Cargo.lock` cambie sólo lo necesario.
3. `cargo test` y `cargo clippy -- -D warnings` en el crate.
4. `.\scripts\construir_rust.ps1`: reconstruye las dos ruedas. Si cambia la versión de Rust,
   también `VERSION_RUST` en `.github/workflows/pruebas.yml`.
5. Instalar la rueda de Windows nueva en `.venv` (`pip install --force-reinstall --no-deps`
   con el `.whl` `win_amd64` de `ruedas\`) y pasar pytest, ruff y mypy **con ella instalada**: sin
   ella las pruebas de equivalencia se saltan y no se vería una diferencia con xlsxwriter.

### Sobre la versión de Python

Verificado sobre **3.13.14 y 3.14.7**. Ojo: el `python` del PATH puede cambiar
sin avisar —en esta máquina pasó de 3.13 a 3.14 entre dos ejecuciones—, así que
al recrear el entorno conviene mirar qué versión salió antes de dar por bueno
que «el entorno es el de siempre».

### Trampa de `iniciar.bat`

Instala **sólo lo de ejecución**. Es lo correcto para quien usa la aplicación,
pero si se ejecuta en una máquina de desarrollo deja el entorno sin pytest, ruff
ni mypy. Se reponen con `pip install -r requirements-dev.txt`.

### Trampa de la rueda de Rust

Sin la rueda de `cruce_xlsx` instalada en `.venv`, las pruebas de equivalencia de
`test_generacion_salida.py` **se saltan** (con un `skip`, no fallan) y la suite sale en verde sin
haber probado el escritor de Rust. Tras compilarlo o recrear el entorno, instálela
(`pip install --no-index --no-deps --force-reinstall` con el `.whl` `win_amd64` de `ruedas\`) y
mire que ese `skip` ya no sale.

### El puerto de `iniciar.bat` es al azar, no "el primero libre que dé Windows"

Sin argumento, el script sortea un número entre 20000 y 65000 y comprueba que
esté libre antes de usarlo; si el sorteo falla veinte veces seguidas, cae al
8000 de siempre.

**No** se usa `TcpListener` con puerto `0` (pedirle a Windows "cualquiera
libre"), que parecía la forma obvia de hacerlo. Se probó y falla el caso de
uso real: si se para el servidor y se arranca otro enseguida, Windows suele
devolver el mismo puerto que se acaba de soltar, porque nadie más lo tomó en
medio. Es "libre", pero no es al azar — dos ejecuciones seguidas salían con el
mismo número. Sortear el número primero y sólo comprobar disponibilidad
después sí da variedad real; verificado con `Get-NetTCPConnection` lanzando el
script varias veces seguidas y con dos instancias vivas a la vez en puertos
distintos.

# Convenciones de CRUCE_FUZZY

El [README](README.md) explica qué hace la aplicación y cómo se instala; este documento, cómo se
trabaja en ella. El detalle está en `docs/convenciones/` y no se carga solo.

## Qué leer antes de tocar cada cosa

| Si va a tocar | Lea antes |
|---|---|
| Un comportamiento que ya existe, o algo que parece raro o mejorable | Busque su tema con Grep en [decisiones.md](docs/convenciones/decisiones.md): una fila por decisión, con su motivo y su coste. Son 247 y no se reabren sin datos nuevos que las contradigan |
| Rutas, subidas, descargas, acceso, registros o `config.py` | [seguridad.md](docs/convenciones/seguridad.md) |
| `consolidacion.py`, `escritura_base.py` o `rutas/consolidacion.py` | [consolidacion.md](docs/convenciones/consolidacion.md) |
| El cruce, los duplicados, las descargas o las colas de tareas | [rendimiento.md](docs/convenciones/rendimiento.md), con las cifras para detectar regresiones |
| Cualquier pantalla: colores, piezas, textos de botones o animaciones | [diseno.md](docs/convenciones/diseno.md), el ui-kit |
| Dependencias de Python o de Rust, o recrear el entorno | [dependencias.md](docs/convenciones/dependencias.md) |
| Un servicio o una ruta nuevos, `scripts/`, `despliegue/` o el `.zip` | [estructura.md](docs/convenciones/estructura.md) |

Las filas de `decisiones.md` empiezan casi siempre por su tema («Limpiar:», «Reglas:», «Comparar:»…)
o citan la función o el archivo. Una decisión nueva se añade ahí, no aquí.

## Repositorio público

Nada de una instalación concreta entra en git, tampoco en la documentación ni en las pruebas: ni IPs,
dominios, cuentas, nombres de otros proyectos, huellas de certificados ni rutas locales. Se escribe con
valores de ejemplo, porque lo que se sube ya no se puede retirar. Lo comprueban los hooks de
`.githooks/`; no se saltan con `--no-verify` y, si frenan algo, se corrige el texto.

## Idioma

**Todo en español**: código, nombres de variables y funciones, comentarios,
docstrings, mensajes de la interfaz, mensajes de error, commits y documentación.
Sin mezclar. Las únicas excepciones son las palabras reservadas del lenguaje y
los nombres que imponen las bibliotecas (`ratio`, `token_sort_ratio`, `dtype`).

Los mensajes de error los lee **personal no técnico**: deben decir qué pasó y
qué hacer, no qué excepción se lanzó. Compare:

```python
# mal
raise ValueError("invalid delimiter in csv parse")
# bien
raise ArchivoCorrupto(
    "No se pudo interpretar el archivo CSV. Es posible que el delimitador "
    f"detectado ('{delimitador}') no sea el correcto."
)
```

## Comandos

Desde `backend/` (el entorno virtual está en `backend/.venv`):

```
.venv\Scripts\python.exe -m pytest              pruebas
.venv\Scripts\python.exe -m ruff check .        linter
.venv\Scripts\python.exe -m ruff format .       formateador
.venv\Scripts\python.exe -m mypy .              tipado
.venv\Scripts\python.exe tests\benchmark.py     medición de tiempos
.venv\Scripts\python.exe tests\benchmark.py --concurrencia [--sin-exclusiva]
                                                 las dos colas: cruces a la vez, un .csv
                                                 mientras tanto y la memoria de dos copias
.venv\Scripts\python.exe tests\benchmark.py --varios
                                                 el cruce por varios datos
.venv\Scripts\python.exe -m herramientas.usuarios crear-administrador
                                                 primer administrador (README: «Servidor con usuarios»)
.venv\Scripts\python.exe -m herramientas.respaldo
                                                 copia de la base de usuarios (la diaria de la Pi)
.venv\Scripts\python.exe -m herramientas.medir_contrasena
                                                 lo que tarda scrypt; propone, no cambia
.venv\Scripts\python.exe -m herramientas.actividad verificar [--copias CARPETA]
                                                 la cadena del registro y las copias (README: «Registro de actividad»)
.venv\Scripts\python.exe -m herramientas.entorno normalizar DOMINIO
.venv\Scripts\python.exe -m herramientas.entorno --archivo ENTORNO anadir-host DOMINIO
.venv\Scripts\python.exe -m herramientas.entorno --archivo ENTORNO quitar-host DOMINIO
.venv\Scripts\python.exe -m herramientas.entorno --archivo ENTORNO poner CLAVE VALOR
                                                 el dominio del túnel y los ajustes de la Pi (lo usa instalar.sh)
```

Desde `frontend/`: `npm run verificar` (tipos), `npm run build` y `npm run probar` (construye y prueba la
interfaz en un navegador; README: «Las pruebas de la interfaz»).

Del escritor de Rust, desde la raíz: `.\scripts\construir_rust.ps1` (las dos ruedas en `ruedas/`; pide Rust
con `rustup target add aarch64-unknown-linux-gnu` y `requirements-dev.txt`, que trae `maturin` y
`ziglang`) y, desde `backend/rust/cruce_xlsx`, `cargo test` y `cargo clippy -- -D warnings`.

**Antes de dar por terminado cualquier cambio**: pytest, ruff y mypy en verde.
Los tres. Si toca la interfaz, además `npm run verificar` y `npm run probar`. Si toca la
ruta caliente, además el benchmark, comparando con las
[cifras de referencia](docs/convenciones/rendimiento.md#cifras-de-referencia).

## Reglas de seguridad

Resumen de [seguridad.md](docs/convenciones/seguridad.md), con la misma numeración (el código las cita
así). Al añadir un endpoint, repase allí la lista entera antes de darlo por terminado.

1. Ningún nombre de archivo del usuario toca una ruta: en disco sólo hay nombres generados.
2. El identificador de sesión se valida con `PATRON_ID` antes de usarse, sin excepción: es lo que impide
   construir una ruta con `..`.
3. Los límites se aplican sobre lo que realmente llega, no sobre lo que declara el cliente; en un
   `.xlsx`, también sobre lo expandido. Una subida que falla no deja nada en disco.
4. Los registros del servidor llevan metadatos, nunca datos: ni celdas, ni nombres de columna, de
   usuario o de archivo. El registro de actividad sí guarda quién, desde dónde y qué archivo, pero nunca
   celdas, columnas, contraseñas ni rutas; en una falla va el código del error, no su mensaje.
5. Nada que salga hacia el cliente lleva rutas del sistema; lo depura `ErrorAplicacion`.
6. Toda entrada se valida con pydantic, con límites en los enteros y `Literal` en las opciones cerradas.
7. El escape de fórmulas se aplica al escribir (`escapar_formulas`; con openpyxl, `_escribir_dato`), para
   que un dato no se convierta en algo que Excel calcula.
8. Nada se descarga en tiempo de ejecución ni viene de un CDN. La CSP no lleva `'unsafe-inline'`: ni
   scripts en línea ni `onclick=`.
9. El control de acceso tiene un solo punto, `verificar_acceso`. Una ruta nueva se incluye en `main.py`
   como las demás; una pública hay que justificarla. Las sesiones se piden con `SesionActual`, que
   comprueba el dueño.
10. Nunca se escribe sobre el archivo que subió el usuario: se genera una copia.
11. Antes de escribir por posición se verifica la correspondencia de las cabeceras y, ante la duda, se
    aborta: escribir en la columna equivocada de un registro oficial es peor que no escribir.
12. Lo que cambia algo, sube o saca archivos, lanza un trabajo o toca cuentas se apunta en el registro de
    actividad y falla cerrado: sin apunte, la acción no ocurre. Se prueban las dos cosas.

Las pruebas usan `tmp_path`, nunca la carpeta temporal real ni `backend/datos`.

## Reglas de la consolidación

Escribe sobre datos oficiales. Resumen de [consolidacion.md](docs/convenciones/consolidacion.md), con la
misma numeración:

1. Emparejamiento exacto, nunca difuso: una coincidencia equivocada corrompe un registro.
2. Nunca se sobrescribe con vacío, salvo que se pida expresamente.
3. Ante una clave repetida no se adivina: esas filas quedan fuera y se informa.
4. Los conflictos no se resuelven solos; decide una persona, no el orden de llegada.
5. Nada se aplica sin que se haya podido revisar el informe entero.
6. Se trabaja con exclusiones, no con inclusiones.
7. Las filas nuevas no se añaden, sólo se informan.
8. Se compara en forma canónica, pero se escribe el valor tal y como venía.
9. Una operación sobre el base cada vez; otra a la vez da 409 `CONSOLIDACION_EN_CURSO`.

## Rendimiento y estructura

* Se comparan valores únicos ya normalizados, con `cdist` y por bloques; nunca fila a fila en Python.
* El trabajo de CPU de una ruta va en `asyncio.to_thread`, y el de segundo plano se lanza con su peso.
* `servicios/` no importa nada de FastAPI: así el núcleo se prueba sin levantar nada.
* La configuración vive sólo en `config.py`.
* Una dependencia nueva va en `requirements.txt` y en los dos bloqueados, y tiene que tener rueda para
  Linux ARM: en la Raspberry no hay compilador.
* Una carpeta generada o con datos se excluye en `.gitignore` **y** en `scripts/empaquetar.ps1`.

## Cómo se decide

* **Cambios pequeños y verificables**, no reescrituras.
* Si una decisión afecta al **rendimiento o a la seguridad** y hay más de una
  opción razonable, se presentan con sus ventajas y desventajas **antes** de
  elegir por cuenta propia. Así se descartó la preselección aproximada: la
  medición contradijo lo que parecía obvio.
* **Medir antes de afirmar.** Los números del README salen de `benchmark.py`
  ejecutado en la máquina, no de una estimación.
* Lo que no se pueda cubrir se dice, no se da por bueno.

## Pruebas

Qué cubre cada archivo está en el [README](README.md#qué-está-cubierto-por-las-pruebas); si cambia el
reparto o la cifra, se actualiza allí.

* Cada corrección de una falla entra **con la prueba que lo reproduce**. Nacieron
  así las de depuración de rutas e identificadores en `test_api.py`, y las que
  distinguen un cambio excluido a mano de un conflicto sin decidir en
  `test_api_consolidacion.py`.
* Las pruebas del núcleo no levantan la aplicación: llaman a los servicios.
* Las de API sí la levantan, con `TestClient`, y comprueban códigos de estado y
  el envoltorio de error, no sólo el camino feliz.
* Los avisos de obsolescencia son errores (`filterwarnings` en
  `pyproject.toml`), salvo los de terceros que no podemos arreglar. Si una
  dependencia empieza a avisar, se arregla entonces y no meses después.
* El benchmark no es una prueba: no se ejecuta en `pytest`, se lanza a mano.
* Verificado sobre Python 3.13.14 y 3.14.7.

## Estilo

* Tipado estático en todo el backend; `mypy` con `disallow_untyped_defs`.
* Líneas de 100 caracteres; formatea `ruff format`, no se discute a mano.
* Docstrings donde el *porqué* no sea evidente. Los comentarios explican por qué
  se hizo así, no qué hace la línea siguiente.
* Nombres descriptivos y en español: `mejor_puntuacion`, no `mp` ni `best_score`.

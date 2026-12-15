# Limpiar columnas — especificación

Séptima tarea de CRUCE_FUZZY. Fecha: 13 de octubre de 2026. Enfoque aprobado:
calcular sobre los datos ya leídos (Parquet) y escribir sólo lo que cambia.

---

## 1. Para qué

Un padrón llega con nombres escritos de cualquier manera: espacios dobles o al
final, un espacio duro pegado desde una web, unos en mayúsculas y otros en
minúsculas, con y sin acentos. Esta tarea deja presentables una o varias
columnas de un archivo, **cada una con su propia limpieza**, y entrega el mismo
archivo con esas celdas corregidas.

Éxito: quien la usa sube su archivo, marca las columnas, ve antes de descargar
qué cambiará, y recibe un archivo igual al suyo (mismo formato, mismas listas,
mismas columnas) en el que sólo cambiaron las celdas limpiadas.

### Lo que dijo la persona usuaria / lo que se supone

| Decidido por la persona usuaria | |
|---|---|
| Resultado | **Reemplazar en su sitio** (no una columna nueva al lado) |
| Alcance | **Varias columnas, cada una a su modo**, en una sola pasada |
| Limpiezas | **Espacios y mayúsculas; quitar acentos.** Ceros a la izquierda y validar CURP/RFC quedan fuera |
| Marcas | **Sin marcas** en el archivo; lo que cambia se ve en pantalla antes |
| Formato de entrega | **Igual que el que se subió** (`.xlsx` con su formato, `.csv` como `.csv`) |
| Configuración guardada | **Sí**, como en las demás tareas |
| Enfoque | **Opción 1**: polars sobre el Parquet; escribir sólo las celdas que cambian |

Supuestos (no corregidos al presentarlos): un solo archivo por vez; el archivo
subido nunca se toca; nada cambia sin haberse podido ver antes.

## 2. Alcance

Dentro:

* Un archivo `.xlsx`, `.xls` o `.csv` (las extensiones que ya admite la
  aplicación), una hoja.
* De 1 a `max_columnas_limpieza` columnas (30), cada una con sus opciones.
* Vista previa por columna; archivo limpio en segundo plano; configuración.

Fuera (YAGNI):

* Ceros a la izquierda, validación de CURP/RFC, quitar signos de puntuación.
* Marcar las celdas cambiadas o un informe aparte de cambios.
* Excluir cambios celda a celda (no es Consolidar: es una transformación
  uniforme y se ve entera antes).
* Varias hojas a la vez.

## 3. El motor (`servicios/limpieza.py`)

No importa nada de FastAPI.

### 3.1 Opciones por columna

```python
@dataclass(frozen=True)
class OpcionesLimpieza:
    espacios: bool = True
    mayusculas: Literal["sin_cambio", "mayusculas", "minusculas", "titulo"] = "sin_cambio"
    quitar_acentos: bool = False
    conservar_enie: bool = True   # sólo cuenta si quitar_acentos

@dataclass(frozen=True)
class ColumnaALimpiar:
    nombre: str
    opciones: OpcionesLimpieza
```

Una columna cuyas opciones no cambian nada (`espacios=False`, `sin_cambio`,
sin quitar acentos) se rechaza en la API: no tendría sentido marcarla.

### 3.2 Qué hace cada limpieza

Siempre en este orden: **espacios → acentos → mayúsculas.**

* **Espacios**: todo blanco (`\s` de Unicode, que incluye el espacio duro
  U+00A0, tabuladores y saltos de línea) se convierte en un espacio; luego se
  recortan los extremos y se dejan los espacios interiores en uno. Una celda
  que sólo tenía blancos queda **vacía (nula)**.
* **Acentos**: descomposición NFD y se quitan las marcas combinantes
  (`\p{Mn}`): Á→A, é→e, ü→u. Con `conservar_enie`, la ñ y la Ñ se protegen
  antes y se restauran después. Es distinto de `normalizacion.py`, que es para
  comparar (quita signos y siempre pasa ñ→n): no se reutiliza su expresión,
  sí la idea.
* **Mayúsculas**: `mayusculas` y `minusculas` con las de polars.
  **Tipo Título**:
  * mayúscula la primera letra de cada palabra y minúscula el resto; también
    tras un guion («MARÍA-JOSÉ» → «María-José»);
  * las partículas `de, del, la, las, los, y, e` van en minúscula salvo si
    son la primera palabra («JUAN DE LA CRUZ» → «Juan de la Cruz»;
    «DE LA O» → «De la O»);
  * las partículas viven en `config.py` (`particulas_titulo`).

Todo con expresiones de polars (`str.replace_all`, `str.strip_chars`,
`str.to_uppercase`…, y para el Título una expresión por palabras sin bucles de
Python). La NFD se hace con `str.normalize("NFD")`.

### 3.3 Qué celdas se tocan

* **Sólo texto.** Una columna cuyo tipo en el Parquet no sea texto (números,
  fechas, booleanos) **no es limpiable**: `describir_columnas_limpiables` la
  marca con su motivo («es de números», «es de fechas») y la API la rechaza.
* Una columna **mezclada** llega como texto (el lector ya lo hace así) y sí es
  limpiable. Sus números y fechas, convertidos a texto, no cambian con
  ninguna de estas limpiezas; en la escritura, además, se protegen (§4.1).
* Los nulos siguen nulos.

### 3.4 Resultado

```python
@dataclass
class CambioLimpieza:      # sólo se guardan las celdas que cambian
    fila: int              # índice 0-based de la fila de datos
    columna: str
    antes: str
    despues: str | None    # None = queda vacía

@dataclass
class ResumenColumna:
    nombre: str
    cambian: int
    quedan_vacias: int
    ejemplos: list[tuple[str, str | None]]   # hasta `ejemplos_limpieza` (4), distintos

@dataclass
class ResultadoLimpieza:
    columnas: list[ResumenColumna]
    cambios: pl.DataFrame   # fila (u32), columna (Enum), antes, despues
    huella: tuple[int, int] # (mtime_ns, tamaño) del Parquet, como Comparar
```

`limpiar(datos: pl.DataFrame, columnas: list[ColumnaALimpiar]) ->
ResultadoLimpieza`. Los cambios son una tabla de polars (no una lista de
objetos): con 100 000 filas × 5 columnas puede haber medio millón de cambios.
Los ejemplos se eligen entre los valores **distintos** que cambian, por orden
de aparición.

### 3.5 Rendimiento

Objetivo: 100 000 filas × 5 columnas con todas las limpiezas, < 0,5 s.
Se mide con `tests/benchmark.py --limpiar` y la cifra va al README y a
CLAUDE.md.

## 4. La escritura

### 4.1 `.xlsx`: `escritura_base.escribir_limpieza`

```python
def escribir_limpieza(
    ruta_origen: Path, hoja_activa: str, columnas_base: list[str],
    cambios: pl.DataFrame, destino: Path,
    progreso: Callable[[str, int, int], None] | None = None,
) -> ResultadoEscrituraLimpieza   # escritas, con_formula, no_coinciden
```

* Abre con `_abrir_libro`, comprueba la hoja y **`verificar_correspondencia`**
  (si las cabeceras no cuadran, aborta).
* Por cada cambio, la celda `(fila + 2, posición de la columna)`:
  * **con fórmula** (`data_type == "f"`): no se toca; cuenta en `con_formula`;
  * su valor **no es el texto `antes`** (`str(valor) != antes`, o no es
    `str`): no se toca; cuenta en `no_coinciden`;
  * si no, se escribe `despues` (o se vacía si es `None`).
* Recupera la extensión «x14» (`_restaurar_x14`) y guarda en `destino`.
* El progreso se informa por bloques de filas, como la copia marcada de
  Comparar.

### 4.2 `.csv`: `generacion_salida.escribir_csv_limpio`

* Se **vuelve a leer el original** con el delimitador y la codificación que
  se guardaron al subirlo, sin cabecera y todo como texto (`has_header=False`,
  `infer_schema=False`): así la cabecera original (también las repetidas que
  el lector renombró) y las demás columnas salen tal cual.
* Se comprueba que tiene `filas + 1` filas y que la cabecera, saneada con
  `sanear_cabeceras`, coincide con la de la sesión; si no, aborta como
  `verificar_correspondencia`.
* Se sustituyen sólo las columnas limpiadas (por posición, con la columna
  limpia del motor), con **escape de fórmulas** aplicado a esas columnas.
* Se escribe con el mismo delimitador y codificación. Si la codificación no
  puede representar un carácter (no debería: limpiar sólo quita o cambia de
  caja), error claro y se sugiere UTF-8.

### 4.3 `.xls`

No se puede escribir en ese formato: sale como **`.xlsx` sólo con los datos**
(`generacion_salida.escribir_xlsx`, con escape de fórmulas). La interfaz lo
avisa desde el paso 1.

### 4.4 Nombre

`<nombre original saneado sin extensión>_limpio.<ext>`; nunca toca una ruta.

## 5. La API (`rutas/limpieza.py`)

Prefijo `/sesion/{id_sesion}/limpieza`, una sesión por tarea; el archivo va en
la ranura «a» y se sube con la ruta de subida que ya existe (como Duplicados).

| Ruta | Qué hace |
|---|---|
| `GET /columnas` | Columnas de la ranura «a» con tipo, si es limpiable y su motivo si no; y si el archivo es `.xls` |
| `POST /vista_previa` | `SolicitudLimpieza` → resumen por columna (cambian, quedan vacías, ejemplos) y total. En `asyncio.to_thread` |
| `POST ""` | Lanza la tarea de generar (202, `id_tarea`) con la misma `SolicitudLimpieza` |
| `DELETE /{id_tarea}` | Cancela |
| `GET /{id_tarea}/progreso` | Progreso, como las demás |
| `GET /{id_tarea}/resultado` | `RespuestaSalida` (descarga) más los avisos `con_formula` y `no_coinciden` |

`SolicitudLimpieza` (pydantic): `columnas: list[ColumnaSolicitada]` con
`1 ≤ len ≤ max_columnas_limpieza`, nombres sin repetir; cada una con
`espacios: bool`, `mayusculas: Literal[...]`, `quitar_acentos: bool`,
`conservar_enie: bool`. Errores:

* columna que no existe o no limpiable → `ConfiguracionInvalida` (422 con su
  envoltorio), diciendo cuál y por qué;
* columna sin ninguna limpieza → `ConfiguracionInvalida`;
* sin archivo → el error que ya usan las demás tareas;
* el archivo cambió mientras la tarea esperaba o antes de descargar →
  409 `RESULTADO_CADUCADO` (la tarea guarda la huella al lanzarse y la
  comprueba al empezar y al servir).

La tarea recalcula la limpieza dentro de sí (no confía en una vista previa
anterior) y escribe en el directorio de la sesión; el archivo se borra al
servirlo.

Seguridad (repaso de la lista de CLAUDE.md): nombres generados; id de sesión
validado; registros sólo con cuentas (filas, columnas, celdas cambiadas, ms);
sin rutas hacia el cliente; pydantic con límites; escape de fórmulas en CSV y
`.xls`; nunca se escribe el subido; correspondencia verificada antes de
escribir por posición.

## 6. Configuración guardada

En `modelos/configuracion.py`:

```python
Tarea = Literal["cruce", "consolidar", "separar", "duplicados", "comparar", "limpiar"]

class ColumnaConfigLimpiar(BaseModel):
    nombre: str          # con el límite de longitud de las demás
    espacios: bool
    mayusculas: Literal["sin_cambio", "mayusculas", "minusculas", "titulo"]
    quitar_acentos: bool
    conservar_enie: bool

class ConfiguracionLimpiar(BaseModel):
    columnas: list[ColumnaConfigLimpiar]   # 1..max_columnas_limpieza, sin repetir
```

Al cargarla, los nombres se emparejan con `servicios/configuraciones.py`
(igual salvo la forma; si no, la más parecida con 80 y margen 5, que se
confirma). Una columna emparejada que en el archivo nuevo no es limpiable
queda como **ausente**, con su motivo.

## 7. Interfaz

### 7.1 Inicio

Séptima tarjeta, «Limpiar columnas»: «Quitar espacios de más, unificar
mayúsculas y acentos en una o varias columnas, y descargar el mismo archivo
corregido.» Rejilla: 1 columna en móvil, 2 en mediana, **4 + 3 en ancha
(`xl`)**; se comprueba en el navegador.

Color: **ámbar oscuro** con `data-tarea="limpiar"` en `index.css`. Tono exacto
al implementar: contraste ≥ 4,5:1 con blanco, y ≥ 25° de matiz respecto al
rojo de «Borrar» y al frambuesa de Unir. Va a la tabla de decisiones.

### 7.2 Pasos (`frontend/src/limpiar/`, reductor `estado/limpiar.ts`)

1. **Archivo** (`PasoArchivoLimpiar`): subir y elegir hoja, con los componentes
   de Duplicados. Si es `.xls`, aviso: «Saldrá como .xlsx sin formato».
2. **Columnas** (`PasoColumnasLimpiar`):
   * lista de columnas con casilla; las no limpiables, desactivadas con su
     motivo;
   * cada marcada despliega: «Quitar espacios de más» (casilla), mayúsculas
     (`ControlSegmentado`: Sin cambio · MAYÚSCULAS · minúsculas · Tipo
     Título), «Quitar acentos» (casilla) y, si está marcada, «Conservar la Ñ»;
   * junto a cada una, «Cambian N celdas» y sus ejemplos antes → después; se
     recalcula 500 ms después del último cambio (una petición en vuelo cada
     vez; la respuesta vieja se descarta);
   * cargar y guardar configuración, con el componente común.
3. **Resultado** (`PasoResultadoLimpiar`): total de celdas y columnas; «Generar
   archivo limpio», barra de progreso, descarga; al terminar, los avisos de
   fórmulas y de celdas que no coincidían, si los hay.

### 7.3 Lo común

`sessionStorage` (`cruce_fuzzy.limpiar`), una sesión por tarea, sondeo con
tres fallos tolerados que se detiene al terminar, cancelar o perder la
sesión; barra de pasos bloqueada mientras corre la tarea; «Terminar y borrar»
en la cabecera. Cambiar una opción después de generar descarta el resultado
(con la misma confirmación que Unir).

## 8. Pruebas (pytest)

`tests/test_limpieza.py` (motor):

* espacios: extremos, dobles, espacio duro, tabulador, salto de línea; celda
  sólo de blancos → nula;
* acentos con y sin Ñ; ü→u;
* mayúsculas, minúsculas; Título con partículas (también al principio) y
  guiones;
* orden espacios → acentos → mayúsculas (« josé  pérez » → «Jose Perez»);
* sólo salen las celdas que cambian; nulos siguen nulos;
* columna no limpiable (números, fechas) con su motivo; columna mezclada
  limpiable;
* ejemplos distintos y como máximo 4; `cambian` y `quedan_vacias` cuadran.

`tests/test_escritura_base.py`:

* la copia conserva estilos, listas y formato condicional (también «x14»), y
  sólo cambian las celdas limpiadas;
* una celda con fórmula no se toca y cuenta; una celda cuyo valor no es el
  `antes` no se toca y cuenta;
* aborta si las cabeceras no cuadran.

`tests/test_api_limpieza.py` (`TestClient`):

* `.xlsx` de extremo a extremo: columnas, vista previa, generar, progreso,
  resultado con avisos, descarga;
* `.csv` con `;` y cp1252 y una cabecera repetida: sale con el mismo
  delimitador, la misma codificación y la cabecera original;
* `.xls` → `.xlsx` de datos;
* validación: columna inexistente, no limpiable, repetida, sin limpieza,
  demasiadas;
* resultado caducado al volver a subir;
* registros sin nombres de columna ni valores.

`tests/test_configuraciones.py` y `tests/test_api_configuracion.py`: la tarea
`limpiar` (formato, límites, emparejamiento, columna no limpiable → ausente).

## 9. Documentación y entregables

* `ejemplos/crear_ejemplos.py` → `ejemplos/padron_sucio.xlsx`: espacios dobles
  y finales, un espacio duro, nombres en minúsculas y en mayúsculas con
  partículas, acentos y Ñ, una celda con fórmula, una columna de fechas,
  cabecera de color y una lista desplegable. `iniciar.bat` comprueba este
  archivo (el último añadido) y su mensaje nombra las siete tareas.
* README: tabla de tareas, apartado «Limpiar columnas», ejemplo, rendimiento,
  tabla de pruebas. CLAUDE.md: estructura (`limpiar/`), tabla de trabajos,
  decisiones (reemplazar sin marcas; sólo texto; fórmulas protegidas; CSV
  reescrito desde el original; `.xls` → `.xlsx`; color), cifra de referencia,
  tabla de pruebas.
* `empaquetar.ps1` no necesita cambios (no hay carpetas nuevas generadas).

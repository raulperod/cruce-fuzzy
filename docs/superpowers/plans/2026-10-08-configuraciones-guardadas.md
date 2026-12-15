# Configuraciones guardadas — plan de implementación

> **Para agentes:** SUB-HABILIDAD OBLIGATORIA: usar superpowers:subagent-driven-development (recomendado) o superpowers:executing-plans para ejecutar este plan tarea a tarea. Los pasos usan casillas (`- [ ]`) para el seguimiento.

**Objetivo:** guardar en un archivo la configuración de Cruzar, Consolidar y Separar, y volver a cargarla emparejando las columnas guardadas con las del archivo nuevo (encontradas, sugeridas o ausentes).

**Arquitectura:** el servidor es la autoridad: valida el archivo con pydantic y empareja columnas (normalización existente + rapidfuzz) en `servicios/configuraciones.py`, expuesto por un único endpoint fino. La interfaz arma el archivo al guardar, lo envía al cargar y aplica la respuesta en el estado de cada asistente, marcando sugerencias que se confirman paso a paso.

**Tecnologías:** FastAPI, pydantic v2, rapidfuzz, polars (backend, pytest); React 18 + TypeScript + Tailwind v4 (frontend, sin pruebas automáticas).

**Especificación:** `docs/superpowers/specs/2026-10-08-configuraciones-guardadas-design.md` (léase junto con este plan).

> **El proyecto no es un repositorio git.** Donde la plantilla diría «commit», cada tarea termina con un paso **Comprobación**: desde `backend/`, `.venv\Scripts\python.exe -m pytest`, `-m ruff check .`, `-m ruff format .` y `-m mypy .` en verde; desde `frontend/`, `npm run verificar` y `npm run build`.

## Restricciones globales

- Todo en español: código, nombres, comentarios, mensajes (CLAUDE.md, «Idioma»).
- Mensajes de error para personal no técnico: qué pasó y qué hacer, nunca el error técnico.
- `servicios/` no importa nada de FastAPI; las rutas son finas.
- Toda constante nueva va en `backend/config.py`: `umbral_sugerencia_columna: int = 80`, `margen_sugerencia_columna: int = 5`, `max_bytes_configuracion: int = 65_536`.
- Registros con metadatos, nunca nombres de columna ni valores (regla de seguridad 4).
- El archivo guarda sólo nombres de columnas y opciones; nunca valores de celda ni nombres de archivo; nunca exclusiones ni decisiones de conflictos.
- `formato` = `"crucefuzzy-configuracion"`, `version` = `1`, extensión `.crucefuzzy.json`.
- Líneas de 100 caracteres; `mypy` con `disallow_untyped_defs`.
- Tras el cambio, actualizar la tabla de pruebas en CLAUDE.md **y** README.md.

## Lo que más puede fallar (foco de revisión)

1. **Archivo guardado de nuevo con el Bloc de notas (UTF-8 con BOM)**: debe cargar igual. → Tarea 6 quita el BOM antes de `JSON.parse`; se comprueba a mano.
2. **Ninguna columna de salida del cruce está en el archivo nuevo**: la descarga no debe quedarse sin columnas. → Tarea 6: si todas las de un lado salen ausentes, se conserva la selección por defecto de ese lado.
3. **Configuración cargada antes que los archivos y luego un archivo que no es el esperado**: no debe pisar lo que la persona ya eligió a mano. → Tarea 5 (reductor): sólo se aplica una resolución a un campo que antes estaba `pendiente` o recién cargado.
4. **Campos desconocidos en el JSON** (un archivo editado a mano o de una versión 1 con añadidos): se ignoran, no rompen. → Tarea 1, prueba `test_campos_desconocidos_se_ignoran`.
5. **Columnas que sólo difieren en mayúsculas en el mismo archivo** («Nombre» y «NOMBRE»): nunca se elige una en silencio si ninguna es idéntica. → Tarea 2, prueba `test_ambigua_sin_identica_es_sugerida`.

---

### Tarea 1: Formato del archivo y su validación

**Archivos:**
- Crear: `backend/modelos/configuracion.py`
- Crear: `backend/servicios/configuraciones.py` (sólo `leer_configuracion` en esta tarea)
- Modificar: `backend/config.py` (las tres constantes de las restricciones globales)
- Prueba: `backend/tests/test_configuraciones.py`

**Interfaces:**
- Produce, en `modelos/configuracion.py`:
  - `Tarea = Literal["cruce", "consolidar", "separar"]`
  - `ConfiguracionCruce` (campos de la spec §3.2; reutiliza `Algoritmo` y `OpcionesNormalizacionEntrada` de `modelos/cruce.py`; `salida_a`/`salida_b`: `list[Annotated[str, Field(min_length=1, max_length=300)]]` con `max_length=500`)
  - `ConfiguracionConsolidar` (reutiliza `OpcionesClaveEntrada` y `ParejaEntrada`; `parejas` con `min_length=1, max_length=200`)
  - `ConfiguracionSeparar` (`columnas`: 1–2, distintas, validado con `model_validator`)
  - `ArchivoConfiguracion`: `formato: Literal["crucefuzzy-configuracion"]`, `version: int` (`ge=1`), `tarea: Tarea`, `nombre: str | None` (1–120), `guardada: date | None`, y `cruce`/`consolidar`/`separar` opcionales; un `model_validator` exige que esté exactamente el objeto de su `tarea`. Ignora campos desconocidos (comportamiento por defecto de pydantic).
- Produce, en `servicios/configuraciones.py`:
  - `VERSION_CONFIGURACION = 1`
  - `leer_configuracion(datos: object, tarea_abierta: Tarea) -> ArchivoConfiguracion` — lanza `ConfiguracionInvalida` (de `errores.py`) con los mensajes exactos de la spec §3.3, en este orden: no es objeto o `formato` distinto → «Este archivo no es una configuración de CruceFuzzy.»; `version` > `VERSION_CONFIGURACION` → «Esta configuración se guardó con una versión más nueva de CruceFuzzy. Actualice la aplicación para usarla.»; `tarea` distinta → «Este archivo es una configuración de {Nombre}, no de {Nombre abierta}.» con nombres `Cruzar`/`Consolidar`/`Separar`; `ValidationError` de pydantic → «La configuración tiene un valor que no es válido ({campo}).» donde `{campo}` es la ruta del primer error unida con «.» (p. ej. `cruce.umbral`).

- [ ] **Paso 1: Escribir las pruebas que fallan** en `tests/test_configuraciones.py`, con un auxiliar `archivo_cruce(**cambios) -> dict` que devuelve el JSON de ejemplo de la spec §3.2 con los cambios aplicados:
  - `test_lee_una_configuracion_de_cruce_valida`: `leer_configuracion(archivo_cruce(), "cruce").cruce.umbral == 85`.
  - `test_rechaza_lo_que_no_es_configuracion`: con `[]`, `{}` y `{"formato": "otra"}` → `ConfiguracionInvalida` cuyo `mensaje` es «Este archivo no es una configuración de CruceFuzzy.».
  - `test_rechaza_una_version_mas_nueva`: `version=2` → mensaje de versión.
  - `test_rechaza_otra_tarea`: `leer_configuracion(archivo_cruce(), "consolidar")` → «Este archivo es una configuración de Cruzar, no de Consolidar.».
  - `test_nombra_el_campo_fuera_de_limites`: `cruce.umbral = 101` → el mensaje contiene `cruce.umbral`.
  - `test_exige_el_objeto_de_su_tarea`: tarea `"cruce"` con `consolidar` en vez de `cruce` → `ConfiguracionInvalida`.
  - `test_separar_admite_una_o_dos_columnas_distintas`: `["A"]` y `["A","B"]` válidas; `[]`, `["A","A"]` y `["A","B","C"]` → `ConfiguracionInvalida`.
  - `test_campos_desconocidos_se_ignoran`: añadir `"extra": 1` en la raíz y en `cruce` → se lee sin error.
- [ ] **Paso 2: Ejecutar y ver que fallan.** `.venv\Scripts\python.exe -m pytest tests/test_configuraciones.py -v` → FAIL (`ModuleNotFoundError: modelos.configuracion`).
- [ ] **Paso 3: Implementar** los modelos y `leer_configuracion`. Validar primero `formato`, `version` y `tarea` leyendo el diccionario (para dar esos tres mensajes antes que el genérico) y después `ArchivoConfiguracion.model_validate(datos)`.
- [ ] **Paso 4: Ejecutar y ver que pasan.** Mismo comando → PASS.
- [ ] **Paso 5: Comprobación** (pytest completo, ruff, mypy).

### Tarea 2: Emparejar un nombre de columna

**Archivos:**
- Modificar: `backend/servicios/configuraciones.py`
- Prueba: `backend/tests/test_configuraciones.py`

**Interfaces:**
- Consume: `normalizar_texto(valor, opciones)` de `servicios/normalizacion.py` (con las opciones por defecto: minúsculas, sin acentos, puntuación a espacio, espacios colapsados); `ajustes.umbral_sugerencia_columna`, `ajustes.margen_sugerencia_columna`.
- Produce:
  - `EstadoColumna = Literal["encontrada", "sugerida", "ausente", "pendiente"]`
  - `@dataclass(frozen=True) class Resolucion: estado: EstadoColumna; columna: str | None; parecido: int | None`
  - `forma_canonica(nombre: str) -> str`
  - `emparejar_columna(guardada: str, columnas: Sequence[str]) -> Resolucion`

- [ ] **Paso 1: Escribir las pruebas que fallan:**
  - `test_forma_canonica`: `forma_canonica("  Nombre_Completo ") == forma_canonica("NOMBRE COMPLETO") == forma_canonica("nombre-completo") == forma_canonica("Nómbre.Completo")`.
  - `test_identica_es_encontrada`: `emparejar_columna("FOLIO", ["FOLIO", "AREA"]) == Resolucion("encontrada", "FOLIO", None)`.
  - `test_igual_salvo_forma_es_encontrada`: `emparejar_columna("NOMBRE COMPLETO", ["Nombre_completo "])` → `encontrada`, columna `"Nombre_completo "`.
  - `test_ambigua_prefiere_la_identica`: `emparejar_columna("Nombre", ["NOMBRE", "Nombre"])` → `encontrada`, `"Nombre"`.
  - `test_ambigua_sin_identica_es_sugerida`: `emparejar_columna("nombre", ["NOMBRE", "Nombre"])` → `sugerida`, `"NOMBRE"` (la primera en orden del archivo), `parecido == 100`.
  - `test_parecida_con_margen_es_sugerida`: `emparejar_columna("NOMBRE COMPLETO", ["NOMBRE COMPL.", "FOLIO"])` → `sugerida`, `"NOMBRE COMPL."`, `parecido >= 80`.
  - `test_parecida_sin_margen_es_ausente`: dos candidatas cuya puntuación difiere en menos de 5 (p. ej. `"NOMBRE 1"` y `"NOMBRE 2"` buscando `"NOMBRE"`) → `ausente`.
  - `test_poco_parecida_es_ausente`: `emparejar_columna("CURP", ["FOLIO", "AREA"])` → `Resolucion("ausente", None, None)`.
- [ ] **Paso 2: Ejecutar y ver que fallan** (`-k "forma_canonica or emparejar or identica or ambigua or parecida"`) → FAIL (`ImportError`).
- [ ] **Paso 3: Implementar.** `forma_canonica` = `normalizar_texto(nombre)`. `emparejar_columna`: paso 1 de la spec §4.3 por igualdad de forma canónica; paso 2 con `rapidfuzz.process.extract(forma, formas, scorer=fuzz.token_sort_ratio, limit=2)` sobre las formas canónicas (una lista corta de cabeceras: no aplica la regla de no iterar filas), redondeando la puntuación a `int`.
- [ ] **Paso 4: Ejecutar y ver que pasan.**
- [ ] **Paso 5: Comprobación.**

### Tarea 3: Resolver una configuración entera

**Archivos:**
- Modificar: `backend/modelos/configuracion.py` (modelos de respuesta)
- Modificar: `backend/servicios/configuraciones.py`
- Prueba: `backend/tests/test_configuraciones.py`

**Interfaces:**
- Consume: `ArchivoConfiguracion`, `emparejar_columna`, `Resolucion` (tareas 1–2).
- Produce:
  - `Origen = Literal["a", "b", "base", "devueltos"]`
  - `@dataclass(frozen=True) class CampoResuelto: campo: str; indice: int | None; guardada: str; resolucion: Resolucion`
  - `resolver(configuracion: ArchivoConfiguracion, columnas_por_origen: Mapping[Origen, Sequence[str] | None]) -> list[CampoResuelto]` — un origen ausente o `None` deja sus campos en `Resolucion("pendiente", None, None)`.
  - Nombres de `campo` (fijos, los usa la interfaz): cruce → `columna_a`, `salida_a` (con `indice`), `columna_b`, `salida_b`; consolidar → `columna_clave_base`, `parejas.destino` (con `indice`), `columna_clave_aportacion`, `parejas.origen` (con `indice`); separar → `columnas` (con `indice`). Orígenes según la spec §4.2.
  - En `modelos/configuracion.py`: `ColumnaResuelta(BaseModel)` con `campo`, `indice`, `guardada`, `estado`, `columna`, `parecido`; `RespuestaResolver(BaseModel)` con `tarea: Tarea`, `nombre: str | None`, `opciones: dict[str, Any]`, `columnas: list[ColumnaResuelta]`; `SolicitudResolver(BaseModel)` con `tarea_abierta: Tarea` y `configuracion: dict[str, Any]` (se valida después con `leer_configuracion`, para dar mensajes propios).
  - `opciones_de(configuracion: ArchivoConfiguracion) -> dict[str, Any]`: cruce → `umbral`, `algoritmo`, `normalizacion`, `permitir_multiples`; consolidar → `opciones_clave`, `permitir_borrado`, `aplicar_a_clave_repetida_base`; separar → `{}`.

- [ ] **Paso 1: Escribir las pruebas que fallan:**
  - `test_resolver_cruce_con_los_dos_archivos`: columnas A `["NOMBRE", "CLAVE"]`, B `["NOMBRE COMPL.", "FOLIO", "ESTATUS"]` con el ejemplo de la spec → `columna_a` encontrada; `columna_b` sugerida `"NOMBRE COMPL."`; `salida_b` índices 0 y 1 encontradas.
  - `test_resolver_sin_un_archivo_deja_pendiente`: `{"a": [...], "b": None}` → todos los campos de B en `pendiente`.
  - `test_resolver_consolidar_usa_destino_y_origen`: una pareja `{destino: "ESTATUS", origen: "Estatus devuelto"}`, base con `"ESTATUS"`, devueltos sin nada parecido al origen → `parejas.destino[0]` encontrada, `parejas.origen[0]` ausente.
  - `test_resolver_separar`: `columnas ["AREA ASIGNADA"]` contra `["Area asignada", "FOLIO"]` → encontrada.
  - `test_opciones_de_cruce`: `opciones_de(...)["umbral"] == 85`.
- [ ] **Paso 2: Ejecutar y ver que fallan.**
- [ ] **Paso 3: Implementar** `resolver` y `opciones_de` en el servicio y los tres modelos en `modelos/configuracion.py`.
- [ ] **Paso 4: Ejecutar y ver que pasan.**
- [ ] **Paso 5: Comprobación.**

### Tarea 4: Endpoint `POST /api/sesion/{id}/configuracion/resolver`

**Archivos:**
- Crear: `backend/rutas/configuracion.py`
- Modificar: `backend/main.py` (añadir `configuracion.router` a la tupla de enrutadores e importarlo)
- Prueba: `backend/tests/test_api_configuracion.py`

**Interfaces:**
- Consume: `SesionActual` (como en las demás rutas), `leer_configuracion`, `resolver`, `opciones_de`, `SolicitudResolver`, `RespuestaResolver`; `sesion.archivos["a"]`, `["b"]`, `[RANURA_BASE]` y `sesion.consolidacion.aportaciones` (lista de ranuras) para obtener `nombres_columnas`.
- Produce: el endpoint. Los «devueltos» son las columnas comunes a **todas** las aportaciones, en el orden de la primera (como `PasoColumnas.tsx`); sin aportaciones → `None`. En `separar`, el origen `base` es la ranura base. El cuerpo se lee como bytes de `Request`: si supera `ajustes.max_bytes_configuracion` → `ConfiguracionInvalida("El archivo es demasiado grande para ser una configuración.")`; si no es JSON → «Este archivo no es una configuración de CruceFuzzy.»; si no casa con `SolicitudResolver` → el mismo mensaje. Registro: `registro.info("configuración resuelta: tarea=%s, %d encontradas, %d sugeridas, %d ausentes, %d pendientes", ...)`.

- [ ] **Paso 1: Escribir las pruebas que fallan** (reutilizando `cliente`, `sesion_nueva`/`crear_sesion`, `subir` y `base` de las pruebas existentes de API; importarlos de `tests.test_api` y `tests.test_api_consolidacion`):
  - `test_resolver_cruce_por_api`: sube A y B de ejemplo, envía un cruce cuya `columna_b` está escrita con otra forma → 200, `columna_b` `encontrada`.
  - `test_resolver_sin_archivos_deja_todo_pendiente`: sesión vacía → todos `pendiente`.
  - `test_resolver_consolidar_usa_columnas_comunes`: base + dos devueltos donde una columna sólo está en uno → esa pareja `origen` sale `ausente`.
  - `test_resolver_separar_por_api`: base subida, `columnas ["id_puesta"]` → `encontrada`.
  - `test_resolver_rechaza_otra_tarea`: `tarea_abierta "separar"` con archivo de cruce → 400, `codigo == "CONFIGURACION_INVALIDA"`, mensaje «Este archivo es una configuración de Cruzar, no de Separar.».
  - `test_resolver_rechaza_cuerpo_grande`: cuerpo de 70 000 bytes → 400 con el mensaje de tamaño.
  - `test_resolver_no_registra_nombres_de_columna`: con `caplog` en INFO, el texto registrado no contiene `"NOMBRE COMPLETO"`.
- [ ] **Paso 2: Ejecutar y ver que fallan** → 404.
- [ ] **Paso 3: Implementar** `rutas/configuracion.py` (`router = APIRouter(prefix="/sesion/{identificador}/configuracion")`, siguiendo el estilo de `rutas/consolidacion.py`) y registrarlo en `main.py`.
- [ ] **Paso 4: Ejecutar y ver que pasan.**
- [ ] **Paso 5: Comprobación.** Repasar además la lista «Reglas de seguridad» de CLAUDE.md, como pide para todo endpoint nuevo.

### Tarea 5: Base común de la interfaz (tipos, servicio, estado, piezas)

**Archivos:**
- Crear: `frontend/src/tipos/configuracion.ts`
- Crear: `frontend/src/servicios/configuracion.ts`
- Crear: `frontend/src/componentes/FranjaConfiguracion.tsx`, `DialogoGuardarConfiguracion.tsx`, `MarcaSugerida.tsx`
- Modificar: `frontend/src/servicios/api.ts` (añadir `apiConfiguracion`)

**Interfaces:**
- Consume: la respuesta de la tarea 4.
- Produce:
  - Tipos espejo: `Tarea`, `ArchivoConfiguracion` (con `ConfiguracionCruce`, `ConfiguracionConsolidar`, `ConfiguracionSeparar`), `EstadoColumna`, `ColumnaResuelta`, `RespuestaResolver`.
  - `interface ConfiguracionEnUso { nombre: string; archivo: ArchivoConfiguracion; columnas: ColumnaResuelta[]; confirmadas: string[] }` — se guarda dentro del estado de cada asistente, así persiste con él en `sessionStorage`.
  - `claveCampo(campo: string, indice: number | null): string` → `"campo"` o `"campo:indice"`.
  - `porConfirmar(enUso: ConfiguracionEnUso, campos: string[]): ColumnaResuelta[]` — sugeridas de esos campos cuya clave no está en `confirmadas`.
  - `fusionarResolucion(anterior: ColumnaResuelta[], nueva: ColumnaResuelta[]): { columnas: ColumnaResuelta[]; aplicar: ColumnaResuelta[] }` — `aplicar` son las de `nueva` que antes estaban `pendiente` o no existían (foco de revisión 3).
  - `leerArchivoConfiguracion(archivo: File): Promise<unknown>` — rechaza (`Error` con «El archivo es demasiado grande para ser una configuración.») si `archivo.size > 65536`; quita un BOM inicial (`﻿`) antes de `JSON.parse`; si falla el parseo, «Este archivo no es una configuración de CruceFuzzy.» (foco 1).
  - `descargarConfiguracion(archivo: ArchivoConfiguracion): void` — Blob `application/json`, nombre `${saneado(nombre)}.crucefuzzy.json`, donde `saneado` quita `\/:*?"<>|` y recorta a 80 caracteres.
  - `apiConfiguracion.resolver(sesion: string, tareaAbierta: Tarea, configuracion: unknown): Promise<RespuestaResolver>` (POST JSON, mismo `peticion` que el resto).
  - `<FranjaConfiguracion enUso={...} campos={string[]} onQuitar={() => void} />`: «Usando «{nombre}» · {n} de {total} columnas encontradas[, {k} por confirmar] · Dejar de usarla» (spec §5.2); `Alerta` tono info no anunciada.
  - `<DialogoGuardarConfiguracion abierto nombreSugerido onGuardar={(nombre) => void} onCancelar />` sobre `Dialogo`, con un campo «Nombre» (1–120 caracteres) y botón «Guardar»; tras guardar, el asistente muestra «Configuración guardada. Para repetir esta tarea, cárguela en el paso 1.».
  - `<MarcaSugerida columna={ColumnaResuelta} onConfirmar={() => void} />`: `Etiqueta` tono alerta «Sugerida ({parecido}): la configuración decía {guardada}» + botón sutil «Confirmar». Y `<AvisoAusente guardada />`: «La configuración usaba “{guardada}”, que no está en este archivo. Elija otra.» (`pie`, `text-alerta`).

- [ ] **Paso 1: Implementar** tipos, servicio y componentes con esas firmas.
- [ ] **Paso 2: Comprobación** (`npm run verificar`): sin errores de tipos.

### Tarea 6: Cruzar — guardar, cargar y aplicar

**Archivos:**
- Modificar: `frontend/src/estado/asistente.ts`, `pasos/AsistenteCruce.tsx`, `pasos/Paso1Carga.tsx`, `pasos/Paso2Columnas.tsx`, `pasos/Paso4Salida.tsx`

**Interfaces:**
- Consume: todo lo de la tarea 5.
- Produce, en el reductor de cruce:
  - `EstadoAsistente.configuracion: ConfiguracionEnUso | null` (inicial `null`).
  - Acciones: `{ tipo: "configuracionCargada"; valor: ConfiguracionEnUso }` (aplica opciones: umbral, algoritmo, normalización, permitir múltiples); `{ tipo: "configuracionResuelta"; columnas: ColumnaResuelta[] }` (con `fusionarResolucion`; aplica a `columnas.a`/`columnas.b`/`salidaA`/`salidaB` sólo las de `aplicar` encontradas o sugeridas; si todas las `salida_x` de un lado salen ausentes, no toca ese lado — foco 2); `{ tipo: "confirmarSugerencia"; clave: string }`; `{ tipo: "quitarConfiguracion" }`. La acción `"columna"` existente añade a `confirmadas` la clave de `columna_a`/`columna_b`.

- [ ] **Paso 1:** En el paso 1, bajo la zona de carga, enlace «Usar una configuración guardada» (input `file` oculto, `accept=".json"`): `leerArchivoConfiguracion` → `asegurarSesion` → `apiConfiguracion.resolver(sesion, "cruce", datos)` → `configuracionCargada` + `configuracionResuelta`. Errores del servidor (`ErrorApi`) en `AvisoError` con su mensaje; un fallo de red, con «No se pudo leer la configuración; vuelva a intentarlo» (spec §5.4), y se puede seguir sin ella.
- [ ] **Paso 2:** En `AsistenteCruce`, efecto que, con `configuracion` presente, vuelve a llamar a `resolver` cuando cambian `archivos.a` o `archivos.b`, y despacha `configuracionResuelta`. Pintar `FranjaConfiguracion` bajo `IndicadorPasos` con `campos = ["columna_a", "columna_b"]`.
- [ ] **Paso 3:** En el paso 2 (columnas), `MarcaSugerida`/`AvisoAusente` bajo cada selector según su `ColumnaResuelta`; `puedeAvanzar(estado, 2)` además exige `porConfirmar(estado.configuracion, ["columna_a","columna_b"]).length === 0`, con `PistaAccion` «Confirme {n} columna(s) sugerida(s)».
- [ ] **Paso 4:** En «Resultado»: nota con las `salida_a`/`salida_b` ausentes («La configuración incluía 2 columnas que no están en este archivo: …») y las sugeridas usadas; botón «Guardar configuración» en la tarjeta de descarga que abre `DialogoGuardarConfiguracion` (nombre sugerido «Cruce {columna_a} ↔ {columna_b}») y descarga un `ArchivoConfiguracion` armado desde el estado (`guardada` = fecha local `AAAA-MM-DD`).
- [ ] **Paso 5: Comprobación** (`npm run verificar`, `npm run build`) y **prueba manual** con el servidor de `iniciar.bat`: cruzar los ejemplos, guardar, empezar otro cruce, cargar la configuración antes de los archivos y después de ellos, con una copia de `expedientes_ejemplo.xlsx` en la que se renombre la columna comparada (sugerida) y se borre una de salida (nota). Repetir con el `.json` vuelto a guardar con el Bloc de notas en «UTF-8 con BOM».

### Tarea 7: Consolidar — guardar, cargar y aplicar

**Archivos:**
- Modificar: `frontend/src/estado/consolidacion.ts`, `consolidacion/AsistenteConsolidacion.tsx`, `consolidacion/PasoBase.tsx`, `consolidacion/PasoColumnas.tsx`, `consolidacion/PasoInforme.tsx`

**Interfaces:**
- Consume: tarea 5.
- Produce: en `EstadoConsolidar`, `configuracion: ConfiguracionEnUso | null` y las mismas cuatro acciones que en la tarea 6. `configuracionCargada` aplica `opcionesClave`, `permitirBorrado`, `aplicarClaveRepetidaBase`. `configuracionResuelta` aplica claves y construye `parejas` desde `parejas.destino[i]`/`parejas.origen[i]`: una pareja con algún lado ausente se incluye con ese lado vacío (`""`). Las acciones `claveBase`, `claveAportacion` y `parejas` existentes confirman las claves que tocan. `"siguienteTanda"` y `"deshecho"` conservan `configuracion`.

- [ ] **Paso 1:** Enlace «Usar una configuración guardada» en `PasoBase` (mismo flujo que la tarea 6, `tarea_abierta "consolidar"`); efecto de re-resolución en `AsistenteConsolidacion` cuando cambian `base` o `aportaciones`; `FranjaConfiguracion` con `campos = ["columna_clave_base", "columna_clave_aportacion", "parejas.destino", "parejas.origen"]`.
- [ ] **Paso 2:** En `PasoColumnas`, `MarcaSugerida`/`AvisoAusente` junto a cada selector de clave y de cada pareja; `puedeAvanzarConsolidar(estado, 3)` exige además cero sugerencias por confirmar; las parejas con un lado vacío ya impiden calcular como hoy.
- [ ] **Paso 3:** «Guardar configuración» en el informe (paso 4, junto a las cifras) y en «¿Y ahora?» como fila «¿Lo repetirá? Guardar configuración». Nombre sugerido «Consolidar por {claveBase}».
- [ ] **Paso 4: Comprobación** y **prueba manual**: consolidar los ejemplos, guardar, empezar otra consolidación, cargar la configuración y comprobar claves, parejas y opciones; repetir con un devuelto en el que se renombre la columna de una pareja.

### Tarea 8: Separar — guardar, cargar y aplicar

**Archivos:**
- Modificar: `frontend/src/separar/AsistenteSeparar.tsx`, `frontend/src/componentes/SepararPorColumnas.tsx`

**Interfaces:**
- Consume: tarea 5.
- Produce: `SepararPorColumnas` acepta `propuesta?: { columnas: ColumnaResuelta[]; confirmadas: string[] }`, `onConfirmar?: (clave: string) => void`, `onElegir?: (columnas: string[]) => void` (para saber qué guardar) y `onGuardarConfiguracion?: () => void` (pinta el botón «Guardar configuración» junto a «Separar y descargar» cuando hay columnas elegidas). Al recibir una `propuesta` nueva, preselecciona `columna1`/`columna2` desde las `columnas[0]`/`[1]` encontradas o sugeridas; el botón «Separar y descargar» se desactiva mientras `porConfirmar` no esté vacío. La configuración en uso vive en `AsistenteSeparar` (dentro de su `Guardado` en `sessionStorage`).

- [ ] **Paso 1:** Enlace de carga en el paso 1 de Separar, re-resolución al cambiar el archivo, `FranjaConfiguracion` con `campos = ["columnas"]`.
- [ ] **Paso 2:** `propuesta`, marcas y confirmación en `SepararPorColumnas`; guardar con nombre sugerido «Separar por {columna1}[ y {columna2}]». En el uso tras aplicar de Consolidar, `SepararPorColumnas` sigue funcionando sin `propuesta` (las props son opcionales).
- [ ] **Paso 3: Comprobación** y **prueba manual**: separar por AREA ASIGNADA, guardar, cargar en otro Separar con el mismo archivo (encontrada) y con una copia donde la columna se llame «Área asignada» (encontrada por forma) o «AREA ASIG.» (sugerida).

### Tarea 9: Documentación y cierre

**Archivos:**
- Modificar: `CLAUDE.md`, `README.md`

- [ ] **Paso 1:** `CLAUDE.md`: en «Estructura», `modelos/configuracion.py`, `servicios/configuraciones.py`, `rutas/configuracion.py`; en «Decisiones ya tomadas», fila «Configuraciones guardadas en un archivo que se descarga; el servidor es la autoridad del formato y del emparejamiento de columnas»; en «Pruebas», cifra total y filas de `test_configuraciones.py` y `test_api_configuracion.py`.
- [ ] **Paso 2:** `README.md`: sección «Repetir un trabajo» (guardar en el último paso, cargar en el paso 1, qué significa «sugerida» y «no está en este archivo») y la misma tabla de pruebas.
- [ ] **Paso 3: Comprobación final** completa (backend y frontend) y `empaquetar.bat` para dejar la copia al día.

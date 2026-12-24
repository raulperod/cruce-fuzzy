"""Consolidación de un archivo base con los archivos que devuelve la gente.

El archivo base se reparte para que varias personas rellenen unas columnas, y
después hay que integrar lo que devuelven. Aquí se calcula **qué cambiaría**
antes de tocar nada, para que una persona lo revise y decida.

Reglas de diseño, todas por seguridad de los datos:

* El emparejamiento es **exacto** por la columna clave, nunca aproximado: esto
  escribe sobre el archivo base y una coincidencia equivocada corrompe un
  registro. La clave se puede normalizar (espacios, mayúsculas, acentos, ceros
  a la izquierda que Excel se come al abrir y guardar).
* **Nunca se sobrescribe con vacío** salvo que se pida expresamente: que
  alguien no rellenara su celda no puede borrar lo que ya había.
* Ante una **clave repetida**, en la base o en lo devuelto, no se adivina: esas
  filas se dejan fuera y se informa.
* Con varios archivos devueltos, si dos proponen valores distintos para la
  misma celda es un **conflicto**, y no se aplica ninguno mientras no se elija.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import polars as pl

from errores import ColumnaInexistente, ConfiguracionInvalida
from servicios.normalizacion import a_texto, canonizar_par

TIPO_RELLENO = "RELLENO"
TIPO_MODIFICACION = "MODIFICACION"
TIPO_BORRADO = "BORRADO"
TIPO_CONFLICTO = "CONFLICTO"

INCIDENCIA_CLAVE_DUPLICADA_BASE = "CLAVE_DUPLICADA_BASE"
INCIDENCIA_CLAVE_DUPLICADA_APORTACION = "CLAVE_DUPLICADA_APORTACION"
INCIDENCIA_SIN_CORRESPONDENCIA = "SIN_CORRESPONDENCIA"
INCIDENCIA_CLAVE_VACIA = "CLAVE_VACIA"

# Cuántas filas concretas se guardan por incidencia para poder revisarlas a
# mano. Esto es para inspeccionar casos, no para exportar el archivo entero:
# con archivos grandes, mandar cada fila repetida inflaría la respuesta sin
# que nadie vaya a leer más que las primeras.
MAX_DETALLES_INCIDENCIA = 500

# Tope de archivos que se generan de una vez al separar por columna. Una
# columna que no sirve para separar (una con miles de valores casi todos
# distintos, como un folio) no debe intentar generar miles de archivos.
MAX_GRUPOS_SEPARAR = 200

ETIQUETA_SIN_VALOR = "(vacío)"

_DIACRITICOS = r"[\u0300-\u036f]"


# ---------------------------------------------------------------------------
# Configuración
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class OpcionesClave:
    """Cómo se compara la columna clave entre la base y lo devuelto."""

    recortar_espacios: bool = True
    ignorar_mayusculas: bool = True
    ignorar_acentos: bool = False
    # Excel convierte "007" en 7 al abrir y guardar: esto los vuelve a igualar.
    ignorar_ceros_izquierda: bool = False


@dataclass(frozen=True)
class ParejaColumnas:
    """Una columna de la base que se actualiza desde una del archivo devuelto."""

    destino: str
    origen: str


@dataclass(frozen=True)
class OpcionesConsolidacion:
    clave: OpcionesClave = field(default_factory=OpcionesClave)
    permitir_borrado: bool = False
    # Por defecto una clave repetida en el base deja esas filas fuera (no se
    # puede saber a cuál corresponde el dato). Con esto en verdadero, se
    # escribe el mismo dato devuelto en todas las filas que comparten la
    # clave: es una decisión explícita de la persona, no una que se adivine.
    aplicar_a_clave_repetida_base: bool = False


@dataclass(frozen=True)
class Aportacion:
    """Uno de los archivos devueltos."""

    nombre: str
    datos: pl.DataFrame
    columna_clave: str
    # Cuál es, para quien llama: dos pueden llamarse igual.
    ranura: str | None = None


# ---------------------------------------------------------------------------
# Resultado
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Alternativa:
    """Uno de los valores que propone un archivo para una celda en conflicto."""

    origen: str
    valor: str
    valor_crudo: Any = None


@dataclass
class Cambio:
    """Un cambio propuesto sobre una celda del archivo base."""

    fila_base: int
    clave: str
    columna: str
    valor_actual: str
    valor_nuevo: str
    tipo: str
    origen: str
    valor_crudo: Any = None
    alternativas: tuple[Alternativa, ...] = ()

    @property
    def identificador(self) -> str:
        """Identificador estable de la celda, para excluir cambios concretos."""
        return f"{self.fila_base}|{self.columna}"


@dataclass(frozen=True)
class DetalleIncidencia:
    """Una fila concreta detrás de una incidencia, para poder revisarla a mano."""

    fila: int
    clave: str


@dataclass
class Incidencia:
    """Algo que hay que contar pero que no se resuelve solo."""

    tipo: str
    origen: str
    cantidad: int
    detalle: str
    # Las primeras filas afectadas, acotadas por MAX_DETALLES_INCIDENCIA.
    detalles: tuple[DetalleIncidencia, ...] = ()
    # La del archivo devuelto al que se refiere; sin ella, el base.
    ranura: str | None = None


@dataclass
class Informe:
    cambios: list[Cambio]
    incidencias: list[Incidencia]
    estadisticas: dict[str, Any]

    def por_tipo(self, tipo: str) -> list[Cambio]:
        return [cambio for cambio in self.cambios if cambio.tipo == tipo]


@dataclass(frozen=True)
class GrupoSeparado:
    """Las filas del base que comparten los mismos valores en las columnas elegidas.

    ``ruta`` lleva un valor por columna, en el mismo orden en que se eligieron:
    con una columna es ``(valor,)`` y da un archivo; con dos, ``(carpeta,
    archivo)`` — el primer valor es la carpeta y el segundo, el archivo dentro.
    """

    ruta: tuple[str, ...]
    filas: tuple[int, ...]  # índices 0-based dentro del archivo base


# ---------------------------------------------------------------------------
# Clave
# ---------------------------------------------------------------------------


def normalizar_clave(serie: pl.Series, opciones: OpcionesClave) -> pl.Series:
    """Deja la columna clave en la forma con la que se van a comparar las filas."""
    expr = pl.col("valor").cast(pl.String).fill_null("")
    if opciones.recortar_espacios:
        expr = expr.str.strip_chars()
    if opciones.ignorar_mayusculas:
        expr = expr.str.to_uppercase()
    if opciones.ignorar_acentos:
        expr = expr.str.normalize("NFD").str.replace_all(_DIACRITICOS, "")
    if opciones.ignorar_ceros_izquierda:
        # Sin mirar hacia delante: el motor de expresiones regulares de polars
        # no admite look-ahead. Se quitan los ceros y se repone uno si la clave
        # se quedaba en nada; una clave que ya venía vacía sigue vacía, porque
        # eso se informa aparte.
        despojada = expr.str.strip_chars_start("0")
        expr = (
            pl.when(expr.str.len_chars() == 0)
            .then(expr)
            .when(despojada.str.len_chars() == 0)
            .then(pl.lit("0"))
            .otherwise(despojada)
        )
    marco = a_texto(serie).rename("valor").to_frame()
    return marco.select(expr).to_series().rename("clave")


# ---------------------------------------------------------------------------
# Cálculo del informe
# ---------------------------------------------------------------------------


def _validar(
    base: pl.DataFrame, clave: str, aportaciones: list[Aportacion], parejas: list[ParejaColumnas]
) -> None:
    if not parejas:
        raise ConfiguracionInvalida("Debe elegir al menos una columna que actualizar.")
    if clave not in base.columns:
        raise ColumnaInexistente(f"La columna '{clave}' no existe en el archivo base.")
    faltan = [pareja.destino for pareja in parejas if pareja.destino not in base.columns]
    if faltan:
        raise ColumnaInexistente(
            "Estas columnas no existen en el archivo base: " + ", ".join(faltan[:5])
        )
    for aportacion in aportaciones:
        if aportacion.columna_clave not in aportacion.datos.columns:
            raise ColumnaInexistente(
                f"La columna '{aportacion.columna_clave}' no existe en '{aportacion.nombre}'."
            )
        ausentes = [
            pareja.origen for pareja in parejas if pareja.origen not in aportacion.datos.columns
        ]
        if ausentes:
            raise ColumnaInexistente(
                f"Estas columnas no existen en '{aportacion.nombre}': " + ", ".join(ausentes[:5])
            )
    destinos = [pareja.destino for pareja in parejas]
    if len(set(destinos)) != len(destinos):
        raise ConfiguracionInvalida("Hay una columna del archivo base asignada más de una vez.")


def _detalles(marco: pl.DataFrame) -> tuple[DetalleIncidencia, ...]:
    """Las primeras filas de una incidencia, tal y como venían en su archivo."""
    recorte = marco.head(MAX_DETALLES_INCIDENCIA)
    return tuple(
        DetalleIncidencia(fila=int(fila), clave=original)
        for fila, original in zip(
            recorte.get_column("fila"), recorte.get_column("original"), strict=True
        )
    )


def indice_por_clave(
    claves: pl.Series,
    originales: pl.Series,
    etiqueta: str,
    incidencias: list[Incidencia],
    *,
    dejar_fuera_repetidas: bool = True,
    tipo_repetida: str | None = None,
) -> tuple[pl.DataFrame, int]:
    """Tabla clave -> fila -> texto original, dejando fuera vacías y repetidas.

    ``dejar_fuera_repetidas=False`` sólo tiene efecto para la clave del
    archivo base: en vez de excluir las filas con clave repetida, se dejan
    todas en el índice para que cada una reciba el mismo dato devuelto. Lo
    decide la persona a propósito, marcando la casilla del paso 3.

    ``tipo_repetida`` fija el tipo de la incidencia de claves repetidas; sin
    él, se deduce de la etiqueta (base o archivo devuelto). Lo usa
    «Comparar dos versiones», que tiene otras dos etiquetas.
    """
    marco = pl.DataFrame(
        {"clave": claves, "fila": np.arange(len(claves), dtype=np.int64), "original": originales}
    )

    vacias = marco.filter(pl.col("clave") == "")
    if vacias.height:
        incidencias.append(
            Incidencia(
                tipo=INCIDENCIA_CLAVE_VACIA,
                origen=etiqueta,
                cantidad=vacias.height,
                detalle="Filas sin valor en la columna clave: no se pueden emparejar.",
                detalles=_detalles(vacias),
            )
        )
    marco = marco.filter(pl.col("clave") != "")

    repetidas = (
        marco.group_by("clave").len().filter(pl.col("len") > 1).get_column("clave").to_list()
    )
    if repetidas:
        filas_repetidas = marco.filter(pl.col("clave").is_in(repetidas)).sort("clave", "fila")
        # Si prácticamente toda la columna es un único valor repetido, no es
        # una clave de verdad (por ejemplo, se eligió por error "ENTIDAD").
        # Aplicar el mismo dato a todas esas filas sería escribir en el
        # archivo entero, así que esto nunca se activa por más que se pida.
        clave_inservible = marco.get_column("clave").n_unique() <= 1 and marco.height > 1
        excluir = dejar_fuera_repetidas or clave_inservible
        incidencias.append(
            Incidencia(
                tipo=tipo_repetida
                or (
                    INCIDENCIA_CLAVE_DUPLICADA_BASE
                    if etiqueta == "archivo base"
                    else INCIDENCIA_CLAVE_DUPLICADA_APORTACION
                ),
                origen=etiqueta,
                cantidad=len(repetidas),
                detalle=(
                    "Claves repetidas: sus filas se dejan fuera porque no se puede "
                    "saber a cuál corresponde el dato."
                    if excluir
                    else "Claves repetidas: se escribirá el mismo dato devuelto en todas las "
                    "filas del archivo base que comparten cada una de estas claves."
                ),
                detalles=_detalles(filas_repetidas),
            )
        )
        if excluir:
            marco = marco.filter(~pl.col("clave").is_in(repetidas))

    return marco, len(repetidas)


def _clasificar(actual: str, nuevo: str) -> str | None:
    if actual == nuevo:
        return None
    if actual == "":
        return TIPO_RELLENO
    if nuevo == "":
        return TIPO_BORRADO
    return TIPO_MODIFICACION


def _cambios_de_pareja(
    columna: str,
    columna_base: pl.Series,
    columna_nueva: pl.Series,
    filas_base: np.ndarray[Any, Any],
    filas_nuevas: np.ndarray[Any, Any],
    claves_originales: pl.Series,
    origen: str,
    permitir_borrado: bool,
) -> list[Cambio]:
    """Los cambios de una pareja de columnas en las filas emparejadas.

    Lo que no cambia se descarta con polars antes de llegar a Python (regla 2 de
    rendimiento): recorrer todas las filas emparejadas y consultar la clave y el valor
    crudo celda a celda costaba 2,4 s con un millón. Da lo mismo que `_clasificar`
    fila a fila: ``ne_missing``/``eq_missing`` tratan el nulo como Python."""
    canon_base, canon_nueva = canonizar_par(columna_base, columna_nueva)
    actuales = canon_base.gather(filas_base)
    nuevos = canon_nueva.gather(filas_nuevas)
    cambia = actuales.ne_missing(nuevos)
    if not permitir_borrado:
        cambia = cambia & ~(nuevos.eq_missing("") & actuales.ne_missing(""))
    posiciones = cambia.arg_true().to_numpy()
    if posiciones.size == 0:
        return []
    filas_cambiadas = filas_base[posiciones]
    claves = claves_originales.gather(filas_cambiadas).to_list()
    crudos = columna_nueva.gather(filas_nuevas[posiciones]).to_list()
    resultado: list[Cambio] = []
    for fila_base, clave, actual, nuevo, crudo in zip(
        filas_cambiadas.tolist(),
        claves,
        actuales.gather(posiciones).to_list(),
        nuevos.gather(posiciones).to_list(),
        crudos,
        strict=True,
    ):
        tipo = _clasificar(actual, nuevo)
        if tipo is None:  # pragma: no cover - lo descarta ``cambia``
            continue
        resultado.append(
            Cambio(
                fila_base=fila_base,
                clave=clave,
                columna=columna,
                valor_actual=actual,
                valor_nuevo=nuevo,
                tipo=tipo,
                origen=origen,
                valor_crudo=crudo,
            )
        )
    return resultado


def calcular_informe(
    base: pl.DataFrame,
    columna_clave: str,
    aportaciones: list[Aportacion],
    parejas: list[ParejaColumnas],
    opciones: OpcionesConsolidacion | None = None,
) -> Informe:
    """Calcula todos los cambios que producirían los archivos devueltos."""
    opciones = opciones or OpcionesConsolidacion()
    _validar(base, columna_clave, aportaciones, parejas)

    incidencias: list[Incidencia] = []
    claves_base = normalizar_clave(base.get_column(columna_clave), opciones.clave)
    claves_originales = a_texto(base.get_column(columna_clave))
    indice_base, duplicadas_base = indice_por_clave(
        claves_base,
        claves_originales,
        "archivo base",
        incidencias,
        dejar_fuera_repetidas=not opciones.aplicar_a_clave_repetida_base,
    )

    cambios: list[Cambio] = []
    emparejadas_total = 0

    for aportacion in aportaciones:
        previas = len(incidencias)
        claves_nuevas = normalizar_clave(
            aportacion.datos.get_column(aportacion.columna_clave), opciones.clave
        )
        originales_nuevas = a_texto(aportacion.datos.get_column(aportacion.columna_clave))
        indice_nuevo, _ = indice_por_clave(
            claves_nuevas, originales_nuevas, aportacion.nombre, incidencias
        )

        emparejado = (
            indice_nuevo.select("clave", "fila")
            .join(
                indice_base.rename({"fila": "fila_base"}).select("clave", "fila_base"),
                on="clave",
                how="inner",
            )
            .sort("fila_base")
        )
        sin_correspondencia = indice_nuevo.join(indice_base.select("clave"), on="clave", how="anti")
        if sin_correspondencia.height:
            incidencias.append(
                Incidencia(
                    tipo=INCIDENCIA_SIN_CORRESPONDENCIA,
                    origen=aportacion.nombre,
                    cantidad=sin_correspondencia.height,
                    detalle=(
                        "Filas cuya clave no está en el archivo base. No se añaden: "
                        "revíselas por si se agregaron filas nuevas."
                    ),
                    detalles=_detalles(sin_correspondencia),
                )
            )
        for incidencia in incidencias[previas:]:
            incidencia.ranura = aportacion.ranura
        if emparejado.height == 0:
            continue
        emparejadas_total += emparejado.height

        filas_nuevas = emparejado.get_column("fila").to_numpy()
        filas_base = emparejado.get_column("fila_base").to_numpy()

        for pareja in parejas:
            cambios.extend(
                _cambios_de_pareja(
                    pareja.destino,
                    base.get_column(pareja.destino),
                    aportacion.datos.get_column(pareja.origen),
                    filas_base,
                    filas_nuevas,
                    claves_originales,
                    aportacion.nombre,
                    opciones.permitir_borrado,
                )
            )

    cambios = _resolver_conflictos(cambios)
    # El informe se lee al lado del archivo: se ordena por fila y por el orden
    # de las columnas en la base, no alfabéticamente.
    orden_columna = {nombre: posicion for posicion, nombre in enumerate(base.columns)}
    cambios.sort(key=lambda cambio: (cambio.fila_base, orden_columna[cambio.columna]))

    estadisticas = {
        "filas_base": base.height,
        "aportaciones": len(aportaciones),
        "filas_emparejadas": emparejadas_total,
        "claves_duplicadas_base": duplicadas_base,
        "total_cambios": len(cambios),
        "rellenos": sum(1 for c in cambios if c.tipo == TIPO_RELLENO),
        "modificaciones": sum(1 for c in cambios if c.tipo == TIPO_MODIFICACION),
        "borrados": sum(1 for c in cambios if c.tipo == TIPO_BORRADO),
        "conflictos": sum(1 for c in cambios if c.tipo == TIPO_CONFLICTO),
        "filas_afectadas": len({c.fila_base for c in cambios}),
    }
    return Informe(cambios=cambios, incidencias=incidencias, estadisticas=estadisticas)


def _resolver_conflictos(cambios: list[Cambio]) -> list[Cambio]:
    """Une los cambios que caen sobre la misma celda desde archivos distintos.

    Si todos proponen lo mismo, se queda uno solo. Si proponen valores
    distintos, se marca como conflicto y **no se elige por nosotros**: se
    guardan todas las alternativas para que decida una persona.
    """
    agrupados: dict[tuple[int, str], list[Cambio]] = defaultdict(list)
    for cambio in cambios:
        agrupados[(cambio.fila_base, cambio.columna)].append(cambio)

    resultado: list[Cambio] = []
    for grupo in agrupados.values():
        if len(grupo) == 1:
            resultado.append(grupo[0])
            continue

        valores = {cambio.valor_nuevo for cambio in grupo}
        primero = grupo[0]
        if len(valores) == 1:
            primero.origen = ", ".join(dict.fromkeys(cambio.origen for cambio in grupo))
            resultado.append(primero)
            continue

        primero.tipo = TIPO_CONFLICTO
        primero.alternativas = tuple(
            Alternativa(cambio.origen, cambio.valor_nuevo, cambio.valor_crudo) for cambio in grupo
        )
        primero.origen = ", ".join(dict.fromkeys(cambio.origen for cambio in grupo))
        resultado.append(primero)
    return resultado


# ---------------------------------------------------------------------------
# Aplicación
# ---------------------------------------------------------------------------


def seleccionar(cambios: list[Cambio], exclusiones: set[str]) -> list[Cambio]:
    """Cambios que se van a aplicar de verdad.

    Se trabaja con **exclusiones** y no con inclusiones porque el caso normal es
    "aplícalo todo menos estos": así la petición no lleva miles de
    identificadores. Los conflictos van al revés, se excluyen salvo que se
    incluyan expresamente, porque nadie ha decidido cuál gana.
    """
    return [
        cambio
        for cambio in cambios
        if cambio.identificador not in exclusiones and cambio.tipo != TIPO_CONFLICTO
    ]


def _columna_actualizada(serie: pl.Series, cambios: list[Cambio]) -> pl.Series:
    """Devuelve la columna con los valores nuevos puestos en su sitio."""
    valores = serie.to_list()
    for cambio in cambios:
        valores[cambio.fila_base] = cambio.valor_crudo

    # Una columna que venía entera vacía no tiene tipo útil: se deduce del dato.
    if serie.dtype == pl.Null:
        return pl.Series(serie.name, valores)
    try:
        actualizada = pl.Series(serie.name, valores, dtype=serie.dtype)
    except (TypeError, ValueError, pl.exceptions.PolarsError):
        return pl.Series(
            serie.name, [None if v is None else str(v) for v in valores], dtype=pl.String
        )
    # Si el tipo original no admitía algún valor nuevo, polars lo dejaría en
    # nulo sin avisar: en ese caso se pasa toda la columna a texto.
    perdidos = any(
        actualizada[cambio.fila_base] is None and cambio.valor_crudo is not None
        for cambio in cambios
    )
    if perdidos:
        return pl.Series(
            serie.name, [None if v is None else str(v) for v in valores], dtype=pl.String
        )
    return actualizada


def aplicar(base: pl.DataFrame, cambios: list[Cambio]) -> pl.DataFrame:
    """Devuelve el archivo base con los cambios aplicados."""
    if not cambios:
        return base
    por_columna: dict[str, list[Cambio]] = defaultdict(list)
    for cambio in cambios:
        por_columna[cambio.columna].append(cambio)

    return base.with_columns(
        [
            _columna_actualizada(base.get_column(columna), grupo)
            for columna, grupo in por_columna.items()
        ]
    )


def resolver_conflicto(cambio: Cambio, origen_elegido: str) -> Cambio:
    """Convierte un conflicto en un cambio normal, con el valor que se eligió.

    No se elige por el usuario en ningún caso: hasta que alguien dice qué
    archivo gana, la celda no se toca.
    """
    for alternativa in cambio.alternativas:
        if alternativa.origen == origen_elegido:
            cambio.valor_nuevo = alternativa.valor
            cambio.valor_crudo = alternativa.valor_crudo
            cambio.origen = alternativa.origen
            cambio.tipo = TIPO_RELLENO if cambio.valor_actual == "" else TIPO_MODIFICACION
            cambio.alternativas = ()
            return cambio
    raise ConfiguracionInvalida(f"'{origen_elegido}' no propone ningún valor para esa celda.")


# ---------------------------------------------------------------------------
# Separar por columna
# ---------------------------------------------------------------------------


def agrupar_por_columnas(base: pl.DataFrame, columnas: list[str]) -> list[GrupoSeparado]:
    """Agrupa las filas del base según los valores de una o dos columnas.

    Con una columna, cada valor distinto da un archivo. Con dos, el primer
    valor es una carpeta y el segundo, un archivo dentro de ella.

    Esto sólo **lee** el base: a diferencia de la consolidación, no escribe
    nada sobre él, así que no hace falta emparejamiento exacto ni informar de
    ambigüedades. Se agrupa con expresiones de polars, nunca fila a fila; el
    único recorrido en Python es sobre la lista de grupos, acotada por
    MAX_GRUPOS_SEPARAR.
    """
    if not columnas or len(columnas) > 2:
        raise ConfiguracionInvalida("Se puede separar por una o dos columnas, no por más.")
    if len(columnas) == 2 and columnas[0] == columnas[1]:
        raise ConfiguracionInvalida("Elija dos columnas distintas para separar.")
    for columna in columnas:
        if columna not in base.columns:
            raise ColumnaInexistente(f"La columna '{columna}' no existe en el archivo base.")

    nombres_internos = [f"_nivel_{indice}" for indice in range(len(columnas))]
    datos: dict[str, Any] = {"fila": np.arange(base.height, dtype=np.int64)}
    for nombre_interno, columna in zip(nombres_internos, columnas, strict=True):
        datos[nombre_interno] = a_texto(base.get_column(columna))
    marco = pl.DataFrame(datos)
    marco = marco.with_columns(
        [
            pl.when(pl.col(nombre_interno) == "")
            .then(pl.lit(ETIQUETA_SIN_VALOR))
            .otherwise(pl.col(nombre_interno))
            .alias(nombre_interno)
            for nombre_interno in nombres_internos
        ]
    )

    # Se valida la primera columna (las carpetas) antes de calcular la
    # segunda: si ya no sirve por sí sola, no hace falta seguir.
    valores_primer_nivel = marco.get_column(nombres_internos[0]).n_unique()
    if valores_primer_nivel > MAX_GRUPOS_SEPARAR:
        raise ConfiguracionInvalida(
            f"«{columnas[0]}» tiene {valores_primer_nivel} valores distintos, más de los "
            f"{MAX_GRUPOS_SEPARAR} que se pueden separar de una vez. Elija una columna "
            "con menos valores distintos, como un área o un estatus."
        )
    if valores_primer_nivel <= 1:
        raise ConfiguracionInvalida(
            f"«{columnas[0]}» tiene el mismo valor en todas las filas: no serviría para "
            "separar el archivo. Elija una columna con varios valores distintos."
        )

    agrupado = marco.group_by(nombres_internos).agg(pl.col("fila")).sort(nombres_internos)

    if agrupado.height > MAX_GRUPOS_SEPARAR:
        descripcion = (
            "la combinación de las dos columnas" if len(columnas) == 2 else f"«{columnas[0]}»"
        )
        raise ConfiguracionInvalida(
            f"Se generarían {agrupado.height} archivos para {descripcion}, más de los "
            f"{MAX_GRUPOS_SEPARAR} permitidos de una vez. Elija columnas con menos "
            "valores distintos."
        )

    return [
        GrupoSeparado(
            ruta=tuple(fila[nombre_interno] for nombre_interno in nombres_internos),
            filas=tuple(int(f) for f in fila["fila"]),
        )
        for fila in agrupado.iter_rows(named=True)
    ]

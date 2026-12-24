"""Esquemas de la consolidación del archivo base."""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, SkipValidation, model_validator

from modelos.archivos import InfoArchivo
from modelos.comunes import Posicion
from modelos.reglas import OpcionesReglas, validar_opciones_reglas

FiltroTipo = Literal["TODOS", "RELLENO", "MODIFICACION", "BORRADO", "CONFLICTO"]


class OpcionesClaveEntrada(BaseModel):
    """Cómo se compara la columna clave entre la base y lo devuelto."""

    recortar_espacios: bool = True
    ignorar_mayusculas: bool = True
    ignorar_acentos: bool = False
    ignorar_ceros_izquierda: bool = False


class ParejaEntrada(BaseModel):
    """Una columna de la base que se actualiza desde una del archivo devuelto."""

    destino: str = Field(min_length=1, max_length=300)
    origen: str = Field(min_length=1, max_length=300)


class SolicitudInforme(BaseModel):
    """Configuración con la que se calcula qué cambiaría."""

    columna_clave_base: str = Field(min_length=1, max_length=300)
    columna_clave_aportacion: str = Field(min_length=1, max_length=300)
    parejas: list[ParejaEntrada] = Field(min_length=1, max_length=200)
    opciones_clave: OpcionesClaveEntrada = Field(default_factory=OpcionesClaveEntrada)
    permitir_borrado: bool = False
    # Por defecto, una clave repetida en el base deja esas filas fuera. Con
    # esto en verdadero se escribe el mismo dato devuelto en todas las filas
    # que comparten la clave.
    aplicar_a_clave_repetida_base: bool = False


class AlternativaSalida(BaseModel):
    origen: str
    valor: str


class CambioSalida(BaseModel):
    """Un cambio propuesto, tal y como se muestra en el informe."""

    identificador: str
    fila_excel: int
    clave: str
    columna: str
    valor_actual: str
    valor_nuevo: str
    tipo: str
    origen: str
    alternativas: list[AlternativaSalida] = Field(default_factory=list)
    # Si una ronda anterior ya decidió esta celda: en qué versión y si se
    # aplicó o se rechazó. La interfaz lo deja desmarcado por defecto.
    decidido_en_version: int | None = None
    decision_anterior: Literal["aplicado", "rechazado"] | None = None


class DetalleIncidenciaSalida(BaseModel):
    """Una de las filas concretas detrás de una incidencia."""

    fila_excel: int
    clave: str


class IncidenciaSalida(BaseModel):
    tipo: str
    origen: str
    cantidad: int
    detalle: str
    # Las primeras filas afectadas, acotadas; puede haber más que `cantidad`
    # si el conteo es por clave repetida y no por fila (ver `detalle`).
    detalles: list[DetalleIncidenciaSalida] = Field(default_factory=list)


class ResumenInforme(BaseModel):
    """Cifras del informe y lo que hay que revisar a mano."""

    filas_base: int
    aportaciones: int
    filas_emparejadas: int
    claves_duplicadas_base: int
    total_cambios: int
    rellenos: int
    modificaciones: int
    borrados: int
    conflictos: int
    filas_afectadas: int
    incidencias: list[IncidenciaSalida] = Field(default_factory=list)
    # Identificadores de los cambios sobre celdas ya decididas en rondas
    # anteriores: la interfaz los parte desmarcados.
    ya_decididos: list[str] = Field(default_factory=list)


class SolicitudPagina(BaseModel):
    """Trozo del informe que se quiere ver."""

    tipo: FiltroTipo = "TODOS"
    columna: str | None = None
    limite: int = Field(default=50, ge=1, le=500)
    desplazamiento: Posicion = 0


class PaginaCambios(BaseModel):
    cambios: list[CambioSalida]
    total: int


class ResolucionConflicto(BaseModel):
    """Qué archivo gana en una celda con valores distintos."""

    identificador: str
    origen: str


class SolicitudAplicar(BaseModel):
    """Qué cambios se aplican.

    Se envían las **exclusiones**, no las inclusiones: el caso normal es
    "aplícalo todo menos estos", y así la petición no lleva miles de
    identificadores.
    """

    exclusiones: list[str] = Field(default_factory=list, max_length=100_000)
    conflictos_resueltos: list[ResolucionConflicto] = Field(default_factory=list, max_length=10_000)


class ResultadoAplicacion(BaseModel):
    """Qué se aplicó y qué no, distinguiendo el motivo.

    Un cambio descartado a mano y un conflicto que nadie decidió no son lo
    mismo: mezclarlos daría un mensaje que no es cierto.
    """

    aplicados: int
    excluidos: int
    conflictos_sin_resolver: int = 0
    version: int
    filas_afectadas: int


class EntradaBitacora(BaseModel):
    version: int
    aportaciones: list[str]
    aplicados: int
    momento: str


class EstadoConsolidacionSalida(BaseModel):
    """Todo lo que la interfaz necesita saber del estado actual."""

    base: InfoArchivo | None = None
    aportaciones: list[InfoArchivo] = Field(default_factory=list)
    version: int = 0
    hay_informe: bool = False
    bitacora: list[EntradaBitacora] = Field(default_factory=list)
    se_puede_deshacer: bool = False


class SolicitudDescargaBase(BaseModel):
    """Cómo se quiere el archivo actualizado."""

    # "formato" conserva el aspecto del libro original escribiendo sólo las
    # celdas que cambian; "datos" lo regenera limpio, sin estilos.
    modo: Literal["formato", "datos"] = "formato"


class SolicitudSeparar(BaseModel):
    """Columnas por las que se reparte el archivo base en varios.

    Con una columna, un archivo por valor distinto. Con dos, la primera es
    la carpeta y la segunda, el archivo dentro de ella.
    """

    columnas: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(
        min_length=1, max_length=2
    )
    # Reglas de captura (y protección) que se escriben en cada archivo separado.
    # ``SkipValidation``: el esquema de la API las describe como ``OpcionesReglas``, pero
    # no se validan con los demás campos. Si se validaran con ellos, su falla saldría
    # como el 422 genérico junto al de ``columnas``; se validan en ``_validar_reglas``,
    # que pydantic sólo ejecuta cuando el resto ya es válido, y una falla sale como 400
    # con su motivo en español (``validar_opciones_reglas``).
    reglas: Annotated[OpcionesReglas | None, SkipValidation] = None

    @model_validator(mode="after")
    def _validar_reglas(self) -> Self:
        if self.reglas is not None and not isinstance(self.reglas, OpcionesReglas):
            self.reglas = validar_opciones_reglas(self.reglas)
        return self


class RespuestaLanzamientoSeparar(BaseModel):
    """Confirmación de que la separación se puso en cola."""

    id_tarea: str


class GrupoSalida(BaseModel):
    """Uno de los archivos generados al separar por columna."""

    # Un valor por columna elegida: con una, ``[valor]``; con dos,
    # ``[carpeta, archivo]``.
    ruta: list[str]
    filas: int
    nombre_archivo: str


class GrupoPrevio(BaseModel):
    """Un archivo que saldría al separar, antes de generarlo."""

    ruta: list[str]
    filas: int


class RespuestaPreviaSeparar(BaseModel):
    """Lo que saldría al separar por esas columnas, sin generar nada."""

    grupos: list[GrupoPrevio]


class RespuestaSeparar(BaseModel):
    """El .zip con un archivo (o carpeta de archivos) por cada combinación."""

    id_descarga: str
    nombre_archivo: str
    bytes: int
    grupos: list[GrupoSalida]
    aviso: str | None = None

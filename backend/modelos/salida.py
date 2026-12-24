"""Esquemas de la vista previa y de la generación del archivo resultado."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from servicios.cruce_fuzzy import MotivoSinCruce

FiltroEstado = Literal["TODOS", "CRUZADO", "SIN_CRUCE", "DUDOSO"]


class SeleccionColumnas(BaseModel):
    """Columnas elegidas de cada archivo para el resultado."""

    columnas_a: list[str] = Field(default_factory=list, max_length=500)
    columnas_b: list[str] = Field(default_factory=list, max_length=500)


class SolicitudVistaPrevia(SeleccionColumnas):
    """Trozo del resultado que se quiere ver antes de descargar."""

    estado: FiltroEstado = "TODOS"
    limite: int = Field(default=20, ge=1, le=200)
    desplazamiento: int = Field(default=0, ge=0)


class DetalleFilaPrevia(BaseModel):
    """Lo que ayuda a juzgar una fila y no va en el archivo."""

    # Otra fila de A se cruzó con la misma fila de B.
    repetido: bool = False
    # Sólo en las filas sin cruce: lo más parecido que había en B.
    candidato: str | None = None
    puntuacion_candidato: int | None = None
    # Con columna exacta, por qué no cruzó una fila cuyo nombre sí alcanzaba (o que no
    # tenía dato). Los dos valores, sólo si lo que pasa es que son distintos.
    motivo: MotivoSinCruce | None = None
    exacto_a: str | None = None
    exacto_b: str | None = None


class RespuestaVistaPrevia(BaseModel):
    columnas: list[str]
    filas: list[list[str | None]]
    total: int
    detalles: list[DetalleFilaPrevia] = Field(default_factory=list)
    umbral: int = 0


class SolicitudSalida(SeleccionColumnas):
    """Petición de generación del archivo final."""

    formato: Literal["xlsx", "csv"] = "xlsx"
    solo_sin_cruce: bool = False


class RespuestaSalida(BaseModel):
    id_descarga: str
    nombre_archivo: str
    bytes: int
    filas: int
    segundos: float

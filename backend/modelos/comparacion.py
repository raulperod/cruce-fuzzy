"""Esquemas de «Comparar dos versiones»."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from modelos.comunes import Posicion
from modelos.consolidacion import OpcionesClaveEntrada

NombreColumna = Annotated[str, Field(min_length=1, max_length=300)]


class ParColumnas(BaseModel):
    original: str
    nueva: str


class RespuestaColumnasComparacion(BaseModel):
    comunes: list[ParColumnas]
    solo_original: list[str]
    solo_nueva: list[str]
    chocan: list[str]
    clave_original: str | None
    clave_nueva: str | None


class SolicitudComparacion(BaseModel):
    columna_clave_original: NombreColumna
    columna_clave_nueva: NombreColumna
    opciones_clave: OpcionesClaveEntrada = Field(default_factory=OpcionesClaveEntrada)
    # Nombres de la versión original que no se comparan.
    columnas_excluidas: list[NombreColumna] = Field(default_factory=list, max_length=500)


class CambiosColumna(BaseModel):
    columna: str
    cantidad: int


class IncidenciaComparacion(BaseModel):
    tipo: str
    origen: str
    cantidad: int
    detalle: str


class ResumenComparacion(BaseModel):
    filas_original: int
    filas_nueva: int
    emparejadas: int
    anadidas: int
    quitadas: int
    filas_con_cambios: int
    celdas_cambiadas: int
    rellenos: int
    borrados: int
    modificados: int
    cambios_por_columna: list[CambiosColumna]
    segundos_total: float
    solo_original: list[str]
    solo_nueva: list[str]
    chocan: list[str]
    incidencias: list[IncidenciaComparacion]
    admite_marcado: bool
    columnas_comparadas: int


class SolicitudVistaPreviaComparacion(BaseModel):
    vista: Literal["cambios", "anadidas", "quitadas"] = "cambios"
    # Sólo filtra la vista de cambios: el nombre de la columna en la nueva.
    columna: NombreColumna | None = None
    limite: int = Field(default=50, ge=1, le=200)
    desplazamiento: Posicion = 0

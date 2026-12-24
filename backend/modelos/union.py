"""Esquemas de «Unir varios archivos»."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from modelos.comunes import Posicion


class SolicitudOrden(BaseModel):
    """Las ranuras de los archivos, en el orden en que se unirán."""

    ranuras: list[str] = Field(max_length=500)


class ColumnaPlan(BaseModel):
    nombre: str
    en_todos: bool
    faltan_en: list[str]
    convertida_a_texto: bool
    motivo: str | None


class ChoqueColumnas(BaseModel):
    archivo: str
    columnas: list[str]


class RespuestaPlanUnion(BaseModel):
    columnas: list[ColumnaPlan]
    chocan: list[ChoqueColumnas]
    admite_formato: bool


class SolicitudUnion(BaseModel):
    con_origen: bool = True


class FilasArchivo(BaseModel):
    nombre: str
    filas: int


class FaltaColumna(BaseModel):
    columna: str
    faltan_en: list[str]


class ConvertidaATexto(BaseModel):
    columna: str
    motivo: str


class ResumenUnion(BaseModel):
    archivos: list[FilasArchivo]
    filas: int
    columnas: int
    faltan: list[FaltaColumna]
    convertidas: list[ConvertidaATexto]
    chocan: list[ChoqueColumnas]
    admite_formato: bool
    segundos: float


class SolicitudVistaPreviaUnion(BaseModel):
    limite: int = Field(default=50, ge=1, le=200)
    desplazamiento: Posicion = 0


class SolicitudSalidaUnion(BaseModel):
    formato: Literal["xlsx", "csv"] = "xlsx"

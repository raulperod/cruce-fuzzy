"""Esquemas de «Encontrar duplicados»."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictInt

from config import ajustes
from modelos.comunes import Posicion
from modelos.cruce import Algoritmo, OpcionesNormalizacionEntrada

NombreColumna = Annotated[str, Field(min_length=1, max_length=300)]


class SolicitudDuplicados(BaseModel):
    """Con qué se buscan los duplicados de un archivo."""

    columna: NombreColumna
    columna_exacta: NombreColumna | None = None
    # Estricto: un umbral escrito como texto no se acepta como número.
    umbral: StrictInt = Field(
        default=ajustes.umbral_duplicados_por_defecto,
        ge=ajustes.umbral_minimo_duplicados,
        le=100,
    )
    algoritmo: Algoritmo = "token_sort_ratio"
    normalizacion: OpcionesNormalizacionEntrada = Field(
        default_factory=OpcionesNormalizacionEntrada
    )


class RespuestaLanzamientoDuplicados(BaseModel):
    id_tarea: str
    estado: str
    unicos: int
    segundos_estimados: float
    aviso: str | None = None


class ResumenDuplicados(BaseModel):
    filas: int
    grupos: int
    filas_en_grupos: int
    filas_sin_dato: int
    grupos_revisar: int
    grupos_grandes: int
    mayor_grupo: int
    unicos: int
    comparaciones: int
    segundos_total: float
    umbral: int
    columna_exacta: bool


class SolicitudVistaPreviaDuplicados(BaseModel):
    filtro: Literal["todos", "revisar"] = "todos"
    limite: int = Field(default=50, ge=1, le=200)
    desplazamiento: Posicion = 0


class SolicitudSalidaDuplicados(BaseModel):
    formato: Literal["xlsx", "csv"] = "xlsx"
    filas: Literal["duplicados", "todas"] = "duplicados"

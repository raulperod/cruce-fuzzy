"""Esquemas de «Revisar un archivo»."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, Field

from modelos.comunes import NombreColumna
from servicios.revision_archivo import ColumnaARevisar, Comparacion, Nivel, TipoRevision


class OpcionesRevision(BaseModel):
    revision: TipoRevision | None = None
    obligatoria: bool = False
    sin_repetir: bool = False
    desde: dt.date | None = None
    hasta: dt.date | None = None
    permitir_futuras: bool = False


class ColumnaRevisionEntrada(OpcionesRevision):
    nombre: NombreColumna

    def a_revisar(self) -> ColumnaARevisar:
        return ColumnaARevisar(**self.model_dump())


class ComparacionEntrada(BaseModel):
    """Con qué columnas de la misma fila se compara la CURP."""

    curp: NombreColumna
    nacimiento: NombreColumna | None = None
    sexo: NombreColumna | None = None
    rfc: NombreColumna | None = None
    nombre: NombreColumna | None = None
    paterno: NombreColumna | None = None
    materno: NombreColumna | None = None

    def a_comparar(self) -> Comparacion:
        return Comparacion(**self.model_dump())


class ColumnaPropuesta(OpcionesRevision):
    nombre: str
    ejemplos: list[str]


class RespuestaColumnasRevision(BaseModel):
    columnas: list[ColumnaPropuesta]
    comparacion: ComparacionEntrada | None
    # Si se puede descargar el libro marcado y, si no, por qué.
    copia: bool
    motivo_sin_copia: str | None


class SolicitudRevision(BaseModel):
    # Como en Limpiar: el tope de verdad lo comprueba el servicio, con su mensaje.
    columnas: list[ColumnaRevisionEntrada] = Field(max_length=500)
    comparacion: ComparacionEntrada | None = None


class ProblemasDeColumna(BaseModel):
    nombre: str
    errores: int
    por_confirmar: int


class ProblemasPorMotivo(BaseModel):
    motivo: str
    texto: str
    nivel: Nivel
    cuantos: int


class ResumenRevision(BaseModel):
    filas: int
    filas_con_problema: int
    errores: int
    por_confirmar: int
    avisos: list[str]
    columnas: list[ProblemasDeColumna]
    motivos: list[ProblemasPorMotivo]


class SolicitudProblemas(BaseModel):
    nivel: Nivel | None = None
    columna: NombreColumna | None = None
    motivo: str | None = Field(default=None, max_length=40)
    limite: int = Field(default=50, ge=1, le=200)
    desplazamiento: int = Field(default=0, ge=0, le=100_000_000)


class ProblemaSalida(BaseModel):
    # Como se ve en Excel: la 1 es la cabecera.
    fila: int
    columna: str
    otra_columna: str | None
    valor: str | None
    nivel: Nivel
    motivo: str
    texto: str


class RespuestaProblemas(BaseModel):
    total: int
    filas: list[ProblemaSalida]


class SolicitudSalidaRevision(BaseModel):
    formato: Literal["copia", "lista"] = "lista"

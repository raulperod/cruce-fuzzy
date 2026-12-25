"""Lo que responde «Estado del servidor» (sólo administradores).

Ni nombres de archivo, ni columnas, ni rutas, ni identificadores de sesión.
"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel

from servicios.estado_servidor import CodigoAviso


class AvisoServidor(BaseModel):
    codigo: CodigoAviso
    titulo: str
    que_hacer: str


class EspacioServidor(BaseModel):
    libre: int
    total: int


class EquipoServidor(BaseModel):
    """Nulo, lo que este equipo no dice."""

    disco: EspacioServidor | None
    memoria: EspacioServidor | None
    temperatura: float | None
    segundos_encendido: float | None
    version: str | None


class CopiasServidor(BaseModel):
    ultima: datetime | None
    cuantas: int
    ocupan: int


class TrabajoServidor(BaseModel):
    trabajo: str
    nombre: str
    en_cola: bool
    segundos: float
    porcentaje: float


class FallasServidor(BaseModel):
    trabajo: str
    # El código del error, nunca su mensaje. Vacío si el apunte no lo lleva.
    motivo: str
    cuantas: int
    ultima: datetime | None


class EstadoServidor(BaseModel):
    avisos: list[AvisoServidor]
    equipo: EquipoServidor
    copias: CopiasServidor
    trabajos: list[TrabajoServidor]
    sesiones: int
    fallas: list[FallasServidor]
    # Desde qué día (del servidor) se cuentan las fallas, para el filtro de Actividad.
    desde: date

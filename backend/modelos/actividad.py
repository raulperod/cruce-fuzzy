"""Esquemas de la consulta del registro de actividad (sólo administradores).

Los filtros llegan en la consulta (``?usuario=&tipo=...``) y se validan aquí, antes
de tocar la base: además de filtrar, van al apunte ``ACTIVIDAD_EXPORTADA`` de la
descarga, así que sólo admiten su forma (un usuario, un tipo o un trabajo conocidos,
un día), nunca texto libre. Un filtro vacío (un desplegable sin elegir) es como no
filtrar. Cualquier otro parámetro se rechaza (422).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from servicios.actividad import (
    CLAVES_DETALLE,
    PRIMER_DIA_FILTRO,
    TRABAJOS,
    ULTIMO_DIA_FILTRO,
)
from servicios.usuarios import PATRON_USUARIO


class FiltrosActividad(BaseModel):
    """Los filtros comunes del listado y del CSV. ``hasta`` incluye ese día entero."""

    model_config = ConfigDict(extra="forbid")

    usuario: str | None = Field(default=None, max_length=40)
    tipo: str | None = Field(default=None, max_length=64)
    trabajo: str | None = Field(default=None, max_length=32)
    desde: date | None = None
    hasta: date | None = None

    @field_validator("usuario", "tipo", "trabajo", "desde", "hasta", mode="before")
    @classmethod
    def _vacio_es_ninguno(cls, valor: object) -> object:
        return None if valor == "" else valor

    @field_validator("usuario")
    @classmethod
    def _usuario_valido(cls, valor: str | None) -> str | None:
        if valor is not None and PATRON_USUARIO.fullmatch(valor) is None:
            raise ValueError("no es un nombre de usuario válido")
        return valor

    @field_validator("tipo")
    @classmethod
    def _tipo_conocido(cls, valor: str | None) -> str | None:
        if valor is not None and valor not in CLAVES_DETALLE:
            raise ValueError("no es un tipo de apunte conocido")
        return valor

    @field_validator("trabajo")
    @classmethod
    def _trabajo_conocido(cls, valor: str | None) -> str | None:
        if valor is not None and valor not in TRABAJOS:
            raise ValueError("no es un trabajo conocido")
        return valor

    @field_validator("desde", "hasta")
    @classmethod
    def _dia_admitido(cls, valor: date | None) -> date | None:
        # Fuera de esto no hay apuntes, y en los extremos del calendario pasar el día a la
        # hora del servidor falla (un 500 en vez de un 422).
        if valor is not None and not PRIMER_DIA_FILTRO <= valor <= ULTIMO_DIA_FILTRO:
            raise ValueError(
                f"la fecha debe estar entre {PRIMER_DIA_FILTRO.isoformat()} y "
                f"{ULTIMO_DIA_FILTRO.isoformat()}"
            )
        return valor

    @model_validator(mode="after")
    def _fechas_en_orden(self) -> FiltrosActividad:
        if self.desde is not None and self.hasta is not None and self.desde > self.hasta:
            raise ValueError("la fecha «desde» es posterior a «hasta»")
        return self


class ConsultaActividad(FiltrosActividad):
    """El listado: del más nuevo al más viejo, por páginas (``antes_de`` es un ``id``)."""

    # Hasta el mayor entero de SQLite: uno más daría un OverflowError (500), no un 422.
    antes_de: int | None = Field(default=None, ge=1, le=2**63 - 1)
    limite: int = Field(default=100, ge=1, le=500)


class ApunteActividad(BaseModel):
    id: int
    fecha: datetime
    usuario: str
    # El nombre actual de esa cuenta, o vacío (``sistema``, ``consola``, una que ya no existe).
    nombre: str
    ip: str
    tipo: str
    trabajo: str
    sesion: str
    detalle: dict[str, object]
    resultado: Literal["bien", "fallo", "cancelado"]


class ZonaServidor(BaseModel):
    """La zona horaria del servidor, ahora: los días de los filtros son los suyos.

    Para que la interfaz pueda decir «los días son los del servidor (UTC-06:00)» y no
    los del navegador. ``nombre`` es el que da el sistema («CST»; en Windows, uno largo),
    ``desplazamiento`` el de ahora respecto de UTC («-06:00»).
    """

    nombre: str
    desplazamiento: str


class PaginaActividad(BaseModel):
    apuntes: list[ApunteActividad]
    # El ``antes_de`` de la página siguiente, o nada si ésta es la última.
    siguiente: int | None
    zona: ZonaServidor


class IntegridadActividad(BaseModel):
    integra: bool
    comprobados: int
    desde: datetime | None
    problema: str | None
    aviso: str | None
    # Dónde se rompe la cadena: el primer apunte que falta o, si no falta ninguno, el
    # que no cuadra (``servicios.actividad.Integridad``). Nada si es íntegra.
    apunte: int | None

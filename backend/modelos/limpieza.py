"""Esquemas de «Limpiar columnas»."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from modelos.configuracion import MayusculasLimpieza, NombreColumna
from modelos.salida import RespuestaSalida


class ColumnaLimpiable(BaseModel):
    nombre: str
    limpiable: bool
    # Por qué no se puede limpiar («es de números»); nulo si es de texto.
    motivo: str | None = None


class RespuestaColumnasLimpieza(BaseModel):
    columnas: list[ColumnaLimpiable]
    # Un .xls antiguo se entrega como .xlsx de datos, sin el formato original.
    sale_sin_formato: bool


class ColumnaSolicitada(BaseModel):
    nombre: NombreColumna
    espacios: bool = True
    mayusculas: MayusculasLimpieza = "sin_cambio"
    quitar_acentos: bool = False
    conservar_enie: bool = True


class SolicitudLimpieza(BaseModel):
    # El tope de seguridad está por encima del de `ajustes.max_columnas_limpieza`
    # a propósito: ése lo comprueba la ruta, con un mensaje que dice el máximo;
    # pydantic sólo evita listas disparatadas. Lo mismo con las repetidas.
    columnas: list[ColumnaSolicitada] = Field(min_length=1, max_length=500)
    # Para un .xlsx: «copia» conserva el formato (openpyxl, con su tope de celdas);
    # «datos» saca un .xlsx sólo con los datos, como un .xls. En un .csv o un .xls
    # no cambia nada: el .csv se reescribe siempre y el .xls siempre sale de datos.
    formato: Literal["copia", "datos"] = "copia"


class EjemploLimpieza(BaseModel):
    antes: str
    # Nulo: la celda queda vacía.
    despues: str | None


class ResumenColumnaSalida(BaseModel):
    nombre: str
    cambian: int
    quedan_vacias: int
    ejemplos: list[EjemploLimpieza]


class RespuestaVistaPreviaLimpieza(BaseModel):
    columnas: list[ResumenColumnaSalida]
    total_cambian: int


class RespuestaResultadoLimpieza(RespuestaSalida):
    escritas: int
    # Celdas con fórmula, que no se tocan.
    con_formula: int
    # Celdas que ya no contenían el texto revisado.
    no_coinciden: int

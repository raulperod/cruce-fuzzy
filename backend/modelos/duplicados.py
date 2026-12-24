"""Esquemas de «Encontrar duplicados»."""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, StrictInt, model_validator

from config import ajustes
from modelos.comunes import Posicion
from modelos.cruce import Algoritmo, OpcionesNormalizacionEntrada
from servicios.depuracion import ReglaConservar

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


class DecisionGrupoEntrada(BaseModel):
    """Lo que una persona decidió sobre un grupo."""

    grupo: Posicion
    # Las filas que se quedan; vacía sólo con ``todas`` («No son duplicados»).
    conservar: list[Posicion] = Field(default_factory=list, max_length=1000)
    todas: bool = False


class ConDepuracion(BaseModel):
    """Con qué se decide la fila que se conserva en cada grupo."""

    regla: ReglaConservar = "completa"
    # Sólo con «reciente».
    columna_fecha: NombreColumna | None = None
    decisiones: list[DecisionGrupoEntrada] = Field(default_factory=list, max_length=5000)

    @model_validator(mode="after")
    def _con_su_columna(self) -> Self:
        if self.regla == "reciente" and self.columna_fecha is None:
            raise ValueError("la regla necesita una columna de fecha")
        return self


class SolicitudVistaPreviaDuplicados(ConDepuracion):
    filtro: Literal["todos", "revisar"] = "todos"
    # Sólo este grupo, sin mirar el filtro: lo que enseña el panel.
    grupo: Posicion | None = None
    limite: int = Field(default=50, ge=1, le=200)
    desplazamiento: Posicion = 0


class DetalleFilaDuplicada(BaseModel):
    fila: int
    grupo: int
    conserva: bool
    # Lo decidió una persona, no la regla.
    decidido: bool


class ConteosDepuracion(BaseModel):
    quitadas: int
    quedan: int
    # Grupos por revisar que nadie ha decidido: conservan todas sus filas.
    pendientes: int
    decididos: int
    # Grupos donde ninguna fila tenía fecha y eligió «la más completa».
    sin_fecha: int


class RespuestaVistaPreviaDuplicados(BaseModel):
    columnas: list[str]
    filas: list[list[str | None]]
    total: int
    umbral: int
    detalles: list[DetalleFilaDuplicada]
    conteos: ConteosDepuracion
    # El próximo grupo por revisar.
    siguiente: int | None
    # Con ``grupo``, la fila que elige la regla: puede no estar en esta página.
    propuesta: int | None
    # La misma, con el número que se ve en Excel.
    fila_propuesta: int | None


class SolicitudSalidaDuplicados(ConDepuracion):
    formato: Literal["xlsx", "csv"] = "xlsx"
    # Las dos primeras no miran la regla ni las decisiones.
    filas: Literal["duplicados", "todas", "depurado", "quitadas"] = "duplicados"

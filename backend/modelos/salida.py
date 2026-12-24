"""Esquemas de la vista previa y de la generación del archivo resultado."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from modelos.comunes import Posicion
from servicios.cruce_fuzzy import MotivoSinCruce
from servicios.revision_cruce import AccionDecision

FiltroEstado = Literal["TODOS", "CRUZADO", "SIN_CRUCE", "DUDOSO", "REVISADO", "INCOMPLETO"]


class DecisionEntrada(BaseModel):
    """Lo que una persona decidió sobre una fila de A."""

    indice_a: Posicion
    accion: AccionDecision
    # La fila de B elegida; sólo con «usar».
    indice_b: Posicion | None = None


class ConDecisiones(BaseModel):
    """Se guardan en el navegador y vienen en cada petición: el resultado no cambia."""

    decisiones: list[DecisionEntrada] = Field(default_factory=list, max_length=5000)


class SeleccionColumnas(BaseModel):
    """Columnas elegidas de cada archivo para el resultado."""

    columnas_a: list[str] = Field(default_factory=list, max_length=500)
    columnas_b: list[str] = Field(default_factory=list, max_length=500)


class SolicitudVistaPrevia(SeleccionColumnas, ConDecisiones):
    """Trozo del resultado que se quiere ver antes de descargar."""

    estado: FiltroEstado = "TODOS"
    limite: int = Field(default=20, ge=1, le=200)
    desplazamiento: Posicion = 0
    # Sólo esta fila de A, sin mirar el filtro: tras decidir se cambia en su sitio, sin
    # volver a pedir la lista.
    fila: Posicion | None = None


class DetalleFilaPrevia(BaseModel):
    """Lo que ayuda a juzgar una fila y no va en el archivo."""

    indice_a: int
    # Lo decidido a mano; en el archivo sí va, en la columna REVISION.
    revision: str | None = None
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
    # Comparando varios datos, el parecido de cada uno con su pareja, el principal
    # primero; nulo dentro de la lista, el que faltó en alguna de las dos filas.
    parecidos: list[int | None] | None = None


class ConteosCruce(BaseModel):
    """Cómo va el resultado con las decisiones. Las dudosas y las incompletas son siempre
    las del programa."""

    cruzadas: int
    sin_cruce: int
    dudosas: int
    dudosas_revisadas: int
    # Cruzadas sin poder comparar todos los datos.
    incompletas: int = 0
    revisadas: int


class RespuestaVistaPrevia(BaseModel):
    columnas: list[str]
    filas: list[list[str | None]]
    total: int
    detalles: list[DetalleFilaPrevia] = Field(default_factory=list)
    umbral: int = 0
    conteos: ConteosCruce | None = None


class SolicitudSalida(SeleccionColumnas, ConDecisiones):
    """Petición de generación del archivo final."""

    formato: Literal["xlsx", "csv"] = "xlsx"
    solo_sin_cruce: bool = False


class RespuestaSalida(BaseModel):
    id_descarga: str
    nombre_archivo: str
    bytes: int
    filas: int
    segundos: float
    # Algo del archivo original que éste no lleva.
    aviso: str | None = None


class SolicitudCandidatos(SeleccionColumnas, ConDecisiones):
    """Con qué filas de B se podría emparejar una de A."""

    indice_a: Posicion
    # Sin ella, las más parecidas; con ella, las que contienen todas sus palabras.
    busqueda: str | None = Field(default=None, min_length=2, max_length=200)
    # Cuántas; sin decirlo, 5 y, buscando, 20. Más, para llegar a todos los homónimos.
    limite: int | None = Field(default=None, ge=1, le=1000)


class CandidatoSalida(BaseModel):
    indice_b: int
    valor: str
    puntuacion: int
    # Como en ``DetalleFilaPrevia``.
    parecidos: list[int | None] | None = None
    # Sus columnas elegidas para el resultado, en el orden pedido.
    celdas: list[str | None]
    # Con columna exacta, su dato y si es el de la fila de A.
    exacto: str | None = None
    situacion_exacta: Literal["igual", "distinto", "sin_dato"] | None = None
    # El valor de otra fila de A que ya la tiene de pareja.
    usada_por: str | None = None
    usada_por_fila: int | None = None


class RespuestaCandidatos(BaseModel):
    valor_a: str
    exacto_a: str | None = None
    celdas_a: list[str | None]
    actual: CandidatoSalida | None = None
    candidatos: list[CandidatoSalida]
    hay_mas: bool
    # Cómo se hizo este cruce: una fila de B con pareja no se puede usar en otra.
    uno_a_uno: bool

"""Esquemas de configuración, progreso y resumen del cruce."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Algoritmo = Literal["ratio", "partial_ratio", "token_sort_ratio", "token_set_ratio", "WRatio"]


class OpcionesNormalizacionEntrada(BaseModel):
    """Pasos de limpieza previos a la comparación."""

    minusculas: bool = True
    quitar_acentos: bool = True
    colapsar_espacios: bool = True
    quitar_puntuacion: bool = True


class SolicitudCruce(BaseModel):
    """Configuración con la que se lanza un cruce."""

    columna_a: str = Field(min_length=1, max_length=300)
    columna_b: str = Field(min_length=1, max_length=300)
    # Opcionales, las dos o ninguna: sólo cruzan las filas con el mismo dato en ellas.
    columna_exacta_a: str | None = Field(default=None, min_length=1, max_length=300)
    columna_exacta_b: str | None = Field(default=None, min_length=1, max_length=300)
    umbral: int = Field(default=85, ge=0, le=100)
    algoritmo: Algoritmo = "token_sort_ratio"
    normalizacion: OpcionesNormalizacionEntrada = Field(
        default_factory=OpcionesNormalizacionEntrada
    )
    permitir_multiples: bool = True


class RespuestaLanzamiento(BaseModel):
    """Confirmación de que el cruce se puso en cola."""

    id_tarea: str
    estado: str
    unicos_a: int
    unicos_b: int
    segundos_estimados: float
    aviso: str | None = None


class RespuestaLanzamientoTarea(BaseModel):
    """Confirmación de que una tarea se puso en cola: un trabajo (comparar, unir,
    limpiar, la copia marcada o con formato) o una de las cinco descargas generadas.

    Se sigue con ``GET …/{id_tarea}/progreso``; terminada, ``GET …/{id_tarea}/resultado``
    da lo suyo. En las descargas generadas la dirección lo llama ``{id_generacion}``
    (``…/salida/{id_generacion}/progreso``, ``…/informe/…``, ``…/descarga/…``) y el
    resultado es la ``RespuestaSalida`` de siempre.
    """

    id_tarea: str
    estado: str


class Progreso(BaseModel):
    """Estado de un cruce en marcha."""

    id_tarea: str
    estado: Literal["pendiente", "ejecutando", "completado", "error"]
    fase: str
    procesadas: int
    totales: int
    porcentaje: float
    segundos_transcurridos: float
    segundos_restantes: float | None = None
    codigo_error: str | None = None
    mensaje_error: str | None = None


class ResumenCruce(BaseModel):
    """Cifras finales del cruce."""

    filas_a: int
    filas_b: int
    cruzadas: int
    sin_cruce: int
    # Cruzadas por menos de 10 puntos sobre el umbral.
    dudosas: int = 0
    porcentaje_cruce: float
    unicos_a: int
    unicos_b: int
    unicos_normalizados_a: int
    unicos_normalizados_b: int
    vacios_a: int
    vacios_b: int
    comparaciones: int
    desplazadas_uno_a_uno: int
    # Con columna exacta: filas sin dato en ella, que por eso no cruzan.
    sin_exacta_a: int = 0
    sin_exacta_b: int = 0
    segundos_preparacion: float
    segundos_comparacion: float
    segundos_resolucion: float
    segundos_total: float


class InfoAlgoritmo(BaseModel):
    """Descripción de un algoritmo, para explicarlo en la interfaz."""

    nombre: str
    descripcion: str

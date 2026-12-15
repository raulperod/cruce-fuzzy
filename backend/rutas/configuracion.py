"""Configuraciones guardadas: emparejar un archivo de configuración con los
archivos de la sesión.

Ruta fina: lee el cuerpo, saca de la sesión los nombres de columnas de cada
archivo y deja todo lo demás a ``servicios/configuraciones.py``.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from collections.abc import Sequence

from fastapi import APIRouter, Request
from pydantic import ValidationError

from config import ajustes
from errores import ConfiguracionInvalida
from modelos.configuracion import ColumnaResuelta, RespuestaResolver, SolicitudResolver
from rutas.dependencias import SesionActual
from servicios.configuraciones import Origen, leer_configuracion, opciones_de, resolver
from servicios.sesiones import Sesion

registro = logging.getLogger("cruce_fuzzy.configuracion")

router = APIRouter(prefix="/sesion/{id_sesion}/configuracion", tags=["configuración"])

_NO_ES_CONFIGURACION = "Este archivo no es una configuración de CruceFuzzy."


def _columnas(sesion: Sesion, ranura: str) -> list[str] | None:
    info = sesion.archivos.get(ranura)
    return list(info.nombres_columnas) if info is not None else None


def _comunes_a_los_devueltos(sesion: Sesion) -> list[str] | None:
    """Las columnas que tienen todos los devueltos, en el orden del primero:
    la misma lista que ofrece el paso «Columnas» de la consolidación."""
    listas = [_columnas(sesion, ranura) for ranura in sesion.consolidacion.aportaciones]
    presentes = [lista for lista in listas if lista is not None]
    if not presentes:
        return None
    resto = [set(lista) for lista in presentes[1:]]
    return [nombre for nombre in presentes[0] if all(nombre in otra for otra in resto)]


@router.post("/resolver", response_model=RespuestaResolver)
async def resolver_configuracion(sesion: SesionActual, peticion: Request) -> RespuestaResolver:
    """Qué columna del archivo nuevo corresponde a cada una guardada."""
    # El límite se aplica sobre lo que llega, no sobre lo que se declara, y se
    # corta en cuanto se pasa: no se guarda en memoria un cuerpo enorme entero.
    cuerpo = bytearray()
    async for trozo in peticion.stream():
        cuerpo += trozo
        if len(cuerpo) > ajustes.max_bytes_configuracion:
            raise ConfiguracionInvalida(
                "El archivo es demasiado grande para ser una configuración."
            )
    try:
        solicitud = SolicitudResolver.model_validate(json.loads(cuerpo))
    except (ValueError, ValidationError) as error:
        raise ConfiguracionInvalida(_NO_ES_CONFIGURACION) from error

    configuracion = leer_configuracion(solicitud.configuracion, solicitud.tarea_abierta)
    columnas_por_origen: dict[Origen, Sequence[str] | None] = {
        "a": _columnas(sesion, "a"),  # también la tarea «reglas»
        "b": _columnas(sesion, "b"),
        "base": _columnas(sesion, "base"),
        "devueltos": _comunes_a_los_devueltos(sesion),
    }
    campos = resolver(configuracion, columnas_por_origen)

    cuenta = Counter(campo.resolucion.estado for campo in campos)
    registro.info(
        "configuración resuelta: tarea=%s, %d encontradas, %d sugeridas, %d ausentes, "
        "%d pendientes",
        configuracion.tarea,
        cuenta["encontrada"],
        cuenta["sugerida"],
        cuenta["ausente"],
        cuenta["pendiente"],
    )
    return RespuestaResolver(
        tarea=configuracion.tarea,
        nombre=configuracion.nombre,
        opciones=opciones_de(configuracion),
        columnas=[
            ColumnaResuelta(
                campo=campo.campo,
                indice=campo.indice,
                guardada=campo.guardada,
                estado=campo.resolucion.estado,
                columna=campo.resolucion.columna,
                parecido=campo.resolucion.parecido,
            )
            for campo in campos
        ],
    )

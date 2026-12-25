"""«Estado del servidor»: el equipo, las copias, los trabajos y las fallas recientes.

Sólo para administradores y sólo con el control de acceso activado, como Actividad. No
cambia nada, y por eso mirarlo no se apunta.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends

from modelos.estado import (
    AvisoServidor,
    CopiasServidor,
    EquipoServidor,
    EstadoServidor,
    FallasServidor,
    TrabajoServidor,
)
from rutas.dependencias import AdministradorActual, exigir_control_activado, no_almacenar
from servicios.acceso import actividad, almacenes
from servicios.actividad import apuntes_perdidos, inicio_del_dia
from servicios.estado_servidor import leer_copias, leer_equipo, revisar
from servicios.sesiones import gestor
from servicios.tareas import registro_tareas

router = APIRouter(
    tags=["estado"], dependencies=[Depends(exigir_control_activado), Depends(no_almacenar)]
)

_DIAS_DE_FALLAS = 7


def _reunir() -> EstadoServidor:
    ahora = time.time()
    equipo, copias, trabajos = leer_equipo(), leer_copias(ahora), registro_tareas.trabajos()
    # Días enteros, contando hoy: así el filtro de Actividad enseña las mismas.
    desde = datetime.now().date() - timedelta(days=_DIAS_DE_FALLAS - 1)
    usuarios, _ = almacenes()
    nombres = usuarios.nombres()
    return EstadoServidor(
        avisos=[
            AvisoServidor(**asdict(aviso))
            for aviso in revisar(equipo, copias, trabajos, apuntes_perdidos(), ahora)
        ],
        equipo=EquipoServidor(**asdict(equipo)),
        copias=CopiasServidor(
            ultima=None if copias.ultima is None else datetime.fromtimestamp(copias.ultima, UTC),
            cuantas=copias.cuantas,
            ocupan=copias.ocupan,
        ),
        trabajos=[
            TrabajoServidor(
                trabajo=trabajo.trabajo,
                # Con una cuenta borrada, vacío: el dueño nunca sale tal cual.
                nombre=nombres.get(trabajo.dueno, ""),
                en_cola=trabajo.en_cola,
                segundos=round(max(ahora - trabajo.desde, 0), 1),
                porcentaje=trabajo.porcentaje,
            )
            for trabajo in trabajos
        ],
        sesiones=gestor.activas,
        fallas=[
            FallasServidor(trabajo=trabajo, motivo=motivo, cuantas=cuantas, ultima=ultima)
            for trabajo, motivo, cuantas, ultima in actividad().fallas_desde(inicio_del_dia(desde))
        ],
        desde=desde,
    )


@router.get("/estado", response_model=EstadoServidor)
async def estado(_: AdministradorActual) -> EstadoServidor:
    return await asyncio.to_thread(_reunir)

"""Consulta del registro de actividad: listado, descarga en CSV e integridad.

Sólo para administradores y sólo con el control de acceso activado (apagado no hay
registro y las rutas responden 404), como ``/api/usuarios``. El enrutador se incluye
con la dependencia global ``verificar_acceso``. Ninguna ruta borra ni cambia apuntes.

Consultar el registro en pantalla y comprobar su integridad no se apunta. Descargarlo
sí (``ACTIVIDAD_EXPORTADA``, con los filtros usados y cuántas filas salen), porque saca
nombres de archivo y de personas del servidor, y de forma obligatoria: si no se puede
apuntar, 503 y no se entrega (spec §4.1).

Todo lo que toca la base va en ``asyncio.to_thread``: verificar un registro grande
tarda segundos y no debe parar el bucle de eventos.

Las fechas de los filtros son días **en la hora del servidor**, y el CSV da la hora del
servidor con su desplazamiento. El listado dice cuál es esa zona (``zona``), para que la
interfaz lo diga junto a los filtros: un navegador en otra zona, o un servidor que se
quedó en UTC, cortarían los días a otra hora.
"""

from __future__ import annotations

import asyncio
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from config import ajustes
from errores import ExportacionDemasiadoGrande
from modelos.actividad import (
    ApunteActividad,
    ConsultaActividad,
    FiltrosActividad,
    IntegridadActividad,
    PaginaActividad,
    ZonaServidor,
)
from rutas.dependencias import (
    AdministradorActual,
    ApuntadorActual,
    exigir_control_activado,
    no_almacenar,
)
from servicios.acceso import actividad, almacenes
from servicios.actividad import (
    FilaActividad,
    FiltroActividad,
    filtro_por_dias,
    zona_del_servidor,
)
from servicios.actividad_csv import csv_actividad

router = APIRouter(
    tags=["actividad"],
    dependencies=[Depends(exigir_control_activado), Depends(no_almacenar)],
)


def _filtro(filtros: FiltrosActividad) -> FiltroActividad:
    return filtro_por_dias(
        usuario=filtros.usuario,
        tipo=filtros.tipo,
        trabajo=filtros.trabajo,
        desde=filtros.desde,
        hasta=filtros.hasta,
    )


def _apunte(fila: FilaActividad, nombres: dict[str, str]) -> ApunteActividad:
    return ApunteActividad(
        id=fila.id,
        fecha=fila.fecha,
        usuario=fila.usuario,
        nombre=nombres.get(fila.usuario, ""),
        ip=fila.ip,
        tipo=fila.tipo,
        trabajo=fila.trabajo,
        sesion=fila.sesion,
        detalle=fila.detalle,
        resultado=fila.resultado,
    )


def _nombres() -> dict[str, str]:
    usuarios, _entradas = almacenes()
    return usuarios.nombres()


@router.get("/actividad", response_model=PaginaActividad)
async def consultar(
    consulta: Annotated[ConsultaActividad, Query()], _: AdministradorActual
) -> PaginaActividad:
    """Apuntes del más nuevo al más viejo; ``siguiente`` es el ``antes_de`` de la próxima página."""
    filtro = _filtro(consulta)

    def leer() -> tuple[list[FilaActividad], dict[str, str]]:
        # Uno de más para saber si hay otra página sin contarlas.
        filas = actividad().consultar(filtro, consulta.limite + 1, consulta.antes_de)
        return filas, _nombres()

    filas, nombres = await asyncio.to_thread(leer)
    pagina = filas[: consulta.limite]
    hay_mas = len(filas) > consulta.limite
    nombre_zona, desplazamiento = zona_del_servidor()
    return PaginaActividad(
        apuntes=[_apunte(fila, nombres) for fila in pagina],
        siguiente=pagina[-1].id if hay_mas else None,
        zona=ZonaServidor(nombre=nombre_zona, desplazamiento=desplazamiento),
    )


@router.get("/actividad.csv")
async def descargar_csv(
    filtros: Annotated[FiltrosActividad, Query()],
    _: AdministradorActual,
    apuntador: ApuntadorActual,
) -> Response:
    """Los apuntes de los filtros en CSV (UTF-8 con BOM), hasta ``max_filas_csv_actividad``."""
    filtro = _filtro(filtros)
    tope = ajustes.max_filas_csv_actividad

    def generar() -> bytes:
        # Si no caben, ni se leen: se cuentan sólo hasta el tope.
        filas = actividad().consultar_con_tope(filtro, tope)
        if filas is None:
            cifra = f"{tope:,}".replace(",", " ")
            raise ExportacionDemasiadoGrande(
                f"Hay más de {cifra} apuntes con esos filtros y no caben en una descarga. "
                "Por favor, afine los filtros (por persona, tipo o fechas) y vuelva a "
                "descargar."
            )
        detalle: dict[str, object] = {
            clave: valor.isoformat() if isinstance(valor, date) else valor
            for clave, valor in filtros.model_dump(exclude_none=True).items()
        }
        detalle["filas"] = len(filas)
        # Antes de entregarlo: si no se puede apuntar, sube el 503 y no sale nada.
        apuntador.apuntar("ACTIVIDAD_EXPORTADA", detalle=detalle)
        return csv_actividad(filas, _nombres())

    contenido = await asyncio.to_thread(generar)
    return Response(
        content=contenido,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="actividad.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/actividad/integridad", response_model=IntegridadActividad)
async def integridad(_: AdministradorActual) -> IntegridadActividad:
    """Si la cadena de apuntes sigue intacta (aprovecha el tramo ya comprobado)."""
    resultado = await asyncio.to_thread(
        lambda: actividad().verificar(aprovechar_lo_comprobado=True)
    )
    return IntegridadActividad(
        integra=resultado.integra,
        comprobados=resultado.comprobados,
        desde=resultado.desde,
        problema=resultado.problema,
        aviso=resultado.aviso,
        apunte=resultado.apunte,
    )

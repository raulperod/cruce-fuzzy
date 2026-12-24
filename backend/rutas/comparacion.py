"""«Comparar dos versiones»: columnas, comparación, resultado y descargas.

La versión original se sube a la ranura ``a`` y la nueva a la ``b`` con el
endpoint de siempre, en la sesión propia de la tarea. Nada de aquí escribe
sobre los archivos subidos: el informe y la copia marcada son archivos nuevos.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import polars as pl
from fastapi import APIRouter, status

from config import ajustes
from errores import (
    ColumnaInexistente,
    ConfiguracionInvalida,
    ErrorAplicacion,
    RecursoNoEncontrado,
    ResultadoCaducado,
    TareaNoTerminada,
)
from modelos.comparacion import (
    CambiosColumna,
    IncidenciaComparacion,
    ParColumnas,
    RespuestaColumnasComparacion,
    ResumenComparacion,
    SolicitudComparacion,
    SolicitudVistaPreviaComparacion,
)
from modelos.cruce import Progreso, RespuestaLanzamientoTarea
from modelos.salida import RespuestaSalida, RespuestaVistaPrevia
from rutas.dependencias import ApuntadorActual, SesionActual, lanzar_trabajo
from rutas.generacion import lanzar_generacion, progreso_generacion, resultado_generacion
from servicios.comparacion import (
    ConfiguracionComparacion,
    ResultadoComparacion,
    columnas_de,
    comparar_versiones,
    hojas_del_informe,
    proponer_clave,
    tabla_cambios,
    tabla_filas,
)
from servicios.consolidacion import OpcionesClave
from servicios.escritura_base import escribir_version_marcada
from servicios.generacion_salida import escribir_libro_xlsx
from servicios.imagenes import aviso_de_dibujos
from servicios.peso import (
    LIGERO,
    celdas_de_la_copia,
    comprobar_tope_copia,
    es_exclusiva,
    peso_openpyxl,
    peso_xlsx,
)
from servicios.sesiones import ArchivoSesion, Descarga, Sesion
from servicios.tareas import ESTADO_COMPLETADO, ESTADO_ERROR, Tarea, registro_tareas

registro = logging.getLogger("cruce_fuzzy.comparacion")
router = APIRouter(prefix="/sesion/{id_sesion}/comparacion", tags=["comparacion"])

ORIGINAL = "a"
NUEVA = "b"


@dataclass(frozen=True)
class _Marcado:
    ruta: Path
    nombre: str
    bytes: int
    aviso: str | None


def _versiones(sesion: Sesion) -> tuple[ArchivoSesion, ArchivoSesion]:
    """Las dos versiones; si falta alguna, el error de siempre («Todavía no se
    ha cargado…»)."""
    return sesion.archivo(ORIGINAL), sesion.archivo(NUEVA)


def _leer(sesion: Sesion, ranura: str) -> pl.DataFrame:
    return pl.read_parquet(sesion.ruta_parquet(ranura))


def _base(info: ArchivoSesion) -> str:
    return Path(info.nombre_mostrado).stem[:60] or "version"


def _progreso(tarea: Tarea) -> Progreso:
    return Progreso(
        id_tarea=tarea.identificador,
        estado=tarea.estado,  # type: ignore[arg-type]
        fase=tarea.fase,
        procesadas=tarea.procesadas,
        totales=tarea.totales,
        porcentaje=tarea.porcentaje,
        segundos_transcurridos=round(tarea.segundos_transcurridos, 1),
        segundos_restantes=tarea.segundos_restantes,
        codigo_error=tarea.codigo_error,
        mensaje_error=tarea.mensaje_error,
    )


def _terminada(sesion: Sesion, id_tarea: str, que: str) -> Tarea:
    tarea = registro_tareas.obtener(sesion.tareas, id_tarea)
    if tarea.estado == ESTADO_ERROR:
        raise ErrorAplicacion(tarea.mensaje_error or f"{que} terminó con un error.")
    if tarea.estado != ESTADO_COMPLETADO:
        raise TareaNoTerminada(f"{que} todavía se está ejecutando.")
    return tarea


def _huella(sesion: Sesion) -> tuple[object, ...]:
    """Qué versiones hay ahora en la sesión. El Parquet se reescribe con cada
    subida o cambio de hoja, así que su fecha y su tamaño delatan un cambio."""
    huella: list[object] = []
    for ranura in (ORIGINAL, NUEVA):
        datos = sesion.ruta_parquet(ranura).stat()
        huella += [ranura, datos.st_mtime_ns, datos.st_size]
    return tuple(huella)


def _resultado(sesion: Sesion, id_tarea: str) -> ResultadoComparacion:
    resultado = _terminada(sesion, id_tarea, "La comparación").resultado
    # Las comparaciones y las copias marcadas comparten el almacén de tareas:
    # un id de la otra clase no puede acabar en un error interno.
    if not isinstance(resultado, ResultadoComparacion):
        raise RecursoNoEncontrado("La comparación solicitada no existe en esta sesión.")
    if resultado.huella and resultado.huella != _huella(sesion):
        raise ResultadoCaducado(
            "Las versiones cambiaron desde esta comparación: vuelva a comparar."
        )
    return resultado


@router.get("/columnas", response_model=RespuestaColumnasComparacion)
def columnas(sesion: SesionActual) -> RespuestaColumnasComparacion:
    """Qué columnas tienen en común las dos versiones y qué clave se propone."""
    original, nueva = _versiones(sesion)
    pares = columnas_de(original.nombres_columnas, nueva.nombres_columnas)
    clave_original, clave_nueva = proponer_clave(
        pares, original.columnas, nueva.columnas, original.filas, nueva.filas
    )
    return RespuestaColumnasComparacion(
        comunes=[ParColumnas(original=o, nueva=n) for o, n in pares.comunes],
        solo_original=pares.solo_original,
        solo_nueva=pares.solo_nueva,
        chocan=pares.chocan,
        clave_original=clave_original,
        clave_nueva=clave_nueva,
    )


@router.post("", response_model=RespuestaLanzamientoTarea, status_code=status.HTTP_202_ACCEPTED)
def lanzar(
    sesion: SesionActual, apuntador: ApuntadorActual, solicitud: SolicitudComparacion
) -> RespuestaLanzamientoTarea:
    """Pone en cola la comparación y devuelve el identificador para seguirla."""
    original, nueva = _versiones(sesion)
    if solicitud.columna_clave_original not in original.nombres_columnas:
        raise ColumnaInexistente(
            f"La columna '{solicitud.columna_clave_original}' no está en la versión original."
        )
    if solicitud.columna_clave_nueva not in nueva.nombres_columnas:
        raise ColumnaInexistente(
            f"La columna '{solicitud.columna_clave_nueva}' no está en la versión nueva."
        )
    faltan = [c for c in solicitud.columnas_excluidas if c not in original.nombres_columnas]
    if faltan:
        raise ColumnaInexistente(
            "Estas columnas excluidas no están en la versión original: " + ", ".join(faltan[:5])
        )

    config = ConfiguracionComparacion(
        columna_clave_original=solicitud.columna_clave_original,
        columna_clave_nueva=solicitud.columna_clave_nueva,
        opciones_clave=OpcionesClave(**solicitud.opciones_clave.model_dump()),
        columnas_excluidas=frozenset(solicitud.columnas_excluidas),
    )

    huella = _huella(sesion)

    def trabajo(informar: Callable[[str, int, int], None]) -> ResultadoComparacion:
        informar("leyendo", 0, 1)
        resultado = comparar_versiones(
            _leer(sesion, ORIGINAL), _leer(sesion, NUEVA), config, progreso=informar
        )
        resultado.huella = huella
        resultado.cabeceras = (original.fila_cabecera, nueva.fila_cabecera)
        return resultado

    def cifras(resultado: ResultadoComparacion) -> dict[str, object]:
        estadisticas = resultado.estadisticas
        # Cuántas columnas cambiaron, nunca cuáles.
        return {
            "filas": estadisticas.emparejadas,
            "anadidas": estadisticas.anadidas,
            "quitadas": estadisticas.quitadas,
            "celdas": estadisticas.celdas_cambiadas,
            "columnas_cambiadas_cuenta": len(estadisticas.cambios_por_columna),
        }

    tarea = lanzar_trabajo(
        apuntador,
        sesion,
        trabajo,
        "comparación",
        trabajo="comparar",
        detalle={"archivos": [original.nombre_mostrado, nueva.nombre_mostrado]},
        cifras=cifras,
        # Medido: 300 000 filas, 0,33 s (rendimiento.md, cifras de referencia).
        peso=LIGERO,
    )
    registro.info(
        "comparación encolada: %d y %d filas, %d columnas excluidas",
        original.filas,
        nueva.filas,
        len(solicitud.columnas_excluidas),
    )
    return RespuestaLanzamientoTarea(id_tarea=tarea.identificador, estado=tarea.estado)


@router.delete("/{id_tarea}", status_code=status.HTTP_204_NO_CONTENT)
def cancelar(sesion: SesionActual, id_tarea: str) -> None:
    registro_tareas.cancelar(sesion.tareas, id_tarea)
    registro.info("cancelación de comparación solicitada")


@router.get("/{id_tarea}/progreso", response_model=Progreso)
def progreso(sesion: SesionActual, id_tarea: str) -> Progreso:
    """Estado de la comparación. La interfaz lo consulta cada medio segundo."""
    return _progreso(registro_tareas.obtener(sesion.tareas, id_tarea))


@router.get("/{id_tarea}/resumen", response_model=ResumenComparacion)
def resumen(sesion: SesionActual, id_tarea: str) -> ResumenComparacion:
    resultado = _resultado(sesion, id_tarea)
    datos = resultado.estadisticas.como_dict()
    datos["cambios_por_columna"] = [
        CambiosColumna(columna=columna, cantidad=cantidad)
        for columna, cantidad in resultado.estadisticas.cambios_por_columna
    ]
    return ResumenComparacion(
        **datos,
        solo_original=resultado.columnas.solo_original,
        solo_nueva=resultado.columnas.solo_nueva,
        chocan=resultado.columnas.chocan,
        incidencias=[
            IncidenciaComparacion(
                tipo=i.tipo, origen=i.origen, cantidad=i.cantidad, detalle=i.detalle
            )
            for i in resultado.incidencias
        ],
        admite_marcado=sesion.archivo(NUEVA).extension == ".xlsx",
        columnas_comparadas=len(resultado.comparadas),
    )


@router.post("/{id_tarea}/vista_previa", response_model=RespuestaVistaPrevia)
async def vista_previa(
    sesion: SesionActual, id_tarea: str, solicitud: SolicitudVistaPreviaComparacion
) -> RespuestaVistaPrevia:
    """Un trozo de los cambios, de las filas añadidas o de las quitadas."""
    resultado = _resultado(sesion, id_tarea)

    def construir() -> RespuestaVistaPrevia:
        if solicitud.vista == "cambios":
            completa = tabla_cambios(resultado, solicitud.columna)
            trozo = completa.slice(solicitud.desplazamiento, solicitud.limite)
            total = completa.height
        else:
            anadidas = solicitud.vista == "anadidas"
            filas = resultado.filas_anadidas if anadidas else resultado.filas_quitadas
            total = len(filas)
            pedidas = filas[solicitud.desplazamiento : solicitud.desplazamiento + solicitud.limite]
            trozo = tabla_filas(
                _leer(sesion, NUEVA if anadidas else ORIGINAL),
                pedidas,
                "FILA_NUEVA" if anadidas else "FILA_ORIGINAL",
                fila_cabecera=resultado.cabeceras[anadidas],
            )
        return RespuestaVistaPrevia(
            columnas=list(trozo.columns),
            filas=[
                [None if valor is None else str(valor) for valor in fila]
                for fila in trozo.iter_rows()
            ],
            total=total,
        )

    return await asyncio.to_thread(construir)


def _celdas_informe(
    resultado: ResultadoComparacion, columnas_original: int, columnas_nueva: int
) -> int:
    """Las celdas de las hojas del informe (``hojas_del_informe``), sin leer las versiones.

    Los cambios con sus 7 columnas, las añadidas y las quitadas con todas las de su
    versión más el número de fila, y las incidencias con 4. El resumen se deja fuera a
    propósito: son unas decenas de filas × 2, que no deciden la cola.
    """
    incidencias = sum(len(incidencia.detalles) for incidencia in resultado.incidencias)
    return (
        resultado.cambios.height * 7
        + len(resultado.filas_anadidas) * (columnas_nueva + 1)
        + len(resultado.filas_quitadas) * (columnas_original + 1)
        + incidencias * 4
    )


@router.post(
    "/{id_tarea}/informe",
    response_model=RespuestaLanzamientoTarea,
    status_code=status.HTTP_202_ACCEPTED,
)
def informe(
    sesion: SesionActual, apuntador: ApuntadorActual, id_tarea: str
) -> RespuestaLanzamientoTarea:
    """Pone en cola el informe de diferencias (véase ``rutas/generacion.py``)."""
    resultado = _resultado(sesion, id_tarea)
    original, nueva = _versiones(sesion)
    celdas = _celdas_informe(resultado, len(original.columnas), len(nueva.columnas))

    def generar(destino: Path) -> int:
        hojas = hojas_del_informe(
            resultado,
            _leer(sesion, ORIGINAL),
            _leer(sesion, NUEVA),
            (original.nombre_mostrado, nueva.nombre_mostrado),
        )
        escribir_libro_xlsx(hojas, destino, max_filas=ajustes.max_filas_excel)
        return resultado.cambios.height

    return lanzar_generacion(
        apuntador,
        sesion,
        generar,
        nombre=f"{_base(nueva)}_comparacion.xlsx",
        extension=".xlsx",
        trabajo="comparar",
        detalle={
            "archivos": [original.nombre_mostrado, nueva.nombre_mostrado],
            "formato": "xlsx",
        },
        huella=lambda: _huella(sesion),
        mensaje_caducado=(
            "Las versiones cambiaron mientras se preparaba el informe: vuelva a comparar."
        ),
        peso=peso_xlsx(celdas),
        cifra=celdas,
    )


@router.get("/{id_tarea}/informe/{id_generacion}/progreso", response_model=Progreso)
def progreso_informe(sesion: SesionActual, id_generacion: str) -> Progreso:
    return progreso_generacion(sesion, id_generacion, "comparar")


@router.get("/{id_tarea}/informe/{id_generacion}/resultado", response_model=RespuestaSalida)
def resultado_informe(sesion: SesionActual, id_generacion: str) -> RespuestaSalida:
    """El informe ya generado, listo para descargar por /descargas/{id_generacion}."""
    return resultado_generacion(sesion, id_generacion, "comparar")


@router.post(
    "/{id_tarea}/marcado",
    response_model=RespuestaLanzamientoTarea,
    status_code=status.HTTP_202_ACCEPTED,
)
def marcado(
    sesion: SesionActual, apuntador: ApuntadorActual, id_tarea: str
) -> RespuestaLanzamientoTarea:
    """Pone en cola la copia marcada de la versión nueva.

    En segundo plano porque openpyxl tarda con libros grandes: medido, 100 000
    filas por 10 columnas, unos 17 s (casi todo abrir y guardar el libro).
    """
    resultado = _resultado(sesion, id_tarea)
    nueva = sesion.archivo(NUEVA)
    if nueva.extension != ".xlsx":
        raise ConfiguracionInvalida(
            "La versión nueva no es un libro de Excel (.xlsx): sólo se puede generar el informe."
        )
    nombre = f"{_base(nueva)}_marcado.xlsx"
    # openpyxl abre el libro entero: cuentan también las otras hojas.
    celdas_copia = celdas_de_la_copia(nueva, sesion.ruta_origen(NUEVA, nueva.extension))
    celdas_libro = celdas_copia.cifra
    # Antes de apuntar y de encolar: el rechazo no deja apunte ni tarea.
    comprobar_tope_copia(
        celdas_copia,
        "La versión nueva",
        "generar la copia marcada",
        "Descargue el informe de cambios, que recoge los mismos cambios sin copiar el libro.",
    )

    def trabajo(informar: Callable[[str, int, int], None]) -> _Marcado:
        destino = sesion.ruta_descarga(secrets.token_urlsafe(12), ".xlsx")
        escribir_version_marcada(
            sesion.ruta_origen(NUEVA, nueva.extension),
            nueva.hoja_activa or "",
            nueva.nombres_columnas,
            resultado.cambios,
            resultado.filas_anadidas,
            len(resultado.filas_quitadas),
            destino,
            ajustes.max_comentarios_marcado,
            progreso=informar,
            fila_cabecera=nueva.fila_cabecera,
        )
        return _Marcado(
            ruta=destino,
            nombre=nombre,
            bytes=destino.stat().st_size,
            aviso=aviso_de_dibujos(sesion.ruta_origen(NUEVA, nueva.extension)),
        )

    # «formato» distingue la copia marcada de la comparación en el registro.
    tarea = lanzar_trabajo(
        apuntador,
        sesion,
        trabajo,
        "marcado",
        trabajo="comparar",
        detalle={
            "archivos": [nueva.nombre_mostrado],
            "formato": "marcado",
            "celdas": resultado.cambios.height,
        },
        peso=peso_openpyxl(celdas_libro),
        cifra=celdas_libro,
        exclusiva=es_exclusiva(celdas_libro),
    )
    registro.info("copia marcada encolada: %d celdas", resultado.cambios.height)
    return RespuestaLanzamientoTarea(id_tarea=tarea.identificador, estado=tarea.estado)


@router.get("/marcado/{id_tarea}/progreso", response_model=Progreso)
def progreso_marcado(sesion: SesionActual, id_tarea: str) -> Progreso:
    return _progreso(registro_tareas.obtener(sesion.tareas, id_tarea))


@router.get("/marcado/{id_tarea}/resultado", response_model=RespuestaSalida)
def resultado_marcado(sesion: SesionActual, id_tarea: str) -> RespuestaSalida:
    """La copia marcada ya generada, lista para descargar por /descargas/{id_tarea}."""
    generado = _terminada(sesion, id_tarea, "La copia marcada").resultado
    if not isinstance(generado, _Marcado):
        raise RecursoNoEncontrado("La copia marcada solicitada no existe en esta sesión.")
    if not generado.ruta.exists():
        raise RecursoNoEncontrado(
            "La copia marcada ya se descargó y se borró del servidor. Vuelva a generarla."
        )
    sesion.descargas[id_tarea] = Descarga(
        ruta=generado.ruta, nombre=generado.nombre, bytes=generado.bytes, trabajo="comparar"
    )
    return RespuestaSalida(
        id_descarga=id_tarea,
        nombre_archivo=generado.nombre,
        bytes=generado.bytes,
        filas=0,
        segundos=0,
        aviso=generado.aviso,
    )

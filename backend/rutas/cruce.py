"""Lanzamiento del cruce y consulta de su progreso y resumen."""

from __future__ import annotations

import asyncio
import logging

import polars as pl
from fastapi import APIRouter, status

from config import ajustes
from errores import (
    ColumnaInexistente,
    ConfiguracionInvalida,
    ErrorAplicacion,
    RecursoNoEncontrado,
    TareaNoTerminada,
)
from modelos.cruce import Progreso, RespuestaLanzamiento, ResumenCruce, SolicitudCruce
from rutas.dependencias import ApuntadorActual, SesionActual, lanzar_trabajo
from rutas.generacion import huella_parquets
from servicios.cruce_fuzzy import (
    COMPARACIONES_POR_SEGUNDO,
    EXACTA_EN_LOS_DOS,
    ConfiguracionCruce,
    ResultadoCruce,
    ejecutar_cruce,
    estimar_segundos,
    prever_comparaciones,
)
from servicios.generacion_salida import FILTRO_DUDOSO, filtrar_tabla
from servicios.normalizacion import OpcionesNormalizacion
from servicios.peso import peso_por_comparaciones
from servicios.sesiones import Sesion
from servicios.tareas import (
    ESTADO_COMPLETADO,
    ESTADO_ERROR,
    Tarea,
    hilos_para_un_bloque,
    registro_tareas,
)

registro = logging.getLogger("cruce_fuzzy.cruce")
router = APIRouter(prefix="/sesion/{id_sesion}/cruce", tags=["cruce"])


def _columna_valida(sesion: Sesion, ranura: str, columna: str) -> None:
    if columna not in sesion.archivo(ranura).nombres_columnas:
        raise ColumnaInexistente(
            f"La columna '{columna}' no existe en el Archivo {ranura.upper()}."
        )


def _leer_columna(sesion: Sesion, ranura: str, columna: str) -> pl.Series:
    return pl.read_parquet(sesion.ruta_parquet(ranura), columns=[columna]).to_series()


def _exactas_validas(sesion: Sesion, solicitud: SolicitudCruce) -> tuple[str, str] | None:
    """Las dos columnas exactas, comprobadas, o ``None`` si no se pidieron."""
    exacta_a, exacta_b = solicitud.columna_exacta_a, solicitud.columna_exacta_b
    if exacta_a is None and exacta_b is None:
        return None
    if exacta_a is None or exacta_b is None:
        raise ConfiguracionInvalida(EXACTA_EN_LOS_DOS)
    for ranura, exacta, comparada in (
        ("a", exacta_a, solicitud.columna_a),
        ("b", exacta_b, solicitud.columna_b),
    ):
        _columna_valida(sesion, ranura, exacta)
        if exacta == comparada:
            raise ConfiguracionInvalida(
                "La columna que debe coincidir exacta tiene que ser distinta de la que se "
                f"compara en el Archivo {ranura.upper()}."
            )
    return exacta_a, exacta_b


def resultado_completado(sesion: Sesion, id_tarea: str) -> ResultadoCruce:
    """Devuelve el resultado de un cruce terminado, o explica por qué no lo está."""
    tarea = registro_tareas.obtener(sesion.tareas, id_tarea)
    if tarea.estado == ESTADO_ERROR:
        raise ErrorAplicacion(tarea.mensaje_error or "El cruce terminó con un error.")
    if tarea.estado != ESTADO_COMPLETADO:
        raise TareaNoTerminada("El cruce todavía se está ejecutando.")
    # Los cruces y las generaciones de su salida comparten el almacén de tareas:
    # un id de la otra clase no puede acabar en un error interno.
    if not isinstance(tarea.resultado, ResultadoCruce):
        raise RecursoNoEncontrado("El cruce solicitado no existe en esta sesión.")
    return tarea.resultado


@router.post("", response_model=RespuestaLanzamiento, status_code=status.HTTP_202_ACCEPTED)
async def lanzar_cruce(
    sesion: SesionActual, apuntador: ApuntadorActual, solicitud: SolicitudCruce
) -> RespuestaLanzamiento:
    """Pone el cruce en cola y devuelve el identificador para seguir su progreso."""
    _columna_valida(sesion, "a", solicitud.columna_a)
    _columna_valida(sesion, "b", solicitud.columna_b)
    exactas = _exactas_validas(sesion, solicitud)

    # Antes de leer: si un archivo cambia mientras tanto, la huella ya no será la suya.
    huella = await asyncio.to_thread(huella_parquets, sesion, ("a", "b"))
    serie_a = await asyncio.to_thread(_leer_columna, sesion, "a", solicitud.columna_a)
    serie_b = await asyncio.to_thread(_leer_columna, sesion, "b", solicitud.columna_b)

    # Estimación previa sobre los únicos en crudo: la normalización sólo puede
    # reducirlos, así que el tiempo real nunca será mayor que el estimado.
    unicos_a, unicos_b = serie_a.n_unique(), serie_b.n_unique()
    exacta_a: pl.Series | None = None
    exacta_b: pl.Series | None = None
    aviso = None
    if exactas is not None:
        # Con columna exacta, lo que se compara son los nombres de cada dato en común:
        # la matriz entera anunciaría minutos para un cruce de un segundo.
        exacta_a = await asyncio.to_thread(_leer_columna, sesion, "a", exactas[0])
        exacta_b = await asyncio.to_thread(_leer_columna, sesion, "b", exactas[1])
        comparaciones, en_comun = await asyncio.to_thread(
            prever_comparaciones, serie_a, serie_b, exacta_a, exacta_b
        )
        if en_comun == 0:
            raise ConfiguracionInvalida(
                f"Las columnas «{exactas[0]}» y «{exactas[1]}» no tienen ningún valor en "
                "común, así que no habría ningún cruce. Revise que sean las que quería o "
                "quítelas."
            )
        estimado = comparaciones / COMPARACIONES_POR_SEGUNDO
        if comparaciones > ajustes.umbral_aviso_lentitud**2:
            aviso = (
                f"El cruce hará {comparaciones:,} comparaciones y puede tardar alrededor de "
                f"{estimado / 60:.0f} minutos.".replace(",", " ")
            )
    else:
        comparaciones = unicos_a * unicos_b
        estimado = estimar_segundos(unicos_a, unicos_b)
        if min(unicos_a, unicos_b) > ajustes.umbral_aviso_lentitud:
            aviso = (
                f"El cruce compara {unicos_a:,} valores distintos contra {unicos_b:,} y puede "
                f"tardar alrededor de {estimado / 60:.0f} minutos.".replace(",", " ")
            )

    config = ConfiguracionCruce(
        umbral=solicitud.umbral,
        algoritmo=solicitud.algoritmo,
        normalizacion=OpcionesNormalizacion(**solicitud.normalizacion.model_dump()),
        permitir_multiples=solicitud.permitir_multiples,
        tamano_bloque=ajustes.tamano_bloque,
    )
    config.validar()

    def trabajo(informar: object) -> ResultadoCruce:
        resultado = ejecutar_cruce(
            serie_a,
            serie_b,
            config,
            progreso=informar,  # type: ignore[arg-type]
            exacta_a=exacta_a,
            exacta_b=exacta_b,
            hilos_por_bloque=hilos_para_un_bloque,
        )
        resultado.huella = huella
        resultado.columna_a = solicitud.columna_a
        resultado.columna_b = solicitud.columna_b
        resultado.columna_exacta_a = solicitud.columna_exacta_a
        resultado.columna_exacta_b = solicitud.columna_exacta_b
        return resultado

    def cifras(resultado: ResultadoCruce) -> dict[str, object]:
        estadisticas = resultado.estadisticas
        return {
            "filas": estadisticas.filas_a,
            "coincidencias": estadisticas.cruzadas,
            "sin_coincidencia": estadisticas.sin_cruce,
        }

    # La cola: por las comparaciones previstas arriba, sobre los únicos en crudo (cota
    # superior, como la estimación del tiempo).
    # Sin nombres de columna: los archivos por su nombre, el algoritmo y el umbral.
    tarea = await asyncio.to_thread(
        lanzar_trabajo,
        apuntador,
        sesion,
        trabajo,
        "cruce",
        trabajo="cruzar",
        detalle={
            "archivos": [sesion.archivo("a").nombre_mostrado, sesion.archivo("b").nombre_mostrado],
            "algoritmo": solicitud.algoritmo,
            "umbral": solicitud.umbral,
        },
        cifras=cifras,
        peso=peso_por_comparaciones(comparaciones),
        cifra=comparaciones,
    )
    registro.info(
        "cruce encolado: %d x %d filas, %d x %d únicos, estimado %.1f s",
        len(serie_a),
        len(serie_b),
        unicos_a,
        unicos_b,
        estimado,
    )
    return RespuestaLanzamiento(
        id_tarea=tarea.identificador,
        estado=tarea.estado,
        unicos_a=unicos_a,
        unicos_b=unicos_b,
        segundos_estimados=round(estimado, 1),
        aviso=aviso,
    )


@router.delete("/{id_tarea}", status_code=status.HTTP_204_NO_CONTENT)
def cancelar_cruce(sesion: SesionActual, id_tarea: str) -> None:
    """Pide parar un cruce en marcha. Se detiene al terminar el bloque en curso."""
    registro_tareas.cancelar(sesion.tareas, id_tarea)
    registro.info("cancelación de cruce solicitada")


@router.get("/{id_tarea}/progreso", response_model=Progreso)
def progreso(sesion: SesionActual, id_tarea: str) -> Progreso:
    """Estado del cruce. La interfaz lo consulta cada medio segundo."""
    tarea: Tarea = registro_tareas.obtener(sesion.tareas, id_tarea)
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


@router.get("/{id_tarea}/resumen", response_model=ResumenCruce)
def resumen(sesion: SesionActual, id_tarea: str) -> ResumenCruce:
    """Cifras finales del cruce, incluido el tiempo total de ejecución."""
    resultado = resultado_completado(sesion, id_tarea)
    # Cuántas pasaron el umbral por poco: es el primer número que hay que mirar
    # para saber si el umbral fue el adecuado.
    dudosas = filtrar_tabla(
        resultado.tabla, estado=FILTRO_DUDOSO, umbral=resultado.config.umbral
    ).height
    return ResumenCruce(**resultado.estadisticas.como_dict(), dudosas=dudosas)

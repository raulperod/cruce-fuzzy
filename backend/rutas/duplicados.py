"""«Encontrar duplicados»: lanzar la búsqueda, seguirla, verla y descargarla.

El archivo se sube a la ranura ``a`` con el endpoint de siempre: la tarea
tiene su propia sesión, así que no choca con el cruce.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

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
from modelos.cruce import Progreso, RespuestaLanzamientoTarea
from modelos.duplicados import (
    RespuestaLanzamientoDuplicados,
    ResumenDuplicados,
    SolicitudDuplicados,
    SolicitudSalidaDuplicados,
    SolicitudVistaPreviaDuplicados,
)
from modelos.salida import RespuestaSalida, RespuestaVistaPrevia
from rutas.dependencias import ApuntadorActual, SesionActual, lanzar_trabajo
from rutas.generacion import (
    huella_parquets,
    lanzar_generacion,
    progreso_generacion,
    resultado_generacion,
)
from servicios.cruce_fuzzy import COMPARACIONES_POR_SEGUNDO
from servicios.duplicados import (
    ConfiguracionDuplicados,
    ResultadoDuplicados,
    buscar_duplicados,
    construir_salida,
    estimar_comparaciones,
    filas_ordenadas,
)
from servicios.generacion_salida import escribir
from servicios.normalizacion import OpcionesNormalizacion
from servicios.peso import peso_descarga, peso_por_comparaciones
from servicios.sesiones import Sesion
from servicios.tareas import (
    ESTADO_COMPLETADO,
    ESTADO_ERROR,
    Tarea,
    hilos_para_un_bloque,
    registro_tareas,
)

registro = logging.getLogger("cruce_fuzzy.duplicados")
router = APIRouter(prefix="/sesion/{id_sesion}/duplicados", tags=["duplicados"])

RANURA = "a"


def _columna_valida(sesion: Sesion, columna: str) -> None:
    if columna not in sesion.archivo(RANURA).nombres_columnas:
        raise ColumnaInexistente(f"La columna '{columna}' no existe en el archivo.")


def _resultado(sesion: Sesion, id_tarea: str) -> ResultadoDuplicados:
    tarea = registro_tareas.obtener(sesion.tareas, id_tarea)
    if tarea.estado == ESTADO_ERROR:
        raise ErrorAplicacion(tarea.mensaje_error or "La búsqueda terminó con un error.")
    if tarea.estado != ESTADO_COMPLETADO:
        raise TareaNoTerminada("La búsqueda de duplicados todavía se está ejecutando.")
    # Las búsquedas y las generaciones de su salida comparten el almacén de tareas.
    if not isinstance(tarea.resultado, ResultadoDuplicados):
        raise RecursoNoEncontrado("La búsqueda solicitada no existe en esta sesión.")
    return tarea.resultado


def _filas_del_archivo(sesion: Sesion, filas: pl.DataFrame) -> pl.DataFrame:
    """Las filas pedidas del archivo, con todas sus columnas y en ese orden."""
    orden = filas.select(pl.col("fila").alias("__fila")).with_row_index("__orden")
    return (
        pl.scan_parquet(sesion.ruta_parquet(RANURA))
        .with_row_index("__fila")
        .join(orden.lazy(), on="__fila")
        .sort("__orden")
        .drop("__fila", "__orden")
        .collect()
    )


@router.post(
    "", response_model=RespuestaLanzamientoDuplicados, status_code=status.HTTP_202_ACCEPTED
)
async def lanzar(
    sesion: SesionActual, apuntador: ApuntadorActual, solicitud: SolicitudDuplicados
) -> RespuestaLanzamientoDuplicados:
    """Pone en cola la búsqueda y devuelve el identificador para seguirla."""
    _columna_valida(sesion, solicitud.columna)
    columnas = [solicitud.columna]
    if solicitud.columna_exacta is not None:
        _columna_valida(sesion, solicitud.columna_exacta)
        if solicitud.columna_exacta == solicitud.columna:
            raise ConfiguracionInvalida(
                "La columna exacta debe ser distinta de la columna a comparar."
            )
        columnas.append(solicitud.columna_exacta)

    marco = await asyncio.to_thread(pl.read_parquet, sesion.ruta_parquet(RANURA), columns=columnas)
    serie = marco.get_column(solicitud.columna)
    exacta = marco.get_column(solicitud.columna_exacta) if solicitud.columna_exacta else None

    # Sobre los únicos en crudo: la limpieza sólo puede reducirlos.
    unicos = serie.n_unique()
    # Sin contar la columna exacta, que sólo puede reducirlas: cota superior.
    comparaciones = estimar_comparaciones(unicos)
    estimado = comparaciones / COMPARACIONES_POR_SEGUNDO
    aviso = None
    if unicos > ajustes.umbral_aviso_lentitud:
        aviso = (
            f"La búsqueda compara {unicos:,} valores distintos entre sí y puede tardar "
            f"alrededor de {estimado / 60:.0f} minutos.".replace(",", " ")
        )

    config = ConfiguracionDuplicados(
        umbral=solicitud.umbral,
        algoritmo=solicitud.algoritmo,
        normalizacion=OpcionesNormalizacion(**solicitud.normalizacion.model_dump()),
    )
    config.validar()

    def trabajo(informar: object) -> ResultadoDuplicados:
        resultado = buscar_duplicados(
            serie,
            exacta,
            config,
            progreso=informar,  # type: ignore[arg-type]
            hilos_por_bloque=hilos_para_un_bloque,
        )
        resultado.columna = solicitud.columna
        resultado.columna_exacta = solicitud.columna_exacta
        return resultado

    def cifras(resultado: ResultadoDuplicados) -> dict[str, object]:
        estadisticas = resultado.estadisticas
        return {
            "filas": estadisticas.filas,
            "grupos": estadisticas.grupos,
            "duplicados": estadisticas.filas_en_grupos,
        }

    tarea = await asyncio.to_thread(
        lanzar_trabajo,
        apuntador,
        sesion,
        trabajo,
        "duplicados",
        trabajo="duplicados",
        detalle={
            "archivos": [sesion.archivo(RANURA).nombre_mostrado],
            "algoritmo": solicitud.algoritmo,
            "umbral": solicitud.umbral,
        },
        cifras=cifras,
        peso=peso_por_comparaciones(comparaciones),
        cifra=comparaciones,
    )
    registro.info(
        "duplicados encolado: %d filas, %d únicos, estimado %.1f s", len(serie), unicos, estimado
    )
    return RespuestaLanzamientoDuplicados(
        id_tarea=tarea.identificador,
        estado=tarea.estado,
        unicos=unicos,
        segundos_estimados=round(estimado, 1),
        aviso=aviso,
    )


@router.delete("/{id_tarea}", status_code=status.HTTP_204_NO_CONTENT)
def cancelar(sesion: SesionActual, id_tarea: str) -> None:
    """Pide parar la búsqueda. Se detiene al terminar el bloque en curso."""
    registro_tareas.cancelar(sesion.tareas, id_tarea)
    registro.info("cancelación de duplicados solicitada")


@router.get("/{id_tarea}/progreso", response_model=Progreso)
def progreso(sesion: SesionActual, id_tarea: str) -> Progreso:
    """Estado de la búsqueda. La interfaz lo consulta cada medio segundo."""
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


@router.get("/{id_tarea}/resumen", response_model=ResumenDuplicados)
def resumen(sesion: SesionActual, id_tarea: str) -> ResumenDuplicados:
    """Cifras de la búsqueda terminada."""
    resultado = _resultado(sesion, id_tarea)
    return ResumenDuplicados(
        **resultado.estadisticas.como_dict(),
        umbral=resultado.config.umbral,
        columna_exacta=resultado.columna_exacta is not None,
    )


@router.post("/{id_tarea}/vista_previa", response_model=RespuestaVistaPrevia)
async def vista_previa(
    sesion: SesionActual, id_tarea: str, solicitud: SolicitudVistaPreviaDuplicados
) -> RespuestaVistaPrevia:
    """Un trozo de las filas con duplicados, en el orden del archivo que se descarga."""
    resultado = _resultado(sesion, id_tarea)

    def construir() -> RespuestaVistaPrevia:
        ordenadas = filas_ordenadas(
            resultado.tabla, solo_duplicados=True, solo_revisar=solicitud.filtro == "revisar"
        )
        trozo = ordenadas.slice(solicitud.desplazamiento, solicitud.limite)
        marco = construir_salida(_filas_del_archivo(sesion, trozo), trozo)
        return RespuestaVistaPrevia(
            columnas=list(marco.columns),
            filas=[
                [None if valor is None else str(valor) for valor in fila]
                for fila in marco.iter_rows()
            ],
            total=ordenadas.height,
            umbral=resultado.config.umbral,
        )

    return await asyncio.to_thread(construir)


def _celdas_salida(resultado: ResultadoDuplicados, columnas: int, solo_duplicados: bool) -> int:
    """Filas × columnas del archivo que se va a generar, sin leer datos del Parquet:
    las columnas del archivo más las cuatro del resultado (``construir_salida``)."""
    tabla = resultado.tabla
    filas = tabla.get_column("grupo").is_not_null().sum() if solo_duplicados else tabla.height
    return int(filas) * (columnas + 4)


@router.post(
    "/{id_tarea}/salida",
    response_model=RespuestaLanzamientoTarea,
    status_code=status.HTTP_202_ACCEPTED,
)
def generar_salida(
    sesion: SesionActual,
    apuntador: ApuntadorActual,
    id_tarea: str,
    solicitud: SolicitudSalidaDuplicados,
) -> RespuestaLanzamientoTarea:
    """Pone en cola la generación del archivo (véase ``rutas/generacion.py``). Se
    sirve con ``GET /descargas/{id}``, que lo borra al entregarlo."""
    resultado = _resultado(sesion, id_tarea)
    archivo = sesion.archivo(RANURA)
    base = Path(archivo.nombre_mostrado).stem[:60] or "archivo"
    celdas = _celdas_salida(resultado, len(archivo.columnas), solicitud.filas == "duplicados")

    def generar(destino: Path) -> int:
        filas = filas_ordenadas(resultado.tabla, solo_duplicados=solicitud.filas == "duplicados")
        marco = construir_salida(_filas_del_archivo(sesion, filas), filas)
        # La primera columna es la del grupo (GRUPO o GRUPO_DUP).
        escribir(
            marco,
            destino,
            solicitud.formato,
            max_filas=ajustes.max_filas_excel,
            columna_grupo=marco.columns[0],
        )
        return marco.height

    return lanzar_generacion(
        apuntador,
        sesion,
        generar,
        nombre=f"{base}_duplicados.{solicitud.formato}",
        extension=f".{solicitud.formato}",
        trabajo="duplicados",
        detalle={"archivos": [archivo.nombre_mostrado], "formato": solicitud.formato},
        huella=lambda: huella_parquets(sesion, (RANURA,)),
        mensaje_caducado=(
            "El archivo cambió mientras se preparaba la descarga: vuelva a buscar los duplicados."
        ),
        peso=peso_descarga(solicitud.formato, celdas),
        cifra=celdas,
    )


@router.get("/{id_tarea}/salida/{id_generacion}/progreso", response_model=Progreso)
def progreso_salida(sesion: SesionActual, id_generacion: str) -> Progreso:
    return progreso_generacion(sesion, id_generacion, "duplicados")


@router.get("/{id_tarea}/salida/{id_generacion}/resultado", response_model=RespuestaSalida)
def resultado_salida(sesion: SesionActual, id_generacion: str) -> RespuestaSalida:
    """El archivo ya generado, listo para descargar por /descargas/{id_generacion}."""
    return resultado_generacion(sesion, id_generacion, "duplicados")

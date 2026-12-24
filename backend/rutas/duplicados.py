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
    DecisionNoValida,
    ErrorAplicacion,
    RecursoNoEncontrado,
    ResultadoCaducado,
    TareaNoTerminada,
)
from modelos.cruce import Progreso, RespuestaLanzamientoTarea
from modelos.duplicados import (
    ConDepuracion,
    ConteosDepuracion,
    DetalleFilaDuplicada,
    RespuestaLanzamientoDuplicados,
    RespuestaVistaPreviaDuplicados,
    ResumenDuplicados,
    SolicitudDuplicados,
    SolicitudSalidaDuplicados,
    SolicitudVistaPreviaDuplicados,
)
from modelos.salida import RespuestaSalida
from rutas.dependencias import (
    Apuntador,
    ApuntadorActual,
    SesionActual,
    lanzar_trabajo,
)
from rutas.generacion import (
    huella_parquets,
    lanzar_generacion,
    progreso_generacion,
    resultado_generacion,
)
from servicios.cruce_fuzzy import COMPARACIONES_POR_SEGUNDO
from servicios.depuracion import (
    DecisionGrupo,
    Depuracion,
    contar_vacias,
    depurar,
    siguiente_por_revisar,
    tabla_depurada,
    tabla_quitadas,
)
from servicios.duplicados import (
    ConfiguracionDuplicados,
    ResultadoDuplicados,
    buscar_duplicados,
    construir_salida,
    estimar_comparaciones,
    filas_ordenadas,
)
from servicios.generacion_salida import escribir, escribir_libro_xlsx
from servicios.normalizacion import OpcionesNormalizacion, fechas_de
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


MENSAJE_CADUCADO = (
    "El archivo cambió mientras se preparaba la descarga: vuelva a buscar los duplicados."
)


def _comprobar_archivo(sesion: Sesion, resultado: ResultadoDuplicados) -> None:
    """Las filas son posiciones: sobre otro archivo se quitaría a otras personas."""
    if huella_parquets(sesion, (RANURA,)) != resultado.huella:
        raise DecisionNoValida(
            "El archivo cambió después de buscar los duplicados y lo que ve ya no le "
            "corresponde. Vuelva a buscarlos."
        )


def _depurar(
    sesion: Sesion, resultado: ResultadoDuplicados, solicitud: ConDepuracion
) -> Depuracion:
    """Qué filas se conservan con esa regla y esas decisiones."""
    _comprobar_archivo(sesion, resultado)
    fechas = None
    if solicitud.regla == "reciente" and solicitud.columna_fecha is not None:
        _columna_valida(sesion, solicitud.columna_fecha)
        fechas = fechas_de(
            pl.read_parquet(
                sesion.ruta_parquet(RANURA), columns=[solicitud.columna_fecha]
            ).to_series()
        )
        if fechas.null_count() == len(fechas):
            raise ConfiguracionInvalida(
                f"La columna «{solicitud.columna_fecha}» no tiene ninguna fecha que se pueda "
                "leer. Elija otra columna u otra regla."
            )
    if resultado.vacias is None:
        # Sólo en las filas con grupo: a las demás no hay que compararlas con ninguna.
        filas = resultado.tabla.filter(pl.col("grupo").is_not_null()).select("fila")
        cuentas = filas.with_columns(contar_vacias(_filas_del_archivo(sesion, filas)))
        vacias = (
            resultado.tabla.select("fila")
            .join(cuentas, on="fila", how="left", maintain_order="left")
            .get_column("vacias")
            .fill_null(0)
        )
        # Se guardan para las siguientes: que no sean las de otro archivo.
        _comprobar_archivo(sesion, resultado)
        resultado.vacias = vacias
    return depurar(
        resultado.tabla,
        [DecisionGrupo(d.grupo, tuple(d.conservar), d.todas) for d in solicitud.decisiones],
        solicitud.regla,
        resultado.vacias,
        fechas,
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

    # Antes de leer: si el archivo cambia mientras tanto, la huella ya no será la suya.
    huella = await asyncio.to_thread(huella_parquets, sesion, (RANURA,))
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
        resultado.huella = huella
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


@router.post("/{id_tarea}/vista_previa", response_model=RespuestaVistaPreviaDuplicados)
async def vista_previa(
    sesion: SesionActual, id_tarea: str, solicitud: SolicitudVistaPreviaDuplicados
) -> RespuestaVistaPreviaDuplicados:
    """Un trozo de las filas con duplicados, en el orden del archivo que se descarga, y
    cuáles se conservan al depurarlo."""
    resultado = _resultado(sesion, id_tarea)

    def construir() -> RespuestaVistaPreviaDuplicados:
        depuracion = _depurar(sesion, resultado, solicitud)
        ordenadas = filas_ordenadas(
            resultado.tabla,
            solo_duplicados=True,
            solo_revisar=solicitud.filtro == "revisar" and solicitud.grupo is None,
        )
        propuesta = None
        if solicitud.grupo is not None:
            ordenadas = ordenadas.filter(pl.col("grupo") == solicitud.grupo)
            if ordenadas.is_empty():
                raise RecursoNoEncontrado("Ese grupo no existe en esta búsqueda.")
            propuesta = int(
                depuracion.tabla.filter(
                    (pl.col("grupo") == solicitud.grupo) & pl.col("propuesta")
                ).item(0, "fila")
            )
        trozo = ordenadas.slice(solicitud.desplazamiento, solicitud.limite)
        fila_cabecera = sesion.archivo(RANURA).fila_cabecera
        marco = construir_salida(
            _filas_del_archivo(sesion, trozo), trozo, fila_cabecera=fila_cabecera
        )
        # Otra vez, ya leído: pudo cambiar mientras tanto.
        _comprobar_archivo(sesion, resultado)
        detalles = depuracion.tabla[trozo.get_column("fila")]
        return RespuestaVistaPreviaDuplicados(
            columnas=list(marco.columns),
            filas=[
                [None if valor is None else str(valor) for valor in fila]
                for fila in marco.iter_rows()
            ],
            total=ordenadas.height,
            umbral=resultado.config.umbral,
            detalles=[
                DetalleFilaDuplicada(fila=fila, grupo=grupo, conserva=conserva, decidido=a_mano)
                for fila, grupo, conserva, a_mano in detalles.select(
                    "fila", "grupo", "conserva", "a_mano"
                ).iter_rows()
            ],
            conteos=ConteosDepuracion(
                quitadas=depuracion.quitadas,
                quedan=depuracion.quedan,
                pendientes=depuracion.pendientes,
                decididos=depuracion.decididos,
                sin_fecha=depuracion.sin_fecha,
            ),
            siguiente=siguiente_por_revisar(depuracion, solicitud.grupo),
            propuesta=propuesta,
            fila_propuesta=None if propuesta is None else propuesta + fila_cabecera + 1,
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
    if solicitud.filas in ("depurado", "quitadas"):
        return _generar_depurado(sesion, apuntador, resultado, solicitud)
    base = Path(archivo.nombre_mostrado).stem[:60] or "archivo"
    celdas = _celdas_salida(resultado, len(archivo.columnas), solicitud.filas == "duplicados")

    def generar(destino: Path) -> int:
        filas = filas_ordenadas(resultado.tabla, solo_duplicados=solicitud.filas == "duplicados")
        marco = construir_salida(
            _filas_del_archivo(sesion, filas), filas, fila_cabecera=archivo.fila_cabecera
        )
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
        mensaje_caducado=MENSAJE_CADUCADO,
        peso=peso_descarga(solicitud.formato, celdas),
        cifra=celdas,
    )


def _generar_depurado(
    sesion: Sesion,
    apuntador: Apuntador,
    resultado: ResultadoDuplicados,
    solicitud: SolicitudSalidaDuplicados,
) -> RespuestaLanzamientoTarea:
    """El archivo sin las filas quitadas o, aparte, sólo ellas: un CSV no tiene hojas."""
    # Antes de encolar: lo que no vale se dice ya, no al terminar.
    depuracion = _depurar(sesion, resultado, solicitud)
    solo_quitadas = solicitud.filas == "quitadas"
    if solo_quitadas and depuracion.quitadas == 0:
        raise ConfiguracionInvalida(
            "No se quitó ninguna fila: no hay nada que descargar en ese archivo."
        )
    archivo = sesion.archivo(RANURA)
    columnas = len(archivo.columnas)
    con_hoja = solicitud.formato == "xlsx" or solo_quitadas
    celdas = depuracion.quitadas * (columnas + 4) if con_hoja else 0
    if not solo_quitadas:
        celdas += depuracion.quedan * columnas

    def generar(destino: Path) -> int:
        # Con la de la búsqueda: ``lanzar_generacion`` sólo ve los cambios desde que se
        # encola, y el archivo pudo cambiar justo antes.
        if huella_parquets(sesion, (RANURA,)) != resultado.huella:
            raise ResultadoCaducado(MENSAJE_CADUCADO)
        originales = pl.read_parquet(sesion.ruta_parquet(RANURA))
        if solicitud.formato == "xlsx" and not solo_quitadas:
            hojas = [("Resultado", tabla_depurada(originales, depuracion))]
            if depuracion.quitadas:
                quitadas = tabla_quitadas(
                    originales, depuracion, fila_cabecera=archivo.fila_cabecera
                )
                hojas.append(("Quitadas", quitadas))
            escribir_libro_xlsx(hojas, destino, max_filas=ajustes.max_filas_excel)
            return depuracion.quedan
        if solo_quitadas:
            marco = tabla_quitadas(originales, depuracion, fila_cabecera=archivo.fila_cabecera)
        else:
            marco = tabla_depurada(originales, depuracion)
        escribir(marco, destino, solicitud.formato, max_filas=ajustes.max_filas_excel)
        return marco.height

    base = Path(archivo.nombre_mostrado).stem[:60] or "archivo"
    return lanzar_generacion(
        apuntador,
        sesion,
        generar,
        nombre=f"{base}_{solicitud.filas}.{solicitud.formato}",
        extension=f".{solicitud.formato}",
        trabajo="duplicados",
        detalle={"archivos": [archivo.nombre_mostrado], "formato": solicitud.formato},
        huella=lambda: huella_parquets(sesion, (RANURA,)),
        mensaje_caducado=MENSAJE_CADUCADO,
        peso=peso_descarga(solicitud.formato, celdas),
        cifra=celdas,
        decisiones=len(solicitud.decisiones),
        quitadas=depuracion.quitadas,
    )


@router.get("/{id_tarea}/salida/{id_generacion}/progreso", response_model=Progreso)
def progreso_salida(sesion: SesionActual, id_generacion: str) -> Progreso:
    return progreso_generacion(sesion, id_generacion, "duplicados")


@router.get("/{id_tarea}/salida/{id_generacion}/resultado", response_model=RespuestaSalida)
def resultado_salida(sesion: SesionActual, id_generacion: str) -> RespuestaSalida:
    """El archivo ya generado, listo para descargar por /descargas/{id_generacion}."""
    return resultado_generacion(sesion, id_generacion, "duplicados")

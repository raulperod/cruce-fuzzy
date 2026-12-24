"""«Revisar un archivo»: qué revisar en cada columna, los problemas y las descargas.

El archivo se sube a la ranura ``a`` de la sesión propia de la tarea. Nada de aquí escribe
sobre él ni consulta fuera: la copia marcada es un archivo nuevo.
"""

from __future__ import annotations

import datetime as dt
import logging
from pathlib import Path

import polars as pl
from fastapi import APIRouter, status

from config import ajustes
from errores import (
    ConfiguracionInvalida,
    DemasiadasCeldas,
    ErrorAplicacion,
    RecursoNoEncontrado,
    ResultadoCaducado,
    TareaNoTerminada,
)
from modelos.cruce import Progreso, RespuestaLanzamientoTarea
from modelos.revision import (
    ColumnaPropuesta,
    ComparacionEntrada,
    ProblemaSalida,
    ProblemasDeColumna,
    ProblemasPorMotivo,
    RespuestaColumnasRevision,
    RespuestaProblemas,
    ResumenRevision,
    SolicitudProblemas,
    SolicitudRevision,
    SolicitudSalidaRevision,
)
from modelos.salida import RespuestaSalida
from rutas.dependencias import ApuntadorActual, SesionActual, lanzar_trabajo
from rutas.generacion import (
    huella_parquets,
    lanzar_generacion,
    progreso_generacion,
    resultado_generacion,
)
from servicios.escritura_base import escribir_revision_marcada
from servicios.generacion_salida import escribir_libro_xlsx
from servicios.lectura_archivos import hay_filas_vacias_arriba
from servicios.normalizacion import sin_dato, texto_para_mostrar
from servicios.peso import (
    LIGERO,
    CeldasDeCopia,
    celdas_de_la_copia,
    comprobar_tope_copia,
    es_exclusiva,
    peso_openpyxl,
    peso_xlsx,
)
from servicios.revision_archivo import (
    NIVEL_DE,
    PRIMERA_FILA,
    TITULOS,
    ResultadoRevision,
    explicar,
    proponer,
    revisar,
    tablas_del_informe,
    validar,
    valores_de,
)
from servicios.revision_archivo import (
    Progreso as AvisoDeProgreso,
)
from servicios.sesiones import ArchivoSesion, Sesion
from servicios.tareas import ESTADO_COMPLETADO, ESTADO_ERROR, Tarea, registro_tareas

registro = logging.getLogger("cruce_fuzzy.revision")
router = APIRouter(prefix="/sesion/{id_sesion}/revision", tags=["revision"])

RANURA = "a"
TRABAJO = "revisar"
_EJEMPLOS = 3
_COLUMNAS_DE_LA_LISTA = 6
_CADUCADO = "El archivo cambió después de revisarlo: vuelva a revisarlo."


def _leer(sesion: Sesion, columnas: list[str] | None = None) -> pl.DataFrame:
    return pl.read_parquet(sesion.ruta_parquet(RANURA), columns=columnas)


def _resultado(sesion: Sesion, id_tarea: str) -> ResultadoRevision:
    """El de una revisión terminada, si el archivo sigue siendo el que se revisó."""
    tarea = registro_tareas.obtener(sesion.tareas, id_tarea)
    if tarea.estado == ESTADO_ERROR:
        raise ErrorAplicacion(tarea.mensaje_error or "La revisión terminó con un error.")
    if tarea.estado != ESTADO_COMPLETADO:
        raise TareaNoTerminada("La revisión todavía se está ejecutando.")
    # Las revisiones y las descargas comparten el almacén de tareas.
    if not isinstance(tarea.resultado, ResultadoRevision):
        raise RecursoNoEncontrado("La revisión solicitada no existe en esta sesión.")
    _comprobar_archivo(sesion, tarea.resultado)
    return tarea.resultado


def _comprobar_archivo(sesion: Sesion, resultado: ResultadoRevision) -> None:
    """Las filas son posiciones: sobre otro archivo se señalaría a otras personas."""
    if huella_parquets(sesion, (RANURA,)) != resultado.huella:
        raise ResultadoCaducado(_CADUCADO)


def _comprobar_cabecera(sesion: Sesion, archivo: ArchivoSesion) -> None:
    """Que la cabecera esté en la fila 1: con filas vacías encima, que el lector se salta,
    cada problema se señalaría en la fila de otra persona."""
    if hay_filas_vacias_arriba(sesion.ruta_origen(RANURA, archivo.extension), archivo.hoja_activa):
        raise ConfiguracionInvalida(
            "El archivo tiene filas vacías encima de los nombres de las columnas, y así no se "
            "puede decir en qué fila está cada problema. Quite esas filas y vuelva a subirlo."
        )


def _celdas_de_la_copia(sesion: Sesion, archivo: ArchivoSesion) -> CeldasDeCopia:
    """Las de la copia marcada; un error en lenguaje llano si no se puede hacer."""
    if archivo.extension != ".xlsx":
        raise ConfiguracionInvalida(
            "Sólo se puede marcar un libro de Excel (.xlsx). Descargue la lista de problemas."
        )
    celdas = celdas_de_la_copia(archivo, sesion.ruta_origen(RANURA, archivo.extension))
    comprobar_tope_copia(
        celdas,
        "El archivo",
        "marcarlo conservando el formato",
        "Descargue la lista de problemas.",
    )
    return celdas


# --- Qué revisar ----------------------------------------------------------------


@router.get("/columnas", response_model=RespuestaColumnasRevision)
def columnas(sesion: SesionActual) -> RespuestaColumnasRevision:
    """Las columnas del archivo, con lo que se propone revisar en cada una."""
    archivo = sesion.archivo(RANURA)
    _comprobar_cabecera(sesion, archivo)
    datos = _leer(sesion)
    propuestas, comparacion = proponer(datos)
    try:
        _celdas_de_la_copia(sesion, archivo)
        motivo = None
    except (ConfiguracionInvalida, DemasiadasCeldas) as error:
        motivo = error.mensaje

    def ejemplos(serie: pl.Series) -> list[str]:
        con_dato = serie.filter(~sin_dato(serie)).head(1_000)
        distintos = texto_para_mostrar(con_dato).unique(maintain_order=True)
        return [str(valor) for valor in distintos.head(_EJEMPLOS).to_list()]

    return RespuestaColumnasRevision(
        columnas=[
            ColumnaPropuesta(
                nombre=propuesta.nombre,
                ejemplos=ejemplos(datos.get_column(propuesta.nombre)),
                revision=propuesta.revision,
                obligatoria=propuesta.obligatoria,
                sin_repetir=propuesta.sin_repetir,
                desde=propuesta.desde,
                hasta=propuesta.hasta,
                permitir_futuras=propuesta.permitir_futuras,
            )
            for propuesta in propuestas
        ],
        comparacion=ComparacionEntrada(**vars(comparacion)) if comparacion else None,
        copia=motivo is None,
        motivo_sin_copia=motivo,
    )


# --- La revisión ----------------------------------------------------------------


def _soltar_anteriores(sesion: Sesion, nueva: Tarea) -> None:
    """Quita los resultados de las revisiones de antes: ya no se ven, y ocupan memoria."""
    with sesion.cerrojo_tareas:
        for id_tarea, tarea in list(sesion.tareas.items()):
            if tarea is not nueva and isinstance(tarea.resultado, ResultadoRevision):
                del sesion.tareas[id_tarea]


@router.post("", response_model=RespuestaLanzamientoTarea, status_code=status.HTTP_202_ACCEPTED)
def lanzar(
    sesion: SesionActual, apuntador: ApuntadorActual, solicitud: SolicitudRevision
) -> RespuestaLanzamientoTarea:
    """Pone en cola la revisión y devuelve el identificador para seguirla."""
    archivo = sesion.archivo(RANURA)
    pedidas = [columna.a_revisar() for columna in solicitud.columnas]
    comparacion = solicitud.comparacion.a_comparar() if solicitud.comparacion else None
    # Antes de leer: si el archivo cambia mientras tanto, la huella ya no será la suya.
    huella = huella_parquets(sesion, (RANURA,))
    existentes = list(pl.read_parquet_schema(sesion.ruta_parquet(RANURA)))
    validar(pedidas, comparacion, existentes)
    _comprobar_cabecera(sesion, archivo)
    usadas = {columna.nombre for columna in pedidas if columna.pide_algo}
    usadas |= set(comparacion.columnas() if comparacion else [])
    en_orden = [nombre for nombre in existentes if nombre in usadas]
    hoy = dt.date.today()

    def trabajo(informar: AvisoDeProgreso) -> ResultadoRevision:
        datos = _leer(sesion, en_orden)
        if huella_parquets(sesion, (RANURA,)) != huella:
            raise ResultadoCaducado(
                "El archivo cambió mientras la revisión esperaba: vuelva a lanzarla."
            )
        resultado = revisar(datos, pedidas, comparacion, hoy, progreso=informar)
        resultado.huella = huella
        return resultado

    def cifras(resultado: ResultadoRevision) -> dict[str, object]:
        return {
            "filas": resultado.filas,
            "errores": resultado.errores,
            "por_confirmar": resultado.total - resultado.errores,
        }

    # Cuántas columnas se revisan, nunca cuáles.
    tarea = lanzar_trabajo(
        apuntador,
        sesion,
        trabajo,
        "revisión",
        trabajo=TRABAJO,
        detalle={"archivos": [archivo.nombre_mostrado], "columnas": len(en_orden)},
        cifras=cifras,
        peso=LIGERO,
        cifra=None,
    )
    _soltar_anteriores(sesion, tarea)
    registro.info("revisión encolada: %d filas, %d columnas", archivo.filas, len(en_orden))
    return RespuestaLanzamientoTarea(id_tarea=tarea.identificador, estado=tarea.estado)


@router.delete("/{id_tarea}", status_code=status.HTTP_204_NO_CONTENT)
def cancelar(sesion: SesionActual, id_tarea: str) -> None:
    """Pide parar la revisión. Se detiene en el siguiente aviso de progreso."""
    registro_tareas.cancelar(sesion.tareas, id_tarea)
    registro.info("cancelación de la revisión solicitada")


@router.get("/{id_tarea}/progreso", response_model=Progreso)
def progreso(sesion: SesionActual, id_tarea: str) -> Progreso:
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


@router.get("/{id_tarea}/resumen", response_model=ResumenRevision)
def resumen(sesion: SesionActual, id_tarea: str) -> ResumenRevision:
    """Cuántos problemas hay, por columna y por motivo."""
    resultado = _resultado(sesion, id_tarea)
    cuentas = resultado.cuentas
    cuantos_son = pl.col("cuantos")
    es_error = pl.col("nivel") == "error"
    por_columna = {
        columna: (errores, por_confirmar)
        for columna, errores, por_confirmar in cuentas.group_by("columna")
        .agg(
            cuantos_son.filter(es_error).sum().alias("errores"),
            cuantos_son.filter(~es_error).sum().alias("por_confirmar"),
        )
        .iter_rows()
    }
    # También las revisadas sin problemas, y la de la CURP si sólo se comparó.
    nombres = list(dict.fromkeys([*resultado.columnas, *por_columna]))
    por_motivo = cuentas.group_by("motivo").agg(cuantos_son.sum())
    por_motivo = por_motivo.sort(["cuantos", "motivo"], descending=[True, False])
    return ResumenRevision(
        filas=resultado.filas,
        filas_con_problema=resultado.filas_con_problema,
        errores=resultado.errores,
        por_confirmar=resultado.total - resultado.errores,
        avisos=resultado.avisos,
        columnas=[
            ProblemasDeColumna(
                nombre=nombre,
                errores=por_columna.get(nombre, (0, 0))[0],
                por_confirmar=por_columna.get(nombre, (0, 0))[1],
            )
            for nombre in nombres
        ],
        motivos=[
            ProblemasPorMotivo(
                motivo=motivo, texto=TITULOS[motivo], nivel=NIVEL_DE[motivo], cuantos=cuantos
            )
            for motivo, cuantos in por_motivo.iter_rows()
        ],
    )


@router.post("/{id_tarea}/problemas", response_model=RespuestaProblemas)
def problemas(
    sesion: SesionActual, id_tarea: str, solicitud: SolicitudProblemas
) -> RespuestaProblemas:
    """Un trozo de la lista, con el valor de cada celda."""
    resultado = _resultado(sesion, id_tarea)
    filtrados = resultado.problemas
    for campo in ("nivel", "columna", "motivo"):
        valor = getattr(solicitud, campo)
        if valor is not None:
            filtrados = filtrados.filter(pl.col(campo) == valor)
    trozo = filtrados.slice(solicitud.desplazamiento, solicitud.limite)
    datos = _leer(sesion, trozo.get_column("columna").unique().to_list())
    valores = valores_de(datos, trozo).to_list()
    # Otra vez, ya leído: pudo cambiar mientras tanto.
    _comprobar_archivo(sesion, resultado)
    return RespuestaProblemas(
        total=filtrados.height,
        filas=[
            ProblemaSalida(
                fila=fila + PRIMERA_FILA,
                columna=columna,
                otra_columna=otra,
                valor=valor,
                nivel=nivel,
                motivo=motivo,
                texto=explicar(motivo, detalle, otra),
            )
            for (fila, columna, otra, nivel, motivo, detalle), valor in zip(
                trozo.iter_rows(), valores, strict=True
            )
        ],
    )


# --- Las descargas ----------------------------------------------------------------


@router.post(
    "/{id_tarea}/salida",
    response_model=RespuestaLanzamientoTarea,
    status_code=status.HTTP_202_ACCEPTED,
)
def generar_salida(
    sesion: SesionActual,
    apuntador: ApuntadorActual,
    id_tarea: str,
    solicitud: SolicitudSalidaRevision,
) -> RespuestaLanzamientoTarea:
    """Pone en cola el libro marcado o la lista (véase ``rutas/generacion.py``)."""
    resultado = _resultado(sesion, id_tarea)
    if resultado.problemas.is_empty():
        raise ConfiguracionInvalida("No se encontró ningún problema: no hay nada que descargar.")
    archivo = sesion.archivo(RANURA)
    base = Path(archivo.nombre_mostrado).stem[:60] or "archivo"
    total = resultado.problemas.height
    de_la_lista = min(total, ajustes.max_filas_excel) * _COLUMNAS_DE_LA_LISTA
    copia = _celdas_de_la_copia(sesion, archivo) if solicitud.formato == "copia" else None
    if copia is None:
        max_filas, cifra = ajustes.max_filas_excel, de_la_lista
    else:
        # La hoja «Problemas» también ocupa memoria en openpyxl: lo que quede hasta el tope.
        del_libro = copia.cifra or 0
        sitio = max(0, ajustes.max_celdas_formato - del_libro) // _COLUMNAS_DE_LA_LISTA
        max_filas = min(ajustes.max_filas_excel, sitio)
        cifra = del_libro + min(total, max_filas) * _COLUMNAS_DE_LA_LISTA

    def generar(destino: Path) -> int:
        # Con la de la revisión: ``lanzar_generacion`` sólo ve los cambios desde que se
        # encola, y el archivo pudo cambiar justo antes.
        _comprobar_archivo(sesion, resultado)
        usadas = resultado.problemas.get_column("columna").unique().to_list()
        tablas = tablas_del_informe(_leer(sesion, usadas), resultado, max_filas, copia is not None)
        if copia is None:
            escribir_libro_xlsx(tablas, destino, max_filas=ajustes.max_filas_excel)
        else:
            escribir_revision_marcada(
                sesion.ruta_origen(RANURA, archivo.extension),
                archivo.hoja_activa or "",
                archivo.nombres_columnas,
                resultado.problemas,
                tablas,
                destino,
                max_comentarios=ajustes.max_comentarios_marcado,
            )
        return total

    return lanzar_generacion(
        apuntador,
        sesion,
        generar,
        nombre=f"{base}_{'problemas' if copia is None else 'revisado'}.xlsx",
        extension=".xlsx",
        trabajo=TRABAJO,
        detalle={"archivos": [archivo.nombre_mostrado], "formato": "xlsx"},
        huella=lambda: huella_parquets(sesion, (RANURA,)),
        mensaje_caducado=_CADUCADO,
        peso=peso_xlsx(cifra) if copia is None else peso_openpyxl(cifra),
        cifra=cifra,
        exclusiva=copia is not None and es_exclusiva(cifra),
    )


@router.get("/{id_tarea}/salida/{id_generacion}/progreso", response_model=Progreso)
def progreso_salida(sesion: SesionActual, id_generacion: str) -> Progreso:
    return progreso_generacion(sesion, id_generacion, TRABAJO)


@router.get("/{id_tarea}/salida/{id_generacion}/resultado", response_model=RespuestaSalida)
def resultado_salida(sesion: SesionActual, id_generacion: str) -> RespuestaSalida:
    """El archivo ya generado, listo para descargar por /descargas/{id_generacion}."""
    return resultado_generacion(sesion, id_generacion, TRABAJO)

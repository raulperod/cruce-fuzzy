"""«Unir varios archivos»: cargar, ordenar, unir y descargar.

Los archivos van a ranuras ``un_…`` de la sesión propia de la tarea, en el
orden de ``sesion.union.archivos``. Nada de aquí escribe sobre un archivo
subido: las descargas son archivos nuevos.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import polars as pl
from fastapi import APIRouter, File, Form, UploadFile, status

from config import ajustes
from errores import (
    ConfiguracionInvalida,
    DemasiadasFilas,
    ErrorAplicacion,
    RecursoNoEncontrado,
    ResultadoCaducado,
    TareaNoTerminada,
)
from modelos.archivos import InfoArchivo, RespuestaPrimerasFilas, SolicitudHoja
from modelos.cruce import Progreso, RespuestaLanzamientoTarea
from modelos.salida import RespuestaSalida, RespuestaVistaPrevia
from modelos.union import (
    ChoqueColumnas,
    ColumnaPlan,
    ConvertidaATexto,
    FaltaColumna,
    FilasArchivo,
    RespuestaPlanUnion,
    ResumenUnion,
    SolicitudOrden,
    SolicitudSalidaUnion,
    SolicitudUnion,
    SolicitudVistaPreviaUnion,
)
from rutas.archivos import (
    a_modelo,
    releer,
    responder_primeras_filas,
    retirar_archivo,
    subir_provisional,
)
from rutas.dependencias import (
    ApuntadorActual,
    SesionActual,
    lanzar_trabajo,
    nombres_para_apunte,
)
from rutas.generacion import lanzar_generacion, progreso_generacion, resultado_generacion
from servicios.escritura_base import escribir_union_con_formato
from servicios.generacion_salida import escribir
from servicios.imagenes import aviso_de_dibujos
from servicios.peso import (
    LIGERO,
    CeldasDeCopia,
    EstimacionLibro,
    comprobar_tope_copia,
    es_exclusiva,
    estimar_libro,
    peso_descarga,
    peso_openpyxl,
)
from servicios.sesiones import ArchivoSesion, Descarga, Sesion
from servicios.tareas import ESTADO_COMPLETADO, ESTADO_ERROR, Tarea, registro_tareas
from servicios.union import PlanUnion, ResultadoUnion, planificar, tipos_utiles, unir

registro = logging.getLogger("cruce_fuzzy.union")
router = APIRouter(prefix="/sesion/{id_sesion}/union", tags=["union"])

_MENSAJE_FORMATO = "Para conservar el formato, ponga primero un libro de Excel (.xlsx)."


@dataclass(frozen=True)
class _ConFormato:
    ruta: Path
    nombre: str
    bytes: int
    aviso: str | None


# ---------------------------------------------------------------------------
# Archivos
# ---------------------------------------------------------------------------


def _ranura(sesion: Sesion, ranura: str) -> str:
    """Sólo las ranuras cargadas en esta tarea: el parámetro nunca forma una ruta
    que no hayamos generado nosotros."""
    if ranura not in sesion.union.archivos:
        raise RecursoNoEncontrado("Ese archivo no está cargado en esta sesión.")
    return ranura


def _archivos(sesion: Sesion) -> list[ArchivoSesion]:
    return [sesion.archivo(ranura) for ranura in sesion.union.archivos]


def _huella_contenido(ruta: Path) -> str:
    resumen = hashlib.sha256()
    with ruta.open("rb") as archivo:
        for trozo in iter(lambda: archivo.read(1 << 20), b""):
            resumen.update(trozo)
    return resumen.hexdigest()


@router.post("/archivos", response_model=InfoArchivo)
async def subir(
    sesion: SesionActual,
    apuntador: ApuntadorActual,
    archivo: Annotated[UploadFile, File(description="Uno de los archivos a unir")],
    hoja: Annotated[str | None, Form()] = None,
) -> InfoArchivo:
    """Añade un archivo al final de la lista. Se pueden añadir varios.

    Si no se puede leer o no se puede apuntar (503), no queda nada suyo en la sesión
    (``subir_provisional``). El tope se mira al empezar, para no recibir en balde, y
    otra vez justo antes de añadirlo: entre las dos hay esperas, y varias subidas en
    paralelo pasaban todas la primera.
    """
    estado = sesion.union
    _comprobar_tope_union(sesion)
    ranura = f"un_{secrets.token_urlsafe(8)}"
    info = await subir_provisional(sesion, apuntador, archivo, hoja, "unir", "unir", ranura)
    try:
        huella = await asyncio.to_thread(
            _huella_contenido, sesion.ruta_origen(ranura, info.extension)
        )
        # Desde aquí hasta el ``append`` no hay ningún ``await``: nadie se cuela.
        _comprobar_tope_union(sesion)
    except BaseException as error:
        retirar_archivo(sesion, info)
        if isinstance(error, ErrorAplicacion):
            # ``ARCHIVO_SUBIDO`` ya se apuntó en bien: se apunta además la falla, como
            # una subida que no se publica (``publicar_subida``).
            await asyncio.to_thread(
                apuntador.apuntar_sin_fallar,
                "ARCHIVO_SUBIDO",
                trabajo="unir",
                sesion=sesion.identificador,
                detalle={"ranura": "unir", "archivo": info.nombre_mostrado, "motivo": error.codigo},
                resultado="fallo",
            )
        raise
    repetido = next(
        (sesion.archivos[r].nombre_mostrado for r, h in estado.huellas.items() if h == huella),
        None,
    )
    if repetido is not None:
        # Se avisa y no se impide: puede ser a propósito, para unir otra hoja.
        info.avisos = (*info.avisos, f"Ya cargó un archivo idéntico: {repetido}.")
    sesion.archivos[ranura] = info
    estado.huellas[ranura] = huella
    estado.archivos.append(ranura)
    return a_modelo(info)


def _comprobar_tope_union(sesion: Sesion) -> None:
    if len(sesion.union.archivos) >= ajustes.max_aportaciones:
        raise ConfiguracionInvalida(
            f"No se pueden unir más de {ajustes.max_aportaciones} archivos a la vez."
        )


@router.post("/archivos/{ranura}/hoja", response_model=InfoArchivo)
async def cambiar_hoja(sesion: SesionActual, ranura: str, solicitud: SolicitudHoja) -> InfoArchivo:
    """Relee uno de los archivos tomando otra hoja del libro."""
    actual = sesion.archivo(_ranura(sesion, ranura))
    return a_modelo(await asyncio.to_thread(releer, sesion, actual, solicitud))


@router.get("/archivos/{ranura}/primeras-filas", response_model=RespuestaPrimerasFilas)
def ver_primeras_filas(sesion: SesionActual, ranura: str) -> RespuestaPrimerasFilas:
    """Las primeras filas sin interpretar, para elegir la de los nombres."""
    return responder_primeras_filas(sesion, sesion.archivo(_ranura(sesion, ranura)))


@router.delete("/archivos/{ranura}", status_code=status.HTTP_204_NO_CONTENT)
def quitar(sesion: SesionActual, ranura: str) -> None:
    _ranura(sesion, ranura)
    info = sesion.archivos.pop(ranura, None)
    if info is not None:
        sesion.ruta_origen(ranura, info.extension).unlink(missing_ok=True)
        sesion.ruta_parquet(ranura).unlink(missing_ok=True)
    sesion.union.archivos.remove(ranura)
    sesion.union.huellas.pop(ranura, None)


@router.post("/orden", status_code=status.HTTP_200_OK)
def ordenar(sesion: SesionActual, solicitud: SolicitudOrden) -> dict[str, list[str]]:
    """Cambia el orden de los archivos: debe nombrarlos todos, una vez cada uno."""
    actuales = sesion.union.archivos
    if sorted(solicitud.ranuras) != sorted(actuales) or len(set(solicitud.ranuras)) != len(
        solicitud.ranuras
    ):
        raise ConfiguracionInvalida(
            "El orden no coincide con los archivos cargados. Recargue la página."
        )
    sesion.union.archivos = list(solicitud.ranuras)
    return {"ranuras": sesion.union.archivos}


# ---------------------------------------------------------------------------
# Plan y unión
# ---------------------------------------------------------------------------


def _leer(sesion: Sesion, ranura: str) -> pl.DataFrame:
    return pl.read_parquet(sesion.ruta_parquet(ranura))


def _plan(nombres: list[str], datos: list[pl.DataFrame]) -> PlanUnion:
    """Con los nombres de los archivos que se leyeron, no con la lista de la
    sesión en ese momento: puede haber cambiado mientras la tarea esperaba."""
    return planificar(
        [
            (nombre, marco.columns, tipos_utiles(marco))
            for nombre, marco in zip(nombres, datos, strict=True)
        ]
    )


def _al_menos_dos(sesion: Sesion) -> None:
    if len(sesion.union.archivos) < 2:
        raise ConfiguracionInvalida("Cargue al menos dos archivos para unir.")


def _admite_formato(sesion: Sesion) -> bool:
    archivos = sesion.union.archivos
    return bool(archivos) and sesion.archivo(archivos[0]).extension == ".xlsx"


def _huella(sesion: Sesion) -> tuple[object, ...]:
    """Qué archivos, en qué orden y con qué contenido: el Parquet se reescribe
    con cada subida o cambio de hoja, y su fecha y su tamaño lo delatan."""
    huella: list[object] = []
    for ranura in sesion.union.archivos:
        datos = sesion.ruta_parquet(ranura).stat()
        huella += [ranura, datos.st_mtime_ns, datos.st_size]
    return tuple(huella)


@router.get("/plan", response_model=RespuestaPlanUnion)
async def plan(sesion: SesionActual) -> RespuestaPlanUnion:
    """Qué columnas tendrá el archivo unido y de dónde sale cada una."""
    _al_menos_dos(sesion)
    ranuras = list(sesion.union.archivos)
    nombres = [info.nombre_mostrado for info in _archivos(sesion)]

    # Leer y revisar los tipos recorre todos los datos: fuera del bucle de
    # eventos, para no detener a las demás sesiones.
    def calcular() -> PlanUnion:
        return _plan(nombres, [_leer(sesion, ranura) for ranura in ranuras])

    resultado = await asyncio.to_thread(calcular)
    return RespuestaPlanUnion(
        columnas=[
            ColumnaPlan(
                nombre=columna.nombre,
                en_todos=columna.nombre not in resultado.faltan,
                faltan_en=[nombres[i] for i in resultado.faltan.get(columna.nombre, [])],
                convertida_a_texto=columna.convertida_a_texto,
                motivo=columna.motivo,
            )
            for columna in resultado.columnas
        ],
        chocan=[
            ChoqueColumnas(archivo=nombres[indice], columnas=columnas)
            for indice, columnas in resultado.chocan
        ],
        admite_formato=_admite_formato(sesion),
    )


@router.post("", response_model=RespuestaLanzamientoTarea, status_code=status.HTTP_202_ACCEPTED)
def lanzar(
    sesion: SesionActual, apuntador: ApuntadorActual, solicitud: SolicitudUnion
) -> RespuestaLanzamientoTarea:
    """Pone en cola la unión y devuelve el identificador para seguirla."""
    _al_menos_dos(sesion)
    ranuras = list(sesion.union.archivos)
    nombres = [sesion.archivo(ranura).nombre_mostrado for ranura in ranuras]
    huella = _huella(sesion)

    def trabajo(informar: Callable[[str, int, int], None]) -> ResultadoUnion:
        # Si mientras esperaba en cola se quitó, añadió o reordenó un archivo,
        # lo que se pidió ya no es lo que hay.
        if _huella(sesion) != huella:
            raise ResultadoCaducado(
                "Los archivos cambiaron mientras la unión esperaba: vuelva a unir."
            )
        datos = []
        for numero, ranura in enumerate(ranuras):
            informar("leyendo", numero, len(ranuras))
            datos.append(_leer(sesion, ranura))
        resultado = unir(
            datos, nombres, _plan(nombres, datos), solicitud.con_origen, progreso=informar
        )
        resultado.huella = huella
        return resultado

    def cifras(resultado: ResultadoUnion) -> dict[str, object]:
        return {"filas": resultado.datos.height, "columnas": resultado.datos.width}

    tarea = lanzar_trabajo(
        apuntador,
        sesion,
        trabajo,
        "unión",
        trabajo="unir",
        detalle=nombres_para_apunte(nombres),
        cifras=cifras,
        # Medido: 10 archivos, 100 000 filas, 0,07 s (rendimiento.md, cifras de referencia).
        peso=LIGERO,
    )
    registro.info("unión encolada: %d archivos", len(ranuras))
    return RespuestaLanzamientoTarea(id_tarea=tarea.identificador, estado=tarea.estado)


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


def _resultado(sesion: Sesion, id_tarea: str) -> ResultadoUnion:
    resultado = _terminada(sesion, id_tarea, "La unión").resultado
    # Las uniones y las copias con formato comparten el almacén de tareas.
    if not isinstance(resultado, ResultadoUnion):
        raise RecursoNoEncontrado("La unión solicitada no existe en esta sesión.")
    if resultado.huella != _huella(sesion):
        raise ResultadoCaducado("Los archivos cambiaron desde la unión: vuelva a unir.")
    return resultado


@router.delete("/{id_tarea}", status_code=status.HTTP_204_NO_CONTENT)
def cancelar(sesion: SesionActual, id_tarea: str) -> None:
    registro_tareas.cancelar(sesion.tareas, id_tarea)


@router.get("/{id_tarea}/progreso", response_model=Progreso)
def progreso(sesion: SesionActual, id_tarea: str) -> Progreso:
    return _progreso(registro_tareas.obtener(sesion.tareas, id_tarea))


@router.get("/{id_tarea}/resumen", response_model=ResumenUnion)
def resumen(sesion: SesionActual, id_tarea: str) -> ResumenUnion:
    resultado = _resultado(sesion, id_tarea)
    nombres = resultado.nombres
    return ResumenUnion(
        archivos=[
            FilasArchivo(nombre=nombre, filas=filas)
            for nombre, filas in zip(nombres, resultado.filas_por_archivo, strict=True)
        ],
        filas=resultado.datos.height,
        columnas=resultado.datos.width,
        faltan=[
            FaltaColumna(columna=columna, faltan_en=[nombres[i] for i in indices])
            for columna, indices in resultado.plan.faltan.items()
        ],
        convertidas=[
            ConvertidaATexto(columna=columna.nombre, motivo=columna.motivo or "")
            for columna in resultado.plan.columnas
            if columna.convertida_a_texto
        ],
        chocan=[
            ChoqueColumnas(archivo=nombres[indice], columnas=columnas)
            for indice, columnas in resultado.plan.chocan
        ],
        admite_formato=_admite_formato(sesion),
        segundos=round(resultado.segundos, 3),
    )


@router.post("/{id_tarea}/vista_previa", response_model=RespuestaVistaPrevia)
def vista_previa(
    sesion: SesionActual, id_tarea: str, solicitud: SolicitudVistaPreviaUnion
) -> RespuestaVistaPrevia:
    """Un trozo del archivo unido, con la columna de origen delante."""
    resultado = _resultado(sesion, id_tarea)
    datos = resultado.datos
    if resultado.nombre_origen is not None:
        datos = datos.select(resultado.nombre_origen, pl.exclude(resultado.nombre_origen))
    trozo = datos.slice(solicitud.desplazamiento, solicitud.limite)
    return RespuestaVistaPrevia(
        columnas=list(trozo.columns),
        filas=[
            [None if valor is None else str(valor) for valor in fila] for fila in trozo.iter_rows()
        ],
        total=datos.height,
    )


def _base(sesion: Sesion) -> str:
    primero = sesion.archivo(sesion.union.archivos[0])
    return Path(primero.nombre_mostrado).stem[:60] or "union"


@router.post(
    "/{id_tarea}/salida",
    response_model=RespuestaLanzamientoTarea,
    status_code=status.HTTP_202_ACCEPTED,
)
def salida(
    sesion: SesionActual,
    apuntador: ApuntadorActual,
    id_tarea: str,
    solicitud: SolicitudSalidaUnion,
) -> RespuestaLanzamientoTarea:
    """Pone en cola sólo los datos, en .xlsx o .csv (véase ``rutas/generacion.py``)."""
    resultado = _resultado(sesion, id_tarea)
    celdas = resultado.datos.height * resultado.datos.width

    def generar(destino: Path) -> int:
        escribir(resultado.datos, destino, solicitud.formato, max_filas=ajustes.max_filas_excel)
        return resultado.datos.height

    return lanzar_generacion(
        apuntador,
        sesion,
        generar,
        nombre=f"{_base(sesion)}_unido.{solicitud.formato}",
        extension=f".{solicitud.formato}",
        trabajo="unir",
        detalle={**nombres_para_apunte(resultado.nombres), "formato": solicitud.formato},
        huella=lambda: _huella(sesion),
        mensaje_caducado=(
            "Los archivos cambiaron mientras se preparaba la descarga: vuelva a unir."
        ),
        peso=peso_descarga(solicitud.formato, celdas),
        cifra=celdas,
    )


@router.get("/{id_tarea}/salida/{id_generacion}/progreso", response_model=Progreso)
def progreso_salida(sesion: SesionActual, id_generacion: str) -> Progreso:
    return progreso_generacion(sesion, id_generacion, "unir")


@router.get("/{id_tarea}/salida/{id_generacion}/resultado", response_model=RespuestaSalida)
def resultado_salida(sesion: SesionActual, id_generacion: str) -> RespuestaSalida:
    """Los datos ya generados, listos para descargar por /descargas/{id_generacion}."""
    return resultado_generacion(sesion, id_generacion, "unir")


@router.post(
    "/{id_tarea}/formato",
    response_model=RespuestaLanzamientoTarea,
    status_code=status.HTTP_202_ACCEPTED,
)
def con_formato(
    sesion: SesionActual, apuntador: ApuntadorActual, id_tarea: str
) -> RespuestaLanzamientoTarea:
    """Pone en cola la copia del primer libro con las filas de todos.

    En segundo plano porque openpyxl tarda: medido, 100 000 filas por 10
    columnas, unos 10 s.
    """
    resultado = _resultado(sesion, id_tarea)
    if not _admite_formato(sesion):
        raise ConfiguracionInvalida(_MENSAJE_FORMATO)
    filas, columnas = resultado.datos.shape
    if filas > ajustes.max_filas_excel:
        raise DemasiadasFilas(
            f"El archivo unido tiene {filas:,} filas y Excel admite como máximo "
            f"{ajustes.max_filas_excel:,}. Descárguelo en CSV.".replace(",", " ")
        )
    primero = sesion.archivo(sesion.union.archivos[0])
    # openpyxl guarda cada celda en memoria: un archivo enorme agotaría el
    # servidor, que es uno para todas las sesiones. Cuenta lo que se escribe (todas
    # las filas unidas) y, además, el primer libro entero, que openpyxl carga con
    # todas sus hojas (su hoja de datos cuenta dos veces: es una cota).
    estimado = estimar_libro(
        sesion.ruta_origen(primero.ranura, primero.extension), primero.hoja_activa
    )
    copia = CeldasDeCopia(
        filas * columnas,
        None
        if estimado is None
        else EstimacionLibro(
            filas * columnas + estimado.total,
            estimado.otras_hojas,
            estimado.estructura_excesiva,
        ),
    )
    comprobar_tope_copia(
        copia,
        "El archivo unido",
        "copiarlo con el formato del primero",
        "Descárguelo sólo con los datos.",
    )
    celdas = copia.cifra
    nombre = f"{_base(sesion)}_unido_formato.xlsx"

    def trabajo(informar: Callable[[str, int, int], None]) -> _ConFormato:
        destino = sesion.ruta_descarga(secrets.token_urlsafe(12), ".xlsx")
        escribir_union_con_formato(
            sesion.ruta_origen(primero.ranura, primero.extension),
            primero.hoja_activa or "",
            primero.nombres_columnas,
            resultado.filas_por_archivo[0],
            resultado,
            destino,
            progreso=informar,
            fila_cabecera=primero.fila_cabecera,
        )
        return _ConFormato(
            ruta=destino,
            nombre=nombre,
            bytes=destino.stat().st_size,
            aviso=aviso_de_dibujos(sesion.ruta_origen(primero.ranura, primero.extension)),
        )

    # «formato» distingue la copia con formato de la unión de datos en el registro.
    tarea = lanzar_trabajo(
        apuntador,
        sesion,
        trabajo,
        "unión con formato",
        trabajo="unir",
        detalle={
            **nombres_para_apunte(resultado.nombres),
            "formato": "con_formato",
            "filas": filas,
        },
        # El libro que sale: todas las filas unidas con todas sus columnas.
        peso=peso_openpyxl(celdas),
        cifra=celdas,
        exclusiva=es_exclusiva(celdas),
    )
    registro.info("unión con formato encolada: %d filas", resultado.datos.height)
    return RespuestaLanzamientoTarea(id_tarea=tarea.identificador, estado=tarea.estado)


@router.get("/formato/{id_tarea}/progreso", response_model=Progreso)
def progreso_formato(sesion: SesionActual, id_tarea: str) -> Progreso:
    return _progreso(registro_tareas.obtener(sesion.tareas, id_tarea))


@router.get("/formato/{id_tarea}/resultado", response_model=RespuestaSalida)
def resultado_formato(sesion: SesionActual, id_tarea: str) -> RespuestaSalida:
    """La copia con formato ya generada, lista para descargar por /descargas/{id}."""
    generado = _terminada(sesion, id_tarea, "La unión con formato").resultado
    if not isinstance(generado, _ConFormato):
        raise RecursoNoEncontrado("La unión con formato solicitada no existe en esta sesión.")
    if not generado.ruta.exists():
        raise RecursoNoEncontrado(
            "El archivo unido ya se descargó y se borró del servidor. Vuelva a generarlo."
        )
    sesion.descargas[id_tarea] = Descarga(
        ruta=generado.ruta, nombre=generado.nombre, bytes=generado.bytes, trabajo="unir"
    )
    return RespuestaSalida(
        id_descarga=id_tarea,
        nombre_archivo=generado.nombre,
        bytes=generado.bytes,
        filas=0,
        segundos=0,
        aviso=generado.aviso,
    )

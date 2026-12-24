"""«Limpiar columnas»: elegir columnas, ver qué cambiaría y descargar la copia limpia.

El archivo se sube a la ranura ``a`` de la sesión propia de la tarea con el
endpoint de siempre. Nada de aquí escribe sobre el archivo subido: el resultado
es siempre una copia nueva.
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
    ConfiguracionInvalida,
    ErrorAplicacion,
    RecursoNoEncontrado,
    ResultadoCaducado,
    TareaNoTerminada,
)
from modelos.cruce import Progreso, RespuestaLanzamientoTarea
from modelos.limpieza import (
    ColumnaLimpiable,
    EjemploLimpieza,
    RespuestaColumnasLimpieza,
    RespuestaResultadoLimpieza,
    RespuestaVistaPreviaLimpieza,
    ResumenColumnaSalida,
    SolicitudLimpieza,
)
from rutas.dependencias import ApuntadorActual, SesionActual, lanzar_trabajo
from servicios.escritura_base import escribir_limpieza
from servicios.generacion_salida import escribir_csv_limpio, escribir_xlsx
from servicios.imagenes import aviso_de_dibujos
from servicios.limpieza import (
    ColumnaALimpiar,
    OpcionesLimpieza,
    ResultadoLimpieza,
    limpiar,
    motivo_no_limpiable,
)
from servicios.peso import (
    LIGERO,
    CeldasDeCopia,
    celdas_de_la_copia,
    celdas_del_archivo,
    comprobar_tope_copia,
    es_exclusiva,
    peso_openpyxl,
    peso_xlsx,
)
from servicios.sesiones import ArchivoSesion, Descarga, Sesion
from servicios.tareas import ESTADO_COMPLETADO, ESTADO_ERROR, Peso, Tarea, registro_tareas

registro = logging.getLogger("cruce_fuzzy.limpieza")
router = APIRouter(prefix="/sesion/{id_sesion}/limpieza", tags=["limpieza"])

RANURA = "a"


@dataclass(frozen=True)
class _Limpiado:
    """Lo que deja una tarea terminada: el archivo y las cifras de la escritura."""

    ruta: Path
    nombre: str
    bytes: int
    escritas: int
    con_formula: int
    no_coinciden: int
    # Qué había en la ranura cuando se lanzó (véase ``_huella``).
    huella: tuple[object, ...]
    aviso: str | None = None


def _huella(sesion: Sesion) -> tuple[object, ...]:
    """Qué archivo hay ahora en la ranura. El Parquet se reescribe con cada
    subida o cambio de hoja, así que su fecha y su tamaño delatan un cambio."""
    datos = sesion.ruta_parquet(RANURA).stat()
    return (datos.st_mtime_ns, datos.st_size)


def _opciones(columnas: SolicitudLimpieza) -> list[ColumnaALimpiar]:
    return [
        ColumnaALimpiar(
            nombre=columna.nombre,
            opciones=OpcionesLimpieza(
                espacios=columna.espacios,
                mayusculas=columna.mayusculas,
                quitar_acentos=columna.quitar_acentos,
                conservar_enie=columna.conservar_enie,
            ),
        )
        for columna in columnas.columnas
    ]


def _validar(sesion: Sesion, pedidas: list[ColumnaALimpiar]) -> None:
    """Comprueba la petición contra el esquema del archivo, sin leer ningún dato.

    Se hace con ``limpiar`` sobre un marco vacío con las mismas columnas y tipos:
    así hay una sola fuente de las reglas y de sus mensajes, y un error sale al
    lanzar, no a mitad de la tarea. Aquí también el tope de columnas y las
    repetidas, para que el mensaje diga qué pasó (el de pydantic es genérico).
    """
    if len(pedidas) > ajustes.max_columnas_limpieza:
        raise ConfiguracionInvalida(
            f"Se pueden limpiar como máximo {ajustes.max_columnas_limpieza} columnas a la vez "
            f"y se eligieron {len(pedidas)}. Quite algunas y limpie el resto en otra pasada."
        )
    vistas: set[str] = set()
    for pedida in pedidas:
        if pedida.nombre in vistas:
            raise ConfiguracionInvalida(
                f"La columna «{pedida.nombre}» está elegida más de una vez."
            )
        vistas.add(pedida.nombre)
    esquema = pl.read_parquet_schema(sesion.ruta_parquet(RANURA))
    limpiar(pl.DataFrame(schema=esquema), pedidas)


def _leer(sesion: Sesion, pedidas: list[ColumnaALimpiar], todo: bool = False) -> pl.DataFrame:
    """Sólo las columnas a limpiar, salvo que haga falta el archivo entero."""
    columnas = None if todo else [columna.nombre for columna in pedidas]
    return pl.read_parquet(sesion.ruta_parquet(RANURA), columns=columnas)


def _desde_excel(archivo: ArchivoSesion) -> bool:
    """En un Excel, «true»/«false» son los booleanos del libro; en un CSV, texto."""
    return archivo.extension != ".csv"


def _extension_salida(archivo: ArchivoSesion) -> str:
    """El .xls antiguo no se puede reescribir con su formato: sale como .xlsx."""
    return ".xlsx" if archivo.extension == ".xls" else archivo.extension


@router.get("/columnas", response_model=RespuestaColumnasLimpieza)
def columnas(sesion: SesionActual) -> RespuestaColumnasLimpieza:
    """Qué columnas del archivo se pueden limpiar y, si no, por qué."""
    archivo = sesion.archivo(RANURA)
    esquema = pl.read_parquet_schema(sesion.ruta_parquet(RANURA))
    return RespuestaColumnasLimpieza(
        columnas=[
            ColumnaLimpiable(
                nombre=nombre,
                limpiable=(motivo := motivo_no_limpiable(tipo)) is None,
                motivo=motivo,
            )
            for nombre, tipo in esquema.items()
        ],
        sale_sin_formato=archivo.extension == ".xls",
    )


@router.post("/vista_previa", response_model=RespuestaVistaPreviaLimpieza)
async def vista_previa(
    sesion: SesionActual, solicitud: SolicitudLimpieza
) -> RespuestaVistaPreviaLimpieza:
    """Cuántas celdas cambiarían en cada columna, con algunos ejemplos."""
    archivo = sesion.archivo(RANURA)
    pedidas = _opciones(solicitud)

    def calcular() -> ResultadoLimpieza:
        _validar(sesion, pedidas)
        return limpiar(_leer(sesion, pedidas), pedidas, desde_excel=_desde_excel(archivo))

    resultado = await asyncio.to_thread(calcular)
    return RespuestaVistaPreviaLimpieza(
        columnas=[
            ResumenColumnaSalida(
                nombre=resumen.nombre,
                cambian=resumen.cambian,
                quedan_vacias=resumen.quedan_vacias,
                ejemplos=[
                    EjemploLimpieza(antes=antes, despues=despues)
                    for antes, despues in resumen.ejemplos
                ],
            )
            for resumen in resultado.columnas
        ],
        total_cambian=resultado.cambios.height,
    )


def _copia_con_openpyxl(archivo: ArchivoSesion, solicitud: SolicitudLimpieza) -> bool:
    """Sólo un .xlsx con su formato se copia con openpyxl; lo demás, con polars."""
    return archivo.extension == ".xlsx" and solicitud.formato == "copia"


def _solo_datos(archivo: ArchivoSesion, solicitud: SolicitudLimpieza) -> bool:
    """Sale un .xlsx sólo con los datos: un .xls siempre, un .xlsx si se pide."""
    return archivo.extension == ".xls" or (
        archivo.extension == ".xlsx" and solicitud.formato == "datos"
    )


def _peso(archivo: ArchivoSesion, copia: CeldasDeCopia | None) -> tuple[Peso, int | None]:
    """La cola de la limpieza, por lo que escribe (spec de las dos colas, §4).

    El cálculo y la salida ``.csv`` son siempre ligeros; la copia de un ``.xlsx`` se
    escribe con openpyxl celda a celda (``copia``: por la hoja y el libro entero, que
    openpyxl carga), y un ``.xlsx`` de datos (de un ``.xls`` o pedido así) con
    polars, por las celdas de la hoja leída (filas × columnas).
    """
    if archivo.extension == ".csv":
        return LIGERO, None
    if copia is not None:
        return peso_openpyxl(copia.cifra), copia.cifra
    celdas = celdas_del_archivo(archivo)
    return peso_xlsx(celdas), celdas


@router.post("", response_model=RespuestaLanzamientoTarea, status_code=status.HTTP_202_ACCEPTED)
async def lanzar(
    sesion: SesionActual, apuntador: ApuntadorActual, solicitud: SolicitudLimpieza
) -> RespuestaLanzamientoTarea:
    """Pone en cola la limpieza y devuelve el identificador para seguirla."""
    archivo = sesion.archivo(RANURA)
    pedidas = _opciones(solicitud)
    await asyncio.to_thread(_validar, sesion, pedidas)
    con_openpyxl = _copia_con_openpyxl(archivo, solicitud)
    solo_datos = _solo_datos(archivo, solicitud)
    # openpyxl abre el libro entero: cuentan también las otras hojas.
    copia = (
        celdas_de_la_copia(archivo, sesion.ruta_origen(RANURA, archivo.extension))
        if con_openpyxl
        else None
    )
    peso, celdas = _peso(archivo, copia)
    if copia is not None:
        # Antes de apuntar y de encolar: el rechazo no deja apunte ni tarea.
        comprobar_tope_copia(
            copia,
            "El archivo",
            "limpiarlo conservando el formato",
            "Descárguelo sólo con los datos (sin el formato original).",
        )
    huella = _huella(sesion)
    extension = _extension_salida(archivo)
    base = Path(archivo.nombre_mostrado).stem[:60] or "archivo"
    # Los datos de un .xlsx, con otro nombre que su copia con formato: quien baje los
    # dos los distingue. Un .xls sigue con el de siempre (no tiene copia con formato).
    sufijo = "_limpio_datos" if archivo.extension == ".xlsx" and solo_datos else "_limpio"
    nombre = f"{base}{sufijo}{extension}"

    def trabajo(informar: Callable[[str, int, int], None]) -> _Limpiado:
        # Si mientras esperaba en cola se volvió a subir el archivo, lo que se
        # pidió ya no es lo que hay.
        if _huella(sesion) != huella:
            raise ResultadoCaducado(
                "El archivo cambió mientras la limpieza esperaba: vuelva a revisarla."
            )
        informar("calculando", 0, 1)
        todos = _leer(sesion, pedidas, todo=solo_datos)
        resultado = limpiar(todos, pedidas, desde_excel=_desde_excel(archivo))
        destino = sesion.ruta_descarga(secrets.token_urlsafe(12), extension)
        escritas, con_formula, no_coinciden = resultado.cambios.height, 0, 0

        if con_openpyxl:
            try:
                escrito = escribir_limpieza(
                    sesion.ruta_origen(RANURA, archivo.extension),
                    archivo.hoja_activa or "",
                    archivo.nombres_columnas,
                    resultado.cambios,
                    destino,
                    progreso=informar,
                    fila_cabecera=archivo.fila_cabecera,
                )
            except BaseException:
                # Si guardar falla a medias, sin archivo huérfano.
                destino.unlink(missing_ok=True)
                raise
            escritas, con_formula, no_coinciden = (
                escrito.escritas,
                escrito.con_formula,
                escrito.no_coinciden,
            )
        elif archivo.extension == ".csv":
            informar("escribiendo", 0, 1)
            try:
                escribir_csv_limpio(
                    sesion.ruta_origen(RANURA, archivo.extension),
                    archivo.codificacion or "utf-8",
                    archivo.delimitador or ",",
                    archivo.nombres_columnas,
                    resultado.limpias,
                    destino,
                    fila_cabecera=archivo.fila_cabecera,
                )
                informar("escribiendo", 1, 1)
            except BaseException:
                # Cancelada tras escribir o falla a medias: sin archivo huérfano.
                destino.unlink(missing_ok=True)
                raise
        else:
            # .xls, o un .xlsx pedido así: sólo los datos, con las columnas limpias
            # en su sitio. El escape de fórmulas lo aplica la escritura del .xlsx.
            informar("escribiendo", 0, 1)
            datos = todos.with_columns(resultado.limpias.get_columns())
            try:
                escribir_xlsx(
                    datos,
                    destino,
                    nombre_hoja=(archivo.hoja_activa or "Datos")[:31],
                    max_filas=ajustes.max_filas_excel,
                )
                informar("escribiendo", 1, 1)
            except BaseException:
                destino.unlink(missing_ok=True)
                raise

        return _Limpiado(
            ruta=destino,
            nombre=nombre,
            bytes=destino.stat().st_size,
            escritas=escritas,
            con_formula=con_formula,
            no_coinciden=no_coinciden,
            huella=huella,
            aviso=(
                aviso_de_dibujos(sesion.ruta_origen(RANURA, archivo.extension))
                if con_openpyxl
                else None
            ),
        )

    def cifras(generado: _Limpiado) -> dict[str, object]:
        return {"filas": archivo.filas, "celdas": generado.escritas}

    # Cuántas columnas se limpian, nunca cuáles.
    tarea = await asyncio.to_thread(
        lanzar_trabajo,
        apuntador,
        sesion,
        trabajo,
        "limpieza",
        trabajo="limpiar",
        detalle={
            "archivos": [archivo.nombre_mostrado],
            "columnas": len(pedidas),
            # «xlsx_datos»: un .xlsx del que se pidió sólo los datos.
            "formato": "xlsx_datos"
            if archivo.extension == ".xlsx" and solo_datos
            else extension.lstrip("."),
        },
        cifras=cifras,
        peso=peso,
        cifra=celdas,
        # Sólo la copia del .xlsx usa openpyxl; los datos salen con polars.
        exclusiva=con_openpyxl and es_exclusiva(celdas),
    )
    registro.info(
        "limpieza encolada: %d filas, %d columnas, formato %s",
        archivo.filas,
        len(pedidas),
        archivo.extension,
    )
    return RespuestaLanzamientoTarea(id_tarea=tarea.identificador, estado=tarea.estado)


@router.delete("/{id_tarea}", status_code=status.HTTP_204_NO_CONTENT)
def cancelar(sesion: SesionActual, id_tarea: str) -> None:
    """Pide parar la limpieza. Se detiene en el siguiente aviso de progreso."""
    registro_tareas.cancelar(sesion.tareas, id_tarea)
    registro.info("cancelación de limpieza solicitada")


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


@router.get("/{id_tarea}/resultado", response_model=RespuestaResultadoLimpieza)
def resultado(sesion: SesionActual, id_tarea: str) -> RespuestaResultadoLimpieza:
    """El archivo ya limpio, listo para descargar por ``/descargas/{id}``."""
    tarea = registro_tareas.obtener(sesion.tareas, id_tarea)
    if tarea.estado == ESTADO_ERROR:
        raise ErrorAplicacion(tarea.mensaje_error or "La limpieza terminó con un error.")
    if tarea.estado != ESTADO_COMPLETADO:
        raise TareaNoTerminada("La limpieza todavía se está ejecutando.")
    generado = tarea.resultado
    # Las tareas de la sesión comparten almacén: un id de otra clase no puede
    # acabar en un error interno.
    if not isinstance(generado, _Limpiado):
        raise RecursoNoEncontrado("La limpieza solicitada no existe en esta sesión.")
    if generado.huella != _huella(sesion):
        raise ResultadoCaducado("El archivo cambió desde la limpieza: vuelva a revisarla.")
    if not generado.ruta.exists():
        raise RecursoNoEncontrado(
            "El archivo limpio ya se descargó y se borró del servidor. Vuelva a generarlo."
        )
    sesion.descargas[id_tarea] = Descarga(
        ruta=generado.ruta, nombre=generado.nombre, bytes=generado.bytes, trabajo="limpiar"
    )
    return RespuestaResultadoLimpieza(
        id_descarga=id_tarea,
        nombre_archivo=generado.nombre,
        bytes=generado.bytes,
        filas=sesion.archivo(RANURA).filas,
        segundos=round(tarea.segundos_transcurridos, 2),
        escritas=generado.escritas,
        con_formula=generado.con_formula,
        no_coinciden=generado.no_coinciden,
        aviso=generado.aviso,
    )

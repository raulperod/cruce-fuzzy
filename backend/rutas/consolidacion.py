"""Consolidación: archivo base persistente y archivos devueltos.

El archivo base se sube una vez y se queda en la sesión. Cada ronda de
actualización lo modifica **en el sitio**: el `.xlsx` del directorio de sesión
es siempre la versión vigente, así que la siguiente ronda parte de la anterior
y el formato se arrastra sin perderse.
"""

from __future__ import annotations

import asyncio
import copy
import datetime as dt
import hashlib
import logging
import os
import secrets
import shutil
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

import polars as pl
from fastapi import APIRouter, File, Form, UploadFile, status

from config import ajustes
from errores import (
    ArchivoNoGuardado,
    ColumnaInexistente,
    ConfiguracionInvalida,
    ConsolidacionEnCurso,
    ErrorAplicacion,
    RecursoNoEncontrado,
    ResultadoCaducado,
    TareaCancelada,
    TareaNoTerminada,
)
from modelos.archivos import InfoArchivo, RespuestaPrimerasFilas, SolicitudHoja, TrabajoBase
from modelos.consolidacion import (
    AlternativaSalida,
    CambioSalida,
    DetalleIncidenciaSalida,
    EntradaBitacora,
    EstadoConsolidacionSalida,
    GrupoPrevio,
    GrupoSalida,
    IncidenciaSalida,
    PaginaCambios,
    RespuestaLanzamientoSeparar,
    RespuestaPreviaSeparar,
    RespuestaSeparar,
    ResultadoAplicacion,
    ResumenInforme,
    SolicitudAplicar,
    SolicitudDescargaBase,
    SolicitudInforme,
    SolicitudPagina,
    SolicitudSeparar,
)
from modelos.cruce import Progreso, RespuestaLanzamientoTarea
from modelos.reglas import OpcionesReglas
from modelos.salida import RespuestaSalida
from rutas.archivos import (
    a_modelo,
    publicar_subida,
    releer,
    responder_primeras_filas,
    retirar_archivo,
    subir_provisional,
)
from rutas.dependencias import (
    Apuntador,
    ApuntadorActual,
    SesionActual,
    lanzar_trabajo,
    nombres_para_apunte,
)
from rutas.generacion import (
    lanzar_generacion,
    progreso_generacion,
    resultado_generacion,
    tomar_huella,
)
from servicios.consolidacion import (
    TIPO_CONFLICTO,
    Aportacion,
    Cambio,
    Informe,
    OpcionesClave,
    OpcionesConsolidacion,
    ParejaColumnas,
    agrupar_por_columnas,
    aplicar,
    calcular_informe,
    resolver_conflicto,
    seleccionar,
)
from servicios.escritura_base import (
    ArchivoGenerado,
    escribir_base_actualizada,
    nombre_para_zip,
    separar_por_columna,
)
from servicios.escritura_reglas import NOMBRE_BASE_HOJA_LISTAS, posiciones_de_captura
from servicios.generacion_salida import escribir_xlsx
from servicios.imagenes import AVISO_DIBUJOS, aviso_de_dibujos, dibujos_que_se_pierden
from servicios.lectura_archivos import describir_columnas, guardar_parquet, vista_previa
from servicios.peso import (
    LIGERO,
    celdas_de_la_copia,
    celdas_del_archivo,
    comprobar_tope_copia,
    es_exclusiva,
    peso_openpyxl,
    peso_xlsx,
)
from servicios.reglas_validacion import PlanReglas, planificar
from servicios.sesiones import CopiaAnterior, Descarga, Sesion
from servicios.tareas import ESTADO_COMPLETADO, ESTADO_ERROR, registro_tareas

registro = logging.getLogger("cruce_fuzzy.consolidacion")
router = APIRouter(prefix="/sesion/{id_sesion}/consolidacion", tags=["consolidación"])

RANURA_BASE = "base"


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------


def _base(sesion: Sesion) -> Any:
    if RANURA_BASE not in sesion.archivos:
        raise RecursoNoEncontrado("Todavía no se ha cargado el archivo base.")
    return sesion.archivos[RANURA_BASE]


def _informe(sesion: Sesion) -> Informe:
    informe = sesion.consolidacion.informe
    if informe is None:
        raise RecursoNoEncontrado(
            "Todavía no se ha calculado el informe de cambios. Elija las columnas primero."
        )
    return informe


def _leer_base(sesion: Sesion) -> pl.DataFrame:
    return pl.read_parquet(sesion.ruta_parquet(RANURA_BASE))


def _aportaciones(sesion: Sesion, columna_clave: str, ranuras: list[str]) -> list[Aportacion]:
    aportaciones = []
    for ranura in ranuras:
        info = sesion.archivos[ranura]
        aportaciones.append(
            Aportacion(
                nombre=info.nombre_mostrado,
                datos=pl.read_parquet(sesion.ruta_parquet(ranura)),
                columna_clave=columna_clave,
                ranura=ranura,
            )
        )
    return aportaciones


def _a_salida(
    cambio: Cambio, decisiones: dict[str, dict[str, Any]], fila_cabecera: int
) -> CambioSalida:
    anterior = decisiones.get(cambio.identificador)
    return CambioSalida(
        decidido_en_version=anterior["version"] if anterior else None,
        decision_anterior=anterior["decision"] if anterior else None,
        identificador=cambio.identificador,
        # Se muestra el número de fila tal y como se ve en Excel.
        fila_excel=cambio.fila_base + fila_cabecera + 1,
        clave=cambio.clave,
        columna=cambio.columna,
        valor_actual=cambio.valor_actual,
        valor_nuevo=cambio.valor_nuevo,
        tipo=cambio.tipo,
        origen=cambio.origen,
        alternativas=[
            AlternativaSalida(origen=a.origen, valor=a.valor) for a in cambio.alternativas
        ],
    )


def _estado(sesion: Sesion) -> EstadoConsolidacionSalida:
    estado = sesion.consolidacion
    return EstadoConsolidacionSalida(
        base=a_modelo(sesion.archivos[RANURA_BASE]) if RANURA_BASE in sesion.archivos else None,
        aportaciones=[a_modelo(sesion.archivos[r]) for r in estado.aportaciones],
        version=estado.version,
        hay_informe=estado.informe is not None,
        bitacora=[EntradaBitacora(**entrada) for entrada in estado.bitacora],
        se_puede_deshacer=estado.copia_anterior is not None,
    )


def _olvidar_aportaciones(sesion: Sesion) -> None:
    """Saca de la sesión todos los devueltos de la ronda y borra sus archivos.

    La lista se vacía bajo ``estado.cerrojo``: la llaman el hilo de deshacer y la carga
    de otro base, y una subida añade desde el bucle de eventos (``subir_aportacion``).
    Los archivos se borran después, sin el cerrojo.
    """
    estado = sesion.consolidacion
    with estado.cerrojo:
        ranuras = list(estado.aportaciones)
        quitados = [(ranura, sesion.archivos.pop(ranura, None)) for ranura in ranuras]
        estado.aportaciones.clear()
        estado.huellas_ronda.clear()
        estado.informe = None
    for ranura, info in quitados:
        if info is not None:
            sesion.ruta_origen(ranura, info.extension).unlink(missing_ok=True)
            sesion.ruta_parquet(ranura).unlink(missing_ok=True)


# --- Copia para deshacer -----------------------------------------------------
#
# Antes de aplicar se copia el base de la sesión (su Parquet y su .xlsx) y se
# apartan los archivos devueltos, en vez de borrarlos. Deshacer devuelve todo a
# ese punto, con los mismos archivos devueltos cargados, para poder corregir la
# selección y volver a aplicar sin subir nada otra vez.


def _rutas_copia(sesion: Sesion, extension: str) -> tuple[Path, Path]:
    return (
        sesion.directorio / "anterior_base.parquet",
        sesion.directorio / f"anterior_base{extension}",
    )


def _guardar_copia_anterior(sesion: Sesion, info_base: Any, ranuras: list[str]) -> None:
    _descartar_copia_anterior(sesion)
    parquet, origen = _rutas_copia(sesion, info_base.extension)
    shutil.copy2(sesion.ruta_parquet(RANURA_BASE), parquet)
    shutil.copy2(sesion.ruta_origen(RANURA_BASE, info_base.extension), origen)
    estado = sesion.consolidacion
    estado.copia_anterior = CopiaAnterior(
        version=estado.version,
        info_base=copy.deepcopy(info_base),
        extension=info_base.extension,
        aportaciones=[(ranura, sesion.archivos[ranura]) for ranura in ranuras],
        decisiones=copy.deepcopy(estado.decisiones),
        huellas=dict(estado.huellas),
        huellas_ronda={r: h for r, h in estado.huellas_ronda.items() if r in ranuras},
    )


def _restaurar_base_de_la_copia(sesion: Sesion, copia: CopiaAnterior) -> None:
    parquet, origen = _rutas_copia(sesion, copia.extension)
    os.replace(parquet, sesion.ruta_parquet(RANURA_BASE))
    os.replace(origen, sesion.ruta_origen(RANURA_BASE, copia.extension))
    sesion.archivos[RANURA_BASE] = copia.info_base


def _descartar_copia_anterior(sesion: Sesion) -> None:
    """Borra la copia y los archivos devueltos que sólo seguían por ella."""
    copia = sesion.consolidacion.copia_anterior
    if copia is None:
        return
    for ruta in _rutas_copia(sesion, copia.extension):
        ruta.unlink(missing_ok=True)
    for ranura, info in copia.aportaciones:
        if ranura not in sesion.consolidacion.aportaciones:
            sesion.ruta_origen(ranura, info.extension).unlink(missing_ok=True)
            sesion.ruta_parquet(ranura).unlink(missing_ok=True)
    sesion.consolidacion.copia_anterior = None


def _apartar_aportaciones(sesion: Sesion, ranuras: list[str]) -> None:
    """Tras aplicar, los devueltos de ``ranuras`` salen de la ronda pero no del disco:
    son parte de la copia para deshacer.

    Sólo ésos, los que había al lanzar la aplicación: uno subido mientras se aplicaba
    (aplicar va en un hilo) no entró en el informe y se queda para la ronda siguiente.

    Bajo ``estado.cerrojo``, como el ``append`` de ``subir_aportacion``: la lista se lee
    y se reescribe, y un devuelto añadido entre las dos cosas desaparecía de la ronda.
    """
    estado = sesion.consolidacion
    with estado.cerrojo:
        for ranura in ranuras:
            sesion.archivos.pop(ranura, None)
        estado.aportaciones[:] = [r for r in estado.aportaciones if r not in ranuras]
        estado.informe = None


# --- Una operación sobre el base cada vez ---------------------------------------
#
# Aplicar, deshacer, cargar otro base o cambiar su hoja cambian el base, la copia para
# deshacer y los devueltos de la ronda; calcular el informe lo lee. Dos a la vez (dos
# pestañas, un doble clic) se pisaban: quitar un devuelto a mitad de un aplicar daba un
# 500 y perdía la copia de la ronda anterior, y el informe podía leer un base a medio
# escribir.

_EN_CURSO = {
    "aplicar": "Se está aplicando la consolidación",
    "deshacer": "Se está deshaciendo la última actualización",
    "base": "Se está cargando otro archivo base",
    "hoja": "Se está cambiando la hoja del archivo base",
    "informe": "Se está calculando el informe de cambios",
    "devuelto": "Se está volviendo a leer un archivo devuelto",
}


def _rechazar_si_ocupada(sesion: Sesion, para: str = "") -> None:
    """409 si hay una operación sobre el base en curso. Con ``estado.cerrojo`` tomado."""
    en_curso = sesion.consolidacion.en_curso
    if en_curso is not None:
        raise ConsolidacionEnCurso(f"{_EN_CURSO[en_curso]}; espere a que termine{para}.")


_CAMBIAN_EL_BASE = ("deshacer", "base", "hoja")


def _rechazar_si_cambia_el_base(sesion: Sesion) -> None:
    """409 si lo que está en curso cambia el base bajo la subida de un devuelto. Con
    ``estado.cerrojo`` tomado.

    Deshacer y cargar otro base descartan los devueltos de la ronda; cambiar la hoja
    cambia las columnas del base contra las que se va a cruzar el devuelto."""
    if sesion.consolidacion.en_curso in _CAMBIAN_EL_BASE:
        _rechazar_si_ocupada(sesion, " para subir un archivo devuelto")


def _ocupar(sesion: Sesion, operacion: str) -> None:
    """Marca ``operacion`` en curso, o 409 si ya hay otra."""
    estado = sesion.consolidacion
    with estado.cerrojo:
        _rechazar_si_ocupada(sesion)
        estado.en_curso = operacion


def _liberar(sesion: Sesion, operacion: str) -> None:
    estado = sesion.consolidacion
    with estado.cerrojo:
        if estado.en_curso == operacion:
            estado.en_curso = None


# ---------------------------------------------------------------------------
# Estado y carga
# ---------------------------------------------------------------------------


@router.get("", response_model=EstadoConsolidacionSalida)
def estado(sesion: SesionActual) -> EstadoConsolidacionSalida:
    """Qué hay cargado ahora mismo, para poder retomar el trabajo."""
    return _estado(sesion)


@router.post("/base", response_model=InfoArchivo)
async def subir_base(
    sesion: SesionActual,
    apuntador: ApuntadorActual,
    archivo: Annotated[UploadFile, File(description="Archivo base .xlsx")],
    hoja: Annotated[str | None, Form()] = None,
    trabajo: Annotated[TrabajoBase | None, Form()] = None,
) -> InfoArchivo:
    """Carga el archivo base. Se queda en la sesión para todas las rondas.

    Se lee y se apunta antes de tocar nada: sin el apunte (503), o si no se puede
    leer, siguen el base de antes, sus devueltos, lo decidido y la copia para
    deshacer. ``trabajo`` lo envía la interfaz: la misma ranura sirve a consolidar
    y a «Separar un archivo».

    Con un aplicar o un deshacer en curso, 409 sin leer nada; y mientras se carga, son
    ellos los que esperan (``_ocupar``).
    """
    _ocupar(sesion, "base")
    try:
        info = await subir_provisional(sesion, apuntador, archivo, hoja, RANURA_BASE, trabajo or "")

        # Primero se pone en su sitio: si no se puede (``ArchivoNoGuardado``), sigue el
        # base de antes con su ronda entera, salvo que una doble falla vaciara la ranura:
        # entonces el informe de ese base tampoco sigue.
        try:
            await publicar_subida(sesion, apuntador, info, RANURA_BASE, trabajo or "")
        except ArchivoNoGuardado:
            if RANURA_BASE not in sesion.archivos:
                sesion.consolidacion.informe = None
            raise
        # Sólo ahora: un archivo base nuevo invalida todo lo anterior, deshacer incluido.
        _olvidar_aportaciones(sesion)
        _descartar_copia_anterior(sesion)
        sesion.consolidacion.decisiones.clear()
        sesion.consolidacion.huellas.clear()
        sesion.consolidacion.version = 0
        sesion.consolidacion.bitacora.clear()
    finally:
        _liberar(sesion, "base")

    if info.extension != ".xlsx":
        info.avisos = (
            *info.avisos,
            "El archivo base no es .xlsx: se podrá actualizar, pero la descarga será "
            "de datos sin formato.",
        )
    return a_modelo(info)


@router.post("/base/hoja", response_model=InfoArchivo)
async def cambiar_hoja_base(sesion: SesionActual, solicitud: SolicitudHoja) -> InfoArchivo:
    """Relee el archivo base tomando otra hoja del libro.

    Reescribe el Parquet del base y descarta la copia para deshacer: con otra operación
    sobre el base en curso, 409 (``_ocupar``).
    """
    _ocupar(sesion, "hoja")
    try:
        actual = _base(sesion)
        info = await asyncio.to_thread(releer, sesion, actual, solicitud)
        sesion.consolidacion.informe = None
        _descartar_copia_anterior(sesion)
    finally:
        _liberar(sesion, "hoja")
    return a_modelo(info)


@router.get("/base/primeras-filas", response_model=RespuestaPrimerasFilas)
def ver_primeras_filas_base(sesion: SesionActual) -> RespuestaPrimerasFilas:
    """Las primeras filas del base sin interpretar, para elegir la de los nombres."""
    return responder_primeras_filas(sesion, _base(sesion))


@router.post("/aportaciones", response_model=InfoArchivo)
async def subir_aportacion(
    sesion: SesionActual,
    apuntador: ApuntadorActual,
    archivo: Annotated[UploadFile, File(description="Archivo devuelto")],
    hoja: Annotated[str | None, Form()] = None,
) -> InfoArchivo:
    """Añade uno de los archivos devueltos. Se pueden añadir varios.

    Con un deshacer, la carga de otro base o un cambio de su hoja en curso, 409: los
    dos primeros descartan los devueltos de la ronda (uno subido a la vez respondía 200
    y luego desaparecía) y el tercero cambia el base contra el que se sube. Se mira al
    empezar y otra vez al añadirlo, bajo el cerrojo. Con un aplicar o un informe en
    curso sí se admite: aplicar sólo aparta los que leyó su informe, y el informe no se
    publica si la ronda cambió.
    """
    _base(sesion)
    with sesion.consolidacion.cerrojo:
        _rechazar_si_cambia_el_base(sesion)
    _comprobar_tope_devueltos(sesion)

    ranura = f"ap_{secrets.token_urlsafe(8)}"
    # Sin apunte (503) o si no se puede leer, no queda nada suyo en la sesión.
    info = await subir_provisional(
        sesion, apuntador, archivo, hoja, "devuelto", "consolidar", ranura
    )
    estado = sesion.consolidacion
    destino = sesion.ruta_origen(ranura, info.extension)

    # Mismo archivo otra vez: se avisa, no se impide. Puede ser a propósito (se
    # corrigió algo y se vuelve a subir), pero casi siempre es un despiste.
    try:
        huella = await asyncio.to_thread(_huella, destino)
    except BaseException:
        retirar_archivo(sesion, info)
        raise
    info.avisos += _avisos_de_repetido(sesion, ranura, huella)

    try:
        with estado.cerrojo:
            _rechazar_si_cambia_el_base(sesion)
            # Otra vez el tope: entre la primera comprobación y aquí hay esperas, y
            # varias subidas en paralelo pasaban todas la primera.
            _comprobar_tope_devueltos(sesion)
            sesion.archivos[ranura] = info
            estado.huellas_ronda[ranura] = huella
            estado.aportaciones.append(ranura)
            estado.informe = None
    except (ConsolidacionEnCurso, ConfiguracionInvalida) as error:
        # Empezó entre tanto otra operación, o se llenó la ronda: el devuelto no entra
        # ni deja archivos. Su ``ARCHIVO_SUBIDO`` ya se apuntó en bien, así que se
        # apunta además la falla, como una subida que no se publica
        # (``publicar_subida``). Ya ocurrió: con reintento y en un hilo (puede esperar
        # a la base unos segundos).
        retirar_archivo(sesion, info)
        await asyncio.to_thread(
            apuntador.apuntar_sin_fallar,
            "ARCHIVO_SUBIDO",
            trabajo="consolidar",
            sesion=sesion.identificador,
            detalle={
                "ranura": "devuelto",
                "archivo": info.nombre_mostrado,
                "motivo": error.codigo,
            },
            resultado="fallo",
        )
        raise
    return a_modelo(info)


def _avisos_de_repetido(sesion: Sesion, ranura: str, huella: str) -> tuple[str, ...]:
    """Si el mismo archivo ya se aplicó, o ya está en la ronda con otra ranura."""
    estado = sesion.consolidacion
    avisos = []
    if huella in estado.huellas:
        avisos.append(
            f"Este archivo ya se aplicó en la versión {estado.huellas[huella]}. Lo que "
            "entonces se decidió aparecerá desmarcado en el informe."
        )
    repetido = next(
        (
            sesion.archivos[otra].nombre_mostrado
            for otra, suya in list(estado.huellas_ronda.items())
            if suya == huella and otra != ranura
        ),
        None,
    )
    if repetido is not None:
        avisos.append(f"Ya cargó un archivo idéntico en esta ronda: {repetido}.")
    return tuple(avisos)


def _devuelto(sesion: Sesion, ranura: str) -> Any:
    if ranura not in sesion.consolidacion.aportaciones:
        raise RecursoNoEncontrado("Ese archivo no está cargado en esta sesión.")
    return sesion.archivo(ranura)


@router.post("/aportaciones/{ranura}/hoja", response_model=InfoArchivo)
async def cambiar_hoja_aportacion(
    sesion: SesionActual, ranura: str, solicitud: SolicitudHoja
) -> InfoArchivo:
    """Relee un devuelto con otra hoja u otra fila de nombres, y descarta el informe.

    Con otra operación en curso, 409: aplicar y el informe leen los devueltos. Si no se
    puede leer así, sigue como estaba.
    """
    _ocupar(sesion, "devuelto")
    try:
        actual = _devuelto(sesion, ranura)
        info = await asyncio.to_thread(releer, sesion, actual, solicitud)
        estado = sesion.consolidacion
        info.avisos += _avisos_de_repetido(sesion, ranura, estado.huellas_ronda.get(ranura, ""))
        estado.informe = None
    finally:
        _liberar(sesion, "devuelto")
    return a_modelo(info)


@router.get("/aportaciones/{ranura}/primeras-filas", response_model=RespuestaPrimerasFilas)
def ver_primeras_filas_aportacion(sesion: SesionActual, ranura: str) -> RespuestaPrimerasFilas:
    """Las primeras filas de un devuelto sin interpretar, para elegir la de los nombres."""
    return responder_primeras_filas(sesion, _devuelto(sesion, ranura))


def _comprobar_tope_devueltos(sesion: Sesion) -> None:
    if len(sesion.consolidacion.aportaciones) >= ajustes.max_aportaciones:
        raise ConfiguracionInvalida(
            f"No se pueden cargar más de {ajustes.max_aportaciones} archivos devueltos "
            "a la vez. Aplique los cambios y siga con el resto."
        )


def _huella(ruta: Path) -> str:
    resumen = hashlib.sha256()
    with ruta.open("rb") as archivo:
        for trozo in iter(lambda: archivo.read(1 << 20), b""):
            resumen.update(trozo)
    return resumen.hexdigest()


@router.delete("/aportaciones/{ranura}", status_code=status.HTTP_204_NO_CONTENT)
def quitar_aportacion(sesion: SesionActual, ranura: str) -> None:
    """Descarta uno de los archivos devueltos antes de aplicar nada.

    Con un aplicar (o un deshacer, o la carga de otro base) en curso, 409: ese
    aplicar guarda la copia para deshacer y aparta los devueltos de su ronda contando
    con sus archivos, y quitar uno a mitad daba un 500 y perdía la copia de la ronda
    anterior.
    """
    estado = sesion.consolidacion
    with estado.cerrojo:
        _rechazar_si_ocupada(sesion, " para quitar un archivo devuelto")
        if ranura not in estado.aportaciones:
            raise RecursoNoEncontrado("Ese archivo no está cargado en esta sesión.")
        info = sesion.archivos.pop(ranura, None)
        estado.aportaciones.remove(ranura)
        estado.huellas_ronda.pop(ranura, None)
        estado.informe = None
    if info is not None:
        sesion.ruta_origen(ranura, info.extension).unlink(missing_ok=True)
        sesion.ruta_parquet(ranura).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Informe
# ---------------------------------------------------------------------------


@router.post("/informe", response_model=ResumenInforme)
async def calcular(sesion: SesionActual, solicitud: SolicitudInforme) -> ResumenInforme:
    """Calcula qué cambiaría, sin tocar nada todavía.

    Lee el base y los devueltos: con otra operación sobre el base en curso, 409; y
    mientras se calcula, las que lo cambian esperan (``_ocupar``).
    """
    _base(sesion)
    if not sesion.consolidacion.aportaciones:
        raise RecursoNoEncontrado("Cargue al menos un archivo devuelto.")
    _ocupar(sesion, "informe")
    try:
        return await _calcular_ocupada(sesion, solicitud)
    finally:
        _liberar(sesion, "informe")


async def _calcular_ocupada(sesion: Sesion, solicitud: SolicitudInforme) -> ResumenInforme:
    """``calcular`` con la marca de la operación ya puesta."""

    opciones = OpcionesConsolidacion(
        clave=OpcionesClave(**solicitud.opciones_clave.model_dump()),
        permitir_borrado=solicitud.permitir_borrado,
        aplicar_a_clave_repetida_base=solicitud.aplicar_a_clave_repetida_base,
    )
    parejas = [
        ParejaColumnas(destino=pareja.destino, origen=pareja.origen) for pareja in solicitud.parejas
    ]

    # Los devueltos que lee este informe, tomados ahora. La sesión sigue aceptando
    # subidas mientras se calcula: si la ronda cambia entre tanto, el informe no se
    # publica (no los incluye a todos) y aplicar no podría saber cuáles leyó.
    estado = sesion.consolidacion
    ranuras = list(estado.aportaciones)
    # Cada fila se numera como en su archivo: el base (sin ranura) y cada devuelto.
    cabeceras: dict[str | None, int] = {None: _base(sesion).fila_cabecera}
    cabeceras |= {ranura: sesion.archivo(ranura).fila_cabecera for ranura in ranuras}

    def trabajo() -> Informe:
        return calcular_informe(
            _leer_base(sesion),
            solicitud.columna_clave_base,
            _aportaciones(sesion, solicitud.columna_clave_aportacion, ranuras),
            parejas,
            opciones,
        )

    informe = await asyncio.to_thread(trabajo)
    with estado.cerrojo:
        if estado.aportaciones != ranuras:
            raise ResultadoCaducado(
                "Los archivos devueltos cambiaron mientras se calculaba el informe. "
                "Vuelva a calcularlo para que los tenga en cuenta todos."
            )
        estado.informe = informe
        estado.ranuras_informe = ranuras
    registro.info(
        "informe calculado: %d cambios sobre %d filas desde %d archivos",
        informe.estadisticas["total_cambios"],
        informe.estadisticas["filas_afectadas"],
        informe.estadisticas["aportaciones"],
    )
    decisiones = sesion.consolidacion.decisiones
    return ResumenInforme(
        **informe.estadisticas,
        ya_decididos=[c.identificador for c in informe.cambios if c.identificador in decisiones],
        incidencias=[
            IncidenciaSalida(
                tipo=i.tipo,
                origen=i.origen,
                cantidad=i.cantidad,
                detalle=i.detalle,
                detalles=[
                    DetalleIncidenciaSalida(
                        fila_excel=d.fila + cabeceras[i.ranura] + 1, clave=d.clave
                    )
                    for d in i.detalles
                ],
            )
            for i in informe.incidencias
        ],
    )


@router.post("/informe/pagina", response_model=PaginaCambios)
def pagina(sesion: SesionActual, solicitud: SolicitudPagina) -> PaginaCambios:
    """Trozo del informe, filtrable por tipo de cambio y por columna."""
    cambios = _informe(sesion).cambios
    if solicitud.tipo != "TODOS":
        cambios = [cambio for cambio in cambios if cambio.tipo == solicitud.tipo]
    if solicitud.columna:
        cambios = [cambio for cambio in cambios if cambio.columna == solicitud.columna]

    recorte = cambios[solicitud.desplazamiento : solicitud.desplazamiento + solicitud.limite]
    decisiones = sesion.consolidacion.decisiones
    fila_cabecera = _base(sesion).fila_cabecera
    return PaginaCambios(
        cambios=[_a_salida(cambio, decisiones, fila_cabecera) for cambio in recorte],
        total=len(cambios),
    )


# ---------------------------------------------------------------------------
# Aplicación
# ---------------------------------------------------------------------------


@router.post("/aplicar", response_model=ResultadoAplicacion)
async def aplicar_cambios(
    sesion: SesionActual, apuntador: ApuntadorActual, solicitud: SolicitudAplicar
) -> ResultadoAplicacion:
    """Aplica los cambios elegidos y deja el archivo base actualizado.

    Escribe sobre datos oficiales, así que se apunta ``CONSOLIDAR_APLICAR``
    **antes** de tocar nada (fase «inicio»): sin ese apunte, 503 y ni el base ni
    la copia para deshacer cambian. Un segundo apunte (fase «final») dice cómo
    acabó; si ése no se puede escribir, el primero ya prueba quién lo lanzó.

    Desde el primer apunte hasta el último, todo va en **un solo hilo**: si se
    cancela quien espera la respuesta (el cliente se va, el servidor se para), el
    hilo no se detiene, así que acaba de escribir, deja la sesión coherente
    (versión, bitácora, lo decidido) y apunta lo que de verdad pasó. Con la mitad
    fuera del hilo, una cancelación apuntaba «fallo» de algo que terminaba bien y
    dejaba el base escrito con la versión sin subir.
    """
    info_base = _base(sesion)
    informe = _informe(sesion)

    por_identificador = {cambio.identificador: cambio for cambio in informe.cambios}
    for resolucion in solicitud.conflictos_resueltos:
        cambio = por_identificador.get(resolucion.identificador)
        if cambio is None or cambio.tipo != TIPO_CONFLICTO:
            raise ConfiguracionInvalida(
                "Se intentó resolver un conflicto que ya no está en el informe."
            )
        resolver_conflicto(cambio, resolucion.origen)

    aceptados = seleccionar(informe.cambios, set(solicitud.exclusiones))
    if not aceptados:
        raise ConfiguracionInvalida("No queda ningún cambio seleccionado que aplicar.")
    if info_base.extension == ".xlsx":
        # Escribir en el .xlsx abre el libro entero con openpyxl (todas sus hojas), aquí
        # dentro de la petición y sin las colas que lo harían exclusivo: el mismo tope
        # que las demás copias, antes de tomar la marca y de apuntar. Rechazado, no
        # ocurre nada y no hay apunte (como en las otras copias).
        comprobar_tope_copia(
            celdas_de_la_copia(info_base, sesion.ruta_origen(RANURA_BASE, info_base.extension)),
            "El archivo base",
            "aplicar los cambios conservando su formato",
            "Guárdelo como .csv y súbalo de nuevo como base (así se aplica sin copiar el "
            "libro, y se descarga sólo con los datos), o divídalo en varios archivos.",
        )

    estado_consolidacion = sesion.consolidacion
    filas = len({cambio.fila_base for cambio in aceptados})
    # Se separan los dos motivos por los que un cambio no se aplica: no es lo
    # mismo que alguien lo descartara a propósito que dejar un conflicto sin
    # decidir. Confundirlos daba un mensaje que no era cierto.
    sin_resolver = sum(1 for cambio in informe.cambios if cambio.tipo == TIPO_CONFLICTO)
    excluidos = len(informe.cambios) - len(aceptados) - sin_resolver
    # Cuántas celdas y filas, nunca cuáles ni en qué columnas.
    cifras = {
        "base": info_base.nombre_mostrado,
        "celdas": len(aceptados),
        "filas": filas,
        "excluidos": excluidos,
    }

    # Quién suelta la marca: el hilo, si llegó a empezar (si quien espera se va, el
    # hilo sigue escribiendo); si no, la ruta, que lo deja «abandonado» para que, si
    # arranca después, no haga nada. Las dos cosas bajo el cerrojo: sin él, la ruta
    # podía soltar la marca justo cuando el hilo empezaba.
    empezado = False
    abandonado = False

    def trabajo() -> ResultadoAplicacion:
        nonlocal empezado
        with estado_consolidacion.cerrojo:
            if abandonado:
                raise TareaCancelada("Nadie esperaba ya este aplicar: no se hizo.")
            empezado = True
        try:
            return aplicar_en_el_hilo()
        finally:
            _liberar(sesion, "aplicar")

    def aplicar_en_el_hilo() -> ResultadoAplicacion:
        # Sin este apunte, ``ServidorOcupado`` (503) y no cambió nada.
        apuntador.apuntar(
            "CONSOLIDAR_APLICAR",
            trabajo="consolidar",
            sesion=sesion.identificador,
            detalle={
                **cifras,
                "fase": "inicio",
                **nombres_para_apunte(nombres_aportaciones, "devueltos"),
            },
        )
        try:
            _escribir_cambios(sesion, info_base, aceptados, ranuras)
        except BaseException as error:
            _apuntar_final(apuntador, "CONSOLIDAR_APLICAR", sesion, cifras, error)
            raise
        _registrar_aplicacion(sesion, informe, aceptados, ranuras, nombres_aportaciones, solicitud)
        registro.info(
            "base actualizada a la versión %d: %d cambios en %d filas",
            sesion.consolidacion.version,
            len(aceptados),
            filas,
        )
        _apuntar_final(apuntador, "CONSOLIDAR_APLICAR", sesion, cifras)
        return ResultadoAplicacion(
            aplicados=len(aceptados),
            excluidos=excluidos,
            conflictos_sin_resolver=sin_resolver,
            version=sesion.consolidacion.version,
            filas_afectadas=filas,
        )

    with estado_consolidacion.cerrojo:
        _rechazar_si_ocupada(sesion)
        # El base y el informe se leyeron antes de tomar la marca: si entre tanto un
        # deshacer, otro base u otro informe los cambió, se escribiría el informe de una
        # versión sobre el base de otra.
        if estado_consolidacion.informe is not informe or (
            sesion.archivos.get(RANURA_BASE) is not info_base
        ):
            raise ResultadoCaducado(
                "El archivo base o el informe cambiaron mientras se preparaba la "
                "aplicación; no se escribió nada. Vuelva a calcular el informe."
            )
        # Los devueltos que leyó este informe (no los de la ronda ahora): la sesión
        # sigue aceptando subidas, y uno que llegue después de calcularlo, o mientras
        # se aplica en el hilo, no es de esta ronda. Quitarlos, en cambio, espera a que
        # termine (``quitar_aportacion``).
        ranuras = list(estado_consolidacion.ranuras_informe)
        nombres_aportaciones = [sesion.archivos[ranura].nombre_mostrado for ranura in ranuras]
        estado_consolidacion.en_curso = "aplicar"
    try:
        return await asyncio.to_thread(trabajo)
    except BaseException:
        with estado_consolidacion.cerrojo:
            if not empezado:  # el hilo no llegó a empezar: nadie más soltaría la marca
                abandonado = True
                estado_consolidacion.en_curso = None
        raise


def _escribir_cambios(
    sesion: Sesion, info_base: Any, aceptados: list[Cambio], ranuras: list[str]
) -> None:
    """Escribe ``aceptados`` en el base (Parquet y, si es .xlsx, el libro) tras guardar la copia."""
    _guardar_copia_anterior(sesion, info_base, ranuras)
    try:
        actualizada = aplicar(_leer_base(sesion), aceptados)
        guardar_parquet(actualizada, sesion.ruta_parquet(RANURA_BASE))
        if info_base.extension == ".xlsx":
            _reescribir_base(sesion, info_base, aceptados)
        _actualizar_metadatos_base(sesion, actualizada)
    except Exception:
        # Si algo falla a medias, el base vuelve a como estaba: nunca se
        # queda con el Parquet actualizado y el .xlsx sin actualizar.
        copia = sesion.consolidacion.copia_anterior
        if copia is not None:
            _restaurar_base_de_la_copia(sesion, copia)
            sesion.consolidacion.copia_anterior = None
        raise


def _registrar_aplicacion(
    sesion: Sesion,
    informe: Informe,
    aceptados: list[Cambio],
    ranuras: list[str],
    nombres_aportaciones: list[str],
    solicitud: SolicitudAplicar,
) -> None:
    """Tras escribir: la versión, la bitácora, lo decidido y los devueltos apartados."""
    estado_consolidacion = sesion.consolidacion
    estado_consolidacion.version += 1
    estado_consolidacion.bitacora.append(
        {
            "version": estado_consolidacion.version,
            "aportaciones": nombres_aportaciones,
            "aplicados": len(aceptados),
            "momento": dt.datetime.now().replace(microsecond=0).isoformat(sep=" "),
        }
    )

    # Queda constancia de lo decidido en cada celda, para la ronda siguiente:
    # lo aplicado y lo que la persona desmarcó a propósito (no los conflictos
    # que nadie decidió: esos siguen abiertos).
    aceptados_ids = {cambio.identificador for cambio in aceptados}
    for cambio in informe.cambios:
        if cambio.identificador in aceptados_ids:
            decision = "aplicado"
        elif cambio.identificador in solicitud.exclusiones:
            decision = "rechazado"
        else:
            continue
        estado_consolidacion.decisiones[cambio.identificador] = {
            "version": estado_consolidacion.version,
            "decision": decision,
        }
    for ranura in ranuras:
        huella = estado_consolidacion.huellas_ronda.pop(ranura, None)
        if huella:
            estado_consolidacion.huellas[huella] = estado_consolidacion.version

    _apartar_aportaciones(sesion, ranuras)


@router.post("/deshacer", response_model=EstadoConsolidacionSalida)
def deshacer(sesion: SesionActual, apuntador: ApuntadorActual) -> EstadoConsolidacionSalida:
    """Devuelve el base a como estaba antes de la última actualización.

    Vuelven también los archivos devueltos de esa ronda, para poder corregir
    la selección y aplicar otra vez. Los que se hubieran cargado después para
    la ronda siguiente se descartan: se preparaban sobre un base que ya no es
    el vigente.

    Como aplicar, se apunta ``CONSOLIDAR_DESHACER`` antes de tocar nada (sin
    apunte, 503 y todo sigue igual) y otra vez al terminar. Con otra operación sobre
    el base en curso, 409.
    """
    _ocupar(sesion, "deshacer")
    try:
        return _deshacer_ocupada(sesion, apuntador)
    finally:
        _liberar(sesion, "deshacer")


def _deshacer_ocupada(sesion: Sesion, apuntador: Apuntador) -> EstadoConsolidacionSalida:
    """``deshacer`` con la marca de la operación ya puesta."""
    estado_consolidacion = sesion.consolidacion
    copia = estado_consolidacion.copia_anterior
    if copia is None:
        raise RecursoNoEncontrado("No hay ninguna actualización que deshacer.")

    bitacora = estado_consolidacion.bitacora
    cifras = {
        "base": copia.info_base.nombre_mostrado,
        "celdas": int(bitacora[-1]["aplicados"]) if bitacora else 0,
    }
    apuntador.apuntar(
        "CONSOLIDAR_DESHACER",
        trabajo="consolidar",
        sesion=sesion.identificador,
        detalle={**cifras, "fase": "inicio"},
    )
    try:
        _deshacer(sesion, copia)
    except BaseException as error:
        _apuntar_final(apuntador, "CONSOLIDAR_DESHACER", sesion, cifras, error)
        raise
    _apuntar_final(apuntador, "CONSOLIDAR_DESHACER", sesion, cifras)
    registro.info("actualización deshecha: vuelve a la versión %d", copia.version)
    return _estado(sesion)


def _deshacer(sesion: Sesion, copia: CopiaAnterior) -> None:
    estado_consolidacion = sesion.consolidacion
    _olvidar_aportaciones(sesion)
    _restaurar_base_de_la_copia(sesion, copia)
    with estado_consolidacion.cerrojo:  # como en ``subir_aportacion``
        for ranura, info in copia.aportaciones:
            sesion.archivos[ranura] = info
            estado_consolidacion.aportaciones.append(ranura)
    # Lo decidido y las huellas vuelven a ser las de antes de aplicar.
    estado_consolidacion.decisiones = copia.decisiones
    estado_consolidacion.huellas = copia.huellas
    estado_consolidacion.huellas_ronda = dict(copia.huellas_ronda)
    if estado_consolidacion.bitacora:
        estado_consolidacion.bitacora.pop()
    estado_consolidacion.version = copia.version
    estado_consolidacion.informe = None
    estado_consolidacion.copia_anterior = None


def _apuntar_final(
    apuntador: Apuntador,
    tipo: str,
    sesion: Sesion,
    cifras: dict[str, object],
    error: BaseException | None = None,
) -> None:
    """El segundo apunte de aplicar o deshacer: cómo acabó (fase «final»).

    Ya ocurrió, así que con reintento. En una falla, el ``motivo`` es el código del
    error, nunca su mensaje (los mensajes citan columnas).
    """
    detalle: dict[str, object] = {**cifras, "fase": "final"}
    if error is not None:
        detalle["motivo"] = error.codigo if isinstance(error, ErrorAplicacion) else "ERROR_INTERNO"
    apuntador.apuntar_sin_fallar(
        tipo,
        trabajo="consolidar",
        sesion=sesion.identificador,
        detalle=detalle,
        resultado="bien" if error is None else "fallo",
    )


def _actualizar_metadatos_base(sesion: Sesion, datos: pl.DataFrame) -> None:
    """Refresca filas, columnas y vista previa del base tras aplicar cambios.

    Las celdas cambiaron, así que «valores distintos» y «vacíos» de cada
    columna también. Sin esto, quien eligiera después una columna para
    separar (o volviera a mirar el resumen del archivo) seguiría viendo las
    cifras de antes de aplicar.
    """
    info = sesion.archivos[RANURA_BASE]
    info.filas = datos.height
    info.columnas = describir_columnas(datos)
    info.vista_previa = vista_previa(datos, ajustes.filas_vista_previa)


def _reescribir_base(sesion: Sesion, info_base: Any, cambios: list[Cambio]) -> None:
    """Escribe los cambios en el .xlsx de la sesión, conservando su formato.

    Se escribe en un archivo aparte y después se sustituye, para no dejar el
    base a medias si algo falla en mitad de la escritura.
    """
    actual = sesion.ruta_origen(RANURA_BASE, info_base.extension)
    provisional = sesion.directorio / "base_nueva.xlsx"
    escribir_base_actualizada(
        actual,
        info_base.hoja_activa or "",
        info_base.nombres_columnas,
        cambios,
        provisional,
        fila_cabecera=info_base.fila_cabecera,
    )
    if dibujos_que_se_pierden(actual):
        info_base.perdio_dibujos = True
    os.replace(provisional, actual)


# ---------------------------------------------------------------------------
# Descarga
# ---------------------------------------------------------------------------


def _huella_base(sesion: Sesion) -> tuple[object, ...]:
    """Qué base hay ahora: su versión y sus dos archivos (aplicar, deshacer o subir
    otro base reescriben los dos y cambian la versión o el tamaño)."""
    info_base = _base(sesion)
    if sesion.consolidacion.en_curso not in (None, "informe", "devuelto"):
        # A mitad de un aplicar (o de deshacer, de cargar otro base o de cambiar su
        # hoja), la versión y los dos archivos no cuadran entre sí: ``tomar_huella`` lo
        # cuenta como cambiado. Calcular el informe sólo lee el base, y releer un
        # devuelto no lo toca: no cuentan.
        raise ConsolidacionEnCurso("Se está cambiando el archivo base.")
    huella: list[object] = [sesion.consolidacion.version]
    rutas = (sesion.ruta_parquet(RANURA_BASE), sesion.ruta_origen(RANURA_BASE, info_base.extension))
    for ruta in rutas:
        datos = ruta.stat()
        huella += [datos.st_mtime_ns, datos.st_size]
    return tuple(huella)


@router.post(
    "/descarga", response_model=RespuestaLanzamientoTarea, status_code=status.HTTP_202_ACCEPTED
)
def descargar_base(
    sesion: SesionActual, apuntador: ApuntadorActual, solicitud: SolicitudDescargaBase
) -> RespuestaLanzamientoTarea:
    """Pone en cola el archivo base actualizado para descargarlo (``rutas/generacion.py``)."""
    info_base = _base(sesion)
    raiz = Path(info_base.nombre_mostrado).stem[:60] or "base"
    conserva_formato = solicitud.modo == "formato" and info_base.extension == ".xlsx"
    # Con formato es una simple copia del archivo (``shutil.copy2``, sin openpyxl):
    # siempre ligera, sea cual sea el libro. Sólo los datos se regeneran, como
    # cualquier .xlsx de datos: por las celdas del libro.
    celdas = celdas_del_archivo(info_base)
    peso = LIGERO if conserva_formato else peso_xlsx(celdas)

    def generar(destino: Path) -> int:
        if conserva_formato:
            # El .xlsx de la sesión ya es la versión vigente: basta con copiarlo.
            shutil.copy2(sesion.ruta_origen(RANURA_BASE, info_base.extension), destino)
        else:
            escribir_xlsx(_leer_base(sesion), destino, max_filas=ajustes.max_filas_excel)
        registro.info("descarga del base preparada, con formato=%s", conserva_formato)
        return int(info_base.filas)

    def nombre(huella: object) -> str:
        # La versión de la misma huella con la que se genera (``_huella_base``). Una
        # huella que no se pudo tomar ya acabó en ``RESULTADO_CADUCADO`` antes de
        # llegar aquí; leer la versión de nuevo abriría otra vez la ventana.
        if not isinstance(huella, tuple):
            raise ResultadoCaducado(
                "El archivo base cambió mientras se preparaba la descarga: vuelva a descargarlo."
            )
        return f"{raiz}_actualizado_v{huella[0]}.xlsx"

    return lanzar_generacion(
        apuntador,
        sesion,
        generar,
        nombre=nombre,
        extension=".xlsx",
        trabajo="consolidar",
        # «con_formato», como la copia con formato de Unir: la copia del libro
        # tal cual, frente a los datos regenerados («xlsx»).
        detalle={
            "base": info_base.nombre_mostrado,
            "formato": "con_formato" if conserva_formato else "xlsx",
        },
        huella=lambda: _huella_base(sesion),
        mensaje_caducado=(
            "El archivo base cambió mientras se preparaba la descarga: vuelva a descargarlo."
        ),
        peso=peso,
        cifra=celdas,
        aviso=lambda: AVISO_DIBUJOS if conserva_formato and info_base.perdio_dibujos else None,
    )


@router.get("/descarga/{id_generacion}/progreso", response_model=Progreso)
def progreso_descarga(sesion: SesionActual, id_generacion: str) -> Progreso:
    return progreso_generacion(sesion, id_generacion, "consolidar")


@router.get("/descarga/{id_generacion}/resultado", response_model=RespuestaSalida)
def resultado_descarga(sesion: SesionActual, id_generacion: str) -> RespuestaSalida:
    """El base ya preparado, listo para descargar por /descargas/{id_generacion}."""
    return resultado_generacion(sesion, id_generacion, "consolidar")


@dataclass
class _ResultadoSeparar:
    """Lo que deja lista la tarea en segundo plano para /resultado."""

    ruta_zip: Path
    nombre_zip: str
    tamano: int
    grupos: list[GrupoSalida]
    aviso: str | None


def _empaquetar_zip(generados: list[ArchivoGenerado], destino_zip: Path) -> list[GrupoSalida]:
    """Mete cada archivo generado en el .zip, organizando en carpetas si hace
    falta, y devuelve la lista para mostrar en la interfaz.

    Los nombres salen de celdas del usuario: se adaptan a lo que Windows
    admite y se recortan (`nombre_para_zip`), porque un valor largo daba rutas
    de más de 260 caracteres y el .zip no se podía descomprimir. Se numeran
    además porque dos valores distintos pueden quedar igual tras adaptarlos
    (por ejemplo, "A/B" y "A?B", o dos que sólo difieren al final), y sin el
    número uno pisaría al otro dentro del .zip.
    """
    maximo = ajustes.max_caracteres_nombre_separado
    grupos_salida: list[GrupoSalida] = []
    carpetas_asignadas: dict[str, str] = {}
    archivos_por_carpeta: dict[str, int] = {}
    with zipfile.ZipFile(destino_zip, "w", zipfile.ZIP_DEFLATED) as paquete:
        for indice, generado in enumerate(generados, start=1):
            partes = [nombre_para_zip(valor, maximo) for valor in generado.ruta]
            if len(partes) == 1:
                nombre_interno = f"{indice:02d}_{partes[0]}.xlsx"
            else:
                valor_carpeta = generado.ruta[0]
                carpeta = carpetas_asignadas.get(valor_carpeta)
                if carpeta is None:
                    carpeta = f"{len(carpetas_asignadas) + 1:02d}_{partes[0]}"
                    carpetas_asignadas[valor_carpeta] = carpeta
                archivos_por_carpeta[carpeta] = archivos_por_carpeta.get(carpeta, 0) + 1
                nombre_interno = f"{carpeta}/{archivos_por_carpeta[carpeta]:02d}_{partes[1]}.xlsx"
            paquete.write(generado.archivo_temporal, arcname=nombre_interno)
            grupos_salida.append(
                GrupoSalida(
                    ruta=list(generado.ruta), filas=generado.filas, nombre_archivo=nombre_interno
                )
            )
    return grupos_salida


def _validar_columnas_separar(sesion: Sesion, columnas: list[str]) -> Any:
    info_base = _base(sesion)
    if len(columnas) == 2 and columnas[0] == columnas[1]:
        raise ConfiguracionInvalida("Elija dos columnas distintas para separar.")
    for columna in columnas:
        if columna not in info_base.nombres_columnas:
            raise ColumnaInexistente(f"La columna '{columna}' no existe en el archivo base.")
    return info_base


def _validar_reglas_separar(
    info_base: Any, solicitud: SolicitudSeparar
) -> tuple[OpcionesReglas, PlanReglas] | None:
    """Comprueba las reglas contra las cabeceras del base antes de poner nada en cola.

    Sólo para saber que valen contra este base y contarlas: cada archivo separado
    vuelve a planificar con el nombre de hoja de listas libre en su propio libro. Las
    reglas ya llegan validadas (``SolicitudSeparar._validar_reglas``).
    """
    opciones = solicitud.reglas
    if opciones is None:
        return None
    cabeceras = info_base.nombres_columnas
    plan = planificar(
        opciones.reglas, cabeceras, NOMBRE_BASE_HOJA_LISTAS, fila_cabecera=info_base.fila_cabecera
    )
    posiciones_de_captura(cabeceras, opciones.columnas_captura)
    return opciones, plan


@router.post("/separar/previa", response_model=RespuestaPreviaSeparar)
async def previa_separar(
    sesion: SesionActual, solicitud: SolicitudSeparar
) -> RespuestaPreviaSeparar:
    """Qué archivos saldrían y con cuántas filas, sin generar ninguno.

    Para mostrarlos antes de dar clic en «Separar y descargar»: agrupar cuesta poco
    (expresiones de polars); lo caro es escribir cada libro, y eso no se hace.
    Rechaza lo mismo que la separación de verdad, con el mismo mensaje.
    """
    info_base = _validar_columnas_separar(sesion, solicitud.columnas)
    _validar_reglas_separar(info_base, solicitud)
    grupos = await asyncio.to_thread(
        lambda: agrupar_por_columnas(_leer_base(sesion), solicitud.columnas)
    )
    return RespuestaPreviaSeparar(
        grupos=[GrupoPrevio(ruta=list(g.ruta), filas=len(g.filas)) for g in grupos]
    )


@router.post(
    "/separar", response_model=RespuestaLanzamientoSeparar, status_code=status.HTTP_202_ACCEPTED
)
def separar(
    sesion: SesionActual, apuntador: ApuntadorActual, solicitud: SolicitudSeparar
) -> RespuestaLanzamientoSeparar:
    """Pone en cola la separación por columna y devuelve el id para seguirla.

    Es de sólo lectura: nunca escribe sobre el base, así que no hace falta una
    revisión previa como en la consolidación. Se pone en cola (en vez de
    calcularse en la misma petición) porque con archivos grandes puede tardar
    unos segundos, y así la interfaz puede mostrar una barra de progreso en
    lugar de quedarse a ciegas esperando la respuesta.
    """
    info_base = _validar_columnas_separar(sesion, solicitud.columnas)
    if info_base.extension != ".xlsx":
        raise ConfiguracionInvalida(
            "Para conservar el formato al separar, el archivo base debe ser .xlsx."
        )
    reglas_validadas = _validar_reglas_separar(info_base, solicitud)
    opciones_reglas = reglas_validadas[0] if reglas_validadas is not None else None
    # openpyxl abre el libro entero: cuentan también las otras hojas.
    copia = celdas_de_la_copia(info_base, sesion.ruta_origen(RANURA_BASE, info_base.extension))
    celdas = copia.cifra
    # Antes de apuntar y de encolar: el rechazo no deja apunte ni tarea. Separar sin
    # el formato no tendría sentido, así que la salida es dividir el archivo antes.
    comprobar_tope_copia(
        copia,
        "El archivo",
        "separarlo conservando el formato",
        "Divida el archivo en varios más pequeños y separe cada uno.",
    )

    maximo_raiz = ajustes.max_caracteres_nombre_separado
    # Como las descargas generadas (``lanzar_generacion``): la huella del base al lanzar,
    # al empezar y al terminar. Un aplicar, un deshacer u otro base mientras la tarea
    # espera en cola o mientras separa darían un .zip de otra versión, o con parte de
    # cada una.
    antes = tomar_huella(lambda: _huella_base(sesion))
    caducado = "El archivo base cambió mientras se separaba: vuelva a separarlo."

    def trabajo(informar: Callable[[str, int, int], None]) -> _ResultadoSeparar:
        informar("agrupando", 0, 1)
        if tomar_huella(lambda: _huella_base(sesion)) != antes:
            raise ResultadoCaducado(caducado)
        datos = _leer_base(sesion)
        grupos = agrupar_por_columnas(datos, solicitud.columnas)

        escala = secrets.token_urlsafe(8)
        directorio_temporal = sesion.directorio / f"separar_{escala}"
        directorio_temporal.mkdir()
        try:
            generados = separar_por_columna(
                sesion.ruta_origen(RANURA_BASE, info_base.extension),
                info_base.hoja_activa or "",
                info_base.nombres_columnas,
                datos.height,
                grupos,
                directorio_temporal,
                informar_progreso=informar,
                reglas=opciones_reglas,
                fila_cabecera=info_base.fila_cabecera,
            )
            informar("comprimiendo", len(generados), len(generados))
            destino_zip = sesion.ruta_descarga(escala, ".zip")
            try:
                grupos_salida = _empaquetar_zip(generados, destino_zip)
                if tomar_huella(lambda: _huella_base(sesion)) != antes:
                    raise ResultadoCaducado(caducado)
            except BaseException:
                destino_zip.unlink(missing_ok=True)  # ni a medias ni de otra versión
                raise
        finally:
            shutil.rmtree(directorio_temporal, ignore_errors=True)

        # El nombre del .zip es también la carpeta que crea Windows al
        # descomprimir: cuenta para el límite de 260 caracteres.
        raiz = nombre_para_zip(Path(info_base.nombre_mostrado).stem, maximo_raiz) or "base"
        return _ResultadoSeparar(
            ruta_zip=destino_zip,
            nombre_zip=f"{raiz}_separado.zip",
            tamano=destino_zip.stat().st_size,
            grupos=grupos_salida,
            aviso=aviso_de_dibujos(
                sesion.ruta_origen(RANURA_BASE, info_base.extension),
                info_base.hoja_activa,
                info_base.fila_cabecera,
            ),
        )

    def cifras(resultado: _ResultadoSeparar) -> dict[str, object]:
        return {"archivos_generados": len(resultado.grupos)}

    # Por cuántas columnas se separa, nunca cuáles. Con reglas, cuántas y en cuántas
    # columnas, y si protege (0 o 1); nunca cuáles ni la contraseña.
    detalle: dict[str, object] = {
        "archivos": [info_base.nombre_mostrado],
        "columnas": len(solicitud.columnas),
    }
    if reglas_validadas is not None:
        opciones, plan_reglas = reglas_validadas
        detalle["reglas"] = plan_reglas.reglas
        detalle["columnas_con_reglas"] = plan_reglas.columnas_con_reglas
        detalle["protegida"] = 1 if opciones.proteger else 0
    tarea = lanzar_trabajo(
        apuntador,
        sesion,
        trabajo,
        "separar",
        trabajo="separar",
        detalle=detalle,
        cifras=cifras,
        # openpyxl celda a celda: por las celdas del libro (spec de las dos colas, §4).
        peso=peso_openpyxl(celdas),
        cifra=celdas,
        exclusiva=es_exclusiva(celdas),
    )
    registro.info("separación por columna encolada: %d columnas", len(solicitud.columnas))
    return RespuestaLanzamientoSeparar(id_tarea=tarea.identificador)


@router.get("/separar/{id_tarea}/progreso", response_model=Progreso)
def progreso_separar(sesion: SesionActual, id_tarea: str) -> Progreso:
    """Estado de la separación. La interfaz lo consulta cada medio segundo."""
    tarea = registro_tareas.obtener(sesion.tareas, id_tarea)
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


@router.get("/separar/{id_tarea}/resultado", response_model=RespuestaSeparar)
def resultado_separar(sesion: SesionActual, id_tarea: str) -> RespuestaSeparar:
    """El .zip ya generado, listo para descargar por /descargas/{id_tarea}."""
    tarea = registro_tareas.obtener(sesion.tareas, id_tarea)
    if tarea.estado == ESTADO_ERROR:
        raise ErrorAplicacion(tarea.mensaje_error or "No se pudo separar el archivo.")
    if tarea.estado != ESTADO_COMPLETADO:
        raise TareaNoTerminada("Todavía se está separando el archivo.")

    resultado: _ResultadoSeparar = tarea.resultado
    # Al descargarlo se borra: pedir otra vez el resultado no puede ofrecer
    # una descarga que ya no existe.
    if not resultado.ruta_zip.exists():
        raise RecursoNoEncontrado(
            "El archivo separado ya se descargó y se borró del servidor. Vuelva a generarlo."
        )
    sesion.descargas[id_tarea] = Descarga(
        ruta=resultado.ruta_zip,
        nombre=resultado.nombre_zip,
        bytes=resultado.tamano,
        trabajo="separar",
    )
    registro.info(
        "separación terminada: %d archivos, %d bytes", len(resultado.grupos), resultado.tamano
    )
    return RespuestaSeparar(
        id_descarga=id_tarea,
        nombre_archivo=resultado.nombre_zip,
        bytes=resultado.tamano,
        grupos=resultado.grupos,
        aviso=resultado.aviso,
    )

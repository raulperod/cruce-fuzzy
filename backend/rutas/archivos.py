"""Carga de archivos, cambio de hoja y perfil de columnas."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import secrets
import shutil
import time
from pathlib import Path as RutaFS
from typing import Annotated

import polars as pl
from fastapi import APIRouter, File, Form, UploadFile

from config import ajustes
from errores import (
    ArchivoDemasiadoGrande,
    ArchivoNoGuardado,
    ArchivoVacio,
    ColumnaInexistente,
    FormatoNoSoportado,
)
from modelos.archivos import (
    InfoArchivo,
    PerfilColumna,
    Ranura,
    RespuestaPrimerasFilas,
    SolicitudHoja,
    TrabajoRanuras,
    VistaPrevia,
)
from rutas.dependencias import Apuntador, ApuntadorActual, SesionActual
from servicios.lectura_archivos import (
    describir_columnas,
    guardar_parquet,
    leer_archivo,
    perfil_columna,
    primeras_filas,
    vista_previa,
)
from servicios.sesiones import ArchivoSesion, Sesion, sanear_nombre

registro = logging.getLogger("cruce_fuzzy.archivos")
router = APIRouter(prefix="/sesion/{id_sesion}/archivos", tags=["archivos"])

_BLOQUE = 1 << 20  # 1 MB


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------


def extension_permitida(nombre: str | None) -> str:
    """Devuelve la extensión, validada contra la lista blanca."""
    extension = RutaFS(sanear_nombre(nombre)).suffix.lower()
    if extension not in ajustes.extensiones_permitidas:
        raise FormatoNoSoportado(
            "Sólo se admiten archivos .csv, .xlsx y .xls.",
            detalle=f"extensión recibida: {extension or 'sin extensión'}",
        )
    return extension


async def guardar_subida(archivo: UploadFile, destino: RutaFS) -> int:
    """Vuelca la subida a disco contando los bytes según llegan.

    No se consulta ``Content-Length``: un cliente puede mentir. El límite se
    aplica sobre lo que de verdad se escribió, y al superarlo se aborta y se
    borra lo ya escrito.
    """
    limite = ajustes.tamano_maximo_bytes
    tamano = 0
    try:
        with destino.open("wb") as fichero:
            while bloque := await archivo.read(_BLOQUE):
                tamano += len(bloque)
                if tamano > limite:
                    raise ArchivoDemasiadoGrande(
                        f"El archivo supera el límite de {ajustes.tamano_maximo_mb} MB."
                    )
                fichero.write(bloque)
    except BaseException:
        # También si se corta la petición (``CancelledError`` no es una ``Exception``):
        # lo escrito a medias no debe quedarse en la carpeta de la sesión.
        destino.unlink(missing_ok=True)
        raise
    if tamano == 0:
        destino.unlink(missing_ok=True)
        raise ArchivoVacio("El archivo está vacío.")
    return tamano


def _guardar_datos(datos: pl.DataFrame, destino: RutaFS) -> None:
    """Escribe el Parquet aparte y lo pone en su sitio de una vez: al cambiar de hoja o de
    fila, otra petición puede estar leyéndolo, y si el disco falla queda el de antes."""
    provisional = destino.with_suffix(".nuevo")
    try:
        guardar_parquet(datos, provisional)
        os.replace(provisional, destino)
    except OSError as error:
        with contextlib.suppress(OSError):
            provisional.unlink(missing_ok=True)
        raise ArchivoNoGuardado(
            "El archivo se leyó bien, pero no se pudo guardar en el servidor. Compruebe con "
            "quien administra el servidor que queda espacio en el disco y vuelva a intentarlo."
        ) from error


def procesar_archivo(
    sesion: Sesion,
    ranura: str,
    extension: str,
    nombre: str,
    tamano: int,
    hoja: str | None,
    publicar: bool = True,
    fila_cabecera: int | None = None,
) -> ArchivoSesion:
    """Lee el archivo, lo guarda en Parquet y devuelve sus metadatos.

    Con ``publicar=False`` no lo pone en ``sesion.archivos``: es una subida que
    aún no se ha apuntado (``subir_provisional``).
    """
    inicio = time.perf_counter()
    ruta = sesion.ruta_origen(ranura, extension)
    lectura = leer_archivo(ruta, hoja=hoja, fila_cabecera=fila_cabecera)
    _guardar_datos(lectura.datos, sesion.ruta_parquet(ranura))

    info = ArchivoSesion(
        ranura=ranura,
        nombre_mostrado=nombre,
        formato=lectura.formato,
        tamano_bytes=tamano,
        filas=lectura.datos.height,
        columnas=describir_columnas(lectura.datos),
        vista_previa=vista_previa(lectura.datos, ajustes.filas_vista_previa),
        hojas=lectura.hojas,
        hoja_activa=lectura.hoja_activa,
        codificacion=lectura.codificacion,
        delimitador=lectura.delimitador,
        avisos=lectura.avisos,
        extension=extension,
        fila_cabecera=lectura.fila_cabecera,
    )
    if publicar:
        sesion.archivos[ranura] = info
    # Sólo metadatos: nunca se registra el contenido de los datos.
    registro.info(
        "archivo %s leído: %d filas, %d columnas, %.0f ms",
        ranura,
        info.filas,
        len(info.columnas),
        (time.perf_counter() - inicio) * 1000,
    )
    return info


def retirar_archivo(sesion: Sesion, info: ArchivoSesion) -> None:
    """Saca un archivo recién leído de la sesión: su descripción, su original y su Parquet."""
    if sesion.archivos.get(info.ranura) is info:
        del sesion.archivos[info.ranura]
    sesion.ruta_origen(info.ranura, info.extension).unlink(missing_ok=True)
    sesion.ruta_parquet(info.ranura).unlink(missing_ok=True)


def apuntar_subida(
    apuntador: Apuntador, sesion: Sesion, info: ArchivoSesion, ranura: str, trabajo: str = ""
) -> None:
    """Apunta ``ARCHIVO_SUBIDO``; si no se puede, el archivo sale de la sesión y sube el error.

    Obligatorio (spec §4.1): un archivo que no consta no se queda. Se apunta después
    de leerlo porque las filas y columnas se saben entonces. ``ranura`` es un código
    para el registro (``a``, ``base``, ``devuelto``…), no la ranura interna, que en
    devueltos y uniones es aleatoria. Bloquea: desde una ruta ``async``, en un hilo.
    """
    try:
        apuntador.apuntar(
            "ARCHIVO_SUBIDO",
            trabajo=trabajo,
            sesion=sesion.identificador,
            detalle={
                "ranura": ranura,
                "archivo": info.nombre_mostrado,
                "filas": info.filas,
                "columnas": len(info.columnas),
                "bytes": info.tamano_bytes,
            },
        )
    except BaseException:
        retirar_archivo(sesion, info)
        raise


async def subir_provisional(
    sesion: Sesion,
    apuntador: Apuntador,
    archivo: UploadFile,
    hoja: str | None,
    ranura_apunte: str,
    trabajo: str,
    provisional: str | None = None,
) -> ArchivoSesion:
    """Guarda, lee y apunta una subida a una ranura fija (A, B, el base) **sin publicarla**.

    Se escribe en una ranura provisional con un nombre nuestro, y sólo
    ``publicar_archivo`` la pone en su sitio, después del apunte: sin él (503), o
    si no se puede leer, la ranura sigue con el archivo de antes, intacto, y otra
    petición nunca ve el nuevo. Antes se escribía directamente encima: al fallar,
    el original ya estaba sobrescrito, y el archivo nuevo ya estaba en la sesión
    mientras se esperaba al apunte.

    ``provisional`` es el nombre de la ranura cuando ya es la definitiva (los
    devueltos de Consolidar y los archivos de Unir, con un nombre aleatorio nuestro):
    entonces no hay nada que publicar y basta con ponerla en ``sesion.archivos`` y en
    su lista. Si algo falla antes (la lectura o el apunte), no queda nada: ni el
    original ni el Parquet, que si no se acumulaban en la carpeta de la sesión sin
    contar para ningún tope. Lo que falle después de esta función lo limpia quien la
    llama, con ``retirar_archivo``.
    """
    nombre = sanear_nombre(archivo.filename)
    extension = extension_permitida(archivo.filename)
    provisional = provisional or f"subida_{secrets.token_hex(8)}"
    tamano = await guardar_subida(archivo, sesion.ruta_origen(provisional, extension))
    try:
        # La lectura y la conversión a Parquet son trabajo de CPU: fuera del bucle.
        info = await asyncio.to_thread(
            procesar_archivo, sesion, provisional, extension, nombre, tamano, hoja, False
        )
    except BaseException:
        sesion.ruta_origen(provisional, extension).unlink(missing_ok=True)
        sesion.ruta_parquet(provisional).unlink(missing_ok=True)
        raise
    # Sin apunte, ``apuntar_subida`` borra lo provisional y deja subir el 503.
    await asyncio.to_thread(apuntar_subida, apuntador, sesion, info, ranura_apunte, trabajo)
    return info


def publicar_archivo(sesion: Sesion, info: ArchivoSesion, ranura: str) -> None:
    """Pone en ``ranura`` un archivo leído por ``subir_provisional``.

    Son dos archivos (el Parquet y el original) y cada ``os.replace`` sustituye uno
    de una vez; la descripción se cambia al final, cuando los dos ya están en su
    sitio. Si el segundo falla (el disco), el primero vuelve a como estaba: nunca
    quedan los datos de un archivo con el original de otro. Para poder devolverlo sin
    dejar un instante la ranura sin Parquet, antes se le da otro nombre al de ahora
    (un enlace duro; si el disco no los admite, una copia). Si falla, lo provisional
    se borra y se responde ``ArchivoNoGuardado``: la ranura sigue como estaba.

    Va en un hilo (``publicar_subida``) y entera bajo ``sesion.cerrojo_publicar``: dos
    subidas a la misma ranura a la vez (dos pestañas, un doble clic) intercalaban sus
    ``os.replace`` y dejaban el Parquet de una con el original y la descripción de la
    otra. Si el original de antes tenía otra extensión, se borra: si no, quedaría
    huérfano en la carpeta de la sesión.
    """
    with sesion.cerrojo_publicar:
        _publicar_sin_cerrojo(sesion, info, ranura)


def _vaciar_ranura(
    sesion: Sesion, ranura: str, anterior: ArchivoSesion | None, info: ArchivoSesion
) -> None:
    """Quita de ``ranura`` todo lo que haya: la descripción, el Parquet y los originales."""
    sesion.archivos.pop(ranura, None)
    rutas = [sesion.ruta_parquet(ranura), sesion.ruta_origen(ranura, info.extension)]
    if anterior is not None:
        rutas.append(sesion.ruta_origen(ranura, anterior.extension))
    for ruta in rutas:
        with contextlib.suppress(OSError):
            ruta.unlink(missing_ok=True)


def _publicar_sin_cerrojo(sesion: Sesion, info: ArchivoSesion, ranura: str) -> None:
    anterior = sesion.archivos.get(ranura)
    provisional_origen = sesion.ruta_origen(info.ranura, info.extension)
    provisional_parquet = sesion.ruta_parquet(info.ranura)
    parquet = sesion.ruta_parquet(ranura)
    guardado = sesion.directorio / f"publicando_{secrets.token_hex(8)}.parquet"
    vaciada = False
    try:
        try:
            if parquet.exists():
                try:
                    os.link(parquet, guardado)
                except OSError:
                    shutil.copy2(parquet, guardado)
            os.replace(provisional_parquet, parquet)
            try:
                os.replace(provisional_origen, sesion.ruta_origen(ranura, info.extension))
            except OSError:
                try:
                    if guardado.exists():
                        os.replace(guardado, parquet)
                    else:
                        parquet.unlink(missing_ok=True)
                except OSError:
                    # Ni lo nuevo ni lo de antes: quedarían los datos de un archivo con
                    # el original y la descripción del otro. Mejor la ranura vacía.
                    vaciada = True
                    _vaciar_ranura(sesion, ranura, anterior, info)
                raise
        finally:
            with contextlib.suppress(OSError):
                guardado.unlink(missing_ok=True)
    except OSError as error:
        provisional_origen.unlink(missing_ok=True)
        provisional_parquet.unlink(missing_ok=True)
        registro.warning(
            "no se pudo publicar una subida (%s)%s",
            type(error).__name__,
            "; ranura vaciada" if vaciada else "",
        )
        if vaciada:
            raise ArchivoNoGuardado(
                "El archivo no se pudo guardar en el servidor, y el que había en su "
                "lugar se quitó para no mezclar los datos de los dos. Vuelva a subirlo; "
                "si se repite, compruebe con quien administra el servidor que queda espacio "
                "en el disco."
            ) from error
        raise ArchivoNoGuardado(
            "El archivo se leyó bien, pero no se pudo guardar en el servidor; el que "
            "había sigue como estaba. Compruebe con quien administra el servidor que queda "
            "espacio en el disco y vuelva a subirlo."
        ) from error
    info.ranura = ranura
    sesion.archivos[ranura] = info
    if anterior is not None and anterior.extension != info.extension:
        sesion.ruta_origen(ranura, anterior.extension).unlink(missing_ok=True)


async def publicar_subida(
    sesion: Sesion,
    apuntador: Apuntador,
    info: ArchivoSesion,
    ranura: str,
    trabajo: str,
) -> None:
    """``publicar_archivo`` fuera del bucle de eventos, y su falla en el registro.

    Fuera del bucle porque, sin enlaces duros, publicar copia el Parquet de antes, y
    eso puede tardar. ``ARCHIVO_SUBIDO`` ya se apuntó en bien (``subir_provisional``):
    si después el archivo no se guarda, se apunta además la falla, con el código como
    motivo. Con reintento y sin cambiar la respuesta: la subida ya se hizo y falló, y
    no se puede deshacer.
    """
    try:
        await asyncio.to_thread(publicar_archivo, sesion, info, ranura)
    except ArchivoNoGuardado as error:
        await asyncio.to_thread(
            apuntador.apuntar_sin_fallar,
            "ARCHIVO_SUBIDO",
            trabajo=trabajo,
            sesion=sesion.identificador,
            detalle={
                # Las ranuras fijas (``a``, ``b``, ``base``) son también su código
                # en el registro: las únicas que se publican así.
                "ranura": ranura,
                "archivo": info.nombre_mostrado,
                "motivo": error.codigo,
            },
            resultado="fallo",
        )
        raise


def a_modelo(info: ArchivoSesion) -> InfoArchivo:
    return InfoArchivo(
        ranura=info.ranura,
        nombre_mostrado=info.nombre_mostrado,
        formato=info.formato,
        tamano_bytes=info.tamano_bytes,
        filas=info.filas,
        columnas=info.columnas,  # type: ignore[arg-type]
        vista_previa=VistaPrevia(**info.vista_previa),
        hojas=list(info.hojas),
        hoja_activa=info.hoja_activa,
        codificacion=info.codificacion,
        delimitador=info.delimitador,
        fila_cabecera=info.fila_cabecera,
        avisos=list(info.avisos),
    )


def releer(sesion: Sesion, actual: ArchivoSesion, solicitud: SolicitudHoja) -> ArchivoSesion:
    """Lee otra vez un archivo con otra hoja u otra fila de nombres. Si no se puede, el
    archivo sigue como estaba: el Parquet se escribe después de leer."""
    return procesar_archivo(
        sesion,
        actual.ranura,
        actual.extension,
        actual.nombre_mostrado,
        actual.tamano_bytes,
        solicitud.hoja or actual.hoja_activa,
        fila_cabecera=solicitud.fila_cabecera,
    )


_COLUMNAS_A_LA_VISTA = 12
_LARGO_A_LA_VISTA = 60


def responder_primeras_filas(sesion: Sesion, archivo: ArchivoSesion) -> RespuestaPrimerasFilas:
    filas = primeras_filas(
        sesion.ruta_origen(archivo.ranura, archivo.extension),
        archivo.hoja_activa,
        ajustes.max_filas_cabecera,
    )

    def corto(valor: str | None) -> str | None:
        if valor is None or len(valor) <= _LARGO_A_LA_VISTA:
            return valor
        return valor[: _LARGO_A_LA_VISTA - 1] + "…"

    ancho = max((len(fila) for fila in filas), default=0)
    return RespuestaPrimerasFilas(
        filas=[[corto(valor) for valor in fila[:_COLUMNAS_A_LA_VISTA]] for fila in filas],
        columnas_fuera=max(0, ancho - _COLUMNAS_A_LA_VISTA),
        fila_cabecera=archivo.fila_cabecera,
    )


# ---------------------------------------------------------------------------
# Rutas
# ---------------------------------------------------------------------------


@router.post("/{ranura}", response_model=InfoArchivo)
async def subir_archivo(
    ranura: Ranura,
    sesion: SesionActual,
    apuntador: ApuntadorActual,
    archivo: Annotated[UploadFile, File(description="Archivo .csv, .xlsx o .xls")],
    hoja: Annotated[str | None, Form()] = None,
    trabajo: Annotated[TrabajoRanuras | None, Form()] = None,
) -> InfoArchivo:
    """Sube un archivo a la ranura A o B y devuelve su descripción.

    Sin su apunte ``ARCHIVO_SUBIDO`` (base ocupada) responde 503 y la ranura sigue
    como estaba. ``trabajo`` lo envía la interfaz (estas ranuras las usan cruzar,
    duplicados, comparar y limpiar); sin él, el apunte va sin trabajo y se une a
    los demás por la sesión.
    """
    info = await subir_provisional(sesion, apuntador, archivo, hoja, ranura, trabajo or "")
    await publicar_subida(sesion, apuntador, info, ranura, trabajo or "")
    return a_modelo(info)


@router.post("/{ranura}/hoja", response_model=InfoArchivo)
async def cambiar_hoja(
    ranura: Ranura, sesion: SesionActual, solicitud: SolicitudHoja
) -> InfoArchivo:
    """Relee el archivo ya subido tomando otra hoja del libro u otra fila de nombres.

    Reescribe el Parquet de la ranura: bajo ``cerrojo_publicar``, como publicar una
    subida, para que una subida a la vez no deje los datos de la hoja vieja con la
    descripción del archivo nuevo.
    """

    def cambiar() -> ArchivoSesion:
        with sesion.cerrojo_publicar:
            return releer(sesion, sesion.archivo(ranura), solicitud)

    return a_modelo(await asyncio.to_thread(cambiar))


@router.get("/{ranura}/primeras-filas", response_model=RespuestaPrimerasFilas)
def ver_primeras_filas(ranura: Ranura, sesion: SesionActual) -> RespuestaPrimerasFilas:
    """Las primeras filas sin interpretar, para elegir la de los nombres."""
    return responder_primeras_filas(sesion, sesion.archivo(ranura))


@router.get("/{ranura}", response_model=InfoArchivo)
def obtener_archivo(ranura: Ranura, sesion: SesionActual) -> InfoArchivo:
    """Devuelve la descripción del archivo ya cargado en esa ranura."""
    return a_modelo(sesion.archivo(ranura))


@router.get("/{ranura}/perfil", response_model=PerfilColumna)
async def perfil(ranura: Ranura, sesion: SesionActual, columna: str) -> PerfilColumna:
    """Perfila una columna concreta: vacíos, únicos, longitud media y ejemplos.

    Se lee del Parquet **sólo esa columna**, así que el coste no depende del
    ancho del archivo original.
    """
    info = sesion.archivo(ranura)
    if columna not in info.nombres_columnas:
        raise ColumnaInexistente(
            f"La columna '{columna}' no existe en el Archivo {ranura.upper()}."
        )

    def leer() -> PerfilColumna:
        marco = pl.read_parquet(sesion.ruta_parquet(ranura), columns=[columna])
        return PerfilColumna(**perfil_columna(marco, columna))

    return await asyncio.to_thread(leer)

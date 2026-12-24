"""Las descargas que se generan en segundo plano: lanzar, seguir y recoger.

Cinco rutas generan el archivo a descargar a partir de un resultado ya calculado
(la salida del cruce, de duplicados y de unir, el informe de comparar y el base
de consolidar). Con el tope de filas de Excel, generarlo dentro de la petición
tardaba más de 85 s (medido: 1 048 575 × 23 columnas), y Cloudflare corta a los
100 s una petición que no ha empezado a responder. Por eso la ``POST`` sólo pone
la generación en cola (202) y la interfaz la sigue como cualquier otra tarea:
``GET …/{id_generacion}/progreso`` y, terminada, ``GET …/{id_generacion}/resultado``,
que devuelve la ``RespuestaSalida`` de siempre para ``GET /descargas/{id_generacion}``
(el ``id_tarea`` de la respuesta 202 es ese ``id_generacion``).

Un archivo generado que nadie llega a pedir (se recargó la página, se dejó de
esperar) no espera a que caduque la sesión: lo borra el barrido pasados
``minutos_conservar_generado`` (``barrer_generados``), o la siguiente generación del
mismo trabajo en la sesión si nadie la recogió en ``SEGUNDOS_PARA_RECOGER``.

Aquí sólo lo común; cada ruta decide qué se genera y con qué nombre. Vive en
``rutas/`` porque traduce a HTTP: los servicios no saben de FastAPI.
"""

from __future__ import annotations

import logging
import secrets
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

from config import ajustes
from errores import (
    ErrorAplicacion,
    RecursoNoEncontrado,
    ResultadoCaducado,
    TareaNoTerminada,
)
from modelos.cruce import Progreso, RespuestaLanzamientoTarea
from modelos.salida import RespuestaSalida
from rutas.dependencias import Apuntador, lanzar_trabajo
from servicios.sesiones import Descarga, GestorSesiones, Sesion
from servicios.tareas import (
    ESTADO_COMPLETADO,
    ESTADO_ERROR,
    ESTADO_PENDIENTE,
    Peso,
    Tarea,
    registro_tareas,
)

registro = logging.getLogger("cruce_fuzzy.generacion")

FASE_GENERACION = "preparando_descarga"
"""La fase de la tarea mientras se escribe el archivo: un solo paso, sin cuenta.

No es «preparando», que ya usan el cruce, duplicados y comparar con su propia
cuenta y su propio texto en la interfaz, ni «generando» o «escribiendo», que
usan Separar y Limpiar.
"""


SEGUNDOS_PARA_RECOGER = 60
"""Lo que se espera a que alguien recoja una generación terminada antes de que otra del
mismo trabajo la borre. Quien la sigue pregunta cada medio segundo y, con fallas de
red, se rinde al tercero: en un minuto ya la habría recogido."""


@dataclass(frozen=True)
class ArchivoGenerado:
    """Lo que deja lista la tarea para ``/resultado``."""

    ruta: Path
    nombre: str
    bytes: int
    filas: int
    segundos: float
    # El trabajo de la ruta que lo generó: el id de una generación de otro
    # trabajo no sirve en ésta.
    trabajo: str
    # Lo que se decidió a mano y las filas quitadas al depurar: se apuntan al descargarlo.
    decisiones: int = 0
    quitadas: int = 0
    aviso: str | None = None


def progreso_de(tarea: Tarea) -> Progreso:
    """El estado de una tarea tal como lo sondea la interfaz."""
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


class _Distinta:
    """Una huella que no se pudo tomar: nunca es igual a otra."""

    def __eq__(self, otra: object) -> bool:
        return False

    def __hash__(self) -> int:
        return id(self)


def tomar_huella(huella: Callable[[], object]) -> object:
    # Si el archivo de la sesión ya no está (se quitó, se borró la sesión), lo
    # que se pidió ya no es lo que hay: cuenta como cambiado.
    try:
        return huella()
    except (OSError, ErrorAplicacion):
        return _Distinta()


def lanzar_generacion(
    apuntador: Apuntador,
    sesion: Sesion,
    generar: Callable[[Path], int],
    *,
    nombre: str | Callable[[object], str],
    extension: str,
    trabajo: str,
    detalle: Mapping[str, object],
    huella: Callable[[], object],
    mensaje_caducado: str,
    peso: Peso,
    cifra: int | None = None,
    exclusiva: bool = False,
    decisiones: int = 0,
    quitadas: int = 0,
    aviso: Callable[[], str | None] | None = None,
) -> RespuestaLanzamientoTarea:
    """Pone en cola la generación de un archivo de descarga.

    ``generar(destino)`` escribe el archivo en ``destino`` y devuelve cuántas filas
    lleva. Antes de llamarla, ya en el hilo de la tarea, se vuelve a tomar
    ``huella``: si los archivos de la sesión cambiaron mientras la tarea esperaba en
    cola, acaba en error con ``RESULTADO_CADUCADO`` y ``mensaje_caducado`` en vez de
    mezclar datos nuevos con un resultado viejo. Se toma otra vez al terminar: si
    cambiaron mientras se generaba, el archivo podría llevar parte de cada versión, y
    también acaba en ``RESULTADO_CADUCADO`` (sin dejar el archivo).

    ``nombre`` puede ser una función de la huella tomada justo antes de generar: así
    lo que dice el nombre (la versión del base de Consolidar) y lo que se genera
    salen del mismo momento.

    Lanzarla borra la generación anterior del mismo trabajo en la sesión que terminó
    y nadie recogió (``_descartar_anteriores``).

    ``TRABAJO_LANZADO`` va antes de encolar (``lanzar_trabajo``): sin apunte, 503 y
    no se encola nada. En ``detalle``, nombres de archivo y el ``formato``; nunca un
    nombre de columna. Bloquea mientras apunta: desde una ruta ``def``.

    ``peso`` es la cola en que espera (``servicios/peso.py``: en ``.csv``, ligera; en
    ``.xlsx``, según las celdas) y ``cifra``, las celdas con que se estimó. Sin valor
    por defecto: cada descarga tiene que decir el suyo. ``decisiones``, cuántas filas
    (Cruzar) o grupos (Duplicados) decidió una persona, y ``quitadas``, las filas que no
    van en el archivo depurado, salen en los dos apuntes si hubo alguna. ``exclusiva``
    marca una copia grande con openpyxl (``servicios/peso.py``): nunca corre junto a otra
    igual. ``aviso`` dice, al terminar, qué del original no lleva el archivo.
    """
    antes = tomar_huella(huella)

    def tarea(informar: Callable[[str, int, int], None]) -> ArchivoGenerado:
        informar(FASE_GENERACION, 0, 0)
        ahora = tomar_huella(huella)
        if ahora != antes:
            raise ResultadoCaducado(mensaje_caducado)
        nombre_final = nombre(ahora) if callable(nombre) else nombre
        destino = sesion.ruta_descarga(secrets.token_urlsafe(12), extension)
        inicio = time.perf_counter()
        try:
            filas = generar(destino)
            if tomar_huella(huella) != ahora:
                raise ResultadoCaducado(mensaje_caducado)
        except BaseException:
            # Un archivo a medias no se queda ocupando el disco de la sesión.
            destino.unlink(missing_ok=True)
            raise
        segundos = time.perf_counter() - inicio
        tamano = destino.stat().st_size
        registro.info(
            "descarga generada (%s): %d filas, %d bytes, %.2f s", trabajo, filas, tamano, segundos
        )
        return ArchivoGenerado(
            ruta=destino,
            nombre=nombre_final,
            bytes=tamano,
            filas=filas,
            segundos=round(segundos, 2),
            trabajo=trabajo,
            decisiones=decisiones,
            quitadas=quitadas,
            aviso=aviso() if aviso is not None else None,
        )

    def cifras(generado: ArchivoGenerado) -> dict[str, object]:
        return {"filas": generado.filas}

    a_mano = {"decisiones": decisiones, "quitadas": quitadas}
    lanzada = lanzar_trabajo(
        apuntador,
        sesion,
        tarea,
        f"descarga de {trabajo}",
        trabajo=trabajo,
        detalle={**detalle, **{clave: cifra for clave, cifra in a_mano.items() if cifra}},
        cifras=cifras,
        peso=peso,
        cifra=cifra,
        exclusiva=exclusiva,
    )
    # Después de encolar: sin apunte (503) no se lanzó nada y la anterior sigue.
    _descartar_anteriores(sesion, trabajo)
    sesion.generaciones[lanzada.identificador] = trabajo
    return RespuestaLanzamientoTarea(id_tarea=lanzada.identificador, estado=lanzada.estado)


def _borrar_generado(sesion: Sesion, identificador: str, generado: ArchivoGenerado) -> bool:
    """Borra un archivo generado que nadie está descargando. Devuelve si lo borró.

    Uno que se está entregando no se toca: lo borra la propia descarga al terminar.
    """
    with sesion.cerrojo_descargas:
        descarga = sesion.descargas.get(identificador)
        if descarga is not None and descarga.sirviendo:
            return False
        if not generado.ruta.exists():
            return False
        try:
            generado.ruta.unlink()
        except OSError:
            return False  # en uso (Windows): el siguiente barrido lo vuelve a intentar
        sesion.descargas.pop(identificador, None)
        return True


def _olvidar(sesion: Sesion, identificador: str) -> None:
    """Saca de la sesión una generación que ya no tiene archivo (servida, borrada o
    fallida) y lleva más de ``minutos_conservar_generado`` terminada.

    Se hace una pasada del barrido después de quedarse sin archivo: entre tanto, su
    resultado todavía dice «ya se descargó o se borró; vuelva a generarlo». Una que se
    está entregando no se toca.
    """
    with sesion.cerrojo_descargas:
        descarga = sesion.descargas.get(identificador)
        if descarga is not None and descarga.sirviendo:
            return
        sesion.descargas.pop(identificador, None)
        sesion.generaciones.pop(identificador, None)
        # Como ``RegistroTareas.lanzar``, que añade bajo este cerrojo.
        with sesion.cerrojo_tareas:
            sesion.tareas.pop(identificador, None)


def _descartar_anteriores(sesion: Sesion, trabajo: str) -> None:
    """Las generaciones anteriores de ``trabajo`` que nadie ha recogido: fuera.

    Sólo las terminadas hace más de ``SEGUNDOS_PARA_RECOGER``. Una en cola o
    generándose no se cancela, ni se borra una recién terminada: la interfaz deja
    lanzar «Descargar y terminar» (en la cabecera) mientras el paso sigue su propia
    descarga, y cancelarla o borrarla la haría fallar ante quien la espera. Lo que
    quede sin recoger lo borra el barrido.
    """
    ahora = time.time()
    for identificador, suyo in list(sesion.generaciones.items()):
        tarea = sesion.tareas.get(identificador)
        if (
            suyo != trabajo
            or tarea is None
            or tarea.estado != ESTADO_COMPLETADO
            or tarea.terminada is None
            or ahora - tarea.terminada <= SEGUNDOS_PARA_RECOGER
            or not isinstance(tarea.resultado, ArchivoGenerado)
        ):
            continue
        _borrar_generado(sesion, identificador, tarea.resultado)


def barrer_generados(gestor: GestorSesiones, ahora: float | None = None) -> int:
    """Borra los archivos generados que terminaron hace más de
    ``minutos_conservar_generado`` y nadie ha pedido. Devuelve cuántos. Bloquea: en
    ``asyncio.to_thread``. Las generaciones que ya estaban sin archivo se olvidan
    (``_olvidar``), y también las canceladas en cola: ``Sesion.generaciones`` no crece
    sin fin.

    Tras recargar la página o «Dejar de esperar» nadie los descarga, y sin esto se
    quedaban en el disco hasta que caducaba la sesión (el peor caso, un ``.csv`` de
    566 MB). Su resultado, pedido después, dice que ya no está y que se vuelva a
    generar.
    """
    momento = time.time() if ahora is None else ahora
    limite = ajustes.minutos_conservar_generado * 60
    borrados = 0
    for sesion in gestor.todas():
        for identificador in list(sesion.generaciones):
            tarea = sesion.tareas.get(identificador)
            if tarea is None:
                sesion.generaciones.pop(identificador, None)
                continue
            if tarea.cancelada and tarea.estado == ESTADO_PENDIENTE:
                # Cancelada en cola: nunca tendrá archivo, y con el único hilo ocupado
                # puede seguir «pendiente» mucho tiempo. Se cuenta desde que se lanzó.
                if momento - tarea.creada > limite:
                    _olvidar(sesion, identificador)
                continue
            if (
                tarea.estado not in (ESTADO_COMPLETADO, ESTADO_ERROR)
                or tarea.terminada is None
                or momento - tarea.terminada <= limite
            ):
                continue
            generado = tarea.resultado if isinstance(tarea.resultado, ArchivoGenerado) else None
            if generado is not None and generado.ruta.exists():
                if _borrar_generado(sesion, identificador, generado):
                    borrados += 1
            else:
                _olvidar(sesion, identificador)
    if borrados:
        registro.info("barrido: %d descargas generadas sin pedir borradas", borrados)
    return borrados


def _subclases(clase: type[ErrorAplicacion]) -> Iterator[type[ErrorAplicacion]]:
    for subclase in clase.__subclasses__():
        yield subclase
        yield from _subclases(subclase)


def _error_de(tarea: Tarea) -> ErrorAplicacion:
    """El error con que acabó la tarea, con su código y su estado HTTP.

    El progreso ya trae ``codigo_error``; el resultado responde lo mismo, para que
    pedirlo tras una falla no dé un error genérico distinto (``DEMASIADAS_FILAS``
    sigue siendo ``DEMASIADAS_FILAS``).
    """
    mensaje = tarea.mensaje_error or "No se pudo generar el archivo. Vuelva a intentarlo."
    for clase in _subclases(ErrorAplicacion):
        # Sólo la que declara el código: una subclase que lo hereda no es la suya.
        if "codigo" in vars(clase) and clase.codigo == tarea.codigo_error:
            return clase(mensaje, tarea.detalle_error)
    return ErrorAplicacion(mensaje, tarea.detalle_error)


def _generacion(sesion: Sesion, id_generacion: str, trabajo: str) -> Tarea:
    """La tarea de una generación de ``trabajo``; con cualquier otro id, 404.

    El almacén de tareas lo comparten los trabajos y sus generaciones: sin esto, el id
    de un cruce en marcha daba su progreso, y el de uno con error, su error.
    """
    if sesion.generaciones.get(id_generacion) != trabajo:
        raise RecursoNoEncontrado("El archivo solicitado no existe en esta sesión.")
    return registro_tareas.obtener(sesion.tareas, id_generacion)


def resultado_generacion(sesion: Sesion, id_generacion: str, trabajo: str) -> RespuestaSalida:
    """El archivo ya generado, listo para ``GET /descargas/{id_generacion}``.

    Antes de terminar responde lo mismo que la copia marcada de Comparar (409
    ``CRUCE_EN_CURSO``). El id de otra clase de tarea, o de otro trabajo, da 404.
    """
    tarea = _generacion(sesion, id_generacion, trabajo)
    if tarea.estado == ESTADO_ERROR:
        raise _error_de(tarea)
    if tarea.estado != ESTADO_COMPLETADO:
        raise TareaNoTerminada("El archivo todavía se está preparando.")
    generado = tarea.resultado
    if not isinstance(generado, ArchivoGenerado) or generado.trabajo != trabajo:
        raise RecursoNoEncontrado("El archivo solicitado no existe en esta sesión.")
    with sesion.cerrojo_descargas:
        # Al descargarlo se borra (y el barrido borra el que nadie pide): pedir otra
        # vez el resultado no puede ofrecer una descarga que ya no existe.
        if not generado.ruta.exists():
            raise RecursoNoEncontrado(
                "El archivo ya se descargó o se borró del servidor. Vuelva a generarlo."
            )
        if id_generacion not in sesion.descargas:
            sesion.descargas[id_generacion] = Descarga(
                ruta=generado.ruta,
                nombre=generado.nombre,
                bytes=generado.bytes,
                trabajo=trabajo,
                decisiones=generado.decisiones,
                quitadas=generado.quitadas,
            )
    return RespuestaSalida(
        id_descarga=id_generacion,
        nombre_archivo=generado.nombre,
        bytes=generado.bytes,
        filas=generado.filas,
        segundos=generado.segundos,
        aviso=generado.aviso,
    )


def progreso_generacion(sesion: Sesion, id_generacion: str, trabajo: str) -> Progreso:
    """Estado de la generación. La interfaz lo consulta cada medio segundo."""
    return progreso_de(_generacion(sesion, id_generacion, trabajo))


def huella_parquets(sesion: Sesion, ranuras: tuple[str, ...]) -> tuple[object, ...]:
    """Qué archivos hay ahora en ``ranuras``: el Parquet se reescribe con cada
    subida o cambio de hoja, y su fecha y su tamaño lo delatan."""
    huella: list[object] = []
    for ranura in ranuras:
        datos = sesion.ruta_parquet(ranura).stat()
        huella += [ranura, datos.st_mtime_ns, datos.st_size]
    return tuple(huella)

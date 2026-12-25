"""Aplicación FastAPI de CRUCE_FUZZY.

Se ejecuta en un solo proceso (``uvicorn main:app``): el estado de las sesiones
y de las tareas vive en memoria y el trabajo pesado ya usa todos los núcleos
desde rapidfuzz, así que varios procesos no aportarían nada y romperían el
seguimiento del progreso.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import functools
import logging
import os
import re
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from config import ajustes
from errores import ErrorAplicacion
from rutas import (
    acceso,
    actividad,
    archivos,
    comparacion,
    configuracion,
    consolidacion,
    cruce,
    duplicados,
    estado,
    general,
    limpieza,
    reglas,
    revision,
    salida,
    union,
    usuarios,
)
from rutas.dependencias import (
    RUTAS_PUBLICAS,
    apuntar_sesion_retirada,
    comprobar_entrada,
    verificar_acceso,
)
from rutas.generacion import barrer_generados
from servicios import acceso as servicio_acceso
from servicios.actividad import PurgaDiaria, cola_apuntes
from servicios.registro_servidor import instalar_trazas_sin_datos
from servicios.sesiones import gestor
from servicios.tareas import registro_tareas

logging.basicConfig(
    level=ajustes.nivel_log,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
registro = logging.getLogger("cruce_fuzzy")
instalar_trazas_sin_datos()

# Las sesiones que caducan se apuntan en el registro de actividad (con el control activado).
gestor.al_retirar = apuntar_sesion_retirada

_IDENTIFICADORES = re.compile(r"/sesion/[A-Za-z0-9_-]{43}")
_USUARIOS_EN_RUTA = re.compile(r"(/api/usuarios/)[^/?#\s]+", re.IGNORECASE)
# El valor de cada parámetro de la consulta (``?columna=...``); el nombre se queda.
_VALORES_CONSULTA = re.compile(r"([?&][^=&#\s]*)=[^&#\s]*")


class DepurarIdentificadores(logging.Filter):
    """Quita los identificadores de sesión del registro de accesos.

    Uvicorn registra la ruta completa de cada petición, y el identificador de
    sesión viaja en la ruta: es la credencial que da acceso a los datos de esa
    sesión, así que no debe quedar escrita en ningún registro. Con el nombre de
    usuario de ``/api/usuarios/{usuario}`` pasa igual: los registros llevan
    metadatos, nunca nombres de personas. Y los valores de la consulta, que
    pueden ser datos del usuario (``.../perfil?columna=CURP``), se cambian por
    ``<…>``: se ve qué parámetro llegó, no qué decía.
    """

    def filter(self, evento: logging.LogRecord) -> bool:
        if evento.args and isinstance(evento.args, tuple):
            evento.args = tuple(
                self._depurar(valor) if isinstance(valor, str) else valor for valor in evento.args
            )
        return True

    @staticmethod
    def _depurar(valor: str) -> str:
        valor = _IDENTIFICADORES.sub("/sesion/<id>", valor)
        valor = _USUARIOS_EN_RUTA.sub(r"\1<usuario>", valor)
        if "?" in valor:
            ruta, _, consulta = valor.partition("?")
            valor = ruta + _VALORES_CONSULTA.sub(r"\1=<…>", "?" + consulta)
        return valor


logging.getLogger("uvicorn.access").addFilter(DepurarIdentificadores())

# fastexcel avisa por cada columna que llega entera vacía. En un archivo que se
# reparte precisamente para que la rellenen, eso es lo normal: sólo ensucia.
logging.getLogger("fastexcel.types.dtype").setLevel(logging.ERROR)

DIRECTORIO_FRONTEND = Path(__file__).resolve().parent.parent / "frontend" / "dist"


purga_diaria = PurgaDiaria()
"""La purga del registro de actividad, como mucho una vez al día (en el barrido)."""


def _purgar_actividad() -> None:
    """Con el control activo, purga el registro si toca. Bloquea: en ``asyncio.to_thread``."""
    if ajustes.autenticacion_activada:
        purga_diaria.ejecutar_si_toca(servicio_acceso.actividad())


async def _barrer_una_vez() -> None:
    """Una pasada del barrido: sesiones, descargas generadas sin pedir, entradas y, una
    vez al día, el registro.

    Cada parte por separado y fuera del bucle de eventos: si una falla, las demás
    se hacen igual.
    """
    try:
        await asyncio.to_thread(gestor.barrer)
    except Exception:
        registro.exception("falla durante el barrido de sesiones")
    try:
        await asyncio.to_thread(barrer_generados, gestor)
    except Exception:
        registro.exception("falla durante el barrido de las descargas generadas")
    try:
        await asyncio.to_thread(servicio_acceso.barrer)
    except Exception:
        registro.exception("falla durante el barrido de entradas")
    try:
        await asyncio.to_thread(_purgar_actividad)
    except Exception:
        registro.exception("falla durante la purga del registro de actividad")


async def _barrer_periodicamente() -> None:
    """Elimina las sesiones y las entradas caducadas cada cierto tiempo.

    Los intentos de entrada viejos no necesitan barrido aparte: el motor de
    usuarios los borra en cada intento nuevo.
    """
    while True:
        await asyncio.sleep(ajustes.intervalo_barrido_segundos)
        await _barrer_una_vez()


def _terminar_proceso(codigo: int) -> None:
    """Termina el proceso sin pasar por el ciclo de vida (las pruebas la sustituyen)."""
    os._exit(codigo)


def _abortar_arranque(error: ErrorAplicacion) -> None:
    """Un error previsto al arrancar (p. ej. la base de otra versión): su mensaje y fuera.

    Si se deja subir, Starlette y uvicorn lo escriben como una traza larga dentro
    del ciclo de vida y el mensaje en español queda enterrado. Aquí se escribe sólo
    el mensaje (que no lleva rutas: lo depura ``ErrorAplicacion``) y se termina con
    código 1. ``os._exit`` y no una excepción: cualquier excepción en el arranque
    acaba igualmente en esa traza. No queda nada que limpiar: aún no se atendió nada.
    """
    registro.critical("No se pudo arrancar CRUCE_FUZZY: %s", error.mensaje)
    for manejador in logging.getLogger().handlers:  # que llegue a la consola antes de salir
        manejador.flush()
    _terminar_proceso(1)


@contextlib.asynccontextmanager
async def ciclo_de_vida(app: FastAPI) -> AsyncIterator[None]:
    gestor.preparar()
    if ajustes.autenticacion_activada:
        # Al arrancar y no en la primera petición: si la base no se puede abrir,
        # se sabe ya, y no a la primera persona que intenta entrar.
        try:
            servicio_acceso.preparar_almacenes()
        except ErrorAplicacion as error:
            _abortar_arranque(error)
        registro.info("Control de acceso activado")
    registro.info(
        "CRUCE_FUZZY %s iniciado | temporales en %s | límite %d MB | caducidad %d min",
        ajustes.version,
        gestor.raiz,
        ajustes.tamano_maximo_mb,
        ajustes.minutos_expiracion_sesion,
    )
    barredor = asyncio.create_task(_barrer_periodicamente())
    try:
        yield
    finally:
        barredor.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await barredor
        # Lo en marcha se cancela y se espera (como mucho SEGUNDOS_CERRAR_TAREAS) a que
        # avise de su final, antes de cerrar la cola de apuntes; fuera del bucle.
        await asyncio.to_thread(registro_tareas.cerrar)
        gestor.eliminar_todas()
        # Lo que espera en la cola de apuntes (fin de trabajos, sesiones) se escribe
        # antes de cerrar la base, no contra una conexión ya cerrada.
        await asyncio.to_thread(cola_apuntes.cerrar)
        servicio_acceso.cerrar_almacenes()
        _cerrar_hilos_entradas()
        registro.info("CRUCE_FUZZY detenido; temporales eliminados")


app = FastAPI(
    title="CRUCE_FUZZY",
    description="Cruce de dos archivos tabulares por coincidencia difusa.",
    version=ajustes.version,
    lifespan=ciclo_de_vida,
    # Una barra final no redirige: la interfaz trataría el 307 como «Access caducado» (spec §5.3).
    redirect_slashes=False,
)


def respuesta_error(estado: int, contenido: dict[str, object]) -> JSONResponse:
    """Toda respuesta de error: el envoltorio de siempre y sin guardar en caché.

    ``no-store`` porque un error de acceso o de una sesión no debe quedarse en el
    navegador ni en un intermediario y servirse después en lugar de la respuesta
    buena (ni mostrarse a quien use el equipo luego).
    """
    return JSONResponse(
        status_code=estado, content=contenido, headers={"Cache-Control": "no-store"}
    )


def _error(codigo: str, mensaje: str) -> dict[str, object]:
    return {"error": {"codigo": codigo, "mensaje": mensaje, "detalle": None}}


# En minúsculas y sin barra final: así se comparan las direcciones que llegan.
_RUTAS_DOCUMENTACION = frozenset(
    ruta.rstrip("/").lower()
    for ruta in (app.openapi_url, app.docs_url, app.redoc_url, app.swagger_ui_oauth2_redirect_url)
    if ruta
)


class OcultarDocumentacion:
    """Con el control de acceso activo, la documentación de la API no existe (404).

    Se ve sin entrar y describe todas las rutas. Se decide en cada petición, y
    no al crear la aplicación con ``docs_url=None``, por lo mismo que
    ``verificar_acceso``: el ajuste se lee en un solo momento, el de atender, y
    no puede quedar a medias entre encendido y apagado. Con el control apagado,
    todo sigue como siempre. La dirección se compara sin mayúsculas ni barra
    final: hoy esas variantes ya no la sirven, pero no se depende de ello.
    """

    def __init__(self, aplicacion: ASGIApp) -> None:
        self.aplicacion = aplicacion

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and ajustes.autenticacion_activada
            and scope["path"].rstrip("/").lower() in _RUTAS_DOCUMENTACION
        ):
            respuesta = respuesta_error(
                404, _error("RECURSO_NO_ENCONTRADO", "El recurso solicitado no existe.")
            )
            await respuesta(scope, receive, send)
            return
        await self.aplicacion(scope, receive, send)


# Hilos sólo para comprobar la entrada. Con ``asyncio.to_thread`` compartía el grupo
# por defecto (8 hilos en la Raspberry) con las lecturas de las subidas, el informe y
# «Aplicar» de Consolidar: con 8 de ésos en marcha, todo /api esperaba, también los
# sondeos (medido: 2,8 s en vez de 4 ms). Comprobar una entrada tarda 0,1 ms.
HILOS_ENTRADAS = 4
_hilos_entradas: ThreadPoolExecutor | None = None


def _ejecutor_entradas() -> ThreadPoolExecutor:
    global _hilos_entradas
    if _hilos_entradas is None:
        _hilos_entradas = ThreadPoolExecutor(HILOS_ENTRADAS, thread_name_prefix="entradas")
    return _hilos_entradas


def _cerrar_hilos_entradas() -> None:
    global _hilos_entradas
    if _hilos_entradas is not None:
        _hilos_entradas.shutdown(wait=False)
        _hilos_entradas = None


class ExigirEntradaEnApi:
    """Con el control activo, ``/api`` sin entrar responde igual exista o no la ruta.

    Sin esto, una dirección inventada daba 404 (o 405, o una redirección por la
    barra final) y una real 401: se podían descubrir las rutas sin entrar. Aquí
    se comprueba la entrada *antes* de buscar la ruta, con la misma
    ``comprobar_entrada`` que usa ``verificar_acceso`` (503 sin administrador,
    401 sin entrada válida). Lo que depende de la ruta (el cambio de contraseña
    pendiente, el ``Origin``) lo sigue haciendo ``verificar_acceso``, que sigue
    siendo el punto de control de cada ruta. Sólo quedan fuera ``RUTAS_PUBLICAS``.
    """

    def __init__(self, aplicacion: ASGIApp) -> None:
        self.aplicacion = aplicacion

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and ajustes.autenticacion_activada:
            ruta = str(scope["path"])
            minusculas = ruta.lower()
            if (minusculas == "/api" or minusculas.startswith("/api/")) and (
                ruta not in RUTAS_PUBLICAS
            ):
                try:
                    # Lee (y a veces escribe) en SQLite: fuera del bucle de eventos, en
                    # sus propios hilos (con el contexto, como ``asyncio.to_thread``).
                    contexto = contextvars.copy_context()
                    await asyncio.get_running_loop().run_in_executor(
                        _ejecutor_entradas(),
                        functools.partial(contexto.run, comprobar_entrada, Request(scope)),
                    )
                except ErrorAplicacion as error:
                    respuesta = respuesta_error(error.estado_http, error.como_dict())
                    await respuesta(scope, receive, send)
                    return
        await self.aplicacion(scope, receive, send)


def _host_sin_puerto(host: str) -> str:
    """``Host`` en minúsculas y sin puerto (``[::1]:8000`` -> ``[::1]``)."""
    host = host.strip().lower()
    if host.startswith("["):
        return host[: host.find("]") + 1] if "]" in host else host
    return host.partition(":")[0]


class ComprobarHost:
    """Rechaza (400) una petición cuyo ``Host`` no es de los ``hosts_permitidos``.

    Es el más externo de todos: un ``Host`` ajeno se corta antes de CORS y de la
    exigencia de entrada. Con la lista vacía no hace nada. El ajuste se lee en
    cada petición, como en ``OcultarDocumentacion``.
    """

    def __init__(self, aplicacion: ASGIApp) -> None:
        self.aplicacion = aplicacion

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket") and ajustes.hosts_permitidos:
            host = ""
            for nombre, valor in scope.get("headers", []):
                if nombre == b"host":
                    host = _host_sin_puerto(valor.decode("latin-1"))
                    break
            # Un permitido que queda vacío (un IPv6 sin corchetes, «::1») no cuenta: si
            # contara, dejaría pasar las peticiones con el Host vacío o sin él.
            permitidos = {
                limpio for limpio in map(_host_sin_puerto, ajustes.hosts_permitidos) if limpio
            }
            if host not in permitidos:
                if scope["type"] == "http":
                    respuesta = respuesta_error(
                        400,
                        _error(
                            "HOST_NO_PERMITIDO",
                            "Esta dirección no es la del servidor. Entre con la dirección "
                            "que le dio quien lo instaló.",
                        ),
                    )
                    await respuesta(scope, receive, send)
                else:
                    await send({"type": "websocket.close", "code": 1008})
                return
        await self.aplicacion(scope, receive, send)


class NoAlmacenarApi:
    """Toda respuesta de ``/api`` lleva ``Cache-Control: no-store`` si no la trae ya.

    Es el segundo cerrojo junto a la regla de caché de Cloudflare (spec del acceso
    desde fuera, §5.3.1): si esa regla faltara o se desajustara, ni Cloudflare ni
    otro intermediario guardarían datos de personas, descargas incluidas. Se pone
    aquí y no en cada ruta para no depender de acordarse. Fuera de ``/api`` (la
    interfaz y sus archivos con huella) no se toca: ésos sí se pueden guardar.
    """

    def __init__(self, aplicacion: ASGIApp) -> None:
        self.aplicacion = aplicacion

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.aplicacion(scope, receive, send)
            return
        ruta = str(scope["path"]).lower()
        if ruta != "/api" and not ruta.startswith("/api/"):
            await self.aplicacion(scope, receive, send)
            return

        async def enviar(mensaje: Message) -> None:
            if mensaje["type"] == "http.response.start":
                cabeceras = MutableHeaders(scope=mensaje)
                if "cache-control" not in cabeceras:
                    cabeceras["Cache-Control"] = "no-store"
            await send(mensaje)

        await self.aplicacion(scope, receive, enviar)


# Un nombre o una IPv4, con puerto o sin él. Una IPv6 entre corchetes no cabe en una
# fuente de la CSP (el navegador la ignoraría y no cargaría la interfaz): 'self'.
_ORIGEN_VALIDO = re.compile(r"[A-Za-z0-9.\-]{1,253}(:[0-9]{1,5})?")


def politica_contenido(esquema: str, host: str) -> str:
    """La ``Content-Security-Policy`` de las respuestas: sólo lo de CRUCE_FUZZY.

    Los scripts, sólo de ``/assets/`` (los de la interfaz construida) y de
    ``/tema-inicial.js``, del mismo origen. No basta ``'self'``: Cloudflare puede
    inyectar en la página scripts suyos servidos desde el propio dominio
    (``/cdn-cgi/…``: Rocket Loader, la ofuscación de correos) además de los de
    otros dominios (el beacon de su analítica RUM, que pasó en la primera
    instalación real). Una fuente con ruta exige el origen entero, que se toma de
    la petición (la IP, el nombre de fuera o 127.0.0.1 con su puerto). Si el Host
    no parece un nombre de servidor (o es una IPv6), ``'self'``: deja pasar los
    ``/cdn-cgi/`` del propio dominio, pero no rompe nada.
    Ningún ``'unsafe-inline'`` ni ``'unsafe-eval'``. Las imágenes ``data:`` son
    los iconos del CSS.
    """
    if esquema in ("http", "https") and _ORIGEN_VALIDO.fullmatch(host):
        origen = f"{esquema}://{host}"
        scripts = f"{origen}/assets/ {origen}/tema-inicial.js"
    else:
        scripts = "'self'"
    return "; ".join(
        (
            "default-src 'self'",
            f"script-src {scripts}",
            "style-src 'self'",
            "img-src 'self' data:",
            "font-src 'self'",
            "connect-src 'self'",
            "object-src 'none'",
            "base-uri 'none'",
            "form-action 'self'",
            "frame-ancestors 'none'",
        )
    )


class PoliticaContenido:
    """Toda respuesta lleva la ``Content-Security-Policy`` de ``politica_contenido``.

    Con ella el navegador no ejecuta lo que un intermediario meta en la página
    (Cloudflare, con una opción del panel encendida por error). Es el segundo
    cerrojo de la regla de apagar esas opciones (README, «Terminar en el panel de
    Cloudflare»). Fuera queda la documentación de la API (sólo con el control
    apagado): FastAPI la carga de un CDN y se rompería. Una respuesta que ya trae
    la suya no se toca.
    """

    def __init__(self, aplicacion: ASGIApp) -> None:
        self.aplicacion = aplicacion

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or str(scope["path"]).rstrip("/").lower() in _RUTAS_DOCUMENTACION
        ):
            await self.aplicacion(scope, receive, send)
            return
        host = ""
        for nombre, valor in scope.get("headers", []):
            if nombre == b"host":
                host = valor.decode("latin-1").strip()
                break
        politica = politica_contenido(str(scope.get("scheme", "")), host)

        async def enviar(mensaje: Message) -> None:
            if mensaje["type"] == "http.response.start":
                cabeceras = MutableHeaders(scope=mensaje)
                if "content-security-policy" not in cabeceras:
                    cabeceras["Content-Security-Policy"] = politica
            await send(mensaje)

        await self.aplicacion(scope, receive, enviar)


app.add_middleware(OcultarDocumentacion)
app.add_middleware(ExigirEntradaEnApi)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(ajustes.origenes_cors),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)
# Antes que ComprobarHost: así también lo llevan las respuestas de los middlewares de arriba.
app.add_middleware(NoAlmacenarApi)
app.add_middleware(PoliticaContenido)
# El último que se añade es el más externo: se comprueba el Host antes que nada.
app.add_middleware(ComprobarHost)


# ---------------------------------------------------------------------------
# Errores: siempre el mismo envoltorio y siempre en español
# ---------------------------------------------------------------------------


@app.exception_handler(ErrorAplicacion)
async def manejar_error_aplicacion(_: Request, error: ErrorAplicacion) -> JSONResponse:
    return respuesta_error(error.estado_http, error.como_dict())


@app.exception_handler(RequestValidationError)
async def manejar_error_validacion(_: Request, error: RequestValidationError) -> JSONResponse:
    campos = ", ".join(
        str(parte) for fallo in error.errors()[:3] for parte in fallo.get("loc", ())[1:]
    )
    return respuesta_error(
        422,
        {
            "error": {
                "codigo": "DATOS_INVALIDOS",
                "mensaje": "La petición tiene datos incorrectos o incompletos.",
                "detalle": f"revise: {campos}" if campos else None,
            }
        },
    )


@app.exception_handler(StarletteHTTPException)
async def manejar_error_http(_: Request, error: StarletteHTTPException) -> JSONResponse:
    """Da el mismo envoltorio a los errores que genera el propio framework.

    Así el frontend puede leer siempre ``error.codigo`` y ``error.mensaje``, sea
    cual sea el origen de la falla.
    """
    mensajes = {
        404: "El recurso solicitado no existe.",
        405: "La operación solicitada no está permitida en esta dirección.",
        413: "El archivo enviado es demasiado grande.",
    }
    codigos = {404: "RECURSO_NO_ENCONTRADO", 405: "METODO_NO_PERMITIDO"}
    return respuesta_error(
        error.status_code,
        _error(
            codigos.get(error.status_code, "ERROR_HTTP"),
            mensajes.get(error.status_code, "No se pudo completar la operación."),
        ),
    )


@app.exception_handler(Exception)
async def manejar_error_inesperado(_: Request, error: Exception) -> JSONResponse:
    registro.exception("error no controlado")
    return respuesta_error(
        500,
        _error(
            "ERROR_INTERNO",
            "Se produjo un error inesperado. Vuelva a intentarlo; si persiste, "
            "avise al administrador.",
        ),
    )


# ---------------------------------------------------------------------------
# Rutas
# ---------------------------------------------------------------------------

# Fuera del control de acceso: la salud (para quien vigila el servicio) y las
# rutas de acceso, que declaran su propia dependencia (para entrar no se puede
# exigir haber entrado). Todo lo demás pasa por verificar_acceso (y antes, por
# ExigirEntradaEnApi, que no deja distinguir sin entrar una ruta real de otra
# inventada).
app.include_router(general.router_salud, prefix="/api")
app.include_router(acceso.router, prefix="/api")

for enrutador in (
    general.router,
    archivos.router,
    cruce.router,
    salida.router,
    salida.router_descargas,
    consolidacion.router,
    configuracion.router,
    duplicados.router,
    comparacion.router,
    union.router,
    limpieza.router,
    reglas.router,
    revision.router,
    usuarios.router,
    actividad.router,
    estado.router,
):
    app.include_router(enrutador, prefix="/api", dependencies=[Depends(verificar_acceso)])


class InterfazConstruida(StaticFiles):
    """La interfaz construida, con su caché dicha a mano.

    Lo de ``/assets/`` lleva la huella de su contenido en el nombre (Vite), así que
    nunca cambia: el navegador lo guarda un año sin volver a preguntar. Lo demás
    (``index.html``, ``tema-inicial.js``) se vuelve a comprobar en cada carga
    (``no-cache``, con su ``ETag``): sin decirlo, el navegador lo guardaba un rato a su
    criterio y, tras actualizar la Raspberry, podía seguir con un ``index.html`` que
    pide archivos que ya no existen. Una respuesta que no es el archivo (un 404) no se
    marca para guardar."""

    async def get_response(self, path: str, scope: Scope) -> Any:
        respuesta = await super().get_response(path, scope)
        if respuesta.status_code in (200, 304):
            # La ruta llega con el separador del sistema («assets\…» en Windows).
            if Path(path).parts[:1] == ("assets",):
                respuesta.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            else:
                respuesta.headers["Cache-Control"] = "no-cache"
        return respuesta


# El frontend construido se sirve desde el mismo origen: sin CORS en producción.
if DIRECTORIO_FRONTEND.is_dir():
    app.mount("/", InterfazConstruida(directory=DIRECTORIO_FRONTEND, html=True), name="frontend")

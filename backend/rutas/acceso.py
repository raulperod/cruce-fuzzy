"""Rutas de acceso: entrar, salir, quién soy y cambiar la contraseña.

Este enrutador se incluye **sin** la dependencia global de ``main.py``, porque
para entrar no se puede exigir haber entrado. Cada ruta declara lo suyo: las
que necesitan a la persona usan ``UsuarioActual``, que es el mismo
``verificar_acceso`` de todas las demás; ``entrar`` hace a mano las
comprobaciones que le tocan (administrador, origen y, con la cookie segura,
que no se entre por http:// desde otro equipo).

Son rutas síncronas a propósito: scrypt, al entrar y al cambiar la contraseña,
es trabajo de CPU, y FastAPI las ejecuta en su grupo de hilos sin bloquear el
bucle de eventos.

Los registros llevan sólo qué pasó, nunca un nombre de usuario. El registro de
actividad (``Apuntador``) sí lleva quién y desde qué equipo; de un intento fallido,
el usuario sólo si la cuenta existe (lo tecleado a veces es una contraseña).
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Request, Response, status

from config import ajustes
from errores import (
    ConexionNoSegura,
    CredencialesIncorrectas,
    CuentaBloqueada,
    DemasiadosIntentos,
    NoAutenticado,
)
from modelos.acceso import (
    LimitesAcceso,
    SolicitudCambioContrasena,
    SolicitudEntrar,
    YoRespuesta,
)
from rutas.dependencias import (
    Apuntador,
    ApuntadorActual,
    UsuarioActual,
    admite_cambio_pendiente,
    comprobar_administrador,
    comprobar_origen,
    exigir_control_activado,
    ip_de,
    no_almacenar,
    nombre_cookie,
)
from servicios.acceso import almacenes
from servicios.sesiones import gestor
from servicios.usuarios import Usuario

registro = logging.getLogger("cruce_fuzzy.acceso")

router = APIRouter(prefix="/acceso", tags=["acceso"], dependencies=[Depends(no_almacenar)])


def _limites() -> LimitesAcceso:
    return LimitesAcceso(
        longitud_minima_contrasena=ajustes.longitud_minima_contrasena,
        longitud_maxima_contrasena=ajustes.longitud_maxima_contrasena,
        minutos_expiracion_sesion=ajustes.minutos_expiracion_sesion,
        tamano_maximo_mb=ajustes.tamano_maximo_mb,
        dias_navegador_confianza=ajustes.dias_navegador_confianza,
    )


def _apuntar_bloqueo_de_equipo(error: DemasiadosIntentos, ip: str) -> None:
    """El bloqueo de un equipo para todos los nombres, sólo cuando lo pone este intento.

    Ya está escrito cuando se apunta: se reintenta y, si no, se cuenta perdido. Sin
    usuario (no es de ninguna cuenta: la IP del apunte dice qué equipo). Si el mismo
    fallo bloqueó también ese nombre en ese equipo, se apunta además su
    ``CUENTA_BLOQUEADA``, con el usuario sólo si la cuenta existe.
    """
    if error.bloquea_ahora:
        Apuntador("", ip).apuntar_sin_fallar(
            "EQUIPO_BLOQUEADO", detalle={"minutos": error.minutos}, resultado="fallo"
        )
    if error.minutos_cuenta:
        Apuntador(error.usuario_existente, ip).apuntar_sin_fallar(
            "CUENTA_BLOQUEADA", detalle={"minutos": error.minutos_cuenta}, resultado="fallo"
        )


def _apuntar_si_se_evaluo(
    error: CuentaBloqueada | DemasiadosIntentos, apuntador: Apuntador, tipo: str
) -> None:
    """Un intento que se evaluó, aunque responda con un bloqueo que puso otra petición
    mientras se calculaba scrypt, se apunta como el fallo que fue (``motivo_fallo``).
    Uno rechazado antes de evaluarse, con el bloqueo ya puesto, no deja nada. Como
    cualquier fallo, sin apunte no se responde (503)."""
    if error.motivo_fallo:
        apuntador.apuntar(tipo, detalle={"motivo": error.motivo_fallo}, resultado="fallo")


def _yo(usuario: Usuario | None) -> YoRespuesta:
    if usuario is None:
        return YoRespuesta(autenticacion=False, limites=_limites())
    return YoRespuesta(
        autenticacion=True,
        usuario=usuario.usuario,
        nombre=usuario.nombre,
        papel=usuario.papel,
        debe_cambiar=usuario.debe_cambiar,
        limites=_limites(),
    )


# Los navegadores aceptan una cookie ``Secure`` en el propio equipo aunque sea
# por http (lo tratan como contexto seguro); en cualquier otra dirección, no.
_EQUIPO_PROPIO = frozenset({"localhost", "127.0.0.1", "::1", "[::1]"})


def exigir_conexion_segura(peticion: Request) -> None:
    """Con ``cookie_segura``, no se entra por http:// salvo en el propio equipo.

    El navegador descartaría la cookie en silencio, pero la entrada quedaría
    abierta en la base hasta caducar. Se rechaza antes de comprobar nada (ni
    gasta un intento ni un scrypt). El esquema es el de la petición: detrás de
    un proxy con TLS hace falta que uvicorn lea sus cabeceras (pieza 2).
    """
    if not ajustes.cookie_segura or peticion.url.scheme == "https":
        return
    if (peticion.url.hostname or "").lower() in _EQUIPO_PROPIO:
        return
    raise ConexionNoSegura(
        "Para entrar hay que abrir la aplicación con una dirección https://. Si en "
        "esta red todavía no hay HTTPS, quien administra el servidor puede poner "
        "CRUCE_COOKIE_SEGURA=false, sólo en una red de confianza."
    )


def _exigir_usuario(usuario: Usuario | None) -> Usuario:
    # Con el control activado verificar_acceso nunca devuelve None; esto es el
    # cinturón por si alguna vez se llamara sin él.
    if usuario is None:
        raise NoAutenticado("Su sesión terminó o todavía no ha entrado. Vuelva a entrar.")
    return usuario


def _poner_cookie(respuesta: Response, codigo: str, *, confianza: bool) -> None:
    # Sin max_age ni expires: la cookie dura lo que el navegador abierto, y la
    # caducidad de verdad la decide el servidor con la entrada. Con «Confiar en
    # este navegador», los días de la entrada, para que sobreviva a cerrarlo; la
    # entrada sigue mandando (salir o cambiar la contraseña la cortan igual).
    respuesta.set_cookie(
        nombre_cookie(),
        codigo,
        max_age=ajustes.dias_navegador_confianza * 86_400 if confianza else None,
        path="/",
        httponly=True,
        samesite="strict",
        secure=ajustes.cookie_segura,
    )


def _borrar_cookie(respuesta: Response) -> None:
    respuesta.delete_cookie(
        nombre_cookie(),
        path="/",
        httponly=True,
        samesite="strict",
        secure=ajustes.cookie_segura,
    )


@router.post(
    "/entrar",
    response_model=YoRespuesta,
    dependencies=[
        Depends(exigir_control_activado),
        Depends(comprobar_administrador),
        Depends(comprobar_origen),
        Depends(exigir_conexion_segura),
    ],
)
def entrar(solicitud: SolicitudEntrar, peticion: Request, respuesta: Response) -> YoRespuesta:
    """Comprueba usuario y contraseña y abre una entrada (la cookie).

    Cada intento queda en el registro de actividad, salvo los que llegan con la
    cuenta o el equipo ya bloqueados (sólo se apunta el que bloquea: reintentar sin
    parar no llena la tabla). Los intentos se cuentan por nombre y equipo (la IP), y
    además por equipo con cualquier nombre (``DemasiadosIntentos``, 429). Si el apunte
    no se puede escribir, la respuesta es 503 ``SERVIDOR_OCUPADO`` (también en un
    intento fallido), salvo el de un bloqueo: ése ya está escrito cuando se apunta,
    así que se reintenta y, si no, se cuenta perdido.
    Al entrar, la entrada nueva, el cierre de la que traía el navegador y el apunte
    ``ENTRADA`` van en una sola transacción: sin apunte no se entra ni se pierde la
    entrada anterior.
    """
    usuarios, entradas = almacenes()
    ip = ip_de(peticion)
    try:
        usuario, sello = usuarios.comprobar_con_sello(
            solicitud.usuario, solicitud.contrasena, equipo=ip
        )
    except DemasiadosIntentos as error:
        registro.info("entrada rechazada: equipo bloqueado")
        _apuntar_bloqueo_de_equipo(error, ip)
        _apuntar_si_se_evaluo(error, Apuntador(error.usuario_existente, ip), "ENTRADA_FALLIDA")
        raise
    except CuentaBloqueada as error:
        registro.info("entrada rechazada: cuenta bloqueada")
        _apuntar_si_se_evaluo(error, Apuntador(error.usuario_existente, ip), "ENTRADA_FALLIDA")
        if error.bloquea_ahora:
            # El bloqueo ya está escrito: ocurrió y no se deshace. Con la base ocupada
            # no es un 503, sino el 403 de siempre y un apunte perdido que se cuenta.
            Apuntador(error.usuario_existente, ip).apuntar_sin_fallar(
                "CUENTA_BLOQUEADA", detalle={"minutos": error.minutos}, resultado="fallo"
            )
        raise
    except CredencialesIncorrectas as error:
        registro.info("entrada fallida")
        Apuntador(error.usuario_existente, ip).apuntar(
            "ENTRADA_FALLIDA", detalle={"motivo": error.codigo}, resultado="fallo"
        )
        raise
    apuntador = Apuntador(usuario.usuario, ip)
    try:
        # Con el sello: si la contraseña cambió desde comprobar, no se abre. La
        # entrada que traía el navegador se cierra: no se dejan entradas
        # huérfanas abiertas hasta que caduquen.
        codigo = entradas.abrir(
            usuario.usuario,
            sello=sello,
            reemplaza=peticion.cookies.get(nombre_cookie()),
            al_escribir=apuntador.en_transaccion(
                "ENTRADA", detalle={"confianza": int(solicitud.confiar)}
            ),
            confianza=solicitud.confiar,
        )
    except CredencialesIncorrectas as error:
        registro.info("entrada fallida: la contraseña cambió al entrar")
        apuntador.apuntar("ENTRADA_FALLIDA", detalle={"motivo": error.codigo}, resultado="fallo")
        raise
    _poner_cookie(respuesta, codigo, confianza=solicitud.confiar)
    registro.info("entrada correcta")
    return _yo(usuario)


@router.get("/yo", response_model=YoRespuesta)
@admite_cambio_pendiente
def yo(usuario: UsuarioActual) -> YoRespuesta:
    """Quién está dentro. Con el control activado y sin entrada, 401."""
    return _yo(usuario)


@router.post(
    "/salir",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(exigir_control_activado)],
)
@admite_cambio_pendiente
def salir(
    usuario: UsuarioActual, apuntador: ApuntadorActual, peticion: Request, respuesta: Response
) -> None:
    """Cierra esta entrada, borra la cookie y elimina las sesiones de trabajo de la persona.

    La salida ya ocurrió cuando se apunta: si la base está ocupada no se impide,
    se reintenta y, si aun así no se puede, se cuenta como apunte perdido. Las
    sesiones borradas se apuntan igual pero en la cola de apuntes: con la base
    ocupada, no se espera 5 s por cada una.
    """
    dentro = _exigir_usuario(usuario)
    _, entradas = almacenes()
    entradas.cerrar(peticion.state.codigo_entrada)
    eliminadas = gestor.eliminar_de(dentro.usuario)
    apuntador.apuntar_sin_fallar("SALIDA")
    for identificador in eliminadas:
        apuntador.apuntar_diferido(
            "SESION_BORRADA",
            sesion=identificador,
            detalle={"dueno": dentro.usuario, "motivo": "SALIDA"},
        )
    _borrar_cookie(respuesta)
    registro.info("salida (%d sesiones de trabajo eliminadas)", len(eliminadas))


@router.post(
    "/contrasena",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(exigir_control_activado)],
)
@admite_cambio_pendiente
def cambiar_contrasena(
    solicitud: SolicitudCambioContrasena,
    usuario: UsuarioActual,
    apuntador: ApuntadorActual,
    peticion: Request,
) -> None:
    """Cambia la contraseña propia; quita el «debe cambiar» y cierra las otras entradas.

    También con el cambio pendiente: es justo para eso. La entrada actual sigue
    abierta; las demás de la persona (otros navegadores) se cierran.

    El cambio y su apunte ``CONTRASENA_CAMBIADA`` van en la misma transacción: sin
    apunte, la contraseña no cambia. Una contraseña actual errónea se apunta como
    ``CONTRASENA_CAMBIADA`` con ``resultado="fallo"``, y el intento fallido que bloquea la
    cuenta, como ``CUENTA_BLOQUEADA`` (los intentos con la cuenta ya bloqueada, no).
    """
    dentro = _exigir_usuario(usuario)
    usuarios, _entradas = almacenes()
    try:
        # Las otras entradas se cierran en la misma transacción que el cambio, salvo
        # la propia: sólo con el código que verificar_acceso ya validó en esta
        # petición. Una que se abra después con la contraseña vieja ya no se crea
        # (``entrar`` la abre con el sello).
        cerradas = usuarios.cambiar_contrasena(
            dentro.usuario,
            solicitud.actual,
            solicitud.nueva,
            al_escribir=apuntador.en_transaccion("CONTRASENA_CAMBIADA"),
            cerrar_otras_salvo=peticion.state.codigo_entrada,
            equipo=apuntador.ip,
        )
    except CuentaBloqueada as error:
        # Sólo el par: el tope del equipo no cuenta aquí (``cambiar_contrasena``).
        _apuntar_si_se_evaluo(error, apuntador, "CONTRASENA_CAMBIADA")
        if error.bloquea_ahora:
            # Como al entrar: el bloqueo ya ocurrió.
            apuntador.apuntar_sin_fallar(
                "CUENTA_BLOQUEADA", detalle={"minutos": error.minutos}, resultado="fallo"
            )
        raise
    except CredencialesIncorrectas as error:
        apuntador.apuntar(
            "CONTRASENA_CAMBIADA", detalle={"motivo": error.codigo}, resultado="fallo"
        )
        raise
    registro.info("contraseña cambiada (%d entradas cerradas)", cerradas)

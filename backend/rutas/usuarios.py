"""Administración de usuarios: altas, bajas, restablecer la contraseña y desbloquear.

Sólo para administradores y sólo con el control de acceso activado (apagado,
no hay usuarios y las rutas responden 404). Este enrutador se incluye con la
dependencia global ``verificar_acceso``, así que sin entrada dan 401 y con el
cambio de contraseña pendiente, 403, como todas las demás.

Son rutas síncronas a propósito: scrypt (alta y restablecer) es trabajo de CPU
y FastAPI las ejecuta en su grupo de hilos.

Cortar el acceso de alguien (desactivarlo o restablecerle la contraseña) cierra
todas sus entradas. Desactivarlo además elimina sus sesiones de trabajo, como
«Salir», para que sus archivos no queden en el servidor hasta caducar.

Los registros llevan sólo qué pasó, nunca un nombre de usuario ni una contraseña.

Cada cambio queda además en el registro de actividad, con quién lo hizo, sobre
quién y qué campos (nunca sus valores), **en la misma transacción que el
cambio** (``al_escribir`` de ``AlmacenUsuarios``): o se confirman los dos o
ninguno. Si el apunte no se puede escribir, la respuesta es 503
``SERVIDOR_OCUPADO`` y la cuenta queda como estaba (spec §4.1).
"""

from __future__ import annotations

import logging
import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, Path

from errores import RecursoNoEncontrado
from modelos.acceso import (
    ContrasenaTemporalRespuesta,
    SolicitudAlta,
    SolicitudModificar,
    UsuarioListado,
)
from rutas.dependencias import (
    AdministradorActual,
    ApuntadorActual,
    exigir_control_activado,
    no_almacenar,
)
from servicios.acceso import almacenes
from servicios.sesiones import gestor
from servicios.usuarios import (
    AlEscribir,
    EstadoCuenta,
    Usuario,
    contrasena_temporal,
    normalizar_usuario,
)

registro = logging.getLogger("cruce_fuzzy.usuarios")

# no_almacenar: las respuestas de alta y restablecer llevan una contraseña temporal.
router = APIRouter(
    prefix="/usuarios",
    tags=["usuarios"],
    dependencies=[Depends(exigir_control_activado), Depends(no_almacenar)],
)

NombreUsuario = Annotated[str, Path(min_length=1, max_length=200)]


def _listado(usuario: Usuario) -> UsuarioListado:
    return UsuarioListado(
        usuario=usuario.usuario,
        nombre=usuario.nombre,
        papel=usuario.papel,
        activo=usuario.activo,
        bloqueado_hasta=usuario.bloqueado_hasta,
        ultimo_acceso=usuario.ultimo_acceso,
    )


@router.get("", response_model=list[UsuarioListado])
def listar(_: AdministradorActual) -> list[UsuarioListado]:
    """Todas las cuentas, con su estado (nunca contraseñas ni hashes)."""
    usuarios, _entradas = almacenes()
    return [_listado(u) for u in usuarios.listar()]


@router.post("", response_model=ContrasenaTemporalRespuesta, status_code=201)
def dar_de_alta(
    solicitud: SolicitudAlta, _: AdministradorActual, apuntador: ApuntadorActual
) -> ContrasenaTemporalRespuesta:
    """Crea la cuenta con una contraseña temporal que obliga a cambiarla al entrar.

    Sin contraseña en la petición, el servidor propone una. Se devuelve **una
    sola vez**: no se guarda en claro.
    """
    usuarios, _entradas = almacenes()
    temporal = solicitud.contrasena or contrasena_temporal()
    # ``sobre`` lleva el usuario como se guarda (en minúsculas); si no es válido,
    # ``crear`` lo rechaza antes de abrir la transacción y no se apunta nada.
    creado = usuarios.crear(
        solicitud.usuario,
        solicitud.nombre,
        solicitud.papel,
        temporal,
        debe_cambiar=True,
        al_escribir=apuntador.en_transaccion(
            "USUARIO_ALTA", detalle={"sobre": normalizar_usuario(solicitud.usuario)}
        ),
    )
    registro.info("usuario creado (papel %s)", creado.papel)
    return ContrasenaTemporalRespuesta(usuario=creado.usuario, contrasena_temporal=temporal)


@router.patch("/{usuario}", response_model=UsuarioListado)
def modificar(
    usuario: NombreUsuario,
    solicitud: SolicitudModificar,
    _: AdministradorActual,
    apuntador: ApuntadorActual,
) -> UsuarioListado:
    """Cambia el nombre, el papel o si está activa. Desactivar corta su acceso.

    Se apunta lo que de verdad cambió: ``USUARIO_CAMBIO`` con los campos (nombre,
    papel) y ``USUARIO_BAJA`` o ``USUARIO_REACTIVADO``. Lo que ya era así no.
    """
    usuarios, _entradas = almacenes()
    sobre = normalizar_usuario(usuario)
    # Qué se apuntará depende de la cuenta leída dentro de la transacción, pero los
    # apuntes posibles se preparan (y se validan, y se resuelve el registro) aquí,
    # antes de abrirla: dentro, con el cerrojo tomado, sólo se escribe.
    cambio: dict[tuple[str, ...], AlEscribir | None] = {
        campos: apuntador.en_transaccion(
            "USUARIO_CAMBIO", detalle={"sobre": sobre, "cambios": list(campos)}
        )
        for campos in (("nombre",), ("papel",), ("nombre", "papel"))
    }
    baja = apuntador.en_transaccion("USUARIO_BAJA", detalle={"sobre": sobre})
    reactivado = apuntador.en_transaccion("USUARIO_REACTIVADO", detalle={"sobre": sobre})

    def apuntar(conexion: sqlite3.Connection, antes: EstadoCuenta, despues: EstadoCuenta) -> None:
        campos = tuple(
            campo
            for campo, cambia in (
                ("nombre", antes.nombre != despues.nombre),
                ("papel", antes.papel != despues.papel),
            )
            if cambia
        )
        pendientes = [cambio.get(campos)]
        if antes.activo and not despues.activo:
            pendientes.append(baja)
        elif not antes.activo and despues.activo:
            pendientes.append(reactivado)
        for apunte in pendientes:
            if apunte is not None:
                apunte(conexion)

    # Al desactivarla, ``modificar`` cierra sus entradas en la misma transacción.
    modificado = usuarios.modificar(
        usuario,
        nombre=solicitud.nombre,
        papel=solicitud.papel,
        activo=solicitud.activo,
        al_escribir=apuntar,
    )
    # Toda cuenta que queda inactiva, no sólo la que se acaba de dar de baja: es más
    # amplio a propósito. Con una que ya lo estaba (se le cambia el nombre o el papel)
    # no suele encontrar nada que borrar, pero si quedara alguna sesión de trabajo suya
    # (abierta justo antes de la baja), tampoco debe seguir en el servidor.
    if not modificado.activo:
        # Justo tras confirmar, y sin tocar la base: nada puede fallar entre medias y
        # dejar sus sesiones de trabajo y sus tareas en el servidor.
        eliminadas = gestor.eliminar_de(modificado.usuario)
        # Ya ocurrió (la baja está confirmada): con reintento y sin hacer esperar la
        # respuesta, en la cola de apuntes.
        for identificador in eliminadas:
            apuntador.apuntar_diferido(
                "SESION_BORRADA",
                sesion=identificador,
                detalle={"dueno": modificado.usuario, "motivo": "BAJA"},
            )
        registro.info("usuario desactivado (%d sesiones de trabajo eliminadas)", len(eliminadas))
    else:
        registro.info("usuario modificado")
    return _listado(modificado)


@router.post("/{usuario}/restablecer", response_model=ContrasenaTemporalRespuesta)
def restablecer(
    usuario: NombreUsuario, _: AdministradorActual, apuntador: ApuntadorActual
) -> ContrasenaTemporalRespuesta:
    """Pone una contraseña temporal, cierra todas las entradas de esa persona y la devuelve."""
    usuarios, _entradas = almacenes()
    persona = usuarios.obtener(usuario)
    if persona is None:
        raise RecursoNoEncontrado("No existe ese usuario.")
    temporal = contrasena_temporal()
    # poner_contrasena cierra sus entradas en la misma transacción que el cambio,
    # y una entrada que se abra después con la contraseña vieja ya no se crea
    # (``AlmacenEntradas.abrir`` comprueba la contraseña que se validó).
    cerradas = usuarios.poner_contrasena(
        persona.usuario,
        temporal,
        debe_cambiar=True,
        al_escribir=apuntador.en_transaccion(
            "CONTRASENA_RESTABLECIDA", detalle={"sobre": persona.usuario}
        ),
    )
    registro.info("contraseña restablecida (%d entradas cerradas)", cerradas)
    return ContrasenaTemporalRespuesta(usuario=persona.usuario, contrasena_temporal=temporal)


@router.post("/{usuario}/desbloquear", response_model=UsuarioListado)
def desbloquear(
    usuario: NombreUsuario, _: AdministradorActual, apuntador: ApuntadorActual
) -> UsuarioListado:
    """Levanta el bloqueo por intentos fallidos."""
    usuarios, _entradas = almacenes()
    # 404 si no existe: el error sale dentro de la transacción, antes de apuntar.
    desbloqueado = usuarios.desbloquear(
        usuario,
        al_escribir=apuntador.en_transaccion(
            "USUARIO_DESBLOQUEADO", detalle={"sobre": normalizar_usuario(usuario)}
        ),
    )
    registro.info("usuario desbloqueado")
    return _listado(desbloqueado)

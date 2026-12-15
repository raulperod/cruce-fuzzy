"""Esquemas de entrada y salida del control de acceso."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

# Topes de lo que se acepta antes de mirar nada. Las reglas de verdad (3-40
# caracteres el usuario, 10-128 la contraseña) las aplica el motor de usuarios
# con su mensaje propio; estos sólo impiden que llegue un texto desmesurado.
# Al entrar, el usuario puede traer espacios en los extremos: se recortan.
_MAX_USUARIO = 200
_MAX_CONTRASENA = 1024


class SolicitudEntrar(BaseModel):
    usuario: str = Field(min_length=1, max_length=_MAX_USUARIO)
    contrasena: str = Field(min_length=1, max_length=_MAX_CONTRASENA)
    # «Confiar en este navegador»: la entrada vale dias_navegador_confianza.
    confiar: bool = False


class SolicitudCambioContrasena(BaseModel):
    actual: str = Field(min_length=1, max_length=_MAX_CONTRASENA)
    nueva: str = Field(min_length=1, max_length=_MAX_CONTRASENA)


class LimitesAcceso(BaseModel):
    """Cifras de ``config.py`` que la interfaz anuncia y comprueba antes de enviar.

    Vienen del servidor para que la pantalla no tenga su propia copia: si se
    cambian en la instalación, la interfaz las dice bien sin recompilarla.
    """

    longitud_minima_contrasena: int
    longitud_maxima_contrasena: int
    minutos_expiracion_sesion: int
    tamano_maximo_mb: int
    dias_navegador_confianza: int


class YoRespuesta(BaseModel):
    """Quién está dentro. Con el control apagado, ``autenticacion`` es ``False``
    y sólo vienen los límites."""

    autenticacion: bool
    usuario: str | None = None
    nombre: str | None = None
    papel: Literal["administrador", "usuario"] | None = None
    debe_cambiar: bool = False
    limites: LimitesAcceso


# --- Administración de usuarios ---------------------------------------------
# Los límites de verdad (3-40 caracteres el usuario, 80 el nombre) los aplica el
# motor con su mensaje propio; aquí sólo se acota lo que llega.
_MAX_NOMBRE = 200


class SolicitudAlta(BaseModel):
    """Alta de una persona. Sin contraseña, el servidor propone una temporal."""

    usuario: str = Field(min_length=1, max_length=_MAX_USUARIO)
    nombre: str = Field(min_length=1, max_length=_MAX_NOMBRE)
    papel: Literal["administrador", "usuario"]
    contrasena: str | None = Field(default=None, min_length=1, max_length=_MAX_CONTRASENA)


class SolicitudModificar(BaseModel):
    """Cambios a una cuenta; lo que no se envía no se toca."""

    nombre: str | None = Field(default=None, min_length=1, max_length=_MAX_NOMBRE)
    papel: Literal["administrador", "usuario"] | None = None
    activo: bool | None = None


class UsuarioListado(BaseModel):
    usuario: str
    nombre: str
    papel: Literal["administrador", "usuario"]
    activo: bool
    bloqueado_hasta: datetime | None = None
    ultimo_acceso: datetime | None = None


class ContrasenaTemporalRespuesta(BaseModel):
    """La contraseña temporal se entrega una sola vez: no se guarda en claro."""

    usuario: str
    contrasena_temporal: str

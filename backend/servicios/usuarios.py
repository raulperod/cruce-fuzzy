"""Usuarios, contraseñas y bloqueo por intentos.

No importa FastAPI. Toda escritura va bajo el cerrojo y dentro de una
transacción; scrypt, que es lo lento, se calcula siempre fuera del cerrojo
para no frenar a los demás.

Los intentos fallidos se cuentan en la tabla ``intentos``, sin relación con
``usuarios``: la fila de cada intento no lleva el nombre, sino el HMAC-SHA256 del
nombre ya normalizado (sin espacios en los extremos y en minúsculas), con una
clave al azar de la instalación guardada en ``meta``. Así cuentan igual los
nombres que no existen, y lo tecleado en el campo del usuario (a veces una
contraseña) no queda escrito en la base. Un nombre inexistente, uno desactivado
y uno real con la contraseña mal hacen el mismo trabajo y se bloquean igual, así
que ni las respuestas ni el tiempo dicen cuáles existen. El intento se *reserva*
antes de calcular scrypt: peticiones simultáneas no pueden evaluar más de
``intentos_antes_de_bloquear`` contraseñas por ventana.

Desde la versión 3 del esquema cada fila es de un par (nombre, *equipo*): el equipo
es la IP del cliente, también como HMAC con la misma clave. Así el bloqueo de un
nombre sólo frena al equipo desde el que se falló: quien conoce el nombre de otra
persona ya no puede dejarla fuera mandando contraseñas malas, porque ella entra
desde su equipo. Para quien prueba un nombre distinto en cada intento hay además
una fila por equipo con el nombre vacío (``_TODOS_LOS_NOMBRES``): cuenta los fallos
de ese equipo con cualquier nombre y, al llegar a ``intentos_por_equipo``, lo
bloquea para todos (``DemasiadosIntentos``), antes de gastar scrypt.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import logging
import math
import re
import secrets
import sqlite3
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, TypeVar, cast, get_args

from config import ajustes
from errores import (
    ContrasenaNoValida,
    CredencialesIncorrectas,
    CuentaBloqueada,
    DemasiadosIntentos,
    RecursoNoEncontrado,
    UltimoAdministrador,
    UsuarioNoValido,
    UsuarioYaExiste,
)
from servicios.base_datos import (
    ahora_utc,
    crear_clave_intentos,
    huella_entrada,
    iso_utc,
    transaccion,
)

registro = logging.getLogger("cruce_fuzzy.usuarios")

Papel = Literal["administrador", "usuario"]

# Lo que sigue es el *formato*, no un ajuste: cambiarlo en una instalación con
# usuarios dejaría sin entrar a todos (el hash guardado ya no se reconocería) o
# contradiría los mensajes de la interfaz. Por eso no vive en config.py; los
# límites y costes que sí se ajustan (scrypt, longitudes, topes) están allí.
# Las reglas del usuario: las repiten los mensajes de error y la interfaz.
PATRON_USUARIO = re.compile(r"[a-z0-9._-]{3,40}")
# Sin 0 O 1 l I: se dictan por teléfono o se copian a mano.
_ALFABETO_TEMPORAL = "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
# Bytes del derivado de scrypt dentro de cada hash guardado.
_LONGITUD_HASH = 32
MENSAJE_CREDENCIALES = "Usuario o contraseña incorrectos"
# El equipo de quien no llega por la red (los comandos de consola y las llamadas
# directas al almacén). Ninguna IP se escribe así, así que no se confunde con una.
EQUIPO_CONSOLA = "consola"
# La columna ``usuario`` de la fila que cuenta los fallos de un equipo con cualquier
# nombre. Un HMAC nunca es vacío, así que no choca con la fila de ningún nombre.
_TODOS_LOS_NOMBRES = ""

_SELECT_USUARIO = (
    "SELECT u.usuario, u.nombre, u.papel, u.activo, u.debe_cambiar, "
    "u.creado, u.ultimo_acceso FROM usuarios u"
)


@dataclass(frozen=True)
class Usuario:
    """Un usuario tal como lo ve el resto de la aplicación: nunca lleva el hash."""

    usuario: str
    nombre: str
    papel: Papel
    activo: bool
    debe_cambiar: bool
    bloqueado_hasta: datetime | None
    creado: datetime
    ultimo_acceso: datetime | None


@dataclass(frozen=True)
class EstadoCuenta:
    """Lo que la administración puede cambiar de una cuenta, antes o después de un cambio."""

    nombre: str
    papel: Papel
    activo: bool


AlEscribir = Callable[[sqlite3.Connection], None]
"""Lo que se hace al final de la transacción de un cambio, antes de confirmarlo.

Para apuntarlo en el registro de actividad en la misma transacción
(``AlmacenActividad.apuntar_en``): si falla, ``transaccion`` deshace también el
cambio y no queda un cambio sin apunte.
"""

AlModificar = Callable[[sqlite3.Connection, EstadoCuenta, EstadoCuenta], None]
"""Como ``AlEscribir``, con la cuenta antes y después (leída dentro de la transacción)."""


_ErrorAcceso = TypeVar(
    "_ErrorAcceso", bound=CredencialesIncorrectas | CuentaBloqueada | DemasiadosIntentos
)
_AvisoBloqueo = CuentaBloqueada | DemasiadosIntentos


def _con_usuario(error: _ErrorAcceso, existente: str) -> _ErrorAcceso:
    """Anota en el error si la cuenta existe (su nombre) o no (vacío), para el registro
    de actividad: ahí sólo se guarda lo tecleado si es un usuario que existe."""
    error.usuario_existente = existente
    return error


def contrasena_temporal() -> str:
    """Contraseña propuesta al dar de alta o restablecer."""
    return "".join(
        secrets.choice(_ALFABETO_TEMPORAL) for _ in range(ajustes.longitud_contrasena_temporal)
    )


def _calcular_scrypt(contrasena: str, sal: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        contrasena.encode("utf-8", errors="surrogatepass"),
        salt=sal,
        n=n,
        r=r,
        p=p,
        dklen=_LONGITUD_HASH,
        maxmem=256 * n * r + (1 << 20),
    )


def _codificar(contrasena: str) -> str:
    n, r, p = ajustes.scrypt_n, ajustes.scrypt_r, ajustes.scrypt_p
    sal = secrets.token_bytes(ajustes.longitud_sal)
    derivado = _calcular_scrypt(contrasena, sal, n, r, p)
    b64 = base64.b64encode
    return f"scrypt${n}${r}${p}${b64(sal).decode()}${b64(derivado).decode()}"


def _parametros(almacenado: str) -> tuple[int, int, int] | None:
    """``(n, r, p)`` de un hash guardado, o ``None`` si no es legible."""
    try:
        formato, texto_n, texto_r, texto_p, _sal, _hash = almacenado.split("$")
        n, r, p = int(texto_n), int(texto_r), int(texto_p)
    except ValueError:
        return None
    parametros = (n, r, p)
    # scrypt sólo admite un n potencia de 2 mayor que 1: otro valor haría que
    # hashlib fallara (antes de calcular nada) en vez de devolver «no coincide».
    if formato != "scrypt" or not (
        2 <= n <= ajustes.scrypt_n_maximo
        and n & (n - 1) == 0
        and 0 < r <= ajustes.scrypt_r_maximo
        and 0 < p <= ajustes.scrypt_p_maximo
    ):
        return None
    return parametros


def _verificar(contrasena: str, almacenado: str) -> bool:
    """Compara en tiempo constante; un hash ilegible no coincide con nada.

    Todo lo que puede fallar al leer el hash se lee *antes* de scrypt, y si
    falla se gasta un scrypt de relleno con los parámetros actuales: un hash
    roto tarda lo mismo que uno válido y el tiempo no lo distingue.
    """
    parametros = _parametros(almacenado)
    try:
        if parametros is None:
            raise ValueError("formato")
        partes = almacenado.split("$")
        sal = base64.b64decode(partes[4], validate=True)
        esperado = base64.b64decode(partes[5], validate=True)
        # Si aun así scrypt rechaza los parámetros, lo hace antes de calcular.
        derivado = _calcular_scrypt(contrasena, sal, *parametros)
    except ValueError:
        # Sin el usuario ni el hash: sólo que hay algo roto que revisar.
        registro.warning("Un hash de contraseña guardado no se pudo interpretar")
        _calcular_scrypt(
            contrasena,
            bytes(ajustes.longitud_sal),
            ajustes.scrypt_n,
            ajustes.scrypt_r,
            ajustes.scrypt_p,
        )
        return False
    return hmac.compare_digest(derivado, esperado)


def normalizar_usuario(usuario: str) -> str:
    """El usuario como se guarda y se busca: sin espacios en los extremos y en minúsculas."""
    return usuario.strip().lower()


def _validar_usuario(usuario: str) -> str:
    # Al dar de alta no se recortan espacios: un usuario con ellos es un error de
    # quien lo escribe, no algo que corregir en silencio (al entrar sí se recortan).
    normal = usuario.lower()
    if not PATRON_USUARIO.fullmatch(normal):
        raise UsuarioNoValido(
            "El usuario debe tener entre 3 y 40 caracteres: letras sin tilde ni ñ, "
            "números, punto, guion o guion bajo, y sin espacios."
        )
    return normal


def _validar_nombre(nombre: str) -> str:
    limpio = nombre.strip()
    maximo = ajustes.longitud_maxima_nombre
    if not 1 <= len(limpio) <= maximo:
        raise UsuarioNoValido(f"El nombre debe tener entre 1 y {maximo} caracteres.")
    return limpio


def _validar_papel(papel: str) -> Papel:
    if papel not in get_args(Papel):
        raise UsuarioNoValido("El papel debe ser «administrador» o «usuario».")
    return cast(Papel, papel)


def _validar_contrasena(contrasena: str, usuario: str) -> None:
    minimo = ajustes.longitud_minima_contrasena
    maximo = ajustes.longitud_maxima_contrasena
    if len(contrasena) < minimo:
        raise ContrasenaNoValida(f"La contraseña debe tener al menos {minimo} caracteres.")
    if len(contrasena) > maximo:
        raise ContrasenaNoValida(f"La contraseña no puede tener más de {maximo} caracteres.")
    if contrasena.lower() == usuario:
        raise ContrasenaNoValida("La contraseña no puede ser igual al nombre de usuario.")


def equipo_de(direccion: str) -> str:
    """El equipo que cuenta para los intentos, a partir de la IP del cliente.

    * Una IPv6 cuenta por su red /64: es lo que suele tener cada equipo o cada casa, y
      con la dirección literal bastaría cambiarla dentro de esa red para esquivar los
      dos topes.
    * Una IPv4 escrita como IPv6 («mapeada», ``::ffff:a.b.c.d``) es esa IPv4.
    * Una IPv4, tal cual.
    * Lo que no es una IP, tal cual: ``EQUIPO_CONSOLA`` y la cadena vacía. Vacía sale de
      ``ip_de`` sólo si la petición no trae cliente (``request.client`` es ``None``),
      y entonces todas esas peticiones comparten equipo; detrás de uvicorn por TCP
      (también desde Caddy o el túnel, que llegan por 127.0.0.1 con la IP real en sus
      cabeceras) siempre lo hay.
    """
    texto = direccion.strip()
    if texto.startswith("[") and texto.endswith("]"):
        texto = texto[1:-1]
    try:
        ip = ipaddress.ip_address(texto)
    except ValueError:
        return direccion
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
        # Sin la zona («%eth0»): no forma parte de la red.
        sin_zona = ipaddress.IPv6Address(int(ip))
        return str(ipaddress.IPv6Network((sin_zona, 64), strict=False))
    return str(ip)


def nombres_de_cuentas(conexion: sqlite3.Connection) -> dict[str, str]:
    """El nombre actual de cada cuenta, por su usuario (para mostrar el registro).

    Sólo eso: ni papel, ni estado, ni bloqueos. Sólo lee, así que vale también para la
    conexión de sólo lectura de la consola (``herramientas.actividad``).
    """
    filas = conexion.execute("SELECT usuario, nombre FROM usuarios").fetchall()
    return {str(usuario): str(nombre) for usuario, nombre in filas}


def _fecha(texto: str | None) -> datetime | None:
    return None if texto is None else datetime.fromisoformat(texto)


class AlmacenUsuarios:
    """Usuarios guardados en SQLite.

    ``cerrojo`` es el del proceso y debe compartirse con cualquier otro almacén
    que use la misma conexión (las entradas).
    """

    def __init__(
        self,
        conexion: sqlite3.Connection,
        cerrojo: threading.Lock,
        reloj: Callable[[], datetime] = ahora_utc,
    ) -> None:
        self._conexion = conexion
        self._cerrojo = cerrojo
        self._reloj = reloj
        # Hash de relleno: con un usuario inexistente se gasta el mismo scrypt
        # que con uno real, para que el tiempo no delate cuáles existen.
        self._hash_relleno = _codificar(secrets.token_urlsafe(16))
        self._clave_hmac = self._cargar_clave_hmac()

    # --- Utilidades internas ----------------------------------------------

    def _cargar_clave_hmac(self) -> bytes:
        """Clave al azar de esta instalación.

        La crea ``abrir_base`` junto con el esquema, así que aquí basta con
        leerla: arrancar no necesita escribir y no falla si otro proceso (el
        comando de consola) retiene la escritura en ese momento. Sólo si faltara
        (una conexión abierta por otra vía) se crea, ya con una transacción.
        """
        with self._cerrojo:
            fila = self._conexion.execute(
                "SELECT valor FROM meta WHERE clave = 'clave_intentos'"
            ).fetchone()
        if fila is None:
            with self._transaccion() as conexion:
                crear_clave_intentos(conexion)
                fila = conexion.execute(
                    "SELECT valor FROM meta WHERE clave = 'clave_intentos'"
                ).fetchone()
        return bytes(fila[0])

    def _transaccion(self) -> AbstractContextManager[sqlite3.Connection]:
        """Transacción de escritura bajo el cerrojo; nunca queda abierta."""
        return transaccion(self._conexion, self._cerrojo)

    def _fila(self, usuario: str) -> tuple[object, ...] | None:
        """Fila del usuario con su hash en la última posición."""
        with self._cerrojo:
            return cast(
                tuple[object, ...] | None,
                self._conexion.execute(
                    "SELECT usuario, activo, hash_contrasena FROM usuarios WHERE usuario = ?",
                    (usuario,),
                ).fetchone(),
            )

    def _como_usuario(self, fila: tuple[object, ...], bloqueado_hasta: str | None) -> Usuario:
        bloqueado = _fecha(bloqueado_hasta)
        if bloqueado is not None and bloqueado <= self._reloj():
            bloqueado = None
        return Usuario(
            usuario=cast(str, fila[0]),
            nombre=cast(str, fila[1]),
            papel=cast(Papel, fila[2]),
            activo=bool(fila[3]),
            debe_cambiar=bool(fila[4]),
            bloqueado_hasta=bloqueado,
            creado=cast(datetime, _fecha(cast(str, fila[5]))),
            ultimo_acceso=_fecha(cast(str | None, fila[6])),
        )

    def _minutos_que_quedan(self, bloqueado_hasta: str | None) -> int | None:
        """Los minutos (redondeados hacia arriba) de un bloqueo vigente, o ``None``."""
        hasta = _fecha(bloqueado_hasta)
        ahora = self._reloj()
        if hasta is None or hasta <= ahora:
            return None
        return max(1, math.ceil((hasta - ahora).total_seconds() / 60))

    def _aviso_bloqueo(
        self, bloqueado_hasta: str | None, bloquea_ahora: bool = False
    ) -> CuentaBloqueada | None:
        """El aviso con los minutos que quedan, o ``None`` si no hay bloqueo vigente.

        ``bloquea_ahora``: el bloqueo lo acaba de poner este intento. Sólo ése se
        apunta en el registro de actividad; los que llegan con la cuenta ya
        bloqueada no, para que reintentar sin parar no llene la tabla.
        """
        minutos = self._minutos_que_quedan(bloqueado_hasta)
        if minutos is None:
            return None
        palabra = "minuto" if minutos == 1 else "minutos"
        aviso = CuentaBloqueada(
            f"Demasiados intentos fallidos. Por seguridad, la cuenta está bloqueada; "
            f"vuelva a intentarlo en {minutos} {palabra} o pida a un administrador "
            "que la desbloquee."
        )
        aviso.minutos = minutos
        aviso.bloquea_ahora = bloquea_ahora
        return aviso

    def _aviso_equipo(
        self, bloqueado_hasta: str | None, bloquea_ahora: bool = False
    ) -> DemasiadosIntentos | None:
        """Como ``_aviso_bloqueo``, del equipo entero: no nombra ninguna cuenta."""
        minutos = self._minutos_que_quedan(bloqueado_hasta)
        if minutos is None:
            return None
        palabra = "minuto" if minutos == 1 else "minutos"
        aviso = DemasiadosIntentos(
            "Demasiados intentos fallidos desde este equipo. Espere "
            f"{minutos} {palabra} e inténtelo de nuevo."
        )
        aviso.minutos = minutos
        aviso.bloquea_ahora = bloquea_ahora
        return aviso

    def _clave_intentos(self, normal: str) -> str:
        return hmac.new(
            self._clave_hmac, normal.encode("utf-8", "surrogatepass"), "sha256"
        ).hexdigest()

    def _clave_equipo(self, equipo: str) -> str:
        """El equipo (la IP) como se guarda: el HMAC de ``equipo_de``, nunca en claro.

        Con un prefijo propio, para que el HMAC de una IP nunca coincida con el de
        un nombre escrito igual.
        """
        normal = equipo_de(equipo)
        return hmac.new(
            self._clave_hmac, b"equipo\0" + normal.encode("utf-8", "surrogatepass"), "sha256"
        ).hexdigest()

    @staticmethod
    def _leer_intentos(
        conexion: sqlite3.Connection, clave: str, equipo: str
    ) -> tuple[int, str | None] | None:
        fila = conexion.execute(
            "SELECT fallos, bloqueado_hasta FROM intentos WHERE usuario = ? AND equipo = ?",
            (clave, equipo),
        ).fetchone()
        return None if fila is None else (int(fila[0]), fila[1])

    def _reservar_en(
        self,
        conexion: sqlite3.Connection,
        clave: str,
        equipo: str,
        fila: tuple[int, str | None] | None,
        limite: int,
    ) -> str | None:
        """Cuenta un intento más en la fila (``clave``, ``equipo``) y devuelve hasta
        cuándo queda bloqueada si con él pasa de ``limite``.

        ``ultimo`` (desde cuándo cuenta la ventana) sólo se pone al empezar de cero; en
        una fila que ya existe lo mueven los fallos (``_fallo_en``), no la reserva. Si
        cada reserva lo moviera, también la de un acierto, alguien que entra cada pocos
        minutos desde una IP compartida mantendría viva la fila del equipo y los fallos
        de todo el día se sumarían hasta bloquearlo.
        """
        ahora = self._reloj()
        # Sin fila, o con un bloqueo ya cumplido: se empieza de cero.
        de_cero = fila is None or fila[1] is not None
        fallos = 1 if de_cero else cast(tuple[int, str | None], fila)[0] + 1
        hasta = None
        if fallos > limite:
            hasta = iso_utc(ahora + timedelta(minutes=ajustes.minutos_bloqueo))
        conexion.execute(
            "INSERT INTO intentos (usuario, equipo, fallos, bloqueado_hasta, ultimo) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT (usuario, equipo) DO UPDATE SET "
            "fallos = excluded.fallos, bloqueado_hasta = excluded.bloqueado_hasta, "
            "ultimo = CASE WHEN ? THEN excluded.ultimo ELSE intentos.ultimo END",
            (clave, equipo, fallos, hasta, iso_utc(ahora), int(de_cero or hasta is not None)),
        )
        return hasta

    def _reservar_intento(
        self, clave: str, equipo: str, con_equipo: bool = True
    ) -> _AvisoBloqueo | None:
        """Cuenta el intento *antes* de evaluarlo, para el par y para el equipo.

        Devuelve el aviso (sin evaluar nada) si ya hay un bloqueo vigente del equipo
        o del par, o si este intento pasa de un límite, que entonces lo pone. Si no,
        el intento queda contado en los dos y se puede evaluar. Un intento rechazado
        por un bloqueo vigente no cuenta en ninguno: no gasta nada que haya que frenar.
        Con ``con_equipo=False`` (cambiar la contraseña) sólo cuenta y mira el par.
        """
        ahora = self._reloj()
        with self._transaccion() as conexion:
            # Las filas viejas se barren aquí para que la tabla no crezca sin límite.
            conexion.execute(
                "DELETE FROM intentos WHERE ultimo < ? "
                "AND (bloqueado_hasta IS NULL OR bloqueado_hasta <= ?)",
                (iso_utc(ahora - timedelta(minutes=ajustes.minutos_bloqueo)), iso_utc(ahora)),
            )
            del_equipo = None
            if con_equipo:
                del_equipo = self._leer_intentos(conexion, _TODOS_LOS_NOMBRES, equipo)
                if del_equipo is not None:
                    aviso_equipo = self._aviso_equipo(del_equipo[1])
                    if aviso_equipo is not None:
                        return aviso_equipo
            del_par = self._leer_intentos(conexion, clave, equipo)
            if del_par is not None:
                aviso = self._aviso_bloqueo(del_par[1])
                if aviso is not None:
                    return aviso
            if con_equipo:
                hasta_equipo = self._reservar_en(
                    conexion, _TODOS_LOS_NOMBRES, equipo, del_equipo, ajustes.intentos_por_equipo
                )
                if hasta_equipo is not None:
                    return self._aviso_equipo(hasta_equipo, bloquea_ahora=True)
            hasta = self._reservar_en(
                conexion, clave, equipo, del_par, ajustes.intentos_antes_de_bloquear
            )
        return self._aviso_bloqueo(hasta, bloquea_ahora=hasta is not None)

    def _fallo_en(
        self,
        conexion: sqlite3.Connection,
        clave: str,
        equipo: str,
        limite: int,
    ) -> tuple[str | None, bool]:
        """Un fallo ya reservado en la fila: ``(bloqueado_hasta, bloquea_ahora)``."""
        ahora = self._reloj()
        fila = self._leer_intentos(conexion, clave, equipo)
        if fila is None:  # la borró un desbloqueo mientras se calculaba scrypt
            return None, False
        hasta = fila[1]
        if self._minutos_que_quedan(hasta) is None and fila[0] >= limite:
            hasta = iso_utc(ahora + timedelta(minutes=ajustes.minutos_bloqueo))
            conexion.execute(
                "UPDATE intentos SET bloqueado_hasta = ?, ultimo = ? "
                "WHERE usuario = ? AND equipo = ?",
                (hasta, iso_utc(ahora), clave, equipo),
            )
            return hasta, True
        conexion.execute(
            "UPDATE intentos SET ultimo = ? WHERE usuario = ? AND equipo = ?",
            (iso_utc(ahora), clave, equipo),
        )
        return hasta, False

    def _intento_fallido(
        self, clave: str, equipo: str, con_equipo: bool = True
    ) -> _AvisoBloqueo | None:
        """Una contraseña evaluada y errónea: bloquea el par, el equipo o los dos si con
        ella se llega a su límite (``con_equipo=False``: sólo el par).

        Si el aviso que sale no lo puso este intento (lo puso otra petición mientras se
        calculaba scrypt), lleva ``motivo_fallo``: el intento sí se evaluó y se apunta
        como un fallo normal.
        """
        hasta_equipo: str | None = None
        bloquea_equipo = False
        with self._transaccion() as conexion:
            hasta, bloquea_ahora = self._fallo_en(
                conexion, clave, equipo, ajustes.intentos_antes_de_bloquear
            )
            if con_equipo:
                hasta_equipo, bloquea_equipo = self._fallo_en(
                    conexion, _TODOS_LOS_NOMBRES, equipo, ajustes.intentos_por_equipo
                )
        aviso_equipo = self._aviso_equipo(hasta_equipo, bloquea_equipo)
        aviso = self._aviso_bloqueo(hasta, bloquea_ahora)
        elegido: _AvisoBloqueo | None = aviso
        if aviso_equipo is not None and (bloquea_equipo or aviso is None):
            # Si el mismo fallo bloqueó también el nombre, se dice para apuntarlo: los
            # dos bloqueos ya están escritos.
            if aviso is not None and aviso.bloquea_ahora:
                aviso_equipo.minutos_cuenta = aviso.minutos
            elegido = aviso_equipo
        # Lo que puso este mismo fallo ya se apunta como bloqueo; lo demás, como fallo.
        bloqueo_propio = elegido is not None and (
            elegido.bloquea_ahora
            or (isinstance(elegido, DemasiadosIntentos) and elegido.minutos_cuenta > 0)
        )
        if elegido is not None and not bloqueo_propio:
            elegido.motivo_fallo = CredencialesIncorrectas.codigo
        return elegido

    def _bloqueo_vigente(
        self, conexion: sqlite3.Connection, clave: str, equipo: str, con_equipo: bool = True
    ) -> _AvisoBloqueo | None:
        """El bloqueo que otra petición pudo poner mientras se calculaba scrypt.

        La contraseña ya se evaluó (y era la buena): el aviso lleva su propio código como
        ``motivo_fallo``, para apuntar el intento.
        """
        aviso: _AvisoBloqueo | None = None
        if con_equipo:
            del_equipo = self._leer_intentos(conexion, _TODOS_LOS_NOMBRES, equipo)
            aviso = self._aviso_equipo(None if del_equipo is None else del_equipo[1])
        if aviso is None:
            del_par = self._leer_intentos(conexion, clave, equipo)
            aviso = self._aviso_bloqueo(None if del_par is None else del_par[1])
        if aviso is not None:
            aviso.motivo_fallo = aviso.codigo
        return aviso

    def _acierto(
        self, conexion: sqlite3.Connection, clave: str, equipo: str, con_equipo: bool = True
    ) -> None:
        """Una contraseña correcta: olvida los fallos de ese par y devuelve al equipo el
        intento que se le reservó.

        Sólo de ese par: si el acierto borrara los de los demás equipos, la persona
        que entra desde el suyo le devolvería a quien la ataca desde otro sus cinco
        intentos cada vez. Y al equipo sólo se le descuenta este intento, sin borrarle
        los fallos: con una cuenta propia, alguien podría entrar con ella cada pocos
        intentos para no llegar nunca al tope probando otros nombres.
        """
        conexion.execute("DELETE FROM intentos WHERE usuario = ? AND equipo = ?", (clave, equipo))
        if not con_equipo:  # a la fila del equipo no se le reservó nada
            return
        conexion.execute(
            "UPDATE intentos SET fallos = MAX(fallos - 1, 0) "
            "WHERE usuario = ? AND equipo = ? AND bloqueado_hasta IS NULL",
            (_TODOS_LOS_NOMBRES, equipo),
        )

    def _olvidar_intentos(self, conexion: sqlite3.Connection, clave: str) -> None:
        """Olvida los fallos de un nombre desde **todos** los equipos (alta, desbloqueo,
        contraseña puesta por la administración). Las filas de los equipos no se tocan:
        no son de ninguna cuenta."""
        conexion.execute("DELETE FROM intentos WHERE usuario = ?", (clave,))

    def _hay_otro_administrador(self, conexion: sqlite3.Connection, usuario: str) -> bool:
        fila = conexion.execute(
            "SELECT 1 FROM usuarios WHERE papel = 'administrador' AND activo = 1 "
            "AND usuario != ? LIMIT 1",
            (usuario,),
        ).fetchone()
        return fila is not None

    # --- Consultas --------------------------------------------------------

    def hay_administrador(self) -> bool:
        with self._cerrojo:
            fila = self._conexion.execute(
                "SELECT 1 FROM usuarios WHERE papel = 'administrador' AND activo = 1 LIMIT 1"
            ).fetchone()
        return fila is not None

    def listar(self) -> list[Usuario]:
        with self._cerrojo:
            filas = self._conexion.execute(f"{_SELECT_USUARIO} ORDER BY u.usuario").fetchall()
            bloqueos = dict(
                self._conexion.execute(
                    # Bloqueada si lo está desde algún equipo: el bloqueo que más dura.
                    "SELECT usuario, MAX(bloqueado_hasta) FROM intentos "
                    "WHERE bloqueado_hasta IS NOT NULL AND usuario != ? GROUP BY usuario",
                    (_TODOS_LOS_NOMBRES,),
                ).fetchall()
            )
        return [
            self._como_usuario(f, bloqueos.get(self._clave_intentos(cast(str, f[0]))))
            for f in filas
        ]

    def nombres(self) -> dict[str, str]:
        """El nombre actual de cada cuenta (``nombres_de_cuentas``)."""
        with self._cerrojo:
            return nombres_de_cuentas(self._conexion)

    def obtener(self, usuario: str) -> Usuario | None:
        with self._cerrojo:
            fila = self._conexion.execute(
                f"{_SELECT_USUARIO} WHERE u.usuario = ?", (normalizar_usuario(usuario),)
            ).fetchone()
            if fila is None:
                return None
            bloqueo = self._conexion.execute(
                "SELECT MAX(bloqueado_hasta) FROM intentos WHERE usuario = ?",
                (self._clave_intentos(fila[0]),),
            ).fetchone()
        return self._como_usuario(fila, None if bloqueo is None else bloqueo[0])

    # --- Altas y accesos --------------------------------------------------

    def crear(
        self,
        usuario: str,
        nombre: str,
        papel: Papel,
        contrasena: str,
        debe_cambiar: bool,
        al_escribir: AlEscribir | None = None,
    ) -> Usuario:
        """Da de alta. Los intentos fallidos previos de ese nombre se olvidan: quien lo escribió
        antes de que existiera no debe dejarle el bloqueo a la persona nueva.

        ``al_escribir`` va en la misma transacción (véase ``AlEscribir``)."""
        normal = _validar_usuario(usuario)
        nombre = _validar_nombre(nombre)
        papel = _validar_papel(papel)
        _validar_contrasena(contrasena, normal)
        codificada = _codificar(contrasena)
        with self._transaccion() as conexion:
            # Se mira antes, dentro de la transacción (nadie puede crearlo entre medias),
            # en vez de traducir cualquier ``IntegrityError``: el de otra tabla, o el
            # del apunte de ``al_escribir``, no es «ya existe» y debe subir tal cual.
            repetido = conexion.execute(
                "SELECT 1 FROM usuarios WHERE usuario = ?", (normal,)
            ).fetchone()
            if repetido is not None:
                raise UsuarioYaExiste("Ya existe un usuario con ese nombre.")
            conexion.execute(
                "INSERT INTO usuarios (usuario, nombre, papel, activo, debe_cambiar, "
                "hash_contrasena, creado) VALUES (?, ?, ?, 1, ?, ?, ?)",
                (normal, nombre, papel, int(debe_cambiar), codificada, iso_utc(self._reloj())),
            )
            self._olvidar_intentos(conexion, self._clave_intentos(normal))
            if al_escribir is not None:
                al_escribir(conexion)
        creado = self.obtener(normal)
        assert creado is not None
        return creado

    def comprobar(self, usuario: str, contrasena: str, equipo: str = EQUIPO_CONSOLA) -> Usuario:
        """Valida las credenciales y registra el acceso.

        El usuario se normaliza (extremos sin espacios, minúsculas). Inexistente,
        desactivado y contraseña errónea hacen lo mismo y dan el mismo error; el
        bloqueo también les llega a los tres de la misma manera. ``equipo`` es la IP
        desde la que se intenta (véase el docstring del módulo); quien no llega por la
        red usa ``EQUIPO_CONSOLA``.
        """
        return self.comprobar_con_sello(usuario, contrasena, equipo)[0]

    def comprobar_con_sello(
        self, usuario: str, contrasena: str, equipo: str = EQUIPO_CONSOLA
    ) -> tuple[Usuario, str]:
        """Como ``comprobar``, y además el *sello* de la contraseña que se validó.

        El sello es el hash guardado en ese momento. ``AlmacenEntradas.abrir`` lo
        exige sin cambios en la misma transacción en que crea la entrada: si entre
        la comprobación y la apertura la contraseña se cambió (y se cerraron las
        entradas), la entrada ya no se crea. No sale del proceso ni se registra.
        """
        normal = normalizar_usuario(usuario)
        clave = self._clave_intentos(normal)
        del_equipo = self._clave_equipo(equipo)
        bloqueo = self._reservar_intento(clave, del_equipo)
        # La fila se lee siempre, exista o no y con bloqueo o sin él: de ella sale,
        # sin una consulta más, si la cuenta existe (``usuario_existente`` de los
        # errores, para el registro de actividad). Así ni el tiempo ni el número de
        # consultas dependen de que exista.
        fila = self._fila(normal)
        existente = "" if fila is None else normal
        if bloqueo is not None:
            raise _con_usuario(bloqueo, existente)
        almacenado = self._hash_relleno if fila is None else cast(str, fila[2])
        correcta = _verificar(contrasena, almacenado)
        if fila is None or not fila[1] or not correcta:
            bloqueo = self._intento_fallido(clave, del_equipo)
            if bloqueo is not None:
                raise _con_usuario(bloqueo, existente)
            raise _con_usuario(CredencialesIncorrectas(MENSAJE_CREDENCIALES), existente)
        actuales = (ajustes.scrypt_n, ajustes.scrypt_r, ajustes.scrypt_p)
        # Si los parámetros de scrypt subieron desde que se guardó, se rehace ahora
        # que se tiene la contraseña en la mano.
        rehecho = _codificar(contrasena) if _parametros(almacenado) != actuales else None
        with self._transaccion() as conexion:
            # Mientras se calculaba scrypt otra petición pudo bloquear la cuenta,
            # cambiarle la contraseña o desactivarla: se vuelve a comprobar todo.
            bloqueo = self._bloqueo_vigente(conexion, clave, del_equipo)
            if bloqueo is not None:
                raise _con_usuario(bloqueo, existente)
            cambiadas = conexion.execute(
                "UPDATE usuarios SET ultimo_acceso = ?, "
                "hash_contrasena = COALESCE(?, hash_contrasena) "
                "WHERE usuario = ? AND activo = 1 AND hash_contrasena = ?",
                (iso_utc(self._reloj()), rehecho, normal, almacenado),
            ).rowcount
            if cambiadas == 0:
                raise _con_usuario(CredencialesIncorrectas(MENSAJE_CREDENCIALES), existente)
            self._acierto(conexion, clave, del_equipo)
        entrado = self.obtener(normal)
        assert entrado is not None
        return entrado, almacenado if rehecho is None else rehecho

    # --- Contraseñas ------------------------------------------------------

    def cambiar_contrasena(
        self,
        usuario: str,
        actual: str,
        nueva: str,
        al_escribir: AlEscribir | None = None,
        cerrar_otras_salvo: str | None = None,
        equipo: str = EQUIPO_CONSOLA,
    ) -> int:
        """Cambia la contraseña pidiendo la actual (cuenta como intento si falla).

        Con ``cerrar_otras_salvo`` (el código de la entrada desde la que se cambia)
        cierra las demás entradas de la persona **en la misma transacción**: si se
        cerraran después y eso fallara, la contraseña ya habría cambiado y la entrada
        de otro navegador (quizá la de quien la conocía) seguiría abierta, sin forma
        de cerrarla reintentando, porque la actual ya no es la que se sabe.
        Devuelve cuántas cerró. ``al_escribir`` va en esa misma transacción.

        Los intentos se cuentan sólo en el par (nombre, ``equipo``), no en el tope del
        equipo: quien cambia su contraseña ya entró y sólo prueba la suya, y eso ya lo
        acota el par. Con el tope, alguien recién dado de alta detrás de una NAT llena
        no podría cambiar su contraseña temporal, y con el cambio pendiente todas las
        demás rutas le darían 403.
        """
        normal = normalizar_usuario(usuario)
        # Lo que se puede decidir sin gastar nada va primero: una contraseña nueva
        # no válida no cuesta un intento ni un scrypt.
        _validar_contrasena(nueva, normal)
        if hmac.compare_digest(
            nueva.encode("utf-8", "surrogatepass"), actual.encode("utf-8", "surrogatepass")
        ):
            raise ContrasenaNoValida("La contraseña nueva debe ser distinta de la actual.")
        clave = self._clave_intentos(normal)
        del_equipo = self._clave_equipo(equipo)
        bloqueo = self._reservar_intento(clave, del_equipo, con_equipo=False)
        if bloqueo is not None:
            raise bloqueo
        fila = self._fila(normal)
        almacenado = self._hash_relleno if fila is None else cast(str, fila[2])
        correcta = _verificar(actual, almacenado)
        if fila is None or not fila[1] or not correcta:
            bloqueo = self._intento_fallido(clave, del_equipo, con_equipo=False)
            if bloqueo is not None:
                raise bloqueo
            raise CredencialesIncorrectas("La contraseña actual no es correcta.")
        codificada = _codificar(nueva)
        with self._transaccion() as conexion:
            # Como en comprobar: mientras se calculaba scrypt otra petición pudo
            # bloquear la cuenta o cambiarle la contraseña.
            bloqueo = self._bloqueo_vigente(conexion, clave, del_equipo, con_equipo=False)
            if bloqueo is not None:
                raise bloqueo
            cambiadas = conexion.execute(
                "UPDATE usuarios SET hash_contrasena = ?, debe_cambiar = 0 "
                "WHERE usuario = ? AND activo = 1 AND hash_contrasena = ?",
                (codificada, normal, almacenado),
            ).rowcount
            if cambiadas == 0:  # la contraseña cambió mientras se calculaba
                raise CredencialesIncorrectas("La contraseña actual no es correcta.")
            self._acierto(conexion, clave, del_equipo, con_equipo=False)
            cerradas = 0
            if cerrar_otras_salvo is not None:
                cerradas = conexion.execute(
                    "DELETE FROM entradas WHERE usuario = ? AND huella != ?",
                    (normal, huella_entrada(cerrar_otras_salvo)),
                ).rowcount
            if al_escribir is not None:
                al_escribir(conexion)
        return int(cerradas)

    def poner_contrasena(
        self,
        usuario: str,
        nueva: str,
        debe_cambiar: bool,
        al_escribir: AlEscribir | None = None,
    ) -> int:
        """Fija la contraseña sin pedir la actual (administración); levanta el bloqueo.

        Es la vía para recuperar una cuenta, quizá comprometida: cierra todas sus
        entradas en la misma transacción, para que ninguna sobreviva al cambio.
        Devuelve cuántas cerró. ``al_escribir`` va en esa misma transacción.
        """
        normal = normalizar_usuario(usuario)
        _validar_contrasena(nueva, normal)
        codificada = _codificar(nueva)
        with self._transaccion() as conexion:
            cambiadas = conexion.execute(
                "UPDATE usuarios SET hash_contrasena = ?, debe_cambiar = ? WHERE usuario = ?",
                (codificada, int(debe_cambiar), normal),
            ).rowcount
            if cambiadas == 0:
                raise RecursoNoEncontrado("No existe ese usuario.")
            self._olvidar_intentos(conexion, self._clave_intentos(normal))
            cerradas = conexion.execute(
                "DELETE FROM entradas WHERE usuario = ?", (normal,)
            ).rowcount
            if al_escribir is not None:
                al_escribir(conexion)
        return int(cerradas)

    def restablecer(self, usuario: str, al_escribir: AlEscribir | None = None) -> str:
        """Pone una contraseña temporal, obliga a cambiarla y cierra sus entradas."""
        temporal = contrasena_temporal()
        self.poner_contrasena(usuario, temporal, debe_cambiar=True, al_escribir=al_escribir)
        return temporal

    # --- Administración ---------------------------------------------------

    def modificar(
        self,
        usuario: str,
        *,
        nombre: str | None = None,
        papel: Papel | None = None,
        activo: bool | None = None,
        al_escribir: AlModificar | None = None,
    ) -> Usuario:
        """Cambia nombre, papel o si está activa (``None``: se deja como está).

        Si queda desactivada, cierra todas sus entradas en la misma transacción: no
        puede quedar una baja confirmada con entradas abiertas porque cerrarlas aparte
        fallara.

        ``al_escribir`` va en la misma transacción y recibe la cuenta antes y
        después, leída dentro de ella: así lo que se apunta es lo que de verdad
        cambió, aunque otro administrador la cambiara justo antes.
        """
        normal = normalizar_usuario(usuario)
        nombre_nuevo = None if nombre is None else _validar_nombre(nombre)
        papel_nuevo = None if papel is None else _validar_papel(papel)
        with self._transaccion() as conexion:
            fila = conexion.execute(
                "SELECT nombre, papel, activo FROM usuarios WHERE usuario = ?", (normal,)
            ).fetchone()
            if fila is None:
                raise RecursoNoEncontrado("No existe ese usuario.")
            antes = EstadoCuenta(nombre=fila[0], papel=fila[1], activo=bool(fila[2]))
            despues = EstadoCuenta(
                nombre=antes.nombre if nombre_nuevo is None else nombre_nuevo,
                papel=antes.papel if papel_nuevo is None else papel_nuevo,
                activo=antes.activo if activo is None else activo,
            )
            era_administrador = antes.papel == "administrador" and antes.activo
            seguira = despues.papel == "administrador" and despues.activo
            if (
                era_administrador
                and not seguira
                and not self._hay_otro_administrador(conexion, normal)
            ):
                raise UltimoAdministrador(
                    "No se puede: la aplicación se quedaría sin ningún administrador activo. "
                    "Nombre antes a otra persona administradora."
                )
            conexion.execute(
                "UPDATE usuarios SET nombre = COALESCE(?, nombre), papel = COALESCE(?, papel), "
                "activo = COALESCE(?, activo) WHERE usuario = ?",
                (nombre_nuevo, papel_nuevo, None if activo is None else int(activo), normal),
            )
            if not despues.activo:
                conexion.execute("DELETE FROM entradas WHERE usuario = ?", (normal,))
            if al_escribir is not None:
                al_escribir(conexion, antes, despues)
        modificado = self.obtener(normal)
        assert modificado is not None
        return modificado

    def desbloquear(self, usuario: str, al_escribir: AlEscribir | None = None) -> Usuario:
        """Olvida los intentos fallidos; ``al_escribir`` va en la misma transacción."""
        normal = normalizar_usuario(usuario)
        with self._transaccion() as conexion:
            existe = conexion.execute(
                "SELECT 1 FROM usuarios WHERE usuario = ?", (normal,)
            ).fetchone()
            if existe is None:
                raise RecursoNoEncontrado("No existe ese usuario.")
            self._olvidar_intentos(conexion, self._clave_intentos(normal))
            if al_escribir is not None:
                al_escribir(conexion)
        desbloqueado = self.obtener(normal)
        assert desbloqueado is not None
        return desbloqueado

"""Base SQLite de usuarios, intentos de entrada y entradas.

Un solo proceso, varios hilos (las rutas pesadas corren en ``asyncio.to_thread``):
la conexión se abre con ``check_same_thread=False`` y cada llamada se protege con
un cerrojo del proceso, que crea quien la usa. WAL y el tiempo de espera de
SQLite son el segundo cinturón: si otro proceso (el comando de administración)
escribe a la vez, se espera en vez de fallar con «database is locked».
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import re
import secrets
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from config import ajustes
from errores import BaseDeOtraVersion, ServidorOcupado

registro = logging.getLogger("cruce_fuzzy.base_datos")

# Versión del esquema, guardada en ``PRAGMA user_version``. Una base sin
# versión (0) es la misma que la 1, de antes de versionar. Una con una versión
# mayor la escribió una aplicación más nueva y no se abre.
#
# Migraciones: todo el esquema se escribe con ``IF NOT EXISTS``, así que subir
# una base de una versión anterior es crear lo que le falta, en la misma
# transacción que marca la versión nueva. La 2 añade ``actividad`` y sus índices
# (registro de actividad encadenado, ``servicios/actividad.py``). La 3 cambia la
# clave de ``intentos`` a (nombre, equipo), y eso no se hace con ``IF NOT EXISTS``:
# es su paso aparte, ``_migrar_intentos``.
#
# Un índice nuevo no necesita versión: una base a la que le falte alguno de los de
# ``_ESQUEMA`` no está al día (``_esquema_al_dia``) y lo recibe al abrirse, una vez. Así
# llegó ``indice_actividad_trabajo`` a las bases 2 creadas antes que él.
VERSION_ESQUEMA = 3

# El esquema vive aquí. ``entradas`` la usa AlmacenEntradas. ``intentos`` guarda
# los intentos fallidos de cada nombre que se intenta, exista o no el usuario: así un nombre
# inexistente se comporta (y se bloquea) igual que uno real, y no hay relación
# con ``usuarios`` a propósito. Su columna ``usuario`` no lleva el nombre sino el
# HMAC del nombre normalizado (la clave del HMAC vive en ``meta``): quien teclea
# su contraseña en el campo del usuario no la deja escrita en la base. Desde la 3,
# cada fila es de un par (nombre, equipo); ``equipo`` es el HMAC de la IP, con la
# misma clave, y la fila con ``usuario`` vacío cuenta los fallos del equipo con
# cualquier nombre (véase ``servicios/usuarios.py``).
_ESQUEMA = """
CREATE TABLE IF NOT EXISTS usuarios (
    usuario         TEXT PRIMARY KEY,
    nombre          TEXT NOT NULL,
    papel           TEXT NOT NULL CHECK (papel IN ('administrador', 'usuario')),
    activo          INTEGER NOT NULL DEFAULT 1,
    debe_cambiar    INTEGER NOT NULL DEFAULT 0,
    hash_contrasena TEXT NOT NULL,
    creado          TEXT NOT NULL,
    ultimo_acceso   TEXT
);
CREATE TABLE IF NOT EXISTS meta (
    clave TEXT PRIMARY KEY,
    valor BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS intentos (
    usuario         TEXT NOT NULL,
    equipo          TEXT NOT NULL,
    fallos          INTEGER NOT NULL,
    bloqueado_hasta TEXT,
    ultimo          TEXT NOT NULL,
    PRIMARY KEY (usuario, equipo)
);
CREATE INDEX IF NOT EXISTS indice_intentos_ultimo ON intentos (ultimo);
CREATE TABLE IF NOT EXISTS entradas (
    huella     TEXT PRIMARY KEY,
    usuario    TEXT NOT NULL REFERENCES usuarios (usuario),
    creada     TEXT NOT NULL,
    ultimo_uso TEXT NOT NULL,
    caduca     TEXT
);
CREATE INDEX IF NOT EXISTS indice_entradas_usuario ON entradas (usuario);
CREATE TABLE IF NOT EXISTS actividad (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha         TEXT NOT NULL,
    usuario       TEXT NOT NULL,
    ip            TEXT NOT NULL,
    tipo          TEXT NOT NULL,
    trabajo       TEXT NOT NULL,
    sesion        TEXT NOT NULL,
    detalle       TEXT NOT NULL,
    resultado     TEXT NOT NULL CHECK (resultado IN ('bien', 'fallo', 'cancelado')),
    hash_anterior TEXT NOT NULL,
    hash          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS indice_actividad_fecha ON actividad (fecha);
CREATE INDEX IF NOT EXISTS indice_actividad_usuario ON actividad (usuario);
CREATE INDEX IF NOT EXISTS indice_actividad_tipo ON actividad (tipo);
CREATE INDEX IF NOT EXISTS indice_actividad_trabajo ON actividad (trabajo);
"""

# Los índices que debe tener una base al día (sin ellos, filtrar el registro por
# trabajo recorría la tabla entera: 0,23 s con un millón de apuntes).
_INDICES = frozenset(re.findall(r"CREATE INDEX IF NOT EXISTS (\w+)", _ESQUEMA))


def ahora_utc() -> datetime:
    """Reloj por defecto de los almacenes; las pruebas pasan uno falso."""
    return datetime.now(UTC)


def huella_entrada(codigo: str) -> str:
    """La huella SHA-256 con que se guarda una entrada (nunca el código; véase
    ``servicios/entradas.py``). Aquí y no allí porque también la usa
    ``AlmacenUsuarios`` para cerrar entradas dentro de sus transacciones."""
    return hashlib.sha256(codigo.encode("utf-8", errors="surrogatepass")).hexdigest()


def iso_utc(momento: datetime) -> str:
    """Fecha como texto para la base: siempre en UTC y con microsegundos.

    Así las fechas se comparan y ordenan bien como texto en SQL.
    """
    return momento.astimezone(UTC).isoformat(timespec="microseconds")


def abrir_base(ruta: Path) -> sqlite3.Connection:
    """Abre (y crea si falta) la base en ``ruta``.

    La conexión queda en modo autocommit (``isolation_level=None``): cada
    escritura abre su transacción a mano, bajo el cerrojo.
    """
    ruta.parent.mkdir(parents=True, exist_ok=True)
    espera_ms = ajustes.tiempo_espera_base_ms
    conexion = sqlite3.connect(
        ruta,
        check_same_thread=False,
        isolation_level=None,
        timeout=espera_ms / 1000,
    )
    conexion.execute(f"PRAGMA busy_timeout = {int(espera_ms)}")
    modo = conexion.execute("PRAGMA journal_mode = WAL").fetchone()[0]
    if str(modo).lower() != "wal":
        # Funciona igual, pero sin WAL las lecturas esperan a las escrituras.
        registro.warning(
            "La base de usuarios no admite el modo WAL (modo %s): puede ir más lenta.", modo
        )
    conexion.execute("PRAGMA foreign_keys = ON")
    try:
        _preparar_esquema(conexion)
    except BaseException:
        with contextlib.suppress(sqlite3.Error):
            conexion.close()
        raise
    return conexion


def crear_clave_intentos(conexion: sqlite3.Connection) -> None:
    """La clave del HMAC de los intentos (véase ``servicios/usuarios.py``), si falta.

    Se llama dentro de una transacción de escritura.
    """
    conexion.execute(
        "INSERT OR IGNORE INTO meta (clave, valor) VALUES ('clave_intentos', ?)",
        (secrets.token_bytes(32),),
    )


def _esquema_al_dia(conexion: sqlite3.Connection) -> bool:
    """Si la base ya está en la versión de hoy, con su clave y sus índices: nada que escribir."""
    if conexion.execute("PRAGMA user_version").fetchone()[0] != VERSION_ESQUEMA:
        return False
    try:
        fila = conexion.execute("SELECT 1 FROM meta WHERE clave = 'clave_intentos'").fetchone()
    except sqlite3.OperationalError:  # sin la tabla
        return False
    indices = {
        str(nombre)
        for (nombre,) in conexion.execute("SELECT name FROM sqlite_master WHERE type = 'index'")
    }
    columnas = {str(c[1]) for c in conexion.execute("PRAGMA table_info(entradas)")}
    return fila is not None and indices >= _INDICES and "caduca" in columnas


def _anadir_caduca(conexion: sqlite3.Connection) -> None:
    """La columna ``caduca`` de las entradas de confianza, en una base de antes.

    Sin subir la versión, como el índice que llegó a la 2: así ``actualizar.sh
    --volver`` sigue pudiendo abrir la base con la versión anterior, que no conoce la
    columna y trata esas entradas como normales (30 minutos): más estricto, nunca
    más laxo. Va en la transacción que crea lo que falte.
    """
    columnas = {str(c[1]) for c in conexion.execute("PRAGMA table_info(entradas)")}
    if "caduca" not in columnas:
        conexion.execute("ALTER TABLE entradas ADD COLUMN caduca TEXT")


def _migrar_intentos(conexion: sqlite3.Connection) -> None:
    """Paso a la 3: una tabla ``intentos`` de antes (sin ``equipo``) se borra entera.

    SQLite no cambia la clave primaria de una tabla con ``ALTER``. Las filas viejas no
    se copian: son intentos de los últimos ``minutos_bloqueo`` minutos, y con un equipo
    inventado («desconocido») darían bloqueos que no frenan a nadie (ningún equipo
    llega con ese nombre) y que la pantalla de usuarios mostraría como cuentas
    bloqueadas. Lo que se pierde es, como mucho, un bloqueo en curso, que vuelve a
    ponerse con los siguientes cinco fallos. Va en la transacción que marca la versión.
    """
    columnas = {str(fila[1]) for fila in conexion.execute("PRAGMA table_info(intentos)")}
    if columnas and "equipo" not in columnas:
        conexion.execute("DROP TABLE intentos")


def _preparar_esquema(conexion: sqlite3.Connection) -> None:
    """Crea lo que falte y fija la versión; con la base al día, sólo lee.

    Que arrancar con una base ya creada no escriba importa: si el comando de
    consola retiene la escritura justo entonces, el servidor arranca igual. Una
    base de una versión anterior se sube aquí mismo (véase ``VERSION_ESQUEMA``):
    o queda entera en la versión nueva, o no cambia nada.
    """
    version = int(conexion.execute("PRAGMA user_version").fetchone()[0])
    if version > VERSION_ESQUEMA:
        raise BaseDeOtraVersion(
            "La base de usuarios es de una versión más nueva de la aplicación y esta "
            "versión no sabe leerla. Instale la versión más reciente, o pida ayuda a quien "
            "mantiene la aplicación antes de tocar la carpeta de datos."
        )
    if _esquema_al_dia(conexion):
        return
    conexion.execute("BEGIN IMMEDIATE")
    try:
        _migrar_intentos(conexion)
        for sentencia in _ESQUEMA.split(";"):
            if sentencia.strip():
                conexion.execute(sentencia)
        _anadir_caduca(conexion)
        crear_clave_intentos(conexion)
        conexion.execute(f"PRAGMA user_version = {VERSION_ESQUEMA}")
        conexion.execute("COMMIT")
    except BaseException:
        with contextlib.suppress(sqlite3.Error):
            conexion.execute("ROLLBACK")
        raise


def _avisar_error_base(error: sqlite3.OperationalError) -> None:
    """Deja rastro del motivo real (disco lleno, base bloqueada...), sin datos."""
    motivo = getattr(error, "sqlite_errorname", None) or type(error).__name__
    registro.warning("La base de usuarios devolvió un error (%s)", motivo)


@contextmanager
def transaccion(
    conexion: sqlite3.Connection, cerrojo: threading.Lock
) -> Iterator[sqlite3.Connection]:
    """Transacción de escritura bajo el cerrojo; nunca queda abierta.

    La comparten los almacenes de usuarios y de entradas. Si la base está
    ocupada (otro proceso escribe más tiempo que la espera de SQLite), se avisa
    en el registro con el motivo y se levanta ``ServidorOcupado``.
    """
    with cerrojo:
        try:
            conexion.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            _avisar_error_base(error)
            raise ServidorOcupado(
                "El servidor está ocupado; vuelva a intentarlo en unos segundos."
            ) from None
        try:
            yield conexion
            conexion.execute("COMMIT")
        except BaseException as error:
            # Si falló el COMMIT, SQLite puede haber deshecho ya la transacción.
            with contextlib.suppress(sqlite3.Error):
                conexion.execute("ROLLBACK")
            if isinstance(error, sqlite3.OperationalError):
                _avisar_error_base(error)
                raise ServidorOcupado(
                    "El servidor está ocupado; vuelva a intentarlo en unos segundos."
                ) from None
            raise

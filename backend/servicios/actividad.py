"""Registro de actividad: quién hizo qué, cuándo y con qué archivo.

No importa FastAPI. Vive en la tabla ``actividad`` de la base de usuarios y
comparte su conexión y su cerrojo con los almacenes de usuarios y entradas.

**La cadena.** Cada apunte guarda la huella del anterior (``hash_anterior``) y la
suya (``hash``), que es ``SHA-256(hash_anterior + forma canónica)``; la forma
canónica es el JSON de todas las columnas salvo ``hash``, con las claves
ordenadas y sin espacios. El primero de una base lleva 64 ceros. Así, cambiar,
borrar o intercalar una fila con un editor de SQLite rompe la cadena y
``verificar`` dice en qué apunte. Borrar los últimos también se nota: el
``id`` es ``AUTOINCREMENT`` y SQLite recuerda en ``sqlite_sequence`` el mayor que
ha dado, que no baja al borrar. No impide que alguien con acceso total al
servidor la reescriba entera desde un punto: contra eso están las copias
(``comparar_con_copia``), mientras existan.

**Apuntar** es siempre una transacción ``BEGIN IMMEDIATE`` bajo el cerrojo del
proceso que lee el último ``hash`` y escribe el nuevo: dos apuntes a la vez no
pueden encadenar con el mismo anterior.

**La purga** borra lo más antiguo que ``dias_conservar_actividad``, siempre un
tramo del principio de la cadena, y en la misma transacción guarda en ``meta``
dónde empieza ahora (``actividad_desde_id`` y ``actividad_desde_hash``) y deja un
apunte ``PURGA``. La verificación empieza ahí, así que una purga legítima no
parece una manipulación y queda a la vista.

**Qué lleva un apunte.** El ``detalle`` sólo admite las claves de su ``tipo``
(``CLAVES_DETALLE``): nombres de archivo ya saneados, cifras, códigos y usuarios
afectados. Nunca un valor de celda ni un nombre de columna. Una clave que no
está en la lista, o un valor con forma inesperada, es un error de programación
(``ValueError``), no algo que se guarde «por si acaso».
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import MappingProxyType
from typing import Literal, cast

from config import ajustes
from errores import ArchivoCorrupto, RecursoNoEncontrado, ServidorOcupado
from servicios.base_datos import ahora_utc, transaccion
from servicios.usuarios import PATRON_USUARIO

registro = logging.getLogger("cruce_fuzzy.actividad")

Resultado = Literal["bien", "fallo", "cancelado"]
_RESULTADOS: frozenset[str] = frozenset({"bien", "fallo", "cancelado"})

# Los trabajos de la aplicación, o vacío para lo que no es de ninguno (entrar,
# administrar...).
TRABAJOS: frozenset[str] = frozenset(
    {
        "",
        "cruzar",
        "consolidar",
        "separar",
        "duplicados",
        "comparar",
        "unir",
        "limpiar",
        "reglas",
        "revisar",
    }
)

CEROS = "0" * 64
MAX_BYTES_DETALLE = 4096
_MAX_TEXTO_CAMPO = 200  # usuario, ip y sesión: nada legítimo se acerca
_BLOQUE_VERIFICAR = 10_000
_USUARIO_SISTEMA = "sistema"
_SEGUNDOS_ENTRE_PURGAS = 24 * 3600
_COLUMNAS = "id, fecha, usuario, ip, tipo, trabajo, sesion, detalle, resultado, hash_anterior, hash"

_ARCHIVO = frozenset({"archivo"})
_ADMINISTRACION = frozenset({"sobre", "cambios"})
_TRABAJO = frozenset(
    {
        # Archivos de entrada por su nombre mostrado (ya saneado).
        "archivos",
        "base",
        "devueltos",
        # Cuántos nombres de ``archivos`` no cupieron en el apunte.
        "archivos_mas",
        # Opciones cerradas y códigos (``_CODIGOS``), nunca texto del usuario.
        "algoritmo",
        "formato",
        "motivo",
        # Cifras del resultado. ``cambios`` es cuántos, nunca cuáles.
        "umbral",
        # Cuántos se compararon al cruzar, nunca cuáles.
        "datos_comparados",
        "filas",
        "columnas",
        "grupos",
        "cambios",
        "celdas",
        "coincidencias",
        "sin_coincidencia",
        "duplicados",
        "anadidas",
        "quitadas",
        "excluidos",
        "conflictos",
        # Cuántos problemas encontró una revisión, nunca cuáles.
        "errores",
        "por_confirmar",
        # Cuántas filas de un cruce, o grupos de duplicados, se decidieron a mano.
        "decisiones",
        "archivos_generados",
        "columnas_cambiadas_cuenta",
        # Reglas de captura: cuántas, en cuántas columnas y si protege (0 o 1).
        "reglas",
        "columnas_con_reglas",
        "protegida",
    }
)

# Las claves que admite el ``detalle`` de cada ``tipo`` (spec §4).
#
# AÑADIR UNA CLAVE EXIGE PENSAR SI PUEDE LLEVAR DATOS. El registro de actividad
# guarda usuarios, IPs y nombres de archivo, pero nunca el contenido de un
# archivo: ni un valor de celda ni un nombre de columna (un nombre de columna ya
# es un dato: «DIAGNÓSTICO_VIH»). Si la clave es una cuenta, añádala también a
# ``_CIFRAS`` para que sólo admita números; si es un código, a ``_CODIGOS``; si
# es una lista, que sea de nombres de archivo o de una lista cerrada de la
# aplicación (``_LISTAS_CERRADAS``, como los ``cambios`` de la administración).
CLAVES_DETALLE: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        # Acceso. ``motivo`` es un código (p. ej. el de error), nunca lo tecleado.
        "ENTRADA": frozenset({"confianza"}),
        "SALIDA": frozenset({"motivo"}),
        "ENTRADA_FALLIDA": frozenset({"motivo"}),
        "CUENTA_BLOQUEADA": frozenset({"minutos"}),
        # Un equipo (la IP del apunte) bloqueado para todos los nombres: sin usuario,
        # porque no es de ninguna cuenta, y sólo los minutos.
        "EQUIPO_BLOQUEADO": frozenset({"minutos"}),
        # Con ``resultado="fallo"``, ``motivo`` es el código del error.
        "CONTRASENA_CAMBIADA": frozenset({"motivo"}),
        # Administración: a quién afecta y qué campos cambiaron, sin sus valores.
        "USUARIO_ALTA": _ADMINISTRACION,
        "USUARIO_CAMBIO": _ADMINISTRACION,
        "USUARIO_BAJA": _ADMINISTRACION,
        "USUARIO_REACTIVADO": _ADMINISTRACION,
        "CONTRASENA_RESTABLECIDA": _ADMINISTRACION,
        "USUARIO_DESBLOQUEADO": _ADMINISTRACION,
        # Consola del servidor.
        "CONSOLA_ADMINISTRADOR_CREADO": frozenset({"sobre"}),
        "CONSOLA_CONTRASENA_PUESTA": frozenset({"sobre"}),
        # Archivos. ``columnas`` es cuántas, nunca cuáles; ``motivo``, el código de una
        # falla al guardar la subida ya apuntada (``ARCHIVO_NO_GUARDADO``).
        "ARCHIVO_SUBIDO": frozenset({"ranura", "archivo", "filas", "columnas", "bytes", "motivo"}),
        "RESULTADO_DESCARGADO": _ARCHIVO | {"formato", "decisiones", "quitadas"},
        # Consolidar: se apunta antes de escribir y se completa con un segundo
        # apunte (``fase``: un código) del mismo ``sesion``.
        "CONSOLIDAR_APLICAR": frozenset(
            {"base", "devueltos", "devueltos_mas", "celdas", "filas", "excluidos", "fase", "motivo"}
        ),
        "CONSOLIDAR_DESHACER": frozenset({"base", "celdas", "fase", "motivo"}),
        # Trabajos en segundo plano.
        "TRABAJO_LANZADO": _TRABAJO,
        "TRABAJO_TERMINADO": _TRABAJO,
        # Sesión de trabajo: ``dueno`` es el usuario cuya sesión se borra.
        "SESION_BORRADA": frozenset({"dueno", "motivo"}),
        "SESION_CADUCADA": frozenset({"dueno"}),
        # El propio registro.
        "PURGA": frozenset({"borrados", "hasta"}),
        "ACTIVIDAD_EXPORTADA": frozenset({"usuario", "tipo", "trabajo", "desde", "hasta", "filas"}),
    }
)

# Campos de una cuenta que la administración puede cambiar
# (``modelos.acceso.SolicitudModificar``): los ``cambios`` de sus apuntes dicen
# cuáles, nunca su valor (un nombre ya es un dato personal).
_CAMPOS_CUENTA: frozenset[str] = frozenset({"nombre", "papel", "activo"})

# Listas que sólo admiten valores de un conjunto cerrado, por (tipo, clave). Van
# antes que ``_CIFRAS``: en la administración ``cambios`` es una lista de campos
# y en un trabajo, una cuenta.
_LISTAS_CERRADAS: Mapping[tuple[str, str], frozenset[str]] = MappingProxyType(
    {
        (tipo, "cambios"): _CAMPOS_CUENTA
        for tipo, claves in CLAVES_DETALLE.items()
        if claves is _ADMINISTRACION
    }
)

# Claves que son cuentas o medidas: sólo admiten números. Así ``columnas`` no
# puede llevar, por descuido, la lista de nombres de columna.
_CIFRAS: frozenset[str] = frozenset(
    {
        "confianza",
        "cambios",
        "filas",
        "columnas",
        "bytes",
        "celdas",
        "excluidos",
        "borrados",
        "grupos",
        "coincidencias",
        "sin_coincidencia",
        "duplicados",
        "anadidas",
        "quitadas",
        "conflictos",
        "decisiones",
        "errores",
        "por_confirmar",
        "archivos_generados",
        "columnas_cambiadas_cuenta",
        "reglas",
        "columnas_con_reglas",
        "protegida",
        "archivos_mas",
        "devueltos_mas",
        "umbral",
        "minutos",
    }
)

# Claves que son códigos u opciones cerradas: una palabra sin espacios, como el
# ``codigo`` de ``ErrorAplicacion`` («COLUMNA_INEXISTENTE») o un formato («xlsx»).
# EN EL ``motivo`` DE UN FALLO VA EL CÓDIGO DEL ERROR, NUNCA SU MENSAJE: los
# mensajes citan nombres de columna («La columna 'CURP' no existe»). El patrón
# no distingue un código de un nombre de columna de una sola palabra («CURP»):
# eso depende de quien apunta (tareas 2 y 3).
_CODIGOS: frozenset[str] = frozenset({"motivo", "fase", "formato", "algoritmo", "ranura"})
_PATRON_CODIGO = re.compile(r"[A-Za-z0-9_.-]{1,64}")


def _es_dia(valor: object) -> bool:
    """Una fecha sin hora en ISO («2026-11-04»): lo que admiten ``desde`` y ``hasta``."""
    if not isinstance(valor, str) or len(valor) != 10:
        return False
    try:
        date.fromisoformat(valor)
    except ValueError:
        return False
    return True


# Los filtros que lleva ``ACTIVIDAD_EXPORTADA`` vienen de la petición: cada uno sólo
# admite su forma (un usuario, un tipo o un trabajo conocidos, un día), nunca texto
# libre, que podría ser cualquier cosa (un nombre de columna).
_FILTROS_EXPORTACION: Mapping[str, Callable[[object], bool]] = MappingProxyType(
    {
        "usuario": lambda v: isinstance(v, str) and PATRON_USUARIO.fullmatch(v) is not None,
        "tipo": lambda v: isinstance(v, str) and v in CLAVES_DETALLE,
        "trabajo": lambda v: isinstance(v, str) and v != "" and v in TRABAJOS,
        "desde": _es_dia,
        "hasta": _es_dia,
    }
)

_perdidos = 0
_cerrojo_perdidos = threading.Lock()


def apuntes_perdidos() -> int:
    """Apuntes que no se pudieron escribir ni reintentándolo, desde que arrancó el proceso."""
    return _perdidos


def sumar_perdido() -> None:
    """Cuenta un apunte que ya no se escribirá (para quien lo pierde fuera de este módulo)."""
    global _perdidos
    with _cerrojo_perdidos:
        _perdidos += 1


@dataclass(frozen=True)
class Apunte:
    """Lo que se apunta; la fecha y las huellas las pone el almacén."""

    usuario: str
    ip: str
    tipo: str
    trabajo: str = ""
    sesion: str = ""
    detalle: Mapping[str, object] = field(default_factory=dict)
    resultado: Resultado = "bien"


@dataclass(frozen=True)
class FilaActividad:
    """Un apunte leído de la base."""

    id: int
    fecha: datetime
    usuario: str
    ip: str
    tipo: str
    trabajo: str
    sesion: str
    detalle: dict[str, object]
    resultado: Resultado


@dataclass(frozen=True)
class FiltroActividad:
    """Filtro de la consulta. ``desde`` entra; ``hasta`` no (``desde <= fecha < hasta``)."""

    usuario: str | None = None
    tipo: str | None = None
    trabajo: str | None = None
    desde: datetime | None = None
    hasta: datetime | None = None


@dataclass(frozen=True)
class Integridad:
    """Resultado de comprobar la cadena (o de compararla con una copia).

    ``problema`` dice en qué apunte se rompe (cita su ``id``). ``aviso`` es algo
    que conviene saber pero no es una manipulación (p. ej. la base es más corta
    que una copia porque se volvió a una copia anterior).

    ``apunte`` es el número del apunte donde se rompe, para que la interfaz lo
    muestre sin leerlo del texto: el **primero que falta** o, si no falta ninguno,
    el que no cuadra (cambiado o intercalado). Si se borraron los últimos, el
    primero de los borrados; si el registro está vacío, el primero que debía
    haber. Nada si la cadena es íntegra.
    """

    integra: bool
    comprobados: int
    desde: datetime | None
    problema: str | None
    aviso: str | None
    apunte: int | None = None
    # Al comparar con una copia: el último apunte de la copia (nada si no tiene). Con él
    # se sabe qué copia se restauró, si otra deja de cuadrar justo después de ella.
    ultimo: int | None = None


@dataclass(frozen=True)
class _Tramo:
    """Hasta dónde llegó la última verificación íntegra, para continuar desde ahí.

    ``meta_id`` y ``meta_hash`` son el principio de la cadena (``meta``) cuando se
    comprobó: si cambian (una purga), el tramo no vale. ``version_datos`` es el
    ``PRAGMA data_version`` de la conexión del almacén: cambia en cuanto **otra**
    conexión (un editor de SQLite, otro proceso) confirma algo en la base. ``archivo``
    es la identidad del archivo que se leyó (``_identidad``): si en la ruta hay otro,
    tampoco vale.
    """

    meta_id: str | None
    meta_hash: str | None
    ultimo_id: int
    ultimo_hash: str
    comprobados: int
    desde: datetime | None
    version_datos: int = 0
    archivo: tuple[int, int] | None = None


def desplazamiento_utc(momento: datetime) -> str:
    """Cuánto se separa de UTC la hora de ``momento`` (con zona), como «-06:00»."""
    desfase = momento.utcoffset() or timedelta(0)
    signo = "-" if desfase < timedelta(0) else "+"
    minutos = abs(int(desfase.total_seconds())) // 60
    return f"{signo}{minutos // 60:02d}:{minutos % 60:02d}"


# Los días que admiten los filtros de la consulta (la API y la consola). Antes no hay
# apuntes, y en los extremos del calendario la conversión falla: el 9999-12-31 no tiene
# día siguiente (``OverflowError``) y Windows no pasa a la hora local antes de 1970 ni
# después del año 3000 (``OSError``).
PRIMER_DIA_FILTRO = date(2000, 1, 1)
ULTIMO_DIA_FILTRO = date(2999, 12, 31)


def inicio_del_dia(dia: date) -> datetime:
    """Las fechas de los filtros son días en la hora local del servidor."""
    return datetime.combine(dia, datetime.min.time()).astimezone()


def filtro_por_dias(
    usuario: str | None = None,
    tipo: str | None = None,
    trabajo: str | None = None,
    desde: date | None = None,
    hasta: date | None = None,
) -> FiltroActividad:
    """El filtro de la consulta con días del servidor (la API y la consola).

    ``hasta`` entra entero: hasta el comienzo del día siguiente, sin incluirlo. Los días
    deben estar entre ``PRIMER_DIA_FILTRO`` y ``ULTIMO_DIA_FILTRO``: lo comprueba quien
    los recibe, para decirlo con su mensaje.
    """
    return FiltroActividad(
        usuario=usuario,
        tipo=tipo,
        trabajo=trabajo,
        desde=None if desde is None else inicio_del_dia(desde),
        hasta=None if hasta is None else inicio_del_dia(hasta + timedelta(1)),
    )


def zona_del_servidor() -> tuple[str, str]:
    """El nombre de la zona horaria del servidor y su desplazamiento de ahora.

    Los días de los filtros de la consulta y las horas del CSV son los del servidor: la
    interfaz lo dice con esto. El nombre es el que da el sistema («CST»; en Windows, uno
    largo) y puede estar vacío.
    """
    ahora = datetime.now().astimezone()
    return ahora.tzname() or "", desplazamiento_utc(ahora)


def _identidad(ruta: Path | None) -> tuple[int, int] | None:
    """Qué archivo hay ahora en ``ruta`` (dispositivo e i-nodo), o nada si no se sabe.

    Si alguien sustituye el archivo de la base con el servidor en marcha (un ``mv`` de
    otra encima), la conexión del servidor sigue con el viejo, pero quien abre la ruta
    lee el nuevo: cambia la identidad aunque no cambie ``data_version``.
    """
    if ruta is None:
        return None
    try:
        estado = os.stat(ruta)
    except OSError:
        return None
    return estado.st_dev, estado.st_ino


def _iso_ms(momento: datetime) -> str:
    """Fecha del apunte: ISO 8601 en UTC con milisegundos (se ordena bien como texto)."""
    return momento.astimezone(UTC).isoformat(timespec="milliseconds")


def _fecha_o_nada(texto: object) -> datetime | None:
    try:
        return datetime.fromisoformat(str(texto))
    except ValueError:
        return None


def _huella(campos: Mapping[str, object]) -> str:
    """Huella de un apunte a partir de todas sus columnas salvo ``hash``."""
    canonico = json.dumps(dict(campos), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256((str(campos["hash_anterior"]) + canonico).encode()).hexdigest()


def _valor_admitido(tipo: str, clave: str, valor: object) -> bool:
    """Si ``valor`` tiene la forma que admite ``clave`` en un apunte de ``tipo``."""
    if tipo == "ACTIVIDAD_EXPORTADA" and clave in _FILTROS_EXPORTACION:
        return _FILTROS_EXPORTACION[clave](valor)
    cerrada = _LISTAS_CERRADAS.get((tipo, clave))
    if cerrada is not None:
        return isinstance(valor, list) and all(isinstance(v, str) and v in cerrada for v in valor)
    if clave in _CIFRAS:
        return isinstance(valor, int | float) and not isinstance(valor, bool)
    if clave in _CODIGOS:
        return isinstance(valor, str) and _PATRON_CODIGO.fullmatch(valor) is not None
    if isinstance(valor, str | int | float | bool):
        return True
    return isinstance(valor, list) and all(isinstance(v, str) for v in valor)


def _validar(apunte: Apunte) -> str:
    """Comprueba el apunte y devuelve su ``detalle`` en JSON; si no vale, ``ValueError``."""
    permitidas = CLAVES_DETALLE.get(apunte.tipo)
    if permitidas is None:
        raise ValueError(f"Tipo de apunte desconocido: {apunte.tipo!r}")
    if apunte.resultado not in _RESULTADOS:
        raise ValueError(f"Resultado de apunte desconocido: {apunte.resultado!r}")
    if apunte.trabajo not in TRABAJOS:
        raise ValueError(f"Trabajo desconocido: {apunte.trabajo!r}")
    for nombre in ("usuario", "ip", "sesion"):
        texto = getattr(apunte, nombre)
        if not isinstance(texto, str) or len(texto) > _MAX_TEXTO_CAMPO:
            raise ValueError(f"El campo {nombre} del apunte no es válido")
    ajenas = set(apunte.detalle) - permitidas
    if ajenas:
        raise ValueError(f"Claves no permitidas en el detalle de {apunte.tipo}: {sorted(ajenas)}")
    for clave, valor in apunte.detalle.items():
        if not _valor_admitido(apunte.tipo, clave, valor):
            raise ValueError(f"Valor no admitido en la clave {clave!r} de {apunte.tipo}")
    texto = json.dumps(
        dict(apunte.detalle),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    if len(texto.encode()) > MAX_BYTES_DETALLE:
        raise ValueError(f"El detalle de {apunte.tipo} pasa de {MAX_BYTES_DETALLE} bytes")
    return texto


def validar(apunte: Apunte) -> None:
    """Comprueba el apunte sin escribirlo (``ValueError`` si no vale).

    Para validar antes de abrir la transacción en la que se apuntará con
    ``AlmacenActividad.apuntar_en``: un error de programación no debe llegar a
    medio cambio.
    """
    _validar(apunte)


def abrir_solo_lectura(ruta: Path, inmutable: bool = False) -> sqlite3.Connection:
    """Conexión de sólo lectura (``mode=ro``): verificar nunca escribe en lo que mira.

    ``inmutable`` es para una copia: con ``mode=ro`` solo, una copia en WAL deja
    al lado sus ``-wal`` y ``-shm``; con ``immutable=1`` SQLite no los abre ni los
    crea. Sólo vale para un archivo que nadie está escribiendo (no la base viva) y
    que se cerró bien (lo que quedara en un ``-wal`` no se leería).
    """
    espera_ms = ajustes.tiempo_espera_base_ms
    parametros = "mode=ro&immutable=1" if inmutable else "mode=ro"
    conexion = sqlite3.connect(
        f"{ruta.resolve().as_uri()}?{parametros}",
        uri=True,
        isolation_level=None,
        timeout=espera_ms / 1000,
        check_same_thread=False,
    )
    conexion.execute(f"PRAGMA busy_timeout = {int(espera_ms)}")
    return conexion


@contextmanager
def _instantanea(conexion: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Una transacción de lectura: todo lo leído dentro es de un mismo momento.

    Con WAL, una purga o un apunte a la vez no cambian lo que se está recorriendo.
    """
    conexion.execute("BEGIN")
    try:
        yield conexion
    finally:
        with contextlib.suppress(sqlite3.Error):
            conexion.execute("COMMIT")


class AlmacenActividad:
    """Apuntes de actividad en la base de usuarios.

    Comparte conexión, cerrojo y reloj con ``AlmacenUsuarios`` y ``AlmacenEntradas``.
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
        self._comprobado: _Tramo | None = None
        # Al crear el almacén, antes de compartir la conexión: así leer no tiene que
        # tomar el cerrojo ni para saber qué archivo abrir.
        self._archivo = _archivo_de(conexion)

    # --- Escribir -----------------------------------------------------------

    def _insertar(
        self,
        conexion: sqlite3.Connection,
        apunte: Apunte,
        detalle: str,
        anterior: str | None = None,
    ) -> int:
        """Escribe un apunte dentro de la transacción ya abierta; devuelve su ``id``.

        El ``id`` forma parte de la huella, así que se inserta primero y se pone la
        huella después, en la misma transacción.
        """
        if anterior is None:
            fila = conexion.execute(
                "SELECT hash FROM actividad ORDER BY id DESC LIMIT 1"
            ).fetchone()
            anterior = CEROS if fila is None else str(fila[0])
        campos: dict[str, object] = {
            "fecha": _iso_ms(self._reloj()),
            "usuario": apunte.usuario,
            "ip": apunte.ip,
            "tipo": apunte.tipo,
            "trabajo": apunte.trabajo,
            "sesion": apunte.sesion,
            "detalle": detalle,
            "resultado": apunte.resultado,
            "hash_anterior": anterior,
        }
        cursor = conexion.execute(
            "INSERT INTO actividad (fecha, usuario, ip, tipo, trabajo, sesion, detalle, "
            "resultado, hash_anterior, hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '')",
            tuple(campos.values()),
        )
        nuevo = cursor.lastrowid
        if nuevo is None:  # pragma: no cover - SQLite siempre lo da tras un INSERT
            raise sqlite3.OperationalError("sin id")
        campos["id"] = nuevo
        conexion.execute("UPDATE actividad SET hash = ? WHERE id = ?", (_huella(campos), nuevo))
        return int(nuevo)

    def apuntar(self, apunte: Apunte) -> int:
        """Apunta y devuelve el ``id``. Si la base está ocupada, ``ServidorOcupado``.

        Quien llama decide qué pasa entonces: lo normal es que la acción no ocurra
        (no puede haber acciones sin apunte).
        """
        detalle = _validar(apunte)
        with transaccion(self._conexion, self._cerrojo) as conexion:
            return self._insertar(conexion, apunte, detalle)

    def apuntar_en(self, conexion: sqlite3.Connection, apunte: Apunte) -> int:
        """Apunta dentro de una transacción ya abierta por otro almacén; devuelve el ``id``.

        Para que un cambio y su apunte vayan juntos o ninguno: quien llama tiene ya
        el cerrojo y la transacción ``BEGIN IMMEDIATE`` (``transaccion``) sobre la
        misma conexión, así que aquí **no** se toma el cerrojo (no es reentrante:
        se bloquearía). Si algo falla, quien abrió la transacción la deshace entera.

        Fuera de una transacción se rechaza (``RuntimeError``, un error de
        programación): sin el cerrojo ni ``BEGIN IMMEDIATE``, dos apuntes a la vez
        podrían leer el mismo último ``hash`` y bifurcar la cadena.
        """
        if not conexion.in_transaction:
            raise RuntimeError("apuntar_en necesita una transacción de escritura ya abierta")
        return self._insertar(conexion, apunte, _validar(apunte))

    def apuntar_con_reintento(self, apunte: Apunte, segundos: float = 5.0) -> bool:
        """Para lo que ya ocurrió y no se puede deshacer (un trabajo terminado...).

        Reintenta durante ``segundos``; si no lo consigue, avisa en el registro del
        servidor con el ``tipo`` (sin nombres), lo cuenta en ``apuntes_perdidos`` y
        devuelve ``False``. Cada intento espera además lo que espere SQLite, así que
        en el peor caso tarda ``segundos`` más el ``busy_timeout``.

        **Bloquea el hilo**: nunca desde el bucle de eventos; desde una ruta, en
        ``asyncio.to_thread``. En el hilo de una tarea en segundo plano, se apunta
        **después** de publicar su estado final, para que la espera no retrase a
        quien sondea el progreso.
        """
        _validar(apunte)  # un error de programación no se reintenta
        limite = time.monotonic() + segundos
        while True:
            try:
                self.apuntar(apunte)
                return True
            except ServidorOcupado:
                restante = limite - time.monotonic()
                if restante <= 0:
                    break
                time.sleep(min(0.1, restante))
        sumar_perdido()
        registro.warning(
            "No se pudo escribir un apunte %s en el registro de actividad (base ocupada)",
            apunte.tipo,
        )
        return False

    def purgar(self) -> int:
        """Borra lo más antiguo que el plazo y deja un apunte ``PURGA``. Devuelve cuántos.

        Sin nada que borrar, no escribe nada (ni el apunte). Se borra siempre un
        tramo del principio de la cadena (todo lo anterior al primer apunte dentro
        del plazo), para que lo que queda siga encadenado.

        **No reintenta**: con la base ocupada lanza ``ServidorOcupado`` y no borra
        nada. Reintentar la purga (y contar el ``PURGA`` perdido) es cosa del
        barrido que la llama.
        """
        hasta = self._limite_purga()
        with transaccion(self._conexion, self._cerrojo) as conexion:
            tope, cuantos, ultimo = _a_purgar(conexion, hasta)
            if cuantos == 0:
                return 0
            # El PURGA encadena con el último que hay ahora, aunque se borre también.
            ultimo_hash = conexion.execute(
                "SELECT hash FROM actividad WHERE id = ?", (ultimo,)
            ).fetchone()[0]
            conexion.execute("DELETE FROM actividad WHERE id < ?", (tope,))
            purga = Apunte(
                usuario=_USUARIO_SISTEMA,
                ip="",
                tipo="PURGA",
                detalle={"borrados": cuantos, "hasta": hasta},
            )
            self._insertar(conexion, purga, _validar(purga), anterior=str(ultimo_hash))
            queda = conexion.execute(
                "SELECT id, hash_anterior FROM actividad ORDER BY id LIMIT 1"
            ).fetchone()
            conexion.executemany(
                "INSERT OR REPLACE INTO meta (clave, valor) VALUES (?, ?)",
                (
                    ("actividad_desde_id", str(queda[0])),
                    ("actividad_desde_hash", str(queda[1])),
                ),
            )
        # La cadena empieza ahora en otro sitio: lo ya comprobado no vale (además lo
        # dice el cambio de ``meta``; esto evita siquiera intentarlo).
        self._comprobado = None
        registro.info("Registro de actividad purgado: %d apuntes", cuantos)
        return cuantos

    def _limite_purga(self) -> str:
        """La fecha (en el formato de la base) antes de la cual un apunte sobra."""
        return _iso_ms(self._reloj() - timedelta(days=ajustes.dias_conservar_actividad))

    def hay_que_purgar(self) -> bool:
        """Si ``purgar`` borraría algo ahora. En sólo lectura: no espera a quien escribe.

        Para no intentar (y, con la base ocupada, no dar por perdido) un ``PURGA`` que
        no se iba a escribir. Es el mismo cálculo que hace ``purgar``.
        """
        hasta = self._limite_purga()
        with self._lectora() as conexion:
            return _a_purgar(conexion, hasta)[1] > 0

    # --- Leer ---------------------------------------------------------------

    def _donde(
        self, filtro: FiltroActividad, antes_de: int | None = None
    ) -> tuple[str, list[object]]:
        condiciones: list[str] = []
        parametros: list[object] = []
        for columna, valor in (
            ("usuario", filtro.usuario),
            ("tipo", filtro.tipo),
            ("trabajo", filtro.trabajo),
        ):
            if valor is not None:
                condiciones.append(f"{columna} = ?")
                parametros.append(valor)
        if filtro.desde is not None:
            condiciones.append("fecha >= ?")
            parametros.append(_iso_ms(filtro.desde))
        if filtro.hasta is not None:
            condiciones.append("fecha < ?")
            parametros.append(_iso_ms(filtro.hasta))
        if antes_de is not None:
            condiciones.append("id < ?")
            parametros.append(antes_de)
        donde = (" WHERE " + " AND ".join(condiciones)) if condiciones else ""
        return donde, parametros

    # Leer va por una conexión de sólo lectura aparte (``_lectora``), sin el cerrojo
    # del proceso: con la conexión compartida, leer las 100 001 filas de un CSV (casi
    # medio segundo) paraba todas las peticiones que apuntan o renuevan su entrada.

    def consultar(
        self, filtro: FiltroActividad, limite: int, antes_de: int | None = None
    ) -> list[FilaActividad]:
        """Apuntes del más nuevo al más viejo; ``antes_de`` pagina por ``id``."""
        if limite < 1:
            raise ValueError("El límite de la consulta debe ser al menos 1")
        donde, parametros = self._donde(filtro, antes_de)
        with self._lectora() as conexion:
            filas = conexion.execute(
                f"SELECT {_COLUMNAS} FROM actividad{donde} ORDER BY id DESC LIMIT ?",
                (*parametros, limite),
            ).fetchall()
        return [_como_fila(f) for f in filas]

    def consultar_con_tope(self, filtro: FiltroActividad, tope: int) -> list[FilaActividad] | None:
        """Todos los apuntes del filtro (del más nuevo al más viejo), o nada si pasan de ``tope``.

        Primero se cuentan, sólo hasta ``tope + 1`` y sin leer columnas: lo que no cabe
        no se llega a leer ni a convertir. Cuenta y lectura son del mismo momento.
        """
        if tope < 1:
            raise ValueError("El tope de la consulta debe ser al menos 1")
        donde, parametros = self._donde(filtro)
        with self._lectora() as conexion:
            cuantos = conexion.execute(
                f"SELECT count(*) FROM (SELECT id FROM actividad{donde} LIMIT ?)",
                (*parametros, tope + 1),
            ).fetchone()[0]
            if int(cuantos) > tope:
                return None
            filas = conexion.execute(
                f"SELECT {_COLUMNAS} FROM actividad{donde} ORDER BY id DESC LIMIT ?",
                (*parametros, tope),
            ).fetchall()
        return [_como_fila(f) for f in filas]

    def contar(self, filtro: FiltroActividad) -> int:
        donde, parametros = self._donde(filtro)
        with self._lectora() as conexion:
            fila = conexion.execute(f"SELECT count(*) FROM actividad{donde}", parametros).fetchone()
        return int(fila[0])

    def fallas_desde(self, desde: datetime) -> list[tuple[str, str, int, datetime | None]]:
        """Los trabajos que fallaron, por tarea y código del error: cuántos y el último.
        Las que más se repiten, primero. Un apunte estropeado por fuera cuenta, sin motivo
        o sin fecha: como en ``consultar``, no tumba a los demás."""
        with self._lectora() as conexion:
            filas = conexion.execute(
                "SELECT trabajo, CASE WHEN json_valid(detalle) "
                "THEN coalesce(json_extract(detalle, '$.motivo'), '') ELSE '' END, count(*), "
                # Por fecha: por tipo, SQLite recorrería los trabajos de dos años.
                "max(fecha) FROM actividad INDEXED BY indice_actividad_fecha "
                "WHERE tipo = 'TRABAJO_TERMINADO' "
                "AND resultado = 'fallo' AND fecha >= ? GROUP BY 1, 2 ORDER BY 3 DESC, 4 DESC",
                (_iso_ms(desde),),
            ).fetchall()
        return [
            (str(trabajo), str(motivo), int(cuantas), _fecha_o_nada(ultima))
            for trabajo, motivo, cuantas, ultima in filas
        ]

    # --- Comprobar ------------------------------------------------------------

    def _ruta(self) -> Path | None:
        """Archivo de la base, para abrir una conexión de lectura aparte."""
        return self._archivo

    @contextmanager
    def _lectora(self) -> Iterator[sqlite3.Connection]:
        """Lectura coherente sin frenar a quien apunta.

        Una conexión aparte en sólo lectura: con WAL, recorrer un millón de filas
        no retiene el cerrojo ni a quien escribe. Sin archivo (una base en
        memoria), la propia conexión bajo el cerrojo.
        """
        ruta = self._ruta()
        if ruta is None:  # pragma: no cover - sólo con una base en memoria
            with self._cerrojo, _instantanea(self._conexion) as conexion:
                yield conexion
            return
        lectora = abrir_solo_lectura(ruta)
        try:
            with _instantanea(lectora) as conexion:
                yield conexion
        finally:
            lectora.close()

    def _version_datos(self) -> int:
        """``PRAGMA data_version`` de la conexión del almacén.

        Cambia cada vez que otra conexión confirma un cambio en la base; lo que se
        escribe por esta misma conexión (los apuntes, los usuarios) no lo mueve.
        """
        with self._cerrojo:
            return int(self._conexion.execute("PRAGMA data_version").fetchone()[0])

    def verificar(self, aprovechar_lo_comprobado: bool = False) -> Integridad:
        """Recorre la cadena desde donde empieza (tras la última purga).

        Con ``aprovechar_lo_comprobado`` (la consulta de la interfaz) no se vuelve a
        recorrer el tramo que ya salió íntegro en una verificación anterior de este
        proceso: se revalida su último apunte y se sigue desde ahí. Recorrer un
        millón de apuntes entero cuesta unos 6 s; lo nuevo, casi nada.

        Lo aprovechado sólo vale mientras ninguna otra conexión haya escrito en la
        base (``PRAGMA data_version``), en la ruta de la base siga el mismo archivo
        (``_identidad``: nadie lo ha sustituido por otro) y la cadena empiece donde
        empezaba (``meta``, que cambia con la purga). Así, si un editor de SQLite o la
        consola tocan un apunte ya comprobado, se recorre entera y la manipulación se ve. Lo que el
        atajo **no** ve es un cambio en un apunte ya comprobado (salvo el último)
        hecho por la propia conexión del servidor, es decir, por código que corre
        dentro del servidor: eso lo ve la verificación completa, la de siempre sin
        el atajo (la consola), y la primera tras cada arranque (lo comprobado vive
        en memoria).
        """
        if not aprovechar_lo_comprobado:
            with self._lectora() as conexion:
                return _verificar_cadena(conexion)[0]
        version = self._version_datos()
        archivo = _identidad(self._ruta())
        previo = self._comprobado
        punto = (
            previo
            if previo is not None and previo.version_datos == version and previo.archivo == archivo
            else None
        )
        with self._lectora() as conexion:
            integridad, tramo = _verificar_cadena(conexion, punto)
        if self._version_datos() != version or _identidad(self._ruta()) != archivo:
            # Otra conexión escribió, o cambió el archivo, mientras se recorría: lo
            # aprovechado podría no valer, así que se recorre entera y no se guarda nada.
            self._comprobado = None
            if punto is not None:
                with self._lectora() as conexion:
                    integridad = _verificar_cadena(conexion)[0]
            return integridad
        self._comprobado = (
            None if tramo is None else replace(tramo, version_datos=version, archivo=archivo)
        )
        return integridad

    def comparar_con_copia(self, ruta: Path) -> Integridad:
        """Comprueba que la cadena de una copia es un prefijo de la actual.

        Mismos ``id`` y ``hash`` hasta donde llega la copia, salvo lo que la
        actual ya purgó. Así se nota una reescritura de la cadena hecha después
        de la copia. La copia se abre inmutable y en sólo lectura: no se toca ni
        se le crea nada al lado.

        Una copia que no existe da ``RecursoNoEncontrado``, y una que no es una
        base o está dañada, ``ArchivoCorrupto``: no son una manipulación del
        registro, así que no salen como ``problema`` de la ``Integridad``. Si la que
        no se puede leer es la base viva, retenida por otro proceso,
        ``ServidorOcupado`` (véase ``_error_al_comparar``).
        """
        if not ruta.is_file():
            raise RecursoNoEncontrado(
                f"No se encuentra la copia «{ruta.name}». Compruebe que el archivo existe "
                "en la carpeta de copias."
            )
        try:
            copia = abrir_solo_lectura(ruta, inmutable=True)
        except sqlite3.Error as error:
            raise _copia_ilegible(ruta) from error
        try:
            with self._lectora() as actual, _instantanea(copia):
                try:
                    return _comparar(copia, actual)
                except sqlite3.DatabaseError as error:
                    raise _error_al_comparar(ruta, error) from error
        except sqlite3.DatabaseError as error:
            # El BEGIN de la instantánea ya lee la cabecera de la copia.
            raise _error_al_comparar(ruta, error) from error
        finally:
            copia.close()


# Códigos primarios de SQLite para «ocupada»: SQLITE_BUSY y SQLITE_LOCKED.
_CODIGOS_OCUPADA = frozenset({5, 6})

# Lo que espera ``ColaApuntes.cerrar`` al parar el servidor: holgado para lo normal (un
# apunte tarda milisegundos) y muy por debajo de los 90 s tras los que systemd lo mata.
SEGUNDOS_CERRAR_COLA = 20.0


class ColaApuntes:
    """Los apuntes de lo que ya ocurrió, escritos por un hilo propio y en orden.

    El fin de un trabajo, una sesión caducada o las sesiones borradas al salir o en
    una baja ya ocurrieron: se apuntan con reintento (spec §4.1), que con la base
    ocupada espera hasta ``segundos`` más el ``busy_timeout``. Esperar en el hilo de
    las tareas (uno solo) retrasaba la cola de trabajos de todos, y en una petición,
    la respuesta: aquí espera sólo este hilo. Uno, para que salgan en el orden en
    que se encolaron.

    Lo que no se puede escribir por otra causa que la base ocupada (un apunte que no
    valida, la conexión ya cerrada) también se cuenta en ``apuntes_perdidos``, sin
    datos en el registro del servidor. Al parar el servidor, ``cerrar`` espera a lo
    encolado **antes** de cerrar la base, pero como mucho ``SEGUNDOS_CERRAR_COLA``: con
    la base ocupada cada apunte esperaría 5 s más el ``busy_timeout``, y con muchos el
    apagado no terminaría antes de que systemd lo matara (``TimeoutStopSec``, 90 s por
    defecto; véase ``despliegue/cruce-fuzzy.service``). Lo que queda sin escribir al
    vencer el plazo se cuenta como perdido. Tras cerrarla, el hilo se recrea al primer
    uso (las pruebas arrancan y paran la aplicación varias veces).
    """

    def __init__(self) -> None:
        self._ejecutor: ThreadPoolExecutor | None = None
        self._pendientes: set[Future[None]] = set()
        self._cerrojo = threading.Lock()

    def encolar(self, almacen: AlmacenActividad, apunte: Apunte) -> None:
        """Deja ``apunte`` para que se escriba en ``almacen``; vuelve enseguida."""
        with self._cerrojo:
            if self._ejecutor is None:
                self._ejecutor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="apuntes")
            pendiente = self._ejecutor.submit(_escribir_encolado, almacen, apunte)
            self._pendientes.add(pendiente)
        pendiente.add_done_callback(self._terminado)

    def _terminado(self, pendiente: Future[None]) -> None:
        with self._cerrojo:
            self._pendientes.discard(pendiente)

    def esperar(self) -> None:
        """Espera a que se escriba lo encolado hasta ahora."""
        with self._cerrojo:
            if self._ejecutor is None:
                return
            pendiente = self._ejecutor.submit(lambda: None)
        pendiente.result()

    def cerrar(self, plazo: float | None = None) -> None:
        """Escribe lo encolado durante ``plazo`` segundos como mucho y para el hilo.

        Lo que al vencer el plazo no ha empezado a escribirse no se escribe: se cuenta
        en ``apuntes_perdidos`` y se avisa (sólo cuántos). El que se esté escribiendo
        en ese momento sigue en su hilo y, si falla, se cuenta él.
        """
        espera = SEGUNDOS_CERRAR_COLA if plazo is None else plazo
        with self._cerrojo:
            ejecutor, self._ejecutor = self._ejecutor, None
            pendientes = set(self._pendientes)
        if ejecutor is None:
            return
        wait(pendientes, timeout=espera)
        sin_escribir = sum(1 for pendiente in pendientes if pendiente.cancel())
        ejecutor.shutdown(wait=False, cancel_futures=True)
        for _ in range(sin_escribir):
            sumar_perdido()
        if sin_escribir:
            registro.warning(
                "Al parar, %d apuntes de la cola no se escribieron a tiempo en el registro "
                "de actividad (base ocupada)",
                sin_escribir,
            )


def _escribir_encolado(almacen: AlmacenActividad, apunte: Apunte) -> None:
    try:
        almacen.apuntar_con_reintento(apunte)
    except Exception as error:
        # La base ocupada ya la cuenta ``apuntar_con_reintento``; esto es lo demás.
        sumar_perdido()
        registro.warning(
            "No se pudo escribir un apunte %s en el registro de actividad (%s)",
            apunte.tipo,
            type(error).__name__,
        )


cola_apuntes = ColaApuntes()
"""La cola de apuntes del proceso; ``main`` la cierra al parar, antes que la base."""


class PurgaDiaria:
    """La purga del registro, como mucho una vez al día (la llama el barrido de ``main``).

    La marca de la última vez vive en memoria: tras un arranque se purga en el primer
    barrido, y después cada 24 horas. Se marca al intentarlo, salga o no: con la base
    ocupada no se reintenta en cada barrido (cada 5 minutos, y cada falla contaría un
    apunte perdido), sino al día siguiente; un día de retraso en borrar lo que tiene
    dos años no importa.

    Antes se mira, en sólo lectura, si hay algo que purgar: si no, no se intenta, y una
    base ocupada no cuenta como perdido un ``PURGA`` que no se iba a escribir.

    ``AlmacenActividad.purgar`` no reintenta; aquí sí, ``segundos_reintento`` (5 s,
    como los demás apuntes de lo que ya ocurre solo, spec §4.1), si la base está
    ocupada. Si ni así, o si SQLite falla por otra causa (base dañada, disco lleno: no
    se reintenta, no se arregla en segundos), se cuenta en ``apuntes_perdidos`` y se
    avisa en el registro del servidor, sin datos. La purga va en una transacción con su
    apunte ``PURGA``: si falla, no se borra nada.

    **Bloquea el hilo**: desde el barrido, en ``asyncio.to_thread``.
    """

    def __init__(
        self,
        reloj: Callable[[], float] = time.monotonic,
        segundos_reintento: float = 5.0,
    ) -> None:
        self._reloj = reloj
        self._segundos_reintento = segundos_reintento
        self._ultima: float | None = None
        self._cerrojo = threading.Lock()

    def ejecutar_si_toca(self, almacen: AlmacenActividad) -> int | None:
        """Purga si no se hizo en las últimas 24 horas. Devuelve cuántos borró, o ``None``.

        ``0`` si no había nada que purgar. ``None`` si aún no tocaba, si la base siguió
        ocupada todo el reintento o si SQLite falló por otra causa.
        """
        with self._cerrojo:
            ahora = self._reloj()
            if self._ultima is not None and ahora - self._ultima < _SEGUNDOS_ENTRE_PURGAS:
                return None
            self._ultima = ahora
        try:
            if not almacen.hay_que_purgar():
                return 0
        except sqlite3.Error:
            pass  # que lo intente ``purgar``: si tampoco puede, aquí se cuenta
        limite = time.monotonic() + self._segundos_reintento
        motivo = "base ocupada"
        while True:
            try:
                return almacen.purgar()
            except ServidorOcupado:
                restante = limite - time.monotonic()
                if restante <= 0:
                    break
                time.sleep(min(0.1, restante))
            except sqlite3.Error as error:
                motivo = type(error).__name__
                break
        sumar_perdido()
        registro.warning(
            "No se pudo purgar el registro de actividad ni escribir su apunte PURGA "
            "(%s); se intentará de nuevo mañana",
            motivo,
        )
        return None


def _error_al_comparar(
    ruta: Path, error: sqlite3.DatabaseError
) -> ArchivoCorrupto | ServidorOcupado:
    """De quién es la falla al comparar: de la base viva si está ocupada, si no, de la copia.

    La copia se abre inmutable: SQLite no le pone ni le mira cerrojos, así que nunca
    responde «ocupada». Un ``SQLITE_BUSY`` o ``SQLITE_LOCKED`` sólo puede venir de la
    base viva (otro proceso la retiene más que la espera): achacárselo a la copia
    diría que está dañada cuando basta con reintentar.
    """
    codigo = getattr(error, "sqlite_errorcode", None)
    if isinstance(error, sqlite3.OperationalError) and (
        (codigo is not None and (codigo & 0xFF) in _CODIGOS_OCUPADA)
        or (codigo is None and "locked" in str(error).lower())
    ):
        return ServidorOcupado(
            "La base de usuarios está ocupada ahora mismo y no se pudo comparar con "
            "la copia. Vuelva a intentarlo en unos segundos."
        )
    return _copia_ilegible(ruta)


def _copia_ilegible(ruta: Path) -> ArchivoCorrupto:
    return ArchivoCorrupto(
        f"No se pudo leer la copia «{ruta.name}»: no es una base de usuarios o está "
        "dañada. Compare con otra copia y conserve ésta por si hiciera falta revisarla."
    )


def _archivo_de(conexion: sqlite3.Connection) -> Path | None:
    """El archivo de la base de ``conexion``, o nada si es una base en memoria."""
    for _, nombre, archivo in conexion.execute("PRAGMA database_list"):
        if nombre == "main":
            return Path(archivo) if archivo else None
    return None  # pragma: no cover


def _a_purgar(conexion: sqlite3.Connection, hasta: str) -> tuple[int, int, int | None]:
    """El tramo que borra la purga: ``(tope, cuántos, último id)``; se borra ``id < tope``.

    Todo lo anterior al primer apunte dentro del plazo; si no hay ninguno, todo.
    """
    primero, ultimo = conexion.execute(
        "SELECT (SELECT min(id) FROM actividad WHERE fecha >= ?), (SELECT max(id) FROM actividad)",
        (hasta,),
    ).fetchone()
    tope = int(primero) if primero is not None else int(ultimo or 0) + 1
    cuantos = int(
        conexion.execute("SELECT count(*) FROM actividad WHERE id < ?", (tope,)).fetchone()[0]
    )
    return tope, cuantos, None if ultimo is None else int(ultimo)


def _como_fila(fila: tuple[object, ...]) -> FilaActividad:
    try:
        detalle = json.loads(str(fila[7]))
    except ValueError:
        detalle = None
    fecha = _fecha_o_nada(fila[1]) or datetime.min.replace(tzinfo=UTC)
    return FilaActividad(
        id=cast(int, fila[0]),
        fecha=fecha,
        usuario=str(fila[2]),
        ip=str(fila[3]),
        tipo=str(fila[4]),
        trabajo=str(fila[5]),
        sesion=str(fila[6]),
        detalle=detalle if isinstance(detalle, dict) else {},
        resultado=cast(Resultado, str(fila[8])),
    )


_NOMBRES_HUELLA = (
    "id",
    "fecha",
    "usuario",
    "ip",
    "tipo",
    "trabajo",
    "sesion",
    "detalle",
    "resultado",
    "hash_anterior",
)


def _campos(fila: tuple[object, ...]) -> dict[str, object]:
    """Las columnas de una fila leída con ``_COLUMNAS`` que entran en su huella."""
    return dict(zip(_NOMBRES_HUELLA, fila[:10], strict=True))


def _verificar_cadena(
    conexion: sqlite3.Connection, punto: _Tramo | None = None
) -> tuple[Integridad, _Tramo | None]:
    """Recorre la cadena; con ``punto``, sólo desde lo ya comprobado.

    Devuelve además hasta dónde llegó, si salió íntegra y con algún apunte, para
    aprovecharlo la vez siguiente. ``punto`` se usa sólo si la cadena sigue
    empezando donde empezaba y su último apunte sigue intacto (mismo ``hash`` y
    una huella que cuadra con su contenido); si no, se recorre entera y se dice
    dónde se rompe.
    """
    meta = dict(
        conexion.execute(
            "SELECT clave, valor FROM meta "
            "WHERE clave IN ('actividad_desde_id', 'actividad_desde_hash')"
        ).fetchall()
    )
    meta_id = None if "actividad_desde_id" not in meta else str(meta["actividad_desde_id"])
    meta_hash = None if "actividad_desde_hash" not in meta else str(meta["actividad_desde_hash"])
    desde_id = int(meta_id) if meta_id is not None else None
    anterior = meta_hash if meta_hash is not None else CEROS
    anterior_id: int | None = None
    comprobados = 0
    desde: datetime | None = None
    ultimo_id = 0
    if punto is not None and (punto.meta_id, punto.meta_hash) == (meta_id, meta_hash):
        fila = conexion.execute(
            f"SELECT {_COLUMNAS} FROM actividad WHERE id = ?", (punto.ultimo_id,)
        ).fetchone()
        if (
            fila is not None
            and fila[10] == punto.ultimo_hash
            and _huella(_campos(fila)) == fila[10]
        ):
            anterior = punto.ultimo_hash
            anterior_id = ultimo_id = punto.ultimo_id
            comprobados = punto.comprobados
            desde = punto.desde

    def roto(problema: str, apunte: int) -> tuple[Integridad, None]:
        return Integridad(False, comprobados, desde, problema, None, apunte), None

    while True:
        bloque = conexion.execute(
            f"SELECT {_COLUMNAS} FROM actividad WHERE id > ? ORDER BY id LIMIT ?",
            (ultimo_id, _BLOQUE_VERIFICAR),
        ).fetchall()
        if not bloque:
            break
        for fila in bloque:
            identificador = int(fila[0])
            if anterior_id is None:
                desde = _fecha_o_nada(fila[1])
                if (desde_id is not None and identificador != desde_id) or fila[9] != anterior:
                    # Sin purga, la cadena empieza en el 1 (``AUTOINCREMENT``).
                    debido = desde_id if desde_id is not None else 1
                    return roto(
                        f"El primer apunte que queda, el {identificador}, no es donde debe "
                        "empezar el registro: falta algún apunte del principio o se "
                        "cambió fuera de la aplicación.",
                        min(debido, identificador),
                    )
            elif fila[9] != anterior:
                return roto(
                    f"El apunte {identificador} no sigue al anterior ({anterior_id}): se "
                    "borró o se intercaló algún apunte entre ellos fuera de la aplicación.",
                    anterior_id + 1,
                )
            if _huella(_campos(fila)) != fila[10]:
                return roto(
                    f"El apunte {identificador} se modificó fuera de la aplicación: su "
                    "huella no cuadra con su contenido.",
                    identificador,
                )
            anterior = str(fila[10])
            anterior_id = identificador
            comprobados += 1
        ultimo_id = int(bloque[-1][0])
    if anterior_id is None and desde_id is not None:
        return roto(
            f"El registro está vacío, pero debería empezar en el apunte {desde_id}: se "
            "borraron apuntes fuera de la aplicación.",
            desde_id,
        )
    # El mayor id que SQLite ha dado nunca (``AUTOINCREMENT``): no baja al borrar, y
    # un ROLLBACK lo deja como estaba. Si es mayor que el último que queda, faltan
    # los últimos. La purga no lo dispara (deja su PURGA, que es el último), y una
    # copia restaurada trae el suyo. Sólo lo burla quien edite también esa tabla.
    fila_secuencia = conexion.execute(
        "SELECT seq FROM sqlite_sequence WHERE name = 'actividad'"
    ).fetchone()
    secuencia = int(fila_secuencia[0]) if fila_secuencia is not None else 0
    if secuencia > (anterior_id or 0):
        if anterior_id is None:
            return roto(
                f"El registro está vacío, pero llegó al apunte {secuencia}: se borraron "
                "apuntes fuera de la aplicación.",
                1,
            )
        return roto(
            f"Faltan los últimos apuntes: el registro llegó al {secuencia} y ahora termina "
            f"en el {anterior_id}. Se borraron fuera de la aplicación.",
            anterior_id + 1,
        )
    integridad = Integridad(True, comprobados, desde, None, None)
    if anterior_id is None:
        return integridad, None
    return integridad, _Tramo(meta_id, meta_hash, anterior_id, anterior, comprobados, desde)


AVISO_COPIA_POSTERIOR = (
    "Si se volvió a una copia de la base, las copias posteriores salen así: apártelas "
    "(README «Al volver a una copia de la base»)."
)
"""Lo que se añade cuando una copia no cuadra: tras restaurar una copia anterior y volver
a usar la aplicación, las posteriores cuentan otra historia desde ese punto."""


def _comparar(copia: sqlite3.Connection, actual: sqlite3.Connection) -> Integridad:
    tiene_tabla = copia.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'actividad'"
    ).fetchone()
    if tiene_tabla is None:
        return Integridad(
            True,
            0,
            None,
            None,
            "La copia es de antes del registro de actividad: no hay apuntes que comparar.",
        )
    primero_actual, ultimo_actual = actual.execute(
        "SELECT min(id), max(id) FROM actividad"
    ).fetchone()
    ultimo_copia = copia.execute("SELECT max(id) FROM actividad").fetchone()[0]
    comprobados = 0
    desde: datetime | None = None
    # Lo que la actual ya purgó no se compara; si la actual está vacía, nada.
    ultimo_id = int(primero_actual) - 1 if primero_actual is not None else 0
    while primero_actual is not None:
        bloque = copia.execute(
            "SELECT id, hash, fecha FROM actividad WHERE id > ? ORDER BY id LIMIT ?",
            (ultimo_id, _BLOQUE_VERIFICAR),
        ).fetchall()
        if not bloque:
            break
        actuales = dict(
            actual.execute(
                "SELECT id, hash FROM actividad WHERE id BETWEEN ? AND ?",
                (bloque[0][0], bloque[-1][0]),
            ).fetchall()
        )
        for identificador, huella, fecha in bloque:
            if identificador > ultimo_actual:
                break
            if desde is None:
                desde = _fecha_o_nada(fecha)
            if identificador not in actuales:
                return Integridad(
                    False,
                    comprobados,
                    desde,
                    f"El apunte {identificador} está en la copia pero falta en el registro "
                    "actual: se borró fuera de la aplicación después de la copia.",
                    None,
                    identificador,
                    ultimo_copia,
                )
            if actuales[identificador] != huella:
                return Integridad(
                    False,
                    comprobados,
                    desde,
                    f"El apunte {identificador} no coincide con el de la copia: el registro "
                    "se reescribió fuera de la aplicación después de la copia. "
                    f"{AVISO_COPIA_POSTERIOR}",
                    None,
                    identificador,
                    ultimo_copia,
                )
            comprobados += 1
        ultimo_id = int(bloque[-1][0])
        if ultimo_id > ultimo_actual:
            break
    aviso = None
    if ultimo_copia is not None and (ultimo_actual is None or ultimo_copia > ultimo_actual):
        hasta_actual = 0 if ultimo_actual is None else ultimo_actual
        aviso = (
            f"La cadena actual es más corta que la de la copia (llega al apunte "
            f"{hasta_actual} y la copia al {ultimo_copia}). Lo normal es que se haya vuelto "
            "a una copia anterior; si nadie lo hizo, avise a quien instaló el servidor y "
            "conserve las copias."
        )
    return Integridad(True, comprobados, desde, None, aviso, ultimo=ultimo_copia)

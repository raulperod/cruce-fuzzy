"""Sesiones de trabajo: directorio aislado, metadatos y expiración.

Cada sesión tiene un identificador de 256 bits generado con ``secrets`` y un
directorio propio. **Ningún nombre de archivo procede del usuario**: dentro del
directorio sólo escribimos nombres que generamos nosotros (``a.csv``,
``a.parquet``, ``resultado_<id>.xlsx``). El nombre original se guarda saneado y
sólo se usa para mostrarlo y para proponer el nombre de descarga.

Los datos leídos se conservan en Parquet, no en memoria: las peticiones
posteriores leen únicamente las columnas que necesitan.
"""

from __future__ import annotations

import logging
import re
import secrets
import shutil
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from typing import Any, Literal

from config import ajustes
from errores import (
    DemasiadasSesiones,
    DemasiadasSesionesPropias,
    RecursoNoEncontrado,
    SesionNoEncontrada,
)

registro = logging.getLogger("cruce_fuzzy.sesiones")

# 32 bytes en base64 seguro para URL son siempre 43 caracteres.
PATRON_ID = re.compile(r"^[A-Za-z0-9_-]{43}$")
_CARACTERES_PROHIBIDOS = re.compile(r"[^\w\s.()\-]", re.UNICODE)
RANURAS = ("a", "b")


def generar_id() -> str:
    return secrets.token_urlsafe(32)


def sanear_nombre(nombre: str | None) -> str:
    """Deja un nombre apto para mostrar y para la cabecera de descarga.

    No se usa nunca para construir rutas; aun así se le quita cualquier
    componente de directorio antes de nada.
    """
    # PureWindowsPath entiende «\» y «/» en cualquier sistema; Path, en Linux, sólo «/»,
    # y los navegadores a veces envían la ruta completa de Windows.
    base = PureWindowsPath(nombre or "").name
    limpio = _CARACTERES_PROHIBIDOS.sub("_", base).strip()
    return limpio[:120] or "archivo"


@dataclass
class ArchivoSesion:
    """Metadatos de uno de los dos archivos cargados."""

    ranura: str
    nombre_mostrado: str
    formato: str
    tamano_bytes: int
    filas: int
    columnas: list[dict[str, Any]]
    vista_previa: dict[str, Any]
    hojas: tuple[str, ...] = ()
    hoja_activa: str | None = None
    codificacion: str | None = None
    delimitador: str | None = None
    avisos: tuple[str, ...] = ()
    extension: str = ""
    # La fila de los nombres de las columnas (desde 1); los datos empiezan en la siguiente.
    fila_cabecera: int = 1
    # Al consolidar se reescribió, y tenía dibujos que la copia no conserva.
    perdio_dibujos: bool = False

    @property
    def nombres_columnas(self) -> list[str]:
        return [str(columna["nombre"]) for columna in self.columnas]


@dataclass
class Descarga:
    """Archivo de resultado listo para servirse una vez."""

    ruta: Path
    nombre: str
    bytes: int
    # Qué trabajo lo generó, para el registro de actividad («cruzar», «separar»…).
    trabajo: str = ""
    # También para el registro: cuántas filas (Cruzar) o grupos (Duplicados) decidió una
    # persona y cuántas filas se quitaron al depurar.
    decisiones: int = 0
    quitadas: int = 0
    # Se está entregando (``GET /descargas/{id}``): el barrido de las descargas
    # generadas no lo toca. Lo pone y lo mira cada uno con ``cerrojo_descargas``.
    sirviendo: bool = False


@dataclass
class CopiaAnterior:
    """Cómo estaba todo justo antes de la última actualización, para deshacerla.

    Guarda la versión, la descripción del base y los archivos devueltos que se
    aplicaron (sus archivos siguen en disco hasta que se deshace o se descarta
    la copia). Sólo hay un nivel: al aplicar otra vez, la copia anterior se
    sustituye.
    """

    version: int
    info_base: Any
    extension: str
    aportaciones: list[tuple[str, Any]]
    decisiones: dict[str, dict[str, Any]] = field(default_factory=dict)
    huellas: dict[str, int] = field(default_factory=dict)
    huellas_ronda: dict[str, str] = field(default_factory=dict)


@dataclass
class EstadoConsolidacion:
    """Lo que dura entre una actualización del archivo base y la siguiente.

    El archivo base se carga una vez y se va actualizando con cada archivo que
    devuelve la gente, sin volver a subirlo. ``version`` cuenta cuántas veces
    se ha actualizado y ``bitacora`` deja constancia de qué se aplicó y desde
    qué archivos.
    """

    aportaciones: list[str] = field(default_factory=list)
    informe: Any = None
    # Los devueltos (sus ranuras) que leyó ``informe``, en su orden: aplicar aparta y
    # da por aplicados éstos, no los que haya en la ronda en ese momento.
    ranuras_informe: list[str] = field(default_factory=list)
    version: int = 0
    bitacora: list[dict[str, Any]] = field(default_factory=list)
    copia_anterior: CopiaAnterior | None = None
    # Lo que una persona ya decidió celda a celda («fila|columna» -> versión y
    # si lo aplicó o lo rechazó). En la ronda siguiente, un devuelto que vuelva
    # a proponer algo sobre esa celda no puede pasar por encima sin avisar.
    decisiones: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Huella (SHA-256) de cada devuelto ya aplicado -> versión en que se aplicó,
    # para avisar si se vuelve a cargar el mismo archivo.
    huellas: dict[str, int] = field(default_factory=dict)
    # Huella de cada devuelto cargado en la ronda actual (ranura -> huella).
    huellas_ronda: dict[str, str] = field(default_factory=dict)
    # La operación que está cambiando el base ahora («aplicar», «deshacer», «base»),
    # o ``None``. Mientras hay una, las otras y quitar un devuelto responden 409: la
    # copia para deshacer y el apartado de la ronda cuentan con sus archivos. El
    # cerrojo junta la comprobación y el cambio (``rutas/consolidacion._ocupar``).
    en_curso: str | None = None
    cerrojo: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)


@dataclass
class EstadoUnion:
    """Los archivos de «Unir varios archivos», en el orden en que se unirán."""

    archivos: list[str] = field(default_factory=list)
    # Huella (SHA-256) de cada archivo cargado, para avisar de uno repetido.
    huellas: dict[str, str] = field(default_factory=dict)


@dataclass
class Sesion:
    """Estado de una sesión de trabajo."""

    identificador: str
    directorio: Path
    creada: float
    ultimo_acceso: float
    archivos: dict[str, ArchivoSesion] = field(default_factory=dict)
    tareas: dict[str, Any] = field(default_factory=dict)
    descargas: dict[str, Descarga] = field(default_factory=dict)
    # Las descargas generadas en segundo plano (``rutas/generacion.py``): id de su
    # tarea -> trabajo. Su progreso y su resultado sólo valen con un id de aquí y del
    # mismo trabajo; el de un cruce o de otro trabajo da 404.
    generaciones: dict[str, str] = field(default_factory=dict)
    consolidacion: EstadoConsolidacion = field(default_factory=EstadoConsolidacion)
    union: EstadoUnion = field(default_factory=EstadoUnion)
    # Quien la creó (su usuario). ``None`` con el control de acceso apagado.
    propietario: str | None = None
    # La pone ``GestorSesiones`` al retirarla (salir, desactivar, borrar, barrido).
    # Con ella y ``cerrojo_tareas``, ``RegistroTareas.lanzar`` no encola una tarea
    # en una sesión que ya no existe: la ruta pudo obtenerla justo antes.
    eliminada: bool = False
    cerrojo_tareas: threading.Lock = field(
        default_factory=threading.Lock, repr=False, compare=False
    )
    # Una publicación de una subida cada vez (``rutas/archivos.publicar_archivo``, en un
    # hilo): dos a la misma ranura no pueden intercalar sus ``os.replace``.
    cerrojo_publicar: threading.Lock = field(
        default_factory=threading.Lock, repr=False, compare=False
    )
    # Junta la entrega de una descarga y el barrido de las generadas sin servir.
    cerrojo_descargas: threading.Lock = field(
        default_factory=threading.Lock, repr=False, compare=False
    )

    def ruta_origen(self, ranura: str, extension: str) -> Path:
        return self.directorio / f"{ranura}{extension}"

    def ruta_parquet(self, ranura: str) -> Path:
        return self.directorio / f"{ranura}.parquet"

    def ruta_descarga(self, identificador: str, extension: str) -> Path:
        return self.directorio / f"resultado_{identificador}{extension}"

    def archivo(self, ranura: str) -> ArchivoSesion:
        if ranura not in self.archivos:
            raise RecursoNoEncontrado(f"Todavía no se ha cargado el Archivo {ranura.upper()}.")
        return self.archivos[ranura]


MotivoRetirada = Literal["borrada", "caducada"]
AlRetirar = Callable[[Sesion, MotivoRetirada], None]
"""Observador de las sesiones que se retiran (para el registro de actividad)."""


class GestorSesiones:
    """Almacén de sesiones en memoria con limpieza por expiración.

    ``al_retirar``, si lo hay, se llama con cada sesión que se retira y el
    motivo: ``"borrada"`` (``eliminar`` y ``eliminar_de``: terminar, salir, una
    baja) o ``"caducada"`` (el barrido, ``crear`` que barre antes, u ``obtener``
    de una ya caducada). Se llama **fuera del cerrojo** y después de retirarla:
    puede tardar (apuntar espera a la base) sin frenar a las demás sesiones, y
    una falla suya se registra sin datos y no impide nada. Al parar el servidor
    (``eliminar_todas``) no se avisa.
    """

    def __init__(
        self,
        raiz: Path | None = None,
        minutos_expiracion: int | None = None,
        max_sesiones: int | None = None,
        al_retirar: AlRetirar | None = None,
        max_por_persona: int | None = None,
    ) -> None:
        self.raiz = raiz or ajustes.directorio_temporal
        self.minutos_expiracion = (
            minutos_expiracion
            if minutos_expiracion is not None
            else ajustes.minutos_expiracion_sesion
        )
        self.max_sesiones = (
            max_sesiones if max_sesiones is not None else ajustes.max_sesiones_simultaneas
        )
        self.max_por_persona = (
            max_por_persona if max_por_persona is not None else ajustes.max_sesiones_por_persona
        )
        self.al_retirar = al_retirar
        self._sesiones: dict[str, Sesion] = {}
        self._cerrojo = threading.Lock()

    # --- ciclo de vida ----------------------------------------------------

    def preparar(self) -> None:
        """Crea la raíz temporal y borra restos de ejecuciones anteriores."""
        if self.raiz.exists():
            shutil.rmtree(self.raiz, ignore_errors=True)
        self.raiz.mkdir(parents=True, exist_ok=True)

    def crear(self, propietario: str | None = None) -> Sesion:
        """Crea una sesión de ``propietario``, si queda sitio en el servicio y para él.

        Dos topes: el de todos (``max_sesiones``, ``DemasiadasSesiones``, 503) y, si
        hay dueño, el de cada persona (``max_por_persona``,
        ``DemasiadasSesionesPropias``, 429), para que una sola no deje sin sitio a
        las demás. Los dos se miran después de barrer las caducadas.

        Todo ocurre bajo el cerrojo: la comprobación del tope y el alta deben
        ser atómicas, porque FastAPI atiende varias peticiones a la vez y si no
        podrían colarse más sesiones de las permitidas.
        """
        caducadas: list[Sesion] = []
        try:
            with self._cerrojo:
                # Primero se liberan las caducadas: una sesión abandonada no debe
                # dejar fuera a un usuario nuevo sólo porque nadie la cerró.
                caducadas = self._barrer_sin_cerrojo()
                if len(self._sesiones) >= self.max_sesiones:
                    raise DemasiadasSesiones(
                        f"El servicio ya tiene {self.max_sesiones} sesiones abiertas, que es el "
                        "máximo permitido. Espere a que alguna termine o caduque por inactividad "
                        f"({self.minutos_expiracion} minutos) e inténtelo de nuevo."
                    )
                # Sin dueño (control apagado) cada sesión es de sí misma: sólo cuenta
                # el tope de todos.
                if propietario is not None:
                    propias = sum(
                        1 for otra in self._sesiones.values() if otra.propietario == propietario
                    )
                    if propias >= self.max_por_persona:
                        raise DemasiadasSesionesPropias(
                            f"Ya tiene {propias} tareas abiertas, que es el máximo por persona. "
                            "Termine alguna con «Terminar y borrar», o cierre las pestañas "
                            "que no use y espere a que caduquen por inactividad "
                            f"({self.minutos_expiracion} minutos), e inténtelo de nuevo."
                        )

                identificador = generar_id()
                directorio = self.raiz / identificador
                directorio.mkdir(parents=True, exist_ok=False, mode=0o700)
                ahora = time.time()
                sesion = Sesion(
                    identificador=identificador,
                    directorio=directorio,
                    creada=ahora,
                    ultimo_acceso=ahora,
                    propietario=propietario,
                )
                self._sesiones[identificador] = sesion
                abiertas = len(self._sesiones)
        finally:
            self._despedir(caducadas, "caducada")

        registro.info("sesión creada (%d de %d abiertas)", abiertas, self.max_sesiones)
        return sesion

    def obtener(self, identificador: str) -> Sesion:
        """Devuelve la sesión y actualiza su marca de último acceso, **sin mirar de quién es**.

        Para uso interno (``obtener_de``) y de las pruebas. Las rutas usan
        ``obtener_de`` a través de ``SesionActual``: saltarse al dueño es dar a
        cualquiera el trabajo de otra persona, y ya pasó una vez (el ``DELETE``
        de una sesión no lo comprobaba).

        El identificador se valida contra la expresión regular *antes* de
        usarse para nada: es lo que impide que llegue a construirse una ruta con
        ``..`` o con separadores de directorio.
        """
        if not PATRON_ID.match(identificador or ""):
            raise SesionNoEncontrada("La sesión no existe o ya caducó.")
        with self._cerrojo:
            sesion = self._sesiones.get(identificador)
            if sesion is not None and not self._ha_caducado(sesion):
                sesion.ultimo_acceso = time.time()
                return sesion
            caducada = self._eliminar_sin_cerrojo(identificador) if sesion is not None else None
        self._despedir([caducada] if caducada is not None else [], "caducada")
        raise SesionNoEncontrada("La sesión no existe o ya caducó.")

    def obtener_de(self, identificador: str, propietario: str | None) -> Sesion:
        """Como ``obtener``, pero sólo si la sesión es de ``propietario``.

        La de otra persona da el mismo error que una que no existe, y no se le
        renueva la caducidad. La comparación es estricta en los dos sentidos:
        una sesión sin dueño no es de nadie que haya entrado, y una con dueño no
        es de quien llega sin control de acceso.
        """
        if not PATRON_ID.match(identificador or ""):
            raise SesionNoEncontrada("La sesión no existe o ya caducó.")
        with self._cerrojo:
            sesion = self._sesiones.get(identificador)
            if sesion is not None and sesion.propietario != propietario:
                raise SesionNoEncontrada("La sesión no existe o ya caducó.")
        return self.obtener(identificador)

    def eliminar(self, identificador: str, propietario: str | None = None) -> None:
        """Elimina la sesión si es de ``propietario``.

        Si no existe o es de otra persona, no hace nada: así la respuesta no
        distingue una de otra.
        """
        if not PATRON_ID.match(identificador or ""):
            raise SesionNoEncontrada("La sesión no existe o ya caducó.")
        borrada: Sesion | None = None
        with self._cerrojo:
            sesion = self._sesiones.get(identificador)
            if sesion is not None and sesion.propietario == propietario:
                borrada = self._eliminar_sin_cerrojo(identificador)
        self._despedir([borrada] if borrada is not None else [], "borrada")

    def eliminar_de(self, propietario: str) -> list[str]:
        """Elimina todas las sesiones de una persona (al salir, o en su baja).

        Devuelve sus identificadores, en el orden en que se crearon.
        """
        with self._cerrojo:
            suyas = [
                identificador
                for identificador, sesion in self._sesiones.items()
                if sesion.propietario == propietario
            ]
            borradas = [self._eliminar_sin_cerrojo(identificador) for identificador in suyas]
        self._despedir([sesion for sesion in borradas if sesion is not None], "borrada")
        return suyas

    def barrer(self) -> int:
        """Elimina las sesiones caducadas. Devuelve cuántas se eliminaron."""
        with self._cerrojo:
            caducadas = self._barrer_sin_cerrojo()
        if caducadas:
            registro.info("barrido: %d sesiones caducadas eliminadas", len(caducadas))
        self._despedir(caducadas, "caducada")
        return len(caducadas)

    def eliminar_todas(self) -> None:
        # Al apagar: las carpetas se van con la raíz entera, sin avisar a nadie.
        with self._cerrojo:
            for identificador in list(self._sesiones):
                self._eliminar_sin_cerrojo(identificador)
        shutil.rmtree(self.raiz, ignore_errors=True)

    def todas(self) -> list[Sesion]:
        """Las sesiones abiertas ahora (una copia de la lista: no bloquea a nadie)."""
        with self._cerrojo:
            return list(self._sesiones.values())

    @property
    def activas(self) -> int:
        with self._cerrojo:
            return len(self._sesiones)

    # --- interno ----------------------------------------------------------

    def _ha_caducado(self, sesion: Sesion) -> bool:
        return time.time() - sesion.ultimo_acceso > self.minutos_expiracion * 60

    def _barrer_sin_cerrojo(self) -> list[Sesion]:
        """Elimina las caducadas y las devuelve. Quien llame debe tener ya el cerrojo."""
        caducadas = [
            identificador
            for identificador, sesion in self._sesiones.items()
            if self._ha_caducado(sesion)
        ]
        retiradas = [self._eliminar_sin_cerrojo(identificador) for identificador in caducadas]
        return [sesion for sesion in retiradas if sesion is not None]

    def _despedir(self, sesiones: Iterable[Sesion], motivo: MotivoRetirada) -> None:
        """Borra la carpeta de cada sesión retirada y avisa a ``al_retirar``. Sin el
        cerrojo tomado: una sesión puede tener 51 archivos de hasta 100 MB con su Parquet,
        y borrarlos en la tarjeta de la Raspberry tarda; con el cerrojo, mientras tanto
        esperaban todas las peticiones de todas las sesiones. La sesión ya salió de la
        lista y está marcada como eliminada: nadie la encuentra ni lanza nada en ella."""
        sesiones = list(sesiones)
        for sesion in sesiones:
            shutil.rmtree(sesion.directorio, ignore_errors=True)
        observador = self.al_retirar
        if observador is None:
            return
        for sesion in sesiones:
            try:
                observador(sesion, motivo)
            except Exception as error:
                # Sólo la clase: el texto del error podría llevar datos.
                registro.warning(
                    "no se pudo avisar de una sesión %s (%s)", motivo, type(error).__name__
                )

    def _eliminar_sin_cerrojo(self, identificador: str) -> Sesion | None:
        """Retira la sesión (si estaba) y la devuelve. Quien llame debe tener el cerrojo."""
        sesion = self._sesiones.pop(identificador, None)
        if sesion is None:
            return None
        # Una tarea en marcha o en cola de una sesión que desaparece no tiene a
        # quién entregar su resultado: se pide pararla (como «Cancelar») para que
        # no siga ocupando el único hilo ni escribiendo en una carpeta ya borrada.
        # Vale para salir, desactivar, borrar la sesión y el barrido. Bajo
        # cerrojo_tareas junto con la marca: una tarea que se lance a la vez, o
        # entra en esta lista y se cancela, o ve la marca y no se lanza.
        with sesion.cerrojo_tareas:
            sesion.eliminada = True
            tareas = list(sesion.tareas.values())
        for tarea in tareas:
            tarea.cancelada = True
        # Su carpeta la borra _despedir, ya sin el cerrojo.
        registro.info("sesión eliminada")
        return sesion


gestor = GestorSesiones()

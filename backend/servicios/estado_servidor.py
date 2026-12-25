"""Cómo está el servidor, para quien lo administra: el equipo, las copias de la base y
cuándo hay que hacer algo.

Sólo lee. Lo que un equipo no dice (en Windows no hay ``/proc`` ni temperatura) queda en
``None`` y no da aviso: una alarma que siempre está encendida no se mira.
"""

from __future__ import annotations

import contextlib
import re
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from config import ajustes
from servicios.tareas import TrabajoVisible

# La raíz de ``/proc`` y ``/sys``: las pruebas ponen otra.
RAIZ = Path("/")
# Lo escribe ``empaquetar.ps1`` dentro del .zip: la fecha y el código del último cambio.
ARCHIVO_VERSION = Path(__file__).resolve().parent.parent / "version-instalada.txt"
_PATRON_VERSION = re.compile(r"\d{4}-\d{2}-\d{2} [0-9a-f]{7,40}( con cambios)?")

CodigoAviso = Literal[
    "DISCO_CASI_LLENO",
    "POCA_MEMORIA",
    "MUY_CALIENTE",
    "COPIA_ATRASADA",
    "COLA_DETENIDA",
    "REGISTRO_INCOMPLETO",
]


@dataclass(frozen=True)
class Espacio:
    """Bytes libres y en total, de un disco o de la memoria."""

    libre: int
    total: int

    @property
    def parte_libre(self) -> float:
        return self.libre / self.total if self.total else 1.0


@dataclass(frozen=True)
class Equipo:
    disco: Espacio | None
    memoria: Espacio | None
    temperatura: float | None
    segundos_encendido: float | None
    version: str | None


@dataclass(frozen=True)
class Copias:
    """Las copias diarias de la base de usuarios."""

    ultima: float | None
    cuantas: int
    ocupan: int


@dataclass(frozen=True)
class Aviso:
    codigo: CodigoAviso
    titulo: str
    que_hacer: str


def _leer(ruta: str | Path) -> str | None:
    try:
        return (RAIZ / ruta).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None


def _entero(ruta: str | Path) -> int | None:
    try:
        return int(_leer(ruta) or "")
    except ValueError:
        return None


def _cifra(texto: str | None, nombre: str) -> int | None:
    """La de una línea «nombre cifra» o «nombre: cifra kB»."""
    encontrada = re.search(rf"^{nombre}:?\s+(\d+)", texto or "", re.MULTILINE)
    return int(encontrada[1]) if encontrada else None


def _disco() -> Espacio | None:
    """El del más apurado, si los datos y los temporales están en discos distintos."""
    espacios = []
    for carpeta in (ajustes.directorio_datos, ajustes.directorio_temporal):
        # Pueden no existir todavía: vale el disco de la carpeta en que se crearán.
        existente = next((c for c in (carpeta, *carpeta.parents) if c.exists()), None)
        if existente is None:
            continue
        try:
            uso = shutil.disk_usage(existente)
        except OSError:
            continue
        # Ni «total» ni «usado» cuentan lo reservado para root, que aquí no se puede usar.
        espacios.append(Espacio(libre=uso.free, total=uso.used + uso.free))
    return min(espacios, key=lambda espacio: espacio.parte_libre, default=None)


def _memoria_del_servicio() -> Espacio | None:
    """La del tope propio del servicio (``MemoryMax``): al llegar a él, el sistema lo
    cierra aunque al equipo le sobre."""
    grupo = re.search(r"^0::/(.*)$", _leer("proc/self/cgroup") or "", re.MULTILINE)
    if grupo is None:
        return None
    carpeta = Path("sys/fs/cgroup") / grupo[1]
    tope, ocupada = _entero(carpeta / "memory.max"), _entero(carpeta / "memory.current")
    if not tope or ocupada is None:
        return None
    # Lo que guarda de los archivos leídos lo suelta cuando hace falta.
    detalle = _leer(carpeta / "memory.stat")
    soltable = sum(_cifra(detalle, nombre) or 0 for nombre in ("inactive_file", "active_file"))
    return Espacio(libre=min(max(tope - ocupada + soltable, 0), tope), total=tope)


def _memoria() -> Espacio | None:
    texto = _leer("proc/meminfo")
    total, libre = _cifra(texto, "MemTotal"), _cifra(texto, "MemAvailable")
    if not total or libre is None:
        return None
    equipo = Espacio(libre=libre * 1024, total=total * 1024)
    servicio = _memoria_del_servicio()
    if servicio is None or equipo.parte_libre <= servicio.parte_libre:
        return equipo
    return servicio


def _temperatura() -> float | None:
    miligrados = _entero("sys/class/thermal/thermal_zone0/temp")
    return None if miligrados is None else round(miligrados / 1000, 1)


def _segundos_encendido() -> float | None:
    try:
        return float((_leer("proc/uptime") or "").split()[0])
    except (IndexError, ValueError):
        return None


def _version() -> str | None:
    try:
        texto = ARCHIVO_VERSION.read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return None
    return texto if _PATRON_VERSION.fullmatch(texto) else None


def leer_equipo() -> Equipo:
    return Equipo(
        disco=_disco(),
        memoria=_memoria(),
        temperatura=_temperatura(),
        segundos_encendido=_segundos_encendido(),
        version=_version(),
    )


def leer_copias(ahora: float) -> Copias:
    """Las diarias, por la fecha del archivo. Las de antes de actualizar no cuentan: no
    dicen si la copia de cada día se sigue haciendo."""
    datos = []
    try:
        archivos = list(ajustes.directorio_respaldos.glob("usuarios-*.sqlite3"))
    except OSError:
        archivos = []
    for archivo in archivos:
        # La que se poda mientras se mira no descarta las demás.
        with contextlib.suppress(OSError):
            datos.append(archivo.stat())
    return Copias(
        # Las del futuro se hicieron con el reloj adelantado y taparían un atraso.
        ultima=max(
            (dato.st_mtime for dato in datos if dato.st_mtime <= ahora + 3600), default=None
        ),
        cuantas=len(datos),
        ocupan=sum(dato.st_size for dato in datos),
    )


def revisar(
    equipo: Equipo,
    copias: Copias,
    trabajos: Sequence[TrabajoVisible],
    apuntes_perdidos: int,
    ahora: float,
) -> list[Aviso]:
    """Lo que va mal y qué hacer, de lo más urgente a lo menos."""
    avisos = []
    if equipo.disco and equipo.disco.parte_libre < ajustes.aviso_parte_libre:
        avisos.append(
            Aviso(
                "DISCO_CASI_LLENO",
                "El disco está casi lleno",
                "Sin espacio no se pueden subir archivos ni hacer copias. Pida a quien instaló "
                "el servidor que libere espacio.",
            )
        )
    if equipo.memoria and equipo.memoria.parte_libre < ajustes.aviso_parte_libre:
        avisos.append(
            Aviso(
                "POCA_MEMORIA",
                "Queda poca memoria",
                "Espere a que terminen los trabajos en marcha antes de lanzar otro grande. Si "
                "sigue así sin trabajos, conviene reiniciar el servidor.",
            )
        )
    if equipo.temperatura is not None and equipo.temperatura >= ajustes.aviso_temperatura:
        avisos.append(
            Aviso(
                "MUY_CALIENTE",
                "El procesador está muy caliente",
                "Funcionará más despacio para protegerse. Revise que el equipo tenga "
                "ventilación y que el ventilador gire.",
            )
        )
    if copias.ultima is None or ahora - copias.ultima > ajustes.aviso_horas_sin_copia * 3600:
        avisos.append(
            Aviso(
                "COPIA_ATRASADA",
                "No hay ninguna copia diaria de la base de usuarios"
                if copias.cuantas == 0
                else "La copia diaria de la base de usuarios está atrasada",
                "Si el equipo se dañara, se perderían las cuentas y el registro de actividad. "
                "Pida a quien instaló el servidor que revise la copia diaria.",
            )
        )
    espera = ajustes.aviso_minutos_en_cola * 60
    if any(trabajo.en_cola and ahora - trabajo.desde > espera for trabajo in trabajos):
        avisos.append(
            Aviso(
                "COLA_DETENIDA",
                f"Hay trabajos que llevan más de {ajustes.aviso_minutos_en_cola} minutos esperando",
                "Vea abajo cuál está en marcha: si es muy grande, puede pedir a esa persona "
                "que lo cancele. Si no avanza, conviene reiniciar el servidor.",
            )
        )
    if apuntes_perdidos:
        avisos.append(
            Aviso(
                "REGISTRO_INCOMPLETO",
                "Al registro de actividad le faltan apuntes",
                "Algunos no se pudieron guardar desde que arrancó la aplicación. Revise el "
                "espacio en disco. Este aviso se quita al reiniciar el servidor.",
            )
        )
    return avisos

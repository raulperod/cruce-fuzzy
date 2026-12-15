"""El registro de actividad en CSV, para abrirlo con Excel.

Aparte de ``servicios/actividad.py`` porque necesita polars y el escape de fórmulas
de ``generacion_salida``; el motor del registro no los necesita para apuntar.

Los nombres de archivo y de persona los escribió alguien: un nombre que empiece por
«=» o «@» se calcularía al abrir el archivo. Pasan por
``generacion_salida.escapar_formulas``, como cualquier resultado de la aplicación, y
**después** los caracteres de control se cambian por espacios para que cada apunte sea
una sola línea también a la vista. En ese orden: un tabulador o un retorno delante de
«=» también lo calcula Excel, y el escape sólo lo reconoce mientras sigue ahí (cambiado
antes por un espacio, un tabulador y «=1+1» saldrían « =1+1», sin la comilla). Son de
control los de C0 y C1 (NEL, U+0085, incluido) y los separadores de línea y de párrafo de Unicode:
todo lo que un lector parte en dos líneas (``str.splitlines``).

La fecha va en la hora local del servidor **con su desplazamiento** («2026-11-04
12:00:00 UTC-06:00»): sin él, quien abre el archivo en otro sitio, o con el servidor
en UTC, leería otra hora. Va en cada valor y no en la cabecera porque con horario de
verano el desplazamiento cambia de una fila a otra.
"""

from __future__ import annotations

import io
import json
from collections.abc import Mapping, Sequence
from datetime import datetime

import polars as pl

from servicios.actividad import FilaActividad, desplazamiento_utc
from servicios.generacion_salida import escapar_formulas

CABECERAS = (
    "Número",
    "Fecha y hora",
    "Usuario",
    "Nombre",
    "Equipo (IP)",
    "Tipo",
    "Trabajo",
    "Archivos",
    "Resultado",
    "Sesión",
    "Detalle",
)

# Las claves del detalle que llevan nombres de archivo (spec §4), en este orden.
_CLAVES_ARCHIVO = ("archivo", "base", "archivos", "devueltos")
_CONTROL = r"[\x00-\x1f\x7f-\x9f\x{2028}\x{2029}]"


def _archivos(detalle: Mapping[str, object]) -> str:
    nombres: list[str] = []
    for clave in _CLAVES_ARCHIVO:
        valor = detalle.get(clave)
        if isinstance(valor, str):
            nombres.append(valor)
        elif isinstance(valor, list):
            nombres += [v for v in valor if isinstance(v, str)]
    return "; ".join(nombres)


def _fecha_local(momento: datetime) -> str:
    try:
        local = momento.astimezone()
        return f"{local:%Y-%m-%d %H:%M:%S} UTC{desplazamiento_utc(local)}"
    except (OverflowError, ValueError, OSError):  # una fecha ilegible en la base
        return ""


def csv_actividad(filas: Sequence[FilaActividad], nombres: Mapping[str, str]) -> bytes:
    """Los apuntes como CSV en UTF-8 con BOM, una línea por apunte.

    ``nombres`` es el nombre actual de cada cuenta (``AlmacenUsuarios.nombres``). La
    fecha va en la hora local del servidor, con su desplazamiento respecto de UTC.
    """
    columnas: dict[str, list[object]] = {cabecera: [] for cabecera in CABECERAS}
    for fila in filas:
        valores = (
            fila.id,
            _fecha_local(fila.fecha),
            fila.usuario,
            nombres.get(fila.usuario, ""),
            fila.ip,
            fila.tipo,
            fila.trabajo,
            _archivos(fila.detalle),
            fila.resultado,
            fila.sesion,
            json.dumps(fila.detalle, ensure_ascii=False, sort_keys=True),
        )
        for cabecera, valor in zip(CABECERAS, valores, strict=True):
            columnas[cabecera].append(valor)
    esquema = dict.fromkeys(CABECERAS, pl.String) | {"Número": pl.Int64}
    marco = pl.DataFrame(columnas, schema=esquema)
    # Primero el escape (ve el tabulador o el retorno del principio) y luego los espacios.
    marco = escapar_formulas(marco).with_columns(pl.col(pl.String).str.replace_all(_CONTROL, " "))
    salida = io.BytesIO()
    marco.write_csv(salida, include_bom=True)
    return salida.getvalue()

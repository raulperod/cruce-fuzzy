"""Las trazas del registro del servidor, sin el texto del error.

El texto de un error de una biblioteca puede citar celdas y columnas («conversion
failed in column 'CURP' … ["…"]»), y el registro del servidor lleva metadatos, nunca
datos. Se conserva lo que sirve para encontrar la falla: la clase del error y las líneas
del código por las que pasó.

Se hace al crear cada apunte y no en un formato o un filtro de los nuestros: Starlette
relanza el error después de responder y uvicorn lo escribe otra vez, con sus propios
manejadores, y asyncio lo hace con los suyos.
"""

from __future__ import annotations

import logging
import traceback
from typing import Any


def _linea_del_error(error: BaseException) -> str:
    clase = type(error)
    nombre = (
        clase.__qualname__
        if clase.__module__ == "builtins"
        else f"{clase.__module__}.{clase.__qualname__}"
    )
    # El número del sistema (28, disco lleno) no es un dato, y dice qué hacer.
    if isinstance(error, OSError) and isinstance(error.errno, int):
        nombre += f" [errno {error.errno}]"
    return f"{nombre}: <texto omitido: podría llevar datos>\n"


def traza_sin_datos(error: BaseException, _vistos: set[int] | None = None) -> str:
    """La traza de Python con la clase de cada error en lugar de su texto."""
    vistos = set() if _vistos is None else _vistos
    vistos.add(id(error))
    partes: list[str] = []

    anterior, enlace = error.__cause__, "Lo causó el error de arriba:"
    if anterior is None and not error.__suppress_context__:
        anterior, enlace = error.__context__, "Mientras se trataba el error de arriba:"
    if anterior is not None and id(anterior) not in vistos:
        partes += [traza_sin_datos(anterior, vistos), f"\n{enlace}\n\n"]

    if error.__traceback__ is not None:
        partes.append("Traceback (most recent call last):\n")
        partes += traceback.format_tb(error.__traceback__)
    partes.append(_linea_del_error(error))

    if isinstance(error, BaseExceptionGroup):
        for numero, parte in enumerate(error.exceptions, start=1):
            if id(parte) not in vistos:
                partes += [f"\nError {numero} del grupo:\n", traza_sin_datos(parte, vistos)]
    return "".join(partes)


def instalar_trazas_sin_datos() -> None:
    """Desde aquí, ningún registro del proceso escribe el texto de un error en su traza."""
    crear = logging.getLogRecordFactory()
    if getattr(crear, "sin_datos", False):
        return

    def crear_sin_datos(*args: Any, **kwargs: Any) -> logging.LogRecord:
        apunte = crear(*args, **kwargs)
        error = apunte.exc_info[1] if apunte.exc_info else None
        if error is not None:
            # Con ``exc_text`` puesto, los formatos de ``logging`` no rehacen la traza.
            apunte.exc_text = traza_sin_datos(error).rstrip("\n")
            apunte.exc_info = None
            if apunte.name == "asyncio":
                # Las líneas siguientes describen la tarea, con el ``repr`` del error.
                apunte.msg = apunte.getMessage().partition("\n")[0]
                apunte.args = ()
        return apunte

    crear_sin_datos.sin_datos = True  # type: ignore[attr-defined]
    logging.setLogRecordFactory(crear_sin_datos)

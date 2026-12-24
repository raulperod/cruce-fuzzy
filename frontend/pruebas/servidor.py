"""El servidor de las pruebas de la interfaz: el de verdad, con carpetas que se tiran.

    python servidor.py PUERTO CARPETA [--con-usuarios]

``CARPETA`` se vacía al empezar. Todo lo que guarda la aplicación va dentro: nunca se toca
``backend/datos`` ni la carpeta temporal del sistema. Se trabaja desde ella, y no desde
``backend``, para que no se lea su ``.env``: una prueba no depende de cómo esté instalada
la aplicación en este equipo.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2] / "backend"


def main() -> None:
    puerto, carpeta = int(sys.argv[1]), Path(sys.argv[2]).resolve()
    con_usuarios = "--con-usuarios" in sys.argv[3:]
    # Se borra entera: sólo la que crea playwright.config.ts.
    if carpeta.parent.name != ".pruebas":
        raise SystemExit(f"No es una carpeta de pruebas: {carpeta}")
    shutil.rmtree(carpeta, ignore_errors=True)
    datos, temporal = carpeta / "datos", carpeta / "temporal"
    datos.mkdir(parents=True)
    temporal.mkdir()
    for nombre in [nombre for nombre in os.environ if nombre.upper().startswith("CRUCE_")]:
        del os.environ[nombre]
    os.environ.update(
        CRUCE_DIRECTORIO_DATOS=str(datos),
        CRUCE_DIRECTORIO_TEMPORAL=str(temporal),
        CRUCE_AUTENTICACION_ACTIVADA=str(con_usuarios).lower(),
        CRUCE_COOKIE_SEGURA="false",  # las pruebas van por http://
        CRUCE_MAX_SESIONES_SIMULTANEAS="200",  # cada prueba abre la suya y no la cierra
    )
    os.chdir(carpeta)
    sys.path.insert(0, str(BACKEND))

    import uvicorn

    if con_usuarios:
        from config import ajustes
        from herramientas.usuarios import _almacenes
        from servicios.acceso import NOMBRE_BASE

        contrasena = os.environ["PRUEBAS_CONTRASENA"]
        with _almacenes(ajustes.directorio_datos / NOMBRE_BASE) as (almacen, _):
            almacen.crear("jefa", "Jefa de Prueba", "administrador", contrasena, False)
            almacen.crear("capturista", "Capturista de Prueba", "usuario", contrasena, False)
    uvicorn.run("main:app", host="127.0.0.1", port=puerto, log_level="warning")


if __name__ == "__main__":
    main()

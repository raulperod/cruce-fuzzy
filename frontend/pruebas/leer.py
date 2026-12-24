"""Imprime en JSON lo que trae un archivo descargado, para las pruebas de la interfaz.

    python leer.py ARCHIVO NOMBRE

Un .xlsx o un .csv: ``{"hojas": {hoja: [[valor, …], …]}, "validaciones": {hoja: reglas de
captura}}``. Un .zip: ``{archivo: lo de cada uno}``.
"""

from __future__ import annotations

import csv
import io
import json
import sys
import zipfile
from pathlib import Path

import openpyxl


def leer(nombre: str, contenido: bytes) -> dict[str, object]:
    if nombre.lower().endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(contenido)) as archivo:
            return {n: leer(n, archivo.read(n)) for n in archivo.namelist() if n[-1] != "/"}
    if nombre.lower().endswith(".csv"):
        texto = contenido.decode("utf-8-sig")
        filas = [list(fila) for fila in csv.reader(io.StringIO(texto))]
        return {"hojas": {"csv": filas}, "validaciones": {}}
    libro = openpyxl.load_workbook(io.BytesIO(contenido))
    hojas = {h.title: [list(fila) for fila in h.iter_rows(values_only=True)] for h in libro}
    reglas = {
        h.title: [[str(v.sqref), v.type, v.formula1] for v in h.data_validations.dataValidation]
        for h in libro
    }
    return {"hojas": hojas, "validaciones": reglas}


if __name__ == "__main__":
    ruta = Path(sys.argv[1])
    print(json.dumps(leer(sys.argv[2], ruta.read_bytes()), default=str))

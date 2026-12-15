"""Genera, por la API de verdad, los libros con reglas de captura para probarlos en Excel.

No es una prueba de pytest: necesita Excel instalado para que sirva de algo, y lo que
comprueba lo hace `comprobar_reglas.ps1`. Este programa sólo prepara el material:

    .venv\\Scripts\\python.exe -m tests.excel_real.casos_reglas CARPETA

En CARPETA deja, por cada libro, el `.xlsx` que entrega la aplicación y un `.json`
con los casos (la interfaz de `comprobar_reglas.ps1`). Las sesiones y la base de
usuarios van a subcarpetas de CARPETA, como en las fixtures de `tests/conftest.py`:
nunca a la carpeta temporal real de la aplicación ni a `backend/datos`.

Las letras de las columnas de cada libro están anotadas junto a sus cabeceras: los
casos nombran celdas, no columnas.
"""

from __future__ import annotations

import io
import json
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

from openpyxl import Workbook

CONTRASENA = "Peña✓2026"
BLOQUEADA = "#D9D9D9"
ERROR = "#FF9999"
SIN_COLOR = "#FFFFFF"
# Los números de XlPattern con que Excel dice la trama de una celda
# (DisplayFormat.Interior.Pattern), según la documentación de Excel.
SIN_TRAMA = -4142  # xlPatternNone
SOLIDA = 1  # xlPatternSolid
GRIS_25 = -4124  # xlPatternGray25
GRIS_12 = 17  # xlPatternGray16: la de 12,5 % (gray125)
DIAGONAL_SUBE_FINA = 14  # xlPatternLightUp


# --- Reglas ------------------------------------------------------------------


def lista(columna: str, valores: list[str], **presentacion: str) -> dict[str, Any]:
    regla: dict[str, Any] = {
        "clase": "valores",
        "columna": columna,
        "tipo": "lista",
        "valores": valores,
    }
    if presentacion:
        regla["presentacion"] = presentacion
    return regla


def valores(
    columna: str, tipo: str, operador: str, v1: str, v2: str | None = None
) -> dict[str, Any]:
    regla: dict[str, Any] = {
        "clase": "valores",
        "columna": columna,
        "tipo": tipo,
        "operador": operador,
        "valor_1": v1,
    }
    if v2 is not None:
        regla["valor_2"] = v2
    return regla


def depende(
    columna: str,
    efecto: str,
    condiciones: list[tuple[str, str]],
    combinar: str = "todas",
    **presentacion: str,
) -> dict[str, Any]:
    regla: dict[str, Any] = {
        "clase": "dependencia",
        "columna": columna,
        "efecto": efecto,
        "combinar": combinar,
        "condiciones": [{"columna": c, "operador": "igual_a", "valor": v} for c, v in condiciones],
    }
    if presentacion:
        regla["presentacion"] = presentacion
    return regla


def caso(
    celda: str,
    escribir: str | None = None,
    valida: bool | None = None,
    color: str | None = None,
    nota: str = "",
    hoja: str = "Datos",
    contrasena: str | None = None,
    trama: int | None = None,
    color_trama: str | None = None,
) -> dict[str, Any]:
    return {
        "hoja": hoja,
        "celda": celda,
        "escribir": escribir,
        "espera_valida": valida,
        "espera_color": color,
        "espera_trama": trama,
        "espera_color_trama": color_trama,
        "contrasena": contrasena,
        "nota": nota,
    }


# --- Libros de origen -----------------------------------------------------------


def crear_libro(ruta: Path, filas: list[list[Any]], hoja: str = "Datos") -> Path:
    """Con openpyxl y no xlsxwriter: así un 5 se guarda como número y "5" como texto."""
    libro = Workbook()
    activa = libro.active
    assert activa is not None
    activa.title = hoja
    for fila in filas:
        activa.append(fila)
    libro.save(ruta)
    return ruta


# Libro «varias»: A TIENE, B VIVE, C DEP_Y, D DEP_O, E OBLIG, F EDAD, G FECHA, H HORA,
# I NUM, J DEP_NUM, K OPC, L NO_SI, M DEP_A, N ENT_DEP, O NOTA.
CABECERA_VARIAS = [
    "TIENE", "VIVE", "DEP_Y", "DEP_O", "OBLIG", "EDAD", "FECHA", "HORA",
    "NUM", "DEP_NUM", "OPC", "NO_SI", "DEP_A", "ENT_DEP", "NOTA",
]  # fmt: skip


def _fila(tiene: Any, vive: Any, num: Any = None, **resto: Any) -> list[Any]:
    fila: list[Any] = [None] * len(CABECERA_VARIAS)
    fila[0], fila[1], fila[8] = tiene, vive, num
    for nombre, valor in resto.items():
        fila[CABECERA_VARIAS.index(nombre)] = valor
    return fila


FILAS_VARIAS = [
    CABECERA_VARIAS,
    _fila("SI", "NO", 5, NOTA="fila 2"),  # 2
    _fila("SI", "SI", 6, NOTA="fila 3"),  # 3
    _fila("NO", "NO", "5", NOTA="fila 4"),  # 4: el 5 guardado como texto
    _fila(None, None, None, NOTA="fila 5"),  # 5: condiciones vacías
    _fila("si", "no", 5.0, NOTA="fila 6"),  # 6: minúsculas
    _fila("NO", "NO", None, DEP_Y="X1", DEP_O="algo", NOTA="fila 7"),  # 7: bloqueadas llenas
    _fila("SI", "NO", None, NOTA="fila 8"),  # 8
    _fila(None, None, None, NOTA="fila 9"),  # 9
]

REGLAS_VARIAS = [
    lista("TIENE", ["SI", "NO"]),
    lista("VIVE", ["SI", "NO"]),
    lista(
        "DEP_Y",
        ["X1", "X2"],
        titulo_error="Fila no habilitada",
        mensaje_error="Sólo si TIENE es SI y VIVE es NO, y con X1 o X2.",
        titulo_ayuda="Ayuda DEP_Y",
        mensaje_ayuda="Elija X1 o X2.",
    ),
    depende("DEP_Y", "solo_si", [("TIENE", "SI"), ("VIVE", "NO")], "todas"),
    depende("DEP_O", "solo_si", [("TIENE", "SI"), ("VIVE", "SI")], "alguna"),
    depende("OBLIG", "obligatoria_si", [("TIENE", "SI")]),
    valores("EDAD", "entero", "entre", "0", "120"),
    valores("FECHA", "fecha", "mayor_que", "2026-01-01"),
    valores("HORA", "hora", "igual_a", "10:10"),
    depende("DEP_NUM", "solo_si", [("NUM", "5")]),
    lista("OPC", ["SI, señor", '"A"', "<18"]),
    lista("NO_SI", ["P", "Q"]),
    depende("NO_SI", "no_si", [("TIENE", "SI")]),
    lista("DEP_A", ["P", "Q"]),
    depende("DEP_A", "solo_si", [("TIENE", "SI")]),
    valores("ENT_DEP", "entero", "entre", "1", "10"),
    depende("ENT_DEP", "solo_si", [("TIENE", "SI")]),
]

CASOS_VARIAS = [
    # Lista SI/NO.
    caso("A8", "SI", True, nota="lista SI/NO: SI"),
    caso("A9", "QUIZA", False, nota="lista SI/NO: fuera de la lista"),
    # Lista con dependencia Y (TIENE=SI y VIVE=NO).
    caso("C2", "X1", True, SIN_COLOR, "dep Y cumplida, de la lista"),
    caso("C8", "ZZ", False, ERROR, "dep Y cumplida, fuera de la lista (pegado: color de error)"),
    caso("C3", "X1", False, ERROR, "dep Y: VIVE=SI, bloqueada (pegado en bloqueada)"),
    caso("C4", "X1", False, ERROR, "dep Y: TIENE=NO, bloqueada"),
    caso("C5", "X1", False, nota="dep Y con TIENE y VIVE VACÍAS: debe rechazar"),
    caso("C9", None, None, BLOQUEADA, "dep Y vacía y bloqueada: color de bloqueo"),
    caso("C6", "X1", True, nota="dep Y con si/no en minúsculas"),
    caso("C7", None, None, ERROR, "bloqueada que ya venía llena: color de error"),
    # Dependencia O (TIENE=SI o VIVE=SI), sin regla de valores.
    caso("D2", "algo", True, nota="dep O: TIENE=SI"),
    caso("D3", "algo", True, nota="dep O: las dos"),
    caso("D4", "algo", False, ERROR, "dep O: ninguna"),
    caso("D5", "algo", False, nota="dep O con las condiciones vacías"),
    caso("D7", None, None, ERROR, "dep O bloqueada que ya venía llena"),
    caso("D9", None, None, BLOQUEADA, "dep O vacía y bloqueada"),
    # Obligatoria si TIENE=SI.
    caso("E2", None, None, ERROR, "obligatoria vacía con TIENE=SI: error"),
    caso("E4", None, None, SIN_COLOR, "obligatoria vacía con TIENE=NO: sin color"),
    caso("E8", "x", None, SIN_COLOR, "obligatoria llena: sin color"),
    # Entero entre 0 y 120.
    caso("F2", "50", True, SIN_COLOR, "entero 50"),
    caso("F8", "0", True, nota="entero 0 (límite)"),
    caso("F3", "121", False, ERROR, "entero 121"),
    caso("F4", "abc", False, ERROR, "texto en entero: color de error"),
    caso("F5", "3.5", False, nota="decimal en entero"),
    caso("F7", None, None, SIN_COLOR, "entero vacío: sin color"),
    # Fecha mayor que 2026-01-01.
    caso("G2", "2026-02-01", True, SIN_COLOR, "fecha posterior"),
    caso("G3", "2025-12-31", False, ERROR, "fecha anterior"),
    caso("G5", "2026-01-01", False, nota="fecha igual (mayor_que es estricto)"),
    caso("G4", "hola", False, ERROR, "texto en fecha"),
    # Hora igual a 10:10.
    caso("H2", "10:10", True, SIN_COLOR, "hora 10:10 escrita"),
    caso("H6", "10:10:00", True, nota="hora 10:10:00"),
    caso("H4", "=TIME(10,10,0)", True, SIN_COLOR, "hora 10:10 calculada con TIME"),
    caso("H5", "0.423611111111111", True, nota="hora como fracción de 15 cifras"),
    caso("H3", "10:11", False, ERROR, "hora 10:11"),
    # Condición sobre un número (NUM = "5").
    caso("J2", "x", True, nota="NUM es el número 5"),
    caso("J6", "x", True, nota="NUM es el número 5.0"),
    caso("J4", "x", True, nota="NUM es el texto '5'"),
    caso("J3", "x", False, nota="NUM es 6"),
    caso("J5", "x", False, nota="NUM vacía"),
    # Lista con comas y comillas.
    caso("K2", "SI, señor", True, SIN_COLOR, "opción con coma"),
    caso("K3", '"A"', True, SIN_COLOR, "opción con comillas"),
    caso("K4", "<18", True, SIN_COLOR, "opción '<18': válida y SIN color de error"),
    caso("K5", "SI", False, ERROR, "parte de una opción"),
    caso("K6", "18", False, ERROR, "'18' no es '<18'"),
    caso("K7", "zzz", False, ERROR, "fuera de la lista: color de error"),
    caso("K8", "si, señor", True, nota="minúsculas de una opción (informativo)"),
    # no_si TIENE=SI.
    caso("L2", "P", False, ERROR, "no_si con TIENE=SI: bloqueada"),
    caso("L5", "P", True, SIN_COLOR, "no_si con TIENE VACÍA: debe aceptar la lista"),
    caso("L9", "Z", False, ERROR, "no_si con TIENE vacía: fuera de la lista"),
    caso("L4", "P", True, nota="no_si con TIENE=NO"),
    caso("L3", None, None, BLOQUEADA, "no_si vacía y bloqueada"),
    # Lista con solo_si TIENE=SI: con TIENE vacía debe rechazar.
    caso("M5", "P", False, nota="solo_si con TIENE VACÍA: rechaza un valor de la lista"),
    caso("M9", "Z", False, nota="solo_si con TIENE VACÍA: rechaza otro valor"),
    caso("M2", "P", True, nota="solo_si con TIENE=SI"),
    caso("M8", "Z", False, nota="solo_si con TIENE=SI, fuera de la lista"),
    caso("M4", "P", False, nota="solo_si con TIENE=NO"),
    # Entero 1-10 con solo_si TIENE=SI (validación personalizada).
    caso("N2", "5", True, nota="entero con dependencia, habilitada"),
    caso("N3", "11", False, nota="entero con dependencia, fuera del rango"),
    caso("N4", "5", False, nota="entero con dependencia, TIENE=NO"),
    caso("N5", "5", False, nota="entero con dependencia, TIENE vacía"),
    caso("N8", "abc", False, ERROR, "texto en entero con dependencia"),
]

# Libro «protegido»: A NOMBRE (captura), B ESTADO, C MOTIVO, D FIJO (sin reglas).
FILAS_PROTEGIDO: list[list[Any]] = [
    ["NOMBRE", "ESTADO", "MOTIVO", "FIJO"],
    ["Ana", "SI", None, "f1"],
    ["Luis", "NO", None, "f2"],
    ["Eva", None, None, "f3"],
]
REGLAS_PROTEGIDO = [
    lista("ESTADO", ["SI", "NO"]),
    depende("MOTIVO", "solo_si", [("ESTADO", "NO")]),
]
CASOS_PROTEGIDO = [
    caso("B4", "SI", True, nota="lista en hoja protegida"),
    caso("B4", "TAL", False, nota="fuera de la lista en hoja protegida"),
    caso("C2", "x", False, ERROR, "MOTIVO con ESTADO=SI, hoja protegida"),
    caso("C3", "x", True, SIN_COLOR, "MOTIVO con ESTADO=NO, hoja protegida"),
    caso("A2", "Beatriz", None, nota="columna de captura sin reglas: se puede escribir"),
    caso("B2", None, True, nota="la contraseña buena desprotege", contrasena=CONTRASENA),
]

# Libro «tramas»: A TIENE, B MOTIVO (sólo si TIENE=SI), C OBLIG (obligatoria si TIENE=SI).
# Las dos con la marca de pendiente; MOTIVO, además, con trama en el error y en el bloqueo.
PENDIENTE = "#FFF2CC"
FILAS_TRAMAS: list[list[Any]] = [
    ["TIENE", "MOTIVO", "OBLIG"],
    ["SI", None, None],
    ["NO", None, None],
    ["SI", None, "y"],
]
_MARCA = {"trama_pendiente": "gris_12", "color_pendiente": PENDIENTE}
REGLAS_TRAMAS = [
    depende(
        "MOTIVO",
        "solo_si",
        [("TIENE", "SI")],
        trama_error="diagonal_sube_fina",
        color_trama_error="#00B050",
        trama_bloqueada="gris_25",
        **_MARCA,
    ),
    depende("OBLIG", "obligatoria_si", [("TIENE", "SI")], **_MARCA),
]
CASOS_TRAMAS = [
    caso(
        "B2",
        None,
        None,
        PENDIENTE,
        "vacía y habilitada: marca",
        trama=GRIS_12,
        color_trama="#A6A6A6",
    ),
    caso("B4", "x", None, SIN_COLOR, "habilitada con valor: sin marca", trama=SIN_TRAMA),
    caso(
        "B3",
        None,
        None,
        BLOQUEADA,
        "vacía y bloqueada: tapa la marca",
        trama=GRIS_25,
        color_trama="#7F7F7F",
    ),
    caso(
        "B3",
        "x",
        None,
        ERROR,
        "bloqueada con valor: error",
        trama=DIAGONAL_SUBE_FINA,
        color_trama="#00B050",
    ),
    caso("C2", None, None, ERROR, "obligatoria vacía: el error tapa la marca", trama=SOLIDA),
    caso("C3", None, None, SIN_COLOR, "no obligatoria y vacía: sin marca", trama=SIN_TRAMA),
    caso("C4", None, None, SIN_COLOR, "obligatoria con valor: sin marca", trama=SIN_TRAMA),
]

# Base de Separar: A ZONA, B NOMBRE, C ESTADO, D MOTIVO.
FILAS_SEPARAR: list[list[Any]] = [
    ["ZONA", "NOMBRE", "ESTADO", "MOTIVO"],
    ["NORTE", "Ana", "SI", None],
    ["SUR", "Eva", "NO", None],
    ["NORTE", "Luis", "NO", None],
    ["SUR", "Juan", None, None],
]
CASOS_SEPARAR = {
    "NORTE": [
        caso("C2", None, None, None, "Ana, SI"),
        caso("D2", "x", False, ERROR, "MOTIVO con ESTADO=SI"),
        caso("D3", "x", True, SIN_COLOR, "MOTIVO con ESTADO=NO"),
        caso("C2", "QUIZA", False, ERROR, "ESTADO fuera de la lista"),
        caso("B2", None, None, None, "contraseña buena", contrasena=CONTRASENA),
    ],
    "SUR": [
        caso("D2", "x", True, SIN_COLOR, "MOTIVO con ESTADO=NO (Eva)"),
        caso("D3", "x", False, ERROR, "MOTIVO con ESTADO vacío (Juan)"),
        caso("C3", "NO", True, nota="ESTADO de la lista"),
        caso("B2", None, None, None, "contraseña buena", contrasena=CONTRASENA),
    ],
}


# --- La API --------------------------------------------------------------------


def _esperar(cliente: Any, url: str) -> dict[str, Any]:
    for _ in range(2000):
        progreso = cliente.get(url).json()
        if progreso["estado"] in ("completado", "error"):
            return dict(progreso)
        time.sleep(0.05)
    raise RuntimeError(f"No terminó a tiempo: {url}")


def generar_con_reglas(cliente: Any, origen: Path, cuerpo: dict[str, Any]) -> bytes:
    sesion = cliente.post("/api/sesion").json()["identificador"]
    with origen.open("rb") as fichero:
        subida = cliente.post(
            f"/api/sesion/{sesion}/archivos/a",
            files={"archivo": (origen.name, fichero)},
            data={"trabajo": "reglas"},
        )
    if subida.status_code != 200:
        raise RuntimeError(subida.text)
    url = f"/api/sesion/{sesion}/reglas/generar"
    revisar = cliente.post(f"/api/sesion/{sesion}/reglas/revisar", json=cuerpo)
    print(f"  revisar {origen.name}: {revisar.status_code} {revisar.text[:600]}")
    lanzada = cliente.post(url, json=cuerpo)
    if lanzada.status_code != 202:
        raise RuntimeError(lanzada.text)
    id_generacion = lanzada.json()["id_tarea"]
    progreso = _esperar(cliente, f"{url}/{id_generacion}/progreso")
    if progreso["estado"] != "completado":
        raise RuntimeError(json.dumps(progreso, ensure_ascii=False))
    resultado = cliente.get(f"{url}/{id_generacion}/resultado").json()
    descarga = cliente.get(f"/api/sesion/{sesion}/descargas/{resultado['id_descarga']}")
    if descarga.status_code != 200:
        raise RuntimeError(descarga.text)
    return bytes(descarga.content)


def separar_con_reglas(cliente: Any, origen: Path, peticion: dict[str, Any]) -> bytes:
    sesion = cliente.post("/api/sesion").json()["identificador"]
    with origen.open("rb") as fichero:
        subida = cliente.post(
            f"/api/sesion/{sesion}/consolidacion/base",
            files={"archivo": (origen.name, fichero)},
            data={"trabajo": "separar"},
        )
    if subida.status_code != 200:
        raise RuntimeError(subida.text)
    url = f"/api/sesion/{sesion}/consolidacion/separar"
    lanzada = cliente.post(url, json=peticion)
    if lanzada.status_code != 202:
        raise RuntimeError(lanzada.text)
    id_tarea = lanzada.json()["id_tarea"]
    progreso = _esperar(cliente, f"{url}/{id_tarea}/progreso")
    if progreso["estado"] != "completado":
        raise RuntimeError(json.dumps(progreso, ensure_ascii=False))
    resultado = cliente.get(f"{url}/{id_tarea}/resultado").json()
    descarga = cliente.get(f"/api/sesion/{sesion}/descargas/{resultado['id_descarga']}")
    if descarga.status_code != 200:
        raise RuntimeError(descarga.text)
    return bytes(descarga.content)


def guardar(carpeta: Path, nombre: str, contenido: bytes, casos: list[dict[str, Any]]) -> None:
    (carpeta / f"{nombre}.xlsx").write_bytes(contenido)
    (carpeta / f"{nombre}.json").write_text(
        json.dumps(casos, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"  {nombre}.xlsx y {nombre}.json ({len(casos)} casos)")


def main(carpeta: Path) -> None:
    carpeta = carpeta.resolve()
    origenes = carpeta / "origen"
    origenes.mkdir(parents=True, exist_ok=True)

    # Antes de importar la aplicación nada; después, redirigir sus carpetas como hacen
    # las fixtures: el ciclo de vida vacía `gestor.raiz` al arrancar.
    from fastapi.testclient import TestClient

    from config import ajustes
    from main import app
    from servicios.sesiones import gestor

    ajustes.directorio_temporal = carpeta / "temporal_app"
    ajustes.directorio_datos = carpeta / "datos_app"
    ajustes.autenticacion_activada = False
    gestor.raiz = carpeta / "sesiones_app"

    with TestClient(app) as cliente:
        print("varias:")
        origen = crear_libro(origenes / "varias.xlsx", FILAS_VARIAS)
        contenido = generar_con_reglas(cliente, origen, {"reglas": REGLAS_VARIAS})
        guardar(carpeta, "varias", contenido, CASOS_VARIAS)

        print("protegido:")
        origen = crear_libro(origenes / "protegido.xlsx", FILAS_PROTEGIDO)
        cuerpo = {
            "reglas": REGLAS_PROTEGIDO,
            "columnas_captura": ["NOMBRE"],
            "proteger": True,
            "contrasena": CONTRASENA,
        }
        guardar(carpeta, "protegido", generar_con_reglas(cliente, origen, cuerpo), CASOS_PROTEGIDO)

        print("tramas:")
        origen = crear_libro(origenes / "tramas.xlsx", FILAS_TRAMAS)
        contenido = generar_con_reglas(cliente, origen, {"reglas": REGLAS_TRAMAS})
        guardar(carpeta, "tramas", contenido, CASOS_TRAMAS)

        print("separar:")
        origen = crear_libro(origenes / "separar.xlsx", FILAS_SEPARAR)
        peticion = {
            "columnas": ["ZONA"],
            "reglas": {
                "reglas": [
                    lista("ESTADO", ["SI", "NO"]),
                    depende("MOTIVO", "solo_si", [("ESTADO", "NO")]),
                ],
                "columnas_captura": ["NOMBRE"],
                "proteger": True,
                "contrasena": CONTRASENA,
            },
        }
        paquete = separar_con_reglas(cliente, origen, peticion)
        (carpeta / "separar.zip").write_bytes(paquete)
        with zipfile.ZipFile(io.BytesIO(paquete)) as zip_:
            nombres = zip_.namelist()
            print(f"  separar.zip: {nombres}")
            for zona, casos in CASOS_SEPARAR.items():
                (nombre,) = [n for n in nombres if zona in n]
                from openpyxl import load_workbook

                hoja = load_workbook(io.BytesIO(zip_.read(nombre))).sheetnames[0]
                for c in casos:
                    c["hoja"] = hoja
                guardar(carpeta, f"separar_{zona}", zip_.read(nombre), casos)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Uso: python -m tests.excel_real.casos_reglas CARPETA")
        sys.exit(2)
    main(Path(sys.argv[1]))

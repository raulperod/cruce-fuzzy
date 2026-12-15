"""API de «Poner reglas de captura», de extremo a extremo con ``TestClient``.

Se usa el cliente con el control de acceso activado (``conftest``): así se comprueba
también que la contraseña de protección no llega a la tabla de actividad.
"""

from __future__ import annotations

import io
import json
import logging
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from config import ajustes
from errores import ResultadoCaducado
from servicios import acceso
from servicios.sesiones import gestor
from tests.ayudantes_salida import (
    capturar_en_cola,
    capturar_exclusivas,
    capturar_pesos,
    generar_descarga,
    lanzar_descarga,
)
from tests.conftest import anadir_hoja_grande, crear_xlsx, entrar, escribir_csv

CONTRASENA = "clave-secreta-de-reglas-9"
FILAS = [["NOMBRE", "EDAD", "ESTADO"], ["Ana", "30", "A"], ["Luis", "41", "B"], ["Eva", "52", ""]]
REGLA_LISTA = {
    "clase": "valores",
    "columna": "ESTADO",
    "tipo": "lista",
    "valores": ["ACTIVO", "BAJA"],
}
REGLA_EDAD = {
    "clase": "valores",
    "columna": "EDAD",
    "tipo": "entero",
    "operador": "entre",
    "valor_1": "0",
    "valor_2": "120",
}


@pytest.fixture
def ana(cliente: TestClient) -> TestClient:
    entrar(cliente)
    return cliente


def cuerpo(*reglas: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"reglas": list(reglas), **extra}


def con_archivo(cliente: TestClient, ruta: Path) -> str:
    sesion = str(cliente.post("/api/sesion").json()["identificador"])
    subir(cliente, sesion, ruta)
    return sesion


def subir(cliente: TestClient, sesion: str, ruta: Path) -> None:
    with ruta.open("rb") as fichero:
        respuesta = cliente.post(
            f"/api/sesion/{sesion}/archivos/a",
            files={"archivo": (ruta.name, fichero)},
            data={"trabajo": "reglas"},
        )
    assert respuesta.status_code == 200, respuesta.text


def con_xlsx(cliente: TestClient, tmp_path: Path, filas: list[list[str]] = FILAS) -> str:
    return con_archivo(cliente, crear_xlsx(tmp_path / "padron.xlsx", {"Datos": filas}))


def abrir(cliente: TestClient, sesion: str, id_descarga: str) -> Any:
    respuesta = cliente.get(f"/api/sesion/{sesion}/descargas/{id_descarga}")
    assert respuesta.status_code == 200, respuesta.text
    return load_workbook(io.BytesIO(respuesta.content))


def test_columnas(ana: TestClient, tmp_path: Path) -> None:
    sesion = con_xlsx(ana, tmp_path)
    datos = ana.get(f"/api/sesion/{sesion}/reglas/columnas").json()
    assert datos == {
        "columnas": ["NOMBRE", "EDAD", "ESTADO"],
        "filas": 3,
        "sale_sin_formato": False,
    }


def test_revisar_cuenta_reglas_y_validaciones_previas(ana: TestClient, tmp_path: Path) -> None:
    sesion = con_xlsx(ana, tmp_path)
    respuesta = ana.post(
        f"/api/sesion/{sesion}/reglas/revisar", json=cuerpo(REGLA_LISTA, REGLA_EDAD)
    )
    assert respuesta.status_code == 200, respuesta.text
    datos = respuesta.json()
    assert datos["reglas"] == 2
    assert datos["columnas_con_reglas"] == 2
    assert datos["sustituidas"] == 0
    assert isinstance(datos["avisos"], list)


def test_de_punta_a_punta_xlsx(ana: TestClient, tmp_path: Path) -> None:
    sesion = con_xlsx(ana, tmp_path)
    url = f"/api/sesion/{sesion}/reglas/generar"
    resultado = generar_descarga(ana, url, cuerpo(REGLA_LISTA, REGLA_EDAD))
    assert resultado["nombre_archivo"] == "padron_con_reglas.xlsx"
    libro = abrir(ana, sesion, resultado["id_descarga"])
    hoja = libro["Datos"]
    validaciones = {str(v.sqref): v for v in hoja.data_validations.dataValidation}
    assert set(validaciones) == {"C2:C4", "B2:B4"}
    assert validaciones["B2:B4"].type == "whole"
    assert validaciones["C2:C4"].type == "list"
    # La hoja de listas va oculta.
    assert libro["Reglas_listas"].sheet_state == "hidden"


def test_xls_sale_como_xlsx(ana: TestClient, tmp_path: Path) -> None:
    """Aquí no se puede crear un .xls (no se puede escribir ese formato): se sube un
    .xlsx y se cambia la extensión en los metadatos de la sesión, que es lo único que
    consulta la ruta (como en ``test_api_limpieza``). Se comprueba el camino de los datos."""
    sesion = con_archivo(ana, crear_xlsx(tmp_path / "viejo.xlsx", {"Datos": FILAS}))
    gestor.obtener(sesion).archivo("a").extension = ".xls"
    assert ana.get(f"/api/sesion/{sesion}/reglas/columnas").json()["sale_sin_formato"] is True
    resultado = generar_descarga(ana, f"/api/sesion/{sesion}/reglas/generar", cuerpo(REGLA_LISTA))
    assert resultado["nombre_archivo"] == "viejo_con_reglas.xlsx"
    assert len(list(gestor.obtener(sesion).directorio.glob("resultado_*.xlsx"))) == 1
    libro = abrir(ana, sesion, resultado["id_descarga"])
    hoja = libro["Datos"]
    assert [fila[0].value for fila in hoja.iter_rows(min_row=1, max_row=2)] == ["NOMBRE", "Ana"]
    assert [str(v.sqref) for v in hoja.data_validations.dataValidation] == ["C2:C4"]


def test_csv_sale_como_xlsx(ana: TestClient, tmp_path: Path) -> None:
    sesion = con_archivo(ana, escribir_csv(tmp_path / "padron.csv", FILAS))
    assert ana.get(f"/api/sesion/{sesion}/reglas/columnas").json()["sale_sin_formato"] is True
    url = f"/api/sesion/{sesion}/reglas/generar"
    resultado = generar_descarga(ana, url, cuerpo(REGLA_LISTA))
    assert resultado["nombre_archivo"] == "padron_con_reglas.xlsx"
    # El temporal con los datos no se queda en la sesión: sólo el resultado.
    assert len(list(gestor.obtener(sesion).directorio.glob("resultado_*.xlsx"))) == 1
    hoja = abrir(ana, sesion, resultado["id_descarga"]).worksheets[0]
    assert [fila[0].value for fila in hoja.iter_rows(min_row=1, max_row=2)] == ["NOMBRE", "Ana"]
    assert [str(v.sqref) for v in hoja.data_validations.dataValidation] == ["C2:C4"]


def test_sin_filas_de_datos(ana: TestClient, tmp_path: Path) -> None:
    # Un archivo sólo con cabecera ya lo rechaza la subida (ARCHIVO_VACIO); aquí se
    # simula el que llegara a la ruta sin filas.
    sesion = con_xlsx(ana, tmp_path)
    gestor.obtener(sesion).archivos["a"].filas = 0
    antes = set(gestor.obtener(sesion).tareas)
    for ruta in ("generar", "revisar"):
        respuesta = ana.post(f"/api/sesion/{sesion}/reglas/{ruta}", json=cuerpo(REGLA_LISTA))
        assert respuesta.status_code == 400, respuesta.text
        assert respuesta.json()["error"]["codigo"] == "CONFIGURACION_INVALIDA"
        assert "no tiene filas de datos" in respuesta.json()["error"]["mensaje"]
    assert set(gestor.obtener(sesion).tareas) == antes


def test_descarga_con_tramas(ana: TestClient, tmp_path: Path) -> None:
    sesion = con_xlsx(ana, tmp_path)
    presentacion = {"trama_error": "cuadricula_fina", "trama_pendiente": "gris_6"}
    regla = {**REGLA_EDAD, "presentacion": presentacion}
    resultado = generar_descarga(ana, f"/api/sesion/{sesion}/reglas/generar", cuerpo(regla))
    hoja = abrir(ana, sesion, resultado["id_descarga"])["Datos"]
    reglas = sorted(
        (r for c in hoja.conditional_formatting for r in c.rules), key=lambda r: r.priority
    )
    assert [r.dxf.fill.fill_type for r in reglas] == ["lightGrid", "gray0625"]
    assert reglas[1].formula == ["LEN(B2)=0"]


def test_trama_invalida_da_400(ana: TestClient, tmp_path: Path) -> None:
    sesion = con_xlsx(ana, tmp_path)
    regla = {**REGLA_LISTA, "presentacion": {"trama_pendiente": "nada"}}
    respuesta = ana.post(f"/api/sesion/{sesion}/reglas/generar", json=cuerpo(regla))
    assert respuesta.status_code == 400, respuesta.text
    error = respuesta.json()["error"]
    assert error["codigo"] == "CONFIGURACION_INVALIDA"
    assert "La trama del campo pendiente no es válida." in error["mensaje"]
    assert "nada" not in error["mensaje"]


def test_regla_invalida_con_envoltorio(ana: TestClient, tmp_path: Path) -> None:
    sesion = con_xlsx(ana, tmp_path)
    antes = set(gestor.obtener(sesion).tareas)
    inexistente = {**REGLA_LISTA, "columna": "NO_EXISTE"}
    # Una columna que no existe la detecta el servidor (400); una regla mal formada,
    # el esquema (422). Las dos con el envoltorio de error de la aplicación.
    for cuerpo_malo, estado in (
        (cuerpo(inexistente), 400),
        (cuerpo({**REGLA_LISTA, "valores": []}), 400),
        # Un dato del tipo equivocado, con un mensaje genérico en español.
        ({**cuerpo(REGLA_LISTA), "proteger": "quizas"}, 400),
    ):
        respuesta = ana.post(f"/api/sesion/{sesion}/reglas/generar", json=cuerpo_malo)
        assert respuesta.status_code == estado, respuesta.text
        assert "codigo" in respuesta.json()["error"]
    respuesta = ana.post(
        f"/api/sesion/{sesion}/reglas/generar",
        json=cuerpo(REGLA_LISTA, columnas_captura=["NO_EXISTE"], proteger=True, contrasena="x"),
    )
    assert respuesta.status_code == 400
    assert respuesta.json()["error"]["codigo"] == "CONFIGURACION_INVALIDA"
    assert set(gestor.obtener(sesion).tareas) == antes


def test_resultado_caducado_al_resubir(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion = con_xlsx(ana, tmp_path)
    capturado = capturar_en_cola(monkeypatch)
    lanzar_descarga(ana, f"/api/sesion/{sesion}/reglas/generar", cuerpo(REGLA_LISTA))
    subir(ana, sesion, crear_xlsx(tmp_path / "otro.xlsx", {"Datos": FILAS[:3]}))
    with pytest.raises(ResultadoCaducado, match="vuelva a revisar"):
        capturado["trabajo"](lambda *_: None)


def test_el_tope_cuenta_las_otras_hojas_del_libro(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Revisión del 7-11-2026: la copia con reglas abre el libro entero con openpyxl, no
    sólo la hoja leída (9 celdas). Un libro con otra hoja grande pasaba el tope; ahora
    se rechaza antes de encolar nada, diciendo que son las otras hojas."""
    sesion = con_archivo(
        ana, anadir_hoja_grande(crear_xlsx(tmp_path / "padron.xlsx", {"Datos": FILAS}))
    )
    monkeypatch.setattr(ajustes, "max_celdas_formato", 1_000)  # la otra: 4 000 celdas
    antes = set(gestor.obtener(sesion).tareas)
    respuesta = ana.post(f"/api/sesion/{sesion}/reglas/generar", json=cuerpo(REGLA_LISTA))
    assert respuesta.status_code == 400, respuesta.text
    error = respuesta.json()["error"]
    assert error["codigo"] == "DEMASIADAS_CELDAS"
    assert "otras hojas muy grandes" in error["mensaje"]
    assert "Divídalo" in error["mensaje"]
    assert set(gestor.obtener(sesion).tareas) == antes


def test_tope_de_celdas(ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sesion = con_xlsx(ana, tmp_path)
    monkeypatch.setattr(ajustes, "max_celdas_formato", 5)
    antes = set(gestor.obtener(sesion).tareas)
    respuesta = ana.post(f"/api/sesion/{sesion}/reglas/generar", json=cuerpo(REGLA_LISTA))
    assert respuesta.status_code == 400, respuesta.text
    # El mismo tope y el mismo código que las demás copias con openpyxl
    # (``comprobar_tope_openpyxl``), con su cifra y qué hacer.
    error = respuesta.json()["error"]
    assert error["codigo"] == "DEMASIADAS_CELDAS"
    assert "el máximo para escribirle reglas es 5" in error["mensaje"]
    assert "Divídalo" in error["mensaje"]
    assert set(gestor.obtener(sesion).tareas) == antes


def test_contrasena_no_aparece(
    ana: TestClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    sesion = con_xlsx(ana, tmp_path)
    url = f"/api/sesion/{sesion}/reglas"
    cuerpo_pedido = cuerpo(
        REGLA_LISTA, proteger=True, contrasena=CONTRASENA, columnas_captura=["NOMBRE"]
    )
    respuestas = [
        ana.get(f"{url}/columnas"),
        ana.post(f"{url}/revisar", json=cuerpo_pedido),
        ana.post(f"{url}/generar", json=cuerpo_pedido),
    ]
    id_generacion = respuestas[-1].json()["id_tarea"]
    resultado = generar_descarga(ana, f"{url}/generar", cuerpo_pedido)
    respuestas += [
        ana.get(f"{url}/generar/{id_generacion}/progreso"),
        ana.get(f"{url}/generar/{resultado['id_descarga']}/resultado"),
    ]
    # Un error de validación tampoco la devuelve.
    respuestas.append(ana.post(f"{url}/generar", json={**cuerpo_pedido, "reglas": []}))
    assert respuestas[-1].status_code == 400
    # Ni el error de una contraseña sin pedir proteger (valida el modelo entero).
    respuestas.append(ana.post(f"{url}/generar", json={**cuerpo_pedido, "proteger": False}))
    assert respuestas[-1].status_code == 400
    assert "no se pidió proteger" in respuestas[-1].json()["error"]["mensaje"]
    # Ni una regla mal puesta junto a la contraseña, ni en separar.
    malo = {**cuerpo_pedido, "reglas": [{**REGLA_LISTA, "valores": []}]}
    respuestas.append(ana.post(f"{url}/revisar", json=malo))
    respuestas.append(
        ana.post(
            f"/api/sesion/{sesion}/consolidacion/separar/previa",
            json={"columnas": ["ESTADO"], "reglas": malo},
        )
    )
    for respuesta in respuestas:
        assert CONTRASENA not in json.dumps(respuesta.json())
    assert CONTRASENA not in caplog.text
    # Y el libro sí quedó protegido.
    libro = abrir(ana, sesion, resultado["id_descarga"])
    assert libro["Datos"].protection.sheet is True
    conexion = sqlite3.connect(ajustes.directorio_datos / acceso.NOMBRE_BASE)
    try:
        filas = conexion.execute("SELECT * FROM actividad").fetchall()
    finally:
        conexion.close()
    assert filas
    assert CONTRASENA not in "\n".join(repr(fila) for fila in filas)


def test_registros_sin_datos(
    ana: TestClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    sesion = con_xlsx(ana, tmp_path)
    url = f"/api/sesion/{sesion}/reglas"
    ana.post(f"{url}/revisar", json=cuerpo(REGLA_LISTA, REGLA_EDAD))
    generar_descarga(ana, f"{url}/generar", cuerpo(REGLA_LISTA, REGLA_EDAD))
    for prohibido in ("NOMBRE", "EDAD", "ESTADO", "ACTIVO", "Ana"):
        assert prohibido not in caplog.text


def test_separar_con_reglas_apunta_cifras_y_no_la_contrasena(
    ana: TestClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    sesion = str(ana.post("/api/sesion").json()["identificador"])
    ruta = crear_xlsx(tmp_path / "base.xlsx", {"Datos": FILAS})
    with ruta.open("rb") as fichero:
        subida = ana.post(
            f"/api/sesion/{sesion}/consolidacion/base", files={"archivo": (ruta.name, fichero)}
        )
    assert subida.status_code == 200, subida.text
    peticion = {
        "columnas": ["ESTADO"],
        "reglas": cuerpo(
            REGLA_LISTA,
            REGLA_EDAD,
            proteger=True,
            contrasena=CONTRASENA,
            columnas_captura=["NOMBRE"],
        ),
    }
    url = f"/api/sesion/{sesion}/consolidacion/separar"
    respuesta = ana.post(url, json=peticion)
    assert respuesta.status_code == 202, respuesta.text
    id_tarea = respuesta.json()["id_tarea"]
    respuestas = [respuesta]
    for _ in range(300):
        progreso = ana.get(f"{url}/{id_tarea}/progreso")
        if progreso.json()["estado"] in ("completado", "error"):
            break
        time.sleep(0.02)
    respuestas += [progreso, ana.get(f"{url}/{id_tarea}/resultado")]
    assert progreso.json()["estado"] == "completado", progreso.text
    for r in respuestas:
        assert CONTRASENA not in json.dumps(r.json())
    assert CONTRASENA not in caplog.text
    conexion = sqlite3.connect(ajustes.directorio_datos / acceso.NOMBRE_BASE)
    try:
        filas = conexion.execute(
            "SELECT detalle FROM actividad WHERE tipo = 'TRABAJO_LANZADO'"
        ).fetchall()
        todas = conexion.execute("SELECT * FROM actividad").fetchall()
    finally:
        conexion.close()
    (detalle,) = [json.loads(f[0]) for f in filas]
    assert (detalle["reglas"], detalle["columnas_con_reglas"], detalle["protegida"]) == (2, 2, 1)
    assert CONTRASENA not in "\n".join(repr(fila) for fila in todas)
    for prohibido in ("NOMBRE", "ESTADO", "ACTIVO"):
        assert prohibido not in json.dumps(detalle)


REGLAS_MAL_PUESTAS = [
    ({**REGLA_LISTA, "valores": []}, 'Columna "ESTADO": Una lista necesita al menos una opción.'),
    (
        {**REGLA_EDAD, "valor_1": "90", "valor_2": "10"},
        'Columna "EDAD": El valor mínimo no puede ser mayor que el máximo.',
    ),
    (
        {**REGLA_EDAD, "tipo": "fecha", "valor_1": "2026-02-30", "valor_2": "2026-03-01"},
        'Columna "EDAD": «2026-02-30» no es válido: se esperaba una fecha',
    ),
]


@pytest.mark.parametrize(("regla", "mensaje"), REGLAS_MAL_PUESTAS)
def test_regla_mal_puesta_da_su_mensaje_en_espanol(
    ana: TestClient, tmp_path: Path, regla: dict[str, Any], mensaje: str
) -> None:
    # El esquema escribe el motivo en español; el 422 genérico lo perdía.
    sesion = con_xlsx(ana, tmp_path)
    antes = set(gestor.obtener(sesion).tareas)
    for ruta in ("revisar", "generar"):
        respuesta = ana.post(f"/api/sesion/{sesion}/reglas/{ruta}", json=cuerpo(regla))
        assert respuesta.status_code == 400, respuesta.text
        error = respuesta.json()["error"]
        assert error["codigo"] == "CONFIGURACION_INVALIDA"
        assert error["mensaje"].startswith(mensaje), error["mensaje"]
        assert "Value error" not in error["mensaje"]
    assert set(gestor.obtener(sesion).tareas) == antes


@pytest.mark.parametrize(("regla", "mensaje"), REGLAS_MAL_PUESTAS)
def test_separar_con_regla_mal_puesta_da_su_mensaje(
    ana: TestClient, tmp_path: Path, regla: dict[str, Any], mensaje: str
) -> None:
    sesion = str(ana.post("/api/sesion").json()["identificador"])
    ruta = crear_xlsx(tmp_path / "base.xlsx", {"Datos": FILAS})
    with ruta.open("rb") as fichero:
        subida = ana.post(
            f"/api/sesion/{sesion}/consolidacion/base", files={"archivo": (ruta.name, fichero)}
        )
    assert subida.status_code == 200, subida.text
    antes = set(gestor.obtener(sesion).tareas)
    peticion = {"columnas": ["ESTADO"], "reglas": cuerpo(regla)}
    for ruta_api in ("separar/previa", "separar"):
        respuesta = ana.post(f"/api/sesion/{sesion}/consolidacion/{ruta_api}", json=peticion)
        assert respuesta.status_code == 400, respuesta.text
        assert respuesta.json()["error"]["codigo"] == "CONFIGURACION_INVALIDA"
        assert respuesta.json()["error"]["mensaje"].startswith(mensaje)
    # Lo que no es de las reglas sigue con la validación de siempre.
    respuesta = ana.post(
        f"/api/sesion/{sesion}/consolidacion/separar/previa",
        json={"columnas": [], "reglas": cuerpo(REGLA_LISTA)},
    )
    assert respuesta.status_code == 422
    assert set(gestor.obtener(sesion).tareas) == antes


def test_lista_sin_reglas_da_su_mensaje(ana: TestClient, tmp_path: Path) -> None:
    sesion = con_xlsx(ana, tmp_path)
    respuesta = ana.post(f"/api/sesion/{sesion}/reglas/revisar", json=cuerpo())
    assert respuesta.status_code == 400, respuesta.text
    assert respuesta.json()["error"]["mensaje"] == "Añada al menos una regla."


def test_avisa_de_regla_numerica_en_un_csv(ana: TestClient, tmp_path: Path) -> None:
    # Un .csv se lee como texto: Excel no ve números y pintaría de rojo lo que ya hay.
    sesion = con_archivo(ana, escribir_csv(tmp_path / "padron.csv", FILAS))
    respuesta = ana.post(
        f"/api/sesion/{sesion}/reglas/revisar", json=cuerpo(REGLA_LISTA, REGLA_EDAD)
    )
    assert respuesta.status_code == 200, respuesta.text
    avisos = [a for a in respuesta.json()["avisos"] if ".csv" in a]
    assert len(avisos) == 1
    assert "«EDAD»" in avisos[0]
    assert "rojo" in avisos[0]
    # En un .xlsx con la misma regla no hay ese aviso.
    otra = con_xlsx(ana, tmp_path)
    datos = ana.post(f"/api/sesion/{otra}/reglas/revisar", json=cuerpo(REGLA_EDAD)).json()
    assert not [a for a in datos["avisos"] if ".csv" in a]


def test_avisa_de_condicion_igual_sobre_fechas_o_decimales(ana: TestClient, tmp_path: Path) -> None:
    # «igual a» compara el texto de la celda: una fecha es un número de serie y un
    # decimal se escribe con el separador decimal del equipo.
    import datetime as dt

    from openpyxl import Workbook

    libro = Workbook()
    hoja = libro.active
    hoja.title = "Datos"
    hoja.append(["NOMBRE", "ALTA", "PESO", "ESTADO"])
    hoja.append(["Ana", dt.date(2026, 1, 31), 2.5, "A"])
    hoja.append(["Luis", dt.date(2026, 2, 1), 3.75, "B"])
    ruta = tmp_path / "fechas.xlsx"
    libro.save(ruta)
    sesion = con_archivo(ana, ruta)

    def dependencia(columna: str, operador: str, valor: str | None) -> dict[str, Any]:
        return {
            "clase": "dependencia",
            "columna": "ESTADO",
            "efecto": "solo_si",
            "condiciones": [{"columna": columna, "operador": operador, "valor": valor}],
        }

    url = f"/api/sesion/{sesion}/reglas/revisar"
    datos = ana.post(url, json=cuerpo(dependencia("ALTA", "igual_a", "2026-01-31"))).json()
    avisos = [a for a in datos["avisos"] if "«ALTA»" in a]
    assert len(avisos) == 1, datos
    assert "«ESTADO»" in avisos[0] and "fecha" in avisos[0]
    datos = ana.post(url, json=cuerpo(dependencia("PESO", "distinto_de", "2.5"))).json()
    avisos = [a for a in datos["avisos"] if "«PESO»" in a]
    assert len(avisos) == 1, datos
    # Vale para cualquier equipo: en México el separador es el punto, en otros sitios la coma.
    assert "separador decimal del equipo (punto o coma)" in avisos[0]
    assert "regional" not in avisos[0]
    # «vacía» y una columna de texto no avisan.
    datos = ana.post(url, json=cuerpo(dependencia("ALTA", "no_vacia", None))).json()
    assert not [a for a in datos["avisos"] if "«ALTA»" in a]
    datos = ana.post(url, json=cuerpo(dependencia("NOMBRE", "igual_a", "Ana"))).json()
    assert datos["avisos"] == []


def test_un_tipo_equivocado_nombra_el_campo_sin_su_valor(ana: TestClient, tmp_path: Path) -> None:
    sesion = con_xlsx(ana, tmp_path)
    url = f"/api/sesion/{sesion}/reglas/revisar"
    respuesta = ana.post(url, json=cuerpo({**REGLA_EDAD, "valor_1": 5}))
    assert respuesta.status_code == 400, respuesta.text
    mensaje = respuesta.json()["error"]["mensaje"]
    assert mensaje == 'Columna "EDAD": El primer valor no tiene el formato esperado.'

    largo = {**REGLA_EDAD, "presentacion": {"mensaje_error": "x" * 300}}
    respuesta = ana.post(url, json=cuerpo(largo))
    assert respuesta.status_code == 400, respuesta.text
    mensaje = respuesta.json()["error"]["mensaje"]
    assert mensaje == (
        'Columna "EDAD": El mensaje de error es demasiado largo: como máximo 225 caracteres.'
    )

    secreto = 987654321
    mal = cuerpo(REGLA_EDAD, proteger=True, contrasena=secreto)
    respuesta = ana.post(url, json=mal)
    assert respuesta.status_code == 400, respuesta.text
    assert respuesta.json()["error"]["mensaje"] == ("La contraseña no tiene el formato esperado.")
    assert str(secreto) not in respuesta.text


# --- El peso: en qué cola espera cada trabajo (spec de las dos colas, §4) ------


def test_el_peso_segun_las_celdas_del_libro(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """openpyxl celda a celda, también con un .csv (primero se hace un libro de datos)."""
    # La estimación del libro entero (por bytes de sus hojas) se deja fuera: aquí se mira
    # la cifra de la hoja; la del libro, en test_el_tope_cuenta_las_otras_hojas_del_libro.
    monkeypatch.setattr(ajustes, "bytes_minimos_por_celda", 10**9)
    pesos = capturar_pesos(monkeypatch)
    sesion = con_xlsx(ana, tmp_path)
    url = f"/api/sesion/{sesion}/reglas/generar"
    generar_descarga(ana, url, cuerpo(REGLA_LISTA))
    # 3 filas × 3 columnas.
    assert pesos[-1] == {"etiqueta": "descarga de reglas", "peso": "ligero", "cifra": 9}
    monkeypatch.setattr(ajustes, "ligero_max_celdas_openpyxl", 9)
    generar_descarga(ana, url, cuerpo(REGLA_LISTA))
    assert pesos[-1] == {"etiqueta": "descarga de reglas", "peso": "pesado", "cifra": 9}

    otra = con_archivo(ana, escribir_csv(tmp_path / "padron.csv", FILAS))
    generar_descarga(ana, f"/api/sesion/{otra}/reglas/generar", cuerpo(REGLA_LISTA))
    assert pesos[-1] == {"etiqueta": "descarga de reglas", "peso": "pesado", "cifra": 9}


def test_las_reglas_son_exclusivas_por_encima_del_umbral(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "bytes_minimos_por_celda", 10**9)  # sólo la hoja leída
    marcas = capturar_exclusivas(monkeypatch)
    sesion = con_xlsx(ana, tmp_path)
    url = f"/api/sesion/{sesion}/reglas/generar"
    # 3 filas × 3 columnas = 9 celdas.
    monkeypatch.setattr(ajustes, "celdas_exclusiva_openpyxl", 9)
    generar_descarga(ana, url, cuerpo(REGLA_LISTA))
    assert marcas[-1]["exclusiva"] is False
    monkeypatch.setattr(ajustes, "celdas_exclusiva_openpyxl", 8)
    generar_descarga(ana, url, cuerpo(REGLA_LISTA))
    assert marcas[-1] == {"etiqueta": "descarga de reglas", "exclusiva": True, "cifra": 9}
    # También con un .csv: se pasa a un libro de datos y se le ponen las reglas.
    otra = con_archivo(ana, escribir_csv(tmp_path / "padron.csv", FILAS))
    generar_descarga(ana, f"/api/sesion/{otra}/reglas/generar", cuerpo(REGLA_LISTA))
    assert marcas[-1]["exclusiva"] is True

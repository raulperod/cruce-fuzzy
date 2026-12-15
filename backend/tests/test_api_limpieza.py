"""API de «Limpiar columnas», de extremo a extremo con ``TestClient``."""

from __future__ import annotations

import io
import logging
import time
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill

from config import ajustes
from errores import ResultadoCaducado
from main import app
from rutas import limpieza as rutas_limpieza
from servicios.sesiones import gestor
from servicios.tareas import registro_tareas
from tests.ayudantes_salida import capturar_apuntes, capturar_exclusivas, capturar_pesos
from tests.conftest import anadir_hoja_grande, escribir_csv

CABECERA = ["NOMBRE", "EDAD", "FECHA", "CIUDAD"]
FILAS_XLSX: list[list[Any]] = [
    ["  juan   pérez ", 30, date(2020, 1, 1), "León  "],
    ["Ana Ruiz", 41, date(2021, 2, 2), "México"],
    ["  maría   núñez", 52, date(2022, 3, 3), "Sevilla "],
    ["=A2", 63, date(2023, 4, 4), "Mérida"],
]


@pytest.fixture
def cliente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    # Con monkeypatch: al terminar, la raíz vuelve a la de antes y no se queda
    # apuntando a la carpeta temporal de esta prueba, ya borrada.
    monkeypatch.setattr(gestor, "raiz", tmp_path / "sesiones")
    with TestClient(app) as instancia:
        yield instancia


def crear_xlsx(ruta: Path) -> Path:
    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.title = "Datos"
    hoja.append(CABECERA)
    for fila in FILAS_XLSX[:3]:
        hoja.append(fila)
    for celda in hoja[1]:
        celda.font = Font(bold=True, color="FFFFFF")
        celda.fill = PatternFill("solid", fgColor="1F4E79")
    # Un texto que empieza por «=»: es un dato, no una fórmula (openpyxl lo
    # guardaría como fórmula si no se fuerza el tipo de la celda).
    hoja.append(["x", 63, date(2023, 4, 4), "Mérida"])
    hoja["A5"].value = "=A2"
    hoja["A5"].data_type = "s"
    libro.save(ruta)
    return ruta


def crear_sesion(cliente: TestClient) -> str:
    respuesta = cliente.post("/api/sesion")
    assert respuesta.status_code == 201
    return str(respuesta.json()["identificador"])


def subir(cliente: TestClient, sesion: str, ruta: Path) -> None:
    with ruta.open("rb") as fichero:
        respuesta = cliente.post(
            f"/api/sesion/{sesion}/archivos/a", files={"archivo": (ruta.name, fichero)}
        )
    assert respuesta.status_code == 200, respuesta.text


def con_xlsx(cliente: TestClient, tmp_path: Path, nombre: str = "padron.xlsx") -> str:
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, crear_xlsx(tmp_path / nombre))
    return sesion


def esperar(cliente: TestClient, sesion: str, tarea: str) -> dict[str, Any]:
    for _ in range(400):
        datos = cliente.get(f"/api/sesion/{sesion}/limpieza/{tarea}/progreso").json()
        if datos["estado"] in ("completado", "error"):
            return dict(datos)
        time.sleep(0.05)
    raise AssertionError("la limpieza no terminó a tiempo")


def pedir(*nombres: str, **opciones: Any) -> dict[str, Any]:
    return {"columnas": [{"nombre": nombre, **opciones} for nombre in nombres]}


def limpiar_hasta_el_final(cliente: TestClient, sesion: str, cuerpo: dict[str, Any]) -> str:
    respuesta = cliente.post(f"/api/sesion/{sesion}/limpieza", json=cuerpo)
    assert respuesta.status_code == 202, respuesta.text
    tarea = str(respuesta.json()["id_tarea"])
    assert esperar(cliente, sesion, tarea)["estado"] == "completado"
    return tarea


def test_columnas_marca_las_no_limpiables(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_xlsx(cliente, tmp_path)
    datos = cliente.get(f"/api/sesion/{sesion}/limpieza/columnas").json()
    por_nombre = {columna["nombre"]: columna for columna in datos["columnas"]}
    assert por_nombre["NOMBRE"] == {"nombre": "NOMBRE", "limpiable": True, "motivo": None}
    assert por_nombre["EDAD"]["limpiable"] is False
    assert por_nombre["EDAD"]["motivo"] == "es de números"
    assert por_nombre["FECHA"]["limpiable"] is False
    assert por_nombre["FECHA"]["motivo"] == "es de fechas"
    assert datos["sale_sin_formato"] is False


def test_columnas_sin_archivo(cliente: TestClient) -> None:
    sesion = crear_sesion(cliente)
    respuesta = cliente.get(f"/api/sesion/{sesion}/limpieza/columnas")
    assert respuesta.status_code == 404


def test_vista_previa(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_xlsx(cliente, tmp_path)
    cuerpo = {
        "columnas": [
            {"nombre": "NOMBRE", "mayusculas": "titulo", "quitar_acentos": True},
            {"nombre": "CIUDAD"},
        ]
    }
    respuesta = cliente.post(f"/api/sesion/{sesion}/limpieza/vista_previa", json=cuerpo)
    assert respuesta.status_code == 200, respuesta.text
    datos = respuesta.json()
    nombre, ciudad = datos["columnas"]
    assert nombre["nombre"] == "NOMBRE"
    # «Ana Ruiz» ya está limpio, y «=A2» tampoco cambia: el Título la pasa a
    # minúsculas («=a2») y vuelve a poner en mayúscula su primera letra, así
    # que queda igual. Cambian dos.
    assert nombre["cambian"] == 2
    assert nombre["quedan_vacias"] == 0
    assert {"antes": "  juan   pérez ", "despues": "Juan Perez"} in nombre["ejemplos"]
    assert ciudad["cambian"] == 2
    assert ciudad["quedan_vacias"] == 0
    assert {"antes": "León  ", "despues": "León"} in ciudad["ejemplos"]
    assert datos["total_cambian"] == 4


def test_vista_previa_cuenta_las_que_quedan_vacias(cliente: TestClient, tmp_path: Path) -> None:
    ruta = escribir_csv(tmp_path / "v.csv", [["A", "B"], ["  ", "x"], ["y ", "z"]])
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, ruta)
    datos = cliente.post(f"/api/sesion/{sesion}/limpieza/vista_previa", json=pedir("A")).json()
    assert datos["columnas"][0]["cambian"] == 2
    assert datos["columnas"][0]["quedan_vacias"] == 1
    assert {"antes": "  ", "despues": None} in datos["columnas"][0]["ejemplos"]


def test_xlsx_de_extremo_a_extremo(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_xlsx(cliente, tmp_path)
    tarea = limpiar_hasta_el_final(cliente, sesion, pedir("NOMBRE", "CIUDAD"))

    resultado = cliente.get(f"/api/sesion/{sesion}/limpieza/{tarea}/resultado")
    assert resultado.status_code == 200, resultado.text
    datos = resultado.json()
    assert datos["nombre_archivo"] == "padron_limpio.xlsx"
    # NOMBRE: 2 cambian; CIUDAD: 2. Las fórmulas de verdad se prueban en
    # test_escritura_base.py: openpyxl no guarda su valor y aquí no hay texto.
    assert datos["escritas"] == 4
    assert datos["con_formula"] == 0
    assert datos["no_coinciden"] == 0

    archivo = cliente.get(f"/api/sesion/{sesion}/descargas/{datos['id_descarga']}")
    assert archivo.status_code == 200
    assert "padron_limpio.xlsx" in archivo.headers["content-disposition"]
    hoja = load_workbook(io.BytesIO(archivo.content))["Datos"]
    assert [celda.value for celda in hoja["A"]] == [
        "NOMBRE",
        "juan pérez",
        "Ana Ruiz",
        "maría núñez",
        "=A2",
    ]
    assert [celda.value for celda in hoja["D"]] == ["CIUDAD", "León", "México", "Sevilla", "Mérida"]
    # El formato de la cabecera sigue intacto.
    assert hoja["A1"].font.bold is True
    assert hoja["A1"].fill.fgColor.rgb.endswith("1F4E79")
    # El texto que empieza por «=» sigue siendo texto, no una fórmula.
    assert hoja["A5"].data_type == "s"
    # Lo que no se pidió no se toca.
    assert hoja["B2"].value == 30

    # La descarga se sirve una vez.
    otra = cliente.get(f"/api/sesion/{sesion}/descargas/{datos['id_descarga']}")
    assert otra.status_code == 404
    # Y ya no se ofrece de nuevo.
    de_nuevo = cliente.get(f"/api/sesion/{sesion}/limpieza/{tarea}/resultado")
    assert de_nuevo.status_code == 404


@pytest.mark.parametrize("bom", [b"", b"\xef\xbb\xbf"])
def test_csv_utf8_de_extremo_a_extremo(cliente: TestClient, tmp_path: Path, bom: bytes) -> None:
    """Con y sin BOM: la primera cabecera sale intacta, y con BOM, una sola marca."""
    filas = [["NOMBRE", "CLAVE"], ["  ana   ruiz ", "007"], ["Luis", "010"]]
    ruta = escribir_csv(tmp_path / "gente.csv", filas, bom=bom)
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, ruta)
    tarea = limpiar_hasta_el_final(cliente, sesion, pedir("NOMBRE"))
    datos = cliente.get(f"/api/sesion/{sesion}/limpieza/{tarea}/resultado").json()
    archivo = cliente.get(f"/api/sesion/{sesion}/descargas/{datos['id_descarga']}")
    assert archivo.content.startswith(bom)
    assert not archivo.content[len(bom) :].startswith(b"\xef\xbb\xbf")
    assert archivo.content[len(bom) :] == b"NOMBRE,CLAVE\nana ruiz,007\nLuis,010\n"


def test_csv_de_extremo_a_extremo(cliente: TestClient, tmp_path: Path) -> None:
    filas = [["NOMBRE", "CLAVE"], ["  josé   pérez ", "007"], ["Luis", "010"]]
    ruta = escribir_csv(tmp_path / "gente.csv", filas, delimitador=";", codificacion="cp1252")
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, ruta)
    tarea = limpiar_hasta_el_final(
        cliente, sesion, pedir("NOMBRE", mayusculas="mayusculas", quitar_acentos=True)
    )
    datos = cliente.get(f"/api/sesion/{sesion}/limpieza/{tarea}/resultado").json()
    assert datos["nombre_archivo"] == "gente_limpio.csv"
    assert datos["escritas"] == 2
    archivo = cliente.get(f"/api/sesion/{sesion}/descargas/{datos['id_descarga']}")
    # Mismo delimitador y misma codificación; los ceros a la izquierda se conservan.
    assert archivo.content == "NOMBRE;CLAVE\nJOSE PEREZ;007\nLUIS;010\n".encode("cp1252")


def test_csv_con_cp1252_y_enie_conservada(cliente: TestClient, tmp_path: Path) -> None:
    ruta = escribir_csv(
        tmp_path / "gente.csv", [["NOMBRE"], ["  muñoz  "]], delimitador=";", codificacion="cp1252"
    )
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, ruta)
    tarea = limpiar_hasta_el_final(cliente, sesion, pedir("NOMBRE", quitar_acentos=True))
    datos = cliente.get(f"/api/sesion/{sesion}/limpieza/{tarea}/resultado").json()
    archivo = cliente.get(f"/api/sesion/{sesion}/descargas/{datos['id_descarga']}")
    assert archivo.content == "NOMBRE\nmuñoz\n".encode("cp1252")


def test_xls_sale_como_xlsx_de_datos(cliente: TestClient, tmp_path: Path) -> None:
    """No hay forma de crear un .xls aquí (no se puede escribir ese formato): se sube un
    .xlsx y se cambia la extensión en los metadatos de la sesión, que es lo único que
    consulta la ruta. Lo que se comprueba es el camino de escritura de los datos."""
    sesion = con_xlsx(cliente, tmp_path, "viejo.xlsx")
    gestor.obtener(sesion).archivo("a").extension = ".xls"

    columnas = cliente.get(f"/api/sesion/{sesion}/limpieza/columnas").json()
    assert columnas["sale_sin_formato"] is True

    tarea = limpiar_hasta_el_final(cliente, sesion, pedir("NOMBRE", "CIUDAD"))
    datos = cliente.get(f"/api/sesion/{sesion}/limpieza/{tarea}/resultado").json()
    assert datos["nombre_archivo"] == "viejo_limpio.xlsx"
    archivo = cliente.get(f"/api/sesion/{sesion}/descargas/{datos['id_descarga']}")
    hoja = load_workbook(io.BytesIO(archivo.content)).worksheets[0]
    valores = [[celda.value for celda in fila] for fila in hoja.iter_rows(min_row=1)]
    assert valores[0] == CABECERA
    assert valores[1][0] == "juan pérez"
    assert valores[1][1] == 30
    assert valores[3][3] == "Sevilla"
    # El escape de fórmulas: «=A2» sale como texto, no como fórmula.
    assert valores[4][0] != "=A2"
    assert "=A2" in str(valores[4][0])
    assert hoja["A5"].data_type != "f"


def test_validacion(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_xlsx(cliente, tmp_path)

    def post(cuerpo: dict[str, Any]) -> Any:
        return cliente.post(f"/api/sesion/{sesion}/limpieza", json=cuerpo)

    def mensaje(respuesta: Any) -> str:
        return str(respuesta.json()["error"]["mensaje"])

    inexistente = post(pedir("NADA"))
    assert inexistente.status_code == 400
    assert inexistente.json()["error"]["codigo"] == "CONFIGURACION_INVALIDA"
    assert "NADA" in mensaje(inexistente)

    no_limpiable = post(pedir("EDAD"))
    assert no_limpiable.status_code == 400
    assert "es de números" in mensaje(no_limpiable)

    sin_limpieza = post(pedir("NOMBRE", espacios=False))
    assert sin_limpieza.status_code == 400
    assert "ninguna limpieza" in mensaje(sin_limpieza)

    repetida = post({"columnas": pedir("NOMBRE")["columnas"] * 2})
    assert repetida.status_code == 400
    assert repetida.json()["error"]["codigo"] == "CONFIGURACION_INVALIDA"
    assert "«NOMBRE»" in mensaje(repetida)
    assert "más de una vez" in mensaje(repetida)

    vacia = post({"columnas": []})
    assert vacia.status_code == 422
    assert vacia.json()["error"]["codigo"] == "DATOS_INVALIDOS"

    tope = ajustes.max_columnas_limpieza
    demasiadas = post(pedir(*[f"C{i}" for i in range(tope + 1)]))
    assert demasiadas.status_code == 400
    assert f"máximo {tope} columnas" in mensaje(demasiadas)
    assert f"se eligieron {tope + 1}" in mensaje(demasiadas)

    mayusculas_mal = post(pedir("NOMBRE", mayusculas="gritando"))
    assert mayusculas_mal.status_code == 422
    assert mayusculas_mal.json()["error"]["codigo"] == "DATOS_INVALIDOS"

    # Lo mismo en la vista previa.
    previa = cliente.post(f"/api/sesion/{sesion}/limpieza/vista_previa", json=pedir("EDAD"))
    assert previa.status_code == 400
    assert "es de números" in mensaje(previa)
    previa = cliente.post(
        f"/api/sesion/{sesion}/limpieza/vista_previa", json=pedir("NOMBRE", "NOMBRE")
    )
    assert previa.status_code == 400
    assert "«NOMBRE»" in mensaje(previa)


def test_celda_de_solo_espacios_de_extremo_a_extremo(cliente: TestClient, tmp_path: Path) -> None:
    ruta = tmp_path / "blancos.xlsx"
    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.title = "Datos"
    hoja.append(["NOMBRE"])
    hoja.append(["  ana "])
    hoja.append(["   "])
    libro.save(ruta)
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, ruta)
    tarea = limpiar_hasta_el_final(cliente, sesion, pedir("NOMBRE"))
    datos = cliente.get(f"/api/sesion/{sesion}/limpieza/{tarea}/resultado").json()
    assert (datos["escritas"], datos["no_coinciden"]) == (2, 0)
    archivo = cliente.get(f"/api/sesion/{sesion}/descargas/{datos['id_descarga']}")
    hoja = load_workbook(io.BytesIO(archivo.content))["Datos"]
    assert (hoja["A1"].value, hoja["A2"].value, hoja["A3"].value) == ("NOMBRE", "ana", None)


def test_xlsx_lo_limpiado_que_parece_formula_sale_como_texto(
    cliente: TestClient, tmp_path: Path
) -> None:
    """«  =1+1» limpio empieza por «=» y «#N/A » limpio es «#N/A»: openpyxl los
    guardaría como fórmula y como error si no se fuerza el tipo texto."""
    ruta = tmp_path / "formulas.xlsx"
    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.title = "Datos"
    hoja.append(["NOMBRE"])
    hoja.append(["x"])
    hoja.append(["y"])
    for coordenada, texto in (("A2", "  =1+1"), ("A3", "#N/A ")):
        hoja[coordenada].value = texto
        hoja[coordenada].data_type = "s"
    libro.save(ruta)
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, ruta)
    tarea = limpiar_hasta_el_final(cliente, sesion, pedir("NOMBRE"))
    datos = cliente.get(f"/api/sesion/{sesion}/limpieza/{tarea}/resultado").json()
    assert datos["escritas"] == 2
    archivo = cliente.get(f"/api/sesion/{sesion}/descargas/{datos['id_descarga']}")
    hoja = load_workbook(io.BytesIO(archivo.content))["Datos"]
    assert (hoja["A2"].value, hoja["A2"].data_type) == ("=1+1", "s")
    assert (hoja["A3"].value, hoja["A3"].data_type) == ("#N/A", "s")


def test_resultado_caducado_al_volver_a_subir(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_xlsx(cliente, tmp_path)
    tarea = limpiar_hasta_el_final(cliente, sesion, pedir("NOMBRE"))
    subir(cliente, sesion, crear_xlsx(tmp_path / "otro.xlsx"))
    respuesta = cliente.get(f"/api/sesion/{sesion}/limpieza/{tarea}/resultado")
    assert respuesta.status_code == 409
    assert respuesta.json()["error"]["codigo"] == "RESULTADO_CADUCADO"


def test_resultado_caducado_si_se_sube_mientras_espera_en_cola(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    capturado: dict[str, Any] = {}
    original = registro_tareas.lanzar

    def capturar(
        almacen: Any,
        funcion: Any,
        etiqueta: str = "tarea",
        al_terminar: Any = None,
        **opciones: Any,
    ) -> Any:
        capturado["trabajo"] = funcion
        return original(almacen, lambda informar: None, etiqueta, al_terminar, **opciones)

    sesion = con_xlsx(cliente, tmp_path)
    monkeypatch.setattr(registro_tareas, "lanzar", capturar)
    assert cliente.post(f"/api/sesion/{sesion}/limpieza", json=pedir("NOMBRE")).status_code == 202
    subir(cliente, sesion, crear_xlsx(tmp_path / "otro.xlsx"))
    with pytest.raises(ResultadoCaducado, match="vuelva a revisarla"):
        capturado["trabajo"](lambda *_: None)


def test_cancelar_mientras_escribe(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Se pide cancelar en cuanto la escritura avisa de que va a guardar, con
    los cambios ya aplicados: sin esperas de tiempo."""
    sesion = con_xlsx(cliente, tmp_path)
    real = rutas_limpieza.escribir_limpieza

    def escribir_y_cancelar(
        *args: Any, progreso: Callable[[str, int, int], None], **kw: Any
    ) -> Any:
        def avisar(fase: str, hechas: int, total: int) -> None:
            if fase == "guardando":
                for tarea in gestor.obtener(sesion).tareas.values():
                    registro_tareas.cancelar(gestor.obtener(sesion).tareas, tarea.identificador)
            progreso(fase, hechas, total)

        return real(*args, progreso=avisar, **kw)

    monkeypatch.setattr(rutas_limpieza, "escribir_limpieza", escribir_y_cancelar)
    respuesta = cliente.post(f"/api/sesion/{sesion}/limpieza", json=pedir("NOMBRE"))
    tarea = str(respuesta.json()["id_tarea"])
    final = esperar(cliente, sesion, tarea)
    assert final["estado"] == "error"
    assert final["codigo_error"] == "TAREA_CANCELADA"

    resultado = cliente.get(f"/api/sesion/{sesion}/limpieza/{tarea}/resultado")
    assert resultado.status_code != 200
    assert "cancel" in resultado.json()["error"]["mensaje"].lower()
    assert gestor.obtener(sesion).descargas == {}
    assert not list(gestor.obtener(sesion).directorio.glob("resultado_*"))


def test_cancelar_por_la_api(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_xlsx(cliente, tmp_path)
    tarea = limpiar_hasta_el_final(cliente, sesion, pedir("NOMBRE"))
    # Cancelar una tarea ya terminada no hace nada, y una desconocida es un 404.
    assert cliente.delete(f"/api/sesion/{sesion}/limpieza/{tarea}").status_code == 204
    assert cliente.delete(f"/api/sesion/{sesion}/limpieza/noexiste").status_code == 404


def test_resultado_de_otra_clase_de_tarea(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_xlsx(cliente, tmp_path)
    ajena = registro_tareas.lanzar(
        gestor.obtener(sesion), lambda informar: "otra cosa", dueno=sesion
    )
    esperar(cliente, sesion, ajena.identificador)
    respuesta = cliente.get(f"/api/sesion/{sesion}/limpieza/{ajena.identificador}/resultado")
    assert respuesta.status_code == 404


def test_registros_sin_datos(
    cliente: TestClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    sesion = con_xlsx(cliente, tmp_path, "secreto_padron.xlsx")
    cliente.get(f"/api/sesion/{sesion}/limpieza/columnas")
    cliente.post(f"/api/sesion/{sesion}/limpieza/vista_previa", json=pedir("NOMBRE", "CIUDAD"))
    tarea = limpiar_hasta_el_final(cliente, sesion, pedir("NOMBRE", "CIUDAD"))
    cliente.get(f"/api/sesion/{sesion}/limpieza/{tarea}/resultado")
    cliente.post(f"/api/sesion/{sesion}/limpieza", json=pedir("EDAD"))
    for prohibido in ("NOMBRE", "CIUDAD", "EDAD", "juan", "Ana", "León", "secreto_padron"):
        assert prohibido not in caplog.text, prohibido


@pytest.mark.parametrize("formato", ["csv", "xls"])
def test_cancelar_tras_escribir_no_deja_archivo(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, formato: str
) -> None:
    """Se cancela en el aviso posterior a la escritura (determinista): el archivo
    ya escrito se borra y no queda un ``resultado_*`` huérfano en la sesión."""
    sesion = crear_sesion(cliente)
    if formato == "csv":
        subir(cliente, sesion, escribir_csv(tmp_path / "g.csv", [["NOMBRE"], ["  ana "]]))
    else:
        subir(cliente, sesion, crear_xlsx(tmp_path / "v.xlsx"))
        gestor.obtener(sesion).archivo("a").extension = ".xls"
    nombre_funcion = "escribir_csv_limpio" if formato == "csv" else "escribir_xlsx"
    real = getattr(rutas_limpieza, nombre_funcion)
    escrito: list[Path] = []

    def escribir_y_pedir_cancelar(*args: Any, **kw: Any) -> Any:
        salida = real(*args, **kw)
        destino = args[5] if formato == "csv" else args[1]
        assert destino.exists()
        escrito.append(destino)
        # Lo siguiente que hace la ruta es avisar del progreso: ahí se detiene.
        for tarea in gestor.obtener(sesion).tareas.values():
            registro_tareas.cancelar(gestor.obtener(sesion).tareas, tarea.identificador)
        return salida

    monkeypatch.setattr(rutas_limpieza, nombre_funcion, escribir_y_pedir_cancelar)
    respuesta = cliente.post(f"/api/sesion/{sesion}/limpieza", json=pedir("NOMBRE"))
    tarea = str(respuesta.json()["id_tarea"])
    final = esperar(cliente, sesion, tarea)
    assert final["codigo_error"] == "TAREA_CANCELADA"
    assert len(escrito) == 1
    assert not escrito[0].exists()
    assert not list(gestor.obtener(sesion).directorio.glob("resultado_*"))


def test_xlsx_que_falla_al_guardar_no_deja_archivo(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si guardar el libro falla a medias, el archivo a medio escribir se borra."""
    sesion = con_xlsx(cliente, tmp_path)
    escrito: list[Path] = []

    def guardar_a_medias(*args: Any, **kw: Any) -> Any:
        destino = args[4]
        destino.write_bytes(b"PK a medias")
        escrito.append(destino)
        raise OSError("disco lleno")

    monkeypatch.setattr(rutas_limpieza, "escribir_limpieza", guardar_a_medias)
    respuesta = cliente.post(f"/api/sesion/{sesion}/limpieza", json=pedir("NOMBRE"))
    tarea = str(respuesta.json()["id_tarea"])
    assert esperar(cliente, sesion, tarea)["estado"] == "error"
    assert len(escrito) == 1
    assert not escrito[0].exists()
    assert not list(gestor.obtener(sesion).directorio.glob("resultado_*"))


def test_xlsx_con_verdadero_o_falso_no_se_anuncia_ni_se_avisa(
    cliente: TestClient, tmp_path: Path
) -> None:
    """Una columna mezclada con booleanos de Excel: ni cuenta como cambio ni como «no coincide»."""
    ruta = tmp_path / "mezcla.xlsx"
    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.title = "Datos"
    hoja.append(["MIXTA"])
    hoja.append([True])
    hoja.append(["  ana "])
    hoja.append([False])
    libro.save(ruta)
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, ruta)
    cuerpo = pedir("MIXTA", mayusculas="mayusculas")
    previa = cliente.post(f"/api/sesion/{sesion}/limpieza/vista_previa", json=cuerpo).json()
    assert previa["columnas"][0]["cambian"] == 1
    assert previa["total_cambian"] == 1

    tarea = limpiar_hasta_el_final(cliente, sesion, cuerpo)
    datos = cliente.get(f"/api/sesion/{sesion}/limpieza/{tarea}/resultado").json()
    assert (datos["escritas"], datos["no_coinciden"]) == (1, 0)
    archivo = cliente.get(f"/api/sesion/{sesion}/descargas/{datos['id_descarga']}")
    hoja = load_workbook(io.BytesIO(archivo.content))["Datos"]
    assert [celda.value for celda in hoja["A"]] == ["MIXTA", True, "ANA", False]


# --- El peso: en qué cola espera cada trabajo (spec de las dos colas, §4) ------


def test_el_peso_de_la_limpieza_segun_lo_que_escribe(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Sólo la hoja leída: el libro entero (que suma cada celda con su XML) se prueba
    # aparte, en test_peso.py y en las pruebas de «otras hojas».
    monkeypatch.setattr(ajustes, "bytes_minimos_por_celda", 10**9)
    pesos = capturar_pesos(monkeypatch)
    # .xlsx: openpyxl celda a celda, por las 4 filas × 4 columnas del libro.
    sesion = con_xlsx(cliente, tmp_path)
    limpiar_hasta_el_final(cliente, sesion, pedir("NOMBRE"))
    assert pesos[-1] == {"etiqueta": "limpieza", "peso": "ligero", "cifra": 16}
    monkeypatch.setattr(ajustes, "ligero_max_celdas_openpyxl", 16)
    limpiar_hasta_el_final(cliente, sesion, pedir("NOMBRE"))
    assert pesos[-1] == {"etiqueta": "limpieza", "peso": "pesado", "cifra": 16}

    # .xls: sale un .xlsx de datos, por sus celdas con el umbral del .xlsx.
    gestor.obtener(sesion).archivo("a").extension = ".xls"
    limpiar_hasta_el_final(cliente, sesion, pedir("NOMBRE"))
    assert pesos[-1] == {"etiqueta": "limpieza", "peso": "ligero", "cifra": 16}
    monkeypatch.setattr(ajustes, "ligero_max_celdas_xlsx", 16)
    limpiar_hasta_el_final(cliente, sesion, pedir("NOMBRE"))
    assert pesos[-1]["peso"] == "pesado"

    # .csv: siempre ligero.
    monkeypatch.setattr(ajustes, "ligero_max_celdas_xlsx", 0)
    monkeypatch.setattr(ajustes, "ligero_max_celdas_openpyxl", 0)
    otra = crear_sesion(cliente)
    subir(cliente, otra, escribir_csv(tmp_path / "v.csv", [["A", "B"], [" x", "y"]]))
    limpiar_hasta_el_final(cliente, otra, pedir("A"))
    assert pesos[-1]["peso"] == "ligero"


def test_sin_cifras_la_limpieza_es_pesada(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un libro sin columnas descritas no se puede estimar: va a la pesada."""
    sesion = con_xlsx(cliente, tmp_path)
    pesos = capturar_pesos(monkeypatch)
    archivo = gestor.obtener(sesion).archivo("a")
    columnas = archivo.columnas
    archivo.columnas = []
    try:
        lanzado = cliente.post(f"/api/sesion/{sesion}/limpieza", json=pedir("NOMBRE"))
    finally:
        archivo.columnas = columnas
    assert lanzado.status_code == 202, lanzado.text
    assert pesos[-1] == {"etiqueta": "limpieza", "peso": "pesado", "cifra": None}


def test_la_limpieza_es_exclusiva_solo_si_es_xlsx_y_grande(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Sólo la hoja leída: el libro entero (que suma cada celda con su XML) se prueba
    # aparte, en test_peso.py y en las pruebas de «otras hojas».
    monkeypatch.setattr(ajustes, "bytes_minimos_por_celda", 10**9)
    marcas = capturar_exclusivas(monkeypatch)
    sesion = con_xlsx(cliente, tmp_path)
    # 4 filas × 4 columnas = 16 celdas.
    monkeypatch.setattr(ajustes, "celdas_exclusiva_openpyxl", 16)
    limpiar_hasta_el_final(cliente, sesion, pedir("NOMBRE"))
    assert marcas[-1]["exclusiva"] is False
    monkeypatch.setattr(ajustes, "celdas_exclusiva_openpyxl", 15)
    limpiar_hasta_el_final(cliente, sesion, pedir("NOMBRE"))
    assert marcas[-1] == {"etiqueta": "limpieza", "exclusiva": True, "cifra": 16}

    # .xls (sale un .xlsx de datos, sin openpyxl) y .csv: nunca.
    monkeypatch.setattr(ajustes, "celdas_exclusiva_openpyxl", 0)
    gestor.obtener(sesion).archivo("a").extension = ".xls"
    limpiar_hasta_el_final(cliente, sesion, pedir("NOMBRE"))
    assert marcas[-1]["exclusiva"] is False
    otra = crear_sesion(cliente)
    subir(cliente, otra, escribir_csv(tmp_path / "v.csv", [["A", "B"], [" x", "y"]]))
    limpiar_hasta_el_final(cliente, otra, pedir("A"))
    assert marcas[-1]["exclusiva"] is False


def test_copia_xlsx_por_encima_del_tope_de_celdas(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La copia con openpyxl guarda cada celda en memoria: por encima del tope se
    rechaza antes de apuntar y de encolar, y se ofrece descargar sólo los datos."""
    # Sólo la hoja leída: el libro entero (que suma cada celda con su XML) se prueba
    # aparte, en test_peso.py y en las pruebas de «otras hojas».
    monkeypatch.setattr(ajustes, "bytes_minimos_por_celda", 10**9)
    sesion = con_xlsx(cliente, tmp_path)
    apuntes = capturar_apuntes(monkeypatch)
    antes = set(gestor.obtener(sesion).tareas)
    # 4 filas × 4 columnas = 16 celdas.
    monkeypatch.setattr(ajustes, "max_celdas_formato", 15)
    respuesta = cliente.post(f"/api/sesion/{sesion}/limpieza", json=pedir("NOMBRE"))
    assert respuesta.status_code == 400, respuesta.text
    error = respuesta.json()["error"]
    assert error["codigo"] == "DEMASIADAS_CELDAS"
    assert "16 celdas" in error["mensaje"]
    assert "15" in error["mensaje"]
    assert "sólo con los datos" in error["mensaje"]
    assert "TRABAJO_LANZADO" not in apuntes
    assert set(gestor.obtener(sesion).tareas) == antes

    # Justo en el tope, se lanza.
    monkeypatch.setattr(ajustes, "max_celdas_formato", 16)
    limpiar_hasta_el_final(cliente, sesion, pedir("NOMBRE"))
    assert "TRABAJO_LANZADO" in apuntes


def test_el_tope_de_la_copia_cuenta_las_otras_hojas_del_libro(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """openpyxl carga todas las hojas, no sólo la que se leyó (16 celdas): un libro
    con otra hoja grande pasaba el tope y podía agotar la memoria. Ahora se rechaza
    antes de apuntar y de encolar, diciendo que son las otras hojas; y la marca de
    exclusiva también las cuenta."""
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, anadir_hoja_grande(crear_xlsx(tmp_path / "padron.xlsx")))
    assert gestor.obtener(sesion).archivo("a").filas == 4  # se leyó la primera
    apuntes = capturar_apuntes(monkeypatch)
    antes = set(gestor.obtener(sesion).tareas)
    monkeypatch.setattr(ajustes, "max_celdas_formato", 1_000)  # la otra: 4 000 celdas
    respuesta = cliente.post(f"/api/sesion/{sesion}/limpieza", json=pedir("NOMBRE"))
    assert respuesta.status_code == 400, respuesta.text
    error = respuesta.json()["error"]
    assert error["codigo"] == "DEMASIADAS_CELDAS"
    assert "otras hojas muy grandes" in error["mensaje"]
    assert "Quite del libro las hojas que no necesite" in error["mensaje"]
    assert "sólo con los datos" in error["mensaje"]
    assert "TRABAJO_LANZADO" not in apuntes
    assert set(gestor.obtener(sesion).tareas) == antes

    # Por debajo del tope, se lanza; la marca de exclusiva ve el libro entero.
    marcas = capturar_exclusivas(monkeypatch)
    monkeypatch.setattr(ajustes, "max_celdas_formato", 2_000_000)
    monkeypatch.setattr(ajustes, "celdas_exclusiva_openpyxl", 1_000)
    limpiar_hasta_el_final(cliente, sesion, pedir("NOMBRE"))
    assert marcas[-1]["exclusiva"] is True
    assert marcas[-1]["cifra"] > 4_000


def test_solo_datos_por_encima_del_tope_sale_un_xlsx_de_datos(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion = con_xlsx(cliente, tmp_path)
    marcas = capturar_exclusivas(monkeypatch)
    monkeypatch.setattr(ajustes, "max_celdas_formato", 1)
    monkeypatch.setattr(ajustes, "celdas_exclusiva_openpyxl", 0)
    tarea = limpiar_hasta_el_final(
        cliente, sesion, {**pedir("NOMBRE", "CIUDAD"), "formato": "datos"}
    )
    # Sin openpyxl: nunca exclusiva.
    assert marcas[-1]["exclusiva"] is False
    datos = cliente.get(f"/api/sesion/{sesion}/limpieza/{tarea}/resultado").json()
    # Otro nombre que el de la copia con formato: quien baje los dos los distingue.
    assert datos["nombre_archivo"] == "padron_limpio_datos.xlsx"
    archivo = cliente.get(f"/api/sesion/{sesion}/descargas/{datos['id_descarga']}")
    assert "padron_limpio_datos.xlsx" in archivo.headers["content-disposition"]
    hoja = load_workbook(io.BytesIO(archivo.content)).worksheets[0]
    valores = [[celda.value for celda in fila] for fila in hoja.iter_rows(min_row=1)]
    assert valores[0] == CABECERA
    assert valores[1][0] == "juan pérez"
    assert valores[1][3] == "León"
    assert valores[2][1] == 41
    # Sin el formato del original: la cabecera no lleva su relleno.
    assert not hoja["A1"].fill.fgColor.rgb.endswith("1F4E79")
    # El escape de fórmulas: «=A2» sale como texto, no como fórmula.
    assert valores[4][0] != "=A2"
    assert "=A2" in str(valores[4][0])
    assert hoja["A5"].data_type != "f"


def test_formato_de_limpieza_validado(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_xlsx(cliente, tmp_path)
    respuesta = cliente.post(
        f"/api/sesion/{sesion}/limpieza", json={**pedir("NOMBRE"), "formato": "otro"}
    )
    assert respuesta.status_code == 422, respuesta.text
    assert respuesta.json()["error"]["codigo"] == "DATOS_INVALIDOS"
    assert "formato" in respuesta.json()["error"]["detalle"]

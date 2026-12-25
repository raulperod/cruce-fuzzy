"""Pruebas de la API de extremo a extremo."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from config import ajustes
from errores import ResultadoCaducado
from main import app
from servicios.sesiones import gestor
from servicios.tareas import ESTADO_COMPLETADO, ESTADO_EJECUTANDO, ESTADO_ERROR, Tarea
from tests.ayudantes_salida import (
    capturar_en_cola,
    capturar_pesos,
    esperar_descarga,
    generar_con_error,
    generar_descarga,
    lanzar_descarga,
)
from tests.conftest import crear_xlsx, escribir_csv

FILAS_A = [
    ["NOMBRE", "CLAVE"],
    ["José Pérez Muñoz", "007"],
    ["María González", "042"],
    ["Luis Ramírez", "100"],
]
FILAS_B = [
    ["NOMBRE", "EXPEDIENTE"],
    ["JOSE PEREZ MUNOZ", "EXP-1"],
    ["MARIA GONZALES", "EXP-2"],
]


@pytest.fixture
def cliente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    # Con monkeypatch: al terminar, la raíz vuelve a la de antes y no se queda
    # apuntando a la carpeta temporal de esta prueba, ya borrada.
    monkeypatch.setattr(gestor, "raiz", tmp_path / "sesiones")
    with TestClient(app) as instancia:
        yield instancia


@pytest.fixture
def archivos(tmp_path: Path) -> tuple[Path, Path]:
    origen_a = escribir_csv(tmp_path / "padron.csv", FILAS_A)
    origen_b = crear_xlsx(tmp_path / "bajas.xlsx", {"Bajas": FILAS_B, "Otra": [["X"], ["1"]]})
    return origen_a, origen_b


def crear_sesion(cliente: TestClient) -> str:
    respuesta = cliente.post("/api/sesion")
    assert respuesta.status_code == 201
    return str(respuesta.json()["identificador"])


def subir(cliente: TestClient, sesion: str, ranura: str, ruta: Path, **datos: str) -> Any:
    with ruta.open("rb") as fichero:
        return cliente.post(
            f"/api/sesion/{sesion}/archivos/{ranura}",
            files={"archivo": (ruta.name, fichero)},
            data=datos,
        )


def esperar_cruce(cliente: TestClient, sesion: str, tarea: str) -> dict[str, Any]:
    for _ in range(200):
        datos = cliente.get(f"/api/sesion/{sesion}/cruce/{tarea}/progreso").json()
        if datos["estado"] in ("completado", "error"):
            return dict(datos)
        time.sleep(0.05)
    raise AssertionError("el cruce no terminó a tiempo")


def cruzar(cliente: TestClient, sesion: str, **extra: Any) -> str:
    cuerpo = {"columna_a": "NOMBRE", "columna_b": "NOMBRE", "umbral": 80} | extra
    respuesta = cliente.post(f"/api/sesion/{sesion}/cruce", json=cuerpo)
    assert respuesta.status_code == 202, respuesta.text
    tarea = str(respuesta.json()["id_tarea"])
    assert esperar_cruce(cliente, sesion, tarea)["estado"] == "completado"
    return tarea


# --- Generales --------------------------------------------------------------


def test_salud(cliente: TestClient) -> None:
    datos = cliente.get("/api/salud").json()
    assert datos["estado"] == "correcto"
    assert datos["version"] == ajustes.version


def test_catalogo_de_algoritmos(cliente: TestClient) -> None:
    datos = cliente.get("/api/algoritmos").json()
    assert {fila["nombre"] for fila in datos} == {
        "ratio",
        "partial_ratio",
        "token_sort_ratio",
        "token_set_ratio",
        "WRatio",
    }
    assert all(fila["descripcion"] for fila in datos)


# --- Sesiones ---------------------------------------------------------------


def test_sesion_inexistente(cliente: TestClient) -> None:
    respuesta = cliente.get("/api/sesion/" + "a" * 43 + "/archivos/a")
    assert respuesta.status_code == 404
    assert respuesta.json()["error"]["codigo"] == "SESION_NO_ENCONTRADA"


@pytest.mark.parametrize(
    ("identificador", "estado", "codigo"),
    [
        # El cliente resuelve «..» antes de enviar: llega /api/archivos/a, que no existe.
        ("..", 404, "RECURSO_NO_ENCONTRADO"),
        # Llega a la ruta y no cumple PATRON_ID: lo mismo que una sesión que no existe.
        ("corto", 404, "SESION_NO_ENCONTRADA"),
        # Se decodifica a «../..»: ya no encaja con ninguna ruta.
        ("%2e%2e%2f%2e%2e", 404, "RECURSO_NO_ENCONTRADO"),
        # Pasa del max_length=64 de la ruta: lo rechaza la validación antes de buscar.
        ("a" * 100, 422, "DATOS_INVALIDOS"),
    ],
)
def test_identificador_malicioso(
    cliente: TestClient, identificador: str, estado: int, codigo: str
) -> None:
    respuesta = cliente.get(f"/api/sesion/{identificador}/archivos/a")
    assert respuesta.status_code == estado
    assert respuesta.json()["error"]["codigo"] == codigo


def test_los_errores_no_se_almacenan(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Ni el navegador ni un intermediario deben guardar una respuesta de error."""
    respuestas = [
        cliente.get("/api/sesion/" + "a" * 43 + "/archivos/a"),  # ErrorAplicacion
        cliente.get("/api/sesion/" + "a" * 100 + "/archivos/a"),  # validación
        cliente.get("/api/no-existe"),  # 404 del framework
        cliente.put("/api/sesion"),  # 405 del framework
    ]

    def roto(*_: object) -> object:
        raise RuntimeError("fallo inesperado de prueba")

    monkeypatch.setattr(gestor, "crear", roto)
    with caplog.at_level(logging.CRITICAL), TestClient(app, raise_server_exceptions=False) as otro:
        inesperado = otro.post("/api/sesion")
    assert inesperado.status_code == 500
    assert inesperado.json()["error"]["codigo"] == "ERROR_INTERNO"
    respuestas.append(inesperado)
    assert [r.status_code for r in respuestas] == [404, 422, 404, 405, 500]
    for respuesta in respuestas:
        assert respuesta.headers["cache-control"] == "no-store", respuesta.status_code


def test_eliminar_sesion(cliente: TestClient, archivos: tuple[Path, Path]) -> None:
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, "a", archivos[0])
    directorio = gestor.obtener(sesion).directorio

    assert cliente.delete(f"/api/sesion/{sesion}").status_code == 204
    assert not directorio.exists()
    assert cliente.get(f"/api/sesion/{sesion}/archivos/a").status_code == 404


def test_una_persona_no_ocupa_todas_las_sesiones(
    sin_usuarios: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con el control activado, cada persona tiene su tope de sesiones: al pasarlo,
    429 con su propio código, y las demás siguen pudiendo abrir las suyas."""
    from servicios import acceso
    from tests.conftest import CLAVE_ANA, CLAVE_BETO, entrar

    usuarios, _ = acceso.almacenes()
    usuarios.crear("admin", "Quien administra", "administrador", "clave-de-admin-1", False)
    usuarios.crear("ana", "Ana López", "usuario", CLAVE_ANA, False)
    usuarios.crear("beto", "Beto Ruiz", "usuario", CLAVE_BETO, False)
    monkeypatch.setattr(gestor, "max_por_persona", 2)

    entrar(sin_usuarios, "ana", CLAVE_ANA)
    assert sin_usuarios.post("/api/sesion").status_code == 201
    assert sin_usuarios.post("/api/sesion").status_code == 201
    tercera = sin_usuarios.post("/api/sesion")
    assert tercera.status_code == 429
    error = tercera.json()["error"]
    assert error["codigo"] == "DEMASIADAS_SESIONES_PROPIAS"
    assert "máximo por persona" in error["mensaje"]

    with TestClient(app) as otro:
        entrar(otro, "beto", CLAVE_BETO)
        assert otro.post("/api/sesion").status_code == 201


def test_sin_control_no_hay_tope_por_persona(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Apagado, cada sesión es su propio dueño: sólo cuenta el tope de todos."""
    monkeypatch.setattr(gestor, "max_por_persona", 1)
    for _ in range(3):
        assert cliente.post("/api/sesion").status_code == 201


# --- Carga de archivos ------------------------------------------------------


def test_subir_csv(cliente: TestClient, archivos: tuple[Path, Path]) -> None:
    sesion = crear_sesion(cliente)
    respuesta = subir(cliente, sesion, "a", archivos[0])

    assert respuesta.status_code == 200, respuesta.text
    datos = respuesta.json()
    assert datos["formato"] == "csv"
    assert datos["filas"] == 3
    assert datos["codificacion"] == "utf-8"
    assert datos["delimitador"] == ","
    assert [columna["nombre"] for columna in datos["columnas"]] == ["NOMBRE", "CLAVE"]
    assert datos["vista_previa"]["filas"][0] == ["José Pérez Muñoz", "007"]
    assert datos["nombre_mostrado"] == "padron.csv"


@pytest.mark.parametrize("que_falla", ["parquet", "original"])
def test_si_no_se_puede_poner_el_archivo_la_ranura_sigue_como_estaba(
    cliente: TestClient,
    archivos: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    que_falla: str,
) -> None:
    """Publicar mueve dos archivos (el Parquet y el original): si falla uno, no queda
    mezcla (los datos de uno con el original de otro), ni restos de la subida, y se
    responde con un error en español."""
    import rutas.archivos as rutas_archivos

    sesion = crear_sesion(cliente)
    assert subir(cliente, sesion, "a", archivos[0]).status_code == 200
    carpeta = gestor.raiz / sesion
    antes = {r.name: r.read_bytes() for r in carpeta.iterdir() if r.is_file()}
    otro = escribir_csv(tmp_path / "otro.csv", [["X", "Y"], ["1", "2"]])
    original = rutas_archivos.os.replace

    def falla(origen: Any, destino: Any) -> None:
        nombre = Path(destino).name
        es_parquet = nombre.endswith(".parquet")
        if nombre.startswith("a.") and es_parquet == (que_falla == "parquet"):
            raise OSError(28, "No space left on device")
        original(origen, destino)

    monkeypatch.setattr(rutas_archivos.os, "replace", falla)
    respuesta = subir(cliente, sesion, "a", otro)
    monkeypatch.setattr(rutas_archivos.os, "replace", original)
    assert respuesta.status_code == 500, respuesta.text
    error = respuesta.json()["error"]
    assert error["codigo"] == "ARCHIVO_NO_GUARDADO"
    assert "no se pudo guardar" in error["mensaje"].lower()
    despues = {r.name: r.read_bytes() for r in carpeta.iterdir() if r.is_file()}
    assert despues == antes
    datos = cliente.get(f"/api/sesion/{sesion}/archivos/a").json()
    assert datos["nombre_mostrado"] == "padron.csv"
    perfil = cliente.get(f"/api/sesion/{sesion}/archivos/a/perfil", params={"columna": "CLAVE"})
    assert perfil.status_code == 200


def test_dos_publicaciones_a_la_vez_no_mezclan_los_archivos(
    cliente: TestClient,
    archivos: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Publicar va en un hilo: dos subidas a la misma ranura a la vez (dos pestañas, un
    doble clic) no pueden intercalarse. Sin cerrojo, el hilo 1 ponía su Parquet, el 2
    el suyo y su original, y el 1 su original y su descripción: datos de un archivo
    con el original y la descripción del otro, y un original huérfano."""
    import threading

    import rutas.archivos as rutas_archivos
    from servicios.lectura_archivos import leer_parquet

    sesion_id = crear_sesion(cliente)
    sesion = gestor.obtener(sesion_id)
    csv = escribir_csv(tmp_path / "uno.csv", [["UNO"], ["1"]])
    xlsx = crear_xlsx(tmp_path / "dos.xlsx", {"Hoja": [["DOS"], ["2"]]})
    infos = []
    for nombre, origen in (("p1", csv), ("p2", xlsx)):
        destino = sesion.ruta_origen(nombre, origen.suffix)
        destino.write_bytes(origen.read_bytes())
        infos.append(
            rutas_archivos.procesar_archivo(
                sesion, nombre, origen.suffix, origen.name, origen.stat().st_size, None, False
            )
        )

    original = rutas_archivos.os.replace
    segundo_hecho = threading.Event()

    def replace(origen: Any, destino: Any) -> None:
        original(origen, destino)
        # El hilo 1, tras poner su Parquet, deja paso al 2 (como mucho 1 s).
        if Path(origen).name == "p1.parquet":
            segundo_hecho.wait(1.0)

    monkeypatch.setattr(rutas_archivos.os, "replace", replace)
    primero = threading.Thread(target=rutas_archivos.publicar_archivo, args=(sesion, infos[0], "a"))
    primero.start()
    time.sleep(0.1)
    rutas_archivos.publicar_archivo(sesion, infos[1], "a")
    segundo_hecho.set()
    primero.join()

    ganador = sesion.archivos["a"]
    columna = ganador.columnas[0]["nombre"]
    assert leer_parquet(sesion.ruta_parquet("a")).columns == [columna]
    originales = sorted(r.name for r in sesion.directorio.glob("a.*") if r.suffix != ".parquet")
    assert originales == [f"a{ganador.extension}"]


def test_un_doble_fallo_al_publicar_vacia_la_ranura(
    cliente: TestClient,
    archivos: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No se pudo poner el original nuevo ni devolver el Parquet de antes: antes quedaba
    el Parquet de un archivo con el original y la descripción del otro. Ahora la ranura
    se vacía y el mensaje pide volver a subirlo."""
    import rutas.archivos as rutas_archivos

    sesion = crear_sesion(cliente)
    assert subir(cliente, sesion, "a", archivos[0]).status_code == 200
    otro = escribir_csv(tmp_path / "otro.csv", [["X", "Y"], ["1", "2"]])
    original = rutas_archivos.os.replace

    def falla(origen: Any, destino: Any) -> None:
        nombre_destino, nombre_origen = Path(destino).name, Path(origen).name
        original_nuevo = nombre_destino.startswith("a.") and not nombre_destino.endswith(".parquet")
        if original_nuevo or nombre_origen.startswith("publicando_"):
            raise OSError(28, "No space left on device")
        original(origen, destino)

    monkeypatch.setattr(rutas_archivos.os, "replace", falla)
    respuesta = subir(cliente, sesion, "a", otro)
    monkeypatch.setattr(rutas_archivos.os, "replace", original)
    assert respuesta.status_code == 500, respuesta.text
    error = respuesta.json()["error"]
    assert error["codigo"] == "ARCHIVO_NO_GUARDADO"
    assert "vuelva a subirlo" in error["mensaje"].lower()
    assert "sigue como estaba" not in error["mensaje"]
    trabajo = gestor.obtener(sesion)
    assert "a" not in trabajo.archivos
    assert [r.name for r in trabajo.directorio.iterdir()] == []
    assert cliente.get(f"/api/sesion/{sesion}/archivos/a").status_code == 404


def test_cambiar_de_hoja_y_una_subida_a_la_vez_no_mezclan(
    cliente: TestClient,
    archivos: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cambiar de hoja reescribe el Parquet de la ranura: intercalado con una subida
    dejaba los datos de la hoja vieja con la descripción del archivo nuevo."""
    import threading

    import rutas.archivos as rutas_archivos
    from servicios.lectura_archivos import leer_parquet

    sesion_id = crear_sesion(cliente)
    assert subir(cliente, sesion_id, "b", archivos[1]).status_code == 200
    sesion = gestor.obtener(sesion_id)
    nuevo = crear_xlsx(
        tmp_path / "nuevo.xlsx", {"Bajas": [["NUEVA"], ["1"]], "Otra": [["OTRA_NUEVA"], ["2"]]}
    )
    destino = sesion.ruta_origen("p1", ".xlsx")
    destino.write_bytes(nuevo.read_bytes())
    info = rutas_archivos.procesar_archivo(
        sesion, "p1", ".xlsx", "nuevo.xlsx", nuevo.stat().st_size, None, False
    )
    original = rutas_archivos.os.replace
    sigue = threading.Event()

    def replace(origen: Any, destino_real: Any) -> None:
        original(origen, destino_real)
        if Path(origen).name == "p1.parquet":
            sigue.wait(1.0)

    monkeypatch.setattr(rutas_archivos.os, "replace", replace)
    hilo = threading.Thread(target=rutas_archivos.publicar_archivo, args=(sesion, info, "b"))
    hilo.start()
    time.sleep(0.1)
    hoja = cliente.post(f"/api/sesion/{sesion_id}/archivos/b/hoja", json={"hoja": "Otra"})
    sigue.set()
    hilo.join()
    assert hoja.status_code == 200, hoja.text
    descrita = sesion.archivos["b"]
    columnas = [columna["nombre"] for columna in descrita.columnas]
    assert leer_parquet(sesion.ruta_parquet("b")).columns == columnas


def test_publicar_sin_enlaces_duros_copia_fuera_del_bucle_de_eventos(
    cliente: TestClient,
    archivos: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sin enlaces duros, publicar copia el Parquet de antes (puede ser grande): esa
    copia no puede hacerse en el hilo del bucle de eventos, que atiende a todos."""
    import asyncio

    import rutas.archivos as rutas_archivos

    sesion = crear_sesion(cliente)
    assert subir(cliente, sesion, "a", archivos[0]).status_code == 200
    original = rutas_archivos.shutil.copy2
    en_el_bucle: list[bool] = []

    def sin_enlace(*args: Any, **kwargs: Any) -> None:
        raise OSError(1, "Operation not permitted")

    def copia(origen: Any, destino: Any) -> Any:
        try:
            asyncio.get_running_loop()
            en_el_bucle.append(True)
        except RuntimeError:
            en_el_bucle.append(False)
        return original(origen, destino)

    monkeypatch.setattr(rutas_archivos.os, "link", sin_enlace)
    monkeypatch.setattr(rutas_archivos.shutil, "copy2", copia)
    otro = escribir_csv(tmp_path / "otro.csv", [["X", "Y"], ["1", "2"]])
    respuesta = subir(cliente, sesion, "a", otro)
    assert respuesta.status_code == 200, respuesta.text
    assert en_el_bucle == [False]
    assert cliente.get(f"/api/sesion/{sesion}/archivos/a").json()["nombre_mostrado"] == "otro.csv"


def test_subir_excel_y_cambiar_de_hoja(cliente: TestClient, archivos: tuple[Path, Path]) -> None:
    sesion = crear_sesion(cliente)
    datos = subir(cliente, sesion, "b", archivos[1]).json()
    assert datos["hojas"] == ["Bajas", "Otra"]
    assert datos["hoja_activa"] == "Bajas"

    otra = cliente.post(f"/api/sesion/{sesion}/archivos/b/hoja", json={"hoja": "Otra"}).json()
    assert otra["hoja_activa"] == "Otra"
    assert [columna["nombre"] for columna in otra["columnas"]] == ["X"]

    inexistente = cliente.post(f"/api/sesion/{sesion}/archivos/b/hoja", json={"hoja": "Nada"})
    assert inexistente.status_code == 400
    assert inexistente.json()["error"]["codigo"] == "HOJA_INEXISTENTE"


def test_extension_no_permitida(cliente: TestClient, tmp_path: Path) -> None:
    ruta = tmp_path / "datos.txt"
    ruta.write_text("NOMBRE,CLAVE\nAna,1\n", encoding="utf-8")
    sesion = crear_sesion(cliente)

    respuesta = subir(cliente, sesion, "a", ruta)
    assert respuesta.status_code == 415
    assert respuesta.json()["error"]["codigo"] == "FORMATO_NO_SOPORTADO"


def test_contenido_que_no_corresponde_a_la_extension(
    cliente: TestClient, archivos: tuple[Path, Path], tmp_path: Path
) -> None:
    disfrazado = tmp_path / "disfrazado.csv"
    disfrazado.write_bytes(archivos[1].read_bytes())
    sesion = crear_sesion(cliente)

    respuesta = subir(cliente, sesion, "a", disfrazado)
    assert respuesta.status_code == 415
    assert "no corresponde a su extensión" in respuesta.json()["error"]["mensaje"]


def test_limite_de_tamano(
    cliente: TestClient, archivos: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "tamano_maximo_mb", 0)
    sesion = crear_sesion(cliente)

    respuesta = subir(cliente, sesion, "a", archivos[0])
    assert respuesta.status_code == 413
    assert respuesta.json()["error"]["codigo"] == "ARCHIVO_DEMASIADO_GRANDE"
    # Lo escrito a medias no se queda en el disco.
    assert not (gestor.obtener(sesion).directorio / "a.csv").exists()


def test_archivo_vacio(cliente: TestClient, tmp_path: Path) -> None:
    ruta = tmp_path / "vacio.csv"
    ruta.write_bytes(b"")
    sesion = crear_sesion(cliente)

    respuesta = subir(cliente, sesion, "a", ruta)
    assert respuesta.status_code == 400
    assert respuesta.json()["error"]["codigo"] == "ARCHIVO_VACIO"


def _csv_ancho(ruta: Path, columnas: int) -> Path:
    return escribir_csv(ruta, [[f"c{n}" for n in range(columnas)], ["1"] * columnas])


def test_csv_con_demasiadas_columnas(cliente: TestClient, tmp_path: Path) -> None:
    sesion = crear_sesion(cliente)
    respuesta = subir(
        cliente, sesion, "a", _csv_ancho(tmp_path / "ancho.csv", ajustes.max_columnas_archivo + 1)
    )
    assert respuesta.status_code == 400
    error = respuesta.json()["error"]
    assert error["codigo"] == "DEMASIADAS_COLUMNAS"
    assert "16 385 columnas" in error["mensaje"]
    assert "16 384" in error["mensaje"]
    assert gestor.obtener(sesion).archivos == {}
    assert list(gestor.obtener(sesion).directorio.iterdir()) == []


def test_csv_en_el_tope_de_columnas_se_sube(cliente: TestClient, tmp_path: Path) -> None:
    sesion = crear_sesion(cliente)
    respuesta = subir(
        cliente, sesion, "a", _csv_ancho(tmp_path / "ancho.csv", ajustes.max_columnas_archivo)
    )
    assert respuesta.status_code == 200, respuesta.text
    assert len(respuesta.json()["columnas"]) == 16_384


def test_csv_con_la_cabecera_mas_larga_que_la_muestra(cliente: TestClient, tmp_path: Path) -> None:
    """Una cabecera «a,a,a,…» de más de 256 KB: se rechaza sin leer el archivo (antes,
    renombrar sus repetidas ocupaba un hilo del servidor durante horas)."""
    ruta = tmp_path / "a.csv"
    ruta.write_bytes(b",".join([b"a"] * 150_000) + b"\n1\n")
    sesion = crear_sesion(cliente)
    respuesta = subir(cliente, sesion, "a", ruta)
    assert respuesta.status_code == 400
    assert respuesta.json()["error"]["codigo"] == "DEMASIADAS_COLUMNAS"
    assert "256 KB" in respuesta.json()["error"]["mensaje"]


def test_perfil_de_columna(cliente: TestClient, archivos: tuple[Path, Path]) -> None:
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, "a", archivos[0])

    datos = cliente.get(f"/api/sesion/{sesion}/archivos/a/perfil?columna=NOMBRE").json()
    assert datos["unicos"] == 3
    assert datos["vacios"] == 0
    assert "José Pérez Muñoz" in datos["ejemplos"]

    error = cliente.get(f"/api/sesion/{sesion}/archivos/a/perfil?columna=NADA")
    assert error.status_code == 400
    assert error.json()["error"]["codigo"] == "COLUMNA_INEXISTENTE"


# --- Cruce ------------------------------------------------------------------


def test_flujo_completo(cliente: TestClient, archivos: tuple[Path, Path]) -> None:
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, "a", archivos[0])
    subir(cliente, sesion, "b", archivos[1])

    lanzamiento = cliente.post(
        f"/api/sesion/{sesion}/cruce",
        json={"columna_a": "NOMBRE", "columna_b": "NOMBRE", "umbral": 80},
    )
    assert lanzamiento.status_code == 202
    cuerpo = lanzamiento.json()
    assert cuerpo["unicos_a"] == 3
    assert cuerpo["unicos_b"] == 2
    assert cuerpo["aviso"] is None
    tarea = cuerpo["id_tarea"]

    assert esperar_cruce(cliente, sesion, tarea)["porcentaje"] == 100.0

    resumen = cliente.get(f"/api/sesion/{sesion}/cruce/{tarea}/resumen").json()
    assert resumen["filas_a"] == 3
    assert resumen["cruzadas"] == 2
    assert resumen["sin_cruce"] == 1
    assert resumen["porcentaje_cruce"] == pytest.approx(66.67, abs=0.01)
    assert resumen["segundos_total"] >= 0

    previa = cliente.post(
        f"/api/sesion/{sesion}/cruce/{tarea}/vista_previa",
        json={"columnas_a": ["NOMBRE", "CLAVE"], "columnas_b": ["NOMBRE", "EXPEDIENTE"]},
    ).json()
    assert previa["columnas"] == [
        "A_NOMBRE",
        "CLAVE",
        "B_NOMBRE",
        "EXPEDIENTE",
        "PUNTUACION",
        "ESTADO",
        "VALOR_COMPARADO_B",
    ]
    assert previa["total"] == 3
    assert previa["filas"][0][2] == "JOSE PEREZ MUNOZ"
    assert previa["filas"][2][5] == "SIN_CRUCE"

    solo_sin_cruce = cliente.post(
        f"/api/sesion/{sesion}/cruce/{tarea}/vista_previa",
        json={"columnas_a": ["NOMBRE"], "columnas_b": [], "estado": "SIN_CRUCE"},
    ).json()
    assert solo_sin_cruce["total"] == 1
    assert solo_sin_cruce["filas"][0][0] == "Luis Ramírez"

    salida = generar_descarga(
        cliente,
        f"/api/sesion/{sesion}/cruce/{tarea}/salida",
        {"columnas_a": ["NOMBRE"], "columnas_b": ["EXPEDIENTE"], "formato": "xlsx"},
    )
    assert salida["filas"] == 3
    assert salida["nombre_archivo"] == "cruce_padron.xlsx"

    descarga = cliente.get(f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}")
    assert descarga.status_code == 200
    assert descarga.content[:4] == b"PK\x03\x04"
    assert len(descarga.content) == salida["bytes"]

    # El archivo se borra al servirlo: hay que volver a generarlo.
    assert cliente.get(f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}").status_code == 404


def test_salida_csv_solo_sin_cruce(cliente: TestClient, archivos: tuple[Path, Path]) -> None:
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, "a", archivos[0])
    subir(cliente, sesion, "b", archivos[1])
    tarea = cruzar(cliente, sesion)

    salida = generar_descarga(
        cliente,
        f"/api/sesion/{sesion}/cruce/{tarea}/salida",
        {"columnas_a": ["NOMBRE"], "formato": "csv", "solo_sin_cruce": True},
    )
    assert salida["filas"] == 1
    assert salida["nombre_archivo"] == "cruce_padron_sin_cruce.csv"

    contenido = cliente.get(f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}").content
    texto = contenido.decode("utf-8-sig")
    assert "Luis Ramírez" in texto
    assert "SIN_CRUCE" in texto


# --- La salida se genera en segundo plano (Cloudflare corta a los 100 s) -----


def _cruce_listo(cliente: TestClient, archivos: tuple[Path, Path]) -> tuple[str, str, str]:
    """Una sesión con el cruce terminado: la sesión, el cruce y la dirección de su salida."""
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, "a", archivos[0])
    subir(cliente, sesion, "b", archivos[1])
    tarea = cruzar(cliente, sesion)
    return sesion, tarea, f"/api/sesion/{sesion}/cruce/{tarea}/salida"


def test_la_salida_se_genera_en_segundo_plano(
    cliente: TestClient, archivos: tuple[Path, Path]
) -> None:
    sesion, _, url = _cruce_listo(cliente, archivos)
    id_generacion = lanzar_descarga(cliente, url, {"columnas_a": ["NOMBRE"], "formato": "csv"})
    progreso = esperar_descarga(cliente, url, id_generacion)
    assert progreso["estado"] == "completado"
    assert progreso["fase"] == "terminado"
    resultado = cliente.get(f"{url}/{id_generacion}/resultado").json()
    assert resultado["id_descarga"] == id_generacion
    assert resultado["nombre_archivo"] == "cruce_padron.csv"
    assert resultado["filas"] == 3
    archivo = cliente.get(f"/api/sesion/{sesion}/descargas/{id_generacion}")
    assert archivo.status_code == 200
    assert len(archivo.content) == resultado["bytes"]
    # Ya descargado y borrado: el resultado lo dice en vez de ofrecer una descarga muerta.
    otra = cliente.get(f"{url}/{id_generacion}/resultado")
    assert otra.status_code == 404
    assert "Vuelva a generar" in otra.json()["error"]["mensaje"]


def test_el_resultado_antes_de_terminar_responde_como_la_copia_marcada(
    cliente: TestClient, archivos: tuple[Path, Path]
) -> None:
    sesion, _, url = _cruce_listo(cliente, archivos)
    trabajo = gestor.obtener(sesion)
    trabajo.tareas["enmarcha"] = Tarea(identificador="enmarcha", estado=ESTADO_EJECUTANDO)
    trabajo.generaciones["enmarcha"] = "cruzar"  # una generación de la salida del cruce
    respuesta = cliente.get(f"{url}/enmarcha/resultado")
    assert respuesta.status_code == 409
    assert respuesta.json()["error"]["codigo"] == "CRUCE_EN_CURSO"
    assert cliente.get(f"{url}/enmarcha/progreso").json()["estado"] == ESTADO_EJECUTANDO


def test_los_ids_de_otra_clase_de_tarea_no_dan_un_error_interno(
    cliente: TestClient, archivos: tuple[Path, Path]
) -> None:
    sesion, tarea, url = _cruce_listo(cliente, archivos)
    assert cliente.get(f"{url}/{tarea}/resultado").status_code == 404
    id_generacion = lanzar_descarga(cliente, url, {"columnas_a": ["NOMBRE"]})
    esperar_descarga(cliente, url, id_generacion)
    resumen = cliente.get(f"/api/sesion/{sesion}/cruce/{id_generacion}/resumen")
    assert resumen.status_code == 404
    salida = cliente.post(f"/api/sesion/{sesion}/cruce/{id_generacion}/salida", json={})
    assert salida.status_code == 404


# Las cinco descargas generadas: su ``progreso`` y su ``resultado``.
_GENERACIONES = [
    "cruce/{tarea}/salida",
    "duplicados/{tarea}/salida",
    "union/{tarea}/salida",
    "comparacion/{tarea}/informe",
    "consolidacion/descarga",
]


@pytest.mark.parametrize("generacion", _GENERACIONES)
@pytest.mark.parametrize("estado", [ESTADO_EJECUTANDO, ESTADO_ERROR, ESTADO_COMPLETADO])
def test_el_id_de_otra_clase_de_tarea_no_es_una_generacion(
    cliente: TestClient, archivos: tuple[Path, Path], generacion: str, estado: str
) -> None:
    """El id de un cruce (en marcha, con error o terminado) no es el de una generación:
    su progreso y su resultado dan el mismo 404 que un id inexistente, no el estado ni
    el error del cruce."""
    sesion, tarea, _ = _cruce_listo(cliente, archivos)
    gestor.obtener(sesion).tareas["ajena"] = Tarea(
        identificador="ajena",
        estado=estado,
        codigo_error="DEMASIADAS_FILAS" if estado == ESTADO_ERROR else None,
        mensaje_error="Demasiadas filas." if estado == ESTADO_ERROR else None,
    )
    url = f"/api/sesion/{sesion}/" + generacion.format(tarea=tarea)
    for id_ajeno in ("ajena", tarea, "inexistente"):
        for final in ("progreso", "resultado"):
            respuesta = cliente.get(f"{url}/{id_ajeno}/{final}")
            assert respuesta.status_code == 404, (id_ajeno, final, respuesta.text)
            assert respuesta.json()["error"]["codigo"] == "RECURSO_NO_ENCONTRADO"


def test_una_generacion_de_otro_trabajo_no_vale_en_esta(
    cliente: TestClient, archivos: tuple[Path, Path]
) -> None:
    """La generación de la salida del cruce no se sigue por la dirección de otro trabajo."""
    sesion, tarea, url = _cruce_listo(cliente, archivos)
    id_generacion = lanzar_descarga(cliente, url, {"columnas_a": ["NOMBRE"]})
    assert esperar_descarga(cliente, url, id_generacion)["estado"] == "completado"
    otra = f"/api/sesion/{sesion}/union/{tarea}/salida/{id_generacion}"
    assert cliente.get(f"{otra}/progreso").status_code == 404
    assert cliente.get(f"{otra}/resultado").status_code == 404


def test_el_error_de_una_generacion_conserva_su_detalle(
    cliente: TestClient, archivos: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pedir el resultado de una generación fallida da su error con el código, el
    mensaje y también el ``detalle`` (antes se perdía)."""
    import rutas.salida as rutas_salida
    from errores import DemasiadasFilas

    def falla(*args: Any, **kwargs: Any) -> None:
        raise DemasiadasFilas("Demasiadas filas para Excel.", detalle="Máximo: 1048575 filas.")

    monkeypatch.setattr(rutas_salida, "escribir", falla)
    _, _, url = _cruce_listo(cliente, archivos)
    progreso = generar_con_error(cliente, url, {"columnas_a": ["NOMBRE"]})
    assert progreso["codigo_error"] == "DEMASIADAS_FILAS"
    error = progreso["resultado"].json()["error"]
    assert error == {
        "codigo": "DEMASIADAS_FILAS",
        "mensaje": "Demasiadas filas para Excel.",
        "detalle": "Máximo: 1048575 filas.",
    }


def _generada(cliente: TestClient, url: str, formato: str = "csv") -> str:
    """Lanza la salida del cruce, espera a que termine y devuelve su id (sin pedirla)."""
    id_generacion = lanzar_descarga(cliente, url, {"columnas_a": ["NOMBRE"], "formato": formato})
    assert esperar_descarga(cliente, url, id_generacion)["estado"] == "completado"
    return id_generacion


def test_el_barrido_borra_las_descargas_generadas_que_nadie_pidio(
    cliente: TestClient, archivos: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tras recargar la página o «Dejar de esperar», nadie pide el archivo generado: el
    barrido lo borra pasados ``minutos_conservar_generado`` desde que terminó, no
    antes, y nunca uno que se está entregando."""
    import rutas.salida as rutas_salida
    from rutas.generacion import barrer_generados

    monkeypatch.setattr(ajustes, "minutos_conservar_generado", 10)
    sesion, _, url = _cruce_listo(cliente, archivos)
    trabajo = gestor.obtener(sesion)
    huerfana = _generada(cliente, url)
    # Otro trabajo de la sesión (así la siguiente no descarta a la primera).
    trabajo.generaciones[huerfana] = "otro"
    entregandose = _generada(cliente, url)
    assert cliente.get(f"{url}/{entregandose}/resultado").status_code == 200
    archivo_huerfana = trabajo.tareas[huerfana].resultado.ruta
    archivo_entregandose = trabajo.tareas[entregandose].resultado.ruta

    # La descarga, mientras se entrega, queda marcada.
    original = rutas_salida.EntregaUnaVez
    marcada: list[bool] = []

    def respuesta(*args: Any, **kwargs: Any) -> Any:
        marcada.append(trabajo.descargas[entregandose].sirviendo)
        return original(*args, **kwargs)

    monkeypatch.setattr(rutas_salida, "EntregaUnaVez", respuesta)
    # Antes de los diez minutos no se toca nada.
    assert barrer_generados(gestor, ahora=time.time() + 9 * 60) == 0
    assert archivo_huerfana.exists() and archivo_entregandose.exists()
    # Se está entregando: el barrido de después no la borra; a la que nadie pidió, sí.
    trabajo.descargas[entregandose].sirviendo = True
    assert barrer_generados(gestor, ahora=time.time() + 11 * 60) == 1
    assert not archivo_huerfana.exists()
    assert archivo_entregandose.exists()
    trabajo.descargas[entregandose].sirviendo = False
    assert cliente.get(f"/api/sesion/{sesion}/descargas/{entregandose}").status_code == 200
    assert marcada == [True]
    # La que se borró lo dice al pedirla.
    trabajo.generaciones[huerfana] = "cruzar"
    otra = cliente.get(f"{url}/{huerfana}/resultado")
    assert otra.status_code == 404
    assert "Vuelva a generar" in otra.json()["error"]["mensaje"]


def test_el_barrido_periodico_pasa_por_las_descargas_generadas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    import main

    llamadas: list[object] = []
    monkeypatch.setattr(main, "barrer_generados", lambda g: llamadas.append(g) or 0)
    asyncio.run(main._barrer_una_vez())
    assert llamadas == [gestor]


def test_el_barrido_olvida_las_generaciones_ya_sin_archivo(
    cliente: TestClient, archivos: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """``Sesion.generaciones`` no crece sin fin: una generación servida, borrada o
    fallida se olvida (con su tarea) en la pasada del barrido siguiente a quedarse sin
    archivo; hasta entonces su resultado todavía dice que se vuelva a generar."""
    import rutas.salida as rutas_salida
    from rutas.generacion import barrer_generados

    monkeypatch.setattr(ajustes, "minutos_conservar_generado", 10)
    sesion, _, url = _cruce_listo(cliente, archivos)
    trabajo = gestor.obtener(sesion)
    servida = _generada(cliente, url)
    assert cliente.get(f"{url}/{servida}/resultado").status_code == 200
    assert cliente.get(f"/api/sesion/{sesion}/descargas/{servida}").status_code == 200
    trabajo.generaciones[servida] = "otro"  # que la siguiente no la descarte
    huerfana = _generada(cliente, url)
    trabajo.generaciones[huerfana] = "otro"

    def falla(*args: Any, **kwargs: Any) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(rutas_salida, "escribir", falla)
    fallida = lanzar_descarga(cliente, url, {"columnas_a": ["NOMBRE"]})
    assert esperar_descarga(cliente, url, fallida)["estado"] == "error"

    luego = time.time() + 11 * 60
    assert barrer_generados(gestor, ahora=luego) == 1  # la huérfana
    assert set(trabajo.generaciones) == {huerfana}
    assert servida not in trabajo.tareas and fallida not in trabajo.tareas
    trabajo.generaciones[huerfana] = "cruzar"
    assert "Vuelva a generar" in cliente.get(f"{url}/{huerfana}/resultado").text
    assert barrer_generados(gestor, ahora=luego) == 0
    assert trabajo.generaciones == {}
    assert huerfana not in trabajo.tareas


@pytest.mark.parametrize("estado", ["pendiente", "ejecutando"])
def test_lanzar_otra_generacion_no_toca_la_anterior_en_cola_o_en_marcha(
    cliente: TestClient, archivos: tuple[Path, Path], estado: str
) -> None:
    """La interfaz deja lanzar «Descargar y terminar» (cabecera) con la descarga del paso
    todavía en cola o generándose: cancelarla la haría fallar ante quien la espera.
    Sigue su curso; si nadie la recoge, la borra el barrido."""
    sesion, _, url = _cruce_listo(cliente, archivos)
    trabajo = gestor.obtener(sesion)
    anterior = "anterior"
    trabajo.tareas[anterior] = Tarea(identificador=anterior, estado=estado)
    trabajo.generaciones[anterior] = "cruzar"
    otra = lanzar_descarga(cliente, url, {"columnas_a": ["NOMBRE"]})
    assert trabajo.tareas[anterior].cancelada is False
    assert trabajo.generaciones[anterior] == "cruzar"
    assert esperar_descarga(cliente, url, otra)["estado"] == "completado"


def test_lanzar_otra_generacion_borra_la_anterior_sin_pedir(
    cliente: TestClient, archivos: tuple[Path, Path]
) -> None:
    """La siguiente generación del mismo trabajo en la sesión borra la anterior que nadie
    recogió en ``SEGUNDOS_PARA_RECOGER``; una recién terminada (quien la sigue la recoge
    en el próximo sondeo) o la que se está entregando, no."""
    from rutas.generacion import SEGUNDOS_PARA_RECOGER

    sesion, _, url = _cruce_listo(cliente, archivos)
    trabajo = gestor.obtener(sesion)
    primera = _generada(cliente, url)
    archivo_primera = trabajo.tareas[primera].resultado.ruta
    # Recién terminada: alguien puede estar a punto de recogerla.
    reciente = _generada(cliente, url, "xlsx")
    assert archivo_primera.exists()
    assert trabajo.tareas[reciente].resultado.ruta.exists()
    for identificador in (primera, reciente):
        trabajo.tareas[identificador].terminada = time.time() - SEGUNDOS_PARA_RECOGER - 1
    segunda = _generada(cliente, url, "xlsx")
    assert not archivo_primera.exists()
    assert cliente.get(f"{url}/{primera}/resultado").status_code == 404
    # La segunda, ya pedida y entregándose, sobrevive a una tercera.
    assert cliente.get(f"{url}/{segunda}/resultado").status_code == 200
    trabajo.descargas[segunda].sirviendo = True
    trabajo.tareas[segunda].terminada = time.time() - SEGUNDOS_PARA_RECOGER - 1
    archivo_segunda = trabajo.tareas[segunda].resultado.ruta
    tercera = _generada(cliente, url)
    assert archivo_segunda.exists()
    assert trabajo.tareas[tercera].resultado.ruta.exists()


@pytest.mark.parametrize("corte", ["red", "parada"])
def test_una_entrega_que_se_corta_a_mitad_borra_el_archivo(
    cliente: TestClient, archivos: tuple[Path, Path], corte: str
) -> None:
    """Si el envío falla a mitad (la red, el disco) o el servidor se para mientras se
    entrega, la tarea de fondo de Starlette no se ejecuta: el archivo y su marca de
    «entregándose» se quedaban hasta que caducaba la sesión."""
    import asyncio

    import rutas.salida as rutas_salida
    from rutas.dependencias import Apuntador

    sesion, _, url = _cruce_listo(cliente, archivos)
    id_generacion = _generada(cliente, url)
    assert cliente.get(f"{url}/{id_generacion}/resultado").status_code == 200
    trabajo = gestor.obtener(sesion)
    ruta = trabajo.descargas[id_generacion].ruta
    respuesta = rutas_salida.descargar(trabajo, Apuntador("ana", ""), id_generacion)
    assert trabajo.descargas[id_generacion].sirviendo is True

    pedida = False

    async def recibir() -> dict[str, Any]:
        # Como uvicorn: la petición una vez y, después, esperar a una desconexión que
        # aquí no llega. Starlette (desde la 1.x) escucha ``receive`` mientras envía;
        # un ``recibir`` que contestara al instante lo dejaba girando sin fin.
        nonlocal pedida
        if pedida:
            await asyncio.Event().wait()
        pedida = True
        return {"type": "http.request", "body": b"", "more_body": False}

    enviando = asyncio.Event()

    async def enviar(mensaje: dict[str, Any]) -> None:
        if mensaje["type"] == "http.response.body":
            if corte == "red":
                raise OSError(32, "Broken pipe")
            # La parada: el servidor cancela la entrega mientras envía.
            enviando.set()
            await asyncio.Event().wait()

    alcance = {"type": "http", "method": "GET", "headers": [], "extensions": {}}

    async def entregar() -> None:
        tarea = asyncio.create_task(respuesta(alcance, recibir, enviar))
        if corte == "parada":
            await enviando.wait()
            tarea.cancel()
        await tarea

    esperado = OSError if corte == "red" else asyncio.CancelledError
    with pytest.raises(esperado):
        asyncio.run(entregar())
    assert not ruta.exists()
    assert id_generacion not in trabajo.descargas


def test_la_salida_se_detiene_si_los_archivos_cambiaron_en_cola(
    cliente: TestClient,
    archivos: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    sesion, _, url = _cruce_listo(cliente, archivos)
    capturado = capturar_en_cola(monkeypatch)
    lanzar_descarga(cliente, url, {"columnas_a": ["NOMBRE"]})
    subir(cliente, sesion, "a", escribir_csv(tmp_path / "otro.csv", FILAS_A[:2]))
    with pytest.raises(ResultadoCaducado, match="vuelva a cruzar"):
        capturado["trabajo"](lambda *_: None)
    assert list(gestor.obtener(sesion).directorio.glob("resultado_*")) == []


def test_cruce_sin_haber_subido_los_dos_archivos(
    cliente: TestClient, archivos: tuple[Path, Path]
) -> None:
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, "a", archivos[0])

    respuesta = cliente.post(
        f"/api/sesion/{sesion}/cruce", json={"columna_a": "NOMBRE", "columna_b": "NOMBRE"}
    )
    assert respuesta.status_code == 404
    assert respuesta.json()["error"]["codigo"] == "RECURSO_NO_ENCONTRADO"


def test_columna_inexistente_al_cruzar(cliente: TestClient, archivos: tuple[Path, Path]) -> None:
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, "a", archivos[0])
    subir(cliente, sesion, "b", archivos[1])

    respuesta = cliente.post(
        f"/api/sesion/{sesion}/cruce", json={"columna_a": "NADA", "columna_b": "NOMBRE"}
    )
    assert respuesta.status_code == 400
    assert respuesta.json()["error"]["codigo"] == "COLUMNA_INEXISTENTE"


@pytest.mark.parametrize(
    "cuerpo",
    [
        {"columna_a": "NOMBRE", "columna_b": "NOMBRE", "umbral": 150},
        {"columna_a": "NOMBRE", "columna_b": "NOMBRE", "algoritmo": "inventado"},
        {"columna_a": "", "columna_b": "NOMBRE"},
        {"columna_b": "NOMBRE"},
    ],
)
def test_configuracion_invalida(
    cliente: TestClient, archivos: tuple[Path, Path], cuerpo: dict[str, Any]
) -> None:
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, "a", archivos[0])
    subir(cliente, sesion, "b", archivos[1])

    respuesta = cliente.post(f"/api/sesion/{sesion}/cruce", json=cuerpo)
    assert respuesta.status_code == 422
    assert respuesta.json()["error"]["codigo"] == "DATOS_INVALIDOS"


def test_resumen_de_un_cruce_en_marcha(cliente: TestClient, archivos: tuple[Path, Path]) -> None:
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, "a", archivos[0])
    interna = gestor.obtener(sesion)
    interna.tareas["enmarcha"] = Tarea(identificador="enmarcha", estado=ESTADO_EJECUTANDO)

    respuesta = cliente.get(f"/api/sesion/{sesion}/cruce/enmarcha/resumen")
    assert respuesta.status_code == 409
    assert respuesta.json()["error"]["codigo"] == "CRUCE_EN_CURSO"


def test_vista_previa_ayuda_a_juzgar_el_cruce(
    cliente: TestClient, archivos: tuple[Path, Path]
) -> None:
    """La fila sin cruce trae lo más parecido que había en B, con su puntuación."""
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, "a", archivos[0])
    subir(cliente, sesion, "b", archivos[1])
    tarea = cruzar(cliente, sesion)

    previa = cliente.post(
        f"/api/sesion/{sesion}/cruce/{tarea}/vista_previa",
        json={"columnas_a": ["NOMBRE"], "columnas_b": [], "estado": "SIN_CRUCE"},
    ).json()
    assert previa["umbral"] == 80
    assert len(previa["detalles"]) == len(previa["filas"]) == 1
    detalle = previa["detalles"][0]
    assert detalle["candidato"] in ("JOSE PEREZ MUNOZ", "MARIA GONZALES")
    assert 0 <= detalle["puntuacion_candidato"] < 80
    assert detalle["repetido"] is False


def test_filtro_de_cruces_dudosos(cliente: TestClient, archivos: tuple[Path, Path]) -> None:
    """Dudosos: cruzados por menos de 10 puntos sobre el umbral, de menos a más."""
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, "a", archivos[0])
    subir(cliente, sesion, "b", archivos[1])
    tarea = cruzar(cliente, sesion, umbral=90)

    previa = cliente.post(
        f"/api/sesion/{sesion}/cruce/{tarea}/vista_previa",
        json={"columnas_a": ["NOMBRE"], "columnas_b": [], "estado": "DUDOSO"},
    ).json()
    # José Pérez es idéntico tras normalizar (100); María González/Gonzales no.
    assert previa["total"] == 1
    assert previa["filas"][0][0] == "María González"
    assert 90 <= int(previa["filas"][0][1]) < 100

    # Y el resumen ya trae cuántas son, para mostrarlo sin abrir el filtro.
    resumen = cliente.get(f"/api/sesion/{sesion}/cruce/{tarea}/resumen").json()
    assert resumen["dudosas"] == 1


def test_se_senalan_los_cruces_repetidos(cliente: TestClient, tmp_path: Path) -> None:
    sesion = crear_sesion(cliente)
    subir(
        cliente,
        sesion,
        "a",
        escribir_csv(tmp_path / "a.csv", [["NOMBRE"], ["Ana Ruiz"], ["ana ruiz"], ["Pedro Gil"]]),
    )
    subir(
        cliente,
        sesion,
        "b",
        escribir_csv(tmp_path / "b.csv", [["NOMBRE"], ["ANA RUIZ"], ["PEDRO GIL"]]),
    )
    tarea = cruzar(cliente, sesion)

    previa = cliente.post(
        f"/api/sesion/{sesion}/cruce/{tarea}/vista_previa",
        json={"columnas_a": ["NOMBRE"], "columnas_b": []},
    ).json()
    assert [detalle["repetido"] for detalle in previa["detalles"]] == [True, True, False]


def test_cancelar_un_cruce_en_marcha(
    cliente: TestClient, archivos: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    def cruce_lento(*_: Any, progreso: Any, **__: Any) -> None:
        for hecho in range(500):
            progreso("comparando", hecho, 500)
            time.sleep(0.01)

    monkeypatch.setattr("rutas.cruce.ejecutar_cruce", cruce_lento)
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, "a", archivos[0])
    subir(cliente, sesion, "b", archivos[1])
    tarea = cliente.post(
        f"/api/sesion/{sesion}/cruce",
        json={"columna_a": "NOMBRE", "columna_b": "NOMBRE", "umbral": 80},
    ).json()["id_tarea"]

    assert cliente.delete(f"/api/sesion/{sesion}/cruce/{tarea}").status_code == 204
    final = esperar_cruce(cliente, sesion, tarea)
    assert final["estado"] == "error"
    assert final["codigo_error"] == "TAREA_CANCELADA"


def test_tarea_inexistente(cliente: TestClient) -> None:
    sesion = crear_sesion(cliente)
    respuesta = cliente.get(f"/api/sesion/{sesion}/cruce/noexiste/progreso")
    assert respuesta.status_code == 404


# --- Seguridad --------------------------------------------------------------


def test_los_registros_no_contienen_datos(
    cliente: TestClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    secreto = "VALORSECRETO123"  # gitleaks:allow (un dato de mentira)
    ruta = escribir_csv(tmp_path / "confidencial.csv", [["NOMBRE"], [secreto], ["Otro"]])
    sesion = crear_sesion(cliente)

    with caplog.at_level(logging.DEBUG, logger="cruce_fuzzy"):
        subir(cliente, sesion, "a", ruta)
        subir(cliente, sesion, "b", ruta)
        cruzar(cliente, sesion)

    assert secreto not in caplog.text
    assert "filas" in caplog.text  # sí se registran los metadatos


def test_los_errores_no_filtran_rutas_del_servidor(cliente: TestClient, tmp_path: Path) -> None:
    """Un .xls dañado hace que calamine devuelva la ruta interna completa.

    Esa ruta contiene el identificador de la sesión, que es la credencial de
    acceso: no puede salir en la respuesta. (Un .xlsx dañado se rechaza antes de
    llegar al lector, y tampoco puede llevarla.)
    """
    roto = tmp_path / "roto.xls"
    roto.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"basura sin estructura" * 20)
    zip_roto = tmp_path / "roto.xlsx"
    zip_roto.write_bytes(b"PK\x03\x04" + b"basura sin estructura" * 20)
    sesion = crear_sesion(cliente)

    respuesta = subir(cliente, sesion, "a", zip_roto)
    assert respuesta.status_code == 400
    assert sesion not in respuesta.text
    assert "cruce_fuzzy" not in respuesta.text

    respuesta = subir(cliente, sesion, "a", roto)
    assert respuesta.status_code == 400
    assert sesion not in respuesta.text

    detalle = respuesta.json()["error"]["detalle"] or ""
    assert "<ruta>" in detalle  # la ruta original sí venía en el error de calamine
    assert not re.search(r"[A-Za-z]:\\", detalle)
    assert "cruce_fuzzy" not in detalle


def test_registro_de_accesos_sin_identificadores(
    cliente: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    from main import DepurarIdentificadores

    sesion = crear_sesion(cliente)
    evento = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/1.1" %d', None, None
    )
    evento.args = ("127.0.0.1:1", "GET", f"/api/sesion/{sesion}/archivos/a", 200)
    DepurarIdentificadores().filter(evento)

    assert sesion not in str(evento.args)
    assert "/sesion/<id>/archivos/a" in str(evento.args)


def test_registro_de_accesos_sin_valores_de_la_consulta() -> None:
    """``.../perfil?columna=...`` dejaba el nombre de una columna del usuario en el registro."""
    from main import DepurarIdentificadores

    sesion = "s" * 43
    evento = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/1.1" %d', None, None
    )
    evento.args = (
        "127.0.0.1:1",
        "GET",
        f"/api/sesion/{sesion}/archivos/a/perfil?columna=CURP%20DEL%20TITULAR&otra=1",
        200,
    )
    DepurarIdentificadores().filter(evento)

    texto = evento.getMessage()
    assert "CURP" not in texto and "TITULAR" not in texto
    assert "/sesion/<id>/archivos/a/perfil?columna=<…>&otra=<…>" in texto


def test_tope_de_sesiones_en_la_api(cliente: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gestor, "max_sesiones", 1)
    crear_sesion(cliente)

    respuesta = cliente.post("/api/sesion")
    assert respuesta.status_code == 503
    cuerpo = respuesta.json()["error"]
    assert cuerpo["codigo"] == "DEMASIADAS_SESIONES"
    assert "inténtelo de nuevo" in cuerpo["mensaje"]


def test_el_barrido_olvida_tambien_las_generaciones_canceladas(
    cliente: TestClient, archivos: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Una generación cancelada en cola no llega a tener archivo y, con el único hilo
    ocupado, puede seguir «pendiente» mucho tiempo: el barrido la olvidaba sólo al
    terminar. Ahora la olvida pasados ``minutos_conservar_generado`` desde que se lanzó,
    como a las que ya no tienen archivo; una en cola sin cancelar se queda."""
    from rutas.generacion import barrer_generados

    monkeypatch.setattr(ajustes, "minutos_conservar_generado", 10)
    sesion, _, _ = _cruce_listo(cliente, archivos)
    trabajo = gestor.obtener(sesion)
    for identificador, cancelada in (("cancelada", True), ("en_cola", False)):
        trabajo.tareas[identificador] = Tarea(
            identificador=identificador, estado="pendiente", cancelada=cancelada
        )
        trabajo.generaciones[identificador] = "cruzar"
    assert barrer_generados(gestor, ahora=time.time() + 9 * 60) == 0
    assert set(trabajo.generaciones) == {"cancelada", "en_cola"}
    assert barrer_generados(gestor, ahora=time.time() + 11 * 60) == 0
    assert set(trabajo.generaciones) == {"en_cola"}
    assert "cancelada" not in trabajo.tareas and "en_cola" in trabajo.tareas


# --- El peso: en qué cola espera cada trabajo (spec de las dos colas, §4) ------


def test_el_cruce_pequeno_es_ligero_y_por_encima_del_umbral_pesado(
    cliente: TestClient, archivos: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    pesos = capturar_pesos(monkeypatch)
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, "a", archivos[0])
    subir(cliente, sesion, "b", archivos[1])
    cruzar(cliente, sesion)
    # 3 únicos de A × 2 de B.
    assert pesos[-1] == {"etiqueta": "cruce", "peso": "ligero", "cifra": 6}

    monkeypatch.setattr(ajustes, "ligero_max_comparaciones", 6)
    cruzar(cliente, sesion)
    assert pesos[-1] == {"etiqueta": "cruce", "peso": "pesado", "cifra": 6}


def test_la_salida_del_cruce_csv_es_ligera_y_xlsx_segun_sus_celdas(
    cliente: TestClient, archivos: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, url = _cruce_listo(cliente, archivos)
    pesos = capturar_pesos(monkeypatch)
    # 3 filas × (NOMBRE de A, EXPEDIENTE de B y las 3 del resultado).
    cuerpo = {"columnas_a": ["NOMBRE"], "columnas_b": ["EXPEDIENTE"]}
    generar_descarga(cliente, url, cuerpo | {"formato": "xlsx"})
    assert pesos[-1]["peso"] == "ligero"
    assert pesos[-1]["cifra"] == 15

    monkeypatch.setattr(ajustes, "ligero_max_celdas_xlsx", 15)
    generar_descarga(cliente, url, cuerpo | {"formato": "xlsx"})
    assert pesos[-1]["peso"] == "pesado"
    generar_descarga(cliente, url, cuerpo | {"formato": "csv"})
    assert pesos[-1]["peso"] == "ligero"

    # Sólo las sin cruce: 1 fila.
    monkeypatch.setattr(ajustes, "ligero_max_celdas_xlsx", 6)
    generar_descarga(cliente, url, cuerpo | {"formato": "xlsx", "solo_sin_cruce": True})
    assert pesos[-1] == {"etiqueta": "descarga de cruzar", "peso": "ligero", "cifra": 5}


def test_el_cruce_usa_su_parte_de_los_nucleos(
    cliente: TestClient, archivos: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """La ruta pasa al motor los núcleos que tocan con los pesados en marcha (spec §5.2)."""
    import os

    import servicios.cruce_fuzzy as modulo
    from servicios.tareas import registro_tareas

    recibidos: list[int] = []
    cdist_original = modulo.process.cdist

    def cdist_que_anota(*argumentos: Any, **nombrados: Any) -> Any:
        recibidos.append(int(nombrados["workers"]))
        return cdist_original(*argumentos, **nombrados)

    monkeypatch.setattr(modulo.process, "cdist", cdist_que_anota)
    monkeypatch.setattr(registro_tareas, "pesados_en_marcha", lambda: 2)
    sesion = crear_sesion(cliente)
    assert subir(cliente, sesion, "a", archivos[0]).status_code == 200
    assert subir(cliente, sesion, "b", archivos[1]).status_code == 200
    cruzar(cliente, sesion)
    assert recibidos
    assert set(recibidos) == {max(1, (os.cpu_count() or 1) // 2)}


def test_la_vista_previa_no_prepara_b_en_cada_pagina(
    cliente: TestClient,
    archivos: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """El mejor candidato de las filas sin cruce compara con todo B: prepararlo en cada
    página era la mitad de su tiempo. Se prepara una vez y se guarda con el resultado,
    atado al archivo de B: si se vuelve a subir, se prepara de nuevo con el nuevo."""
    from rutas import salida

    preparados: list[int] = []
    original = salida.preparar_candidatos_b

    def contar(serie_b: Any, config: Any) -> Any:
        preparados.append(len(serie_b))
        return original(serie_b, config)

    monkeypatch.setattr(salida, "preparar_candidatos_b", contar)
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, "a", archivos[0])
    subir(cliente, sesion, "b", archivos[1])
    tarea = cruzar(cliente, sesion)
    pedir = {"columnas_a": ["NOMBRE"], "columnas_b": [], "estado": "SIN_CRUCE"}
    url = f"/api/sesion/{sesion}/cruce/{tarea}/vista_previa"

    primera = cliente.post(url, json=pedir).json()["detalles"][0]
    segunda = cliente.post(url, json=pedir).json()["detalles"][0]
    assert primera == segunda
    assert len(preparados) == 1

    otra_b = escribir_csv(tmp_path / "otra_b.csv", [["NOMBRE"], ["ZACARIAS OTRO NOMBRE"]])
    subir(cliente, sesion, "b", otra_b)
    respuesta = cliente.post(url, json=pedir)
    assert respuesta.status_code == 200
    # Con el B nuevo, el candidato sale del B nuevo, no del guardado.
    assert respuesta.json()["detalles"][0]["candidato"] == "ZACARIAS OTRO NOMBRE"
    assert len(preparados) == 2


# --- La columna exacta ---------------------------------------------------------

HOMONIMOS_A = [
    ["NOMBRE", "NACIMIENTO"],
    ["Juan Pérez López", "05/03/1980"],
    ["Juan Pérez López", "01/01/1990"],
    ["Ana Ruiz", ""],
]
HOMONIMOS_B = [
    ["NOMBRE", "FECHA"],
    ["JUAN PEREZ LOPEZ", "1990-01-01"],
    ["JUAN PERES LOPEZ", "1980-03-05"],
    ["ANA RUIZ", "1975-07-07"],
]
EXACTA = {"columna_exacta_a": "NACIMIENTO", "columna_exacta_b": "FECHA"}


def con_homonimos(cliente: TestClient, tmp_path: Path) -> str:
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, "a", escribir_csv(tmp_path / "ha.csv", HOMONIMOS_A))
    subir(cliente, sesion, "b", escribir_csv(tmp_path / "hb.csv", HOMONIMOS_B))
    return sesion


def test_cruce_con_columna_exacta(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_homonimos(cliente, tmp_path)
    tarea = cruzar(cliente, sesion, **EXACTA)
    resumen = cliente.get(f"/api/sesion/{sesion}/cruce/{tarea}/resumen").json()
    assert resumen["cruzadas"] == 2
    assert (resumen["sin_exacta_a"], resumen["sin_exacta_b"]) == (1, 0)

    previa = cliente.post(
        f"/api/sesion/{sesion}/cruce/{tarea}/vista_previa",
        json={"columnas_a": ["NACIMIENTO"], "columnas_b": ["FECHA"]},
    ).json()
    assert [fila[:2] for fila in previa["filas"]] == [
        ["05/03/1980", "1980-03-05"],
        ["01/01/1990", "1990-01-01"],
        [None, None],
    ]


@pytest.mark.parametrize(
    ("extra", "codigo", "mensaje"),
    [
        (
            {"columna_exacta_a": "NACIMIENTO"},
            "CONFIGURACION_INVALIDA",
            "Elija la columna que debe coincidir exacta en los dos archivos, o en ninguno.",
        ),
        (
            {"columna_exacta_a": "NACIMIENTO", "columna_exacta_b": "NOMBRE"},
            "CONFIGURACION_INVALIDA",
            "La columna que debe coincidir exacta tiene que ser distinta de la que se compara "
            "en el Archivo B.",
        ),
        (
            {"columna_a": "NACIMIENTO", "columna_b": "FECHA"}
            | {"columna_exacta_a": "NOMBRE", "columna_exacta_b": "NOMBRE"},
            "CONFIGURACION_INVALIDA",
            "Las columnas «NOMBRE» y «NOMBRE» no tienen ningún valor en común, así que no habría "
            "ningún cruce. Revise que sean las que quería o quítelas.",
        ),
        (
            {"columna_exacta_a": "NACIMIENTO", "columna_exacta_b": "NO EXISTE"},
            "COLUMNA_INEXISTENTE",
            "La columna 'NO EXISTE' no existe en el Archivo B.",
        ),
    ],
)
def test_columna_exacta_que_no_vale(
    cliente: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    extra: dict[str, str],
    codigo: str,
    mensaje: str,
) -> None:
    pesos = capturar_pesos(monkeypatch)
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, "a", escribir_csv(tmp_path / "ha.csv", HOMONIMOS_A))
    otros = [HOMONIMOS_B[0], ["LUIS GIL", "1980-03-05"]]
    subir(cliente, sesion, "b", escribir_csv(tmp_path / "hb.csv", otros))
    respuesta = cliente.post(
        f"/api/sesion/{sesion}/cruce",
        json={"columna_a": "NOMBRE", "columna_b": "NOMBRE"} | extra,
    )
    assert respuesta.status_code == 400
    assert respuesta.json()["error"]["codigo"] == codigo
    assert respuesta.json()["error"]["mensaje"] == mensaje
    assert pesos == []


def test_la_columna_exacta_decide_la_cola_y_el_tiempo(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pesos = capturar_pesos(monkeypatch)
    sesion = con_homonimos(cliente, tmp_path)
    # Sin exacta serían 2 × 3 = 6 comparaciones; con ella, una por cada fecha en común.
    monkeypatch.setattr(ajustes, "ligero_max_comparaciones", 3)
    cruzar(cliente, sesion)
    assert pesos[-1] == {"etiqueta": "cruce", "peso": "pesado", "cifra": 6}
    cruzar(cliente, sesion, **EXACTA)
    assert pesos[-1] == {"etiqueta": "cruce", "peso": "ligero", "cifra": 2}


def test_aviso_de_lentitud_con_columna_exacta(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion = con_homonimos(cliente, tmp_path)
    cuerpo = {"columna_a": "NOMBRE", "columna_b": "NOMBRE"} | EXACTA

    def aviso(umbral: int) -> str | None:
        monkeypatch.setattr(ajustes, "umbral_aviso_lentitud", umbral)
        respuesta = cliente.post(f"/api/sesion/{sesion}/cruce", json=cuerpo).json()
        esperar_cruce(cliente, sesion, respuesta["id_tarea"])
        return respuesta["aviso"]  # type: ignore[no-any-return]

    assert aviso(1) == ("El cruce hará 2 comparaciones y puede tardar alrededor de 0 minutos.")
    # Sin exacta, 2 y 3 valores distintos pasarían de 1; el tope es sobre lo que se compara.
    assert aviso(2) is None


def test_los_registros_no_contienen_el_dato_exacto(
    cliente: TestClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG, logger="cruce_fuzzy"):
        sesion = con_homonimos(cliente, tmp_path)
        cruzar(cliente, sesion, **EXACTA)
    assert "cruce encolado" in caplog.text
    for dato in ("1980", "NACIMIENTO", "FECHA"):
        assert dato not in caplog.text


MOTIVOS_A = [
    ["NOMBRE", "NACIMIENTO"],
    ["Juan Pérez López", "05/03/1980"],  # el dato es otro
    ["Ana Ruiz", ""],  # sin dato en A
    ["Luis Gil Soto", "02/02/1992"],  # sin dato en B
    ["Rosa Nava", "07/07/1977"],  # cruza
    ["Rosa Nava", "07/07/1977"],  # con uno a uno, se queda sin pareja
    ["Zacarías Quiñones", "07/07/1977"],  # el nombre no se parece a ninguno
]
MOTIVOS_B = [
    ["NOMBRE", "FECHA"],
    ["JUAN PEREZ LOPEZ", "03/05/1980"],
    ["ANA RUIZ", "01/01/1971"],
    ["LUIS GIL SOTO", ""],
    ["ROSA NAVA", "1977-07-07"],
]


def detalles_de(cliente: TestClient, sesion: str, tarea: str, **extra: Any) -> list[dict[str, Any]]:
    respuesta = cliente.post(
        f"/api/sesion/{sesion}/cruce/{tarea}/vista_previa",
        json={"columnas_a": ["NOMBRE"], "columnas_b": []} | extra,
    )
    assert respuesta.status_code == 200, respuesta.text
    return list(respuesta.json()["detalles"])


def con_motivos(cliente: TestClient, tmp_path: Path) -> str:
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, "a", escribir_csv(tmp_path / "ma.csv", MOTIVOS_A))
    subir(cliente, sesion, "b", escribir_csv(tmp_path / "mb.csv", MOTIVOS_B))
    return sesion


def test_la_vista_previa_dice_por_que_no_cruzo(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_motivos(cliente, tmp_path)
    tarea = cruzar(cliente, sesion, permitir_multiples=False, **EXACTA)
    detalles = detalles_de(cliente, sesion, tarea)
    assert [(d["motivo"], d["exacto_a"], d["exacto_b"]) for d in detalles] == [
        ("exacto_distinto", "05/03/1980", "03/05/1980"),
        ("sin_dato_a", None, None),
        ("sin_dato_b", None, None),
        (None, None, None),
        (None, None, None),
        (None, None, None),
    ]
    assert detalles[4]["candidato"] == "ROSA NAVA"


def test_sin_columna_exacta_no_hay_motivo(cliente: TestClient, tmp_path: Path) -> None:
    sesion = con_motivos(cliente, tmp_path)
    tarea = cruzar(cliente, sesion)
    for detalle in detalles_de(cliente, sesion, tarea):
        assert detalle["motivo"] is detalle["exacto_a"] is detalle["exacto_b"] is None


def test_la_vista_previa_aguanta_un_archivo_sin_la_columna_exacta(
    cliente: TestClient, tmp_path: Path
) -> None:
    """Volver a subir un archivo no borra el resultado: la vista previa sigue, sin motivo."""
    sesion = con_motivos(cliente, tmp_path)
    tarea = cruzar(cliente, sesion, **EXACTA)
    solo_nombre = [[fila[0]] for fila in MOTIVOS_B]
    subir(cliente, sesion, "b", escribir_csv(tmp_path / "otro.csv", solo_nombre))
    detalles = detalles_de(cliente, sesion, tarea)
    assert [d["motivo"] for d in detalles] == [None] * 6
    assert detalles[0]["candidato"] == "JUAN PEREZ LOPEZ"


def test_los_datos_exactos_de_b_se_preparan_una_vez(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rutas import salida

    preparados: list[int] = []
    original = salida.preparar_exactos

    def contar(serie: Any) -> Any:
        preparados.append(len(serie))
        return original(serie)

    monkeypatch.setattr(salida, "preparar_exactos", contar)
    sesion = con_motivos(cliente, tmp_path)
    tarea = cruzar(cliente, sesion, **EXACTA)
    for desplazamiento in (0, 1):
        detalles_de(cliente, sesion, tarea, limite=1, desplazamiento=desplazamiento)
    # Una fila de A en cada página y las 4 de B sólo en la primera.
    assert sorted(preparados) == [1, 1, 4]

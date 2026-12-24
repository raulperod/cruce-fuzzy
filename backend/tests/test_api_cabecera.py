"""La fila de los nombres de las columnas, por la API.

Lo que se comprueba en cada trabajo es lo mismo: la misma tabla con y sin un título encima
da los mismos resultados, y cada número de fila es el que se ve en Excel.
"""

from __future__ import annotations

import io
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from main import app
from servicios.sesiones import gestor
from tests.ayudantes_salida import generar_descarga
from tests.conftest import con_titulo, crear_xlsx
from tests.test_api_duplicados import crear_sesion, subir

TABLA: list[list[Any]] = [
    ["CLAVE", "NOMBRE", "CIUDAD"],
    ["A1", "SECRETO ANA", "Norte"],
    ["A2", "Luis Gil", "Sur"],
    ["A3", "Luis Gil", "Norte"],
]


@pytest.fixture
def cliente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(gestor, "raiz", tmp_path / "sesiones")
    with TestClient(app) as instancia:
        yield instancia


@pytest.fixture
def sesion(cliente: TestClient) -> str:
    return crear_sesion(cliente)


def test_se_elige_otra_fila_y_se_vuelve(
    cliente: TestClient, sesion: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    libro = crear_xlsx(tmp_path / "a.xlsx", {"Otra": [["x"], [1]], "Datos": con_titulo(TABLA)})
    subir(cliente, sesion, libro)
    url = f"/api/sesion/{sesion}/archivos/a"
    assert cliente.get(url).json()["fila_cabecera"] == 1
    info = cliente.post(f"{url}/hoja", json={"hoja": "Datos"}).json()
    assert (info["fila_cabecera"], info["filas"]) == (4, 3)
    assert "fila 4" in info["avisos"][0]
    primeras = cliente.get(f"{url}/primeras-filas").json()
    assert primeras["fila_cabecera"] == 4
    assert primeras["filas"][0] == ["PADRÓN 2026", None, None]
    assert primeras["filas"][3] == TABLA[0]
    # Sólo la fila: la hoja se queda.
    info = cliente.post(f"{url}/hoja", json={"fila_cabecera": 5}).json()
    assert (info["hoja_activa"], info["fila_cabecera"], info["filas"]) == ("Datos", 5, 2)
    assert info["avisos"] == []
    # Una imposible no cambia nada.
    respuesta = cliente.post(f"{url}/hoja", json={"fila_cabecera": 2})
    assert respuesta.status_code == 400
    assert "vacía" in respuesta.json()["error"]["mensaje"]
    assert cliente.get(url).json() == info
    assert "SECRETO" not in caplog.text


@pytest.mark.parametrize("cuerpo", [{}, {"fila_cabecera": 0}, {"fila_cabecera": 31}])
def test_peticiones_que_no_valen(
    cliente: TestClient, sesion: str, tmp_path: Path, cuerpo: dict[str, int]
) -> None:
    subir(cliente, sesion, crear_xlsx(tmp_path / "a.xlsx", {"Datos": TABLA}))
    respuesta = cliente.post(f"/api/sesion/{sesion}/archivos/a/hoja", json=cuerpo)
    assert respuesta.status_code == 422


def test_las_primeras_filas_van_recortadas(
    cliente: TestClient, sesion: str, tmp_path: Path
) -> None:
    filas = [[f"C{n}" for n in range(15)], *[["x" * 100, *["y"] * 14]] * 40]
    subir(cliente, sesion, crear_xlsx(tmp_path / "a.xlsx", {"Datos": filas}))
    primeras = cliente.get(f"/api/sesion/{sesion}/archivos/a/primeras-filas").json()
    assert (len(primeras["filas"]), len(primeras["filas"][0])) == (30, 12)
    assert primeras["columnas_fuera"] == 3
    assert len(primeras["filas"][1][0]) == 60


def test_en_unir_y_en_consolidar(cliente: TestClient, sesion: str, tmp_path: Path) -> None:
    libro = crear_xlsx(tmp_path / "a.xlsx", {"Datos": con_titulo(TABLA)})
    for destino in ("union/archivos", "consolidacion/base"):
        url = f"/api/sesion/{sesion}/{destino}"
        with libro.open("rb") as archivo:
            info = cliente.post(url, files={"archivo": ("a.xlsx", archivo)}).json()
        assert info["fila_cabecera"] == 4
        if destino.startswith("union"):
            url += f"/{info['ranura']}"
        assert cliente.get(f"{url}/primeras-filas").json()["filas"][3] == TABLA[0]
        info = cliente.post(f"{url}/hoja", json={"fila_cabecera": 5}).json()
        assert (info["fila_cabecera"], info["filas"]) == (5, 2)


def test_lo_calculado_antes_de_cambiar_la_fila_caduca(
    cliente: TestClient, sesion: str, tmp_path: Path
) -> None:
    from tests.test_api_revision_archivo import lanzar

    subir(cliente, sesion, crear_xlsx(tmp_path / "a.xlsx", {"Datos": TABLA}))
    columnas = [{"nombre": "CLAVE", "revision": "curp"}]
    url = lanzar(cliente, f"/api/sesion/{sesion}/revision", {"columnas": columnas})
    cliente.post(f"/api/sesion/{sesion}/archivos/a/hoja", json={"fila_cabecera": 2})
    assert cliente.get(f"{url}/resumen").status_code == 409


def test_al_releer_nadie_ve_los_datos_a_medias(
    cliente: TestClient, sesion: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Se escribía encima: quien leía en ese instante, o tras una falla del disco, se
    encontraba un archivo cortado."""
    subir(cliente, sesion, crear_xlsx(tmp_path / "a.xlsx", {"Datos": TABLA}))
    datos = gestor.obtener(sesion).ruta_parquet("a")
    antes = datos.read_bytes()

    def a_medias(marco: Any, ruta: Path) -> None:
        ruta.write_bytes(b"PAR1")
        assert datos.read_bytes() == antes
        raise OSError("sin espacio")

    monkeypatch.setattr("rutas.archivos.guardar_parquet", a_medias)
    respuesta = cliente.post(f"/api/sesion/{sesion}/archivos/a/hoja", json={"fila_cabecera": 2})
    assert respuesta.status_code == 500, respuesta.text
    assert respuesta.json()["error"]["codigo"] == "ARCHIVO_NO_GUARDADO"
    assert datos.read_bytes() == antes
    assert not list(datos.parent.glob("*.nuevo"))
    assert cliente.get(f"/api/sesion/{sesion}/archivos/a").json()["filas"] == 3


# --- Cada trabajo, con y sin título ----------------------------------------------------


def esperar(cliente: TestClient, url: str) -> None:
    """Hasta que termine la tarea de ``url``, bien."""
    for _ in range(300):
        estado = cliente.get(f"{url}/progreso").json()
        if estado["estado"] in ("completado", "error"):
            assert estado["estado"] == "completado", estado
            return
        time.sleep(0.02)
    raise AssertionError("no terminó")


def lanzar(cliente: TestClient, ruta: str, cuerpo: Any) -> str:
    respuesta = cliente.post(ruta, json=cuerpo)
    assert respuesta.status_code == 202, respuesta.text
    url = f"{ruta}/{respuesta.json()['id_tarea']}"
    esperar(cliente, url)
    return url


def bajar(cliente: TestClient, sesion: str, url: str, cuerpo: Any = None) -> bytes:
    generada = generar_descarga(cliente, url, cuerpo)
    return cliente.get(f"/api/sesion/{sesion}/descargas/{generada['id_descarga']}").content


def hojas(contenido: bytes) -> dict[str, list[tuple[Any, ...]]]:
    libro = load_workbook(io.BytesIO(contenido))
    return {hoja.title: list(hoja.iter_rows(values_only=True)) for hoja in libro}


def restar(filas: list[tuple[Any, ...]], columnas: dict[str, int]) -> list[tuple[Any, ...]]:
    """Las filas de una hoja con cada columna de ``columnas`` menos lo que se indica."""
    cabecera = filas[0]
    return [
        cabecera,
        *[
            tuple(
                valor - columnas.get(str(nombre), 0) if isinstance(valor, int) else valor
                for nombre, valor in zip(cabecera, fila, strict=True)
            )
            for fila in filas[1:]
        ],
    ]


def test_cruzar(cliente: TestClient, tmp_path: Path) -> None:
    otra = [["NOMBRE", "EXPEDIENTE", "NOTA"], ["Secreto Ana", "E1", "x"], ["Otra", "E2", "y"]]
    vistas = []
    for arriba in (0, 3):
        sesion = crear_sesion(cliente)
        # Cada lado con su título: el de B, de otra altura.
        for ranura, tabla, encima in (("a", TABLA, arriba), ("b", otra, arriba and 2)):
            ruta = crear_xlsx(tmp_path / f"{ranura}{arriba}.xlsx", {"H": con_titulo(tabla, encima)})
            info = _subir_a(cliente, f"/api/sesion/{sesion}/archivos/{ranura}", ruta)
            assert info["fila_cabecera"] == encima + 1
        cuerpo = {"columna_a": "NOMBRE", "columna_b": "NOMBRE", "umbral": 80}
        url = lanzar(cliente, f"/api/sesion/{sesion}/cruce", cuerpo)
        columnas = {"columnas_a": ["CLAVE", "NOMBRE"], "columnas_b": ["EXPEDIENTE"]}
        contenido = bajar(cliente, sesion, f"{url}/salida", columnas | {"formato": "xlsx"})
        vistas.append(hojas(contenido))
    assert vistas[0] == vistas[1]
    assert "E1" in str(vistas[1])


def test_duplicados(cliente: TestClient, tmp_path: Path) -> None:
    vistas = []
    for arriba in (0, 3):
        sesion = crear_sesion(cliente)
        ruta = crear_xlsx(tmp_path / f"{arriba}.xlsx", {"Datos": con_titulo(TABLA, arriba)})
        subir(cliente, sesion, ruta)
        url = lanzar(cliente, f"/api/sesion/{sesion}/duplicados", {"columna": "NOMBRE"})
        todas = hojas(bajar(cliente, sesion, f"{url}/salida", {"formato": "xlsx"}))
        depurado = hojas(
            bajar(cliente, sesion, f"{url}/salida", {"formato": "xlsx", "filas": "depurado"})
        )
        previa = cliente.post(f"{url}/vista_previa", json={}).json()
        fila = previa["columnas"].index("FILA_ORIGINAL")
        # La fila que propone la regla se dice con el mismo número que la tabla.
        grupo = cliente.post(f"{url}/vista_previa", json={"grupo": 1}).json()
        assert grupo["fila_propuesta"] == arriba + 3
        quitadas = depurado["Quitadas"]
        conservada = quitadas[0].index("SE_CONSERVO")
        assert [int(f[conservada]) - arriba for f in quitadas[1:]] == [3]
        vistas.append(
            (
                [restar(h, {"FILA_ORIGINAL": arriba}) for h in todas.values()],
                [int(f[fila]) - arriba for f in previa["filas"]],
                [f[0] - arriba for f in quitadas[1:]],
                depurado["Resultado"],
            )
        )
    assert vistas[0] == vistas[1]


def test_comparar(cliente: TestClient, tmp_path: Path) -> None:
    from tests.test_api_comparacion import subir as subir_version

    nueva = [TABLA[0], ["A1", "Ana Paz", "Norte"], TABLA[2], ["A9", "Eva", "Sur"]]
    nueva += [["A7", "x", "y"], ["A7", "x", "y"]]
    cuerpo = {"columna_clave_original": "CLAVE", "columna_clave_nueva": "CLAVE"}
    informes = []
    # Cada versión con un título de distinto alto.
    for original, de_la_nueva in ((0, 0), (3, 1)):
        sesion = crear_sesion(cliente)
        for ranura, filas, arriba in (("a", TABLA, original), ("b", nueva, de_la_nueva)):
            ruta = tmp_path / f"{ranura}{arriba}.xlsx"
            crear_xlsx(ruta, {"Datos": con_titulo(filas, arriba)})
            subir_version(cliente, sesion, ranura, ruta)
        url = lanzar(cliente, f"/api/sesion/{sesion}/comparacion", cuerpo)
        menos = {"FILA_ORIGINAL": original, "FILA_NUEVA": de_la_nueva, "FILA": de_la_nueva}
        informe = hojas(bajar(cliente, sesion, f"{url}/informe"))
        assert set(informe) == {"Resumen", "Cambios", "Añadidas", "Quitadas", "Incidencias"}
        previas = []
        for vista in ("cambios", "anadidas", "quitadas"):
            previa = cliente.post(f"{url}/vista_previa", json={"vista": vista}).json()
            numerada = [
                tuple(int(v) if str(n).startswith("FILA_") else v for n, v in par)
                for par in (zip(previa["columnas"], f, strict=True) for f in previa["filas"])
            ]
            previas.append(restar([tuple(previa["columnas"]), *numerada], menos))
        del informe["Resumen"]  # Lleva el nombre de los archivos.
        informes.append(({n: restar(f, menos) for n, f in informe.items()}, previas))
    assert informes[0] == informes[1]


def test_revisar(cliente: TestClient, tmp_path: Path) -> None:
    cuerpo = {
        "columnas": [
            {"nombre": "CLAVE", "revision": "correo"},
            {"nombre": "NOMBRE", "sin_repetir": True},
        ]
    }
    vistas = []
    for arriba in (0, 3):
        sesion = crear_sesion(cliente)
        ruta = crear_xlsx(tmp_path / f"{arriba}.xlsx", {"Datos": con_titulo(TABLA, arriba)})
        subir(cliente, sesion, ruta)
        url = lanzar(cliente, f"/api/sesion/{sesion}/revision", cuerpo)
        lista = cliente.post(f"{url}/problemas", json={}).json()["filas"]
        repetidas = [f for f in lista if f["motivo"] == "repetida"]
        assert [f["texto"][-2:] for f in repetidas] == [f"{4 + arriba}.", f"{3 + arriba}."]
        libro = hojas(bajar(cliente, sesion, f"{url}/salida", {"formato": "lista"}))
        assert [f[0] for f in libro["Problemas"][1:]] == [f["fila"] for f in lista]
        vistas.append([(f["fila"] - arriba, f["columna"], f["valor"]) for f in lista])
    assert vistas[0] == vistas[1]


def descargar_hecho(cliente: TestClient, sesion: str, url: str, id_tarea: str) -> bytes:
    """Lo que dejó una tarea que genera el archivo ella misma."""
    esperar(cliente, f"{url}/{id_tarea}")
    datos = cliente.get(f"{url}/{id_tarea}/resultado").json()
    return cliente.get(f"/api/sesion/{sesion}/descargas/{datos['id_descarga']}").content


def con_y_sin_titulo(cliente: TestClient, tmp_path: Path, filas: list[list[Any]]) -> Any:
    for arriba in (0, 3):
        sesion = crear_sesion(cliente)
        ruta = crear_xlsx(tmp_path / f"{arriba}.xlsx", {"Datos": con_titulo(filas, arriba)})
        subir(cliente, sesion, ruta)
        yield arriba, sesion


def test_limpiar(cliente: TestClient, tmp_path: Path) -> None:
    sucia = [TABLA[0], ["A1", "  ana   paz ", "Norte"], *TABLA[2:]]
    cuerpo = {"columnas": [{"nombre": "NOMBRE"}]}
    limpia = [tuple(TABLA[0]), ("A1", "ana paz", "Norte"), *map(tuple, TABLA[2:])]
    for arriba, sesion in con_y_sin_titulo(cliente, tmp_path, sucia):
        base = f"/api/sesion/{sesion}/limpieza"
        for formato, encima in (("copia", arriba), ("datos", 0)):
            pedido = {**cuerpo, "formato": formato}
            respuesta = cliente.post(base, json=pedido)
            assert respuesta.status_code == 202, respuesta.text
            contenido = descargar_hecho(cliente, sesion, base, respuesta.json()["id_tarea"])
            datos = next(iter(hojas(contenido).values()))
            assert datos[encima:] == limpia
            assert not encima or datos[0] == ("PADRÓN 2026", None, None)


def test_comparar_copia_marcada(cliente: TestClient, tmp_path: Path) -> None:
    from tests.test_api_comparacion import subir as subir_version

    nueva = [TABLA[0], TABLA[1], ["A2", "Luis Gil", "Este"], TABLA[3]]
    cuerpo = {"columna_clave_original": "CLAVE", "columna_clave_nueva": "CLAVE"}
    for arriba in (0, 3):
        sesion = crear_sesion(cliente)
        subir_version(cliente, sesion, "a", crear_xlsx(tmp_path / "a.xlsx", {"Datos": TABLA}))
        libro = crear_xlsx(tmp_path / "b.xlsx", {"Datos": con_titulo(nueva, arriba)})
        subir_version(cliente, sesion, "b", libro)
        base = f"/api/sesion/{sesion}/comparacion"
        url = lanzar(cliente, base, cuerpo)
        marcado = cliente.post(f"{url}/marcado").json()["id_tarea"]
        contenido = descargar_hecho(cliente, sesion, f"{base}/marcado", marcado)
        hoja = load_workbook(io.BytesIO(contenido))["Datos"]
        assert [c.coordinate for f in hoja for c in f if c.comment] == [f"C{3 + arriba}"]


def test_revisar_copia_marcada(cliente: TestClient, tmp_path: Path) -> None:
    cuerpo = {"columnas": [{"nombre": "NOMBRE", "sin_repetir": True}]}
    for arriba, sesion in con_y_sin_titulo(cliente, tmp_path, TABLA):
        url = lanzar(cliente, f"/api/sesion/{sesion}/revision", cuerpo)
        contenido = bajar(cliente, sesion, f"{url}/salida", {"formato": "copia"})
        hoja = load_workbook(io.BytesIO(contenido))["Datos"]
        marcadas = [c.coordinate for f in hoja for c in f if c.comment]
        assert marcadas == [f"B{3 + arriba}", f"B{4 + arriba}"]


REGLAS = {
    "reglas": [
        {"clase": "valores", "columna": "CIUDAD", "tipo": "lista", "valores": ["Norte", "Sur"]}
    ]
}


def test_poner_reglas(cliente: TestClient, tmp_path: Path) -> None:
    from openpyxl.worksheet.datavalidation import DataValidation

    for arriba, sesion in con_y_sin_titulo(cliente, tmp_path, TABLA):
        origen = gestor.obtener(sesion).ruta_origen("a", ".xlsx")
        libro = load_workbook(origen)
        previa = DataValidation(type="list", formula1='"x,y"')
        previa.add(f"C{1 + arriba}")  # Sólo en los nombres: no se sustituye.
        libro["Datos"].add_data_validation(previa)
        libro.save(origen)
        base = f"/api/sesion/{sesion}/reglas"
        assert cliente.post(f"{base}/revisar", json=REGLAS).json()["sustituidas"] == 0
        contenido = bajar(cliente, sesion, f"{base}/generar", REGLAS)
        hoja = load_workbook(io.BytesIO(contenido))["Datos"]
        rangos = {str(v.sqref) for v in hoja.data_validations.dataValidation}
        assert rangos == {f"C{1 + arriba}", f"C{2 + arriba}:C{4 + arriba}"}


def test_poner_reglas_a_un_csv_con_titulo(cliente: TestClient, sesion: str, tmp_path: Path) -> None:
    """Sale un libro sólo con los datos: ahí los nombres están en la fila 1."""
    ruta = tmp_path / "a.csv"
    ruta.write_text("PADRÓN\n\nCLAVE,CIUDAD,CP\nA1,Norte,1\nA2,Sur,2\n", encoding="utf-8")
    subir(cliente, sesion, ruta)
    assert cliente.get(f"/api/sesion/{sesion}/archivos/a").json()["fila_cabecera"] == 3
    contenido = bajar(cliente, sesion, f"/api/sesion/{sesion}/reglas/generar", REGLAS)
    hoja = load_workbook(io.BytesIO(contenido)).worksheets[0]
    assert [str(v.sqref) for v in hoja.data_validations.dataValidation] == ["B2:B3"]


def test_unir(cliente: TestClient, tmp_path: Path) -> None:
    """Cada archivo con su título: los datos seguidos y sólo el título del primero."""
    otra = [["CLAVE", "TURNO", "CIUDAD"], ["B1", "Mañana", "Sur"]]
    for primero, segundo in ((0, 0), (3, 1)):
        sesion = crear_sesion(cliente)
        base = f"/api/sesion/{sesion}/union"
        for nombre, filas, arriba in (("1", TABLA, primero), ("2", otra, segundo)):
            ruta = tmp_path / f"{nombre}.xlsx"
            crear_xlsx(ruta, {"Datos": con_titulo(filas, arriba)})
            with ruta.open("rb") as archivo:
                cliente.post(f"{base}/archivos", files={"archivo": (ruta.name, archivo)})
        url = lanzar(cliente, base, {"con_origen": False})
        esperado = [
            ("CLAVE", "NOMBRE", "CIUDAD", "TURNO"),
            *[(*fila, None) for fila in TABLA[1:]],
            ("B1", None, "Sur", "Mañana"),
        ]
        (datos,) = hojas(bajar(cliente, sesion, f"{url}/salida", {"formato": "xlsx"})).values()
        assert datos == esperado
        id_formato = cliente.post(f"{url}/formato").json()["id_tarea"]
        contenido = descargar_hecho(cliente, sesion, f"{base}/formato", id_formato)
        con_formato = hojas(contenido)["Datos"]
        assert con_formato[primero:] == esperado
        assert not primero or con_formato[0][0] == "PADRÓN 2026"


def test_separar(cliente: TestClient, tmp_path: Path) -> None:
    for arriba in (0, 3):
        sesion = crear_sesion(cliente)
        ruta = crear_xlsx(tmp_path / f"{arriba}.xlsx", {"Datos": con_titulo(TABLA, arriba)})
        base = f"/api/sesion/{sesion}/consolidacion"
        with ruta.open("rb") as archivo:
            cliente.post(f"{base}/base", files={"archivo": (ruta.name, archivo)})
        pedido = {"columnas": ["CIUDAD"], "reglas": REGLAS}
        respuesta = cliente.post(f"{base}/separar", json=pedido)
        assert respuesta.status_code == 202, respuesta.text
        contenido = descargar_hecho(
            cliente, sesion, f"{base}/separar", respuesta.json()["id_tarea"]
        )
        with zipfile.ZipFile(io.BytesIO(contenido)) as paquete:
            libros = [load_workbook(io.BytesIO(paquete.read(n))) for n in paquete.namelist()]
        datos = [list(libro["Datos"].iter_rows(values_only=True)) for libro in libros]
        assert [d[arriba:] for d in datos] == [
            [tuple(TABLA[0]), tuple(TABLA[1]), tuple(TABLA[3])],
            [tuple(TABLA[0]), tuple(TABLA[2])],
        ]
        assert not arriba or all(d[0][0] == "PADRÓN 2026" for d in datos)
        rangos = [str(v.sqref) for v in libros[0]["Datos"].data_validations.dataValidation]
        assert rangos == [f"C{2 + arriba}:C{3 + arriba}"]


def test_limpiar_un_csv(cliente: TestClient, sesion: str, tmp_path: Path) -> None:
    ruta = tmp_path / "a.csv"
    ruta.write_bytes("PADRÓN\r\n\r\nCLAVE,NOMBRE,CP\r\nA1, ana  paz ,1\r\n".encode("cp1252"))
    subir(cliente, sesion, ruta)
    base = f"/api/sesion/{sesion}/limpieza"
    respuesta = cliente.post(base, json={"columnas": [{"nombre": "NOMBRE"}]})
    assert respuesta.status_code == 202, respuesta.text
    contenido = descargar_hecho(cliente, sesion, base, respuesta.json()["id_tarea"])
    assert contenido.decode("cp1252") == "PADRÓN\r\n\r\nCLAVE,NOMBRE,CP\r\nA1,ana paz,1\r\n"


# --- Dibujos que la copia no conserva ----------------------------------------------------

AVISO = "Este libro tiene dibujos que la copia no conserva."


def con_dibujo(ruta: Path, *, se_conserva: bool) -> Path:
    """Un libro con título y un logotipo; dañado, si no se tiene que conservar."""
    from tests.test_imagenes import cambiar, con_imagenes, imagen

    con_imagenes(ruta, B1=imagen())
    if not se_conserva:
        cambiar(ruta, "xl/media/image1.png", lambda _: b"x")
    return ruta


@pytest.mark.parametrize("se_conserva", [True, False])
def test_se_avisa_de_los_dibujos_que_se_pierden(
    cliente: TestClient, sesion: str, tmp_path: Path, se_conserva: bool
) -> None:
    from tests.test_api_comparacion import subir as subir_version

    ruta = con_dibujo(tmp_path / "a.xlsx", se_conserva=se_conserva)
    esperado = None if se_conserva else AVISO
    base = f"/api/sesion/{sesion}"
    subir(cliente, sesion, ruta)
    subir_version(cliente, sesion, "b", ruta)
    for destino in ("consolidacion/base", "union/archivos", "union/archivos"):
        with ruta.open("rb") as archivo:
            cliente.post(f"{base}/{destino}", files={"archivo": (ruta.name, archivo)})
    avisos = {}

    def al_terminar(nombre: str, url: str, id_tarea: str) -> None:
        esperar(cliente, f"{url}/{id_tarea}")
        avisos[nombre] = cliente.get(f"{url}/{id_tarea}/resultado").json()["aviso"]

    for formato in ("copia", "datos"):
        pedido = {"columnas": [{"nombre": "ESTATUS"}], "formato": formato}
        lanzada = cliente.post(f"{base}/limpieza", json=pedido).json()["id_tarea"]
        al_terminar(f"limpiar {formato}", f"{base}/limpieza", lanzada)
    claves = {"columna_clave_original": "RESPONSABLE", "columna_clave_nueva": "RESPONSABLE"}
    url = lanzar(cliente, f"{base}/comparacion", claves)
    marcado = cliente.post(f"{url}/marcado").json()["id_tarea"]
    al_terminar("comparar", f"{base}/comparacion/marcado", marcado)
    revision = {"columnas": [{"nombre": "RESPONSABLE", "obligatoria": True}]}
    url = lanzar(cliente, f"{base}/revision", revision)
    for formato in ("copia", "lista"):
        salida = generar_descarga(cliente, f"{url}/salida", {"formato": formato})
        avisos[f"revisar {formato}"] = salida["aviso"]
    reglas = {
        "reglas": [{"clase": "valores", "columna": "AREA", "tipo": "lista", "valores": ["SUR"]}]
    }
    avisos["reglas"] = generar_descarga(cliente, f"{base}/reglas/generar", reglas)["aviso"]
    url = lanzar(cliente, f"{base}/union", {})
    unido = cliente.post(f"{url}/formato").json()["id_tarea"]
    al_terminar("unir", f"{base}/union/formato", unido)
    separado = cliente.post(f"{base}/consolidacion/separar", json={"columnas": ["AREA"]}).json()
    al_terminar("separar", f"{base}/consolidacion/separar", separado["id_tarea"])

    solo_datos = {"limpiar datos", "revisar lista"}
    assert avisos == {nombre: None if nombre in solo_datos else esperado for nombre in avisos}
    assert len(avisos) == 8


# --- Consolidar --------------------------------------------------------------------------


def _subir_a(cliente: TestClient, url: str, ruta: Path) -> Any:
    with ruta.open("rb") as archivo:
        respuesta = cliente.post(url, files={"archivo": (ruta.name, archivo)})
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()


INFORME = {
    "columna_clave_base": "CLAVE",
    "columna_clave_aportacion": "CLAVE",
    "parejas": [{"destino": "CIUDAD", "origen": "CIUDAD"}],
}


def test_consolidar_una_ronda_entera(cliente: TestClient, sesion: str, tmp_path: Path) -> None:
    """Separar un base con título, llenar lo separado, devolverlo, aplicar y deshacer."""
    from tests.test_escritura_cabecera import encima
    from tests.test_escritura_cabecera import libro as libro_con_titulo

    ruta = libro_con_titulo(tmp_path / "base.xlsx", 3)
    antes = encima(load_workbook(ruta)["Datos"])
    url = f"/api/sesion/{sesion}/consolidacion"
    assert _subir_a(cliente, f"{url}/base", ruta)["fila_cabecera"] == 4
    separado = cliente.post(f"{url}/separar", json={"columnas": ["AREA"]}).json()["id_tarea"]
    contenido = descargar_hecho(cliente, sesion, f"{url}/separar", separado)
    with zipfile.ZipFile(io.BytesIO(contenido)) as paquete:
        libros = [load_workbook(io.BytesIO(paquete.read(n))) for n in sorted(paquete.namelist())]

    informe = {
        **INFORME,
        "columna_clave_base": "RESPONSABLE",
        "columna_clave_aportacion": "RESPONSABLE",
        "parejas": [{"destino": "ESTATUS", "origen": "ESTATUS"}],
    }
    # Dos rondas, para escribir también sobre la versión que dejó la primera.
    for version, (libro, clave, fila) in enumerate(
        zip(libros, ("ana", "eva"), (5, 6), strict=True), start=1
    ):
        libro["Datos"]["B5"] = "Revisado"
        lleno = tmp_path / f"lleno{version}.xlsx"
        libro.save(lleno)
        assert _subir_a(cliente, f"{url}/aportaciones", lleno)["fila_cabecera"] == 4
        assert cliente.post(f"{url}/informe", json=informe).json()["total_cambios"] == 1
        (cambio,) = cliente.post(f"{url}/informe/pagina", json={}).json()["cambios"]
        assert (cambio["fila_excel"], cambio["clave"]) == (fila, clave)
        aplicado = cliente.post(f"{url}/aplicar", json={})
        assert aplicado.json()["version"] == version, aplicado.text

    def descargada() -> Any:
        contenido = bajar(cliente, sesion, f"{url}/descarga", {"modo": "formato"})
        return load_workbook(io.BytesIO(contenido))["Datos"]

    hoja = descargada()
    assert [hoja.cell(row=f, column=2).value for f in (4, 5, 6, 7)] == [
        "ESTATUS",
        "Revisado",
        "Revisado",
        "Abierto",
    ]
    assert encima(hoja) == antes
    assert cliente.post(f"{url}/deshacer").status_code == 200
    hoja = descargada()
    assert [hoja.cell(row=f, column=2).value for f in (5, 6)] == ["Revisado", "Cerrado"]
    assert encima(hoja) == antes


def _con_devuelto(cliente: TestClient, sesion: str, tmp_path: Path, filas: Any) -> tuple[str, str]:
    """Un base con 3 filas encima y un devuelto con 1. Devuelve la dirección y la ranura."""
    url = f"/api/sesion/{sesion}/consolidacion"
    base = crear_xlsx(tmp_path / "base.xlsx", {"Datos": con_titulo(TABLA)})
    _subir_a(cliente, f"{url}/base", base)
    lleno = crear_xlsx(tmp_path / "lleno.xlsx", {"Datos": con_titulo(filas, 1)})
    return url, _subir_a(cliente, f"{url}/aportaciones", lleno)["ranura"]


def test_cada_incidencia_con_las_filas_de_su_archivo(
    cliente: TestClient, sesion: str, tmp_path: Path
) -> None:
    filas = [TABLA[0], ["A1", "x", "Este"], ["A9", "x", "y"], ["A2", "x", "z"], ["A2", "x", "w"]]
    url, _ = _con_devuelto(cliente, sesion, tmp_path, filas)
    incidencias = cliente.post(f"{url}/informe", json=INFORME).json()["incidencias"]
    numeros = {i["tipo"]: [d["fila_excel"] for d in i["detalles"]] for i in incidencias}
    assert numeros == {"SIN_CORRESPONDENCIA": [4], "CLAVE_DUPLICADA_APORTACION": [5, 6]}


def test_las_incidencias_del_base_llevan_sus_filas(
    cliente: TestClient, sesion: str, tmp_path: Path
) -> None:
    url = f"/api/sesion/{sesion}/consolidacion"
    repetida = [*TABLA, ["A2", "Otra", "Sur"]]
    base = crear_xlsx(tmp_path / "base.xlsx", {"Datos": con_titulo(repetida)})
    _subir_a(cliente, f"{url}/base", base)
    _subir_a(cliente, f"{url}/aportaciones", crear_xlsx(tmp_path / "b.xlsx", {"Datos": TABLA}))
    incidencias = cliente.post(f"{url}/informe", json=INFORME).json()["incidencias"]
    del_base = [i for i in incidencias if i["tipo"] == "CLAVE_DUPLICADA_BASE"]
    assert [d["fila_excel"] for d in del_base[0]["detalles"]] == [6, 8]


def test_cambiar_la_fila_de_un_devuelto(cliente: TestClient, sesion: str, tmp_path: Path) -> None:
    url, ranura = _con_devuelto(cliente, sesion, tmp_path, TABLA)
    suya = f"{url}/aportaciones/{ranura}"
    assert cliente.post(f"{url}/informe", json=INFORME).status_code == 200
    assert cliente.get(f"{suya}/primeras-filas").json()["filas"][1] == TABLA[0]

    # Una que no vale: sigue como estaba, con su informe.
    assert cliente.post(f"{suya}/hoja", json={"fila_cabecera": 25}).status_code == 400
    estado = cliente.get(url).json()
    assert estado["hay_informe"] is True
    assert estado["aportaciones"][0]["fila_cabecera"] == 2

    info = cliente.post(f"{suya}/hoja", json={"fila_cabecera": 3}).json()
    assert (info["ranura"], info["fila_cabecera"], info["filas"]) == (ranura, 3, 2)
    estado = cliente.get(url).json()
    assert estado["hay_informe"] is False
    assert [a["ranura"] for a in estado["aportaciones"]] == [ranura]
    # Sigue sabiéndose qué archivo es: subirlo otra vez se avisa.
    otra = _subir_a(cliente, f"{url}/aportaciones", tmp_path / "lleno.xlsx")
    assert any("idéntico" in aviso for aviso in otra["avisos"])
    # Y releer el repetido no pierde ese aviso.
    releido = cliente.post(
        f"{url}/aportaciones/{otra['ranura']}/hoja", json={"fila_cabecera": 2}
    ).json()
    assert any("idéntico" in aviso for aviso in releido["avisos"])


def test_un_devuelto_no_se_relee_durante_otra_operacion(
    cliente: TestClient, sesion: str, tmp_path: Path
) -> None:
    url, ranura = _con_devuelto(cliente, sesion, tmp_path, TABLA)
    estado = gestor.obtener(sesion).consolidacion
    for en_curso in ("aplicar", "informe", "deshacer"):
        estado.en_curso = en_curso
        cambio = cliente.post(f"{url}/aportaciones/{ranura}/hoja", json={"fila_cabecera": 3})
        assert cambio.status_code == 409
        assert cambio.json()["error"]["codigo"] == "CONSOLIDACION_EN_CURSO"
    estado.en_curso = None
    for ajena in ("base", "a", "ap_nada"):
        direccion = f"{url}/aportaciones/{ajena}"
        assert cliente.get(f"{direccion}/primeras-filas").status_code == 404
        cambio = cliente.post(f"{direccion}/hoja", json={"fila_cabecera": 1})
        assert cambio.status_code == 404
    assert estado.en_curso is None


def test_aplicar_no_escribe_con_los_nombres_en_otra_fila(
    cliente: TestClient, sesion: str, tmp_path: Path
) -> None:
    filas = [TABLA[0], ["A1", "x", "Este"]]
    url, _ = _con_devuelto(cliente, sesion, tmp_path, filas)
    assert cliente.post(f"{url}/informe", json=INFORME).status_code == 200
    origen = gestor.obtener(sesion).ruta_origen("base", ".xlsx")
    libro = load_workbook(origen)
    libro["Datos"].insert_rows(1)
    libro.save(origen)
    antes = origen.read_bytes()
    respuesta = cliente.post(f"{url}/aplicar", json={})
    assert respuesta.status_code == 400
    assert origen.read_bytes() == antes
    assert cliente.get(url).json()["version"] == 0


def test_consolidar_avisa_de_los_dibujos_que_perdio_al_aplicar(
    cliente: TestClient, sesion: str, tmp_path: Path
) -> None:
    url = f"/api/sesion/{sesion}/consolidacion"
    _subir_a(cliente, f"{url}/base", con_dibujo(tmp_path / "base.xlsx", se_conserva=False))
    informe = {
        **INFORME,
        "columna_clave_base": "RESPONSABLE",
        "parejas": [{"destino": "ESTATUS", "origen": "CIUDAD"}],
    }

    def aviso(modo: str) -> Any:
        return generar_descarga(cliente, f"{url}/descarga", {"modo": modo})["aviso"]

    # Sin aplicar nada es el mismo archivo: no perdió nada.
    assert aviso("formato") is None
    # A la segunda ronda el libro ya no los tiene, pero le siguen faltando.
    for clave in ("ana", "eva"):
        filas = [["CLAVE", "CIUDAD", "X"], [clave, f"Otro {clave}", "1"]]
        lleno = crear_xlsx(tmp_path / f"{clave}.xlsx", {"Datos": filas})
        _subir_a(cliente, f"{url}/aportaciones", lleno)
        assert cliente.post(f"{url}/informe", json=informe).json()["total_cambios"] == 1
        assert cliente.post(f"{url}/aplicar", json={}).status_code == 200
        assert (aviso("formato"), aviso("datos")) == (AVISO, None)

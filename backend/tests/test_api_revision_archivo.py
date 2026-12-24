"""API de «Revisar un archivo», de extremo a extremo con ``TestClient``."""

from __future__ import annotations

import io
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from config import ajustes
from main import app
from servicios.sesiones import gestor
from tests.ayudantes_salida import (
    capturar_apuntes,
    capturar_exclusivas,
    capturar_pesos,
    generar_con_error,
    generar_descarga,
)
from tests.conftest import crear_xlsx, escribir_csv
from tests.test_api_duplicados import crear_sesion, subir
from tests.test_claves_oficiales import BUENA

FILAS = [
    ["CURP", "SEXO", "CORREO", "NOTA"],
    [BUENA, "H", "ana@ejemplo.mx", "=1+1"],
    [BUENA[:-1] + "8", "MUJER", "ana@ejemplo", ""],
    ["MAL", "H", "", "x"],
]
CUERPO = {
    "columnas": [
        {"nombre": "CURP", "revision": "curp"},
        {"nombre": "CORREO", "revision": "correo", "obligatoria": True},
    ],
    "comparacion": {"curp": "CURP", "sexo": "SEXO"},
}


@pytest.fixture
def cliente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(gestor, "raiz", tmp_path / "sesiones")
    with TestClient(app) as instancia:
        yield instancia


def con_archivo(cliente: TestClient, ruta: Path) -> tuple[str, str]:
    sesion = crear_sesion(cliente)
    subir(cliente, sesion, ruta)
    return sesion, f"/api/sesion/{sesion}/revision"


@pytest.fixture
def de_csv(cliente: TestClient, tmp_path: Path) -> tuple[str, str]:
    return con_archivo(cliente, escribir_csv(tmp_path / "padron.csv", FILAS))


@pytest.fixture
def de_excel(cliente: TestClient, tmp_path: Path) -> tuple[str, str]:
    return con_archivo(cliente, crear_xlsx(tmp_path / "padron.xlsx", {"Datos": FILAS}))


def lanzar(cliente: TestClient, base: str, cuerpo: Any = CUERPO) -> str:
    respuesta = cliente.post(base, json=cuerpo)
    assert respuesta.status_code == 202, respuesta.text
    url = f"{base}/{respuesta.json()['id_tarea']}"
    for _ in range(200):
        estado = cliente.get(f"{url}/progreso").json()
        if estado["estado"] in ("completado", "error"):
            assert estado["estado"] == "completado", estado
            return url
        time.sleep(0.02)
    raise AssertionError("la revisión no terminó a tiempo")


def error(respuesta: Any) -> tuple[int, str]:
    return respuesta.status_code, respuesta.json()["error"]["codigo"]


# --- La propuesta ---------------------------------------------------------------


def test_columnas(cliente: TestClient, de_csv: tuple[str, str]) -> None:
    datos = cliente.get(f"{de_csv[1]}/columnas").json()
    assert [(c["nombre"], c["revision"]) for c in datos["columnas"]] == [
        ("CURP", "curp"),
        ("SEXO", None),
        ("CORREO", "correo"),
        ("NOTA", None),
    ]
    assert datos["columnas"][1]["ejemplos"] == ["H", "MUJER"]
    assert datos["comparacion"]["sexo"] == "SEXO"
    assert datos["copia"] is False and "Excel" in datos["motivo_sin_copia"]


def test_columnas_de_un_excel(
    cliente: TestClient, de_excel: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    datos = cliente.get(f"{de_excel[1]}/columnas").json()
    assert (datos["copia"], datos["motivo_sin_copia"]) == (True, None)
    monkeypatch.setattr(ajustes, "max_celdas_formato", 3)
    datos = cliente.get(f"{de_excel[1]}/columnas").json()
    assert datos["copia"] is False and "máximo" in datos["motivo_sin_copia"]


# --- La revisión ----------------------------------------------------------------


def test_resumen(cliente: TestClient, de_csv: tuple[str, str]) -> None:
    url = lanzar(cliente, de_csv[1])
    datos = cliente.get(f"{url}/resumen").json()
    assert (datos["filas"], datos["filas_con_problema"]) == (3, 2)
    assert (datos["errores"], datos["por_confirmar"]) == (4, 1)
    assert datos["columnas"] == [
        {"nombre": "CURP", "errores": 2, "por_confirmar": 1},
        {"nombre": "CORREO", "errores": 2, "por_confirmar": 0},
    ]
    assert {m["motivo"]: m["cuantos"] for m in datos["motivos"]} == {
        "curp_longitud": 1,
        "curp_digito": 1,
        "no_es_sexo": 1,
        "correo": 1,
        "vacia": 1,
    }
    assert all(m["texto"] and "{" not in m["texto"] for m in datos["motivos"])


def test_problemas(cliente: TestClient, de_csv: tuple[str, str]) -> None:
    url = f"{lanzar(cliente, de_csv[1])}/problemas"
    todos = cliente.post(url, json={}).json()
    assert todos["total"] == 5
    assert [(p["fila"], p["columna"], p["motivo"]) for p in todos["filas"]] == [
        (3, "CURP", "curp_digito"),
        (3, "CURP", "no_es_sexo"),
        (3, "CORREO", "correo"),
        (4, "CURP", "curp_longitud"),
        (4, "CORREO", "vacia"),
    ]
    assert todos["filas"][1]["otra_columna"] == "SEXO"
    assert todos["filas"][3]["valor"] == "MAL"

    def cuantos(**filtro: Any) -> int:
        return int(cliente.post(url, json=filtro).json()["total"])

    assert cuantos(nivel="confirmar") == 1
    assert cuantos(columna="CORREO") == 2
    assert cuantos(motivo="vacia") == 1
    assert cuantos(columna="CORREO", nivel="confirmar") == 0
    pagina = cliente.post(url, json={"limite": 2, "desplazamiento": 2}).json()
    assert pagina["total"] == 5
    assert [p["motivo"] for p in pagina["filas"]] == ["correo", "curp_longitud"]


@pytest.mark.parametrize(
    ("cuerpo", "estado"),
    [
        ({"columnas": []}, 400),
        ({"columnas": [{"nombre": "CURP"}]}, 400),
        ({"columnas": [{"nombre": "NADA", "obligatoria": True}]}, 400),
        ({"columnas": [{"nombre": "CURP", "obligatoria": True}] * 2}, 400),
        (
            {
                "columnas": [
                    {
                        "nombre": "NOTA",
                        "revision": "fecha",
                        "desde": "2021-01-01",
                        "hasta": "2020-01-01",
                    }
                ]
            },
            400,
        ),
        ({"columnas": [{"nombre": "NOTA", "revision": "fecha", "desde": "ayer"}]}, 422),
        ({"columnas": [{"nombre": "NOTA", "revision": "otra"}]}, 422),
        ({"columnas": [], "comparacion": {"curp": "CURP"}}, 400),
    ],
)
def test_no_validas(
    cliente: TestClient,
    de_csv: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
    cuerpo: Any,
    estado: int,
) -> None:
    apuntes = capturar_apuntes(monkeypatch)
    assert cliente.post(de_csv[1], json=cuerpo).status_code == estado
    assert "TRABAJO_LANZADO" not in apuntes


def test_tarea_que_no_existe(cliente: TestClient, de_csv: tuple[str, str]) -> None:
    assert cliente.get(f"{de_csv[1]}/nada/resumen").status_code == 404
    assert cliente.post(f"{de_csv[1]}/nada/problemas", json={}).status_code == 404
    assert cliente.post(f"{de_csv[1]}/nada/salida", json={}).status_code == 404


def test_otro_archivo_subido_despues(
    cliente: TestClient, de_csv: tuple[str, str], tmp_path: Path
) -> None:
    sesion, base = de_csv
    url = lanzar(cliente, base)
    otras = [FILAS[0], *[[f"OTRA {n}", "H", "b@c.mx", ""] for n in range(3)]]
    subir(cliente, sesion, escribir_csv(tmp_path / "otro.csv", otras))
    caducado = (409, "RESULTADO_CADUCADO")
    assert error(cliente.get(f"{url}/resumen")) == caducado
    assert error(cliente.post(f"{url}/problemas", json={})) == caducado
    assert error(cliente.post(f"{url}/salida", json={"formato": "lista"})) == caducado


# --- Las descargas ----------------------------------------------------------------


def descargar(cliente: TestClient, sesion: str, url: str, formato: str) -> tuple[str, Any]:
    datos = generar_descarga(cliente, f"{url}/salida", {"formato": formato})
    archivo = cliente.get(f"/api/sesion/{sesion}/descargas/{datos['id_descarga']}")
    assert archivo.status_code == 200
    return datos["nombre_archivo"], load_workbook(io.BytesIO(archivo.content))


def test_lista(cliente: TestClient, de_csv: tuple[str, str]) -> None:
    sesion, base = de_csv
    cuerpo = {"columnas": [{"nombre": "NOTA", "sin_repetir": True, "revision": "cp"}]}
    nombre, libro = descargar(cliente, sesion, lanzar(cliente, base, cuerpo), "lista")
    assert nombre == "padron_problemas.xlsx"
    assert libro.sheetnames == ["Problemas", "Resumen de la revisión"]
    filas = list(libro["Problemas"].values)
    assert filas[0] == ("FILA", "COLUMNA", "VALOR", "NIVEL", "MOTIVO", "OTRA_COLUMNA")
    # Un dato que parece fórmula no se convierte en una.
    assert filas[1][:4] == (2, "NOTA", "'=1+1", "ERROR")
    assert libro["Problemas"]["C2"].data_type == "s"


def test_copia(cliente: TestClient, de_excel: tuple[str, str]) -> None:
    sesion, base = de_excel
    nombre, libro = descargar(cliente, sesion, lanzar(cliente, base), "copia")
    assert nombre == "padron_revisado.xlsx"
    assert libro.sheetnames == ["Datos", "Problemas", "Resumen de la revisión"]
    assert libro["Datos"]["A4"].fill.fill_type == "solid"
    assert libro["Datos"]["A2"].fill.fill_type is None


def test_copia_de_un_csv(cliente: TestClient, de_csv: tuple[str, str]) -> None:
    url = lanzar(cliente, de_csv[1])
    respuesta = cliente.post(f"{url}/salida", json={"formato": "copia"})
    assert error(respuesta) == (400, "CONFIGURACION_INVALIDA")


def test_copia_demasiado_grande(
    cliente: TestClient, de_excel: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url = lanzar(cliente, de_excel[1])
    monkeypatch.setattr(ajustes, "max_celdas_formato", 3)
    respuesta = cliente.post(f"{url}/salida", json={"formato": "copia"})
    assert error(respuesta) == (400, "DEMASIADAS_CELDAS")


def test_la_hoja_de_la_copia_se_recorta_a_la_memoria(
    cliente: TestClient, de_excel: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion, base = de_excel
    url = lanzar(cliente, base)
    from rutas import revision

    celdas = revision.celdas_de_la_copia
    libre = {"valor": 0}

    def con_poco_sitio(*argumentos: Any) -> Any:
        copia = celdas(*argumentos)
        libre["valor"] = (copia.cifra or 0) + 2 * 6
        monkeypatch.setattr(ajustes, "max_celdas_formato", libre["valor"])
        return copia

    monkeypatch.setattr(revision, "celdas_de_la_copia", con_poco_sitio)
    _, libro = descargar(cliente, sesion, url, "copia")
    assert libro["Problemas"].max_row == 3  # la cabecera y dos
    # Las celdas se marcan todas.
    assert libro["Datos"]["C4"].fill.fill_type == "solid"


def test_sin_problemas_no_hay_descarga(cliente: TestClient, de_csv: tuple[str, str]) -> None:
    cuerpo = {"columnas": [{"nombre": "SEXO", "obligatoria": True}]}
    url = lanzar(cliente, de_csv[1], cuerpo)
    assert cliente.get(f"{url}/resumen").json()["errores"] == 0
    assert cliente.post(f"{url}/salida", json={"formato": "lista"}).status_code == 400


@pytest.mark.parametrize("formato", ["copia", "lista"])
def test_archivo_cambiado_justo_al_pedirla(
    cliente: TestClient,
    de_excel: tuple[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    formato: str,
) -> None:
    """La huella ya se comprobó al pedirla; el archivo cambia antes de encolar."""
    from rutas import revision

    sesion, base = de_excel
    url = lanzar(cliente, base)
    otras = [FILAS[0], *[[f"OTRA {n}", "H", "b@c.mx", ""] for n in range(3)]]
    original = revision.lanzar_generacion

    def con_otra_subida(*argumentos: Any, **opciones: Any) -> Any:
        subir(cliente, sesion, crear_xlsx(tmp_path / "otro.xlsx", {"Datos": otras}))
        return original(*argumentos, **opciones)

    monkeypatch.setattr(revision, "lanzar_generacion", con_otra_subida)
    estado = generar_con_error(cliente, f"{url}/salida", {"formato": formato})
    assert estado["codigo_error"] == "RESULTADO_CADUCADO"


def test_pesos(
    cliente: TestClient, de_excel: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion, base = de_excel
    pesos, exclusivas = capturar_pesos(monkeypatch), capturar_exclusivas(monkeypatch)
    url = lanzar(cliente, base)
    monkeypatch.setattr(ajustes, "celdas_exclusiva_openpyxl", 1)
    monkeypatch.setattr(ajustes, "ligero_max_celdas_openpyxl", 1)
    descargar(cliente, sesion, url, "copia")
    descargar(cliente, sesion, url, "lista")
    assert [p["peso"] for p in pesos] == ["ligero", "pesado", "ligero"]
    assert [e["exclusiva"] for e in exclusivas] == [False, True, False]


# --- De la revisión final ------------------------------------------------------------


@pytest.mark.parametrize("extension", ["xlsx", "csv"])
def test_filas_vacias_encima_de_la_cabecera(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, extension: str
) -> None:
    """Se señalaría la fila de otra persona: se dice antes de revisar."""
    if extension == "xlsx":
        ruta = crear_xlsx(tmp_path / "a.xlsx", {"Datos": [[], [], *FILAS]})
    else:
        ruta = tmp_path / "a.csv"
        ruta.write_text("\n\n" + "\n".join(",".join(f) for f in FILAS), encoding="utf-8")
    _, base = con_archivo(cliente, ruta)
    apuntes = capturar_apuntes(monkeypatch)
    for respuesta in (cliente.get(f"{base}/columnas"), cliente.post(base, json=CUERPO)):
        assert error(respuesta) == (400, "CONFIGURACION_INVALIDA")
        assert "vacías" in respuesta.json()["error"]["mensaje"]
    assert "TRABAJO_LANZADO" not in apuntes


def test_un_caracter_de_control_no_impide_la_copia(
    cliente: TestClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    for fila in [["CORREO", "B"], ["SECRETO_x000B_1", "x"], ["b", "x"]]:
        hoja.append(fila)
    libro.save(tmp_path / "ctrl.xlsx")
    sesion, base = con_archivo(cliente, tmp_path / "ctrl.xlsx")
    url = lanzar(cliente, base, {"columnas": [{"nombre": "CORREO", "revision": "correo"}]})
    _, copia = descargar(cliente, sesion, url, "copia")
    assert copia["Problemas"]["C2"].value.startswith("SECRETO")
    assert "SECRETO" not in caplog.text


def test_al_revisar_de_nuevo_se_suelta_el_resultado_anterior(
    cliente: TestClient, de_csv: tuple[str, str]
) -> None:
    primera = lanzar(cliente, de_csv[1])
    segunda = lanzar(cliente, de_csv[1])
    assert cliente.get(f"{primera}/resumen").status_code == 404
    assert cliente.get(f"{segunda}/resumen").status_code == 200

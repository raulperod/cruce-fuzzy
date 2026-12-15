"""La consulta del registro de actividad de extremo a extremo: listado, CSV e integridad.

Sólo administradores, con el control activado. Más la purga diaria del barrido y el
contador ``apuntes_perdidos`` de la salud.
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import csv
import io
import re
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import main
from config import ajustes
from errores import ServidorOcupado
from main import app
from servicios import acceso
from servicios import actividad as modulo
from servicios.actividad import AlmacenActividad, Apunte, FiltroActividad
from servicios.sesiones import gestor
from tests.conftest import CLAVE_ANA, entrar

CLAVE_ADMIN = "clave-de-admin-1"
RUTAS = ["/api/actividad", "/api/actividad.csv", "/api/actividad/integridad"]


def codigo_de_error(respuesta: Any) -> str:
    return str(respuesta.json()["error"]["codigo"])


@pytest.fixture
def admin(cliente: TestClient) -> TestClient:
    entrar(cliente, "admin", CLAVE_ADMIN)
    return cliente


def apuntar(usuario: str = "ana", tipo: str = "ENTRADA", **otros: Any) -> int:
    return acceso.actividad().apuntar(Apunte(usuario=usuario, ip="10.0.0.7", tipo=tipo, **otros))


def todos() -> list[modulo.FilaActividad]:
    return acceso.actividad().consultar(FiltroActividad(), 500)


def filas_csv(respuesta: Any) -> list[dict[str, str]]:
    contenido = respuesta.content
    assert contenido.startswith(codecs.BOM_UTF8)
    texto = contenido[len(codecs.BOM_UTF8) :].decode("utf-8")
    return list(csv.DictReader(io.StringIO(texto, newline="")))


# --- Quién puede ------------------------------------------------------------


def test_solo_administradores(cliente: TestClient) -> None:
    entrar(cliente, "ana", CLAVE_ANA)
    antes = len(todos())
    for ruta in RUTAS:
        respuesta = cliente.get(ruta)
        assert respuesta.status_code == 403, ruta
        assert codigo_de_error(respuesta) == "ACCESO_DENEGADO"
    assert len(todos()) == antes  # ni siquiera la exportación se apunta


def test_sin_entrada_da_401(cliente: TestClient) -> None:
    for ruta in RUTAS:
        assert cliente.get(ruta).status_code == 401, ruta


def test_con_el_control_apagado_responde_404_y_no_crea_nada(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(ajustes, "autenticacion_activada", False)
    monkeypatch.setattr(gestor, "raiz", tmp_path / "sesiones")
    monkeypatch.setattr(ajustes, "directorio_datos", tmp_path / "datos")
    acceso.cerrar_almacenes()
    with TestClient(app) as cliente:
        for ruta in RUTAS:
            respuesta = cliente.get(ruta)
            assert respuesta.status_code == 404, ruta
            assert codigo_de_error(respuesta) == "RECURSO_NO_ENCONTRADO"
    assert not (tmp_path / "datos").exists()


# --- Consulta ---------------------------------------------------------------


def test_listado_con_nombre_actual_y_sin_cache(admin: TestClient) -> None:
    apuntar("ana", "ARCHIVO_SUBIDO", trabajo="cruzar", sesion="s" * 43, detalle={"filas": 3})
    apuntar("sistema", "SESION_CADUCADA", detalle={"dueno": "ana"})
    respuesta = admin.get("/api/actividad")
    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.headers["cache-control"] == "no-store"
    cuerpo = respuesta.json()
    assert cuerpo["siguiente"] is None
    caducada, subida, entrada = cuerpo["apuntes"][:3]  # del más nuevo al más viejo
    assert set(subida) == {
        "id",
        "fecha",
        "usuario",
        "nombre",
        "ip",
        "tipo",
        "trabajo",
        "sesion",
        "detalle",
        "resultado",
    }
    assert subida["usuario"] == "ana" and subida["nombre"] == "Ana López"
    assert subida["ip"] == "10.0.0.7" and subida["trabajo"] == "cruzar"
    assert subida["detalle"] == {"filas": 3} and subida["resultado"] == "bien"
    assert caducada["usuario"] == "sistema" and caducada["nombre"] == ""
    assert entrada["tipo"] == "ENTRADA" and entrada["usuario"] == "admin"
    assert entrada["nombre"] == "Quien administra"


def test_filtros(admin: TestClient) -> None:
    apuntar("ana", "ARCHIVO_SUBIDO", trabajo="cruzar", detalle={"filas": 1})
    apuntar("ana", "ARCHIVO_SUBIDO", trabajo="unir", detalle={"filas": 2})
    apuntar("beto", "ARCHIVO_SUBIDO", trabajo="cruzar", detalle={"filas": 3})
    apuntar("beto", "SALIDA")

    def tipos_y_filas(**filtros: str) -> list[tuple[str, str, object]]:
        respuesta = admin.get("/api/actividad", params=filtros)
        assert respuesta.status_code == 200, respuesta.text
        return [
            (a["usuario"], a["tipo"], a["detalle"].get("filas"))
            for a in respuesta.json()["apuntes"]
        ]

    assert tipos_y_filas(usuario="beto") == [
        ("beto", "SALIDA", None),
        ("beto", "ARCHIVO_SUBIDO", 3),
    ]
    assert tipos_y_filas(tipo="ARCHIVO_SUBIDO", trabajo="cruzar") == [
        ("beto", "ARCHIVO_SUBIDO", 3),
        ("ana", "ARCHIVO_SUBIDO", 1),
    ]
    assert tipos_y_filas(usuario="ana", trabajo="unir") == [("ana", "ARCHIVO_SUBIDO", 2)]
    # Filtros vacíos (un desplegable sin elegir) son como no filtrar.
    assert len(tipos_y_filas(usuario="", tipo="", trabajo="")) == 5
    # Fechas: «hasta» entra entero; un día sin apuntes, nada.
    hoy = date.today()
    assert len(tipos_y_filas(desde=hoy.isoformat(), hasta=hoy.isoformat())) == 5
    ayer = (hoy - timedelta(days=1)).isoformat()
    assert tipos_y_filas(desde=ayer, hasta=ayer) == []
    manana = (hoy + timedelta(days=1)).isoformat()
    assert tipos_y_filas(desde=manana) == []
    assert len(tipos_y_filas(hasta=hoy.isoformat())) == 5


def test_paginacion(admin: TestClient) -> None:
    for numero in range(5):
        apuntar("ana", "ARCHIVO_SUBIDO", detalle={"filas": numero})
    vistos: list[int] = []
    antes_de: int | None = None
    paginas = 0
    while True:
        params: dict[str, Any] = {"tipo": "ARCHIVO_SUBIDO", "limite": 2}
        if antes_de is not None:
            params["antes_de"] = antes_de
        cuerpo = admin.get("/api/actividad", params=params).json()
        paginas += 1
        vistos += [a["detalle"]["filas"] for a in cuerpo["apuntes"]]
        antes_de = cuerpo["siguiente"]
        if antes_de is None:
            break
        assert antes_de == cuerpo["apuntes"][-1]["id"]
    assert vistos == [4, 3, 2, 1, 0]
    assert paginas == 3


def test_limite_por_defecto(admin: TestClient) -> None:
    for _ in range(105):
        apuntar()
    cuerpo = admin.get("/api/actividad").json()
    assert len(cuerpo["apuntes"]) == 100 and cuerpo["siguiente"] is not None


@pytest.mark.parametrize(
    "params",
    [
        {"limite": 0},
        {"limite": 501},
        {"antes_de": 0},
        # Más de lo que cabe en un entero de SQLite: 422, no un OverflowError (500).
        {"antes_de": 2**63},
        {"tipo": "DESCONOCIDO"},
        {"trabajo": "otro"},
        {"usuario": "Ana López"},
        {"desde": "ayer"},
        {"desde": "2026-11-05", "hasta": "2026-11-04"},
        # Sin día siguiente (OverflowError) o sin hora local en Windows (OSError): 422, no 500.
        {"hasta": "9999-12-31"},
        {"hasta": "3000-01-01"},
        {"desde": "0001-01-01"},
        {"desde": "1999-12-31"},
        {"columna": "CURP"},
    ],
)
@pytest.mark.parametrize("ruta", ["/api/actividad", "/api/actividad.csv"])
def test_validacion(admin: TestClient, ruta: str, params: dict[str, Any]) -> None:
    antes = len(todos())
    respuesta = admin.get(ruta, params=params)
    assert respuesta.status_code == 422, respuesta.text
    assert codigo_de_error(respuesta) == "DATOS_INVALIDOS"
    assert len(todos()) == antes  # una exportación rechazada no se apunta


def test_limite_maximo_admitido(admin: TestClient) -> None:
    assert admin.get("/api/actividad", params={"limite": 500}).status_code == 200
    assert admin.get("/api/actividad", params={"limite": 1}).status_code == 200
    assert admin.get("/api/actividad", params={"antes_de": 2**63 - 1}).status_code == 200
    extremos = {"desde": "2000-01-01", "hasta": "2999-12-31"}
    assert admin.get("/api/actividad", params=extremos).status_code == 200
    assert admin.get("/api/actividad.csv", params=extremos).status_code == 200


def _zona_local() -> dict[str, str]:
    ahora = datetime.now().astimezone()
    desplazamiento = ahora.strftime("%z")
    return {
        "nombre": ahora.tzname() or "",
        "desplazamiento": f"{desplazamiento[:3]}:{desplazamiento[3:]}",
    }


def test_listado_dice_la_zona_del_servidor(admin: TestClient) -> None:
    """Los días de los filtros son los del servidor: la interfaz tiene que poder decirlo."""
    cuerpo = admin.get("/api/actividad").json()
    assert cuerpo["zona"] == _zona_local()
    assert re.fullmatch(r"[+-]\d\d:\d\d", cuerpo["zona"]["desplazamiento"])


# --- CSV ----------------------------------------------------------------------


def test_csv_con_bom_cabeceras_y_una_fila_por_apunte(admin: TestClient) -> None:
    apuntar("ana", "ARCHIVO_SUBIDO", trabajo="cruzar", detalle={"archivo": "padron.xlsx"})
    apuntar("beto", "SALIDA", detalle={"motivo": "CADUCADA"})
    respuesta = admin.get("/api/actividad.csv")
    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.headers["content-type"].startswith("text/csv")
    assert "attachment" in respuesta.headers["content-disposition"]
    assert respuesta.headers["cache-control"] == "no-store"
    filas = filas_csv(respuesta)
    assert list(filas[0]) == [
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
    ]
    assert [f["Tipo"] for f in filas] == ["SALIDA", "ARCHIVO_SUBIDO", "ENTRADA"]
    subida = filas[1]
    assert subida["Usuario"] == "ana" and subida["Nombre"] == "Ana López"
    assert subida["Archivos"] == "padron.xlsx" and subida["Trabajo"] == "cruzar"
    assert subida["Equipo (IP)"] == "10.0.0.7" and subida["Resultado"] == "bien"
    assert '"padron.xlsx"' in subida["Detalle"]


def test_csv_fecha_con_la_zona_del_servidor(admin: TestClient) -> None:
    """La hora local del servidor sin su zona se leería como la de quien abre el archivo."""
    apuntar("ana", "ARCHIVO_SUBIDO", detalle={"archivo": "a.csv"})
    (fila,) = filas_csv(admin.get("/api/actividad.csv", params={"tipo": "ARCHIVO_SUBIDO"}))
    (apunte,) = acceso.actividad().consultar(FiltroActividad(tipo="ARCHIVO_SUBIDO"), 5)
    local = apunte.fecha.astimezone()
    desplazamiento = local.strftime("%z")
    esperado = local.strftime("%Y-%m-%d %H:%M:%S") + (
        f" UTC{desplazamiento[:3]}:{desplazamiento[3:]}"
    )
    assert fila["Fecha y hora"] == esperado
    assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d UTC[+-]\d\d:\d\d", fila["Fecha y hora"])


def test_csv_con_filtros(admin: TestClient) -> None:
    apuntar("ana", "ARCHIVO_SUBIDO", detalle={"archivo": "a.csv"})
    apuntar("beto", "ARCHIVO_SUBIDO", detalle={"archivo": "b.csv"})
    respuesta = admin.get("/api/actividad.csv", params={"usuario": "beto"})
    assert [f["Archivos"] for f in filas_csv(respuesta)] == ["b.csv"]


def test_csv_escapa_formulas_y_saltos(admin: TestClient) -> None:
    peligrosos = [
        '=HYPERLINK("http://x.example","pulse")',
        "@SUMA(A1)",
        "+A1+A2",
        "-2+3",
        "+1",
        "-1",
        'con "comillas", y coma.csv',
        "con\nsalto\r\nde línea.xlsx",
        # Un tabulador o un retorno delante también los calcula Excel: se escapan
        # antes de cambiarlos por espacios.
        "\t=1+1",
        "\r=1+1",
        # Lo que también parte una línea al leerla (NEL, separadores de línea y de
        # párrafo de Unicode), en el nombre y en el detalle.
        "a\x85b\x9fc.csv",
        "a b c.csv",
    ]
    for nombre in peligrosos:
        apuntar("ana", "ARCHIVO_SUBIDO", detalle={"archivo": nombre})
    respuesta = admin.get("/api/actividad.csv", params={"tipo": "ARCHIVO_SUBIDO"})
    texto = respuesta.content[len(codecs.BOM_UTF8) :].decode("utf-8")
    assert len(texto.splitlines()) == 1 + len(peligrosos)  # cada apunte, una sola línea
    filas = filas_csv(respuesta)
    assert len(filas) == len(peligrosos)  # cada apunte, una sola fila
    archivos = [f["Archivos"] for f in reversed(filas)]
    assert archivos[0] == "'" + peligrosos[0]
    assert archivos[1] == "'@SUMA(A1)"
    assert archivos[2] == "'+A1+A2"
    assert archivos[3] == "'-2+3"
    assert archivos[4:6] == ["+1", "-1"]  # números: Excel no los calcula como fórmula
    assert archivos[6] == 'con "comillas", y coma.csv'
    assert "\n" not in archivos[7] and "\r" not in archivos[7]
    assert archivos[7] == "con salto  de línea.xlsx"
    assert archivos[8] == "' =1+1"
    assert archivos[9] == "' =1+1"
    assert archivos[10] == "a b c.csv"
    assert archivos[11] == "a b c.csv"
    for fila in filas:
        for valor in fila.values():
            assert not valor.startswith(("=", "@")), valor


def test_csv_escapa_el_nombre_de_la_persona(admin: TestClient) -> None:
    usuarios, _ = acceso.almacenes()
    usuarios.crear("luis", "=1+1", "usuario", "clave-de-luis-1", False)
    apuntar("luis")
    (fila,) = filas_csv(admin.get("/api/actividad.csv", params={"usuario": "luis"}))
    assert fila["Nombre"] == "'=1+1"


def test_csv_apunta_la_exportacion_con_sus_filtros(admin: TestClient) -> None:
    apuntar("ana", "ARCHIVO_SUBIDO", trabajo="cruzar", detalle={"archivo": "a.csv"})
    hoy = date.today().isoformat()
    params = {"usuario": "ana", "tipo": "ARCHIVO_SUBIDO", "trabajo": "cruzar", "desde": hoy}
    assert len(filas_csv(admin.get("/api/actividad.csv", params=params))) == 1
    (exportada,) = acceso.actividad().consultar(FiltroActividad(tipo="ACTIVIDAD_EXPORTADA"), 5)
    assert exportada.usuario == "admin" and exportada.ip == "testclient"
    assert exportada.detalle == {
        "usuario": "ana",
        "tipo": "ARCHIVO_SUBIDO",
        "trabajo": "cruzar",
        "desde": hoy,
        "filas": 1,
    }
    # Consultar el registro en pantalla no se apunta.
    admin.get("/api/actividad")
    admin.get("/api/actividad/integridad")
    assert len(acceso.actividad().consultar(FiltroActividad(tipo="ACTIVIDAD_EXPORTADA"), 5)) == 1


def test_csv_sin_apunte_no_se_entrega(admin: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    original = AlmacenActividad.apuntar

    def ocupada(self: AlmacenActividad, apunte: Apunte) -> int:
        if apunte.tipo == "ACTIVIDAD_EXPORTADA":
            raise ServidorOcupado("La base de usuarios está ocupada.")
        return original(self, apunte)

    monkeypatch.setattr(AlmacenActividad, "apuntar", ocupada)
    apuntar("ana", "ARCHIVO_SUBIDO", detalle={"archivo": "secreto.xlsx"})
    respuesta = admin.get("/api/actividad.csv")
    assert respuesta.status_code == 503
    assert codigo_de_error(respuesta) == "SERVIDOR_OCUPADO"
    assert "secreto.xlsx" not in respuesta.text


def test_csv_con_demasiadas_filas_pide_afinar(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "max_filas_csv_actividad", 3)
    for _ in range(3):
        apuntar()
    respuesta = admin.get("/api/actividad.csv")  # 4 con la entrada de admin
    assert respuesta.status_code == 413
    assert codigo_de_error(respuesta) == "EXPORTACION_DEMASIADO_GRANDE"
    assert "afine los filtros" in respuesta.json()["error"]["mensaje"]
    assert acceso.actividad().contar(FiltroActividad(tipo="ACTIVIDAD_EXPORTADA")) == 0
    # Con un filtro que deja 3, sí.
    respuesta = admin.get("/api/actividad.csv", params={"usuario": "ana"})
    assert respuesta.status_code == 200 and len(filas_csv(respuesta)) == 3


def test_csv_demasiado_grande_no_lee_los_apuntes(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Para el 413 basta con contar hasta el tope: no se convierte ni un apunte."""
    monkeypatch.setattr(ajustes, "max_filas_csv_actividad", 3)
    for _ in range(5):
        apuntar()
    convertidas: list[object] = []
    original = modulo._como_fila

    def contada(fila: tuple[object, ...]) -> modulo.FilaActividad:
        convertidas.append(fila[0])
        return original(fila)

    monkeypatch.setattr(modulo, "_como_fila", contada)
    assert admin.get("/api/actividad.csv").status_code == 413
    assert convertidas == []


def test_consultar_no_espera_al_cerrojo_de_la_base(admin: TestClient) -> None:
    """Leer el registro (pantalla, CSV) va por una conexión de lectura aparte: no para a
    todas las peticiones que apuntan o renuevan su entrada mientras se leen 100 000 filas."""
    apuntar()
    almacen = acceso.actividad()
    # El cerrojo se suelta antes de esperar al hilo: si se quedara esperándolo, la
    # prueba fallaría por el tiempo en vez de quedarse colgada.
    with ThreadPoolExecutor(max_workers=1) as hilo, almacen._cerrojo:
        leidas = hilo.submit(almacen.consultar, FiltroActividad(), 10)
        contadas = hilo.submit(almacen.contar, FiltroActividad())
        # La del CSV (y de herramientas.actividad exportar), que lee hasta 100 000.
        con_tope = hilo.submit(almacen.consultar_con_tope, FiltroActividad(), 10)
        assert len(leidas.result(timeout=5)) >= 1
        assert contadas.result(timeout=5) >= 1
        assert len(con_tope.result(timeout=5) or []) >= 1


# --- Integridad -----------------------------------------------------------------


def test_integridad_integra_y_manipulada(admin: TestClient) -> None:
    for _ in range(3):
        apuntar()
    respuesta = admin.get("/api/actividad/integridad")
    assert respuesta.status_code == 200, respuesta.text
    cuerpo = respuesta.json()
    assert set(cuerpo) == {"integra", "comprobados", "desde", "problema", "aviso", "apunte"}
    assert cuerpo["integra"] is True and cuerpo["problema"] is None
    assert cuerpo["apunte"] is None
    assert cuerpo["comprobados"] == len(todos())
    assert cuerpo["desde"] is not None
    assert respuesta.headers["cache-control"] == "no-store"

    # Alguien cambia un apunte con un editor de SQLite.
    segundo = sorted(a.id for a in todos())[1]
    ruta = ajustes.directorio_datos / acceso.NOMBRE_BASE
    with contextlib.closing(sqlite3.connect(ruta)) as editor, editor:
        editor.execute("UPDATE actividad SET usuario = 'beto' WHERE id = ?", (segundo,))
    cuerpo = admin.get("/api/actividad/integridad").json()
    assert cuerpo["integra"] is False
    assert str(segundo) in cuerpo["problema"]
    assert cuerpo["apunte"] == segundo


# --- Purga en el barrido ----------------------------------------------------------


def test_la_purga_corre_en_el_barrido_una_vez_al_dia(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Cada intento empieza por mirar si hay algo que purgar (y aquí no lo hay, así que
    # ``purgar`` ni se llama): se cuentan esas miradas.
    llamadas: list[str] = []
    original = AlmacenActividad.hay_que_purgar

    def contada(self: AlmacenActividad) -> bool:
        llamadas.append(threading.current_thread().name)
        return original(self)

    monkeypatch.setattr(AlmacenActividad, "hay_que_purgar", contada)
    segundos = [0.0]
    monkeypatch.setattr(main, "purga_diaria", modulo.PurgaDiaria(reloj=lambda: segundos[0]))
    asyncio.run(main._barrer_una_vez())
    assert len(llamadas) == 1
    # Fuera del bucle de eventos (que en asyncio.run es el hilo principal).
    assert llamadas[0] != threading.main_thread().name
    segundos[0] += 3600
    asyncio.run(main._barrer_una_vez())
    assert len(llamadas) == 1
    segundos[0] += 24 * 3600
    asyncio.run(main._barrer_una_vez())
    assert len(llamadas) == 2


def test_el_barrido_no_purga_con_el_control_apagado(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(ajustes, "autenticacion_activada", False)
    monkeypatch.setattr(gestor, "raiz", tmp_path / "sesiones")
    llamadas: list[object] = []
    monkeypatch.setattr(AlmacenActividad, "purgar", lambda self: llamadas.append(self) or 0)
    monkeypatch.setattr(
        AlmacenActividad, "hay_que_purgar", lambda self: llamadas.append(self) or True
    )
    monkeypatch.setattr(main, "purga_diaria", modulo.PurgaDiaria())
    asyncio.run(main._barrer_una_vez())
    assert llamadas == []


# --- Salud ------------------------------------------------------------------------


def test_salud_cuenta_los_apuntes_perdidos(cliente: TestClient) -> None:
    modulo.sumar_perdido()
    cuerpo = cliente.get("/api/salud").json()
    assert cuerpo["apuntes_perdidos"] == modulo.apuntes_perdidos() >= 1


def test_salud_sin_control_no_dice_nada_de_apuntes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(ajustes, "autenticacion_activada", False)
    monkeypatch.setattr(gestor, "raiz", tmp_path / "sesiones")
    with TestClient(app) as cliente:
        assert "apuntes_perdidos" not in cliente.get("/api/salud").json()

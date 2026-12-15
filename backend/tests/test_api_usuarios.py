"""Administración de usuarios de extremo a extremo: altas, bajas, restablecer y desbloquear."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from config import ajustes
from main import DepurarIdentificadores, app
from servicios import acceso
from servicios.sesiones import gestor
from servicios.tareas import ESTADO_COMPLETADO, ESTADO_ERROR, registro_tareas
from tests.conftest import CLAVE_ANA, CLAVE_BETO, COOKIE, entrar

CLAVE_ADMIN = "clave-de-admin-1"


def codigo_de_error(respuesta: Any) -> str:
    return str(respuesta.json()["error"]["codigo"])


@pytest.fixture
def admin(cliente: TestClient) -> TestClient:
    """El cliente ya dentro como administrador."""
    entrar(cliente, "admin", CLAVE_ADMIN)
    return cliente


def nuevo_navegador() -> TestClient:
    return TestClient(app)


# --- Quién puede ------------------------------------------------------------


def test_solo_administradores(cliente: TestClient) -> None:
    entrar(cliente, "ana", CLAVE_ANA)
    for metodo, ruta, cuerpo in [
        ("get", "/api/usuarios", None),
        ("post", "/api/usuarios", {"usuario": "luis", "nombre": "Luis", "papel": "usuario"}),
        ("patch", "/api/usuarios/beto", {"activo": False}),
        ("post", "/api/usuarios/beto/restablecer", None),
        ("post", "/api/usuarios/beto/desbloquear", None),
    ]:
        respuesta = cliente.request(metodo, ruta, json=cuerpo)
        assert respuesta.status_code == 403, ruta
        assert codigo_de_error(respuesta) == "ACCESO_DENEGADO"
    usuarios, _ = acceso.almacenes()
    beto = usuarios.obtener("beto")
    assert beto is not None and beto.activo
    assert usuarios.obtener("luis") is None


def test_con_el_control_apagado_responde_404(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ajustes, "autenticacion_activada", False)
    with TestClient(app) as cliente:
        for metodo, ruta in [
            ("get", "/api/usuarios"),
            ("post", "/api/usuarios"),
            ("patch", "/api/usuarios/ana"),
            ("post", "/api/usuarios/ana/restablecer"),
            ("post", "/api/usuarios/ana/desbloquear"),
        ]:
            respuesta = cliente.request(metodo, ruta, json={})
            assert respuesta.status_code == 404, ruta
            assert codigo_de_error(respuesta) == "RECURSO_NO_ENCONTRADO"


def test_sin_entrada_da_401(cliente: TestClient) -> None:
    assert cliente.get("/api/usuarios").status_code == 401
    cliente.cookies.set(COOKIE, "x" * 43)
    assert cliente.get("/api/usuarios").status_code == 401


def test_listado(admin: TestClient) -> None:
    respuesta = admin.get("/api/usuarios")
    assert respuesta.status_code == 200
    filas = {fila["usuario"]: fila for fila in respuesta.json()}
    assert set(filas) == {"admin", "ana", "beto"}
    assert set(filas["ana"]) == {
        "usuario",
        "nombre",
        "papel",
        "activo",
        "bloqueado_hasta",
        "ultimo_acceso",
    }
    assert filas["admin"]["papel"] == "administrador"
    assert filas["ana"]["activo"] is True
    assert filas["ana"]["bloqueado_hasta"] is None
    assert "hash" not in respuesta.text and "scrypt" not in respuesta.text


# --- Altas ------------------------------------------------------------------


def test_alta_con_temporal_propuesta_y_escrita(admin: TestClient) -> None:
    propuesta = admin.post(
        "/api/usuarios", json={"usuario": "luis", "nombre": "Luis Mora", "papel": "usuario"}
    )
    assert propuesta.status_code == 201, propuesta.text
    cuerpo = propuesta.json()
    assert cuerpo["usuario"] == "luis"
    assert len(cuerpo["contrasena_temporal"]) == ajustes.longitud_contrasena_temporal

    # La temporal entra y obliga a cambiarla.
    otro = nuevo_navegador()
    dentro = otro.post(
        "/api/acceso/entrar", json={"usuario": "luis", "contrasena": cuerpo["contrasena_temporal"]}
    )
    assert dentro.status_code == 200 and dentro.json()["debe_cambiar"] is True
    assert otro.get("/api/algoritmos").status_code == 403

    # También con la contraseña escrita por quien administra.
    escrita = admin.post(
        "/api/usuarios",
        json={
            "usuario": "Marta",
            "nombre": "Marta",
            "papel": "administrador",
            "contrasena": "una-clave-larga-9",
        },
    )
    assert escrita.status_code == 201, escrita.text
    assert escrita.json() == {"usuario": "marta", "contrasena_temporal": "una-clave-larga-9"}
    entrada = nuevo_navegador().post(
        "/api/acceso/entrar", json={"usuario": "marta", "contrasena": "una-clave-larga-9"}
    )
    assert entrada.json()["debe_cambiar"] is True
    assert entrada.json()["papel"] == "administrador"

    # Duplicado, aunque cambien las mayúsculas.
    repetido = admin.post(
        "/api/usuarios", json={"usuario": "LUIS", "nombre": "Otro", "papel": "usuario"}
    )
    assert repetido.status_code == 409
    assert codigo_de_error(repetido) == "USUARIO_YA_EXISTE"


def test_alta_con_contrasena_no_valida(admin: TestClient) -> None:
    respuesta = admin.post(
        "/api/usuarios",
        json={"usuario": "luis", "nombre": "Luis", "papel": "usuario", "contrasena": "corta"},
    )
    assert respuesta.status_code == 422
    assert codigo_de_error(respuesta) == "CONTRASENA_NO_VALIDA"
    assert acceso.almacenes()[0].obtener("luis") is None


# --- Restablecer ------------------------------------------------------------


def test_restablecer_corta_las_entradas_de_esa_persona(
    admin: TestClient, otro_cliente: TestClient
) -> None:
    entrar(otro_cliente, "ana", CLAVE_ANA)
    segundo_navegador = nuevo_navegador()
    entrar(segundo_navegador, "ana", CLAVE_ANA)
    beto = nuevo_navegador()
    entrar(beto, "beto", CLAVE_BETO)

    respuesta = admin.post("/api/usuarios/ana/restablecer")
    assert respuesta.status_code == 200, respuesta.text
    temporal = respuesta.json()["contrasena_temporal"]
    assert respuesta.json()["usuario"] == "ana"

    # Las dos entradas de Ana se cortaron; la de Beto sigue.
    assert otro_cliente.get("/api/algoritmos").status_code == 401
    assert segundo_navegador.get("/api/algoritmos").status_code == 401
    assert beto.get("/api/algoritmos").status_code == 200
    # La contraseña vieja ya no vale; la temporal sí, y obliga a cambiarla.
    nuevo = nuevo_navegador()
    malo = nuevo.post("/api/acceso/entrar", json={"usuario": "ana", "contrasena": CLAVE_ANA})
    assert malo.status_code == 401
    bueno = nuevo.post("/api/acceso/entrar", json={"usuario": "ana", "contrasena": temporal})
    assert bueno.status_code == 200 and bueno.json()["debe_cambiar"] is True


def test_restablecer_a_quien_no_existe(admin: TestClient) -> None:
    respuesta = admin.post("/api/usuarios/nadie/restablecer")
    assert respuesta.status_code == 404
    assert codigo_de_error(respuesta) == "RECURSO_NO_ENCONTRADO"


# --- Desactivar -------------------------------------------------------------


def test_desactivar_corta_y_elimina_sus_sesiones(
    admin: TestClient, otro_cliente: TestClient
) -> None:
    entrar(otro_cliente, "ana", CLAVE_ANA)
    sesion_ana = otro_cliente.post("/api/sesion").json()["identificador"]
    sesion_admin = admin.post("/api/sesion").json()["identificador"]
    assert (gestor.raiz / sesion_ana).exists()

    respuesta = admin.patch("/api/usuarios/ana", json={"activo": False})
    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["activo"] is False

    assert otro_cliente.get("/api/algoritmos").status_code == 401
    # Sus archivos ya no están en el servidor; los de otras personas, sí.
    assert not (gestor.raiz / sesion_ana).exists()
    assert (gestor.raiz / sesion_admin).exists()
    # No puede volver a entrar, y el mensaje no delata el motivo.
    rechazo = nuevo_navegador().post(
        "/api/acceso/entrar", json={"usuario": "ana", "contrasena": CLAVE_ANA}
    )
    assert rechazo.status_code == 401
    assert rechazo.json()["error"]["mensaje"] == "Usuario o contraseña incorrectos"

    # Reactivar vuelve a dejarla entrar (con su misma contraseña).
    reactivada = admin.patch("/api/usuarios/ana", json={"activo": True})
    assert reactivada.json()["activo"] is True
    entrar(nuevo_navegador(), "ana", CLAVE_ANA)


def test_cambiar_nombre_y_papel(admin: TestClient) -> None:
    respuesta = admin.patch(
        "/api/usuarios/beto", json={"nombre": "Alberto Ruiz", "papel": "administrador"}
    )
    assert respuesta.status_code == 200
    assert respuesta.json()["nombre"] == "Alberto Ruiz"
    assert respuesta.json()["papel"] == "administrador"
    assert admin.patch("/api/usuarios/nadie", json={"activo": False}).status_code == 404


# --- El último administrador -----------------------------------------------


def test_ultimo_administrador(admin: TestClient) -> None:
    # Sobre sí mismo: desactivarse o quitarse el papel siendo el único.
    for cuerpo in ({"activo": False}, {"papel": "usuario"}):
        respuesta = admin.patch("/api/usuarios/admin", json=cuerpo)
        assert respuesta.status_code == 409, cuerpo
        assert codigo_de_error(respuesta) == "ULTIMO_ADMINISTRADOR"
    assert admin.get("/api/usuarios").status_code == 200  # sigue dentro

    # Con otro administrador activo ya se puede, y quien se quita el papel pierde
    # el acceso a la administración en su siguiente petición.
    assert admin.patch("/api/usuarios/beto", json={"papel": "administrador"}).status_code == 200
    quitado = admin.patch("/api/usuarios/admin", json={"papel": "usuario"})
    assert quitado.status_code == 200
    assert admin.get("/api/usuarios").status_code == 403
    assert admin.get("/api/algoritmos").status_code == 200  # sigue siendo un usuario

    # Y ahora el único es beto: no puede desactivarse.
    beto = nuevo_navegador()
    entrar(beto, "beto", CLAVE_BETO)
    assert beto.patch("/api/usuarios/beto", json={"activo": False}).status_code == 409


# --- Desbloquear ------------------------------------------------------------


def test_desbloquear(admin: TestClient) -> None:
    intruso = nuevo_navegador()
    for _ in range(ajustes.intentos_antes_de_bloquear + 1):
        intruso.post("/api/acceso/entrar", json={"usuario": "ana", "contrasena": "equivocada-1"})
    bloqueada = intruso.post("/api/acceso/entrar", json={"usuario": "ana", "contrasena": CLAVE_ANA})
    assert bloqueada.status_code == 403
    assert codigo_de_error(bloqueada) == "CUENTA_BLOQUEADA"
    filas = {f["usuario"]: f for f in admin.get("/api/usuarios").json()}
    assert filas["ana"]["bloqueado_hasta"] is not None

    respuesta = admin.post("/api/usuarios/ana/desbloquear")
    assert respuesta.status_code == 200
    assert respuesta.json()["bloqueado_hasta"] is None
    entrar(intruso, "ana", CLAVE_ANA)
    assert admin.post("/api/usuarios/nadie/desbloquear").status_code == 404


def test_desbloquear_limpia_todos_los_equipos(admin: TestClient) -> None:
    """Bloqueada desde dos equipos: la lista la da por bloqueada y desbloquear la libera
    en los dos."""
    equipos = [TestClient(app, client=(ip, 50000)) for ip in ("192.168.1.31", "192.168.1.32")]
    for equipo in equipos:
        for _ in range(ajustes.intentos_antes_de_bloquear):
            equipo.post("/api/acceso/entrar", json={"usuario": "ana", "contrasena": "equivocada-1"})
        bloqueada = equipo.post(
            "/api/acceso/entrar", json={"usuario": "ana", "contrasena": CLAVE_ANA}
        )
        assert codigo_de_error(bloqueada) == "CUENTA_BLOQUEADA"
    filas = {f["usuario"]: f for f in admin.get("/api/usuarios").json()}
    assert filas["ana"]["bloqueado_hasta"] is not None
    assert filas["beto"]["bloqueado_hasta"] is None
    assert admin.post("/api/usuarios/ana/desbloquear").json()["bloqueado_hasta"] is None
    for equipo in equipos:
        entrar(equipo, "ana", CLAVE_ANA)


def test_la_lista_no_muestra_bloqueado_un_equipo(admin: TestClient) -> None:
    """El tope por equipo no es de ninguna cuenta: nadie sale «bloqueada» en la lista."""
    atacante = TestClient(app, client=("192.168.1.31", 50000))
    for i in range(ajustes.intentos_por_equipo):
        atacante.post("/api/acceso/entrar", json={"usuario": f"nadie{i}", "contrasena": "x" * 10})
    assert (
        atacante.post("/api/acceso/entrar", json={"usuario": "ana", "contrasena": CLAVE_ANA})
    ).status_code == 429
    filas = admin.get("/api/usuarios").json()
    assert all(f["bloqueado_hasta"] is None for f in filas)


# --- Validación -------------------------------------------------------------


def test_validacion(admin: TestClient) -> None:
    casos: list[tuple[dict[str, Any], str]] = [
        ({"usuario": "luis", "nombre": "Luis", "papel": "superusuario"}, "DATOS_INVALIDOS"),
        ({"usuario": "luis perez", "nombre": "Luis", "papel": "usuario"}, "USUARIO_NO_VALIDO"),
        ({"usuario": " luis", "nombre": "Luis", "papel": "usuario"}, "USUARIO_NO_VALIDO"),
        ({"usuario": "lu", "nombre": "Luis", "papel": "usuario"}, "USUARIO_NO_VALIDO"),
        ({"usuario": "luis", "nombre": "x" * 81, "papel": "usuario"}, "USUARIO_NO_VALIDO"),
        ({"usuario": "luis", "nombre": "   ", "papel": "usuario"}, "USUARIO_NO_VALIDO"),
        ({"usuario": "luis", "papel": "usuario"}, "DATOS_INVALIDOS"),
        ({"usuario": "x" * 5000, "nombre": "Luis", "papel": "usuario"}, "DATOS_INVALIDOS"),
        ({"usuario": "luis", "nombre": "x" * 5000, "papel": "usuario"}, "DATOS_INVALIDOS"),
    ]
    for cuerpo, codigo in casos:
        respuesta = admin.post("/api/usuarios", json=cuerpo)
        assert respuesta.status_code == 422, cuerpo
        assert codigo_de_error(respuesta) == codigo, cuerpo
        assert respuesta.json()["error"]["mensaje"]
    assert acceso.almacenes()[0].obtener("luis") is None
    modificaciones: list[tuple[dict[str, Any], str]] = [
        ({"papel": "otro"}, "DATOS_INVALIDOS"),
        ({"activo": "quizás"}, "DATOS_INVALIDOS"),
        ({"nombre": "x" * 81}, "USUARIO_NO_VALIDO"),
        ({"nombre": ""}, "DATOS_INVALIDOS"),
        ({"nombre": "   "}, "USUARIO_NO_VALIDO"),
    ]
    for cuerpo, codigo in modificaciones:
        respuesta = admin.patch("/api/usuarios/ana", json=cuerpo)
        assert respuesta.status_code == 422, cuerpo
        assert codigo_de_error(respuesta) == codigo, cuerpo


def test_las_respuestas_con_contrasena_no_se_almacenan(admin: TestClient) -> None:
    alta = admin.post(
        "/api/usuarios", json={"usuario": "luis", "nombre": "Luis", "papel": "usuario"}
    )
    restablecida = admin.post("/api/usuarios/ana/restablecer")
    listado = admin.get("/api/usuarios")
    yo = admin.get("/api/acceso/yo")
    for respuesta in (alta, restablecida, listado, yo):
        assert respuesta.headers["cache-control"] == "no-store"


def test_desactivar_cancela_las_tareas_de_esa_persona(
    admin: TestClient, otro_cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # La segunda tarea sólo espera en cola si hay un único hilo pesado (un pesado
    # nunca entra en el ligero): se fija aquí en vez de depender de ``hilos_pesados``,
    # que vale 2. Los hilos se recrean con ese valor al lanzar la primera.
    monkeypatch.setattr(registro_tareas, "_hilos_pesados", 1)
    registro_tareas.cerrar()
    entrar(otro_cliente, "ana", CLAVE_ANA)
    identificador = otro_cliente.post("/api/sesion").json()["identificador"]
    sesion = gestor.obtener_de(identificador, "ana")
    en_marcha = threading.Event()

    def larga(informar: Callable[[str, int, int], None]) -> str:
        en_marcha.set()
        for hecho in range(1000):
            informar("trabajando", hecho, 1000)
            time.sleep(0.01)
        return "resultado"

    def en_cola(informar: Callable[[str, int, int], None]) -> str:
        return "resultado"  # no llama al informador: sólo la comprobación inicial la para

    primera = registro_tareas.lanzar(sesion, larga, "prueba", dueno="ana")
    segunda = registro_tareas.lanzar(sesion, en_cola, "prueba", dueno="ana")
    assert en_marcha.wait(5)

    assert admin.patch("/api/usuarios/ana", json={"activo": False}).status_code == 200

    for tarea in (primera, segunda):
        for _ in range(200):
            if tarea.estado in (ESTADO_COMPLETADO, ESTADO_ERROR):
                break
            time.sleep(0.05)
        assert tarea.estado == ESTADO_ERROR
        assert tarea.codigo_error == "TAREA_CANCELADA"
        assert tarea.resultado is None


# --- Registros --------------------------------------------------------------


def _registro(argumentos: tuple[object, ...], formato: str) -> logging.LogRecord:
    return logging.LogRecord("uvicorn.access", logging.INFO, __file__, 0, formato, argumentos, None)


def test_el_registro_de_accesos_no_lleva_el_usuario() -> None:
    filtro = DepurarIdentificadores()
    registro = _registro(
        ("127.0.0.1:1", "POST", "/api/usuarios/ana.lopez/restablecer", "1.1", 200),
        '%s - "%s %s HTTP/%s" %d',
    )
    assert filtro.filter(registro)
    texto = registro.getMessage()
    assert "ana.lopez" not in texto
    assert "/api/usuarios/<usuario>/restablecer" in texto

    con_consulta = _registro(("/api/usuarios/beto?x=1",), "%s")
    filtro.filter(con_consulta)
    assert con_consulta.getMessage() == "/api/usuarios/<usuario>?x=<…>"
    # Mayúsculas en la ruta: el servidor distingue, pero el registro no se fía.
    mayusculas = _registro(("/API/USUARIOS/ana",), "%s")
    filtro.filter(mayusculas)
    assert "ana" not in mayusculas.getMessage()
    # El listado, sin segmento de usuario, queda tal cual.
    lista = _registro(("/api/usuarios",), "%s")
    filtro.filter(lista)
    assert lista.getMessage() == "/api/usuarios"


def test_el_filtro_esta_puesto_en_el_registro_de_uvicorn() -> None:
    filtros = logging.getLogger("uvicorn.access").filters
    assert any(isinstance(f, DepurarIdentificadores) for f in filtros)


def test_desbloquear_a_quien_no_existe_no_deja_registro(
    admin: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="cruce_fuzzy")
    assert admin.post("/api/usuarios/nadie/desbloquear").status_code == 404
    assert not [r for r in caplog.records if "desbloqueado" in r.getMessage()]


def test_los_registros_de_la_administracion_no_llevan_nombres(
    admin: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    temporal = admin.post(
        "/api/usuarios",
        json={"usuario": "luisa.unica", "nombre": "Luisa Única", "papel": "usuario"},
    ).json()["contrasena_temporal"]
    admin.post("/api/usuarios/luisa.unica/restablecer")
    admin.patch("/api/usuarios/luisa.unica", json={"activo": False})
    admin.post("/api/usuarios/luisa.unica/desbloquear")
    propios = [r for r in caplog.records if r.name.startswith("cruce_fuzzy")]
    assert propios
    # Los de httpx son del cliente de pruebas (llevan la dirección), no del servidor.
    for registro in propios:
        mensaje = registro.getMessage().lower()
        assert "luisa" not in mensaje and "única" not in mensaje
        assert temporal.lower() not in mensaje

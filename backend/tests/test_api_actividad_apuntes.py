"""Lo que apuntan en el registro de actividad el acceso, la administración, la consola,
los archivos, las descargas, consolidar, los trabajos y las sesiones de trabajo.

Cada prueba hace la acción por la API (o con el comando de consola) y mira la
tabla ``actividad`` tal como quedó: quién, desde qué equipo, qué y sobre quién,
y que nunca entre una contraseña, un valor de celda ni un nombre de columna.
"""

from __future__ import annotations

import getpass
import hashlib
import sqlite3
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from config import ajustes
from errores import ServidorOcupado, SesionNoEncontrada
from herramientas import usuarios as herramienta
from main import app
from rutas import dependencias
from servicios import acceso, actividad, usuarios
from servicios.actividad import AlmacenActividad, FilaActividad, FiltroActividad
from servicios.base_datos import abrir_base
from servicios.entradas import AlmacenEntradas
from servicios.sesiones import gestor
from tests.ayudantes_salida import esperar_descarga, generar_descarga, lanzar_descarga
from tests.conftest import (
    CLAVE_ANA,
    CLAVE_BETO,
    CLAVE_NUEVA,
    _preparar_control,
    crear_xlsx,
    entrar,
    escribir_csv,
)

CLAVE_ADMIN = "clave-de-admin-1"
CLAVE_ESCRITA = "clave-escrita-luis-1"
CLAVE_CONSOLA = "clave-de-consola-1"
MAL = "no-es-la-clave-1"


def apuntes() -> list[FilaActividad]:
    """Todos los apuntes, del más viejo al más nuevo."""
    return list(reversed(acceso.actividad().consultar(FiltroActividad(), 500)))


def de_tipo(tipo: str) -> list[FilaActividad]:
    return [a for a in apuntes() if a.tipo == tipo]


def texto_de_la_tabla(ruta: Path) -> str:
    """Todo lo que hay en la tabla ``actividad``, como texto, para buscar en él."""
    conexion = sqlite3.connect(ruta)
    try:
        filas = conexion.execute("SELECT * FROM actividad").fetchall()
    finally:
        conexion.close()
    return "\n".join(repr(fila) for fila in filas)


@pytest.fixture
def admin(cliente: TestClient) -> TestClient:
    entrar(cliente, "admin", CLAVE_ADMIN)
    return cliente


@pytest.fixture
def reintento_corto(monkeypatch: pytest.MonkeyPatch) -> None:
    """Los apuntes «sin fallar» reintentan 0,2 s en vez de 5: las pruebas no esperan."""
    original = AlmacenActividad.apuntar_con_reintento

    def corto(self: AlmacenActividad, apunte: actividad.Apunte, segundos: float = 5.0) -> bool:
        return original(self, apunte, segundos=0.2)

    monkeypatch.setattr(AlmacenActividad, "apuntar_con_reintento", corto)


def base_ocupada(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ningún apunte se puede escribir: ni en su propia transacción ni dentro de otra.

    Dentro de la transacción del cambio falla como falla SQLite de verdad
    (``OperationalError``), para que ``transaccion`` lo deshaga todo.
    """

    def ocupada(self: AlmacenActividad, apunte: actividad.Apunte) -> int:
        raise ServidorOcupado("El servidor está ocupado; vuelva a intentarlo en unos segundos.")

    def bloqueada(
        self: AlmacenActividad, conexion: sqlite3.Connection, apunte: actividad.Apunte
    ) -> int:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(AlmacenActividad, "apuntar", ocupada)
    monkeypatch.setattr(AlmacenActividad, "apuntar_en", bloqueada, raising=False)


# --- Acceso -------------------------------------------------------------------


def test_entrada_con_ip(cliente: TestClient) -> None:
    entrar(cliente)
    (apunte,) = de_tipo("ENTRADA")
    assert apunte.usuario == "ana"
    assert apunte.ip == "testclient"  # el ``client.host`` del TestClient
    assert apunte.resultado == "bien"
    assert apunte.detalle == {"confianza": 0}


def test_entrada_sin_apunte_no_entra(cliente: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Si no se puede apuntar, no se entra: 503 y sin cookie."""
    base_ocupada(monkeypatch)
    respuesta = cliente.post("/api/acceso/entrar", json={"usuario": "ana", "contrasena": CLAVE_ANA})
    assert respuesta.status_code == 503
    assert respuesta.json()["error"]["codigo"] == "SERVIDOR_OCUPADO"
    assert "set-cookie" not in respuesta.headers
    assert cliente.get("/api/acceso/yo").status_code == 401


def test_entrada_apunta_si_es_de_confianza(cliente: TestClient) -> None:
    respuesta = cliente.post(
        "/api/acceso/entrar", json={"usuario": "ana", "contrasena": CLAVE_ANA, "confiar": True}
    )
    assert respuesta.status_code == 200
    (apunte,) = de_tipo("ENTRADA")
    assert apunte.detalle == {"confianza": 1}


def test_sin_apunte_no_se_entra_tampoco_con_confiar(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    base_ocupada(monkeypatch)
    respuesta = cliente.post(
        "/api/acceso/entrar", json={"usuario": "ana", "contrasena": CLAVE_ANA, "confiar": True}
    )
    assert respuesta.status_code == 503
    assert "set-cookie" not in respuesta.headers


def test_entrada_sin_apunte_conserva_la_anterior(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Volver a entrar sin poder apuntarlo no cierra la entrada que ya tenía el navegador."""
    entrar(cliente)
    base_ocupada(monkeypatch)
    respuesta = cliente.post("/api/acceso/entrar", json={"usuario": "ana", "contrasena": CLAVE_ANA})
    assert respuesta.status_code == 503
    assert cliente.get("/api/acceso/yo").status_code == 200


def test_salida(cliente: TestClient) -> None:
    entrar(cliente)
    assert cliente.post("/api/acceso/salir").status_code == 204
    (apunte,) = de_tipo("SALIDA")
    assert apunte.usuario == "ana"
    assert apunte.ip == "testclient"


def test_salida_sin_apunte_sale_igual_y_lo_cuenta(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch, reintento_corto: None
) -> None:
    """Salir ya ocurrió: no se impide, se reintenta y se cuenta el apunte perdido."""
    entrar(cliente)
    antes = actividad.apuntes_perdidos()
    base_ocupada(monkeypatch)
    assert cliente.post("/api/acceso/salir").status_code == 204
    assert cliente.get("/api/acceso/yo").status_code == 401
    assert actividad.apuntes_perdidos() == antes + 1


def test_entrada_fallida_de_usuario_existente(cliente: TestClient) -> None:
    respuesta = cliente.post("/api/acceso/entrar", json={"usuario": " ANA ", "contrasena": MAL})
    assert respuesta.status_code == 401
    (apunte,) = de_tipo("ENTRADA_FALLIDA")
    assert apunte.usuario == "ana"
    assert apunte.ip == "testclient"
    assert apunte.resultado == "fallo"
    assert apunte.detalle == {"motivo": "CREDENCIALES_INCORRECTAS"}


def test_entrada_fallida_de_usuario_inexistente(cliente: TestClient) -> None:
    """Lo tecleado en el usuario a veces es una contraseña: no se apunta."""
    escrito = "MiClaveSecreta-99"
    respuesta = cliente.post("/api/acceso/entrar", json={"usuario": escrito, "contrasena": MAL})
    assert respuesta.status_code == 401
    (apunte,) = de_tipo("ENTRADA_FALLIDA")
    assert apunte.usuario == ""
    assert apunte.detalle == {"motivo": "CREDENCIALES_INCORRECTAS"}
    texto = texto_de_la_tabla(ajustes.directorio_datos / acceso.NOMBRE_BASE)
    assert escrito not in texto and escrito.lower() not in texto


def test_entrada_fallida_de_cuenta_desactivada_la_guarda(cliente: TestClient) -> None:
    """Desactivada sigue existiendo: lo tecleado es su nombre, no una contraseña."""
    usuarios_, _ = acceso.almacenes()
    usuarios_.modificar("beto", activo=False)
    respuesta = cliente.post(
        "/api/acceso/entrar", json={"usuario": "beto", "contrasena": CLAVE_BETO}
    )
    assert respuesta.status_code == 401
    (apunte,) = de_tipo("ENTRADA_FALLIDA")
    assert apunte.usuario == "beto"


def test_entrada_fallida_hace_el_mismo_trabajo_exista_o_no(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Saber si existe sale de lo que ya se consultaba: ni una consulta ni un scrypt de más."""
    scrypts = 0
    original = usuarios._calcular_scrypt

    def contar_scrypt(*argumentos: Any) -> bytes:
        nonlocal scrypts
        scrypts += 1
        return original(*argumentos)

    monkeypatch.setattr(usuarios, "_calcular_scrypt", contar_scrypt)
    conexion = acceso.conexion_compartida()
    sentencias: list[str] = []

    def trabajo(usuario: str, estado: int = 401) -> tuple[int, int]:
        nonlocal scrypts
        scrypts = 0
        sentencias.clear()
        conexion.set_trace_callback(sentencias.append)
        try:
            respuesta = cliente.post(
                "/api/acceso/entrar", json={"usuario": usuario, "contrasena": MAL}
            )
        finally:
            conexion.set_trace_callback(None)
        assert respuesta.status_code == estado
        return scrypts, len(sentencias)

    def recorrido(usuario: str) -> list[tuple[int, int]]:
        """Los intentos fallidos hasta el que bloquea, el que bloquea y uno con la cuenta ya
        bloqueada."""
        fallos = [trabajo(usuario) for _ in range(ajustes.intentos_antes_de_bloquear - 1)]
        return [*fallos, trabajo(usuario, 403), trabajo(usuario, 403)]

    assert recorrido("ana") == recorrido("nadie")


def test_cuenta_bloqueada(cliente: TestClient) -> None:
    for _ in range(ajustes.intentos_antes_de_bloquear + 1):
        cliente.post("/api/acceso/entrar", json={"usuario": "ana", "contrasena": MAL})
    fallidas = de_tipo("ENTRADA_FALLIDA")
    bloqueadas = de_tipo("CUENTA_BLOQUEADA")
    # El intento que llega al límite bloquea y se apunta; el siguiente, con la
    # cuenta ya bloqueada, ni se evalúa ni se apunta.
    assert len(fallidas) == ajustes.intentos_antes_de_bloquear - 1
    assert len(bloqueadas) == 1
    for apunte in bloqueadas:
        assert apunte.usuario == "ana"
        assert apunte.resultado == "fallo"
        assert apunte.detalle == {"minutos": ajustes.minutos_bloqueo}


@pytest.mark.parametrize("ruta", ["entrar", "contrasena"])
def test_bloqueo_sin_apunte_responde_403_y_cuenta_el_perdido(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch, reintento_corto: None, ruta: str
) -> None:
    """El bloqueo ya está escrito cuando se apunta: con la base ocupada no se puede
    deshacer, así que no es un 503 (la persona creería que no pasó nada) sino el 403 de
    siempre, y el ``CUENTA_BLOQUEADA`` que no se pudo escribir se cuenta como perdido."""
    if ruta == "entrar":
        url, cuerpo = "/api/acceso/entrar", {"usuario": "ana", "contrasena": MAL}
    else:
        entrar(cliente)
        url, cuerpo = "/api/acceso/contrasena", {"actual": MAL, "nueva": CLAVE_NUEVA}
    for _ in range(ajustes.intentos_antes_de_bloquear - 1):
        assert cliente.post(url, json=cuerpo).status_code == 401
    antes = actividad.apuntes_perdidos()
    base_ocupada(monkeypatch)
    respuesta = cliente.post(url, json=cuerpo)
    assert respuesta.status_code == 403
    assert respuesta.json()["error"]["codigo"] == "CUENTA_BLOQUEADA"
    assert actividad.apuntes_perdidos() == antes + 1
    assert de_tipo("CUENTA_BLOQUEADA") == []
    # Y la cuenta queda bloqueada de verdad.
    otra = {"usuario": "ana", "contrasena": CLAVE_ANA}
    assert cliente.post("/api/acceso/entrar", json=otra).status_code == 403


def test_cuenta_bloqueada_de_inexistente_no_guarda_lo_tecleado(cliente: TestClient) -> None:
    for _ in range(ajustes.intentos_antes_de_bloquear + 1):
        cliente.post("/api/acceso/entrar", json={"usuario": "nadie", "contrasena": MAL})
    bloqueadas = de_tipo("CUENTA_BLOQUEADA")
    assert len(bloqueadas) == 1
    assert all(a.usuario == "" for a in bloqueadas)


@pytest.mark.parametrize("usuario", ["ana", "nadie"])
def test_intentos_con_la_cuenta_ya_bloqueada_no_apuntan(cliente: TestClient, usuario: str) -> None:
    """Sólo se apunta el intento que bloquea: los que llegan después no dejan filas."""
    for _ in range(ajustes.intentos_antes_de_bloquear):
        cliente.post("/api/acceso/entrar", json={"usuario": usuario, "contrasena": MAL})
    antes = len(apuntes())
    for _ in range(50):
        respuesta = cliente.post("/api/acceso/entrar", json={"usuario": usuario, "contrasena": MAL})
        assert respuesta.status_code == 403
    assert len(apuntes()) == antes


def test_contrasena_cambiada(cliente: TestClient) -> None:
    entrar(cliente)
    respuesta = cliente.post(
        "/api/acceso/contrasena", json={"actual": CLAVE_ANA, "nueva": CLAVE_NUEVA}
    )
    assert respuesta.status_code == 204
    (apunte,) = de_tipo("CONTRASENA_CAMBIADA")
    assert apunte.usuario == "ana"
    assert apunte.detalle == {}


def test_contrasena_no_cambiada_apunta_el_fallo(cliente: TestClient) -> None:
    entrar(cliente)
    respuesta = cliente.post("/api/acceso/contrasena", json={"actual": MAL, "nueva": CLAVE_NUEVA})
    assert respuesta.status_code == 401
    (apunte,) = de_tipo("CONTRASENA_CAMBIADA")
    assert apunte.usuario == "ana"
    assert apunte.resultado == "fallo"
    assert apunte.detalle == {"motivo": "CREDENCIALES_INCORRECTAS"}


def test_contrasena_mal_que_bloquea_apunta_el_bloqueo(cliente: TestClient) -> None:
    """Como al entrar: el intento fallido que bloquea es un CUENTA_BLOQUEADA y los siguientes,
    nada."""
    entrar(cliente)
    for _ in range(ajustes.intentos_antes_de_bloquear + 1):
        cliente.post("/api/acceso/contrasena", json={"actual": MAL, "nueva": CLAVE_NUEVA})
    fallos = de_tipo("CONTRASENA_CAMBIADA")
    assert len(fallos) == ajustes.intentos_antes_de_bloquear - 1
    assert all(a.resultado == "fallo" for a in fallos)
    (bloqueo,) = de_tipo("CUENTA_BLOQUEADA")
    assert bloqueo.usuario == "ana"
    assert bloqueo.resultado == "fallo"
    assert bloqueo.detalle == {"minutos": ajustes.minutos_bloqueo}


def cerrar_de_falla(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cerrar entradas en una transacción aparte falla (la base, ocupada justo entonces)."""

    def ocupada(self: AlmacenEntradas, usuario: str, salvo: str | None = None) -> int:
        raise ServidorOcupado("El servidor está ocupado; vuelva a intentarlo en unos segundos.")

    monkeypatch.setattr(AlmacenEntradas, "cerrar_de", ocupada)


def test_contrasena_cambiada_cierra_las_otras_entradas_en_su_transaccion(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Las otras entradas se cierran con el cambio, no después: si se cerraran en otra
    transacción y ésa fallara, la del otro navegador (quizá de quien robó la
    contraseña) seguiría viva con la contraseña ya cambiada."""
    otro = TestClient(app)
    entrar(otro)
    entrar(cliente)
    cerrar_de_falla(monkeypatch)
    respuesta = cliente.post(
        "/api/acceso/contrasena", json={"actual": CLAVE_ANA, "nueva": CLAVE_NUEVA}
    )
    assert respuesta.status_code == 204
    assert otro.get("/api/acceso/yo").status_code == 401
    assert cliente.get("/api/acceso/yo").status_code == 200
    (apunte,) = de_tipo("CONTRASENA_CAMBIADA")
    assert apunte.resultado == "bien"


def test_contrasena_sin_apunte_no_cierra_las_otras_entradas(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    otro = TestClient(app)
    entrar(otro)
    entrar(cliente)
    base_ocupada(monkeypatch)
    respuesta = cliente.post(
        "/api/acceso/contrasena", json={"actual": CLAVE_ANA, "nueva": CLAVE_NUEVA}
    )
    assert respuesta.status_code == 503
    assert otro.get("/api/acceso/yo").status_code == 200
    assert cliente.get("/api/acceso/yo").status_code == 200
    usuarios_, _ = acceso.almacenes()
    assert usuarios_.comprobar("ana", CLAVE_ANA).usuario == "ana"


def test_contrasena_sin_apunte_no_cambia(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    entrar(cliente)
    base_ocupada(monkeypatch)
    respuesta = cliente.post(
        "/api/acceso/contrasena", json={"actual": CLAVE_ANA, "nueva": CLAVE_NUEVA}
    )
    assert respuesta.status_code == 503
    usuarios_, _ = acceso.almacenes()
    assert usuarios_.comprobar("ana", CLAVE_ANA).usuario == "ana"


# --- Administración -------------------------------------------------------------


def test_alta(admin: TestClient) -> None:
    respuesta = admin.post(
        "/api/usuarios", json={"usuario": "luis", "nombre": "Luis Gómez", "papel": "usuario"}
    )
    assert respuesta.status_code == 201
    (apunte,) = de_tipo("USUARIO_ALTA")
    assert apunte.usuario == "admin"
    assert apunte.ip == "testclient"
    assert apunte.detalle == {"sobre": "luis"}


def test_alta_sin_apunte_no_crea_la_cuenta(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El cambio y su apunte, juntos o ninguno: sin apunte la cuenta no existe."""
    alta = {"usuario": "luis", "nombre": "Luis Gómez", "papel": "usuario"}
    with monkeypatch.context() as parche:
        base_ocupada(parche)
        respuesta = admin.post("/api/usuarios", json=alta)
        assert respuesta.status_code == 503
        assert respuesta.json()["error"]["codigo"] == "SERVIDOR_OCUPADO"
    usuarios_, _ = acceso.almacenes()
    assert usuarios_.obtener("luis") is None
    # Al reintentar con la base libre no sale «ya existe».
    assert admin.post("/api/usuarios", json=alta).status_code == 201


def test_cambio_de_nombre_y_papel_sin_valores(admin: TestClient) -> None:
    respuesta = admin.patch(
        "/api/usuarios/ana", json={"nombre": "Ana María López", "papel": "administrador"}
    )
    assert respuesta.status_code == 200
    (apunte,) = de_tipo("USUARIO_CAMBIO")
    assert apunte.usuario == "admin"
    assert apunte.detalle == {"sobre": "ana", "cambios": ["nombre", "papel"]}
    texto = texto_de_la_tabla(ajustes.directorio_datos / acceso.NOMBRE_BASE)
    assert "Ana María" not in texto


def test_cambio_que_no_cambia_nada_no_apunta(admin: TestClient) -> None:
    assert admin.patch("/api/usuarios/ana", json={"nombre": "Ana López"}).status_code == 200
    assert de_tipo("USUARIO_CAMBIO") == []


def test_baja_y_reactivacion(admin: TestClient) -> None:
    assert admin.patch("/api/usuarios/beto", json={"activo": False}).status_code == 200
    assert admin.patch("/api/usuarios/beto", json={"activo": True}).status_code == 200
    (baja,) = de_tipo("USUARIO_BAJA")
    (reactivado,) = de_tipo("USUARIO_REACTIVADO")
    assert baja.usuario == reactivado.usuario == "admin"
    assert baja.detalle == reactivado.detalle == {"sobre": "beto"}
    assert de_tipo("USUARIO_CAMBIO") == []


def test_cambio_sin_apunte_no_cambia(admin: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    base_ocupada(monkeypatch)
    respuesta = admin.patch("/api/usuarios/ana", json={"nombre": "Otra", "papel": "administrador"})
    assert respuesta.status_code == 503
    usuarios_, _ = acceso.almacenes()
    ana = usuarios_.obtener("ana")
    assert ana is not None and ana.nombre == "Ana López" and ana.papel == "usuario"


def test_modificar_prepara_los_apuntes_antes_de_la_transaccion(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Resolver el registro y validar los apuntes, antes de abrir la transacción: dentro,
    con el cerrojo tomado, sólo se escribe (un error de programación no llega a medio
    cambio y no se alarga lo que se retiene el cerrojo)."""
    conexion = acceso.conexion_compartida()
    dentro: list[bool] = []
    resolver, validar = dependencias.actividad, dependencias.validar

    def resolver_mirando() -> AlmacenActividad:
        dentro.append(conexion.in_transaction)
        return resolver()

    def validar_mirando(apunte: actividad.Apunte) -> None:
        dentro.append(conexion.in_transaction)
        validar(apunte)

    monkeypatch.setattr(dependencias, "actividad", resolver_mirando)
    monkeypatch.setattr(dependencias, "validar", validar_mirando)
    respuesta = admin.patch("/api/usuarios/beto", json={"nombre": "Otro", "activo": False})
    assert respuesta.status_code == 200
    assert dentro and not any(dentro)
    assert [a.tipo for a in apuntes()][-2:] == ["USUARIO_CAMBIO", "USUARIO_BAJA"]


def test_baja_cierra_sus_entradas_con_el_cambio_y_borra_sus_sesiones(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Las entradas se cierran en la transacción de la baja: si cerrarlas aparte fallara
    tras confirmarla, sus sesiones de trabajo y sus tareas seguirían en el servidor."""
    beto = TestClient(app)
    entrar(beto, "beto", CLAVE_BETO)
    sesion = beto.post("/api/sesion").json()["identificador"]
    cerrar_de_falla(monkeypatch)
    assert admin.patch("/api/usuarios/beto", json={"activo": False}).status_code == 200
    assert beto.get("/api/acceso/yo").status_code == 401
    with pytest.raises(SesionNoEncontrada):
        gestor.obtener(sesion)
    (baja,) = de_tipo("USUARIO_BAJA")
    assert baja.detalle == {"sobre": "beto"}


def test_baja_sin_apunte_no_la_da(admin: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    beto = TestClient(app)
    entrar(beto, "beto", CLAVE_BETO)
    base_ocupada(monkeypatch)
    assert admin.patch("/api/usuarios/beto", json={"activo": False}).status_code == 503
    usuarios_, _ = acceso.almacenes()
    cuenta = usuarios_.obtener("beto")
    assert cuenta is not None and cuenta.activo
    assert beto.get("/api/acceso/yo").status_code == 200


def test_contrasena_restablecida(admin: TestClient) -> None:
    respuesta = admin.post("/api/usuarios/beto/restablecer")
    assert respuesta.status_code == 200
    (apunte,) = de_tipo("CONTRASENA_RESTABLECIDA")
    assert apunte.usuario == "admin"
    assert apunte.detalle == {"sobre": "beto"}


def test_restablecer_sin_apunte_no_la_cambia(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    beto = TestClient(app)
    entrar(beto, "beto", CLAVE_BETO)
    base_ocupada(monkeypatch)
    assert admin.post("/api/usuarios/beto/restablecer").status_code == 503
    # Su entrada sigue abierta: sin apunte no se restablece ni se le cierra nada.
    assert beto.get("/api/acceso/yo").status_code == 200
    usuarios_, _ = acceso.almacenes()
    assert not usuarios_.comprobar("beto", CLAVE_BETO).debe_cambiar


def test_desbloquear_sin_apunte_sigue_bloqueada(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    otro = TestClient(app)
    for _ in range(ajustes.intentos_antes_de_bloquear):
        otro.post("/api/acceso/entrar", json={"usuario": "beto", "contrasena": MAL})
    base_ocupada(monkeypatch)
    assert admin.post("/api/usuarios/beto/desbloquear").status_code == 503
    usuarios_, _ = acceso.almacenes()
    beto = usuarios_.obtener("beto")
    assert beto is not None and beto.bloqueado_hasta is not None


def test_usuario_desbloqueado(admin: TestClient) -> None:
    otro = TestClient(app)
    for _ in range(ajustes.intentos_antes_de_bloquear):
        otro.post("/api/acceso/entrar", json={"usuario": "beto", "contrasena": MAL})
    assert admin.post("/api/usuarios/beto/desbloquear").status_code == 200
    (apunte,) = de_tipo("USUARIO_DESBLOQUEADO")
    assert apunte.usuario == "admin"
    assert apunte.detalle == {"sobre": "beto"}


def test_lo_que_falla_no_apunta(admin: TestClient) -> None:
    assert admin.post("/api/usuarios/nadie/restablecer").status_code == 404
    assert admin.post("/api/usuarios/nadie/desbloquear").status_code == 404
    assert admin.patch("/api/usuarios/admin", json={"activo": False}).status_code == 409
    assert [a.tipo for a in apuntes()] == ["ENTRADA"]


# --- Consola del servidor --------------------------------------------------------


@pytest.fixture
def consola(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """El comando de consola sobre una base nueva, con el control todavía apagado."""
    monkeypatch.setattr(ajustes, "directorio_datos", tmp_path / "datos")
    monkeypatch.setattr(ajustes, "scrypt_n", 2**4)
    monkeypatch.setattr(getpass, "getpass", lambda _mensaje="": CLAVE_CONSOLA)
    yield tmp_path / "datos" / acceso.NOMBRE_BASE


def apuntes_de(ruta: Path) -> list[FilaActividad]:
    conexion = abrir_base(ruta)
    try:
        almacen = AlmacenActividad(conexion, threading.Lock())
        return list(reversed(almacen.consultar(FiltroActividad(), 500)))
    finally:
        conexion.close()


def test_consola_administrador_creado(consola: Path) -> None:
    assert herramienta.main(["crear-administrador", "--usuario", "Admin"]) == 0
    (apunte,) = apuntes_de(consola)
    assert apunte.tipo == "CONSOLA_ADMINISTRADOR_CREADO"
    assert apunte.usuario == "consola"
    assert apunte.ip == ""
    assert apunte.detalle == {"sobre": "admin"}


def test_consola_contrasena_puesta(consola: Path) -> None:
    assert herramienta.main(["crear-administrador", "--usuario", "admin"]) == 0
    assert herramienta.main(["poner-contrasena", " ADMIN "]) == 0
    _, apunte = apuntes_de(consola)
    assert apunte.tipo == "CONSOLA_CONTRASENA_PUESTA"
    assert apunte.usuario == "consola"
    assert apunte.detalle == {"sobre": "admin"}


def test_consola_sin_apunte_no_crea_el_administrador(
    consola: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    base_ocupada(monkeypatch)
    assert herramienta.main(["crear-administrador", "--usuario", "admin"]) == 1
    salida = capsys.readouterr()
    assert "No se hizo ningún cambio" in salida.err
    assert "Traceback" not in salida.err
    assert "Listo" not in salida.out
    conexion = abrir_base(consola)
    try:
        assert not usuarios.AlmacenUsuarios(conexion, threading.Lock()).hay_administrador()
    finally:
        conexion.close()
    assert apuntes_de(consola) == []


def test_consola_sin_apunte_no_pone_la_contrasena(
    consola: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert herramienta.main(["crear-administrador", "--usuario", "admin"]) == 0
    base_ocupada(monkeypatch)
    monkeypatch.setattr(getpass, "getpass", lambda _mensaje="": "otra-de-consola-2")
    assert herramienta.main(["poner-contrasena", "admin"]) == 1
    salida = capsys.readouterr()
    assert "No se hizo ningún cambio" in salida.err
    assert "Listo: la contraseña" not in salida.out
    conexion = abrir_base(consola)
    try:
        almacen = usuarios.AlmacenUsuarios(conexion, threading.Lock())
        assert almacen.comprobar("admin", CLAVE_CONSOLA).usuario == "admin"
    finally:
        conexion.close()


# --- Lo que nunca se apunta --------------------------------------------------------


def test_ninguna_contrasena_en_la_actividad(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    claves = [CLAVE_ADMIN, CLAVE_ANA, CLAVE_BETO, CLAVE_NUEVA, CLAVE_ESCRITA, MAL, CLAVE_CONSOLA]
    otro = TestClient(app)
    otro.post("/api/acceso/entrar", json={"usuario": "ana", "contrasena": MAL})
    otro.post("/api/acceso/entrar", json={"usuario": CLAVE_BETO, "contrasena": MAL})
    entrar(otro, "ana", CLAVE_ANA)
    otro.post("/api/acceso/contrasena", json={"actual": CLAVE_ANA, "nueva": CLAVE_NUEVA})
    otro.post("/api/acceso/salir")
    alta = admin.post(
        "/api/usuarios",
        json={"usuario": "luis", "nombre": "Luis", "papel": "usuario", "contrasena": CLAVE_ESCRITA},
    )
    assert alta.status_code == 201
    propuesta = admin.post(
        "/api/usuarios", json={"usuario": "eva", "nombre": "Eva", "papel": "usuario"}
    )
    claves.append(propuesta.json()["contrasena_temporal"])
    restablecida = admin.post("/api/usuarios/beto/restablecer")
    claves.append(restablecida.json()["contrasena_temporal"])
    ruta = ajustes.directorio_datos / acceso.NOMBRE_BASE
    monkeypatch.setattr(getpass, "getpass", lambda _mensaje="": CLAVE_CONSOLA)
    assert herramienta.main(["poner-contrasena", "luis"]) == 0

    texto = texto_de_la_tabla(ruta)
    assert "CONSOLA_CONTRASENA_PUESTA" in texto and "USUARIO_ALTA" in texto
    for clave in claves:
        assert clave not in texto


def test_control_apagado_no_apunta(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from rutas.dependencias import Apuntador

    _preparar_control(monkeypatch, tmp_path)
    usuarios_, _ = acceso.almacenes()
    usuarios_.crear("admin", "Quien administra", "administrador", CLAVE_ADMIN, False)
    monkeypatch.setattr(ajustes, "autenticacion_activada", False)
    with TestClient(app) as cliente:
        assert (
            cliente.post(
                "/api/acceso/entrar", json={"usuario": "admin", "contrasena": CLAVE_ADMIN}
            ).status_code
            == 404
        )
        assert (
            cliente.post(
                "/api/usuarios", json={"usuario": "luis", "nombre": "Luis", "papel": "usuario"}
            ).status_code
            == 404
        )
        assert cliente.post("/api/sesion").status_code == 201
    Apuntador("admin", "127.0.0.1").apuntar("ENTRADA")
    Apuntador("admin", "127.0.0.1").apuntar_sin_fallar("SALIDA")
    texto = texto_de_la_tabla(ajustes.directorio_datos / acceso.NOMBRE_BASE)
    assert texto == ""
    acceso.cerrar_almacenes()


# --- Archivos, descargas, consolidar, trabajos y sesiones de trabajo ----------------

FILAS_A = [
    ["NOMBRE", "CLAVE"],
    ["José Pérez Muñoz", "007"],
    ["María González", "042"],
    ["Luis Ramírez", "100"],
]
FILAS_B = [["NOMBRE", "EXPEDIENTE"], ["JOSE PEREZ MUNOZ", "EXP-1"], ["MARIA GONZALES", "EXP-2"]]
CONFIG_CONSOLIDAR = {
    "columna_clave_base": "FOLIO",
    "columna_clave_aportacion": "FOLIO",
    "parejas": [{"destino": "DATO", "origen": "DATO"}],
}


@pytest.fixture
def ana(cliente: TestClient) -> TestClient:
    entrar(cliente)
    return cliente


def esperar_apuntes(tipo: str, cuantos: int = 1) -> list[FilaActividad]:
    """Los apuntes de ``tipo`` en cuanto haya ``cuantos`` (o los que haya a los 10 s).

    El fin de un trabajo se apunta en su hilo y después de publicar su estado: el
    sondeo puede ver «completado» un instante antes de que esté el apunte.
    """
    limite = time.monotonic() + 10
    while True:
        encontrados = de_tipo(tipo)
        if len(encontrados) >= cuantos or time.monotonic() > limite:
            return encontrados
        time.sleep(0.02)


def nueva_sesion(cliente: TestClient) -> str:
    respuesta = cliente.post("/api/sesion")
    assert respuesta.status_code == 201
    return str(respuesta.json()["identificador"])


def subir_a(cliente: TestClient, url: str, ruta: Path) -> Any:
    with ruta.open("rb") as fichero:
        return cliente.post(url, files={"archivo": (ruta.name, fichero)})


def esperar_tarea(cliente: TestClient, url: str) -> dict[str, Any]:
    for _ in range(400):
        datos = cliente.get(url).json()
        if datos.get("estado") in ("completado", "error"):
            return dict(datos)
        time.sleep(0.025)
    raise AssertionError("la tarea no terminó a tiempo")


def con_dos(cliente: TestClient, tmp_path: Path) -> str:
    """Una sesión con «padron.csv» en A y «bajas.csv» en B."""
    sesion = nueva_sesion(cliente)
    a = escribir_csv(tmp_path / "padron.csv", FILAS_A)
    b = escribir_csv(tmp_path / "bajas.csv", FILAS_B)
    assert subir_a(cliente, f"/api/sesion/{sesion}/archivos/a", a).status_code == 200
    assert subir_a(cliente, f"/api/sesion/{sesion}/archivos/b", b).status_code == 200
    return sesion


def cruzar(cliente: TestClient, sesion: str, columna: str = "NOMBRE", **extra: Any) -> str:
    respuesta = cliente.post(
        f"/api/sesion/{sesion}/cruce",
        json={"columna_a": columna, "columna_b": columna, "umbral": 80} | extra,
    )
    assert respuesta.status_code == 202, respuesta.text
    tarea = str(respuesta.json()["id_tarea"])
    final = esperar_tarea(cliente, f"/api/sesion/{sesion}/cruce/{tarea}/progreso")
    assert final["estado"] == "completado"
    return tarea


def huella(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


def preparar_consolidacion(cliente: TestClient, tmp_path: Path) -> str:
    """Base «oficial.xlsx» con tres folios sin DATO y un devuelto que rellena los tres."""
    sesion = nueva_sesion(cliente)
    base = crear_xlsx(
        tmp_path / "oficial.xlsx",
        {"Hoja1": [["FOLIO", "DATO"], ["F1", None], ["F2", None], ["F3", None]]},
    )
    devuelto = crear_xlsx(
        tmp_path / "equipo1.xlsx",
        {"Hoja1": [["FOLIO", "DATO"], ["F1", "X1"], ["F2", "X2"], ["F3", "X3"]]},
    )
    url = f"/api/sesion/{sesion}/consolidacion"
    assert subir_a(cliente, f"{url}/base", base).status_code == 200
    assert subir_a(cliente, f"{url}/aportaciones", devuelto).status_code == 200
    assert cliente.post(f"{url}/informe", json=CONFIG_CONSOLIDAR).status_code == 200
    return sesion


# Subidas


def test_subida_apunta_archivo_subido(ana: TestClient, tmp_path: Path) -> None:
    sesion = nueva_sesion(ana)
    ruta = escribir_csv(tmp_path / "padron.csv", FILAS_A)
    assert subir_a(ana, f"/api/sesion/{sesion}/archivos/a", ruta).status_code == 200
    (apunte,) = de_tipo("ARCHIVO_SUBIDO")
    assert (apunte.usuario, apunte.ip, apunte.sesion) == ("ana", "testclient", sesion)
    assert apunte.resultado == "bien"
    assert apunte.detalle == {
        "ranura": "a",
        "archivo": "padron.csv",
        "filas": 3,
        "columnas": 2,
        "bytes": ruta.stat().st_size,
    }


def test_subida_de_base_y_devuelto_apunta(ana: TestClient, tmp_path: Path) -> None:
    sesion = preparar_consolidacion(ana, tmp_path)
    base, devuelto = de_tipo("ARCHIVO_SUBIDO")
    assert base.sesion == devuelto.sesion == sesion
    assert base.detalle["ranura"] == "base"
    assert base.detalle["archivo"] == "oficial.xlsx"
    assert (base.detalle["filas"], base.detalle["columnas"]) == (3, 2)
    assert devuelto.trabajo == "consolidar"
    assert devuelto.detalle["ranura"] == "devuelto"
    assert devuelto.detalle["archivo"] == "equipo1.xlsx"


def test_subida_para_unir_apunta(ana: TestClient, tmp_path: Path) -> None:
    sesion = nueva_sesion(ana)
    ruta = escribir_csv(tmp_path / "enero.csv", FILAS_A)
    assert subir_a(ana, f"/api/sesion/{sesion}/union/archivos", ruta).status_code == 200
    (apunte,) = de_tipo("ARCHIVO_SUBIDO")
    assert apunte.trabajo == "unir"
    assert apunte.detalle["ranura"] == "unir"
    assert apunte.detalle["archivo"] == "enero.csv"


@pytest.mark.parametrize("destino", ["archivos/a", "consolidacion/base", "union/archivos"])
def test_subida_sin_apunte_da_503(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, destino: str
) -> None:
    """Sin apunte el archivo no queda en la sesión: ni descrito ni en el disco."""
    sesion = nueva_sesion(ana)
    ruta = crear_xlsx(tmp_path / "datos.xlsx", {"Hoja1": FILAS_A})
    base_ocupada(monkeypatch)
    respuesta = subir_a(ana, f"/api/sesion/{sesion}/{destino}", ruta)
    assert respuesta.status_code == 503
    assert respuesta.json()["error"]["codigo"] == "SERVIDOR_OCUPADO"
    trabajo = gestor.obtener(sesion)
    assert trabajo.archivos == {}
    assert trabajo.union.archivos == []
    assert list(trabajo.directorio.iterdir()) == []


@pytest.mark.parametrize(
    ("destino", "ranura"), [("archivos/a", "a"), ("consolidacion/base", "base")]
)
def test_subida_que_no_se_guarda_apunta_el_fallo(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, destino: str, ranura: str
) -> None:
    """La subida se apunta antes de publicarla; si después no se puede guardar
    (``ArchivoNoGuardado``), el registro no puede quedarse sólo con el «bien»: se
    apunta además la falla, con el código como motivo."""
    import rutas.archivos as rutas_archivos

    sesion = nueva_sesion(ana)
    ruta = crear_xlsx(tmp_path / "datos.xlsx", {"Hoja1": FILAS_A})
    original = rutas_archivos.os.replace

    def falla(origen: Any, destino_real: Any) -> None:
        if Path(destino_real).name == f"{ranura}.parquet":
            raise OSError(28, "No space left on device")
        original(origen, destino_real)

    monkeypatch.setattr(rutas_archivos.os, "replace", falla)
    respuesta = subir_a(ana, f"/api/sesion/{sesion}/{destino}", ruta)
    assert respuesta.status_code == 500
    assert respuesta.json()["error"]["codigo"] == "ARCHIVO_NO_GUARDADO"
    bien, fallo = de_tipo("ARCHIVO_SUBIDO")
    assert bien.resultado == "bien"
    assert fallo.resultado == "fallo"
    assert fallo.sesion == sesion
    assert fallo.detalle == {
        "ranura": ranura,
        "archivo": "datos.xlsx",
        "motivo": "ARCHIVO_NO_GUARDADO",
    }


@pytest.mark.parametrize("destino", ["union/archivos", "consolidacion/aportaciones"])
def test_una_subida_que_ya_no_cabe_apunta_el_fallo(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, destino: str
) -> None:
    """Si la lista se llena mientras la subida espera (subidas en paralelo), ésta no
    entra. Su ``ARCHIVO_SUBIDO`` ya estaba apuntado en bien: se apunta además la falla,
    con el código del tope como motivo."""
    import rutas.consolidacion as rutas_consolidacion
    import rutas.union as rutas_union

    monkeypatch.setattr(ajustes, "max_aportaciones", 1)
    sesion = nueva_sesion(ana)
    trabajo = gestor.obtener(sesion)
    if destino == "union/archivos":
        lista, modulo, funcion = trabajo.union.archivos, rutas_union, "_huella_contenido"
        ranura, nombre_trabajo = "unir", "unir"
    else:
        base = crear_xlsx(tmp_path / "oficial.xlsx", {"Hoja1": [["FOLIO", "DATO"], ["F1", None]]})
        assert subir_a(ana, f"/api/sesion/{sesion}/consolidacion/base", base).status_code == 200
        lista, modulo = trabajo.consolidacion.aportaciones, rutas_consolidacion
        funcion, ranura, nombre_trabajo = "_huella", "devuelto", "consolidar"
    original = getattr(modulo, funcion)

    def con_otra_a_la_vez(ruta: Path) -> str:
        lista.append("otra")
        return str(original(ruta))

    monkeypatch.setattr(modulo, funcion, con_otra_a_la_vez)
    ruta = crear_xlsx(tmp_path / "equipo1.xlsx", {"Hoja1": [["FOLIO", "DATO"], ["F1", "X"]]})
    respuesta = subir_a(ana, f"/api/sesion/{sesion}/{destino}", ruta)
    assert respuesta.status_code == 400
    assert respuesta.json()["error"]["codigo"] == "CONFIGURACION_INVALIDA"
    bien, fallo = [a for a in de_tipo("ARCHIVO_SUBIDO") if a.detalle["ranura"] == ranura]
    assert bien.resultado == "bien"
    assert fallo.resultado == "fallo"
    assert fallo.trabajo == nombre_trabajo
    assert fallo.detalle == {
        "ranura": ranura,
        "archivo": "equipo1.xlsx",
        "motivo": "CONFIGURACION_INVALIDA",
    }
    assert "equipo1.xlsx" not in {info.nombre_mostrado for info in trabajo.archivos.values()}


def test_devuelto_sin_apunte_no_queda(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion = nueva_sesion(ana)
    base = crear_xlsx(tmp_path / "oficial.xlsx", {"Hoja1": [["FOLIO", "DATO"], ["F1", None]]})
    devuelto = crear_xlsx(tmp_path / "equipo1.xlsx", {"Hoja1": [["FOLIO", "DATO"], ["F1", "X"]]})
    assert subir_a(ana, f"/api/sesion/{sesion}/consolidacion/base", base).status_code == 200
    base_ocupada(monkeypatch)
    respuesta = subir_a(ana, f"/api/sesion/{sesion}/consolidacion/aportaciones", devuelto)
    assert respuesta.status_code == 503
    trabajo = gestor.obtener(sesion)
    assert list(trabajo.archivos) == ["base"]
    assert trabajo.consolidacion.aportaciones == []
    assert sorted(r.stem for r in trabajo.directorio.iterdir()) == ["base", "base"]


# Descargas


def test_descarga_del_cruce_apunta(ana: TestClient, tmp_path: Path) -> None:
    sesion = con_dos(ana, tmp_path)
    tarea = cruzar(ana, sesion)
    salida = generar_descarga(
        ana,
        f"/api/sesion/{sesion}/cruce/{tarea}/salida",
        {"columnas_a": ["NOMBRE"], "columnas_b": ["EXPEDIENTE"], "formato": "csv"},
    )
    assert de_tipo("RESULTADO_DESCARGADO") == []  # generar no es descargar
    assert ana.get(f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}").status_code == 200
    (apunte,) = de_tipo("RESULTADO_DESCARGADO")
    assert (apunte.usuario, apunte.trabajo, apunte.sesion) == ("ana", "cruzar", sesion)
    assert apunte.detalle == {"archivo": "cruce_padron.csv", "formato": "csv"}


def test_descarga_del_cruce_revisado_apunta_cuantas_decisiones(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cuántas, nunca cuáles: ni las filas ni sus valores."""
    sesion = con_dos(ana, tmp_path)
    tarea = cruzar(ana, sesion)
    salida = generar_descarga(
        ana,
        f"/api/sesion/{sesion}/cruce/{tarea}/salida",
        {
            "columnas_a": ["NOMBRE"],
            "formato": "csv",
            "decisiones": [
                {"indice_a": 0, "accion": "quitar"},
                {"indice_a": 1, "accion": "confirmar"},
            ],
        },
    )
    lanzado = de_tipo("TRABAJO_LANZADO")[-1]
    archivos = ["padron.csv", "bajas.csv"]
    assert lanzado.detalle == {"archivos": archivos, "formato": "csv", "decisiones": 2}
    url = f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}"
    with monkeypatch.context() as parche:
        base_ocupada(parche)
        assert ana.get(url).status_code == 503
    assert ana.get(url).status_code == 200
    (apunte,) = de_tipo("RESULTADO_DESCARGADO")
    assert apunte.detalle == {"archivo": "cruce_padron.csv", "formato": "csv", "decisiones": 2}


def test_el_archivo_depurado_apunta_cuantas_filas_se_quitaron(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cuántas, nunca cuáles ni de qué grupo."""
    sesion = nueva_sesion(ana)
    filas = [["NOMBRE"], ["Ana Ruiz"], ["ANA RUIZ"], ["Luis Gil"], ["LUIS GIL"], ["luis gil"]]
    ruta = escribir_csv(tmp_path / "padron.csv", filas)
    assert subir_a(ana, f"/api/sesion/{sesion}/archivos/a", ruta).status_code == 200
    base = f"/api/sesion/{sesion}/duplicados"
    tarea = ana.post(base, json={"columna": "NOMBRE"}).json()["id_tarea"]
    while ana.get(f"{base}/{tarea}/progreso").json()["estado"] != "completado":
        time.sleep(0.02)
    cuerpo = {
        "formato": "csv",
        "filas": "depurado",
        "decisiones": [{"grupo": 2, "conservar": [3]}],
    }
    antes = len(de_tipo("TRABAJO_LANZADO"))
    with monkeypatch.context() as parche:
        base_ocupada(parche)
        assert ana.post(f"{base}/{tarea}/salida", json=cuerpo).status_code == 503
    assert len(de_tipo("TRABAJO_LANZADO")) == antes
    salida = generar_descarga(ana, f"{base}/{tarea}/salida", cuerpo)
    cifras = {"formato": "csv", "decisiones": 1, "quitadas": 3}
    assert de_tipo("TRABAJO_LANZADO")[-1].detalle == {"archivos": ["padron.csv"]} | cifras
    url = f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}"
    with monkeypatch.context() as parche:
        base_ocupada(parche)
        assert ana.get(url).status_code == 503
    assert ana.get(url).status_code == 200
    (apunte,) = de_tipo("RESULTADO_DESCARGADO")
    assert apunte.detalle == {"archivo": "padron_depurado.csv"} | cifras


def test_revisar_apunta_cuantos_problemas(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cuántos, nunca cuáles, ni en qué columna, ni por qué."""
    sesion = nueva_sesion(ana)
    ruta = escribir_csv(tmp_path / "padron.csv", [["CLAVE_SECRETA"], ["1000"], ["VALOR_SECRETO"]])
    assert subir_a(ana, f"/api/sesion/{sesion}/archivos/a", ruta).status_code == 200
    base = f"/api/sesion/{sesion}/revision"
    cuerpo = {"columnas": [{"nombre": "CLAVE_SECRETA", "revision": "cp"}]}
    with monkeypatch.context() as parche:
        base_ocupada(parche)
        assert ana.post(base, json=cuerpo).status_code == 503
    assert not de_tipo("TRABAJO_LANZADO")
    tarea = ana.post(base, json=cuerpo).json()["id_tarea"]
    assert esperar_tarea(ana, f"{base}/{tarea}/progreso")["estado"] == "completado"
    (lanzado,) = de_tipo("TRABAJO_LANZADO")
    assert lanzado.trabajo == "revisar"
    assert lanzado.detalle == {"archivos": ["padron.csv"], "columnas": 1}
    (terminado,) = esperar_apuntes("TRABAJO_TERMINADO")
    assert terminado.detalle == {**lanzado.detalle, "filas": 2, "errores": 1, "por_confirmar": 1}
    salida = generar_descarga(ana, f"{base}/{tarea}/salida", {"formato": "lista"})
    url = f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}"
    with monkeypatch.context() as parche:
        base_ocupada(parche)
        assert ana.get(url).status_code == 503
    assert ana.get(url).status_code == 200
    (apunte,) = de_tipo("RESULTADO_DESCARGADO")
    assert apunte.detalle == {"archivo": "padron_problemas.xlsx", "formato": "xlsx"}


def test_descarga_sin_apunte_no_se_entrega(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion = con_dos(ana, tmp_path)
    tarea = cruzar(ana, sesion)
    salida = generar_descarga(
        ana,
        f"/api/sesion/{sesion}/cruce/{tarea}/salida",
        {"columnas_a": ["NOMBRE"], "columnas_b": [], "formato": "xlsx"},
    )
    url = f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}"
    with monkeypatch.context() as parche:
        base_ocupada(parche)
        respuesta = ana.get(url)
    assert respuesta.status_code == 503
    assert respuesta.json()["error"]["codigo"] == "SERVIDOR_OCUPADO"
    # Sin marca de «entregándose»: el barrido la podrá borrar si nadie la pide.
    assert gestor.obtener(sesion).descargas[salida["id_descarga"]].sirviendo is False
    # No se entregó ni se borró: se puede pedir otra vez.
    assert ana.get(url).status_code == 200
    assert len(de_tipo("RESULTADO_DESCARGADO")) == 1


def test_separar_apunta_el_trabajo_y_la_descarga(ana: TestClient, tmp_path: Path) -> None:
    sesion = nueva_sesion(ana)
    base = crear_xlsx(
        tmp_path / "padron.xlsx",
        {"Hoja1": [["ZONA", "NOMBRE"], ["N", "a"], ["S", "b"], ["N", "c"]]},
    )
    url = f"/api/sesion/{sesion}/consolidacion"
    assert subir_a(ana, f"{url}/base", base).status_code == 200
    respuesta = ana.post(f"{url}/separar", json={"columnas": ["ZONA"]})
    assert respuesta.status_code == 202, respuesta.text
    tarea = respuesta.json()["id_tarea"]
    assert esperar_tarea(ana, f"{url}/separar/{tarea}/progreso")["estado"] == "completado"
    resultado = ana.get(f"{url}/separar/{tarea}/resultado").json()
    assert ana.get(f"/api/sesion/{sesion}/descargas/{resultado['id_descarga']}").status_code == 200

    (lanzado,) = de_tipo("TRABAJO_LANZADO")
    assert (lanzado.trabajo, lanzado.sesion) == ("separar", sesion)
    assert lanzado.detalle == {"archivos": ["padron.xlsx"], "columnas": 1}
    (terminado,) = esperar_apuntes("TRABAJO_TERMINADO")
    assert terminado.resultado == "bien"
    assert terminado.detalle == {**lanzado.detalle, "archivos_generados": 2}
    (descargado,) = de_tipo("RESULTADO_DESCARGADO")
    assert descargado.trabajo == "separar"
    assert descargado.detalle == {"archivo": "padron_separado.zip", "formato": "zip"}


# Consolidar


def test_consolidar_aplicar_y_deshacer_apunta(ana: TestClient, tmp_path: Path) -> None:
    sesion = preparar_consolidacion(ana, tmp_path)
    url = f"/api/sesion/{sesion}/consolidacion"
    pagina = ana.post(f"{url}/informe/pagina", json={"limite": 50}).json()
    excluido = pagina["cambios"][0]["identificador"]
    assert ana.post(f"{url}/aplicar", json={"exclusiones": [excluido]}).status_code == 200

    inicio, final = de_tipo("CONSOLIDAR_APLICAR")
    assert inicio.id < final.id
    for apunte in (inicio, final):
        assert (apunte.usuario, apunte.trabajo, apunte.sesion) == ("ana", "consolidar", sesion)
        assert apunte.resultado == "bien"
    cifras = {"base": "oficial.xlsx", "celdas": 2, "filas": 2, "excluidos": 1}
    assert inicio.detalle == {**cifras, "fase": "inicio", "devueltos": ["equipo1.xlsx"]}
    assert final.detalle == {**cifras, "fase": "final"}

    assert ana.post(f"{url}/deshacer").status_code == 200
    inicio, final = de_tipo("CONSOLIDAR_DESHACER")
    assert inicio.detalle == {"base": "oficial.xlsx", "celdas": 2, "fase": "inicio"}
    assert final.detalle == {"base": "oficial.xlsx", "celdas": 2, "fase": "final"}
    assert final.resultado == "bien"


def test_consolidar_sin_apunte_no_escribe(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review Focus 5: sin el primer apunte, el base no cambia y no hay copia «anterior»."""
    sesion = preparar_consolidacion(ana, tmp_path)
    url = f"/api/sesion/{sesion}/consolidacion"
    trabajo = gestor.obtener(sesion)
    origen, parquet = trabajo.ruta_origen("base", ".xlsx"), trabajo.ruta_parquet("base")
    antes = (huella(origen), huella(parquet))
    with monkeypatch.context() as parche:
        base_ocupada(parche)
        respuesta = ana.post(f"{url}/aplicar", json={})
    assert respuesta.status_code == 503
    assert respuesta.json()["error"]["codigo"] == "SERVIDOR_OCUPADO"
    assert (huella(origen), huella(parquet)) == antes
    assert list(trabajo.directorio.glob("anterior_base*")) == []
    estado = ana.get(url).json()
    assert estado["version"] == 0
    assert estado["se_puede_deshacer"] is False
    assert len(estado["aportaciones"]) == 1
    assert de_tipo("CONSOLIDAR_APLICAR") == []
    # Con la base libre, se aplica como siempre.
    assert ana.post(f"{url}/aplicar", json={}).status_code == 200


def test_deshacer_sin_apunte_no_deshace(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion = preparar_consolidacion(ana, tmp_path)
    url = f"/api/sesion/{sesion}/consolidacion"
    assert ana.post(f"{url}/aplicar", json={}).status_code == 200
    trabajo = gestor.obtener(sesion)
    origen = trabajo.ruta_origen("base", ".xlsx")
    antes = huella(origen)
    with monkeypatch.context() as parche:
        base_ocupada(parche)
        assert ana.post(f"{url}/deshacer").status_code == 503
    assert huella(origen) == antes
    estado = ana.get(url).json()
    assert (estado["version"], estado["se_puede_deshacer"]) == (1, True)
    assert de_tipo("CONSOLIDAR_DESHACER") == []


def test_consolidar_que_falla_apunta_el_fallo_con_su_codigo(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from errores import ArchivoCorrupto

    def falla(*_: Any, **__: Any) -> None:
        raise ArchivoCorrupto("La columna 'COLUMNA_QUE_NO_DEBE_SALIR' no cuadra.")

    sesion = preparar_consolidacion(ana, tmp_path)
    monkeypatch.setattr("rutas.consolidacion.escribir_base_actualizada", falla)
    assert ana.post(f"/api/sesion/{sesion}/consolidacion/aplicar", json={}).status_code == 400
    inicio, final = de_tipo("CONSOLIDAR_APLICAR")
    assert inicio.resultado == "bien"
    assert final.resultado == "fallo"
    assert final.detalle["motivo"] == "ARCHIVO_CORRUPTO"
    texto = texto_de_la_tabla(ajustes.directorio_datos / acceso.NOMBRE_BASE)
    assert "COLUMNA_QUE_NO_DEBE_SALIR" not in texto


# Trabajos en segundo plano


def test_cruzar_apunta_lanzado_y_terminado(ana: TestClient, tmp_path: Path) -> None:
    sesion = con_dos(ana, tmp_path)
    cruzar(ana, sesion)
    (lanzado,) = de_tipo("TRABAJO_LANZADO")
    assert (lanzado.usuario, lanzado.trabajo, lanzado.sesion) == ("ana", "cruzar", sesion)
    assert lanzado.detalle == {
        "archivos": ["padron.csv", "bajas.csv"],
        "algoritmo": "token_sort_ratio",
        "umbral": 80,
    }
    (terminado,) = esperar_apuntes("TRABAJO_TERMINADO")
    assert (terminado.usuario, terminado.trabajo, terminado.sesion) == ("ana", "cruzar", sesion)
    assert terminado.resultado == "bien"
    assert terminado.detalle == {
        **lanzado.detalle,
        "filas": 3,
        "coincidencias": 2,
        "sin_coincidencia": 1,
    }


def test_cruzar_por_varios_datos_apunta_cuantos_y_no_cuales(
    ana: TestClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    sesion = nueva_sesion(ana)
    filas = [["NOMBRE", "DOMICILIO_SECRETO"], ["Ana López", "Calle Reservada 7"]]
    for ranura in ("a", "b"):
        ruta = escribir_csv(tmp_path / f"{ranura}.csv", filas)
        assert subir_a(ana, f"/api/sesion/{sesion}/archivos/{ranura}", ruta).status_code == 200
    otro = {"columnas_a": ["DOMICILIO_SECRETO"], "columnas_b": ["DOMICILIO_SECRETO"]}
    cruzar(ana, sesion, otros_datos=[otro])
    (lanzado,) = de_tipo("TRABAJO_LANZADO")
    assert lanzado.detalle["datos_comparados"] == 2
    esperar_apuntes("TRABAJO_TERMINADO")
    texto = texto_de_la_tabla(ajustes.directorio_datos / acceso.NOMBRE_BASE) + caplog.text
    assert "DOMICILIO_SECRETO" not in texto and "Reservada" not in texto


def test_duplicados_apunta_lanzado_y_terminado(ana: TestClient, tmp_path: Path) -> None:
    sesion = nueva_sesion(ana)
    ruta = escribir_csv(
        tmp_path / "padron.csv", [["NOMBRE"], ["Ana López"], ["ANA LOPEZ"], ["Luis Ruiz"]]
    )
    assert subir_a(ana, f"/api/sesion/{sesion}/archivos/a", ruta).status_code == 200
    respuesta = ana.post(f"/api/sesion/{sesion}/duplicados", json={"columna": "NOMBRE"})
    assert respuesta.status_code == 202, respuesta.text
    tarea = respuesta.json()["id_tarea"]
    url = f"/api/sesion/{sesion}/duplicados/{tarea}/progreso"
    assert esperar_tarea(ana, url)["estado"] == "completado"
    (lanzado,) = de_tipo("TRABAJO_LANZADO")
    assert lanzado.trabajo == "duplicados"
    assert lanzado.detalle == {
        "archivos": ["padron.csv"],
        "algoritmo": "token_sort_ratio",
        "umbral": 90,
    }
    (terminado,) = esperar_apuntes("TRABAJO_TERMINADO")
    assert terminado.detalle == {**lanzado.detalle, "filas": 3, "grupos": 1, "duplicados": 2}


def test_comparar_y_su_copia_marcada_apuntan(ana: TestClient, tmp_path: Path) -> None:
    sesion = nueva_sesion(ana)
    original = escribir_csv(
        tmp_path / "septiembre.csv", [["FOLIO", "DATO"], ["1", "x"], ["2", "y"]]
    )
    nueva = crear_xlsx(
        tmp_path / "octubre.xlsx",
        {"Hoja1": [["FOLIO", "DATO"], ["1", "x"], ["2", "z"], ["3", "w"]]},
    )
    assert subir_a(ana, f"/api/sesion/{sesion}/archivos/a", original).status_code == 200
    assert subir_a(ana, f"/api/sesion/{sesion}/archivos/b", nueva).status_code == 200
    url = f"/api/sesion/{sesion}/comparacion"
    respuesta = ana.post(
        url, json={"columna_clave_original": "FOLIO", "columna_clave_nueva": "FOLIO"}
    )
    assert respuesta.status_code == 202, respuesta.text
    tarea = respuesta.json()["id_tarea"]
    assert esperar_tarea(ana, f"{url}/{tarea}/progreso")["estado"] == "completado"
    (terminado,) = esperar_apuntes("TRABAJO_TERMINADO")
    assert terminado.trabajo == "comparar"
    assert terminado.detalle == {
        "archivos": ["septiembre.csv", "octubre.xlsx"],
        "filas": 2,
        "anadidas": 1,
        "quitadas": 0,
        "celdas": 1,
        "columnas_cambiadas_cuenta": 1,
    }

    marcado = ana.post(f"{url}/{tarea}/marcado")
    assert marcado.status_code == 202, marcado.text
    id_marcado = marcado.json()["id_tarea"]
    assert esperar_tarea(ana, f"{url}/marcado/{id_marcado}/progreso")["estado"] == "completado"
    _, lanzado = de_tipo("TRABAJO_LANZADO")
    assert lanzado.trabajo == "comparar"
    assert lanzado.detalle == {"archivos": ["octubre.xlsx"], "formato": "marcado", "celdas": 1}
    _, terminado = esperar_apuntes("TRABAJO_TERMINADO", 2)
    assert terminado.resultado == "bien"
    assert terminado.detalle == lanzado.detalle


def test_unir_y_unir_con_formato_apuntan(ana: TestClient, tmp_path: Path) -> None:
    sesion = nueva_sesion(ana)
    url = f"/api/sesion/{sesion}/union"
    for nombre in ("enero.xlsx", "febrero.xlsx"):
        ruta = crear_xlsx(tmp_path / nombre, {"Hoja1": FILAS_A})
        assert subir_a(ana, f"{url}/archivos", ruta).status_code == 200
    respuesta = ana.post(url, json={})
    assert respuesta.status_code == 202, respuesta.text
    tarea = respuesta.json()["id_tarea"]
    assert esperar_tarea(ana, f"{url}/{tarea}/progreso")["estado"] == "completado"
    (terminado,) = esperar_apuntes("TRABAJO_TERMINADO")
    assert terminado.trabajo == "unir"
    # Las dos columnas y la del archivo de origen.
    assert terminado.detalle == {
        "archivos": ["enero.xlsx", "febrero.xlsx"],
        "filas": 6,
        "columnas": 3,
    }

    formato = ana.post(f"{url}/{tarea}/formato")
    assert formato.status_code == 202, formato.text
    id_formato = formato.json()["id_tarea"]
    assert esperar_tarea(ana, f"{url}/formato/{id_formato}/progreso")["estado"] == "completado"
    _, lanzado = de_tipo("TRABAJO_LANZADO")
    assert lanzado.detalle == {
        "archivos": ["enero.xlsx", "febrero.xlsx"],
        "formato": "con_formato",
        "filas": 6,
    }
    _, terminado = esperar_apuntes("TRABAJO_TERMINADO", 2)
    assert terminado.resultado == "bien"


def test_limpiar_apunta_lanzado_y_terminado(ana: TestClient, tmp_path: Path) -> None:
    sesion = nueva_sesion(ana)
    ruta = crear_xlsx(
        tmp_path / "nombres.xlsx", {"Hoja1": [["NOMBRE"], ["  ana  "], ["luis"], [" eva"]]}
    )
    assert subir_a(ana, f"/api/sesion/{sesion}/archivos/a", ruta).status_code == 200
    url = f"/api/sesion/{sesion}/limpieza"
    respuesta = ana.post(url, json={"columnas": [{"nombre": "NOMBRE"}]})
    assert respuesta.status_code == 202, respuesta.text
    tarea = respuesta.json()["id_tarea"]
    assert esperar_tarea(ana, f"{url}/{tarea}/progreso")["estado"] == "completado"
    (lanzado,) = de_tipo("TRABAJO_LANZADO")
    assert lanzado.trabajo == "limpiar"
    assert lanzado.detalle == {"archivos": ["nombres.xlsx"], "columnas": 1, "formato": "xlsx"}
    (terminado,) = esperar_apuntes("TRABAJO_TERMINADO")
    assert terminado.detalle == {**lanzado.detalle, "filas": 3, "celdas": 2}


_REGLA_ESTADO = {"clase": "valores", "columna": "ESTADO", "tipo": "lista", "valores": ["A", "B"]}


def _sesion_de_reglas(cliente: TestClient, tmp_path: Path) -> str:
    sesion = nueva_sesion(cliente)
    ruta = crear_xlsx(
        tmp_path / "padron.xlsx", {"Hoja1": [["NOMBRE", "ESTADO"], ["Ana", "A"], ["Luis", "B"]]}
    )
    with ruta.open("rb") as fichero:
        respuesta = cliente.post(
            f"/api/sesion/{sesion}/archivos/a",
            files={"archivo": (ruta.name, fichero)},
            data={"trabajo": "reglas"},
        )
    assert respuesta.status_code == 200, respuesta.text
    return sesion


def test_reglas_apunta_con_cifras(ana: TestClient, tmp_path: Path) -> None:
    sesion = _sesion_de_reglas(ana, tmp_path)
    (subido,) = de_tipo("ARCHIVO_SUBIDO")
    assert subido.trabajo == "reglas"
    url = f"/api/sesion/{sesion}/reglas/generar"
    generar_descarga(ana, url, {"reglas": [_REGLA_ESTADO], "proteger": True, "contrasena": "x"})
    (lanzado,) = de_tipo("TRABAJO_LANZADO")
    assert (lanzado.usuario, lanzado.trabajo, lanzado.sesion) == ("ana", "reglas", sesion)
    esperado = {
        "archivos": ["padron.xlsx"],
        "formato": "xlsx",
        "reglas": 1,
        "columnas_con_reglas": 1,
        "protegida": 1,
    }
    assert lanzado.detalle == esperado
    (terminado,) = esperar_apuntes("TRABAJO_TERMINADO")
    assert terminado.resultado == "bien"
    assert terminado.detalle == {**esperado, "filas": 2}
    # Ni la contraseña ni la columna llegan a la tabla.
    texto = texto_de_la_tabla(ajustes.directorio_datos / acceso.NOMBRE_BASE)
    assert "ESTADO" not in texto


def test_reglas_sin_apunte_no_genera(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion = _sesion_de_reglas(ana, tmp_path)
    antes = set(gestor.obtener(sesion).tareas)
    base_ocupada(monkeypatch)
    respuesta = ana.post(f"/api/sesion/{sesion}/reglas/generar", json={"reglas": [_REGLA_ESTADO]})
    assert respuesta.status_code == 503
    assert respuesta.json()["error"]["codigo"] == "SERVIDOR_OCUPADO"
    assert set(gestor.obtener(sesion).tareas) == antes
    assert list(gestor.obtener(sesion).directorio.glob("resultado_*")) == []


def test_un_cruce_rechazado_por_la_exacta_no_se_apunta(ana: TestClient, tmp_path: Path) -> None:
    sesion = con_dos(ana, tmp_path)
    antes = len(apuntes())
    respuesta = ana.post(
        f"/api/sesion/{sesion}/cruce",
        json={
            "columna_a": "NOMBRE",
            "columna_b": "NOMBRE",
            "columna_exacta_a": "CLAVE",
            "columna_exacta_b": "EXPEDIENTE",
        },
    )
    assert respuesta.status_code == 400
    assert "ningún valor en común" in respuesta.json()["error"]["mensaje"]
    assert len(apuntes()) == antes


def test_trabajo_cancelado(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def cruce_lento(*_: Any, progreso: Any, **__: Any) -> None:
        for hecho in range(500):
            progreso("comparando", hecho, 500)
            time.sleep(0.01)

    monkeypatch.setattr("rutas.cruce.ejecutar_cruce", cruce_lento)
    sesion = con_dos(ana, tmp_path)
    respuesta = ana.post(
        f"/api/sesion/{sesion}/cruce", json={"columna_a": "NOMBRE", "columna_b": "NOMBRE"}
    )
    tarea = respuesta.json()["id_tarea"]
    assert ana.delete(f"/api/sesion/{sesion}/cruce/{tarea}").status_code == 204
    assert esperar_tarea(ana, f"/api/sesion/{sesion}/cruce/{tarea}/progreso")["estado"] == "error"
    (terminado,) = esperar_apuntes("TRABAJO_TERMINADO")
    assert terminado.resultado == "cancelado"
    assert terminado.detalle["motivo"] == "TAREA_CANCELADA"


@pytest.mark.parametrize(
    ("error", "codigo"),
    [("columna", "COLUMNA_INEXISTENTE"), ("inesperado", "ERROR_INTERNO")],
)
def test_trabajo_que_falla_apunta_su_codigo_y_no_su_mensaje(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: str, codigo: str
) -> None:
    from errores import ColumnaInexistente

    def falla(*_: Any, **__: Any) -> None:
        if error == "columna":
            raise ColumnaInexistente("La columna 'COLUMNA_QUE_NO_DEBE_SALIR' no existe.")
        raise RuntimeError("COLUMNA_QUE_NO_DEBE_SALIR")

    monkeypatch.setattr("rutas.cruce.ejecutar_cruce", falla)
    sesion = con_dos(ana, tmp_path)
    respuesta = ana.post(
        f"/api/sesion/{sesion}/cruce", json={"columna_a": "NOMBRE", "columna_b": "NOMBRE"}
    )
    tarea = respuesta.json()["id_tarea"]
    assert esperar_tarea(ana, f"/api/sesion/{sesion}/cruce/{tarea}/progreso")["estado"] == "error"
    (terminado,) = esperar_apuntes("TRABAJO_TERMINADO")
    assert terminado.resultado == "fallo"
    assert terminado.detalle["motivo"] == codigo
    texto = texto_de_la_tabla(ajustes.directorio_datos / acceso.NOMBRE_BASE)
    assert "COLUMNA_QUE_NO_DEBE_SALIR" not in texto


def _preparar_via(cliente: TestClient, tmp_path: Path, via: str) -> tuple[str, str, Any]:
    """Una sesión lista para lanzar el trabajo ``via``: la sesión, la dirección y el cuerpo."""
    if via == "cruce":
        sesion = con_dos(cliente, tmp_path)
        cuerpo: Any = {"columna_a": "NOMBRE", "columna_b": "NOMBRE"}
        return sesion, f"/api/sesion/{sesion}/cruce", cuerpo
    sesion = nueva_sesion(cliente)
    if via == "separar":
        base = crear_xlsx(tmp_path / "padron.xlsx", {"Hoja1": [["ZONA"], ["N"], ["S"]]})
        url = f"/api/sesion/{sesion}/consolidacion"
        assert subir_a(cliente, f"{url}/base", base).status_code == 200
        return sesion, f"{url}/separar", {"columnas": ["ZONA"]}
    for nombre in ("enero.csv", "febrero.csv"):
        ruta = escribir_csv(tmp_path / nombre, FILAS_A)
        assert subir_a(cliente, f"/api/sesion/{sesion}/union/archivos", ruta).status_code == 200
    return sesion, f"/api/sesion/{sesion}/union", {}


@pytest.mark.parametrize("via", ["cruce", "separar", "unir"])
def test_trabajo_sin_apunte_no_se_encola(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, via: str
) -> None:
    sesion, url, cuerpo = _preparar_via(ana, tmp_path, via)
    base_ocupada(monkeypatch)
    respuesta = ana.post(url, json=cuerpo)
    assert respuesta.status_code == 503
    assert respuesta.json()["error"]["codigo"] == "SERVIDOR_OCUPADO"
    assert gestor.obtener(sesion).tareas == {}


def _preparar_descarga(cliente: TestClient, tmp_path: Path, via: str) -> tuple[str, str, Any]:
    """Una sesión con el trabajo ``via`` terminado: la sesión, la dirección de su
    descarga generada y el cuerpo con que se pide."""
    if via == "cruzar":
        sesion = con_dos(cliente, tmp_path)
        tarea = cruzar(cliente, sesion)
        return sesion, f"/api/sesion/{sesion}/cruce/{tarea}/salida", {"formato": "csv"}
    if via == "consolidar":
        sesion = preparar_consolidacion(cliente, tmp_path)
        return sesion, f"/api/sesion/{sesion}/consolidacion/descarga", {"modo": "datos"}
    sesion = nueva_sesion(cliente)
    url = f"/api/sesion/{sesion}"
    if via == "duplicados":
        a = escribir_csv(tmp_path / "padron.csv", FILAS_A)
        assert subir_a(cliente, f"{url}/archivos/a", a).status_code == 200
        tarea = cliente.post(f"{url}/duplicados", json={"columna": "NOMBRE"}).json()["id_tarea"]
        final = esperar_tarea(cliente, f"{url}/duplicados/{tarea}/progreso")
        assert final["estado"] == "completado"
        return sesion, f"{url}/duplicados/{tarea}/salida", {"formato": "xlsx"}
    if via == "comparar":
        a = escribir_csv(tmp_path / "padron.csv", FILAS_A)
        b = escribir_csv(tmp_path / "padron_nuevo.csv", [*FILAS_A[:2], ["Otra", "042"]])
        assert subir_a(cliente, f"{url}/archivos/a", a).status_code == 200
        assert subir_a(cliente, f"{url}/archivos/b", b).status_code == 200
        lanzado = cliente.post(
            f"{url}/comparacion",
            json={"columna_clave_original": "CLAVE", "columna_clave_nueva": "CLAVE"},
        )
        tarea = lanzado.json()["id_tarea"]
        final = esperar_tarea(cliente, f"{url}/comparacion/{tarea}/progreso")
        assert final["estado"] == "completado"
        return sesion, f"{url}/comparacion/{tarea}/informe", None
    for nombre in ("enero.csv", "febrero.csv"):
        ruta = escribir_csv(tmp_path / nombre, FILAS_A)
        assert subir_a(cliente, f"{url}/union/archivos", ruta).status_code == 200
    tarea = cliente.post(f"{url}/union", json={}).json()["id_tarea"]
    assert esperar_tarea(cliente, f"{url}/union/{tarea}/progreso")["estado"] == "completado"
    return sesion, f"{url}/union/{tarea}/salida", {"formato": "csv"}


# Lo que apunta la generación de cada descarga: el trabajo de la ruta y el formato
# (nunca un nombre de columna); al terminar, además, cuántas filas salieron.
_APUNTE_DESCARGA: dict[str, dict[str, object]] = {
    "cruzar": {"archivos": ["padron.csv", "bajas.csv"], "formato": "csv"},
    "duplicados": {"archivos": ["padron.csv"], "formato": "xlsx"},
    "unir": {"archivos": ["enero.csv", "febrero.csv"], "formato": "csv"},
    "comparar": {"archivos": ["padron.csv", "padron_nuevo.csv"], "formato": "xlsx"},
    "consolidar": {"base": "oficial.xlsx", "formato": "xlsx"},
}
_FILAS_DESCARGA = {"cruzar": 3, "duplicados": 0, "unir": 6, "comparar": 1, "consolidar": 3}


@pytest.mark.parametrize("via", list(_APUNTE_DESCARGA))
def test_la_generacion_de_cada_descarga_apunta_su_trabajo(
    ana: TestClient, tmp_path: Path, via: str
) -> None:
    sesion, url, cuerpo = _preparar_descarga(ana, tmp_path, via)
    lanzados_antes = len(de_tipo("TRABAJO_LANZADO"))
    # Los trabajos de antes ya terminaron (y lo apuntaron).
    terminados_antes = len(esperar_apuntes("TRABAJO_TERMINADO", lanzados_antes))
    salida = generar_descarga(ana, url, cuerpo)
    lanzado = de_tipo("TRABAJO_LANZADO")[-1]
    assert (lanzado.usuario, lanzado.trabajo, lanzado.sesion) == ("ana", via, sesion)
    assert lanzado.detalle == _APUNTE_DESCARGA[via]
    terminado = esperar_apuntes("TRABAJO_TERMINADO", terminados_antes + 1)[-1]
    assert (terminado.trabajo, terminado.resultado) == (via, "bien")
    assert terminado.detalle == {**_APUNTE_DESCARGA[via], "filas": _FILAS_DESCARGA[via]}
    # Generar no es descargar: eso se apunta al entregarlo, como siempre.
    assert de_tipo("RESULTADO_DESCARGADO") == []
    assert ana.get(f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}").status_code == 200
    (descargado,) = de_tipo("RESULTADO_DESCARGADO")
    assert descargado.trabajo == via


@pytest.mark.parametrize("via", list(_APUNTE_DESCARGA))
def test_descarga_sin_apunte_no_se_genera(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, via: str
) -> None:
    """Sin ``TRABAJO_LANZADO`` la generación no se encola: 503 y ninguna tarea nueva."""
    sesion, url, cuerpo = _preparar_descarga(ana, tmp_path, via)
    antes = set(gestor.obtener(sesion).tareas)
    base_ocupada(monkeypatch)
    respuesta = ana.post(url, json=cuerpo)
    assert respuesta.status_code == 503
    assert respuesta.json()["error"]["codigo"] == "SERVIDOR_OCUPADO"
    assert set(gestor.obtener(sesion).tareas) == antes
    assert list(gestor.obtener(sesion).directorio.glob("resultado_*")) == []


def test_la_descarga_de_otra_persona_no_existe(
    ana: TestClient, otro_cliente: TestClient, tmp_path: Path
) -> None:
    """La generación es de la sesión: para otra persona, lo mismo que si no existiera."""
    _, url, cuerpo = _preparar_descarga(ana, tmp_path, "cruzar")
    id_generacion = lanzar_descarga(ana, url, cuerpo)
    assert esperar_descarga(ana, url, id_generacion)["estado"] == "completado"
    entrar(otro_cliente, "beto", CLAVE_BETO)
    for respuesta in (
        otro_cliente.post(url, json=cuerpo),
        otro_cliente.get(f"{url}/{id_generacion}/progreso"),
        otro_cliente.get(f"{url}/{id_generacion}/resultado"),
    ):
        assert respuesta.status_code == 404
        assert respuesta.json()["error"]["codigo"] == "SESION_NO_ENCONTRADA"
    # A quien la lanzó le sigue funcionando.
    assert ana.get(f"{url}/{id_generacion}/resultado").status_code == 200


def test_fin_de_trabajo_sin_apunte_lo_cuenta(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reintento_corto: None
) -> None:
    """El fin ya ocurrió: la tarea termina bien igual y el apunte se cuenta como perdido."""
    sesion = con_dos(ana, tmp_path)
    original = AlmacenActividad.apuntar

    def solo_el_fin(self: AlmacenActividad, apunte: actividad.Apunte) -> int:
        if apunte.tipo == "TRABAJO_TERMINADO":
            raise ServidorOcupado("ocupada")
        return original(self, apunte)

    monkeypatch.setattr(AlmacenActividad, "apuntar", solo_el_fin)
    antes = actividad.apuntes_perdidos()
    tarea = cruzar(ana, sesion)
    limite = time.monotonic() + 10
    while actividad.apuntes_perdidos() == antes and time.monotonic() < limite:
        time.sleep(0.02)
    assert actividad.apuntes_perdidos() == antes + 1
    assert ana.get(f"/api/sesion/{sesion}/cruce/{tarea}/resumen").status_code == 200
    assert de_tipo("TRABAJO_TERMINADO") == []


# Sesiones de trabajo


def test_terminar_y_borrar_apunta(ana: TestClient) -> None:
    sesion = nueva_sesion(ana)
    assert ana.delete(f"/api/sesion/{sesion}").status_code == 204
    (apunte,) = de_tipo("SESION_BORRADA")
    assert (apunte.usuario, apunte.ip, apunte.sesion) == ("ana", "testclient", sesion)
    assert apunte.detalle == {"dueno": "ana", "motivo": "TERMINAR"}


def test_borrar_la_de_otra_persona_no_apunta(cliente: TestClient, otro_cliente: TestClient) -> None:
    entrar(cliente)
    entrar(otro_cliente, "beto", CLAVE_BETO)
    sesion = nueva_sesion(cliente)
    assert otro_cliente.delete(f"/api/sesion/{sesion}").status_code == 204
    assert de_tipo("SESION_BORRADA") == []
    assert gestor.obtener(sesion).identificador == sesion


def test_terminar_y_borrar_sin_apunte_no_borra(
    ana: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion = nueva_sesion(ana)
    with monkeypatch.context() as parche:
        base_ocupada(parche)
        respuesta = ana.delete(f"/api/sesion/{sesion}")
    assert respuesta.status_code == 503
    assert gestor.obtener(sesion).identificador == sesion


def test_salir_apunta_sus_sesiones_borradas(ana: TestClient) -> None:
    sesiones = {nueva_sesion(ana), nueva_sesion(ana)}
    assert ana.post("/api/acceso/salir").status_code == 204
    borradas = esperar_apuntes("SESION_BORRADA", 2)  # van por la cola de apuntes
    assert {a.sesion for a in borradas} == sesiones
    assert all(a.usuario == "ana" for a in borradas)
    assert all(a.detalle == {"dueno": "ana", "motivo": "SALIDA"} for a in borradas)


def test_baja_apunta_sus_sesiones_borradas(cliente: TestClient, otro_cliente: TestClient) -> None:
    entrar(otro_cliente)
    sesion = nueva_sesion(otro_cliente)
    entrar(cliente, "admin", CLAVE_ADMIN)
    assert cliente.patch("/api/usuarios/ana", json={"activo": False}).status_code == 200
    (apunte,) = esperar_apuntes("SESION_BORRADA")
    assert (apunte.usuario, apunte.sesion) == ("admin", sesion)
    assert apunte.detalle == {"dueno": "ana", "motivo": "BAJA"}


def _caducar(sesion: str) -> None:
    gestor.obtener(sesion).ultimo_acceso -= gestor.minutos_expiracion * 60 + 1


def test_sesion_caducada_en_el_barrido_la_apunta_el_sistema(ana: TestClient) -> None:
    sesion = nueva_sesion(ana)
    _caducar(sesion)
    assert gestor.barrer() == 1
    (apunte,) = esperar_apuntes("SESION_CADUCADA")
    assert (apunte.usuario, apunte.ip, apunte.sesion) == ("sistema", "", sesion)
    assert apunte.detalle == {"dueno": "ana"}
    assert de_tipo("SESION_BORRADA") == []


def test_sesion_caducada_al_pedirla(ana: TestClient) -> None:
    sesion = nueva_sesion(ana)
    _caducar(sesion)
    assert ana.get(f"/api/sesion/{sesion}/archivos/a").status_code == 404
    (apunte,) = esperar_apuntes("SESION_CADUCADA")
    assert (apunte.usuario, apunte.sesion, apunte.detalle) == ("sistema", sesion, {"dueno": "ana"})


def test_sesion_caducada_sin_apunte_se_retira_igual(
    ana: TestClient, monkeypatch: pytest.MonkeyPatch, reintento_corto: None
) -> None:
    sesion = nueva_sesion(ana)
    _caducar(sesion)
    antes = actividad.apuntes_perdidos()
    base_ocupada(monkeypatch)
    assert gestor.barrer() == 1
    assert esperar_perdidos(antes) == antes + 1
    with pytest.raises(SesionNoEncontrada):
        gestor.obtener(sesion)


# Lo que nunca entra


def test_ningun_dato_del_archivo_llega_a_la_actividad(ana: TestClient, tmp_path: Path) -> None:
    """Review Focus 1: cabeceras y valores conocidos, por todo el recorrido; ninguno en la tabla."""
    secretos = [
        "CABECERA_SECRETA_A",
        "CABECERA_SECRETA_B",
        "VALOR_SECRETO_UNO",
        "VALOR_SECRETO_DOS",
        "CLAVE_SECRETA",
        "COLUMNA_SECRETA",
        "FOLIO_SECRETO_1",
        "DATO_SECRETO_NUEVO",
    ]
    sesion = nueva_sesion(ana)
    a = escribir_csv(
        tmp_path / "padron.csv",
        [
            ["CABECERA_SECRETA_A", "CABECERA_SECRETA_B"],
            ["VALOR_SECRETO_UNO", "1"],
            ["VALOR_SECRETO_DOS", "2"],
        ],
    )
    b = escribir_csv(tmp_path / "bajas.csv", [["CABECERA_SECRETA_A"], ["VALOR_SECRETO_UNO"]])
    assert subir_a(ana, f"/api/sesion/{sesion}/archivos/a", a).status_code == 200
    assert subir_a(ana, f"/api/sesion/{sesion}/archivos/b", b).status_code == 200
    tarea = cruzar(ana, sesion, "CABECERA_SECRETA_A")
    salida = generar_descarga(
        ana,
        f"/api/sesion/{sesion}/cruce/{tarea}/salida",
        {"columnas_a": ["CABECERA_SECRETA_A", "CABECERA_SECRETA_B"], "columnas_b": []},
    )
    assert ana.get(f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}").status_code == 200

    otra = nueva_sesion(ana)
    url = f"/api/sesion/{otra}/consolidacion"
    cabecera = ["CLAVE_SECRETA", "COLUMNA_SECRETA"]
    base = crear_xlsx(tmp_path / "oficial.xlsx", {"Hoja1": [cabecera, ["FOLIO_SECRETO_1", None]]})
    devuelto = crear_xlsx(
        tmp_path / "equipo1.xlsx",
        {"Hoja1": [cabecera, ["FOLIO_SECRETO_1", "DATO_SECRETO_NUEVO"]]},
    )
    assert subir_a(ana, f"{url}/base", base).status_code == 200
    assert subir_a(ana, f"{url}/aportaciones", devuelto).status_code == 200
    configuracion = {
        "columna_clave_base": "CLAVE_SECRETA",
        "columna_clave_aportacion": "CLAVE_SECRETA",
        "parejas": [{"destino": "COLUMNA_SECRETA", "origen": "COLUMNA_SECRETA"}],
    }
    assert ana.post(f"{url}/informe", json=configuracion).status_code == 200
    assert ana.post(f"{url}/aplicar", json={}).status_code == 200
    assert ana.post(f"{url}/deshacer").status_code == 200
    descarga = generar_descarga(ana, f"{url}/descarga", {"modo": "formato"})
    assert ana.get(f"/api/sesion/{otra}/descargas/{descarga['id_descarga']}").status_code == 200
    esperar_apuntes("TRABAJO_TERMINADO")

    texto = texto_de_la_tabla(ajustes.directorio_datos / acceso.NOMBRE_BASE)
    for tipo in (
        "ARCHIVO_SUBIDO",
        "TRABAJO_TERMINADO",
        "RESULTADO_DESCARGADO",
        "CONSOLIDAR_APLICAR",
        "CONSOLIDAR_DESHACER",
    ):
        assert tipo in texto
    for secreto in secretos:
        assert secreto not in texto
        assert secreto.lower() not in texto


def test_control_apagado_los_trabajos_no_apuntan(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _preparar_control(monkeypatch, tmp_path)
    usuarios_, _ = acceso.almacenes()
    usuarios_.crear("admin", "Quien administra", "administrador", CLAVE_ADMIN, False)
    monkeypatch.setattr(ajustes, "autenticacion_activada", False)
    with TestClient(app) as cliente:
        sesion = con_dos(cliente, tmp_path)
        tarea = cruzar(cliente, sesion)
        salida = generar_descarga(
            cliente,
            f"/api/sesion/{sesion}/cruce/{tarea}/salida",
            {"columnas_a": ["NOMBRE"], "columnas_b": []},
        )
        descarga = f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}"
        assert cliente.get(descarga).status_code == 200
        _caducar(nueva_sesion(cliente))
        assert gestor.barrer() == 1
        assert cliente.delete(f"/api/sesion/{sesion}").status_code == 204
    texto = texto_de_la_tabla(ajustes.directorio_datos / acceso.NOMBRE_BASE)
    assert texto == ""
    acceso.cerrar_almacenes()


# --- Ronda 1 de la revisión de la tarea 3 -------------------------------------


def esperar_perdidos(antes: int, cuantos: int = 1) -> int:
    """``apuntes_perdidos`` en cuanto haya sumado ``cuantos`` (o lo que haya a los 10 s)."""
    limite = time.monotonic() + 10
    while actividad.apuntes_perdidos() < antes + cuantos and time.monotonic() < limite:
        time.sleep(0.02)
    time.sleep(0.05)  # y que no sume de más
    return actividad.apuntes_perdidos()


def apuntar_lento(monkeypatch: pytest.MonkeyPatch, tipo: str, liberar: threading.Event) -> None:
    """Los apuntes de ``tipo`` esperan a ``liberar`` (como una base ocupada que acaba cediendo)."""
    original = AlmacenActividad.apuntar

    def lento(self: AlmacenActividad, apunte: actividad.Apunte) -> int:
        if apunte.tipo == tipo:
            liberar.wait(3)
        return original(self, apunte)

    monkeypatch.setattr(AlmacenActividad, "apuntar", lento)


# Hallazgo 1: una tarea de una sesión retirada acaba cancelada, no «fallo».


@pytest.mark.parametrize("como", ["terminar", "salir"])
def test_retirar_la_sesion_con_un_trabajo_en_marcha_lo_apunta_cancelado(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, como: str
) -> None:
    """Al retirar la sesión su carpeta se borra y el trabajo falla al leerla: es la
    cancelación pedida, no un ``ERROR_INTERNO`` del trabajo."""
    empezado = threading.Event()

    def cruce_que_lee(*_: Any, progreso: Any, **__: Any) -> None:
        empezado.set()
        limite = time.monotonic() + 10
        while directorio.exists() and time.monotonic() < limite:
            time.sleep(0.01)
        (directorio / "a.parquet").read_bytes()

    monkeypatch.setattr("rutas.cruce.ejecutar_cruce", cruce_que_lee)
    sesion = con_dos(ana, tmp_path)
    directorio = gestor.obtener(sesion).directorio
    respuesta = ana.post(
        f"/api/sesion/{sesion}/cruce", json={"columna_a": "NOMBRE", "columna_b": "NOMBRE"}
    )
    assert respuesta.status_code == 202
    assert empezado.wait(5)
    if como == "terminar":
        assert ana.delete(f"/api/sesion/{sesion}").status_code == 204
    else:
        assert ana.post("/api/acceso/salir").status_code == 204
    (terminado,) = esperar_apuntes("TRABAJO_TERMINADO")
    assert terminado.resultado == "cancelado"
    assert terminado.detalle["motivo"] == "TAREA_CANCELADA"


# Hallazgo 2: un apunte de fin perdido por otra causa que la base ocupada también cuenta.


@pytest.mark.parametrize("fallo", ["cifras", "validacion", "conexion"])
def test_fin_de_trabajo_perdido_por_otro_fallo_lo_cuenta(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fallo: str
) -> None:
    original = dependencias.Apuntador.al_terminar

    def cifras_que_fallan(_valor: Any) -> dict[str, object]:
        raise RuntimeError("DATO_QUE_NO_DEBE_SALIR")

    def cifras_no_validas(_valor: Any) -> dict[str, object]:
        return {"clave_que_no_existe": 1}

    def con_otras_cifras(
        self: dependencias.Apuntador, trabajo: str, sesion: str, detalle: Any, cifras: Any = None
    ) -> Any:
        otras = cifras_que_fallan if fallo == "cifras" else cifras_no_validas
        return original(self, trabajo, sesion, detalle, otras)

    if fallo == "conexion":
        apuntar = AlmacenActividad.apuntar

        def cerrada(self: AlmacenActividad, apunte: actividad.Apunte) -> int:
            if apunte.tipo == "TRABAJO_TERMINADO":
                raise sqlite3.ProgrammingError("Cannot operate on a closed database.")
            return apuntar(self, apunte)

        monkeypatch.setattr(AlmacenActividad, "apuntar", cerrada)
    else:
        monkeypatch.setattr(dependencias.Apuntador, "al_terminar", con_otras_cifras)
    sesion = con_dos(ana, tmp_path)
    antes = actividad.apuntes_perdidos()
    tarea = cruzar(ana, sesion)
    assert esperar_perdidos(antes) == antes + 1
    assert de_tipo("TRABAJO_TERMINADO") == []
    assert ana.get(f"/api/sesion/{sesion}/cruce/{tarea}/resumen").status_code == 200


@pytest.mark.parametrize("fallo", ["almacen", "conexion"])
def test_sesion_caducada_perdida_por_otro_fallo_la_cuenta(
    ana: TestClient, monkeypatch: pytest.MonkeyPatch, fallo: str
) -> None:
    sesion = nueva_sesion(ana)
    _caducar(sesion)
    antes = actividad.apuntes_perdidos()
    if fallo == "almacen":

        def sin_almacen() -> AlmacenActividad:
            raise RuntimeError("Los almacenes están cerrados.")

        monkeypatch.setattr(dependencias, "actividad", sin_almacen)
    else:

        def cerrada(self: AlmacenActividad, apunte: actividad.Apunte) -> int:
            raise sqlite3.ProgrammingError("Cannot operate on a closed database.")

        monkeypatch.setattr(AlmacenActividad, "apuntar", cerrada)
    assert gestor.barrer() == 1
    assert esperar_perdidos(antes) == antes + 1


# Hallazgo 3: los avisos con reintento no frenan el hilo de las tareas ni las peticiones.


def test_un_aviso_de_fin_que_espera_no_frena_la_cola_de_tareas(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El hilo de tareas es uno: si el aviso de fin de la primera esperase a la base,
    la segunda no empezaría hasta entonces."""
    liberar = threading.Event()
    apuntar_lento(monkeypatch, "TRABAJO_TERMINADO", liberar)
    sesion = con_dos(ana, tmp_path)
    try:
        cruzar(ana, sesion)
        respuesta = ana.post(
            f"/api/sesion/{sesion}/cruce", json={"columna_a": "NOMBRE", "columna_b": "NOMBRE"}
        )
        segunda = respuesta.json()["id_tarea"]
        limite = time.monotonic() + 2
        estado = ""
        while estado != "completado" and time.monotonic() < limite:
            estado = ana.get(f"/api/sesion/{sesion}/cruce/{segunda}/progreso").json()["estado"]
            time.sleep(0.02)
        assert estado == "completado"
        assert de_tipo("TRABAJO_TERMINADO") == []  # el primer aviso sigue esperando
    finally:
        liberar.set()
    terminados = esperar_apuntes("TRABAJO_TERMINADO", 2)
    assert [a.resultado for a in terminados] == ["bien", "bien"]


def test_salir_no_espera_a_los_apuntes_de_sus_sesiones(
    ana: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sesiones = {nueva_sesion(ana) for _ in range(3)}
    liberar = threading.Event()
    apuntar_lento(monkeypatch, "SESION_BORRADA", liberar)
    inicio = time.monotonic()
    try:
        assert ana.post("/api/acceso/salir").status_code == 204
        assert time.monotonic() - inicio < 1.5
    finally:
        liberar.set()
    assert {a.sesion for a in esperar_apuntes("SESION_BORRADA", 3)} == sesiones


def test_crear_una_sesion_no_espera_al_apunte_de_las_caducadas(
    ana: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    caducadas = {nueva_sesion(ana) for _ in range(2)}
    for sesion in caducadas:
        _caducar(sesion)
    liberar = threading.Event()
    apuntar_lento(monkeypatch, "SESION_CADUCADA", liberar)
    inicio = time.monotonic()
    try:
        nueva_sesion(ana)  # crear barre antes las caducadas
        assert time.monotonic() - inicio < 1.5
    finally:
        liberar.set()
    assert {a.sesion for a in esperar_apuntes("SESION_CADUCADA", 2)} == caducadas


def test_al_parar_el_servidor_se_escriben_los_apuntes_pendientes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Lo que esperaba en la cola de avisos se escribe antes de cerrar la base."""
    _preparar_control(monkeypatch, tmp_path)
    usuarios_, _ = acceso.almacenes()
    usuarios_.crear("ana", "Ana López", "usuario", CLAVE_ANA, False)
    usuarios_.crear("admin", "Quien administra", "administrador", CLAVE_ADMIN, False)
    original = AlmacenActividad.apuntar

    def lento(self: AlmacenActividad, apunte: actividad.Apunte) -> int:
        if apunte.tipo == "SESION_BORRADA":
            time.sleep(0.3)
        return original(self, apunte)

    monkeypatch.setattr(AlmacenActividad, "apuntar", lento)
    with TestClient(app) as cliente:
        entrar(cliente)
        for _ in range(2):
            nueva_sesion(cliente)
        assert cliente.post("/api/acceso/salir").status_code == 204
    texto = texto_de_la_tabla(ajustes.directorio_datos / acceso.NOMBRE_BASE)
    assert texto.count("SESION_BORRADA") == 2
    acceso.cerrar_almacenes()


# Hallazgo 4: una subida sin apunte deja la ranura como estaba.


def _archivos_de(sesion: str) -> dict[str, str]:
    return {r.name: huella(r) for r in gestor.obtener(sesion).directorio.iterdir()}


def test_subida_sin_apunte_deja_la_ranura_como_estaba(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sesion = nueva_sesion(ana)
    primero = escribir_csv(tmp_path / "padron.csv", FILAS_A)
    assert subir_a(ana, f"/api/sesion/{sesion}/archivos/a", primero).status_code == 200
    antes = _archivos_de(sesion)
    otro = escribir_csv(tmp_path / "bajas.csv", FILAS_B)
    with monkeypatch.context() as parche:
        base_ocupada(parche)
        assert subir_a(ana, f"/api/sesion/{sesion}/archivos/a", otro).status_code == 503
    assert _archivos_de(sesion) == antes
    assert ana.get(f"/api/sesion/{sesion}/archivos/a").json()["nombre_mostrado"] == "padron.csv"


def test_subida_de_base_sin_apunte_no_invalida_la_ronda(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ni la copia para deshacer, ni los devueltos, ni el base anterior se pierden."""
    sesion = preparar_consolidacion(ana, tmp_path)
    url = f"/api/sesion/{sesion}/consolidacion"
    assert ana.post(f"{url}/aplicar", json={}).status_code == 200
    otro = crear_xlsx(tmp_path / "equipo2.xlsx", {"Hoja1": [["FOLIO", "DATO"], ["F1", "Y"]]})
    assert subir_a(ana, f"{url}/aportaciones", otro).status_code == 200
    estado_antes = ana.get(url).json()
    antes = _archivos_de(sesion)
    nuevo = crear_xlsx(tmp_path / "nuevo.xlsx", {"Hoja1": [["FOLIO", "DATO"], ["F9", None]]})
    with monkeypatch.context() as parche:
        base_ocupada(parche)
        assert subir_a(ana, f"{url}/base", nuevo).status_code == 503
    assert _archivos_de(sesion) == antes
    estado = ana.get(url).json()
    assert estado == estado_antes
    assert (estado["version"], estado["se_puede_deshacer"]) == (1, True)
    assert len(estado["aportaciones"]) == 1


# Hallazgo 5: si se cancela quien espera a aplicar, el hilo acaba y apunta lo que pasó.


def test_aplicar_cancelado_a_medias_apunta_lo_que_de_verdad_paso(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si el manejador se cancela (cliente que se va, parada del servidor) mientras el
    hilo escribe, el hilo sigue: el apunte final no puede decir «fallo» de algo que
    terminó bien, ni quedarse el base escrito con la versión sin subir."""
    import asyncio

    from modelos.consolidacion import SolicitudAplicar
    from rutas import consolidacion as rutas_consolidacion

    sesion = preparar_consolidacion(ana, tmp_path)
    trabajo = gestor.obtener(sesion)
    escribiendo = threading.Event()
    seguir = threading.Event()
    original = rutas_consolidacion.escribir_base_actualizada

    def lento(*argumentos: Any, **opciones: Any) -> Any:
        escribiendo.set()
        seguir.wait(5)
        return original(*argumentos, **opciones)

    monkeypatch.setattr(rutas_consolidacion, "escribir_base_actualizada", lento)

    async def aplicar_y_cancelar() -> None:
        tarea = asyncio.create_task(
            rutas_consolidacion.aplicar_cambios(
                trabajo, dependencias.Apuntador("ana", "testclient"), SolicitudAplicar()
            )
        )
        assert await asyncio.to_thread(escribiendo.wait, 5)
        tarea.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tarea
        seguir.set()

    asyncio.run(aplicar_y_cancelar())  # al cerrar el bucle se espera al hilo
    inicio, final = esperar_apuntes("CONSOLIDAR_APLICAR", 2)
    assert inicio.detalle["fase"] == "inicio"
    assert final.detalle["fase"] == "final"
    assert final.resultado == "bien"
    estado = ana.get(f"/api/sesion/{sesion}/consolidacion").json()
    assert (estado["version"], estado["se_puede_deshacer"]) == (1, True)


# Hallazgo 6: la subida dice de qué trabajo es (cada pestaña tiene su sesión).


def _subir_con_trabajo(cliente: TestClient, url: str, ruta: Path, trabajo: str) -> Any:
    with ruta.open("rb") as fichero:
        return cliente.post(url, files={"archivo": (ruta.name, fichero)}, data={"trabajo": trabajo})


@pytest.mark.parametrize(
    ("destino", "trabajo"),
    [
        ("archivos/a", "cruzar"),
        ("archivos/a", "duplicados"),
        ("archivos/b", "comparar"),
        ("archivos/a", "limpiar"),
        ("archivos/a", "revisar"),
        ("consolidacion/base", "consolidar"),
        ("consolidacion/base", "separar"),
    ],
)
def test_la_subida_apunta_el_trabajo_de_la_pestana(
    ana: TestClient, tmp_path: Path, destino: str, trabajo: str
) -> None:
    sesion = nueva_sesion(ana)
    ruta = crear_xlsx(tmp_path / "datos.xlsx", {"Hoja1": FILAS_A})
    respuesta = _subir_con_trabajo(ana, f"/api/sesion/{sesion}/{destino}", ruta, trabajo)
    assert respuesta.status_code == 200, respuesta.text
    (apunte,) = de_tipo("ARCHIVO_SUBIDO")
    assert apunte.trabajo == trabajo


@pytest.mark.parametrize(
    ("destino", "trabajo"),
    [
        ("archivos/a", "consolidar"),
        ("archivos/b", "inventado"),
        ("consolidacion/base", "cruzar"),
        ("consolidacion/base", "CABECERA_SECRETA"),
    ],
)
def test_la_subida_rechaza_un_trabajo_que_no_es_suyo(
    ana: TestClient, tmp_path: Path, destino: str, trabajo: str
) -> None:
    sesion = nueva_sesion(ana)
    ruta = crear_xlsx(tmp_path / "datos.xlsx", {"Hoja1": FILAS_A})
    respuesta = _subir_con_trabajo(ana, f"/api/sesion/{sesion}/{destino}", ruta, trabajo)
    assert respuesta.status_code == 422
    assert de_tipo("ARCHIVO_SUBIDO") == []
    assert gestor.obtener(sesion).archivos == {}


# Hallazgo 7: los nombres que no caben son una cifra aparte, no un nombre más.


def test_los_nombres_que_no_caben_se_cuentan_aparte() -> None:
    from servicios.actividad import Apunte, validar

    pocos = ["enero.csv", "febrero.csv"]
    assert dependencias.nombres_para_apunte(pocos) == {"archivos": pocos}
    muchos = [f"{'x' * 110}_{numero:02d}.xlsx" for numero in range(50)]
    detalle = dependencias.nombres_para_apunte(muchos, "devueltos")
    assert set(detalle) == {"devueltos", "devueltos_mas"}
    elegidos = detalle["devueltos"]
    assert isinstance(elegidos, list) and elegidos == muchos[: len(elegidos)]
    assert len(elegidos) + detalle["devueltos_mas"] == 50  # type: ignore[operator]
    validar(
        Apunte(
            usuario="ana",
            ip="",
            tipo="CONSOLIDAR_APLICAR",
            trabajo="consolidar",
            detalle={**detalle, "fase": "inicio"},
        )
    )
    validar(
        Apunte(
            usuario="ana",
            ip="",
            tipo="TRABAJO_LANZADO",
            trabajo="unir",
            detalle=dependencias.nombres_para_apunte(muchos),
        )
    )
    with pytest.raises(ValueError, match="archivos_mas"):
        validar(
            Apunte(
                usuario="ana",
                ip="",
                tipo="TRABAJO_LANZADO",
                trabajo="unir",
                detalle={"archivos": [], "archivos_mas": "y 3 más"},
            )
        )


# Ola final: si el registro de tareas rechaza el trabajo, el lanzamiento ya apuntado se cierra.


@pytest.mark.parametrize("causa", ["sesion_retirada", "servidor_cerrando"])
def test_un_trabajo_rechazado_al_encolar_apunta_su_fin_cancelado(
    ana: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, causa: str
) -> None:
    """``TRABAJO_LANZADO`` va antes de encolar: si encolar se rechaza, el apunte de
    lanzamiento no puede quedarse sin su ``TRABAJO_TERMINADO``."""
    sesion = con_dos(ana, tmp_path)
    if causa == "sesion_retirada":
        gestor.obtener(sesion).eliminada = True
        codigo, estado = "SESION_NO_ENCONTRADA", 404
    else:
        monkeypatch.setattr(dependencias.registro_tareas, "_cerrando", True)
        codigo, estado = "SERVIDOR_OCUPADO", 503
    respuesta = ana.post(
        f"/api/sesion/{sesion}/cruce", json={"columna_a": "NOMBRE", "columna_b": "NOMBRE"}
    )
    assert respuesta.status_code == estado
    (lanzado,) = esperar_apuntes("TRABAJO_LANZADO")
    (terminado,) = esperar_apuntes("TRABAJO_TERMINADO")
    assert lanzado.trabajo == terminado.trabajo
    assert terminado.resultado == "cancelado"
    assert terminado.detalle["motivo"] == codigo


# --- Bloqueo de un equipo ------------------------------------------------------

EQUIPO_A = "192.168.1.31"


def _desde(ip: str) -> TestClient:
    return TestClient(app, client=(ip, 50000))


def _entrar_mal(navegador: TestClient, usuario: str, contrasena: str = MAL) -> int:
    return navegador.post(
        "/api/acceso/entrar", json={"usuario": usuario, "contrasena": contrasena}
    ).status_code


@pytest.mark.usefixtures("cliente")
def test_el_bloqueo_de_un_equipo_se_apunta_una_vez() -> None:
    """El intento que bloquea el equipo deja un ``EQUIPO_BLOQUEADO`` sin usuario, con la IP;
    los que llegan después, con el equipo bloqueado, no dejan filas."""
    atacante = _desde(EQUIPO_A)
    tope = ajustes.intentos_por_equipo
    for i in range(tope - 1):
        assert _entrar_mal(atacante, f"nadie{i}") == 401
    assert _entrar_mal(atacante, "otro") == 429
    (apunte,) = de_tipo("EQUIPO_BLOQUEADO")
    assert apunte.usuario == ""
    assert apunte.ip == EQUIPO_A
    assert apunte.resultado == "fallo"
    assert apunte.detalle == {"minutos": ajustes.minutos_bloqueo}
    assert len(de_tipo("ENTRADA_FALLIDA")) == tope - 1
    antes = len(apuntes())
    for usuario, contrasena in [("ana", CLAVE_ANA), ("nadie", MAL)] * 20:
        assert _entrar_mal(atacante, usuario, contrasena) == 429
    assert len(apuntes()) == antes


@pytest.mark.usefixtures("cliente")
def test_con_el_equipo_bloqueado_no_se_gasta_scrypt_exista_o_no(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mientras dura, ni un scrypt, y el mismo número de consultas con un nombre que existe
    (y su contraseña buena) que con uno que no."""
    atacante = _desde(EQUIPO_A)
    for i in range(ajustes.intentos_por_equipo):
        _entrar_mal(atacante, f"nadie{i}")
    scrypts = 0
    original = usuarios._calcular_scrypt

    def contar_scrypt(*argumentos: Any) -> bytes:
        nonlocal scrypts
        scrypts += 1
        return original(*argumentos)

    monkeypatch.setattr(usuarios, "_calcular_scrypt", contar_scrypt)
    conexion = acceso.conexion_compartida()
    sentencias: list[str] = []

    def trabajo(usuario: str, contrasena: str) -> tuple[int, int]:
        nonlocal scrypts
        scrypts = 0
        sentencias.clear()
        conexion.set_trace_callback(sentencias.append)
        try:
            assert _entrar_mal(atacante, usuario, contrasena) == 429
        finally:
            conexion.set_trace_callback(None)
        return scrypts, len(sentencias)

    de_ana = trabajo("ana", CLAVE_ANA)
    assert de_ana == trabajo("fantasma", MAL)
    assert de_ana[0] == 0


@pytest.mark.usefixtures("cliente")
def test_un_fallo_que_bloquea_nombre_y_equipo_apunta_los_dos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ajustes, "intentos_por_equipo", ajustes.intentos_antes_de_bloquear)
    atacante = _desde(EQUIPO_A)
    for _ in range(ajustes.intentos_antes_de_bloquear - 1):
        assert _entrar_mal(atacante, "ana") == 401
    assert _entrar_mal(atacante, "ana") == 429
    (equipo,) = de_tipo("EQUIPO_BLOQUEADO")
    (cuenta,) = de_tipo("CUENTA_BLOQUEADA")
    assert equipo.usuario == "" and equipo.ip == EQUIPO_A
    assert cuenta.usuario == "ana" and cuenta.ip == EQUIPO_A
    assert cuenta.detalle == {"minutos": ajustes.minutos_bloqueo}


def test_cambiar_la_contrasena_no_cuenta_para_el_equipo(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Quien cambia su contraseña ya entró: sus fallos sólo cuentan en su par, nunca dan
    429 ni ``EQUIPO_BLOQUEADO``, y un equipo bloqueado por otros (una NAT llena) no le
    impide cambiar la temporal."""
    monkeypatch.setattr(ajustes, "intentos_por_equipo", 2)
    entrar(cliente)
    cuerpo = {"actual": MAL, "nueva": CLAVE_NUEVA}
    for _ in range(ajustes.intentos_antes_de_bloquear - 1):
        assert cliente.post("/api/acceso/contrasena", json=cuerpo).status_code == 401
    assert de_tipo("EQUIPO_BLOQUEADO") == []
    # Otros llenan el tope del equipo («testclient», el mismo que el de Ana).
    for i in range(2):
        cliente.post("/api/acceso/entrar", json={"usuario": f"nadie{i}", "contrasena": MAL})
    respuesta = cliente.post(
        "/api/acceso/contrasena", json={"actual": CLAVE_ANA, "nueva": CLAVE_NUEVA}
    )
    assert respuesta.status_code == 204


@pytest.mark.usefixtures("cliente")
def test_un_fallo_evaluado_mientras_otro_bloquea_el_equipo_se_apunta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R1 calcula scrypt y, mientras, R2 bloquea el equipo: R1 responde 429, pero se
    evaluó y su ``ENTRADA_FALLIDA`` se apunta (el bloqueo, sólo el de R2)."""
    monkeypatch.setattr(ajustes, "intentos_por_equipo", 2)
    atacante = _desde(EQUIPO_A)
    assert _entrar_mal(atacante, "nadie0") == 401
    real = usuarios._calcular_scrypt
    intercalado: list[int] = []

    def con_otro_a_la_vez(*argumentos: Any) -> bytes:
        if not intercalado:
            intercalado.append(_entrar_mal(atacante, "nadie2"))
        return real(*argumentos)

    monkeypatch.setattr(usuarios, "_calcular_scrypt", con_otro_a_la_vez)
    assert _entrar_mal(atacante, "nadie1") == 429
    assert intercalado == [429]
    fallidas = de_tipo("ENTRADA_FALLIDA")
    assert [a.detalle for a in fallidas] == [{"motivo": "CREDENCIALES_INCORRECTAS"}] * 2
    assert len(de_tipo("EQUIPO_BLOQUEADO")) == 1
    # Uno rechazado ya en la reserva no apunta nada.
    antes = len(apuntes())
    assert _entrar_mal(atacante, "nadie3") == 429
    assert len(apuntes()) == antes

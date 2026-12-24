"""Control de acceso de extremo a extremo: entrar, salir, la cookie y de quién es cada sesión."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from config import ajustes
from errores import ConexionNoSegura, CredencialesIncorrectas
from main import app
from rutas.acceso import exigir_conexion_segura
from rutas.dependencias import RUTAS_PUBLICAS, verificar_acceso
from servicios import acceso
from servicios.sesiones import gestor
from tests import ayudantes_salida
from tests.conftest import (
    CLAVE_ANA,
    CLAVE_BETO,
    CLAVE_NUEVA,
    COOKIE,
    ORIGEN_PROPIO,
    _preparar_control,
    entrar,
    escribir_csv,
)


def crear_sesion(cliente: TestClient) -> str:
    respuesta = cliente.post("/api/sesion")
    assert respuesta.status_code == 201, respuesta.text
    return str(respuesta.json()["identificador"])


def subir(cliente: TestClient, sesion: str, ranura: str, ruta: Path) -> Any:
    with ruta.open("rb") as fichero:
        return cliente.post(
            f"/api/sesion/{sesion}/archivos/{ranura}", files={"archivo": (ruta.name, fichero)}
        )


def generar_descarga(cliente: TestClient, sesion: str, tmp_path: Path) -> str:
    """Un cruce completo hasta tener un archivo listo para descargar."""
    filas = [["NOMBRE"], ["Ana López"], ["Beto Ruiz"]]
    for ranura in ("a", "b"):
        ruta = escribir_csv(tmp_path / f"{ranura}.csv", filas)
        assert subir(cliente, sesion, ranura, ruta).status_code == 200
    lanzado = cliente.post(
        f"/api/sesion/{sesion}/cruce",
        json={"columna_a": "NOMBRE", "columna_b": "NOMBRE", "umbral": 80},
    )
    assert lanzado.status_code == 202, lanzado.text
    tarea = lanzado.json()["id_tarea"]
    for _ in range(200):
        estado = cliente.get(f"/api/sesion/{sesion}/cruce/{tarea}/progreso").json()["estado"]
        if estado in ("completado", "error"):
            break
        time.sleep(0.05)
    assert estado == "completado"
    salida = ayudantes_salida.generar_descarga(
        cliente,
        f"/api/sesion/{sesion}/cruce/{tarea}/salida",
        {"columnas_a": ["NOMBRE"], "columnas_b": [], "formato": "csv"},
    )
    return str(salida["id_descarga"])


def codigo_de_error(respuesta: Any) -> str:
    return str(respuesta.json()["error"]["codigo"])


# --- Sin administrador -------------------------------------------------------


def test_sin_administrador_responde_503_en_todo(sin_usuarios: TestClient) -> None:
    for metodo, ruta, cuerpo in [
        ("get", "/api/acceso/yo", None),
        ("post", "/api/acceso/entrar", {"usuario": "ana", "contrasena": CLAVE_ANA}),
        ("post", "/api/sesion", None),
        ("get", "/api/algoritmos", None),
        ("get", "/api/abreviaturas", None),
    ]:
        respuesta = sin_usuarios.request(metodo, ruta, json=cuerpo)
        assert respuesta.status_code == 503, ruta
        assert codigo_de_error(respuesta) == "SIN_ADMINISTRADOR"
        assert "administrador" in respuesta.json()["error"]["mensaje"]
    # La salud queda fuera del control: es lo que mira quien vigila el servicio.
    assert sin_usuarios.get("/api/salud").status_code == 200


# --- Entrar, yo y salir ------------------------------------------------------


def test_entrar_yo_salir(cliente: TestClient) -> None:
    respuesta = entrar(cliente)
    assert respuesta.json() == {
        "autenticacion": True,
        "usuario": "ana",
        "nombre": "Ana López",
        "papel": "usuario",
        "debe_cambiar": False,
        "limites": _LIMITES,
    }
    cabecera = respuesta.headers["set-cookie"]
    assert cabecera.startswith(f"{COOKIE}=")
    atributos = [parte.strip().lower() for parte in cabecera.split(";")]
    assert "httponly" in atributos
    assert "samesite=strict" in atributos
    assert "path=/" in atributos
    assert "secure" not in atributos
    assert not any(parte.startswith(("max-age", "expires")) for parte in atributos)

    yo = cliente.get("/api/acceso/yo")
    assert yo.status_code == 200
    assert yo.json()["usuario"] == "ana"

    salir = cliente.post("/api/acceso/salir")
    assert salir.status_code == 204
    assert f"{COOKIE}=" in salir.headers["set-cookie"]
    assert COOKIE not in cliente.cookies

    yo = cliente.get("/api/acceso/yo")
    assert yo.status_code == 401
    assert codigo_de_error(yo) == "NO_AUTENTICADO"


def test_la_entrada_cerrada_no_vale_aunque_se_guarde_la_cookie(cliente: TestClient) -> None:
    entrar(cliente)
    codigo = cliente.cookies[COOKIE]
    assert cliente.post("/api/acceso/salir").status_code == 204
    cliente.cookies.set(COOKIE, codigo)
    assert cliente.get("/api/acceso/yo").status_code == 401


def test_cookie_segura_lleva_secure(cliente: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Con la cookie segura (la Raspberry) va con el prefijo ``__Host-``: el navegador
    sólo la acepta Secure, de la raíz y sin Domain, así que otra aplicación de otro
    subdominio no puede ponerla ni pisarla. Y la de nombre viejo ya no vale."""
    monkeypatch.setattr(ajustes, "cookie_segura", True)
    segura = TestClient(app, base_url="https://testserver")
    respuesta = entrar(segura)
    atributos = [parte.strip().lower() for parte in respuesta.headers["set-cookie"].split(";")]
    assert atributos[0].startswith(f"__host-{COOKIE}=")
    assert "secure" in atributos
    assert "path=/" in atributos
    assert not any(atributo.startswith("domain") for atributo in atributos)
    assert segura.get("/api/acceso/yo").status_code == 200
    codigo = respuesta.cookies[f"__Host-{COOKIE}"]
    sin_prefijo = TestClient(app, base_url="https://testserver")
    sin_prefijo.cookies.set(COOKIE, codigo)
    assert sin_prefijo.get("/api/acceso/yo").status_code == 401
    # Salir borra la cookie con el mismo nombre.
    salida = segura.post("/api/acceso/salir", headers={"Origin": "https://testserver"})
    assert salida.status_code == 204
    assert salida.headers["set-cookie"].startswith(f"__Host-{COOKIE}=")


def test_entrar_normaliza_el_usuario(cliente: TestClient) -> None:
    respuesta = entrar(cliente, usuario="  Ana ")
    assert respuesta.json()["usuario"] == "ana"
    assert cliente.get("/api/acceso/yo").json()["usuario"] == "ana"


def test_entrar_con_credenciales_incorrectas_no_dice_cual(cliente: TestClient) -> None:
    respuestas = [
        cliente.post("/api/acceso/entrar", json={"usuario": "ana", "contrasena": "no-es-esta-1"}),
        cliente.post("/api/acceso/entrar", json={"usuario": "nadie", "contrasena": CLAVE_ANA}),
    ]
    for respuesta in respuestas:
        assert respuesta.status_code == 401
        assert respuesta.json() == respuestas[0].json()
        assert "set-cookie" not in respuesta.headers
    assert respuestas[0].json()["error"]["mensaje"] == "Usuario o contraseña incorrectos"


def test_entrar_desactivado_responde_como_inexistente(cliente: TestClient) -> None:
    usuarios, _ = acceso.almacenes()
    usuarios.modificar("beto", activo=False)
    desactivado = cliente.post(
        "/api/acceso/entrar", json={"usuario": "beto", "contrasena": CLAVE_BETO}
    )
    inexistente = cliente.post(
        "/api/acceso/entrar", json={"usuario": "nadie", "contrasena": CLAVE_BETO}
    )
    assert desactivado.status_code == inexistente.status_code == 401
    assert desactivado.json() == inexistente.json()
    assert "set-cookie" not in desactivado.headers


@pytest.mark.parametrize("ilegible", ["scrypt$3$8$1$AAAA$AAAA", "scrypt$1$8$1$AAAA$AAAA"])
def test_un_hash_que_scrypt_no_acepta_da_credenciales_incorrectas(
    cliente: TestClient, ilegible: str
) -> None:
    usuarios, _ = acceso.almacenes()
    usuarios._conexion.execute(
        "UPDATE usuarios SET hash_contrasena = ? WHERE usuario = 'ana'", (ilegible,)
    )
    respuesta = cliente.post("/api/acceso/entrar", json={"usuario": "ana", "contrasena": CLAVE_ANA})
    assert respuesta.status_code == 401
    assert codigo_de_error(respuesta) == "CREDENCIALES_INCORRECTAS"
    # Cambiar la contraseña con ese hash: el mismo error, y el intento cuenta como fallido.
    with pytest.raises(CredencialesIncorrectas):
        # Desde el mismo equipo que el TestClient («testclient»): cuentan en el mismo par.
        usuarios.cambiar_contrasena("ana", CLAVE_ANA, CLAVE_NUEVA, equipo="testclient")
    fallos = usuarios._conexion.execute(
        "SELECT fallos FROM intentos WHERE usuario != ''"
    ).fetchall()
    assert fallos == [(2,)]


def test_entrar_valida_lo_que_llega(cliente: TestClient) -> None:
    for cuerpo in [
        {},
        {"usuario": "ana"},
        {"usuario": "ana", "contrasena": ""},
        {"usuario": "a" * 1000, "contrasena": CLAVE_ANA},
        {"usuario": "ana", "contrasena": "x" * 10_000},
    ]:
        respuesta = cliente.post("/api/acceso/entrar", json=cuerpo)
        assert respuesta.status_code == 422, cuerpo
        assert codigo_de_error(respuesta) == "DATOS_INVALIDOS"


def test_la_cuenta_se_bloquea_tras_los_intentos(cliente: TestClient) -> None:
    fallos = []
    for _ in range(ajustes.intentos_antes_de_bloquear):
        fallo = cliente.post(
            "/api/acceso/entrar", json={"usuario": "ana", "contrasena": "mal-1234567"}
        )
        fallos.append(fallo.status_code)
    respuesta = cliente.post("/api/acceso/entrar", json={"usuario": "ana", "contrasena": CLAVE_ANA})
    # Los primeros dan el error de siempre; el que llega al límite ya bloquea.
    assert fallos == [401] * (ajustes.intentos_antes_de_bloquear - 1) + [403]
    assert respuesta.status_code == 403
    assert codigo_de_error(respuesta) == "CUENTA_BLOQUEADA"


# --- Todas las rutas exigen entrada -----------------------------------------

_VALORES_DE_RUTA = {
    "id_sesion": "a" * 43,
    "ranura": "a",
    "id_tarea": "t" * 22,
    "id_descarga": "d" * 22,
    "id_generacion": "g" * 22,
    "usuario": "ana",
}
_SIN_CONTROL = {"/api/acceso/entrar", "/api/acceso/yo", "/api/salud"}
# Las que se pueden usar con el cambio de contraseña pendiente (además de entrar y salud).
_CON_CAMBIO_PENDIENTE = {"/api/acceso/yo", "/api/acceso/salir", "/api/acceso/contrasena"}


def _plantillas_servidas(rutas: list[Any], prefijo: str = "") -> set[tuple[str, str]]:
    """(método, plantilla) de todas las rutas que atiende la aplicación de verdad.

    No sale del esquema OpenAPI, para que una ruta con ``include_in_schema=False``
    no se escape. En FastAPI 0.141 los enrutadores incluidos quedan sin desplegar
    (``_IncludedRouter``, con ``original_router`` y el prefijo en
    ``include_context``); en versiones anteriores ya venían desplegados. Un tipo
    de ruta desconocido hace fallar la prueba en vez de saltárselo.
    """
    servidas: set[tuple[str, str]] = set()
    for ruta in rutas:
        original = getattr(ruta, "original_router", None)
        if original is not None:
            servidas |= _plantillas_servidas(original.routes, prefijo + ruta.include_context.prefix)
            continue
        plantilla = prefijo + str(getattr(ruta, "path", ""))
        if not plantilla.startswith("/api"):
            continue
        metodos = getattr(ruta, "methods", None)
        assert metodos, f"ruta /api de un tipo que la prueba no sabe recorrer: {ruta!r}"
        servidas |= {(metodo, plantilla) for metodo in metodos if metodo != "HEAD"}
    return servidas


def _rutas_api(excluidas: set[str]) -> list[tuple[str, str]]:
    """Las rutas /api servidas, con valores válidos de forma en sus parámetros."""
    rutas = []
    for metodo, plantilla in sorted(_plantillas_servidas(app.router.routes)):
        if plantilla in excluidas:
            continue
        concreta = re.sub(r"\{(\w+)\}", lambda m: _VALORES_DE_RUTA[m.group(1)], plantilla)
        rutas.append((metodo, concreta))
    return rutas


def test_el_recorrido_coincide_con_el_esquema() -> None:
    """Si alguna vez no coinciden, hay una ruta oculta del esquema o el recorrido falla."""
    esquema = {
        (metodo.upper(), plantilla)
        for plantilla, operaciones in app.openapi()["paths"].items()
        if plantilla.startswith("/api")
        for metodo in operaciones
    }
    assert _plantillas_servidas(app.router.routes) == esquema


def _contextos_api(rutas: list[Any]) -> list[Any]:
    """Las rutas /api tal como las atiende FastAPI, con sus dependencias ya combinadas.

    En FastAPI 0.141 un enrutador incluido es un ``_IncludedRouter`` y la ruta
    efectiva (con las dependencias del ``include_router``) la da
    ``effective_route_contexts``; en versiones anteriores la ruta ya venía
    desplegada con su ``dependant`` completo. Un tipo desconocido hace fallar.
    """
    encontradas: list[Any] = []
    for ruta in rutas:
        efectivas = getattr(ruta, "effective_route_contexts", None)
        if efectivas is not None:
            encontradas += _contextos_api(list(efectivas()))
            continue
        if not str(getattr(ruta, "path", "")).startswith("/api"):
            continue
        assert getattr(ruta, "dependant", None) is not None, f"ruta /api desconocida: {ruta!r}"
        encontradas.append(ruta)
    return encontradas


def _llamadas(dependiente: Any) -> set[Any]:
    llamadas = {dependiente.call}
    for hija in dependiente.dependencies:
        llamadas |= _llamadas(hija)
    return llamadas


def test_toda_ruta_no_publica_lleva_verificar_acceso() -> None:
    """``ExigirEntradaEnApi`` ya da 401 sin entrar a todo /api: el recorrido de
    ``test_todas_las_rutas_exigen_entrada`` no distingue si cada ruta tiene
    además su ``verificar_acceso`` (el cambio pendiente y el ``Origin``). Ésta sí."""
    contextos = _contextos_api(app.router.routes)
    assert len(contextos) > 50
    assert {c.path for c in contextos} >= RUTAS_PUBLICAS
    for contexto in contextos:
        if contexto.path in RUTAS_PUBLICAS:
            continue
        assert verificar_acceso in _llamadas(contexto.dependant), contexto.path


def test_las_rutas_publicas_son_las_que_la_prueba_deja_sin_control() -> None:
    # «yo» está en _SIN_CONTROL porque no lleva la dependencia global, pero sí la
    # suya (UsuarioActual): sin entrar da 401, no es pública.
    assert _SIN_CONTROL - {"/api/acceso/yo"} == RUTAS_PUBLICAS


def test_todas_las_rutas_exigen_entrada(cliente: TestClient) -> None:
    rutas = _rutas_api(_SIN_CONTROL)
    assert len(rutas) > 50  # que de verdad se recorran las de la aplicación
    for metodo, ruta in rutas:
        respuesta = cliente.request(metodo, ruta)
        assert respuesta.status_code == 401, f"{metodo} {ruta}: {respuesta.status_code}"
        assert codigo_de_error(respuesta) == "NO_AUTENTICADO"


def test_con_cambio_pendiente_todas_las_rutas_dan_403(cliente: TestClient) -> None:
    usuarios, _ = acceso.almacenes()
    entrar(cliente, contrasena=usuarios.restablecer("ana"))
    rutas = _rutas_api(_SIN_CONTROL | _CON_CAMBIO_PENDIENTE)
    assert len(rutas) > 50
    for metodo, ruta in rutas:
        respuesta = cliente.request(metodo, ruta)
        assert respuesta.status_code == 403, f"{metodo} {ruta}: {respuesta.status_code}"
        assert codigo_de_error(respuesta) == "CAMBIO_DE_CONTRASENA_PENDIENTE"
    # Las marcadas sí se pueden usar (salir, al final: cierra la entrada).
    assert cliente.get("/api/acceso/yo").status_code == 200
    corta = cliente.post("/api/acceso/contrasena", json={"actual": "x", "nueva": "corta"})
    assert corta.status_code == 422
    assert cliente.post("/api/acceso/salir").status_code == 204


def test_una_cookie_inventada_no_entra(cliente: TestClient) -> None:
    for valor in ["x" * 43, "", "a" * 5000]:
        cliente.cookies.set(COOKIE, valor)
        assert cliente.get("/api/acceso/yo").status_code == 401
        assert cliente.post("/api/sesion").status_code == 401


# --- Cada sesión es de quien la creó -----------------------------------------


def test_la_sesion_de_otra_persona_no_existe(
    cliente: TestClient, otro_cliente: TestClient, tmp_path: Path
) -> None:
    entrar(cliente)
    sesion = crear_sesion(cliente)
    descarga = generar_descarga(cliente, sesion, tmp_path)

    entrar(otro_cliente, "beto", CLAVE_BETO)
    archivo = escribir_csv(tmp_path / "beto.csv", [["X"], ["1"]])
    intentos = [
        otro_cliente.get(f"/api/sesion/{sesion}/archivos/a"),
        subir(otro_cliente, sesion, "a", archivo),
        otro_cliente.get(f"/api/sesion/{sesion}/descargas/{descarga}"),
        otro_cliente.get(f"/api/sesion/{sesion}/consolidacion"),
        otro_cliente.post(f"/api/sesion/{sesion}/cruce/x/candidatos", json={"indice_a": 0}),
        otro_cliente.post(f"/api/sesion/{sesion}/duplicados/x/vista_previa", json={"grupo": 1}),
        otro_cliente.get(f"/api/sesion/{sesion}/archivos/a/primeras-filas"),
        otro_cliente.get(f"/api/sesion/{sesion}/consolidacion/base/primeras-filas"),
        otro_cliente.get(f"/api/sesion/{sesion}/union/archivos/u_x/primeras-filas"),
        otro_cliente.get(f"/api/sesion/{sesion}/consolidacion/aportaciones/ap_x/primeras-filas"),
        otro_cliente.get(f"/api/sesion/{sesion}/revision/columnas"),
        otro_cliente.get(f"/api/sesion/{sesion}/revision/x/resumen"),
        otro_cliente.post(f"/api/sesion/{sesion}/revision/x/problemas", json={}),
        otro_cliente.post(f"/api/sesion/{sesion}/revision/x/salida", json={}),
    ]
    for respuesta in intentos:
        assert respuesta.status_code == 404
        assert codigo_de_error(respuesta) == "SESION_NO_ENCONTRADA"
    # Ni la puede borrar: responde lo mismo que con una que no existe, y sigue ahí.
    assert otro_cliente.delete(f"/api/sesion/{sesion}").status_code == 204
    assert otro_cliente.delete(f"/api/sesion/{'z' * 43}").status_code == 204
    assert cliente.get(f"/api/sesion/{sesion}/archivos/a").status_code == 200
    # Y a quien la creó le sigue funcionando la descarga.
    assert cliente.get(f"/api/sesion/{sesion}/descargas/{descarga}").status_code == 200


def test_descarga_con_y_sin_entrada(
    cliente: TestClient, otro_cliente: TestClient, tmp_path: Path
) -> None:
    entrar(cliente)
    sesion = crear_sesion(cliente)
    descarga = generar_descarga(cliente, sesion, tmp_path)
    ruta = f"/api/sesion/{sesion}/descargas/{descarga}"

    # Sin cookie (otro navegador, o un enlace abierto desde fuera): 401.
    sin_entrada = otro_cliente.get(ruta)
    assert sin_entrada.status_code == 401
    # Con la cookie, como un enlace que abre la propia aplicación: el archivo.
    con_entrada = cliente.get(ruta)
    assert con_entrada.status_code == 200
    assert "NOMBRE" in con_entrada.text


def test_salir_elimina_las_sesiones_de_trabajo(
    cliente: TestClient, otro_cliente: TestClient
) -> None:
    entrar(cliente)
    primera, segunda = crear_sesion(cliente), crear_sesion(cliente)
    entrar(otro_cliente, "beto", CLAVE_BETO)
    de_beto = crear_sesion(otro_cliente)
    directorios = [gestor.obtener(primera).directorio, gestor.obtener(segunda).directorio]

    assert cliente.post("/api/acceso/salir").status_code == 204
    assert not any(directorio.exists() for directorio in directorios)
    entrar(cliente)
    assert cliente.get(f"/api/sesion/{primera}/consolidacion").status_code == 404
    # Las de otra persona no se tocan.
    assert otro_cliente.get(f"/api/sesion/{de_beto}/consolidacion").status_code == 200


# --- Cambio de contraseña ----------------------------------------------------


def test_debe_cambiar_bloquea_todo_salvo_acceso(cliente: TestClient) -> None:
    usuarios, _ = acceso.almacenes()
    temporal = usuarios.restablecer("ana")
    respuesta = entrar(cliente, contrasena=temporal)
    assert respuesta.json()["debe_cambiar"] is True

    for metodo, ruta in [("post", "/api/sesion"), ("get", "/api/algoritmos")]:
        bloqueada = cliente.request(metodo, ruta)
        assert bloqueada.status_code == 403
        assert codigo_de_error(bloqueada) == "CAMBIO_DE_CONTRASENA_PENDIENTE"
    assert cliente.get("/api/acceso/yo").json()["debe_cambiar"] is True

    cambio = cliente.post("/api/acceso/contrasena", json={"actual": temporal, "nueva": CLAVE_NUEVA})
    assert cambio.status_code == 204, cambio.text
    assert cliente.get("/api/acceso/yo").json()["debe_cambiar"] is False
    assert cliente.post("/api/sesion").status_code == 201


def test_cambiar_contrasena_cierra_las_otras_entradas(
    cliente: TestClient, otro_cliente: TestClient
) -> None:
    entrar(cliente)
    entrar(otro_cliente)
    cambio = cliente.post(
        "/api/acceso/contrasena", json={"actual": CLAVE_ANA, "nueva": CLAVE_NUEVA}
    )
    assert cambio.status_code == 204
    assert cliente.get("/api/acceso/yo").status_code == 200
    assert otro_cliente.get("/api/acceso/yo").status_code == 401
    # Con la nueva se entra; con la vieja, no.
    entrar(otro_cliente, contrasena=CLAVE_NUEVA)
    vieja = otro_cliente.post(
        "/api/acceso/entrar", json={"usuario": "ana", "contrasena": CLAVE_ANA}
    )
    assert vieja.status_code == 401


@pytest.mark.parametrize("como", ["cambiar", "poner"])
def test_entrar_con_la_vieja_mientras_cambia_no_deja_entrada(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch, como: str
) -> None:
    """Carrera: ``comprobar`` valida la vieja, el cambio (y su cierre) llega, y luego ``abrir``.

    Se simula de forma determinista metiendo el cambio justo antes de abrir la entrada.
    """
    usuarios, entradas = acceso.almacenes()
    abrir_real = entradas.abrir

    def cambio_en_medio(*argumentos: Any, **opciones: Any) -> str:
        if como == "cambiar":  # lo que hace POST /acceso/contrasena desde otro navegador
            usuarios.cambiar_contrasena("ana", CLAVE_ANA, CLAVE_NUEVA)
            entradas.cerrar_de("ana")
        else:  # restablecer, o el comando poner-contrasena
            usuarios.poner_contrasena("ana", CLAVE_NUEVA, debe_cambiar=False)
        return abrir_real(*argumentos, **opciones)

    monkeypatch.setattr(entradas, "abrir", cambio_en_medio)
    respuesta = cliente.post("/api/acceso/entrar", json={"usuario": "ana", "contrasena": CLAVE_ANA})
    assert respuesta.status_code == 401
    assert codigo_de_error(respuesta) == "CREDENCIALES_INCORRECTAS"
    assert "set-cookie" not in respuesta.headers
    assert entradas.cerrar_de("ana") == 0  # no quedó ninguna entrada viva


def test_cambiar_contrasena_con_la_actual_mal(cliente: TestClient) -> None:
    entrar(cliente)
    respuesta = cliente.post(
        "/api/acceso/contrasena", json={"actual": "no-es-esta-1", "nueva": CLAVE_NUEVA}
    )
    assert respuesta.status_code == 401
    assert codigo_de_error(respuesta) == "CREDENCIALES_INCORRECTAS"
    # Fallar la contraseña actual no cierra la entrada.
    assert cliente.get("/api/acceso/yo").status_code == 200
    corta = cliente.post("/api/acceso/contrasena", json={"actual": CLAVE_ANA, "nueva": "corta"})
    assert corta.status_code == 422


def test_cambiar_contrasena_exige_entrada(cliente: TestClient) -> None:
    respuesta = cliente.post(
        "/api/acceso/contrasena", json={"actual": CLAVE_ANA, "nueva": CLAVE_NUEVA}
    )
    assert respuesta.status_code == 401


# --- Desactivar con la entrada abierta ---------------------------------------


def test_desactivado_con_entrada_abierta_recibe_401(cliente: TestClient) -> None:
    entrar(cliente)
    codigo = cliente.cookies[COOKIE]
    usuarios, entradas = acceso.almacenes()
    # Se desactiva sin cerrar sus entradas: es lo que pasa si la desactivación
    # llega justo mientras se abre una entrada nueva.
    usuarios.modificar("ana", activo=False)

    respuesta = cliente.post("/api/sesion")
    assert respuesta.status_code == 401
    assert codigo_de_error(respuesta) == "NO_AUTENTICADO"
    assert entradas.validar(codigo) is None  # y la entrada quedó cerrada

    usuarios.modificar("ana", activo=True)
    assert cliente.get("/api/acceso/yo").status_code == 401


# --- Origen ------------------------------------------------------------------


def test_origen_ajeno_en_un_post(cliente: TestClient) -> None:
    entrar(cliente)
    for origen in ["https://otro.ejemplo", "null", "http://testserver.otro.ejemplo"]:
        ajeno = cliente.post("/api/sesion", headers={"Origin": origen})
        assert ajeno.status_code == 403, origen
        assert codigo_de_error(ajeno) == "ORIGEN_NO_PERMITIDO"
    assert cliente.post("/api/sesion", headers={"Origin": ORIGEN_PROPIO}).status_code == 201
    assert cliente.post("/api/sesion").status_code == 201
    # Un GET de otro origen no cambia nada: no se le pide.
    assert (
        cliente.get("/api/algoritmos", headers={"Origin": "https://otro.ejemplo"}).status_code
        == 200
    )


def test_origen_ajeno_al_entrar(cliente: TestClient) -> None:
    respuesta = cliente.post(
        "/api/acceso/entrar",
        json={"usuario": "ana", "contrasena": CLAVE_ANA},
        headers={"Origin": "https://otro.ejemplo"},
    )
    assert respuesta.status_code == 403
    assert codigo_de_error(respuesta) == "ORIGEN_NO_PERMITIDO"
    assert "set-cookie" not in respuesta.headers


# --- Reinicio ----------------------------------------------------------------


def test_tras_reiniciar_sigue_dentro_pero_la_sesion_no(cliente: TestClient) -> None:
    entrar(cliente)
    sesion = crear_sesion(cliente)

    # Un reinicio: los almacenes se rehacen sobre la misma base y las sesiones
    # de trabajo, que vivían en memoria, se pierden.
    acceso.cerrar_almacenes()
    acceso.preparar_almacenes()
    gestor.eliminar_todas()

    yo = cliente.get("/api/acceso/yo")
    assert yo.status_code == 200
    assert yo.json()["usuario"] == "ana"
    respuesta = cliente.get(f"/api/sesion/{sesion}/consolidacion")
    assert respuesta.status_code == 404
    assert codigo_de_error(respuesta) == "SESION_NO_ENCONTRADA"


# --- Registros ---------------------------------------------------------------


def test_registros_sin_nombres(cliente: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    entrar(cliente, usuario=" Ana ")
    cliente.post("/api/acceso/entrar", json={"usuario": "beto", "contrasena": "mal-1234567"})
    cliente.post("/api/acceso/entrar", json={"usuario": CLAVE_BETO, "contrasena": "mal-1234567"})
    crear_sesion(cliente)
    cliente.post("/api/acceso/contrasena", json={"actual": CLAVE_ANA, "nueva": CLAVE_NUEVA})
    cliente.post("/api/acceso/salir")

    texto = "\n".join(registro.getMessage() for registro in caplog.records).lower()
    assert "entrada correcta" in texto
    assert "entrada fallida" in texto
    for prohibido in ["ana", "beto", "lópez", CLAVE_ANA, CLAVE_BETO, CLAVE_NUEVA, "mal-1234567"]:
        assert prohibido.lower() not in texto, prohibido


# --- Con el control apagado --------------------------------------------------


@pytest.fixture
def apagado(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    monkeypatch.setattr(ajustes, "autenticacion_activada", False)
    monkeypatch.setattr(ajustes, "directorio_datos", tmp_path / "datos")
    monkeypatch.setattr(gestor, "raiz", tmp_path / "sesiones")
    acceso.cerrar_almacenes()
    with TestClient(app) as cliente:
        yield cliente


def test_control_apagado_como_hoy(apagado: TestClient, tmp_path: Path) -> None:
    yo = apagado.get("/api/acceso/yo")
    assert yo.status_code == 200
    assert yo.json() == {
        "autenticacion": False,
        "usuario": None,
        "nombre": None,
        "papel": None,
        "debe_cambiar": False,
        "limites": _LIMITES,
    }
    sesion = crear_sesion(apagado)
    assert apagado.get(f"/api/sesion/{sesion}/consolidacion").status_code == 200
    # Sin control no hay comprobación de origen (como hoy) ni base de usuarios.
    assert (
        apagado.post("/api/sesion", headers={"Origin": "https://otro.ejemplo"}).status_code == 201
    )
    assert not (tmp_path / "datos").exists()
    for ruta in ["/api/acceso/entrar", "/api/acceso/salir", "/api/acceso/contrasena"]:
        respuesta = apagado.post(ruta, json={"usuario": "ana", "contrasena": CLAVE_ANA})
        assert respuesta.status_code == 404, ruta


# --- Lo que se ve sin entrar -------------------------------------------------


@pytest.mark.parametrize(
    "ruta",
    [
        "/docs",
        "/docs/",
        "/DOCS",
        "/Docs/",
        "/redoc",
        "/redoc/",
        "/ReDoc",
        "/openapi.json",
        "/openapi.json/",
        "/OPENAPI.JSON",
        "/openapi.json?x=1",
        "/docs?x=1",
        "/docs/oauth2-redirect",
        "/docs/oauth2-redirect/",
        "/docs/oauth2-redirect?state=x&code=y",
    ],
)
def test_con_control_activo_no_hay_documentacion_de_la_api(cliente: TestClient, ruta: str) -> None:
    respuesta = cliente.get(ruta, follow_redirects=False)
    assert respuesta.status_code == 404, ruta
    assert codigo_de_error(respuesta) == "RECURSO_NO_ENCONTRADO"
    assert respuesta.headers["cache-control"] == "no-store"
    texto = respuesta.text.lower()
    assert "swagger" not in texto and "openapi" not in texto and "redoc" not in texto


def test_con_control_apagado_la_documentacion_sigue(apagado: TestClient) -> None:
    for ruta in ["/docs", "/redoc", "/openapi.json"]:
        assert apagado.get(ruta).status_code == 200, ruta
    assert "/api/sesion" in apagado.get("/openapi.json").json()["paths"]


def test_salud_con_control_activo_no_cuenta_sesiones(cliente: TestClient) -> None:
    salud = cliente.get("/api/salud")
    assert salud.status_code == 200
    # Sin sesiones abiertas; sí los apuntes perdidos del registro (test_api_actividad).
    datos = salud.json()
    assert datos.pop("apuntes_perdidos") >= 0
    assert datos == {"estado": "correcto", "version": ajustes.version}


def test_salud_con_control_apagado_como_hoy(apagado: TestClient) -> None:
    datos = apagado.get("/api/salud").json()
    assert datos["estado"] == "correcto"
    assert datos["sesiones_activas"] == 0


# --- Arrancar con una base de una versión más nueva ---------------------------


class _ArranqueAbortado(Exception):
    pass


def test_arrancar_con_una_base_mas_nueva_falla_limpio(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    import sqlite3

    import main

    _preparar_control(monkeypatch, tmp_path)
    ruta = tmp_path / "datos" / acceso.NOMBRE_BASE
    ruta.parent.mkdir(parents=True)
    with sqlite3.connect(ruta) as escritora:
        escritora.execute("PRAGMA user_version = 99")
    salidas: list[int] = []

    def terminar(codigo: int) -> None:
        salidas.append(codigo)
        raise _ArranqueAbortado

    monkeypatch.setattr(main, "_terminar_proceso", terminar)
    with caplog.at_level(logging.INFO), pytest.raises(_ArranqueAbortado), TestClient(app):
        pass  # pragma: no cover - no debe llegar a arrancar
    assert salidas == [1]
    mensajes = [r for r in caplog.records if r.name.startswith("cruce_fuzzy")]
    texto = "\n".join(r.getMessage() for r in mensajes)
    assert "versión más nueva de la aplicación" in texto
    assert "no se pudo arrancar" in texto.lower()
    assert str(tmp_path) not in texto
    assert all(r.exc_info is None for r in mensajes)  # sin traza
    acceso.cerrar_almacenes()


# --- Rutas que no existen: sin entrar, lo mismo que las que existen ----------

_RUTAS_INVENTADAS = [
    ("get", "/api/no-existe"),
    ("get", "/api/administracion"),
    ("post", "/api/sesion/" + "a" * 43 + "/inventada"),
    ("delete", "/api/acceso/inventada"),
    ("get", "/api/usuarios/ana/historial"),
    ("get", "/api/sesion/"),  # con barra final
    ("put", "/api/sesion"),  # existe, con otro método
    ("get", "/api/salud/detalle"),
    ("get", "/api/ACCESO/YO"),
]


@pytest.mark.parametrize(("metodo", "ruta"), _RUTAS_INVENTADAS)
def test_sin_entrar_una_ruta_inventada_da_401_como_las_reales(
    cliente: TestClient, metodo: str, ruta: str
) -> None:
    real = cliente.post("/api/sesion")
    respuesta = cliente.request(metodo, ruta, follow_redirects=False)
    assert respuesta.status_code == 401, ruta
    assert respuesta.json() == real.json()
    assert respuesta.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(("metodo", "ruta"), _RUTAS_INVENTADAS[:2])
def test_sin_administrador_una_ruta_inventada_da_503(
    sin_usuarios: TestClient, metodo: str, ruta: str
) -> None:
    respuesta = sin_usuarios.request(metodo, ruta)
    assert respuesta.status_code == 503
    assert codigo_de_error(respuesta) == "SIN_ADMINISTRADOR"


def test_dentro_una_ruta_inventada_da_404(cliente: TestClient) -> None:
    entrar(cliente)
    respuesta = cliente.get("/api/no-existe")
    assert respuesta.status_code == 404
    assert codigo_de_error(respuesta) == "RECURSO_NO_ENCONTRADO"
    assert cliente.put("/api/sesion").status_code == 405
    # Las públicas siguen como siempre, también con un método que no toca.
    assert cliente.get("/api/salud").status_code == 200
    assert TestClient(app).post("/api/salud").status_code == 405


def test_con_control_apagado_una_ruta_inventada_da_404(apagado: TestClient) -> None:
    respuesta = apagado.get("/api/no-existe")
    assert respuesta.status_code == 404
    assert codigo_de_error(respuesta) == "RECURSO_NO_ENCONTRADO"


# --- Errores que no se guardan en caché ---------------------------------------


def test_los_errores_de_acceso_no_se_almacenan(cliente: TestClient) -> None:
    respuestas = [
        cliente.get("/api/acceso/yo"),  # 401
        cliente.post("/api/sesion"),  # 401
        cliente.post("/api/acceso/entrar", json={}),  # 422
        cliente.post("/api/acceso/entrar", json={"usuario": "ana", "contrasena": "mal-1"}),
    ]
    entrar(cliente)
    respuestas.append(cliente.get("/api/sesion/" + "a" * 43 + "/archivos/a"))  # 404 de la app
    respuestas.append(cliente.get("/api/no-existe"))  # 404 del framework
    for respuesta in respuestas:
        assert respuesta.status_code >= 400
        assert respuesta.headers["cache-control"] == "no-store", respuesta.request.url


def test_sin_administrador_el_error_no_se_almacena(sin_usuarios: TestClient) -> None:
    assert sin_usuarios.post("/api/sesion").headers["cache-control"] == "no-store"


# --- Los límites que la interfaz anuncia vienen del servidor ------------------

_LIMITES = {
    "longitud_minima_contrasena": 10,
    "longitud_maxima_contrasena": 128,
    "minutos_expiracion_sesion": 30,
    "tamano_maximo_mb": 100,
    "dias_navegador_confianza": 7,
}


def test_yo_lleva_los_limites_de_config(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    entrar(cliente)
    assert cliente.get("/api/acceso/yo").json()["limites"] == _LIMITES
    monkeypatch.setattr(ajustes, "longitud_minima_contrasena", 14)
    monkeypatch.setattr(ajustes, "minutos_expiracion_sesion", 45)
    limites = cliente.get("/api/acceso/yo").json()["limites"]
    assert limites["longitud_minima_contrasena"] == 14
    assert limites["minutos_expiracion_sesion"] == 45


@pytest.mark.parametrize("control", ["encendido", "apagado"])
def test_yo_anuncia_el_tope_de_subida(
    control: str,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cliente_prueba: TestClient = request.getfixturevalue(
        "cliente" if control == "encendido" else "apagado"
    )
    if control == "encendido":
        entrar(cliente_prueba)
    monkeypatch.setattr(ajustes, "tamano_maximo_mb", 95)
    assert cliente_prueba.get("/api/acceso/yo").json()["limites"]["tamano_maximo_mb"] == 95


def test_yo_con_el_control_apagado_tambien_lleva_los_limites(apagado: TestClient) -> None:
    assert apagado.get("/api/acceso/yo").json()["limites"] == _LIMITES


# --- Entrar por http:// con la cookie segura ----------------------------------


def test_entrar_por_http_con_cookie_segura_se_rechaza_sin_abrir_entrada(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "cookie_segura", True)
    respuesta = cliente.post("/api/acceso/entrar", json={"usuario": "ana", "contrasena": CLAVE_ANA})
    assert respuesta.status_code == 403
    assert codigo_de_error(respuesta) == "CONEXION_NO_SEGURA"
    mensaje = respuesta.json()["error"]["mensaje"]
    assert "https://" in mensaje and "CRUCE_COOKIE_SEGURA=false" in mensaje
    assert "set-cookie" not in respuesta.headers
    _, entradas = acceso.almacenes()
    assert entradas.cerrar_de("ana") == 0  # no quedó ninguna entrada abierta
    # Ni gastó un intento: tras cinco rechazos, por https se entra igual.
    for _ in range(ajustes.intentos_antes_de_bloquear):
        cliente.post("/api/acceso/entrar", json={"usuario": "ana", "contrasena": "mal-12345"})
    segura = TestClient(app, base_url="https://testserver")
    entrar(segura)


@pytest.mark.parametrize(
    "base", ["http://localhost", "http://127.0.0.1:8100", "https://testserver"]
)
def test_entrar_con_cookie_segura_en_https_o_en_el_propio_equipo(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch, base: str
) -> None:
    """Los navegadores aceptan una cookie ``Secure`` en localhost aunque sea http."""
    monkeypatch.setattr(ajustes, "cookie_segura", True)
    navegador = TestClient(app, base_url=base)
    respuesta = entrar(navegador)
    assert "secure" in respuesta.headers["set-cookie"].lower()


def test_por_http_en_ipv6_del_propio_equipo_tambien_se_entra(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """El TestClient no admite [::1] como base: se mira la comprobación sola."""
    monkeypatch.setattr(ajustes, "cookie_segura", True)
    for host, vale in [("[::1]:8100", True), ("192.168.1.20:8100", False)]:
        peticion = Request(
            {
                "type": "http",
                "scheme": "http",
                "path": "/",
                "query_string": b"",
                "server": None,
                "headers": [(b"host", host.encode())],
            }
        )
        if vale:
            exigir_conexion_segura(peticion)
        else:
            with pytest.raises(ConexionNoSegura):
                exigir_conexion_segura(peticion)


def test_entrar_por_http_sin_cookie_segura_como_siempre(cliente: TestClient) -> None:
    entrar(cliente)  # cookie_segura=False en las pruebas: http://testserver vale


# --- Bloqueo por cuenta y equipo ---------------------------------------------


def desde(ip: str) -> TestClient:
    """Un navegador en otro equipo: ``client.host`` es su IP, como la que resuelve uvicorn."""
    return TestClient(app, client=(ip, 50000))


def _intento(navegador: TestClient, usuario: str, contrasena: str) -> Any:
    return navegador.post("/api/acceso/entrar", json={"usuario": usuario, "contrasena": contrasena})


@pytest.mark.usefixtures("cliente")
def test_el_bloqueo_de_ana_en_un_equipo_no_la_deja_fuera_en_otro() -> None:
    """Quien sabe su nombre manda cinco contraseñas malas desde A: Ana entra desde B."""
    atacante, propio = desde("192.168.1.31"), desde("192.168.1.32")
    codigos = [
        _intento(atacante, "ana", "mal-1234567").status_code
        for _ in range(ajustes.intentos_antes_de_bloquear)
    ]
    assert codigos == [401] * (ajustes.intentos_antes_de_bloquear - 1) + [403]
    # Desde A sigue bloqueada, también con la buena; desde B, entra.
    bloqueada = _intento(atacante, "ana", CLAVE_ANA)
    assert bloqueada.status_code == 403
    assert codigo_de_error(bloqueada) == "CUENTA_BLOQUEADA"
    entrar(propio)
    assert _intento(atacante, "ana", CLAVE_ANA).status_code == 403


@pytest.mark.usefixtures("cliente")
def test_el_tope_por_equipo_responde_429_para_cualquier_nombre() -> None:
    atacante, otro = desde("192.168.1.31"), desde("192.168.1.32")
    tope = ajustes.intentos_por_equipo
    codigos = [_intento(atacante, f"inventado{i}", "mal-1234567").status_code for i in range(tope)]
    assert codigos == [401] * (tope - 1) + [429]
    for usuario, contrasena in [("ana", CLAVE_ANA), ("nadie", "mal-1234567")]:
        respuesta = _intento(atacante, usuario, contrasena)
        assert respuesta.status_code == 429
        assert codigo_de_error(respuesta) == "DEMASIADOS_INTENTOS"
        mensaje = respuesta.json()["error"]["mensaje"]
        assert mensaje.startswith("Demasiados intentos fallidos desde este equipo. Espere ")
        assert "ana" not in mensaje and "nadie" not in mensaje
        assert "set-cookie" not in respuesta.headers
    # El otro equipo no se entera.
    entrar(otro)


@pytest.mark.usefixtures("apagado")
def test_con_el_control_apagado_entrar_no_cuenta_intentos(tmp_path: Path) -> None:
    """Apagado, «entrar» no existe (404) por muchas veces que se pida, y no se crea la base."""
    navegador = desde("192.168.1.31")
    for i in range(ajustes.intentos_por_equipo + 1):
        assert _intento(navegador, f"nadie{i}", "mal-1234567").status_code == 404
    assert not (tmp_path / "datos").exists()


def test_comprobar_la_entrada_no_espera_al_grupo_de_hilos_por_defecto(
    cliente: TestClient,
) -> None:
    """Con ``asyncio.to_thread`` la comprobación esperaba detrás de las lecturas y de
    «Aplicar», que usan el mismo grupo de hilos: con ese grupo lleno, un sondeo
    tardaba lo que tardaran ellas. Aquí el grupo por defecto está ocupado y la
    comprobación responde igual (401: no se entró)."""
    import asyncio
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from main import ExigirEntradaEnApi

    async def nada(scope: Any, receive: Any, send: Any) -> None:
        raise AssertionError("sin entrar no se llega a la ruta")

    async def probar() -> list[Any]:
        bucle = asyncio.get_running_loop()
        ocupado = ThreadPoolExecutor(1)
        bucle.set_default_executor(ocupado)
        suelta = threading.Event()
        retenido = bucle.run_in_executor(None, suelta.wait)
        enviados: list[Any] = []

        async def recibir() -> Any:
            return {"type": "http.request", "body": b""}

        async def enviar(mensaje: Any) -> None:
            enviados.append(mensaje)

        scope = {
            "type": "http",
            "method": "GET",
            "path": "/api/sesion",
            "raw_path": b"/api/sesion",
            "headers": [],
            "query_string": b"",
            "client": ("127.0.0.1", 50000),
            "server": ("testserver", 80),
            "scheme": "http",
        }
        try:
            await asyncio.wait_for(ExigirEntradaEnApi(nada)(scope, recibir, enviar), 5)
        finally:
            suelta.set()
            await retenido
        return enviados

    enviados = asyncio.run(probar())
    assert enviados[0]["status"] == 401


# --- Confiar en este navegador ---------------------------------------------------


def _atributos(respuesta: Any) -> list[str]:
    return [parte.strip().lower() for parte in respuesta.headers["set-cookie"].split(";")]


def test_entrar_con_confiar_pone_cookie_de_siete_dias(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "cookie_segura", True)
    segura = TestClient(app, base_url="https://testserver")
    respuesta = segura.post(
        "/api/acceso/entrar", json={"usuario": "ana", "contrasena": CLAVE_ANA, "confiar": True}
    )
    assert respuesta.status_code == 200, respuesta.text
    atributos = _atributos(respuesta)
    assert atributos[0].startswith(f"__host-{COOKIE}=")
    assert "max-age=604800" in atributos
    assert {"secure", "httponly", "path=/", "samesite=strict"} <= set(atributos)


def test_entrar_sin_confiar_no_lleva_max_age(cliente: TestClient) -> None:
    atributos = _atributos(entrar(cliente))
    assert not any(a.startswith(("max-age", "expires")) for a in atributos)


def test_entrar_con_confiar_reemplaza_la_anterior(cliente: TestClient) -> None:
    entrar(cliente)
    respuesta = cliente.post(
        "/api/acceso/entrar", json={"usuario": "ana", "contrasena": CLAVE_ANA, "confiar": True}
    )
    assert respuesta.status_code == 200
    usuarios, _ = acceso.almacenes()
    filas = usuarios._conexion.execute(
        "SELECT caduca FROM entradas WHERE usuario = 'ana'"
    ).fetchall()
    assert len(filas) == 1 and filas[0][0] is not None


def test_cambiar_contrasena_corta_la_de_confianza(
    cliente: TestClient, otro_cliente: TestClient
) -> None:
    confiado = otro_cliente.post(
        "/api/acceso/entrar", json={"usuario": "ana", "contrasena": CLAVE_ANA, "confiar": True}
    )
    assert confiado.status_code == 200
    entrar(cliente)
    cambio = cliente.post(
        "/api/acceso/contrasena", json={"actual": CLAVE_ANA, "nueva": CLAVE_NUEVA}
    )
    assert cambio.status_code == 204
    assert otro_cliente.get("/api/acceso/yo").status_code == 401


def test_confiar_mal_formado_da_422(cliente: TestClient) -> None:
    respuesta = cliente.post(
        "/api/acceso/entrar", json={"usuario": "ana", "contrasena": CLAVE_ANA, "confiar": "si"}
    )
    assert respuesta.status_code == 422
    assert "set-cookie" not in respuesta.headers

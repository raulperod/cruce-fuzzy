"""Despliegue detrás de un proxy: Host permitido y cabeceras que reenvía Caddy."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from config import ajustes
from main import app
from servicios import acceso
from servicios.actividad import FiltroActividad
from servicios.sesiones import gestor
from tests import test_api as api_cruce
from tests import test_api_comparacion as api_comparacion
from tests import test_api_consolidacion as api_consolidacion
from tests import test_api_duplicados as api_duplicados
from tests import test_api_limpieza as api_limpieza
from tests import test_api_union as api_union
from tests.ayudantes_salida import generar_descarga
from tests.conftest import CLAVE_ANA, COOKIE, entrar, escribir_csv
from tests.test_escritura_base import crear_base_con_formato

HOSTS = ("192.168.1.50", "127.0.0.1", "localhost")
# Con la cookie segura (como en la Raspberry), su nombre lleva el prefijo __Host-.
COOKIE_SEGURA = f"__Host-{COOKIE}"


def test_sin_hosts_permitidos_deja_pasar_cualquiera(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ajustes, "hosts_permitidos", ())
    respuesta = TestClient(app).get("/api/salud", headers={"Host": "otro.ejemplo"})
    assert respuesta.status_code == 200


def test_host_no_permitido_da_400_con_envoltorio(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ajustes, "hosts_permitidos", HOSTS)
    respuesta = TestClient(app).get("/api/salud", headers={"Host": "malo.ejemplo"})
    assert respuesta.status_code == 400
    error = respuesta.json()["error"]
    assert error["codigo"] == "HOST_NO_PERMITIDO"
    assert "dirección" in error["mensaje"]
    assert respuesta.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("host", ["192.168.1.50:443", "LOCALHOST", "Localhost:8000"])
def test_host_permitido_con_puerto_pasa(monkeypatch: pytest.MonkeyPatch, host: str) -> None:
    monkeypatch.setattr(ajustes, "hosts_permitidos", HOSTS)
    respuesta = TestClient(app).get("/api/salud", headers={"Host": host})
    assert respuesta.status_code == 200


@pytest.mark.parametrize("host", ["", ":8000"])
def test_un_permitido_que_queda_vacio_no_deja_pasar_un_host_vacio(
    monkeypatch: pytest.MonkeyPatch, host: str
) -> None:
    """Un IPv6 escrito sin corchetes («::1») se queda en nada al quitarle el puerto.

    Si ese vacío contara como permitido, una petición con el ``Host`` vacío pasaría.
    """
    monkeypatch.setattr(ajustes, "hosts_permitidos", ("192.168.1.50", "::1"))
    respuesta = TestClient(app).get("/api/salud", headers={"Host": host})
    assert respuesta.status_code == 400
    assert respuesta.json()["error"]["codigo"] == "HOST_NO_PERMITIDO"


def test_host_ajeno_se_rechaza_antes_que_la_exigencia_de_entrada(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con el control activado, un Host ajeno da 400 y no 401: es el más externo."""
    monkeypatch.setattr(ajustes, "hosts_permitidos", HOSTS)
    respuesta = cliente.get("/api/acceso/yo", headers={"Host": "malo.ejemplo"})
    assert respuesta.status_code == 400
    assert respuesta.json()["error"]["codigo"] == "HOST_NO_PERMITIDO"


def _detras_del_proxy(ip_cliente: str) -> TestClient:
    """La aplicación tal como la ve uvicorn con ``--proxy-headers`` en 127.0.0.1."""
    envuelta = ProxyHeadersMiddleware(app, trusted_hosts="127.0.0.1")
    return TestClient(envuelta, base_url="http://192.168.1.50", client=(ip_cliente, 50000))


@pytest.mark.usefixtures("cliente")  # el control activado, con «ana»
def test_https_del_proxy_cuenta_desde_127(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ajustes, "cookie_segura", True)
    monkeypatch.setattr(ajustes, "hosts_permitidos", HOSTS)
    navegador = _detras_del_proxy("127.0.0.1")
    navegador.headers["X-Forwarded-Proto"] = "https"
    respuesta = entrar(navegador)
    assert "secure" in respuesta.headers["set-cookie"].lower()
    assert COOKIE_SEGURA in respuesta.headers["set-cookie"]
    # Una petición que cambia algo, con el Origin de la página, se atiende (no da 403).
    # La cookie va a mano: el cliente de pruebas habla http y no enviaría una «Secure».
    cookie = f"{COOKIE_SEGURA}={respuesta.cookies[COOKIE_SEGURA]}"
    cambio = navegador.post(
        "/api/acceso/salir", headers={"Origin": "https://192.168.1.50", "Cookie": cookie}
    )
    assert cambio.status_code == 204, cambio.text


HOSTS_TUNEL = ("cruce.ejemplo.mx", "192.168.1.50")


def _por_el_tunel() -> TestClient:
    """Como ``_detras_del_proxy``, pero con el nombre público que llega por el túnel."""
    envuelta = ProxyHeadersMiddleware(app, trusted_hosts="127.0.0.1")
    return TestClient(envuelta, base_url="http://cruce.ejemplo.mx", client=("127.0.0.1", 50000))


def _navegador_del_tunel(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(ajustes, "cookie_segura", True)
    monkeypatch.setattr(ajustes, "hosts_permitidos", HOSTS_TUNEL)
    navegador = _por_el_tunel()
    navegador.headers["X-Forwarded-Proto"] = "https"
    navegador.headers["X-Forwarded-For"] = "203.0.113.9, 198.51.100.7"
    return navegador


@pytest.mark.usefixtures("cliente")  # el control activado, con «ana»
def test_por_el_tunel_se_entra_y_sale(monkeypatch: pytest.MonkeyPatch) -> None:
    navegador = _navegador_del_tunel(monkeypatch)
    respuesta = entrar(navegador)
    assert "secure" in respuesta.headers["set-cookie"].lower()
    cookie = f"{COOKIE_SEGURA}={respuesta.cookies[COOKIE_SEGURA]}"
    cambio = navegador.post(
        "/api/acceso/salir",
        headers={"Origin": "https://cruce.ejemplo.mx", "Cookie": cookie},
    )
    assert cambio.status_code == 204, cambio.text


@pytest.mark.usefixtures("cliente")  # el control activado, con «ana»
def test_por_el_tunel_un_origin_ajeno_da_403(monkeypatch: pytest.MonkeyPatch) -> None:
    navegador = _navegador_del_tunel(monkeypatch)
    respuesta = entrar(navegador)
    cookie = f"{COOKIE_SEGURA}={respuesta.cookies[COOKIE_SEGURA]}"
    cambio = navegador.post(
        "/api/acceso/salir", headers={"Origin": "https://otra.web", "Cookie": cookie}
    )
    assert cambio.status_code == 403
    assert cambio.json()["error"]["codigo"] == "ORIGEN_NO_PERMITIDO"


@pytest.mark.usefixtures("cliente")  # el control activado, con «ana»
def test_por_el_tunel_la_actividad_guarda_la_ip_real(monkeypatch: pytest.MonkeyPatch) -> None:
    navegador = _navegador_del_tunel(monkeypatch)
    entrar(navegador)
    entradas = [
        a for a in acceso.actividad().consultar(FiltroActividad(), 500) if a.tipo == "ENTRADA"
    ]
    assert entradas[0].ip == "198.51.100.7"  # el último apunte es el primero de la lista
    assert all(a.ip != "203.0.113.9" for a in entradas)


@pytest.mark.usefixtures("cliente")  # el control activado, con «ana»
def test_https_del_proxy_no_cuenta_desde_otra_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    """Un equipo de la red que escribe ``X-Forwarded-Proto`` no se salta la cookie segura."""
    monkeypatch.setattr(ajustes, "cookie_segura", True)
    navegador = _detras_del_proxy("192.168.1.77")
    respuesta = navegador.post(
        "/api/acceso/entrar",
        json={"usuario": "ana", "contrasena": CLAVE_ANA},
        headers={"X-Forwarded-Proto": "https"},
    )
    assert respuesta.status_code == 403
    assert respuesta.json()["error"]["codigo"] == "CONEXION_NO_SEGURA"
    assert "set-cookie" not in respuesta.headers


# --- Cabecera «no-store» en todo /api (spec del acceso con Cloudflare, §5.3.1) ---


@pytest.fixture
def cliente_sesiones(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Aplicación con las sesiones de trabajo en una carpeta de la prueba."""
    monkeypatch.setattr(gestor, "raiz", tmp_path / "sesiones")
    with TestClient(app) as instancia:
        yield instancia


def test_toda_respuesta_de_api_lleva_no_store(cliente_sesiones: TestClient) -> None:
    assert cliente_sesiones.get("/api/salud").headers["cache-control"] == "no-store"
    assert cliente_sesiones.get("/api/algoritmos").headers["cache-control"] == "no-store"
    creada = cliente_sesiones.post("/api/sesion")
    assert creada.status_code == 201
    assert creada.headers["cache-control"] == "no-store"


def test_una_ruta_inexistente_de_api_tambien_lleva_no_store(cliente_sesiones: TestClient) -> None:
    respuesta = cliente_sesiones.get("/api/no_existe")
    assert respuesta.status_code == 404
    assert respuesta.headers["cache-control"] == "no-store"


def _descarga_cruce(cliente: TestClient, tmp_path: Path, formato: str) -> str:
    sesion = api_cruce.crear_sesion(cliente)
    api_cruce.subir(cliente, sesion, "a", escribir_csv(tmp_path / "padron.csv", api_cruce.FILAS_A))
    api_cruce.subir(cliente, sesion, "b", escribir_csv(tmp_path / "bajas.csv", api_cruce.FILAS_B))
    tarea = api_cruce.cruzar(cliente, sesion)
    salida = generar_descarga(
        cliente,
        f"/api/sesion/{sesion}/cruce/{tarea}/salida",
        {"columnas_a": ["NOMBRE"], "formato": formato},
    )
    return f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}"


def _descarga_separar(cliente: TestClient, tmp_path: Path) -> str:
    sesion = api_consolidacion.sesion_nueva(cliente)
    base = crear_base_con_formato(tmp_path / "base.xlsx")
    assert api_consolidacion.subir(cliente, sesion, base, "base").status_code == 200
    tarea = api_consolidacion.lanzar_separar(cliente, sesion, ["nombre"])
    assert api_consolidacion.esperar_separar(cliente, sesion, tarea)["estado"] == "completado"
    salida = cliente.get(f"/api/sesion/{sesion}/consolidacion/separar/{tarea}/resultado").json()
    return f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}"


def _descarga_duplicados(cliente: TestClient, tmp_path: Path) -> str:
    sesion = api_duplicados.con_archivo(cliente, tmp_path, api_duplicados.FILAS)
    tarea = api_duplicados.buscar(cliente, sesion)
    salida = generar_descarga(
        cliente,
        f"/api/sesion/{sesion}/duplicados/{tarea}/salida",
        {"formato": "xlsx", "filas": "todas"},
    )
    return f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}"


def _descarga_comparar(cliente: TestClient, tmp_path: Path) -> str:
    sesion = api_comparacion.con_versiones(cliente, tmp_path)
    tarea = api_comparacion.comparar(cliente, sesion)
    salida = generar_descarga(cliente, f"/api/sesion/{sesion}/comparacion/{tarea}/informe")
    return f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}"


def _descarga_unir(cliente: TestClient, tmp_path: Path) -> str:
    partes = [
        api_union.crear_xlsx(tmp_path / "p1.xlsx", api_union.PARTE_3),
        escribir_csv(tmp_path / "p2.csv", api_union.PARTE_2),
    ]
    sesion, _ = api_union.con_partes(cliente, partes)
    tarea = api_union.unir(cliente, sesion)
    salida = generar_descarga(
        cliente, f"/api/sesion/{sesion}/union/{tarea}/salida", {"formato": "xlsx"}
    )
    return f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}"


def _descarga_consolidar(cliente: TestClient, tmp_path: Path, modo: str) -> str:
    sesion = api_consolidacion.sesion_nueva(cliente)
    base = crear_base_con_formato(tmp_path / "base.xlsx")
    assert api_consolidacion.subir(cliente, sesion, base, "base").status_code == 200
    salida = generar_descarga(
        cliente, f"/api/sesion/{sesion}/consolidacion/descarga", {"modo": modo}
    )
    return f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}"


def _descarga_limpiar(cliente: TestClient, tmp_path: Path) -> str:
    sesion = api_limpieza.con_xlsx(cliente, tmp_path)
    tarea = api_limpieza.limpiar_hasta_el_final(cliente, sesion, api_limpieza.pedir("NOMBRE"))
    salida = cliente.get(f"/api/sesion/{sesion}/limpieza/{tarea}/resultado").json()
    return f"/api/sesion/{sesion}/descargas/{salida['id_descarga']}"


_PREPARAR_DESCARGA: dict[str, Callable[[TestClient, Path], str]] = {
    "cruce_xlsx": lambda c, t: _descarga_cruce(c, t, "xlsx"),
    "cruce_csv": lambda c, t: _descarga_cruce(c, t, "csv"),
    "separar_zip": _descarga_separar,
    "duplicados": _descarga_duplicados,
    "comparar": _descarga_comparar,
    "unir": _descarga_unir,
    "limpiar": _descarga_limpiar,
    "consolidar_formato": lambda c, t: _descarga_consolidar(c, t, "formato"),
    "consolidar_datos": lambda c, t: _descarga_consolidar(c, t, "datos"),
}


@pytest.mark.parametrize("trabajo", list(_PREPARAR_DESCARGA))
def test_las_descargas_llevan_no_store(
    cliente_sesiones: TestClient, tmp_path: Path, trabajo: str
) -> None:
    ruta = _PREPARAR_DESCARGA[trabajo](cliente_sesiones, tmp_path)
    respuesta = cliente_sesiones.get(ruta)
    assert respuesta.status_code == 200
    assert "no-store" in respuesta.headers["cache-control"]


def test_la_interfaz_se_guarda_en_el_navegador_como_debe(cliente_sesiones: TestClient) -> None:
    """Fuera de ``/api`` no hay ``no-store``. Lo de ``/assets/`` (con la huella en el
    nombre) se guarda un año; ``index.html`` y ``tema-inicial.js`` se vuelven a
    comprobar en cada carga, con su ``ETag``: tras actualizar, una página vieja pediría
    archivos que ya no existen. Un 404 no se marca para guardar."""
    dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if not (dist / "index.html").exists():
        pytest.skip("La interfaz no está construida (frontend/dist).")
    indice = cliente_sesiones.get("/")
    assert indice.status_code == 200
    assert indice.headers["cache-control"] == "no-cache"
    assert indice.headers["content-type"] == "text/html; charset=utf-8"
    assert indice.content == (dist / "index.html").read_bytes()
    assert indice.headers["etag"]
    assert indice.headers["last-modified"]
    assert cliente_sesiones.get("/tema-inicial.js").headers["cache-control"] == "no-cache"
    archivo = next((dist / "assets").glob("*.js"))
    recurso = cliente_sesiones.get(f"/assets/{archivo.name}")
    assert recurso.status_code == 200
    assert recurso.headers["cache-control"] == "public, max-age=31536000, immutable"
    # Con su ETag, el navegador recibe un 304, con la misma cabecera y sin «no-store».
    otra_vez = cliente_sesiones.get("/", headers={"If-None-Match": indice.headers["etag"]})
    assert otra_vez.status_code == 304
    assert otra_vez.headers["cache-control"] == "no-cache"
    falta = cliente_sesiones.get("/assets/no-existe-1234.js")
    assert falta.status_code == 404
    assert "immutable" not in falta.headers.get("cache-control", "")


def _directivas(politica: str) -> dict[str, list[str]]:
    """La CSP como directiva -> sus fuentes."""
    directivas: dict[str, list[str]] = {}
    for parte in politica.split(";"):
        nombre, *fuentes = parte.split()
        assert nombre not in directivas, f"directiva repetida: {nombre}"
        directivas[nombre] = fuentes
    return directivas


FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


@pytest.mark.parametrize(
    ("base", "esperado"),
    [
        ("http://192.168.1.50", "http://192.168.1.50"),
        ("http://127.0.0.1:23456", "http://127.0.0.1:23456"),
        ("https://cruce.ejemplo.mx", "https://cruce.ejemplo.mx"),
    ],
)
def test_la_csp_solo_deja_los_scripts_de_la_interfaz(base: str, esperado: str) -> None:
    """Cloudflare metió su beacon de analítica (RUM) en la página en la primera
    instalación real. Con la CSP el navegador no ejecuta lo inyectado: ni de otro
    dominio ni de ``/cdn-cgi/`` del propio (Rocket Loader, la ofuscación de correos),
    porque los scripts sólo valen de ``/assets/`` y ``/tema-inicial.js``."""
    respuesta = TestClient(app, base_url=base).get("/api/salud")
    assert respuesta.status_code == 200
    politica = respuesta.headers["content-security-policy"]
    directivas = _directivas(politica)
    assert directivas["script-src"] == [f"{esperado}/assets/", f"{esperado}/tema-inicial.js"]
    assert directivas["default-src"] == ["'self'"]
    assert directivas["style-src"] == ["'self'"]
    assert directivas["img-src"] == ["'self'", "data:"]
    assert directivas["connect-src"] == ["'self'"]
    assert directivas["object-src"] == ["'none'"]
    assert directivas["base-uri"] == ["'none'"]
    assert directivas["frame-ancestors"] == ["'none'"]
    assert "unsafe" not in politica
    assert "cloudflareinsights" not in politica and "cdn-cgi" not in politica


@pytest.mark.parametrize("host", ["[::1]:8000", "malo;script-src *", ""])
def test_con_un_host_raro_la_csp_queda_en_self(host: str) -> None:
    """Una IPv6 no cabe en una fuente de la CSP (el navegador la ignoraría y no
    cargaría la interfaz) y un Host con «;» añadiría directivas: entonces 'self'."""
    respuesta = TestClient(app).get("/api/salud", headers={"Host": host})
    directivas = _directivas(respuesta.headers["content-security-policy"])
    assert directivas["script-src"] == ["'self'"]
    assert set(directivas) >= {"default-src", "object-src", "frame-ancestors"}


def test_la_csp_va_tambien_en_la_interfaz_y_en_los_errores(cliente_sesiones: TestClient) -> None:
    """Lo que importa es la página (la que Cloudflare reescribe), y también las
    respuestas de error, que no pasan por las rutas."""
    respuestas = [cliente_sesiones.get("/api/no-existe")]
    if (FRONTEND / "dist" / "index.html").exists():
        respuestas.append(cliente_sesiones.get("/"))
    for respuesta in respuestas:
        assert "script-src" in respuesta.headers["content-security-policy"]


def test_la_documentacion_no_lleva_csp(monkeypatch: pytest.MonkeyPatch) -> None:
    """Con el control apagado existe /docs, que FastAPI carga de un CDN: la CSP la rompería."""
    monkeypatch.setattr(ajustes, "autenticacion_activada", False)
    respuesta = TestClient(app).get("/docs")
    assert respuesta.status_code == 200
    assert "content-security-policy" not in respuesta.headers


@pytest.mark.parametrize(
    "indice",
    [FRONTEND / "index.html", FRONTEND / "dist" / "index.html"],
    ids=["fuente", "construida"],
)
def test_la_interfaz_no_tiene_scripts_en_linea(indice: Path) -> None:
    """La CSP no admite scripts en línea: el del tema va en public/tema-inicial.js."""
    if not indice.exists():
        pytest.skip("La interfaz no está construida (frontend/dist).")
    texto = indice.read_text(encoding="utf-8")
    etiquetas = re.findall(r"<script\b[^>]*>(.*?)</script>", texto, flags=re.DOTALL)
    assert etiquetas, "sin ningún <script>"
    assert all(cuerpo.strip() == "" for cuerpo in etiquetas)
    assert re.search(r'<script src="/tema-inicial\.js"></script>', texto)
    assert (
        (indice.parent / ("public" if indice.parent == FRONTEND else ""))
        .joinpath("tema-inicial.js")
        .is_file()
    )
    # Ni manejadores en línea («onload=…»), que la CSP también bloquea.
    assert not re.search(r"<[^>]*\son[a-z]+\s*=", texto, flags=re.IGNORECASE)


def test_ninguna_ruta_redirige() -> None:
    """Ni en las rutas ni en ``main.py`` (los middlewares y el montaje de la interfaz):
    ni ``RedirectResponse``, ni un 30x escrito a mano o con ``status.HTTP_30x``."""
    backend = Path(__file__).resolve().parents[1]
    archivos = [*sorted((backend / "rutas").glob("*.py")), backend / "main.py"]
    patron = re.compile(r"RedirectResponse|status_code\s*=\s*30[0-8]|HTTP_30[0-8]")
    for archivo in archivos:
        texto = archivo.read_text(encoding="utf-8")
        assert not patron.search(texto), (
            f"{archivo.name}: La interfaz trata una redirección como Access caducado (spec §5.3)"
        )
    # La guarda ve lo que tiene que ver.
    assert patron.search("status.HTTP_307_TEMPORARY_REDIRECT")
    assert patron.search("status_code=308")


@pytest.mark.parametrize("ruta", ["/api/salud", "/api/algoritmos", "/api/acceso/yo"])
def test_una_ruta_de_api_con_barra_final_no_redirige(
    cliente_sesiones: TestClient, ruta: str
) -> None:
    """Spec §5.3: la interfaz trata una redirección como Access caducado. Rutas que
    responden de verdad a un GET sin la barra (``/api/sesion`` es un POST: con GET
    sólo se medía un 404 o un 405); con la barra, 404, nunca un 307 hacia la buena."""
    sin_barra = cliente_sesiones.get(ruta, follow_redirects=False)
    assert sin_barra.status_code == 200, sin_barra.status_code
    respuesta = cliente_sesiones.get(f"{ruta}/", follow_redirects=False)
    assert respuesta.status_code == 404, respuesta.status_code
    assert "no-store" in respuesta.headers["cache-control"]


def test_con_barra_final_no_redirige_ni_sin_la_interfaz_montada(
    cliente_sesiones: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sin `frontend/dist` no hay montaje en «/» que atrape la ruta: ahí actuaría el 307."""
    sin_montaje = [r for r in app.router.routes if getattr(r, "path", None) != ""]
    monkeypatch.setattr(app.router, "routes", sin_montaje)
    respuesta = cliente_sesiones.get("/api/salud/", follow_redirects=False)
    assert not 300 <= respuesta.status_code < 400, respuesta.status_code


# La aplicación instalable desde el navegador (Chrome y Edge: «Instalar CruceFuzzy»).
# Sólo el manifiesto y los íconos, sin service worker: nada se guarda en el equipo.


def _manifiesto(base: Path) -> dict[str, Any]:
    ruta = base / "manifest.webmanifest"
    if not ruta.exists():
        pytest.skip("La interfaz no está construida (frontend/dist).")
    datos: dict[str, Any] = json.loads(ruta.read_text(encoding="utf-8"))
    return datos


@pytest.mark.parametrize(
    "base", [FRONTEND / "public", FRONTEND / "dist"], ids=["fuente", "construida"]
)
def test_el_manifiesto_tiene_lo_que_pide_la_instalacion(base: Path) -> None:
    """Chrome y Edge ofrecen instalar con nombre, ``start_url``, ``display`` de ventana
    propia y un ícono de 192 y otro de 512 que existan, del tamaño que dicen."""
    datos = _manifiesto(base)
    assert datos["name"] == "CruceFuzzy"
    assert datos["short_name"]
    assert datos["start_url"] == "/"
    assert datos["scope"] == "/"
    assert datos["display"] == "standalone"
    assert datos["lang"] == "es"
    iconos = datos["icons"]
    assert {icono["sizes"] for icono in iconos} >= {"192x192", "512x512"}
    for icono in iconos:
        archivo = base / icono["src"].lstrip("/")
        assert archivo.is_file(), icono["src"]
        assert icono["type"] == "image/png"
        ancho, alto = (int(n) for n in icono["sizes"].split("x"))
        # El ancho y el alto de un PNG van en los bytes 16-24 (la cabecera IHDR).
        cabecera = archivo.read_bytes()[16:24]
        assert (int.from_bytes(cabecera[:4]), int.from_bytes(cabecera[4:])) == (ancho, alto)
    # Sin service worker: nada de la aplicación se guarda en el equipo.
    assert "serviceworker" not in datos
    assert not list(base.glob("sw*.js"))


@pytest.mark.parametrize(
    "indice",
    [FRONTEND / "index.html", FRONTEND / "dist" / "index.html"],
    ids=["fuente", "construida"],
)
def test_la_interfaz_enlaza_el_manifiesto_con_credenciales(indice: Path) -> None:
    """Sin ``crossorigin="use-credentials"`` el navegador pide el manifiesto sin cookies,
    y por el túnel Access lo mandaría a su puerta: no se ofrecería instalar."""
    if not indice.exists():
        pytest.skip("La interfaz no está construida (frontend/dist).")
    texto = indice.read_text(encoding="utf-8")
    assert re.search(
        r'<link rel="manifest" href="/manifest\.webmanifest" crossorigin="use-credentials"',
        texto,
    )
    assert re.search(r'<meta name="theme-color"', texto)
    assert "serviceWorker" not in texto


def test_el_manifiesto_se_sirve_con_su_tipo(cliente_sesiones: TestClient) -> None:
    """Con su tipo, ``no-cache`` como ``index.html`` (cambia al actualizar) y la CSP,
    que lo deja cargar con ``default-src 'self'``."""
    if not (FRONTEND / "dist" / "manifest.webmanifest").exists():
        pytest.skip("La interfaz no está construida (frontend/dist).")
    respuesta = cliente_sesiones.get("/manifest.webmanifest")
    assert respuesta.status_code == 200
    assert respuesta.headers["content-type"] == "application/manifest+json"
    assert respuesta.headers["cache-control"] == "no-cache"
    directivas = _directivas(respuesta.headers["content-security-policy"])
    assert directivas["default-src"] == ["'self'"]
    assert "manifest-src" not in directivas
    icono = cliente_sesiones.get("/icono-512.png")
    assert icono.status_code == 200
    assert icono.headers["content-type"] == "image/png"

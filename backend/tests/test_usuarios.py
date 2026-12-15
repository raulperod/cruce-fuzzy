"""Pruebas del motor de usuarios: reglas, contraseñas, bloqueo y administradores."""

from __future__ import annotations

import sqlite3
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from config import ajustes
from errores import (
    AccesoDenegado,
    BaseDeOtraVersion,
    CambioDeContrasenaPendiente,
    ContrasenaNoValida,
    CredencialesIncorrectas,
    CuentaBloqueada,
    DemasiadosIntentos,
    ErrorAplicacion,
    NoAutenticado,
    OrigenNoPermitido,
    ServidorOcupado,
    SinAdministrador,
    UltimoAdministrador,
    UsuarioNoValido,
    UsuarioYaExiste,
)
from servicios.base_datos import VERSION_ESQUEMA, abrir_base
from servicios.usuarios import EQUIPO_CONSOLA, AlmacenUsuarios, contrasena_temporal

CLAVE = "clave-de-prueba-1"
MAL = "mal-mal-mal-1"


class RelojFalso:
    def __init__(self) -> None:
        self.ahora = datetime(2026, 11, 3, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.ahora

    def avanzar(self, **kwargs: float) -> None:
        self.ahora += timedelta(**kwargs)


@pytest.fixture(autouse=True)
def scrypt_barato(monkeypatch: pytest.MonkeyPatch) -> None:
    """Parámetros mínimos: las pruebas comprueban lógica, no el coste real."""
    monkeypatch.setattr(ajustes, "scrypt_n", 2**4)


@pytest.fixture
def reloj() -> RelojFalso:
    return RelojFalso()


@pytest.fixture
def ruta_base(tmp_path: Path) -> Path:
    return tmp_path / "datos" / "usuarios.sqlite3"


@pytest.fixture
def almacen(ruta_base: Path, reloj: RelojFalso) -> Iterator[AlmacenUsuarios]:
    conexion = abrir_base(ruta_base)
    yield AlmacenUsuarios(conexion, threading.Lock(), reloj)
    conexion.close()


def alta(almacen: AlmacenUsuarios, usuario: str = "ana", papel: str = "usuario") -> None:
    almacen.crear(usuario, "Ana", papel, CLAVE, debe_cambiar=False)  # type: ignore[arg-type]


def fallar(almacen: AlmacenUsuarios, veces: int, usuario: str = "ana") -> None:
    for _ in range(veces):
        with pytest.raises((CredencialesIncorrectas, CuentaBloqueada)):
            almacen.comprobar(usuario, MAL)


def test_abrir_base_crea_carpeta_tablas_y_wal(ruta_base: Path) -> None:
    conexion = abrir_base(ruta_base)
    try:
        tablas = {
            f[0] for f in conexion.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert {"usuarios", "entradas"} <= tablas
        assert conexion.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conexion.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    finally:
        conexion.close()


@pytest.mark.parametrize("mal", ["ab", "a b", "ña", "a" * 41, "", "ana\n"])
def test_reglas_de_usuario(almacen: AlmacenUsuarios, mal: str) -> None:
    with pytest.raises(UsuarioNoValido):
        almacen.crear(mal, "Ana", "usuario", CLAVE, debe_cambiar=False)


def test_usuario_se_guarda_en_minusculas(almacen: AlmacenUsuarios) -> None:
    creado = almacen.crear("Ana.Lopez", "Ana López", "usuario", CLAVE, debe_cambiar=False)
    assert creado.usuario == "ana.lopez"
    assert almacen.obtener("ANA.LOPEZ") is not None
    almacen.crear("a" * 40, "Largo", "usuario", CLAVE, debe_cambiar=False)


def test_nombre_y_papel_validos(almacen: AlmacenUsuarios) -> None:
    with pytest.raises(UsuarioNoValido):
        almacen.crear("ana", "   ", "usuario", CLAVE, debe_cambiar=False)
    with pytest.raises(UsuarioNoValido):
        almacen.crear("ana", "x" * 81, "usuario", CLAVE, debe_cambiar=False)
    with pytest.raises(UsuarioNoValido):
        almacen.crear("ana", "Ana", "jefe", CLAVE, debe_cambiar=False)  # type: ignore[arg-type]


def test_reglas_de_contrasena(almacen: AlmacenUsuarios) -> None:
    with pytest.raises(ContrasenaNoValida) as corta:
        almacen.crear("ana.lopez", "Ana", "usuario", "123456789", debe_cambiar=False)
    assert "10" in corta.value.mensaje
    with pytest.raises(ContrasenaNoValida) as igual:
        almacen.crear("Ana.Lopez.X", "Ana", "usuario", "ana.lopez.x", debe_cambiar=False)
    assert igual.value.codigo == "CONTRASENA_NO_VALIDA"
    assert "usuario" in igual.value.mensaje
    with pytest.raises(ContrasenaNoValida):
        almacen.crear("ana.lopez.x", "Ana", "usuario", "ANA.LOPEZ.X", debe_cambiar=False)
    with pytest.raises(ContrasenaNoValida) as larga:
        almacen.crear("ana.lopez", "Ana", "usuario", "x" * 129, debe_cambiar=False)
    assert "128" in larga.value.mensaje
    almacen.crear("ana.lopez", "Ana", "usuario", "x" * 10, debe_cambiar=False)
    almacen.crear("beto", "Beto", "usuario", "y" * 128, debe_cambiar=False)
    # Nada quedó guardado de los intentos fallidos
    assert [u.usuario for u in almacen.listar()] == ["ana.lopez", "beto"]


def test_la_contrasena_no_se_guarda_en_claro(almacen: AlmacenUsuarios, ruta_base: Path) -> None:
    secreta = "Esto-Es-Secreto-987"
    almacen.crear("ana", "Ana", "usuario", secreta, debe_cambiar=False)
    nueva = "Otra-Muy-Secreta-654"
    almacen.cambiar_contrasena("ana", secreta, nueva)
    almacen.comprobar("ana", nueva)
    # Con WAL parte de lo escrito vive en el archivo -wal: se miran todos.
    archivos = list(ruta_base.parent.iterdir())
    assert len(archivos) >= 2
    for archivo in archivos:
        contenido = archivo.read_bytes()
        assert secreta.encode() not in contenido
        assert nueva.encode() not in contenido
    with sqlite3.connect(ruta_base) as lectora:
        guardado = lectora.execute("SELECT hash_contrasena FROM usuarios").fetchone()[0]
    partes = guardado.split("$")
    assert partes[0] == "scrypt"
    assert len(partes) == 6


def test_comprobar_da_el_mismo_error(almacen: AlmacenUsuarios) -> None:
    alta(almacen, "ana")
    alta(almacen, "jefe", "administrador")
    almacen.modificar("ana", activo=False)
    mensajes = set()
    for usuario, clave in [("jefe", MAL), ("nadie", CLAVE), ("ana", CLAVE)]:
        with pytest.raises(CredencialesIncorrectas) as error:
            almacen.comprobar(usuario, clave)
        mensajes.add((error.value.mensaje, error.value.codigo, error.value.estado_http))
    assert len(mensajes) == 1
    assert mensajes.pop()[0] == "Usuario o contraseña incorrectos"


def test_usuario_inexistente_tambien_gasta_scrypt(
    almacen: AlmacenUsuarios, monkeypatch: pytest.MonkeyPatch
) -> None:
    import servicios.usuarios as modulo

    llamadas: list[int] = []
    real = modulo.hashlib.scrypt

    def espia(*args: object, **kwargs: object) -> bytes:
        llamadas.append(1)
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(modulo.hashlib, "scrypt", espia)
    with pytest.raises(CredencialesIncorrectas):
        almacen.comprobar("nadie", CLAVE)
    assert len(llamadas) == 1


def test_comprobar_normaliza_el_usuario(almacen: AlmacenUsuarios) -> None:
    alta(almacen, "ana.lopez")
    assert almacen.comprobar("  ANA.lopez ", CLAVE).usuario == "ana.lopez"


def test_comprobar_acepta_la_contrasena_tal_cual(almacen: AlmacenUsuarios) -> None:
    almacen.crear("ana", "Ana", "usuario", "  con espacios  ", debe_cambiar=False)
    almacen.comprobar("ana", "  con espacios  ")
    with pytest.raises(CredencialesIncorrectas):
        almacen.comprobar("ana", "con espacios")


def test_bloqueo(almacen: AlmacenUsuarios, reloj: RelojFalso) -> None:
    alta(almacen)
    fallar(almacen, 4)
    with pytest.raises(CuentaBloqueada) as bloqueo:
        almacen.comprobar("ana", MAL)
    assert bloqueo.value.estado_http == 403
    assert "15" in bloqueo.value.mensaje
    # La correcta tampoco entra, y el aviso cuenta los minutos que quedan
    reloj.avanzar(minutes=5)
    with pytest.raises(CuentaBloqueada) as aun:
        almacen.comprobar("ana", CLAVE)
    assert "10" in aun.value.mensaje
    assert almacen.obtener("ana").bloqueado_hasta is not None  # type: ignore[union-attr]
    reloj.avanzar(minutes=10)
    assert almacen.comprobar("ana", CLAVE).bloqueado_hasta is None


def test_un_acierto_pone_los_fallos_a_cero(almacen: AlmacenUsuarios) -> None:
    alta(almacen)
    fallar(almacen, 4)
    almacen.comprobar("ana", CLAVE)
    fallar(almacen, 4)
    almacen.comprobar("ana", CLAVE)


def test_tras_el_bloqueo_se_vuelve_a_empezar(almacen: AlmacenUsuarios, reloj: RelojFalso) -> None:
    alta(almacen)
    fallar(almacen, 5)
    reloj.avanzar(minutes=16)
    with pytest.raises(CredencialesIncorrectas):  # un intento fallido suelto no bloquea de nuevo
        almacen.comprobar("ana", MAL)
    almacen.comprobar("ana", CLAVE)


def test_desbloquear(almacen: AlmacenUsuarios) -> None:
    alta(almacen)
    fallar(almacen, 5)
    with pytest.raises(CuentaBloqueada):
        almacen.comprobar("ana", CLAVE)
    assert almacen.desbloquear("ana").bloqueado_hasta is None
    almacen.comprobar("ana", CLAVE)


def test_nunca_sin_administrador(almacen: AlmacenUsuarios) -> None:
    alta(almacen, "jefe", "administrador")
    assert almacen.hay_administrador()
    with pytest.raises(UltimoAdministrador):
        almacen.modificar("jefe", activo=False)
    with pytest.raises(UltimoAdministrador):
        almacen.modificar("jefe", papel="usuario")
    assert almacen.obtener("jefe").activo  # type: ignore[union-attr]
    alta(almacen, "otro", "administrador")
    almacen.modificar("jefe", activo=False)
    # Un administrador desactivado no cuenta
    with pytest.raises(UltimoAdministrador):
        almacen.modificar("otro", papel="usuario")
    assert almacen.hay_administrador()
    almacen.modificar("jefe", activo=True)
    almacen.modificar("otro", papel="usuario")
    almacen.modificar("jefe", nombre="Jefa")
    assert almacen.obtener("jefe").nombre == "Jefa"  # type: ignore[union-attr]


def test_hay_administrador_ignora_usuarios(almacen: AlmacenUsuarios) -> None:
    assert not almacen.hay_administrador()
    alta(almacen, "ana", "usuario")
    assert not almacen.hay_administrador()


def test_restablecer(almacen: AlmacenUsuarios) -> None:
    alta(almacen)
    temporal = almacen.restablecer("ana")
    assert len(temporal) == 14
    assert almacen.comprobar("ana", temporal).debe_cambiar
    with pytest.raises(CredencialesIncorrectas):
        almacen.comprobar("ana", CLAVE)


def test_restablecer_levanta_el_bloqueo(almacen: AlmacenUsuarios) -> None:
    alta(almacen)
    fallar(almacen, 5)
    temporal = almacen.restablecer("ana")
    almacen.comprobar("ana", temporal)


def test_cambiar_contrasena_pide_la_actual(almacen: AlmacenUsuarios) -> None:
    almacen.crear("ana", "Ana", "usuario", CLAVE, debe_cambiar=True)
    with pytest.raises(CredencialesIncorrectas):
        almacen.cambiar_contrasena("ana", "no-es-la-actual", "nueva-clave-123")
    with pytest.raises(ContrasenaNoValida):
        almacen.cambiar_contrasena("ana", CLAVE, "corta")
    with pytest.raises(ContrasenaNoValida):
        almacen.cambiar_contrasena("ana", CLAVE, CLAVE)
    assert almacen.obtener("ana").debe_cambiar  # type: ignore[union-attr]
    almacen.cambiar_contrasena("ana", CLAVE, "nueva-clave-123")
    assert not almacen.obtener("ana").debe_cambiar  # type: ignore[union-attr]
    assert not almacen.comprobar("ana", "nueva-clave-123").debe_cambiar
    with pytest.raises(CredencialesIncorrectas):
        almacen.comprobar("ana", CLAVE)


def test_poner_contrasena(almacen: AlmacenUsuarios) -> None:
    alta(almacen)
    almacen.poner_contrasena("ana", "puesta-a-mano-1", debe_cambiar=True)
    assert almacen.comprobar("ana", "puesta-a-mano-1").debe_cambiar
    with pytest.raises(ContrasenaNoValida):
        almacen.poner_contrasena("ana", "corta", debe_cambiar=False)


def test_usuario_duplicado_sin_distinguir_mayusculas(almacen: AlmacenUsuarios) -> None:
    alta(almacen, "ana")
    with pytest.raises(UsuarioYaExiste) as error:
        almacen.crear("ANA", "Otra", "usuario", CLAVE, debe_cambiar=False)
    assert error.value.estado_http == 409


def test_otro_error_de_integridad_al_crear_no_es_usuario_repetido(
    almacen: AlmacenUsuarios,
) -> None:
    """Sólo la clave de ``usuarios`` repetida es «ya existe»: otra falla de integridad
    (del apunte que va en la misma transacción, por ejemplo) sube tal cual, sin alta."""

    def falla(conexion: sqlite3.Connection) -> None:
        raise sqlite3.IntegrityError("FOREIGN KEY constraint failed")

    with pytest.raises(sqlite3.IntegrityError):
        almacen.crear("ana", "Ana", "usuario", CLAVE, debe_cambiar=False, al_escribir=falla)
    assert almacen.obtener("ana") is None


def test_contrasena_temporal_sin_confundibles() -> None:
    generadas = [contrasena_temporal() for _ in range(200)]
    assert len(set(generadas)) == 200
    for texto in generadas:
        assert len(texto) == 14
        assert texto.isalnum()
        assert texto.isascii()
        assert not set(texto) & set("0O1lI")


def test_ultimo_acceso_y_listado(almacen: AlmacenUsuarios, reloj: RelojFalso) -> None:
    alta(almacen, "beto")
    alta(almacen, "ana")
    assert almacen.obtener("ana").ultimo_acceso is None  # type: ignore[union-attr]
    almacen.comprobar("ana", CLAVE)
    assert almacen.obtener("ana").ultimo_acceso == reloj()  # type: ignore[union-attr]
    assert [u.usuario for u in almacen.listar()] == ["ana", "beto"]
    assert almacen.obtener("nadie") is None


def test_errores_nuevos_tienen_codigo_y_estado() -> None:
    esperados = {
        CredencialesIncorrectas: ("CREDENCIALES_INCORRECTAS", 401),
        CuentaBloqueada: ("CUENTA_BLOQUEADA", 403),
        DemasiadosIntentos: ("DEMASIADOS_INTENTOS", 429),
        UsuarioYaExiste: ("USUARIO_YA_EXISTE", 409),
        UltimoAdministrador: ("ULTIMO_ADMINISTRADOR", 409),
        ContrasenaNoValida: ("CONTRASENA_NO_VALIDA", 422),
        UsuarioNoValido: ("USUARIO_NO_VALIDO", 422),
        NoAutenticado: ("NO_AUTENTICADO", 401),
        CambioDeContrasenaPendiente: ("CAMBIO_DE_CONTRASENA_PENDIENTE", 403),
        AccesoDenegado: ("ACCESO_DENEGADO", 403),
        OrigenNoPermitido: ("ORIGEN_NO_PERMITIDO", 403),
        SinAdministrador: ("SIN_ADMINISTRADOR", 503),
    }
    for clase, (codigo, estado) in esperados.items():
        assert (clase.codigo, clase.estado_http) == (codigo, estado)


def test_cambiar_contrasena_con_la_actual_mal_cuenta_como_fallo(almacen: AlmacenUsuarios) -> None:
    alta(almacen)
    for _ in range(4):
        with pytest.raises(CredencialesIncorrectas):
            almacen.cambiar_contrasena("ana", MAL, "nueva-clave-123")
    with pytest.raises(CuentaBloqueada):
        almacen.cambiar_contrasena("ana", MAL, "nueva-clave-123")
    with pytest.raises(CuentaBloqueada):
        almacen.comprobar("ana", CLAVE)


def secuencia(
    almacen: AlmacenUsuarios, usuario: str, contrasena: str, veces: int = 6
) -> list[tuple[str, str]]:
    resultado = []
    for _ in range(veces):
        with pytest.raises(ErrorAplicacion) as error:
            almacen.comprobar(usuario, contrasena)
        resultado.append((type(error.value).__name__, error.value.mensaje))
    return resultado


def test_inexistente_desactivado_y_erroneo_se_comportan_igual(almacen: AlmacenUsuarios) -> None:
    alta(almacen, "jefe", "administrador")
    alta(almacen, "ana")
    alta(almacen, "inactivo")
    almacen.modificar("inactivo", activo=False)
    de_existente = secuencia(almacen, "ana", MAL)
    de_inexistente = secuencia(almacen, "fantasma", CLAVE)
    de_desactivado = secuencia(almacen, "inactivo", CLAVE)
    assert de_existente == de_inexistente == de_desactivado
    assert [nombre for nombre, _ in de_existente] == (
        ["CredencialesIncorrectas"] * 4 + ["CuentaBloqueada"] * 2
    )
    # La contraseña correcta del existente tampoco entra mientras dura
    with pytest.raises(CuentaBloqueada):
        almacen.comprobar("ana", CLAVE)


def test_dar_de_alta_un_nombre_bloqueado_no_hereda_el_bloqueo(almacen: AlmacenUsuarios) -> None:
    secuencia(almacen, "futuro", MAL)
    almacen.crear("futuro", "Futuro", "usuario", CLAVE, debe_cambiar=False)
    assert almacen.comprobar("futuro", CLAVE).usuario == "futuro"


def test_los_intentos_viejos_se_barren(
    almacen: AlmacenUsuarios, reloj: RelojFalso, ruta_base: Path
) -> None:
    for i in range(5):
        with pytest.raises(CredencialesIncorrectas):
            almacen.comprobar(f"nadie{i}", MAL)
    reloj.avanzar(minutes=ajustes.minutos_bloqueo + 1)
    with pytest.raises(CredencialesIncorrectas):
        almacen.comprobar("otro", MAL)
    with sqlite3.connect(ruta_base) as lectora:
        # Sólo quedan las del último intento: la de su nombre y la de su equipo.
        filas = lectora.execute("SELECT usuario = '' FROM intentos ORDER BY 1").fetchall()
        assert filas == [(0,), (1,)]


def test_bloqueo_con_peticiones_simultaneas(
    almacen: AlmacenUsuarios, reloj: RelojFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    import servicios.usuarios as modulo

    alta(almacen)
    soltar = threading.Event()
    evaluaciones: list[int] = []
    real = modulo.hashlib.scrypt

    def lenta(*args: object, **kwargs: object) -> bytes:
        evaluaciones.append(1)
        soltar.wait(10)
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(modulo.hashlib, "scrypt", lenta)
    resultados: list[str] = []

    def intento(clave: str) -> None:
        try:
            almacen.comprobar("ana", clave)
            resultados.append("ENTRO")
        except ErrorAplicacion as error:
            resultados.append(type(error).__name__)

    malos = [threading.Thread(target=intento, args=(MAL,)) for _ in range(29)]
    for hilo in malos:
        hilo.start()
    # 5 se quedan evaluando; las otras 24 deben recibir ya el bloqueo, sin evaluar
    limite = time.monotonic() + 10
    while len(resultados) < 24 and time.monotonic() < limite:
        time.sleep(0.01)
    assert resultados == ["CuentaBloqueada"] * 24
    assert len(evaluaciones) == 5
    # La buena llega con el bloqueo ya puesto: no entra y no se evalúa
    buena = threading.Thread(target=intento, args=(CLAVE,))
    buena.start()
    buena.join(10)
    assert resultados[-1] == "CuentaBloqueada"
    soltar.set()
    for hilo in malos:
        hilo.join(10)
    assert len(evaluaciones) == 5
    assert set(resultados) == {"CuentaBloqueada"}
    # Estado final coherente: sigue bloqueada y, pasado el tiempo, la buena entra
    with pytest.raises(CuentaBloqueada):
        almacen.comprobar("ana", CLAVE)
    reloj.avanzar(minutes=16)
    almacen.comprobar("ana", CLAVE)


def test_la_vieja_no_entra_si_se_restablece_mientras_se_calcula(
    almacen: AlmacenUsuarios, monkeypatch: pytest.MonkeyPatch
) -> None:
    import servicios.usuarios as modulo

    alta(almacen)
    real = modulo._verificar

    def cambia_a_mitad(contrasena: str, almacenado: str) -> bool:
        resultado = real(contrasena, almacenado)
        almacen.restablecer("ana")
        return resultado

    monkeypatch.setattr(modulo, "_verificar", cambia_a_mitad)
    with pytest.raises(CredencialesIncorrectas):
        almacen.comprobar("ana", CLAVE)


def test_el_desactivado_a_mitad_no_entra(
    almacen: AlmacenUsuarios, monkeypatch: pytest.MonkeyPatch
) -> None:
    import servicios.usuarios as modulo

    alta(almacen)
    real = modulo._verificar

    def desactiva_a_mitad(contrasena: str, almacenado: str) -> bool:
        resultado = real(contrasena, almacenado)
        almacen.modificar("ana", activo=False)
        return resultado

    monkeypatch.setattr(modulo, "_verificar", desactiva_a_mitad)
    with pytest.raises(CredencialesIncorrectas):
        almacen.comprobar("ana", CLAVE)


def test_tras_un_error_en_la_transaccion_se_sigue_escribiendo(almacen: AlmacenUsuarios) -> None:
    alta(almacen, "ana")
    with pytest.raises(UsuarioYaExiste):
        alta(almacen, "ana")
    alta(almacen, "beto")
    assert [u.usuario for u in almacen.listar()] == ["ana", "beto"]


class _ConexionQueFallaAlConfirmar:
    def __init__(self, real: sqlite3.Connection) -> None:
        self.real = real
        self.fallos_pendientes = 1

    def execute(self, sql: str, *args: object) -> sqlite3.Cursor:
        if sql == "COMMIT" and self.fallos_pendientes:
            self.fallos_pendientes -= 1
            raise sqlite3.OperationalError("database is locked")
        return self.real.execute(sql, *args)  # type: ignore[arg-type]

    def __getattr__(self, nombre: str) -> object:
        return getattr(self.real, nombre)


def test_si_falla_el_commit_se_deshace_y_se_avisa_en_espanol(
    almacen: AlmacenUsuarios, caplog: pytest.LogCaptureFixture
) -> None:
    real = almacen._conexion
    almacen._conexion = _ConexionQueFallaAlConfirmar(real)  # type: ignore[assignment]
    with caplog.at_level("WARNING", logger="cruce_fuzzy"), pytest.raises(ServidorOcupado) as error:
        alta(almacen, "ana")
    avisos = " ".join(r.getMessage() for r in caplog.records)
    assert "OperationalError" in avisos
    assert "ana" not in avisos
    assert error.value.estado_http == 503
    assert "ocupado" in error.value.mensaje
    assert not real.in_transaction
    alta(almacen, "ana")  # la transacción no quedó abierta ni a medias
    assert almacen.obtener("ana") is not None


def test_un_hash_ilegible_responde_como_contrasena_erronea(
    almacen: AlmacenUsuarios, caplog: pytest.LogCaptureFixture
) -> None:
    alta(almacen)
    almacen._conexion.execute("UPDATE usuarios SET hash_contrasena = 'basura$1'")
    with caplog.at_level("WARNING", logger="cruce_fuzzy"), pytest.raises(CredencialesIncorrectas):
        almacen.comprobar("ana", CLAVE)
    avisos = [r.getMessage() for r in caplog.records]
    assert avisos
    assert all("ana" not in a and CLAVE not in a for a in avisos)


def test_se_rehace_el_hash_si_cambian_los_parametros(
    almacen: AlmacenUsuarios, monkeypatch: pytest.MonkeyPatch
) -> None:
    alta(almacen)

    def parametros() -> list[str]:
        fila = almacen._conexion.execute("SELECT hash_contrasena FROM usuarios").fetchone()
        return fila[0].split("$")[1:4]

    assert parametros() == ["16", "8", "1"]
    monkeypatch.setattr(ajustes, "scrypt_n", 2**5)
    almacen.comprobar("ana", CLAVE)
    assert parametros() == ["32", "8", "1"]
    almacen.comprobar("ana", CLAVE)


real_connect = sqlite3.connect


def test_abrir_base_avisa_si_no_queda_en_wal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    ruta = tmp_path / "memoria" / "u.sqlite3"
    # En memoria SQLite no admite WAL y responde otro modo
    monkeypatch.setattr(
        sqlite3, "connect", lambda _ruta, **kwargs: real_connect(":memory:", **kwargs)
    )
    with caplog.at_level("WARNING", logger="cruce_fuzzy"):
        abrir_base(ruta).close()
    assert any("WAL" in r.getMessage() for r in caplog.records)
    assert str(tmp_path) not in " ".join(r.getMessage() for r in caplog.records)


def test_cambiar_contrasena_no_borra_intentos_si_se_bloqueo_mientras_se_calculaba(
    almacen: AlmacenUsuarios, reloj: RelojFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    import servicios.usuarios as modulo

    alta(almacen)
    llego = threading.Event()
    soltar = threading.Event()
    real = modulo._verificar
    resultado: list[object] = []

    def retiene_la_buena(contrasena: str, almacenado: str) -> bool:
        if contrasena == CLAVE and threading.current_thread().name == "buena":
            llego.set()
            soltar.wait(10)
        return real(contrasena, almacenado)

    monkeypatch.setattr(modulo, "_verificar", retiene_la_buena)

    def cambia() -> None:
        try:
            almacen.cambiar_contrasena("ana", CLAVE, "nueva-clave-123")
            resultado.append("OK")
        except ErrorAplicacion as error:
            resultado.append(type(error).__name__)

    buena = threading.Thread(target=cambia, name="buena")
    buena.start()
    assert llego.wait(10)
    for _ in range(3):
        with pytest.raises(CredencialesIncorrectas):
            almacen.cambiar_contrasena("ana", MAL, "otra-clave-1234")
    with pytest.raises(CuentaBloqueada):  # la que hace cinco con la buena en vuelo
        almacen.cambiar_contrasena("ana", MAL, "otra-clave-1234")
    soltar.set()
    buena.join(10)
    assert resultado == ["CuentaBloqueada"]
    reloj.avanzar(minutes=16)
    almacen.comprobar("ana", CLAVE)  # la contraseña no cambió


def test_una_contrasena_nueva_no_valida_no_gasta_intento_ni_scrypt(
    almacen: AlmacenUsuarios, monkeypatch: pytest.MonkeyPatch
) -> None:
    import servicios.usuarios as modulo

    alta(almacen)
    llamadas: list[int] = []
    real = modulo._verificar

    def contando(contrasena: str, almacenado: str) -> bool:
        llamadas.append(1)
        return real(contrasena, almacenado)

    monkeypatch.setattr(modulo, "_verificar", contando)
    for _ in range(10):
        with pytest.raises(ContrasenaNoValida):
            almacen.cambiar_contrasena("ana", MAL, "corta")
    with pytest.raises(ContrasenaNoValida):
        almacen.cambiar_contrasena("ana", MAL, MAL)
    assert llamadas == []
    almacen.comprobar("ana", CLAVE)  # sigue sin bloqueo ni intentos fallidos
    assert llamadas == [1]


def test_los_intentos_no_guardan_el_nombre_escrito(
    almacen: AlmacenUsuarios, ruta_base: Path
) -> None:
    escrito = "xq-contrasena-tecleada-por-error"
    with pytest.raises(CredencialesIncorrectas):
        almacen.comprobar(escrito, MAL)
    with pytest.raises(CredencialesIncorrectas):
        almacen.comprobar("  " + escrito.upper(), MAL)
    for archivo in ruta_base.parent.iterdir():
        contenido = archivo.read_bytes().lower()
        assert escrito.encode() not in contenido
    with sqlite3.connect(ruta_base) as lectora:
        # Mayúsculas y espacios dan la misma clave: es un solo nombre
        assert lectora.execute("SELECT fallos FROM intentos WHERE usuario != ''").fetchall() == [
            (2,)
        ]


def test_la_clave_de_los_intentos_es_de_la_instalacion(ruta_base: Path, reloj: RelojFalso) -> None:
    conexion = abrir_base(ruta_base)
    primero = AlmacenUsuarios(conexion, threading.Lock(), reloj)
    with pytest.raises(CredencialesIncorrectas):
        primero.comprobar("nadie", MAL)
    # Un segundo almacén sobre la misma base (otro arranque) reconoce el mismo nombre
    segundo = AlmacenUsuarios(conexion, threading.Lock(), reloj)
    for _ in range(4):
        with pytest.raises((CredencialesIncorrectas, CuentaBloqueada)):
            segundo.comprobar("nadie", MAL)
    with pytest.raises(CuentaBloqueada):
        segundo.comprobar("nadie", MAL)
    conexion.close()


@pytest.mark.parametrize(
    "ilegible",
    [
        "basura$1",
        "scrypt$16$8$1$no-es-base64!$xx",
        "scrypt$16$8$1$AAAA$no-es-base64!",
        f"scrypt${2**30}$8$1$AAAA$AAAA",
        "otro$16$8$1$AAAA$AAAA",
        # n dentro del tope pero que scrypt no acepta (no es potencia de 2, o es 1)
        "scrypt$3$8$1$AAAA$AAAA",
        "scrypt$1$8$1$AAAA$AAAA",
        "scrypt$24$8$1$AAAA$AAAA",
    ],
)
def test_un_hash_ilegible_tambien_gasta_scrypt(
    almacen: AlmacenUsuarios, monkeypatch: pytest.MonkeyPatch, ilegible: str
) -> None:
    """Un hash roto no puede responder antes que uno válido: el tiempo lo delataría."""
    import servicios.usuarios as modulo

    alta(almacen)
    almacen._conexion.execute("UPDATE usuarios SET hash_contrasena = ?", (ilegible,))
    llamadas: list[int] = []
    real = modulo.hashlib.scrypt

    def espia(*args: object, **kwargs: object) -> bytes:
        llamadas.append(1)
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(modulo.hashlib, "scrypt", espia)
    with pytest.raises(CredencialesIncorrectas):
        almacen.comprobar("ana", CLAVE)
    assert len(llamadas) == 1


def test_el_tope_de_los_parametros_guardados_es_un_ajuste(
    almacen: AlmacenUsuarios, monkeypatch: pytest.MonkeyPatch
) -> None:
    alta(almacen)  # guardado con n = 16
    monkeypatch.setattr(ajustes, "scrypt_n_maximo", 8)
    with pytest.raises(CredencialesIncorrectas):
        almacen.comprobar("ana", CLAVE)
    monkeypatch.setattr(ajustes, "scrypt_n_maximo", 16)
    almacen.comprobar("ana", CLAVE)


# --- Versión del esquema -----------------------------------------------------


def _version(ruta: Path) -> int:
    with sqlite3.connect(ruta) as lectora:
        return int(lectora.execute("PRAGMA user_version").fetchone()[0])


def test_una_base_nueva_nace_con_la_version_del_esquema(ruta_base: Path) -> None:
    abrir_base(ruta_base).close()
    assert _version(ruta_base) == VERSION_ESQUEMA == 3


def test_una_base_sin_version_con_las_tablas_actuales_se_marca(
    ruta_base: Path, reloj: RelojFalso
) -> None:
    conexion = abrir_base(ruta_base)
    AlmacenUsuarios(conexion, threading.Lock(), reloj).crear(
        "ana", "Ana", "usuario", CLAVE, debe_cambiar=False
    )
    conexion.execute("PRAGMA user_version = 0")  # como una base de antes de versionar
    conexion.close()
    conexion = abrir_base(ruta_base)
    try:
        assert AlmacenUsuarios(conexion, threading.Lock(), reloj).obtener("ana") is not None
    finally:
        conexion.close()
    assert _version(ruta_base) == VERSION_ESQUEMA


def test_una_base_de_una_version_mas_nueva_no_se_abre(ruta_base: Path) -> None:
    abrir_base(ruta_base).close()
    with sqlite3.connect(ruta_base) as escritora:
        escritora.execute(f"PRAGMA user_version = {VERSION_ESQUEMA + 1}")
    with pytest.raises(BaseDeOtraVersion) as error:
        abrir_base(ruta_base)
    assert "versión más nueva de la aplicación" in error.value.mensaje
    assert str(ruta_base.parent) not in error.value.mensaje
    assert _version(ruta_base) == VERSION_ESQUEMA + 1  # no se tocó


def _columnas_entradas(ruta: Path) -> set[str]:
    with sqlite3.connect(ruta) as lectora:
        return {str(fila[1]) for fila in lectora.execute("PRAGMA table_info(entradas)")}


def test_base_nueva_nace_con_caduca(ruta_base: Path) -> None:
    abrir_base(ruta_base).close()
    assert "caduca" in _columnas_entradas(ruta_base)


def test_columna_caduca_sin_cambiar_version(ruta_base: Path, reloj: RelojFalso) -> None:
    """Una base 3 de antes de «Confiar en este navegador» recibe la columna al abrirse,
    sin subir la versión: así la versión anterior la sigue abriendo."""
    conexion = abrir_base(ruta_base)
    AlmacenUsuarios(conexion, threading.Lock(), reloj).crear(
        "ana", "Ana", "usuario", CLAVE, debe_cambiar=False
    )
    conexion.close()
    with sqlite3.connect(ruta_base) as escritora:
        escritora.executescript(
            "DROP TABLE entradas;"
            "CREATE TABLE entradas (huella TEXT PRIMARY KEY, usuario TEXT NOT NULL "
            "REFERENCES usuarios (usuario), creada TEXT NOT NULL, ultimo_uso TEXT NOT NULL);"
            "INSERT INTO entradas VALUES ('h', 'ana', '2026-01-01', '2026-01-01');"
        )
    assert "caduca" not in _columnas_entradas(ruta_base)
    abrir_base(ruta_base).close()
    assert "caduca" in _columnas_entradas(ruta_base)
    assert _version(ruta_base) == VERSION_ESQUEMA == 3
    with sqlite3.connect(ruta_base) as lectora:
        assert lectora.execute("SELECT huella, caduca FROM entradas").fetchall() == [("h", None)]


def test_base_al_dia_con_caduca_no_escribe(
    ruta_base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    abrir_base(ruta_base).close()
    monkeypatch.setattr(ajustes, "tiempo_espera_base_ms", 50)
    otra = sqlite3.connect(ruta_base, isolation_level=None)
    otra.execute("BEGIN IMMEDIATE")
    try:
        abrir_base(ruta_base).close()
    finally:
        otra.execute("ROLLBACK")
        otra.close()


def test_dias_navegador_confianza_acotado() -> None:
    from pydantic import ValidationError

    from config import Ajustes

    assert Ajustes().dias_navegador_confianza == 7
    for fuera in (0, 31):
        with pytest.raises(ValidationError):
            Ajustes(dias_navegador_confianza=fuera)


# --- Arrancar con la base retenida por otro proceso ---------------------------


def test_la_clave_de_los_intentos_nace_con_la_base(ruta_base: Path) -> None:
    abrir_base(ruta_base).close()
    with sqlite3.connect(ruta_base) as lectora:
        fila = lectora.execute("SELECT valor FROM meta WHERE clave = 'clave_intentos'").fetchone()
    assert fila is not None and len(fila[0]) == 32


def test_arrancar_con_la_clave_ya_creada_no_necesita_escribir(
    ruta_base: Path, reloj: RelojFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El comando de consola puede retener la escritura justo cuando arranca el servidor."""
    primera = abrir_base(ruta_base)
    AlmacenUsuarios(primera, threading.Lock(), reloj).crear(
        "ana", "Ana", "administrador", CLAVE, debe_cambiar=False
    )
    primera.close()
    monkeypatch.setattr(ajustes, "tiempo_espera_base_ms", 50)
    otra = sqlite3.connect(ruta_base, isolation_level=None)
    otra.execute("BEGIN IMMEDIATE")  # otro proceso reteniendo la escritura
    try:
        conexion = abrir_base(ruta_base)
        try:
            almacen = AlmacenUsuarios(conexion, threading.Lock(), reloj)
            assert almacen.hay_administrador()
        finally:
            conexion.close()
    finally:
        otra.execute("ROLLBACK")
        otra.close()


# --- Bloqueo por cuenta y equipo (esquema 3) ----------------------------------

EQUIPO_A = "192.168.1.31"
EQUIPO_B = "192.168.1.32"


def bloquear_desde(almacen: AlmacenUsuarios, usuario: str, equipo: str) -> None:
    """Los fallos hasta el bloqueo de ``usuario`` desde ``equipo``."""
    for _ in range(ajustes.intentos_antes_de_bloquear - 1):
        with pytest.raises(CredencialesIncorrectas):
            almacen.comprobar(usuario, MAL, equipo)
    with pytest.raises(CuentaBloqueada):
        almacen.comprobar(usuario, MAL, equipo)


def test_el_bloqueo_de_un_nombre_solo_frena_al_equipo_que_fallo(
    almacen: AlmacenUsuarios,
) -> None:
    """Quien sabe el nombre de Ana ya no la deja fuera: ella entra desde su equipo."""
    alta(almacen)
    bloquear_desde(almacen, "ana", EQUIPO_A)
    with pytest.raises(CuentaBloqueada):
        almacen.comprobar("ana", CLAVE, EQUIPO_A)  # tampoco con la buena, desde A
    assert almacen.comprobar("ana", CLAVE, EQUIPO_B).usuario == "ana"
    # Su acierto desde B no le devuelve a A sus intentos: A sigue bloqueado para «ana».
    with pytest.raises(CuentaBloqueada):
        almacen.comprobar("ana", CLAVE, EQUIPO_A)
    # Y la consola (otro equipo) tampoco queda bloqueada.
    assert almacen.comprobar("ana", CLAVE).usuario == "ana"


def test_bloqueada_en_algun_equipo_se_ve_bloqueada(
    almacen: AlmacenUsuarios, reloj: RelojFalso
) -> None:
    alta(almacen, "jefe", "administrador")
    alta(almacen)
    bloquear_desde(almacen, "ana", EQUIPO_A)
    reloj.avanzar(minutes=5)
    bloquear_desde(almacen, "ana", EQUIPO_B)
    # El bloqueo que más dura (el de B), en la ficha y en la lista.
    hasta = reloj() + timedelta(minutes=ajustes.minutos_bloqueo)
    assert almacen.obtener("ana").bloqueado_hasta == hasta  # type: ignore[union-attr]
    por_usuario = {u.usuario: u.bloqueado_hasta for u in almacen.listar()}
    assert por_usuario == {"ana": hasta, "jefe": None}


def test_desbloquear_limpia_todos_los_equipos(almacen: AlmacenUsuarios) -> None:
    alta(almacen)
    bloquear_desde(almacen, "ana", EQUIPO_A)
    bloquear_desde(almacen, "ana", EQUIPO_B)
    assert almacen.desbloquear("ana").bloqueado_hasta is None
    assert almacen.comprobar("ana", CLAVE, EQUIPO_A).usuario == "ana"
    assert almacen.comprobar("ana", CLAVE, EQUIPO_B).usuario == "ana"


def test_dar_de_alta_olvida_el_nombre_en_todos_los_equipos(almacen: AlmacenUsuarios) -> None:
    bloquear_desde(almacen, "futuro", EQUIPO_A)
    bloquear_desde(almacen, "futuro", EQUIPO_B)
    almacen.crear("futuro", "Futuro", "usuario", CLAVE, debe_cambiar=False)
    assert almacen.comprobar("futuro", CLAVE, EQUIPO_A).usuario == "futuro"
    assert almacen.comprobar("futuro", CLAVE, EQUIPO_B).usuario == "futuro"


def contar_scrypt(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    import servicios.usuarios as modulo

    llamadas: list[int] = []
    real = modulo.hashlib.scrypt

    def espia(*args: object, **kwargs: object) -> bytes:
        llamadas.append(1)
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(modulo.hashlib, "scrypt", espia)
    return llamadas


def test_el_tope_por_equipo_bloquea_el_equipo_para_cualquier_nombre(
    almacen: AlmacenUsuarios, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un nombre distinto en cada intento: ninguno llega a bloquearse, pero el equipo sí."""
    alta(almacen)
    tope = ajustes.intentos_por_equipo
    for i in range(tope - 1):
        with pytest.raises(CredencialesIncorrectas):
            almacen.comprobar(f"inventado{i}", MAL, EQUIPO_A)
    with pytest.raises(DemasiadosIntentos) as error:
        almacen.comprobar("otro-inventado", MAL, EQUIPO_A)
    assert error.value.bloquea_ahora
    assert error.value.minutos == ajustes.minutos_bloqueo
    assert error.value.minutos_cuenta == 0
    assert f"Espere {ajustes.minutos_bloqueo} minutos" in error.value.mensaje
    # Mientras dura: ni con un nombre que existe y su contraseña buena, y sin gastar scrypt.
    llamadas = contar_scrypt(monkeypatch)
    for usuario, contrasena in [("ana", CLAVE), ("nadie", MAL), ("ana", MAL)]:
        with pytest.raises(DemasiadosIntentos) as error:
            almacen.comprobar(usuario, contrasena, EQUIPO_A)
        assert not error.value.bloquea_ahora
    assert llamadas == []
    # Otro equipo no se ve afectado.
    assert almacen.comprobar("ana", CLAVE, EQUIPO_B).usuario == "ana"
    assert llamadas == [1]
    # Cambiar la contraseña (ya dentro) no mira el tope del equipo: sólo el par.
    almacen.cambiar_contrasena("ana", CLAVE, "nueva-clave-123", equipo=EQUIPO_A)


def test_el_bloqueo_del_equipo_dice_lo_mismo_exista_o_no(
    almacen: AlmacenUsuarios, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "intentos_por_equipo", 3)
    alta(almacen)
    for i in range(3):
        with pytest.raises((CredencialesIncorrectas, DemasiadosIntentos)):
            almacen.comprobar(f"nadie{i}", MAL, EQUIPO_A)
    mensajes = set()
    for usuario in ["ana", "fantasma"]:
        with pytest.raises(DemasiadosIntentos) as error:
            almacen.comprobar(usuario, MAL, EQUIPO_A)
        mensajes.add(error.value.mensaje)
        assert "ana" not in error.value.mensaje and "fantasma" not in error.value.mensaje
    assert len(mensajes) == 1


def test_el_bloqueo_del_equipo_caduca(
    almacen: AlmacenUsuarios, reloj: RelojFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "intentos_por_equipo", 2)
    alta(almacen)
    with pytest.raises(CredencialesIncorrectas):
        almacen.comprobar("nadie1", MAL, EQUIPO_A)
    with pytest.raises(DemasiadosIntentos):
        almacen.comprobar("nadie2", MAL, EQUIPO_A)
    reloj.avanzar(minutes=ajustes.minutos_bloqueo + 1)
    assert almacen.comprobar("ana", CLAVE, EQUIPO_A).usuario == "ana"


def test_un_acierto_solo_le_devuelve_al_equipo_su_intento(
    almacen: AlmacenUsuarios, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Entrar con una cuenta propia no borra los fallos del equipo con otros nombres: si
    lo hiciera, se podría probar sin fin intercalando una entrada buena."""
    monkeypatch.setattr(ajustes, "intentos_por_equipo", 4)
    alta(almacen)
    for i in range(3):
        with pytest.raises(CredencialesIncorrectas):
            almacen.comprobar(f"nadie{i}", MAL, EQUIPO_A)
    almacen.comprobar("ana", CLAVE, EQUIPO_A)
    with pytest.raises(DemasiadosIntentos):
        almacen.comprobar("nadie9", MAL, EQUIPO_A)


def test_el_mismo_fallo_puede_bloquear_el_nombre_y_el_equipo(
    almacen: AlmacenUsuarios, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "intentos_por_equipo", ajustes.intentos_antes_de_bloquear)
    alta(almacen)
    for _ in range(ajustes.intentos_antes_de_bloquear - 1):
        with pytest.raises(CredencialesIncorrectas):
            almacen.comprobar("ana", MAL, EQUIPO_A)
    with pytest.raises(DemasiadosIntentos) as error:
        almacen.comprobar("ana", MAL, EQUIPO_A)
    assert error.value.bloquea_ahora
    assert error.value.minutos_cuenta == ajustes.minutos_bloqueo
    assert error.value.usuario_existente == "ana"
    assert almacen.comprobar("ana", CLAVE, EQUIPO_B).usuario == "ana"


def test_el_equipo_se_guarda_como_hmac(almacen: AlmacenUsuarios, ruta_base: Path) -> None:
    ip = "203.0.113.77"
    alta(almacen)
    with pytest.raises(CredencialesIncorrectas):
        almacen.comprobar("ana", MAL, ip)
    with pytest.raises(CredencialesIncorrectas):
        almacen.comprobar("nadie", MAL, ip)
    for archivo in ruta_base.parent.iterdir():
        assert ip.encode() not in archivo.read_bytes()
    with sqlite3.connect(ruta_base) as lectora:
        equipos = {f[0] for f in lectora.execute("SELECT equipo FROM intentos")}
    # Un solo equipo, como HMAC (64 caracteres hexadecimales), distinto del de la consola.
    assert len(equipos) == 1
    (equipo,) = equipos
    assert len(equipo) == 64 and int(equipo, 16) >= 0
    assert equipo == almacen._clave_equipo(ip)
    assert equipo != almacen._clave_equipo(EQUIPO_CONSOLA)
    assert equipo != almacen._clave_intentos(ip)


def test_migra_una_base_2_a_la_3(ruta_base: Path, reloj: RelojFalso) -> None:
    """La tabla de intentos de la 2 (por nombre) se vacía: sus filas, de los últimos
    minutos, no son de ningún equipo. Lo demás no se toca."""
    conexion = abrir_base(ruta_base)
    AlmacenUsuarios(conexion, threading.Lock(), reloj).crear(
        "ana", "Ana", "administrador", CLAVE, debe_cambiar=False
    )
    conexion.close()
    # La base tal como la dejaba la versión 2, con un bloqueo vigente.
    vieja = sqlite3.connect(ruta_base, isolation_level=None)
    try:
        vieja.executescript(
            """
            DROP TABLE intentos;
            CREATE TABLE intentos (
                usuario         TEXT PRIMARY KEY,
                fallos          INTEGER NOT NULL,
                bloqueado_hasta TEXT,
                ultimo          TEXT NOT NULL
            );
            CREATE INDEX indice_intentos_ultimo ON intentos (ultimo);
            INSERT INTO intentos VALUES ('abc', 5, '2999-01-01T00:00:00+00:00', '2026-11-03');
            PRAGMA user_version = 2;
            """
        )
    finally:
        vieja.close()
    conexion = abrir_base(ruta_base)
    try:
        assert conexion.execute("PRAGMA user_version").fetchone()[0] == VERSION_ESQUEMA == 3
        columnas = [f[1] for f in conexion.execute("PRAGMA table_info(intentos)")]
        assert columnas == ["usuario", "equipo", "fallos", "bloqueado_hasta", "ultimo"]
        assert conexion.execute("SELECT COUNT(*) FROM intentos").fetchone()[0] == 0
        indices = {f[1] for f in conexion.execute("PRAGMA index_list(intentos)")}
        assert "indice_intentos_ultimo" in indices
        almacen = AlmacenUsuarios(conexion, threading.Lock(), reloj)
        assert almacen.hay_administrador()
        assert almacen.comprobar("ana", CLAVE, EQUIPO_A).usuario == "ana"
    finally:
        conexion.close()


def test_una_base_3_al_dia_no_se_vuelve_a_migrar(ruta_base: Path, reloj: RelojFalso) -> None:
    """Abrir una 3 no toca sus intentos: el paso de la 2 sólo borra la tabla sin equipo."""
    conexion = abrir_base(ruta_base)
    almacen = AlmacenUsuarios(conexion, threading.Lock(), reloj)
    alta(almacen)
    bloquear_desde(almacen, "ana", EQUIPO_A)
    conexion.close()
    conexion = abrir_base(ruta_base)
    try:
        almacen = AlmacenUsuarios(conexion, threading.Lock(), reloj)
        with pytest.raises(CuentaBloqueada):
            almacen.comprobar("ana", CLAVE, EQUIPO_A)
    finally:
        conexion.close()


# --- Segunda ronda: ventana, IPv6, cambio de contraseña, intercalado ---------


def test_los_aciertos_no_alargan_la_ventana_del_equipo(
    almacen: AlmacenUsuarios, reloj: RelojFalso
) -> None:
    """Con una IP compartida, alguien que entra cada 10 minutos no puede mantener viva la
    cuenta de fallos del equipo: la ventana cuenta desde los fallos, no desde cualquier
    intento. Si no, los fallos de todo el día se sumarían hasta bloquear la oficina."""
    alta(almacen)
    tope = ajustes.intentos_por_equipo
    for i in range(tope - 1):
        with pytest.raises(CredencialesIncorrectas):
            almacen.comprobar(f"nadie{i}", MAL, EQUIPO_A)
    for _ in range(6):  # una hora de aciertos, uno cada 10 minutos
        reloj.avanzar(minutes=10)
        assert almacen.comprobar("ana", CLAVE, EQUIPO_A).usuario == "ana"
    # Los 19 de hace una hora ya no cuentan: hacen falta otros 20 dentro de la ventana.
    for i in range(tope - 1):
        with pytest.raises(CredencialesIncorrectas):
            almacen.comprobar(f"otro{i}", MAL, EQUIPO_A)
    with pytest.raises(DemasiadosIntentos):
        almacen.comprobar("el-vigesimo", MAL, EQUIPO_A)


def test_la_ventana_sigue_contando_desde_el_ultimo_fallo(
    almacen: AlmacenUsuarios, reloj: RelojFalso
) -> None:
    """Fallos espaciados menos que la ventana siguen sumando, aunque haya aciertos entre
    medias: lo que caduca es la falta de fallos, no la falta de intentos."""
    alta(almacen)
    tope = ajustes.intentos_por_equipo
    for i in range(tope - 1):
        reloj.avanzar(minutes=ajustes.minutos_bloqueo - 1)
        with pytest.raises(CredencialesIncorrectas):
            almacen.comprobar(f"nadie{i}", MAL, EQUIPO_A)
        assert almacen.comprobar("ana", CLAVE, EQUIPO_A).usuario == "ana"
    with pytest.raises(DemasiadosIntentos):
        almacen.comprobar("el-vigesimo", MAL, EQUIPO_A)


@pytest.mark.parametrize(
    ("una", "otra", "mismo"),
    [
        ("2001:db8:1:2::10", "2001:db8:1:2:aaaa:bbbb:cccc:dddd", True),
        ("2001:db8:1:2::10", "2001:db8:1:3::10", False),
        ("[2001:db8:1:2::10]", "2001:DB8:1:2::99", True),
        ("::ffff:192.168.1.31", "192.168.1.31", True),
        ("192.168.1.31", "192.168.1.32", False),
        (EQUIPO_CONSOLA, EQUIPO_CONSOLA, True),
        ("", "", True),
    ],
)
def test_el_equipo_de_una_ipv6_es_su_red_64(
    almacen: AlmacenUsuarios, una: str, otra: str, mismo: bool
) -> None:
    """En IPv6 cada equipo tiene un /64 entero: con la dirección literal, rotarla dentro de
    él esquivaría los dos topes. Una IPv4 escrita como IPv6 («mapeada») es esa IPv4."""
    assert (almacen._clave_equipo(una) == almacen._clave_equipo(otra)) is mismo


def test_rotar_la_ipv6_dentro_de_su_64_no_esquiva_los_topes(almacen: AlmacenUsuarios) -> None:
    alta(almacen)
    for i in range(ajustes.intentos_antes_de_bloquear - 1):
        with pytest.raises(CredencialesIncorrectas):
            almacen.comprobar("ana", MAL, f"2001:db8:1:2::{i + 1:x}")
    with pytest.raises(CuentaBloqueada):
        almacen.comprobar("ana", MAL, "2001:db8:1:2::ff")
    with pytest.raises(CuentaBloqueada):
        almacen.comprobar("ana", CLAVE, "2001:db8:1:2::1234")
    # Desde otra red /64, Ana entra.
    assert almacen.comprobar("ana", CLAVE, "2001:db8:1:3::1").usuario == "ana"


def test_cambiar_la_contrasena_no_cuenta_para_el_equipo(
    almacen: AlmacenUsuarios, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Quien cambia su contraseña ya entró y sólo prueba la suya: lo acota el par. Sus
    fallos no llenan el tope del equipo, y un equipo bloqueado (una NAT llena) no le
    impide cambiar la temporal."""
    monkeypatch.setattr(ajustes, "intentos_por_equipo", 2)
    alta(almacen)
    alta(almacen, "beto")
    for _ in range(ajustes.intentos_antes_de_bloquear - 1):
        with pytest.raises(CredencialesIncorrectas):
            almacen.cambiar_contrasena("ana", MAL, "nueva-clave-123", equipo=EQUIPO_A)
    with pytest.raises(CuentaBloqueada):
        almacen.cambiar_contrasena("ana", MAL, "nueva-clave-123", equipo=EQUIPO_A)
    # El equipo sigue sin fallos: beto entra desde él.
    assert almacen.comprobar("beto", CLAVE, EQUIPO_A).usuario == "beto"
    # Con el equipo lleno por otros, beto (ya dentro) cambia su contraseña igual.
    for i in range(2):
        with pytest.raises((CredencialesIncorrectas, DemasiadosIntentos)):
            almacen.comprobar(f"nadie{i}", MAL, EQUIPO_A)
    with pytest.raises(DemasiadosIntentos):
        almacen.comprobar("beto", CLAVE, EQUIPO_A)
    almacen.cambiar_contrasena("beto", CLAVE, "nueva-clave-123", equipo=EQUIPO_A)
    assert almacen.comprobar("beto", "nueva-clave-123", EQUIPO_B).usuario == "beto"


def test_un_fallo_evaluado_mientras_otro_bloquea_el_equipo_se_sabe(
    almacen: AlmacenUsuarios, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R1 calcula scrypt y, mientras, R2 bloquea el equipo. R1 recibe el aviso del equipo
    (no lo bloqueó él: no se apunta como bloqueo), pero sí se evaluó: lleva el motivo con
    que apuntar su fallo. Uno rechazado en la reserva no lleva ninguno."""
    import servicios.usuarios as modulo

    monkeypatch.setattr(ajustes, "intentos_por_equipo", 2)
    with pytest.raises(CredencialesIncorrectas):
        almacen.comprobar("nadie0", MAL, EQUIPO_A)
    real = modulo._calcular_scrypt
    intercalado: list[str] = []

    def con_otro_a_la_vez(*argumentos: object) -> bytes:
        if not intercalado:
            intercalado.append("R2")
            with pytest.raises(DemasiadosIntentos) as de_r2:
                almacen.comprobar("nadie2", MAL, EQUIPO_A)
            assert de_r2.value.bloquea_ahora
        return real(*argumentos)  # type: ignore[arg-type]

    monkeypatch.setattr(modulo, "_calcular_scrypt", con_otro_a_la_vez)
    with pytest.raises(DemasiadosIntentos) as de_r1:
        almacen.comprobar("nadie1", MAL, EQUIPO_A)
    assert intercalado == ["R2"]
    assert not de_r1.value.bloquea_ahora
    assert de_r1.value.motivo_fallo == "CREDENCIALES_INCORRECTAS"
    with pytest.raises(DemasiadosIntentos) as despues:
        almacen.comprobar("nadie3", MAL, EQUIPO_A)
    assert despues.value.motivo_fallo == ""


def test_el_coste_de_scrypt_por_defecto() -> None:
    """Auditoría criptográfica de 12-2026: 2**16 (64 MiB), lo más alto que en la Pi 5 baja
    de 0,25 s (0,195 s; 2**17 tardaba 0,390). Por debajo del tope de los hashes guardados."""
    from config import Ajustes

    por_defecto = Ajustes.model_fields
    assert por_defecto["scrypt_n"].default == 2**16
    assert por_defecto["scrypt_n"].default <= por_defecto["scrypt_n_maximo"].default

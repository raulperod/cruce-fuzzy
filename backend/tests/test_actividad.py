"""Pruebas del motor del registro de actividad: esquema 2, cadena, purga y copias."""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
import threading
import time
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest

from config import ajustes
from errores import ArchivoCorrupto, ErrorAplicacion, RecursoNoEncontrado, ServidorOcupado
from herramientas import respaldo
from servicios import acceso
from servicios import actividad as modulo
from servicios.actividad import (
    CLAVES_DETALLE,
    AlmacenActividad,
    Apunte,
    FiltroActividad,
    apuntes_perdidos,
)
from servicios.base_datos import VERSION_ESQUEMA, abrir_base, huella_entrada, iso_utc
from servicios.entradas import AlmacenEntradas
from servicios.usuarios import AlmacenUsuarios

CLAVE = "clave-de-prueba-1"
CEROS = "0" * 64

# El esquema de la versión 1 tal como era antes de añadir la actividad: con él se
# fabrica una base «de la aplicación anterior» para probar la migración.
_ESQUEMA_V1 = """
CREATE TABLE usuarios (
    usuario         TEXT PRIMARY KEY,
    nombre          TEXT NOT NULL,
    papel           TEXT NOT NULL CHECK (papel IN ('administrador', 'usuario')),
    activo          INTEGER NOT NULL DEFAULT 1,
    debe_cambiar    INTEGER NOT NULL DEFAULT 0,
    hash_contrasena TEXT NOT NULL,
    creado          TEXT NOT NULL,
    ultimo_acceso   TEXT
);
CREATE TABLE meta (
    clave TEXT PRIMARY KEY,
    valor BLOB NOT NULL
);
CREATE TABLE intentos (
    usuario         TEXT PRIMARY KEY,
    fallos          INTEGER NOT NULL,
    bloqueado_hasta TEXT,
    ultimo          TEXT NOT NULL
);
CREATE INDEX indice_intentos_ultimo ON intentos (ultimo);
CREATE TABLE entradas (
    huella     TEXT PRIMARY KEY,
    usuario    TEXT NOT NULL REFERENCES usuarios (usuario),
    creada     TEXT NOT NULL,
    ultimo_uso TEXT NOT NULL
);
CREATE INDEX indice_entradas_usuario ON entradas (usuario);
"""


class RelojFalso:
    def __init__(self) -> None:
        self.ahora = datetime(2026, 11, 4, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.ahora

    def avanzar(self, **kwargs: float) -> None:
        self.ahora += timedelta(**kwargs)


@pytest.fixture(autouse=True)
def scrypt_barato(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ajustes, "scrypt_n", 2**4)


@pytest.fixture
def reloj() -> RelojFalso:
    return RelojFalso()


@pytest.fixture
def ruta_base(tmp_path: Path) -> Path:
    return tmp_path / "datos" / "usuarios.sqlite3"


@pytest.fixture
def conexion(ruta_base: Path) -> Iterator[sqlite3.Connection]:
    abierta = abrir_base(ruta_base)
    yield abierta
    abierta.close()


@pytest.fixture
def registro(conexion: sqlite3.Connection, reloj: RelojFalso) -> AlmacenActividad:
    return AlmacenActividad(conexion, threading.Lock(), reloj)


def apunte(tipo: str = "ENTRADA", usuario: str = "ana", **otros: object) -> Apunte:
    return Apunte(usuario=usuario, ip="10.0.0.5", tipo=tipo, **otros)  # type: ignore[arg-type]


def _filas(ruta: Path) -> list[tuple[int, str, str]]:
    with sqlite3.connect(ruta) as lectora:
        return [
            (int(f[0]), str(f[1]), str(f[2]))
            for f in lectora.execute("SELECT id, hash_anterior, hash FROM actividad ORDER BY id")
        ]


def _menciona(texto: str | None, numero: int) -> bool:
    return texto is not None and re.search(rf"\b{numero}\b", texto) is not None


# --- Esquema 2 (y el de hoy, 3) y migración ------------------------------------------------------


def test_base_nueva_nace_en_la_version_de_hoy_con_actividad(ruta_base: Path) -> None:
    abrir_base(ruta_base).close()
    with sqlite3.connect(ruta_base) as lectora:
        assert lectora.execute("PRAGMA user_version").fetchone()[0] == VERSION_ESQUEMA == 3
        columnas = [f[1] for f in lectora.execute("PRAGMA table_info(actividad)")]
        indices = {f[1] for f in lectora.execute("PRAGMA index_list(actividad)")}
    assert columnas == [
        "id",
        "fecha",
        "usuario",
        "ip",
        "tipo",
        "trabajo",
        "sesion",
        "detalle",
        "resultado",
        "hash_anterior",
        "hash",
    ]
    assert {
        "indice_actividad_fecha",
        "indice_actividad_usuario",
        "indice_actividad_tipo",
        "indice_actividad_trabajo",
    } <= indices


def test_una_v2_sin_un_indice_lo_recibe_al_abrir(ruta_base: Path) -> None:
    """Una v2 creada antes de añadir el índice por trabajo lo recibe al abrirse (y sólo
    entonces escribe: con todos sus índices, abrir no escribe nada)."""
    abrir_base(ruta_base).close()
    _editar(ruta_base, "DROP INDEX indice_actividad_trabajo")
    conexion = abrir_base(ruta_base)
    try:
        indices = {f[1] for f in conexion.execute("PRAGMA index_list(actividad)")}
        assert "indice_actividad_trabajo" in indices
        plan = " ".join(
            str(f[3])
            for f in conexion.execute(
                "EXPLAIN QUERY PLAN SELECT id FROM actividad WHERE trabajo = ? "
                "ORDER BY id DESC LIMIT 101",
                ("limpiar",),
            )
        )
        assert "indice_actividad_trabajo" in plan
    finally:
        conexion.close()


def test_migra_una_base_v1_sin_perder_nada(ruta_base: Path, reloj: RelojFalso) -> None:
    ruta_base.parent.mkdir(parents=True)
    vieja = sqlite3.connect(ruta_base, isolation_level=None, check_same_thread=False)
    vieja.execute("PRAGMA journal_mode = WAL")
    vieja.executescript(_ESQUEMA_V1)
    vieja.execute("INSERT INTO meta (clave, valor) VALUES ('clave_intentos', ?)", (b"k" * 32,))
    vieja.execute("PRAGMA user_version = 1")
    cerrojo = threading.Lock()
    AlmacenUsuarios(vieja, cerrojo, reloj).crear("ana", "Ana", "usuario", CLAVE, debe_cambiar=False)
    # La entrada como la escribía la versión de entonces (sin «caduca»).
    codigo = "codigo-de-la-version-1"
    momento = iso_utc(reloj())
    vieja.execute(
        "INSERT INTO entradas (huella, usuario, creada, ultimo_uso) VALUES (?, ?, ?, ?)",
        (huella_entrada(codigo), "ana", momento, momento),
    )
    vieja.close()

    conexion = abrir_base(ruta_base)
    try:
        assert conexion.execute("PRAGMA user_version").fetchone()[0] == VERSION_ESQUEMA
        cerrojo = threading.Lock()
        usuarios = AlmacenUsuarios(conexion, cerrojo, reloj)
        assert usuarios.comprobar("ana", CLAVE).usuario == "ana"
        assert AlmacenEntradas(conexion, cerrojo, reloj).validar(codigo) == "ana"
        registro = AlmacenActividad(conexion, cerrojo, reloj)
        registro.apuntar(apunte())
        assert registro.verificar().integra
        clave = conexion.execute("SELECT valor FROM meta WHERE clave = 'clave_intentos'")
        assert bytes(clave.fetchone()[0]) == b"k" * 32
    finally:
        conexion.close()


def test_una_v2_al_dia_no_escribe_al_abrir(
    ruta_base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    abrir_base(ruta_base).close()
    monkeypatch.setattr(ajustes, "tiempo_espera_base_ms", 50)
    otra = sqlite3.connect(ruta_base, isolation_level=None)
    otra.execute("BEGIN IMMEDIATE")  # otro proceso reteniendo la escritura
    try:
        abrir_base(ruta_base).close()
    finally:
        otra.execute("ROLLBACK")
        otra.close()


# --- La cadena ------------------------------------------------------------------


def test_apuntar_encadena(registro: AlmacenActividad, ruta_base: Path, reloj: RelojFalso) -> None:
    primero = registro.apuntar(apunte())
    reloj.avanzar(seconds=1)
    registro.apuntar(
        apunte(
            "ARCHIVO_SUBIDO",
            trabajo="cruzar",
            sesion="abc",
            detalle={"ranura": "a", "archivo": "padrón.xlsx", "filas": 3, "columnas": 2},
        )
    )
    registro.apuntar(apunte("SALIDA", resultado="fallo"))
    filas = _filas(ruta_base)
    assert [f[0] for f in filas] == [primero, primero + 1, primero + 2]
    assert filas[0][1] == CEROS
    assert filas[1][1] == filas[0][2]
    assert filas[2][1] == filas[1][2]
    integridad = registro.verificar()
    assert integridad.integra and integridad.problema is None
    assert integridad.comprobados == 3
    assert integridad.desde == datetime(2026, 11, 4, 12, 0, tzinfo=UTC)


def test_la_huella_es_la_de_la_forma_canonica(registro: AlmacenActividad, ruta_base: Path) -> None:
    registro.apuntar(apunte("ARCHIVO_SUBIDO", detalle={"archivo": "ñandú.csv", "filas": 1}))
    with sqlite3.connect(ruta_base) as lectora:
        lectora.row_factory = sqlite3.Row
        fila = dict(lectora.execute("SELECT * FROM actividad").fetchone())
    assert fila["fecha"] == "2026-11-04T12:00:00.000+00:00"
    huella = fila.pop("hash")
    canonico = json.dumps(fila, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    esperado = modulo.hashlib.sha256((fila["hash_anterior"] + canonico).encode()).hexdigest()
    assert huella == esperado


def test_detalle_solo_admite_sus_claves(registro: AlmacenActividad, ruta_base: Path) -> None:
    with pytest.raises(ValueError):
        registro.apuntar(apunte("ARCHIVO_SUBIDO", detalle={"valor": "12345"}))
    with pytest.raises(ValueError):
        registro.apuntar(apunte("ARCHIVO_SUBIDO", detalle={"archivo": {"anidado": "x"}}))
    with pytest.raises(ValueError):
        registro.apuntar(apunte("ARCHIVO_SUBIDO", detalle={"archivo": "x" * 5000}))
    with pytest.raises(ValueError):
        registro.apuntar(apunte("NO_EXISTE"))
    # Las cifras son cifras: «columnas» no puede llevar nombres de columna.
    with pytest.raises(ValueError):
        registro.apuntar(apunte("ARCHIVO_SUBIDO", detalle={"columnas": ["NOMBRE", "CURP"]}))
    with pytest.raises(ValueError):
        registro.apuntar(apunte("ARCHIVO_SUBIDO", detalle={"filas": "3"}))
    with pytest.raises(ValueError):
        registro.apuntar(apunte(resultado="raro"))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        registro.apuntar(apunte(trabajo="otro"))
    # «cambios» depende del tipo: en un trabajo es una cuenta, nunca los nombres
    # de las columnas que cambiaron.
    with pytest.raises(ValueError):
        registro.apuntar(
            apunte("TRABAJO_TERMINADO", detalle={"cambios": ["DIAGNOSTICO_VIH", "CURP"]})
        )
    # En la administración son los campos de la cuenta que cambiaron, nunca sus valores.
    with pytest.raises(ValueError):
        registro.apuntar(apunte("USUARIO_CAMBIO", detalle={"cambios": ["Ana Pérez López"]}))
    with pytest.raises(ValueError):
        registro.apuntar(apunte("USUARIO_CAMBIO", detalle={"cambios": 3}))
    # Los códigos son códigos: un mensaje de error lleva nombres de columna.
    with pytest.raises(ValueError):
        registro.apuntar(
            apunte("TRABAJO_TERMINADO", detalle={"motivo": "La columna 'CURP' no existe"})
        )
    with pytest.raises(ValueError):
        registro.apuntar(apunte("CONSOLIDAR_APLICAR", detalle={"fase": "escrito en CURP y NOMBRE"}))
    with pytest.raises(ValueError):
        registro.apuntar(apunte("ARCHIVO_SUBIDO", detalle={"ranura": ""}))
    with pytest.raises(ValueError):
        registro.apuntar(apunte("RESULTADO_DESCARGADO", detalle={"formato": 3}))
    assert _filas(ruta_base) == []  # nada a medias

    # Lo que sí vale.
    registro.apuntar(
        apunte("TRABAJO_TERMINADO", detalle={"cambios": 12, "motivo": "COLUMNA_INEXISTENTE"})
    )
    registro.apuntar(
        apunte("USUARIO_CAMBIO", detalle={"sobre": "beto", "cambios": ["nombre", "papel"]})
    )
    registro.apuntar(apunte("USUARIO_BAJA", detalle={"sobre": "beto", "cambios": ["activo"]}))
    registro.apuntar(
        apunte("RESULTADO_DESCARGADO", detalle={"archivo": "a b.xlsx", "formato": "xlsx"})
    )
    registro.apuntar(apunte("ARCHIVO_SUBIDO", detalle={"ranura": "base", "archivo": "x.csv"}))
    registro.apuntar(apunte("TRABAJO_LANZADO", detalle={"algoritmo": "token_sort_ratio"}))
    assert len(_filas(ruta_base)) == 6


def test_cada_tipo_de_la_spec_tiene_sus_claves() -> None:
    esperados = {
        "ENTRADA",
        "SALIDA",
        "ENTRADA_FALLIDA",
        "CUENTA_BLOQUEADA",
        "EQUIPO_BLOQUEADO",
        "CONTRASENA_CAMBIADA",
        "USUARIO_ALTA",
        "USUARIO_CAMBIO",
        "USUARIO_BAJA",
        "USUARIO_REACTIVADO",
        "CONTRASENA_RESTABLECIDA",
        "USUARIO_DESBLOQUEADO",
        "CONSOLA_ADMINISTRADOR_CREADO",
        "CONSOLA_CONTRASENA_PUESTA",
        "ARCHIVO_SUBIDO",
        "RESULTADO_DESCARGADO",
        "CONSOLIDAR_APLICAR",
        "CONSOLIDAR_DESHACER",
        "TRABAJO_LANZADO",
        "TRABAJO_TERMINADO",
        "SESION_BORRADA",
        "SESION_CADUCADA",
        "PURGA",
        "ACTIVIDAD_EXPORTADA",
    }
    assert set(CLAVES_DETALLE) == esperados
    assert CLAVES_DETALLE["ARCHIVO_SUBIDO"] == {
        "ranura",
        "archivo",
        "filas",
        "columnas",
        "bytes",
        "motivo",
    }
    assert {"base", "devueltos", "celdas", "filas", "excluidos"} <= CLAVES_DETALLE[
        "CONSOLIDAR_APLICAR"
    ]
    assert CLAVES_DETALLE["PURGA"] == {"borrados", "hasta"}
    # El bloqueo de un equipo sólo dice cuánto dura: ni nombres ni lo tecleado.
    assert CLAVES_DETALLE["EQUIPO_BLOQUEADO"] == {"minutos"}


def test_cambiar_borrar_o_intercalar_se_detecta(
    ruta_base: Path, reloj: RelojFalso, tmp_path: Path
) -> None:
    def preparar(nombre: str) -> tuple[sqlite3.Connection, AlmacenActividad]:
        ruta = tmp_path / nombre / "usuarios.sqlite3"
        conexion = abrir_base(ruta)
        registro = AlmacenActividad(conexion, threading.Lock(), reloj)
        for numero in range(4):
            registro.apuntar(apunte("ARCHIVO_SUBIDO", detalle={"filas": numero}))
        assert registro.verificar().integra
        return conexion, registro

    conexion, registro = preparar("cambiada")
    try:
        conexion.execute("UPDATE actividad SET detalle = '{\"filas\":99}' WHERE id = 2")
        integridad = registro.verificar()
        assert not integridad.integra and _menciona(integridad.problema, 2)
    finally:
        conexion.close()

    conexion, registro = preparar("borrada")
    try:
        conexion.execute("DELETE FROM actividad WHERE id = 2")
        integridad = registro.verificar()
        assert not integridad.integra and _menciona(integridad.problema, 3)
    finally:
        conexion.close()

    conexion, registro = preparar("intercalada")
    try:
        ultimo = conexion.execute("SELECT hash FROM actividad WHERE id = 4").fetchone()[0]
        conexion.execute(
            "INSERT INTO actividad (id, fecha, usuario, ip, tipo, trabajo, sesion, detalle, "
            "resultado, hash_anterior, hash) VALUES (10, '2026-11-04T12:00:00.000+00:00', "
            "'beto', '', 'ENTRADA', '', '', '{}', 'bien', ?, ?)",
            (ultimo, "f" * 64),
        )
        integridad = registro.verificar()
        assert not integridad.integra and _menciona(integridad.problema, 10)
    finally:
        conexion.close()

    conexion, registro = preparar("sin_el_primero")
    try:
        conexion.execute("DELETE FROM actividad WHERE id = 1")
        integridad = registro.verificar()
        assert not integridad.integra and _menciona(integridad.problema, 2)
    finally:
        conexion.close()


def test_borrar_los_ultimos_apuntes_se_detecta(reloj: RelojFalso, tmp_path: Path) -> None:
    def preparar(nombre: str) -> tuple[sqlite3.Connection, AlmacenActividad]:
        conexion = abrir_base(tmp_path / nombre / "usuarios.sqlite3")
        registro = AlmacenActividad(conexion, threading.Lock(), reloj)
        for numero in range(4):
            registro.apuntar(apunte("ARCHIVO_SUBIDO", detalle={"filas": numero}))
        return conexion, registro

    conexion, registro = preparar("sin_el_ultimo")
    try:
        conexion.execute("DELETE FROM actividad WHERE id = 4")
        integridad = registro.verificar()
        assert not integridad.integra
        assert _menciona(integridad.problema, 4) and _menciona(integridad.problema, 3)
        assert integridad.comprobados == 3
    finally:
        conexion.close()

    conexion, registro = preparar("vaciada")
    try:
        conexion.execute("DELETE FROM actividad")
        integridad = registro.verificar()
        assert not integridad.integra and _menciona(integridad.problema, 4)
    finally:
        conexion.close()


def test_la_integridad_dice_el_apunte_donde_se_rompe(reloj: RelojFalso, tmp_path: Path) -> None:
    # ``apunte`` es el primero que falta o, si no falta ninguno, el que no cuadra: la
    # interfaz lo muestra sin tener que leerlo del texto del ``problema``.
    def preparar(nombre: str) -> tuple[sqlite3.Connection, AlmacenActividad]:
        conexion = abrir_base(tmp_path / nombre / "usuarios.sqlite3")
        registro = AlmacenActividad(conexion, threading.Lock(), reloj)
        for numero in range(4):
            registro.apuntar(apunte("ARCHIVO_SUBIDO", detalle={"filas": numero}))
        assert registro.verificar().apunte is None
        return conexion, registro

    # Uno metido entre el 2 y el que era el 3 (los siguientes, renumerados): el que no
    # cuadra es el intercalado, que sí está en la tabla.
    intercalada = (
        "UPDATE actividad SET id = id + 10 WHERE id >= 3",
        "INSERT INTO actividad (id, fecha, usuario, ip, tipo, trabajo, sesion, detalle, "
        "resultado, hash_anterior, hash) VALUES (3, '2026-11-04T12:00:00.000+00:00', "
        "'beto', '', 'ENTRADA', '', '', '{}', 'bien', "
        f"(SELECT hash FROM actividad WHERE id = 2), '{'f' * 64}')",
    )
    casos: dict[str, tuple[str | tuple[str, ...], int]] = {
        "cambiada": ("UPDATE actividad SET detalle = '{\"filas\":99}' WHERE id = 2", 2),
        "intercalada": (intercalada, 3),
        "borrada": ("DELETE FROM actividad WHERE id = 2", 2),
        "dos_borradas": ("DELETE FROM actividad WHERE id IN (2, 3)", 2),
        "sin_el_primero": ("DELETE FROM actividad WHERE id = 1", 1),
        "sin_el_ultimo": ("DELETE FROM actividad WHERE id = 4", 4),
        "sin_los_dos_ultimos": ("DELETE FROM actividad WHERE id >= 3", 3),
        "vaciada": ("DELETE FROM actividad", 1),
    }
    for nombre, (sql, esperado) in casos.items():
        conexion, registro = preparar(nombre)
        try:
            for sentencia in (sql,) if isinstance(sql, str) else sql:
                conexion.execute(sentencia)
            integridad = registro.verificar()
            assert not integridad.integra, nombre
            assert integridad.apunte == esperado, (nombre, integridad.problema)
        finally:
            conexion.close()


def test_la_integridad_dice_el_apunte_tras_una_purga(
    registro: AlmacenActividad, reloj: RelojFalso, conexion: sqlite3.Connection
) -> None:
    reloj.ahora = datetime(2020, 1, 1, tzinfo=UTC)
    registro.apuntar(apunte())
    reloj.ahora = datetime(2026, 11, 1, tzinfo=UTC)
    primero = registro.apuntar(apunte())
    registro.apuntar(apunte())
    reloj.ahora = datetime(2026, 11, 4, tzinfo=UTC)
    registro.purgar()
    # Falta el primero que debía quedar tras la purga: es ése.
    conexion.execute("DELETE FROM actividad WHERE id = ?", (primero,))
    assert registro.verificar().apunte == primero
    # Vacío tras la purga: también.
    conexion.execute("DELETE FROM actividad")
    assert registro.verificar().apunte == primero


def test_comparar_con_copia_dice_el_apunte(
    registro: AlmacenActividad, conexion: sqlite3.Connection, ruta_base: Path, tmp_path: Path
) -> None:
    for numero in range(5):
        registro.apuntar(apunte("ARCHIVO_SUBIDO", detalle={"filas": numero}))
    copia = respaldo.copiar_base(ruta_base, tmp_path / "respaldos", datetime(2026, 11, 4, 3, 0))
    assert registro.comparar_con_copia(copia).apunte is None
    conexion.execute("UPDATE actividad SET detalle = '{\"filas\":77}' WHERE id = 4")
    _recalcular_cadena(conexion)
    assert registro.comparar_con_copia(copia).apunte == 4
    conexion.execute("DELETE FROM actividad WHERE id = 3")
    _recalcular_cadena(conexion)
    assert registro.comparar_con_copia(copia).apunte == 3


def test_restaurar_una_copia_no_parece_un_borrado(
    registro: AlmacenActividad, ruta_base: Path, reloj: RelojFalso, tmp_path: Path
) -> None:
    for _ in range(3):
        registro.apuntar(apunte())
    copia = respaldo.copiar_base(ruta_base, tmp_path / "respaldos", datetime(2026, 11, 4, 3, 0))
    for _ in range(2):
        registro.apuntar(apunte())
    # Volver atrás es poner la copia en lugar de la base: su contador viaja con ella.
    restaurada = abrir_base(copia)
    try:
        integridad = AlmacenActividad(restaurada, threading.Lock(), reloj).verificar()
        assert integridad.integra, integridad.problema
        assert integridad.comprobados == 3
    finally:
        restaurada.close()


def test_base_vacia_es_integra(registro: AlmacenActividad) -> None:
    integridad = registro.verificar()
    assert integridad.integra and integridad.comprobados == 0 and integridad.desde is None


def test_apuntes_simultaneos_no_bifurcan_la_cadena(
    conexion: sqlite3.Connection, ruta_base: Path
) -> None:
    registro = AlmacenActividad(conexion, threading.Lock())
    errores: list[BaseException] = []

    def apuntar_varios(hilo: int) -> None:
        try:
            for numero in range(50):
                registro.apuntar(
                    apunte("ARCHIVO_SUBIDO", usuario=f"u{hilo}", detalle={"filas": numero})
                )
        except BaseException as error:  # pragma: no cover - sólo si falla
            errores.append(error)

    hilos = [threading.Thread(target=apuntar_varios, args=(h,)) for h in range(8)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()
    assert errores == []
    filas = _filas(ruta_base)
    assert len(filas) == 400
    anteriores = [f[1] for f in filas]
    assert len(set(anteriores)) == 400
    assert registro.verificar().integra


# --- Purga ----------------------------------------------------------------------


def test_purga_deja_la_cadena_integra_y_apunta(
    registro: AlmacenActividad, reloj: RelojFalso, ruta_base: Path, conexion: sqlite3.Connection
) -> None:
    reloj.ahora = datetime(2024, 9, 1, 10, 0, tzinfo=UTC)  # hace más de 800 días
    for _ in range(3):
        registro.apuntar(apunte())
    reloj.ahora = datetime(2026, 10, 25, 9, 30, tzinfo=UTC)  # hace 10 días
    primero_que_queda = registro.apuntar(apunte("SALIDA"))
    registro.apuntar(apunte())
    reloj.ahora = datetime(2026, 11, 4, 12, 0, tzinfo=UTC)

    assert registro.purgar() == 3
    filas = _filas(ruta_base)
    assert [f[0] for f in filas] == [
        primero_que_queda,
        primero_que_queda + 1,
        primero_que_queda + 2,
    ]
    meta = dict(
        conexion.execute(
            "SELECT clave, valor FROM meta WHERE clave LIKE 'actividad_desde_%'"
        ).fetchall()
    )
    assert int(meta["actividad_desde_id"]) == primero_que_queda
    assert str(meta["actividad_desde_hash"]) == filas[0][1]
    (purga,) = registro.consultar(FiltroActividad(tipo="PURGA"), limite=10)
    assert purga.usuario == "sistema"
    assert purga.detalle["borrados"] == 3
    limite = datetime(2026, 11, 4, 12, 0, tzinfo=UTC) - timedelta(days=730)
    assert datetime.fromisoformat(str(purga.detalle["hasta"])) == limite
    integridad = registro.verificar()
    assert integridad.integra, integridad.problema
    assert integridad.desde == datetime(2026, 10, 25, 9, 30, tzinfo=UTC)
    assert integridad.comprobados == 3

    # Sin nada que borrar no se apunta otra purga, y lo que se apunta después encadena.
    assert registro.purgar() == 0
    registro.apuntar(apunte())
    assert registro.verificar().integra
    assert len(registro.consultar(FiltroActividad(tipo="PURGA"), limite=10)) == 1


def test_purga_de_todo_deja_solo_su_apunte(registro: AlmacenActividad, reloj: RelojFalso) -> None:
    reloj.ahora = datetime(2020, 1, 1, tzinfo=UTC)
    registro.apuntar(apunte())
    reloj.ahora = datetime(2026, 11, 4, tzinfo=UTC)
    assert registro.purgar() == 1
    integridad = registro.verificar()
    assert integridad.integra and integridad.comprobados == 1


def test_borrar_tras_una_purga_se_detecta(
    registro: AlmacenActividad, reloj: RelojFalso, conexion: sqlite3.Connection
) -> None:
    reloj.ahora = datetime(2020, 1, 1, tzinfo=UTC)
    registro.apuntar(apunte())
    reloj.ahora = datetime(2026, 11, 1, tzinfo=UTC)
    primero = registro.apuntar(apunte())
    registro.apuntar(apunte())
    reloj.ahora = datetime(2026, 11, 4, tzinfo=UTC)
    registro.purgar()
    conexion.execute("DELETE FROM actividad WHERE id = ?", (primero,))
    integridad = registro.verificar()
    assert not integridad.integra and _menciona(integridad.problema, primero + 1)


def test_purga_mientras_se_apunta(
    conexion: sqlite3.Connection, ruta_base: Path, reloj: RelojFalso
) -> None:
    reloj.ahora = datetime(2020, 1, 1, tzinfo=UTC)
    registro = AlmacenActividad(conexion, threading.Lock(), reloj)
    for _ in range(200):
        registro.apuntar(apunte())
    reloj.ahora = datetime(2026, 11, 4, tzinfo=UTC)
    parar = threading.Event()
    errores: list[BaseException] = []
    integridades: list[bool] = []

    def apuntar_en_bucle() -> None:
        try:
            while not parar.is_set():
                registro.apuntar(apunte())
        except BaseException as error:  # pragma: no cover - sólo si falla
            errores.append(error)

    def verificar_en_bucle() -> None:
        try:
            while not parar.is_set():
                integridades.append(registro.verificar().integra)
        except BaseException as error:  # pragma: no cover - sólo si falla
            errores.append(error)

    hilos = [threading.Thread(target=apuntar_en_bucle), threading.Thread(target=verificar_en_bucle)]
    for hilo in hilos:
        hilo.start()
    try:
        assert registro.purgar() >= 200
        reloj.ahora = datetime(2030, 1, 1, tzinfo=UTC)
        registro.purgar()
    finally:
        parar.set()
        for hilo in hilos:
            hilo.join()
    assert errores == []
    assert all(integridades)
    assert registro.verificar().integra


# --- Consulta -------------------------------------------------------------------


def test_consultar_filtra_y_pagina(registro: AlmacenActividad, reloj: RelojFalso) -> None:
    ids: list[int] = []
    for numero in range(6):
        ids.append(
            registro.apuntar(
                apunte(
                    "TRABAJO_LANZADO" if numero % 2 else "ENTRADA",
                    usuario="ana" if numero < 3 else "beto",
                    trabajo="cruzar" if numero % 2 else "",
                    sesion=f"s{numero}",
                    detalle={"archivos": ["a.csv", "b.csv"]} if numero % 2 else {},
                )
            )
        )
        reloj.avanzar(days=1)

    todas = registro.consultar(FiltroActividad(), limite=100)
    assert [f.id for f in todas] == list(reversed(ids))
    assert registro.contar(FiltroActividad()) == 6

    de_ana = registro.consultar(FiltroActividad(usuario="ana"), limite=100)
    assert [f.id for f in de_ana] == [ids[2], ids[1], ids[0]]
    lanzados = registro.consultar(FiltroActividad(tipo="TRABAJO_LANZADO"), limite=100)
    assert [f.id for f in lanzados] == [ids[5], ids[3], ids[1]]
    assert lanzados[0].detalle == {"archivos": ["a.csv", "b.csv"]}
    assert lanzados[0].trabajo == "cruzar" and lanzados[0].sesion == "s5"
    assert lanzados[0].ip == "10.0.0.5" and lanzados[0].resultado == "bien"
    assert registro.contar(FiltroActividad(trabajo="cruzar")) == 3

    inicio = datetime(2026, 11, 4, 12, 0, tzinfo=UTC)
    entre = registro.consultar(
        FiltroActividad(desde=inicio + timedelta(days=1), hasta=inicio + timedelta(days=3)),
        limite=100,
    )
    assert [f.id for f in entre] == [ids[2], ids[1]]  # desde incluido, hasta no
    assert entre[0].fecha == inicio + timedelta(days=2)

    pagina = registro.consultar(FiltroActividad(), limite=2)
    assert [f.id for f in pagina] == [ids[5], ids[4]]
    siguiente = registro.consultar(FiltroActividad(), limite=2, antes_de=pagina[-1].id)
    assert [f.id for f in siguiente] == [ids[3], ids[2]]
    combinada = registro.consultar(FiltroActividad(usuario="beto", tipo="ENTRADA"), limite=10)
    assert [f.id for f in combinada] == [ids[4]]
    with pytest.raises(ValueError):
        registro.consultar(FiltroActividad(), limite=0)


# --- Copias ---------------------------------------------------------------------


def test_copia_prefijo_cuadra_y_reescrita_no(
    registro: AlmacenActividad,
    conexion: sqlite3.Connection,
    ruta_base: Path,
    reloj: RelojFalso,
    tmp_path: Path,
) -> None:
    for numero in range(5):
        registro.apuntar(apunte("ARCHIVO_SUBIDO", detalle={"filas": numero}))
    copia = respaldo.copiar_base(ruta_base, tmp_path / "respaldos", datetime(2026, 11, 4, 3, 0))
    antes_copia = copia.read_bytes()
    for _ in range(3):
        registro.apuntar(apunte())

    cuadra = registro.comparar_con_copia(copia)
    assert cuadra.integra and cuadra.problema is None and cuadra.aviso is None
    assert cuadra.comprobados == 5
    assert copia.read_bytes() == antes_copia  # sólo se lee
    assert not copia.with_name(copia.name + "-wal").exists()

    # Alguien con acceso reescribe el apunte 2 y recalcula toda la cadena: la base
    # sola parece íntegra, pero la copia lo delata.
    conexion.execute("UPDATE actividad SET detalle = '{\"filas\":77}' WHERE id = 2")
    _recalcular_cadena(conexion)
    assert registro.verificar().integra
    reescrita = registro.comparar_con_copia(copia)
    assert not reescrita.integra and _menciona(reescrita.problema, 2)


def test_copia_mas_larga_que_la_base_da_aviso(
    registro: AlmacenActividad, ruta_base: Path, tmp_path: Path
) -> None:
    registro.apuntar(apunte())
    registro.apuntar(apunte())
    copia = respaldo.copiar_base(ruta_base, tmp_path / "respaldos", datetime(2026, 11, 4, 3, 0))
    # Volver a una copia anterior: la base actual se queda en el primer apunte.
    with sqlite3.connect(ruta_base) as escritora:
        escritora.execute("DELETE FROM actividad WHERE id = 2")
    resultado = registro.comparar_con_copia(copia)
    assert resultado.problema is None and resultado.integra
    assert resultado.aviso is not None and "más corta" in resultado.aviso


def test_copia_sin_actividad_se_avisa(registro: AlmacenActividad, tmp_path: Path) -> None:
    vieja = tmp_path / "vieja.sqlite3"
    with sqlite3.connect(vieja) as escritora:
        escritora.executescript(_ESQUEMA_V1)
    resultado = registro.comparar_con_copia(vieja)
    assert resultado.integra and resultado.comprobados == 0 and resultado.aviso is not None


def test_copia_en_wal_se_lee_sin_dejar_archivos_al_lado(
    registro: AlmacenActividad, ruta_base: Path, tmp_path: Path
) -> None:
    registro.apuntar(apunte())
    copia = respaldo.copiar_base(ruta_base, tmp_path / "respaldos", datetime(2026, 11, 4, 3, 0))
    with contextlib.closing(sqlite3.connect(copia)) as escritora:
        assert escritora.execute("PRAGMA journal_mode = WAL").fetchone()[0] == "wal"
    assert not copia.with_name(copia.name + "-wal").exists()
    antes = copia.read_bytes()
    resultado = registro.comparar_con_copia(copia)
    assert resultado.integra and resultado.comprobados == 1
    assert copia.read_bytes() == antes
    assert not copia.with_name(copia.name + "-wal").exists()
    assert not copia.with_name(copia.name + "-shm").exists()


def test_copia_inexistente_o_corrupta_da_un_error_en_espanol(
    registro: AlmacenActividad, tmp_path: Path
) -> None:
    registro.apuntar(apunte())
    with pytest.raises(RecursoNoEncontrado) as falta:
        registro.comparar_con_copia(tmp_path / "no-existe.sqlite3")
    corrupta = tmp_path / "corrupta.sqlite3"
    corrupta.write_bytes(b"esto no es una base de datos " * 200)
    with pytest.raises(ArchivoCorrupto) as rota:
        registro.comparar_con_copia(corrupta)
    for error in (falta.value, rota.value):
        assert isinstance(error, ErrorAplicacion)
        assert "copia" in error.mensaje
        assert str(tmp_path) not in error.mensaje
        assert str(tmp_path) not in (error.detalle or "")


def test_comparar_con_la_base_viva_retenida_dice_que_esta_ocupada(
    registro: AlmacenActividad,
    conexion: sqlite3.Connection,
    ruta_base: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Si la que no se puede leer es la base viva (otro proceso la retiene), no es culpa
    de la copia: ``ServidorOcupado``, no «la copia está dañada»."""
    registro.apuntar(apunte())
    copia = respaldo.copiar_base(ruta_base, tmp_path / "respaldos", datetime(2026, 11, 4, 3, 0))
    monkeypatch.setattr(ajustes, "tiempo_espera_base_ms", 50)
    # En WAL un lector nunca espera; sin WAL, una escritura exclusiva retiene también
    # a los lectores, que es la forma de que la base viva no se pueda leer.
    assert conexion.execute("PRAGMA journal_mode = DELETE").fetchone()[0] == "delete"
    otra = sqlite3.connect(ruta_base, isolation_level=None)
    try:
        otra.execute("BEGIN EXCLUSIVE")
        with pytest.raises(ServidorOcupado):
            registro.comparar_con_copia(copia)
        otra.execute("ROLLBACK")
        assert registro.comparar_con_copia(copia).integra
    finally:
        otra.close()


def _recalcular_cadena(conexion: sqlite3.Connection) -> None:
    anterior = CEROS
    conexion.row_factory = sqlite3.Row
    try:
        filas = [dict(f) for f in conexion.execute("SELECT * FROM actividad ORDER BY id")]
    finally:
        conexion.row_factory = None
    for fila in filas:
        fila.pop("hash")
        fila["hash_anterior"] = anterior
        canonico = json.dumps(fila, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        anterior = modulo.hashlib.sha256((anterior + canonico).encode()).hexdigest()
        conexion.execute(
            "UPDATE actividad SET hash_anterior = ?, hash = ? WHERE id = ?",
            (fila["hash_anterior"], anterior, fila["id"]),
        )


# --- Base ocupada ---------------------------------------------------------------


def test_apuntar_en_fuera_de_una_transaccion_se_rechaza(
    registro: AlmacenActividad, conexion: sqlite3.Connection, ruta_base: Path
) -> None:
    """``apuntar_en`` no toma el cerrojo: fuera de la transacción de quien lo tiene, dos
    apuntes podrían leer el mismo último ``hash`` y bifurcar la cadena."""
    with pytest.raises(RuntimeError):
        registro.apuntar_en(conexion, apunte())
    assert _filas(ruta_base) == []


def test_base_ocupada_al_apuntar(ruta_base: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ajustes, "tiempo_espera_base_ms", 50)
    conexion = abrir_base(ruta_base)
    otra = sqlite3.connect(ruta_base, isolation_level=None)
    try:
        registro = AlmacenActividad(conexion, threading.Lock())
        otra.execute("BEGIN IMMEDIATE")
        with pytest.raises(ServidorOcupado):
            registro.apuntar(apunte())
        perdidos = apuntes_perdidos()
        assert registro.apuntar_con_reintento(apunte("TRABAJO_TERMINADO"), 0.2) is False
        assert apuntes_perdidos() == perdidos + 1
        otra.execute("ROLLBACK")
        assert registro.apuntar_con_reintento(apunte("TRABAJO_TERMINADO"), 0.2) is True
        assert apuntes_perdidos() == perdidos + 1
        assert registro.contar(FiltroActividad()) == 1
    finally:
        otra.close()
        conexion.close()


# --- El almacén del proceso -----------------------------------------------------


def test_actividad_con_el_control_apagado_no_se_usa(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(ajustes, "autenticacion_activada", False)
    monkeypatch.setattr(ajustes, "directorio_datos", tmp_path / "datos")
    acceso.cerrar_almacenes()
    try:
        with pytest.raises(RuntimeError, match="control de acceso"):
            acceso.actividad()
        assert not (tmp_path / "datos").exists()  # ni se crea la base
    finally:
        acceso.cerrar_almacenes()


# --- La exportación sólo apunta filtros válidos -----------------------------------


def test_exportada_solo_admite_filtros_validos(registro: AlmacenActividad) -> None:
    """Los filtros de ``ACTIVIDAD_EXPORTADA`` vienen de la petición: si admitieran texto
    libre, un filtro podría llevar cualquier cosa al registro (un nombre de columna)."""
    valido = {
        "usuario": "ana",
        "tipo": "ARCHIVO_SUBIDO",
        "trabajo": "cruzar",
        "desde": "2026-11-01",
        "hasta": "2026-11-04",
        "filas": 12,
    }
    registro.apuntar(apunte("ACTIVIDAD_EXPORTADA", detalle=valido))
    for clave, malo in [
        ("usuario", "Ana López"),
        ("usuario", "CURP"),
        ("tipo", "DIAGNOSTICO"),
        ("trabajo", "otro"),
        ("trabajo", ""),
        ("desde", "ayer"),
        ("hasta", "2026-11-04T10:00:00"),
        ("desde", 20261101),
        ("filas", "12"),
    ]:
        with pytest.raises(ValueError):
            registro.apuntar(apunte("ACTIVIDAD_EXPORTADA", detalle={**valido, clave: malo}))
    assert registro.contar(FiltroActividad()) == 1


# --- Verificar aprovecha lo ya comprobado -------------------------------------------


def _contar_huellas(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Cuántas huellas calcula cada verificación (lo que de verdad recorre)."""
    cuenta = [0]
    original = modulo._huella

    def contada(campos: Mapping[str, object]) -> str:
        cuenta[0] += 1
        return original(campos)

    monkeypatch.setattr(modulo, "_huella", contada)
    return cuenta


def _editar(ruta: Path, sentencia: str) -> None:
    """Lo que haría un editor de SQLite: otra conexión, que confirma al salir."""
    with contextlib.closing(sqlite3.connect(ruta)) as editor, editor:
        editor.execute(sentencia)


def test_verificar_continua_desde_lo_comprobado(
    registro: AlmacenActividad, monkeypatch: pytest.MonkeyPatch
) -> None:
    for _ in range(50):
        registro.apuntar(apunte())
    cuenta = _contar_huellas(monkeypatch)
    primera = registro.verificar(aprovechar_lo_comprobado=True)
    assert primera.integra and primera.comprobados == 50
    assert cuenta[0] == 50
    registro.apuntar(apunte())
    registro.apuntar(apunte())
    cuenta[0] = 0
    segunda = registro.verificar(aprovechar_lo_comprobado=True)
    assert segunda.integra and segunda.comprobados == 52
    assert segunda.desde == primera.desde
    # El último ya comprobado (se revalida) y los dos nuevos.
    assert cuenta[0] == 3
    # Sin pedirlo, se recorre entera (lo que usa la consola).
    cuenta[0] = 0
    assert registro.verificar().comprobados == 52 and cuenta[0] == 52


def test_lo_comprobado_no_oculta_un_cambio_desde_otra_conexion(
    registro: AlmacenActividad, ruta_base: Path
) -> None:
    """Un editor de SQLite (otra conexión) que cambia, borra o intercala dentro del tramo
    ya comprobado se nota en la siguiente verificación, aunque se aproveche lo comprobado."""
    for numero in range(6):
        registro.apuntar(apunte("ARCHIVO_SUBIDO", detalle={"filas": numero}))
    assert registro.verificar(aprovechar_lo_comprobado=True).integra
    _editar(ruta_base, "UPDATE actividad SET detalle = '{\"filas\":99}' WHERE id = 2")
    integridad = registro.verificar(aprovechar_lo_comprobado=True)
    assert not integridad.integra and _menciona(integridad.problema, 2)
    # Y sigue notándose después (no se da por bueno al repetir).
    assert not registro.verificar(aprovechar_lo_comprobado=True).integra
    _editar(ruta_base, "UPDATE actividad SET detalle = '{\"filas\":1}' WHERE id = 2")
    assert registro.verificar(aprovechar_lo_comprobado=True).integra
    _editar(ruta_base, "DELETE FROM actividad WHERE id = 3")
    integridad = registro.verificar(aprovechar_lo_comprobado=True)
    assert not integridad.integra and _menciona(integridad.problema, 4)


def test_lo_comprobado_no_oculta_un_cambio_en_el_ultimo_comprobado(
    registro: AlmacenActividad, conexion: sqlite3.Connection
) -> None:
    for _ in range(4):
        registro.apuntar(apunte())
    assert registro.verificar(aprovechar_lo_comprobado=True).integra
    # Aun por la propia conexión del servidor: el último comprobado se revalida.
    conexion.execute("UPDATE actividad SET usuario = 'beto' WHERE id = 4")
    integridad = registro.verificar(aprovechar_lo_comprobado=True)
    assert not integridad.integra and _menciona(integridad.problema, 4)


def test_lo_comprobado_no_vale_si_el_archivo_de_la_base_es_otro(
    registro: AlmacenActividad,
    conexion: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sustituir el archivo de la base (``mv`` de otra encima con el servidor en marcha):
    la conexión del servidor sigue con el archivo viejo y su ``data_version`` no se
    mueve, pero lo que se lee para verificar es el nuevo. Con el mismo último apunte y
    uno intermedio retocado, el atajo no puede darlo por bueno."""
    for numero in range(6):
        registro.apuntar(apunte("ARCHIVO_SUBIDO", detalle={"filas": numero}))
    assert registro.verificar(aprovechar_lo_comprobado=True).integra
    otra = tmp_path / "otra.sqlite3"
    with contextlib.closing(sqlite3.connect(otra)) as destino:
        conexion.backup(destino)
    _editar(otra, "UPDATE actividad SET detalle = '{\"filas\":99}' WHERE id = 2")
    # En Windows no se puede sustituir un archivo abierto: se simula que la ruta de la
    # base lleva ahora a otro archivo.
    monkeypatch.setattr(registro, "_ruta", lambda: otra)
    integridad = registro.verificar(aprovechar_lo_comprobado=True)
    assert not integridad.integra and _menciona(integridad.problema, 2)


def test_la_purga_invalida_lo_comprobado(
    registro: AlmacenActividad, reloj: RelojFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    reloj.ahora = datetime(2020, 1, 1, tzinfo=UTC)
    for _ in range(3):
        registro.apuntar(apunte())
    reloj.ahora = datetime(2026, 11, 1, tzinfo=UTC)
    registro.apuntar(apunte())
    reloj.ahora = datetime(2026, 11, 4, tzinfo=UTC)
    assert registro.verificar(aprovechar_lo_comprobado=True).comprobados == 4
    assert registro.purgar() == 3
    cuenta = _contar_huellas(monkeypatch)
    integridad = registro.verificar(aprovechar_lo_comprobado=True)
    assert integridad.integra, integridad.problema
    assert integridad.comprobados == 2  # el que queda y su PURGA
    assert integridad.desde == datetime(2026, 11, 1, tzinfo=UTC)
    assert cuenta[0] == 2  # recorrida desde el nuevo principio


# --- La purga diaria ----------------------------------------------------------------


def test_purga_diaria_una_vez_al_dia(registro: AlmacenActividad, reloj: RelojFalso) -> None:
    segundos = [1000.0]
    diaria = modulo.PurgaDiaria(reloj=lambda: segundos[0])
    reloj.ahora = datetime(2020, 1, 1, tzinfo=UTC)
    registro.apuntar(apunte())
    reloj.ahora = datetime(2026, 11, 4, tzinfo=UTC)
    assert diaria.ejecutar_si_toca(registro) == 1
    reloj.ahora = datetime(2026, 11, 4, 12, tzinfo=UTC)
    registro.apuntar(apunte())
    reloj.ahora = datetime(2029, 1, 1, tzinfo=UTC)  # todo ya es viejo...
    segundos[0] += 23 * 3600
    assert diaria.ejecutar_si_toca(registro) is None  # ...pero aún no toca
    segundos[0] += 3600
    assert diaria.ejecutar_si_toca(registro) == 2  # la PURGA anterior y el apunte nuevo
    assert len(registro.consultar(FiltroActividad(tipo="PURGA"), limite=10)) == 1


def test_purga_diaria_con_la_base_ocupada_cuenta_el_perdido(
    ruta_base: Path, reloj: RelojFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "tiempo_espera_base_ms", 50)
    conexion = abrir_base(ruta_base)
    otra = sqlite3.connect(ruta_base, isolation_level=None)
    try:
        registro = AlmacenActividad(conexion, threading.Lock(), reloj)
        reloj.ahora = datetime(2020, 1, 1, tzinfo=UTC)
        registro.apuntar(apunte())
        reloj.ahora = datetime(2026, 11, 4, tzinfo=UTC)
        diaria = modulo.PurgaDiaria(segundos_reintento=0.2)
        perdidos = apuntes_perdidos()
        otra.execute("BEGIN IMMEDIATE")
        assert diaria.ejecutar_si_toca(registro) is None
        otra.execute("ROLLBACK")
        assert apuntes_perdidos() == perdidos + 1
        assert registro.contar(FiltroActividad()) == 1  # no se borró nada
    finally:
        otra.close()
        conexion.close()


def test_purga_diaria_reintenta_si_la_base_se_libera(
    ruta_base: Path, reloj: RelojFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "tiempo_espera_base_ms", 50)
    conexion = abrir_base(ruta_base)
    otra = sqlite3.connect(ruta_base, isolation_level=None, check_same_thread=False)
    try:
        registro = AlmacenActividad(conexion, threading.Lock(), reloj)
        reloj.ahora = datetime(2020, 1, 1, tzinfo=UTC)
        registro.apuntar(apunte())
        reloj.ahora = datetime(2026, 11, 4, tzinfo=UTC)
        perdidos = apuntes_perdidos()
        otra.execute("BEGIN IMMEDIATE")
        liberar = threading.Timer(0.3, lambda: otra.execute("ROLLBACK"))
        liberar.start()
        assert modulo.PurgaDiaria(segundos_reintento=5).ejecutar_si_toca(registro) == 1
        liberar.join()
        assert apuntes_perdidos() == perdidos
    finally:
        otra.close()
        conexion.close()


def test_purga_diaria_sin_nada_que_purgar_no_pierde_nada_con_la_base_ocupada(
    ruta_base: Path, reloj: RelojFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Primero mira, en sólo lectura, si hay algo que purgar: si no, ni lo intenta, y la
    base ocupada no cuenta un ``PURGA`` perdido que nunca iba a escribirse."""
    monkeypatch.setattr(ajustes, "tiempo_espera_base_ms", 50)
    conexion = abrir_base(ruta_base)
    otra = sqlite3.connect(ruta_base, isolation_level=None)
    try:
        registro = AlmacenActividad(conexion, threading.Lock(), reloj)
        registro.apuntar(apunte())  # de hoy: dentro del plazo
        perdidos = apuntes_perdidos()
        otra.execute("BEGIN IMMEDIATE")
        assert modulo.PurgaDiaria(segundos_reintento=0.2).ejecutar_si_toca(registro) == 0
        otra.execute("ROLLBACK")
        assert apuntes_perdidos() == perdidos
        assert registro.contar(FiltroActividad()) == 1
    finally:
        otra.close()
        conexion.close()


def test_purga_diaria_con_otro_fallo_de_sqlite_cuenta_el_perdido(
    registro: AlmacenActividad,
    reloj: RelojFalso,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Una falla que no es «ocupada» (base dañada, disco...) tampoco deja el PURGA sin
    contar, y no se reintenta: no se arregla solo en 5 segundos."""
    reloj.ahora = datetime(2020, 1, 1, tzinfo=UTC)
    registro.apuntar(apunte("ARCHIVO_SUBIDO", detalle={"archivo": "padron.xlsx"}))
    reloj.ahora = datetime(2026, 11, 4, tzinfo=UTC)
    intentos: list[int] = []

    def danada(self: AlmacenActividad) -> int:
        intentos.append(1)
        raise sqlite3.DatabaseError("database disk image is malformed")

    monkeypatch.setattr(AlmacenActividad, "purgar", danada)
    perdidos = apuntes_perdidos()
    with caplog.at_level("WARNING", logger="cruce_fuzzy.actividad"):
        assert modulo.PurgaDiaria(segundos_reintento=5).ejecutar_si_toca(registro) is None
    assert apuntes_perdidos() == perdidos + 1
    assert intentos == [1]
    assert "DatabaseError" in caplog.text
    assert re.search(r"\bana\b", caplog.text) is None and "padron" not in caplog.text


def test_cerrar_la_cola_tiene_un_plazo_y_cuenta_lo_que_queda(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Al parar el servidor con la base ocupada, cada apunte de la cola esperaría hasta
    5 s más el ``busy_timeout``: con muchos, el apagado no acababa (y systemd lo mata
    sin cerrar la base). ``cerrar`` espera como mucho su plazo y lo que no llegó a
    escribirse lo cuenta como perdido, sin datos en el registro del servidor."""
    suelta = threading.Event()
    escritos: list[str] = []

    class Lento:
        def apuntar_con_reintento(self, apunte: modulo.Apunte, segundos: float = 5.0) -> bool:
            suelta.wait(10)
            escritos.append(apunte.tipo)
            return True

    cola = modulo.ColaApuntes()
    almacen = cast(AlmacenActividad, Lento())
    for _ in range(3):
        cola.encolar(almacen, apunte("SESION_CADUCADA", detalle={"dueno": "ana"}))
    perdidos = apuntes_perdidos()
    inicio = time.monotonic()
    with caplog.at_level("WARNING", logger="cruce_fuzzy.actividad"):
        cola.cerrar(plazo=0.2)
    assert time.monotonic() - inicio < 2
    # El que se estaba escribiendo sigue (y, si falla, se cuenta él); los otros dos, no.
    assert apuntes_perdidos() == perdidos + 2
    assert "2" in caplog.text and "ana" not in caplog.text
    suelta.set()
    deadline = time.monotonic() + 5
    while not escritos and time.monotonic() < deadline:
        time.sleep(0.01)
    assert escritos == ["SESION_CADUCADA"]
    # Y se puede volver a usar (las pruebas arrancan y paran la aplicación varias veces).
    cola.encolar(almacen, apunte("SESION_CADUCADA", detalle={"dueno": "ana"}))
    cola.cerrar(plazo=5)
    assert escritos == ["SESION_CADUCADA", "SESION_CADUCADA"]

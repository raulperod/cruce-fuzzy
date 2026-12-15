"""Pruebas de las entradas: caducidad, renovación, huella y simultaneidad."""

from __future__ import annotations

import hashlib
import sqlite3
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from config import ajustes
from errores import CredencialesIncorrectas, RecursoNoEncontrado, ServidorOcupado
from servicios.base_datos import abrir_base, iso_utc
from servicios.entradas import AlmacenEntradas
from servicios.usuarios import AlmacenUsuarios

CLAVE = "clave-de-prueba-1"


class RelojFalso:
    def __init__(self) -> None:
        self.ahora = datetime(2026, 11, 3, 12, 0, tzinfo=UTC)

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
    conexion = abrir_base(ruta_base)
    yield conexion
    conexion.close()


@pytest.fixture
def entradas(conexion: sqlite3.Connection, reloj: RelojFalso) -> AlmacenEntradas:
    cerrojo = threading.Lock()
    usuarios = AlmacenUsuarios(conexion, cerrojo, reloj)
    for nombre in ("ana", "beto"):
        usuarios.crear(nombre, nombre.title(), "usuario", CLAVE, debe_cambiar=False)
    return AlmacenEntradas(conexion, cerrojo, reloj)


def ultimo_uso(conexion: sqlite3.Connection, codigo: str) -> str:
    huella = hashlib.sha256(codigo.encode()).hexdigest()
    fila = conexion.execute(
        "SELECT ultimo_uso FROM entradas WHERE huella = ?", (huella,)
    ).fetchone()
    return str(fila[0])


def test_abrir_y_validar(entradas: AlmacenEntradas) -> None:
    codigo = entradas.abrir("ana")
    assert len(codigo) >= 43
    assert entradas.validar(codigo) == "ana"
    assert entradas.abrir("ana") != codigo


def test_codigo_desconocido_o_absurdo_no_valida(entradas: AlmacenEntradas) -> None:
    assert entradas.validar("no-existe") is None
    assert entradas.validar("") is None
    assert entradas.validar("x" * 100_000) is None


def test_caduca_a_los_30_minutos_sin_uso(entradas: AlmacenEntradas, reloj: RelojFalso) -> None:
    codigo = entradas.abrir("ana")
    reloj.avanzar(minutes=29)
    assert entradas.validar(codigo) == "ana"  # y renueva
    reloj.avanzar(minutes=29)
    assert entradas.validar(codigo) == "ana"  # 29 min tras el último uso: sigue valiendo
    reloj.avanzar(minutes=31)
    assert entradas.validar(codigo) is None
    reloj.avanzar(seconds=-1)  # una caducada no revive aunque el reloj retroceda
    assert entradas.validar(codigo) is None


def _filas(conexion: sqlite3.Connection) -> int:
    return int(conexion.execute("SELECT COUNT(*) FROM entradas").fetchone()[0])


def test_confianza_vale_siete_dias_sin_uso(entradas: AlmacenEntradas, reloj: RelojFalso) -> None:
    codigo = entradas.abrir("ana", confianza=True)
    reloj.avanzar(days=7, seconds=-1)
    assert entradas.validar(codigo) == "ana"


def test_confianza_caduca_justo_a_los_siete_dias(
    entradas: AlmacenEntradas, conexion: sqlite3.Connection, reloj: RelojFalso
) -> None:
    codigo = entradas.abrir("ana", confianza=True)
    reloj.avanzar(days=7)
    assert entradas.validar(codigo) is None
    assert _filas(conexion) == 0
    reloj.avanzar(seconds=-1)  # borrada: no revive aunque el reloj retroceda
    assert entradas.validar(codigo) is None


def test_confianza_es_plazo_fijo_aunque_se_use(
    entradas: AlmacenEntradas, reloj: RelojFalso
) -> None:
    codigo = entradas.abrir("ana", confianza=True)
    for _ in range(6):
        reloj.avanzar(days=1)
        assert entradas.validar(codigo) == "ana"
    reloj.avanzar(days=1)
    assert entradas.validar(codigo) is None


def test_confianza_sin_uso_durante_horas_sigue_y_se_renueva(
    entradas: AlmacenEntradas, conexion: sqlite3.Connection, reloj: RelojFalso
) -> None:
    codigo = entradas.abrir("ana", confianza=True)
    reloj.avanzar(hours=10)
    assert entradas.validar(codigo) == "ana"
    assert ultimo_uso(conexion, codigo) == iso_utc(reloj())


def test_sin_confianza_sigue_en_30_minutos(entradas: AlmacenEntradas, reloj: RelojFalso) -> None:
    codigo = entradas.abrir("ana", confianza=False)
    reloj.avanzar(minutes=30)
    assert entradas.validar(codigo) is None


def test_barrer_borra_las_dos_clases(
    entradas: AlmacenEntradas, conexion: sqlite3.Connection, reloj: RelojFalso
) -> None:
    entradas.abrir("ana")
    entradas.abrir("ana", confianza=True)
    reloj.avanzar(days=1)
    seguira = entradas.abrir("beto", confianza=True)
    reloj.avanzar(days=6)
    assert entradas.barrer() == 2
    assert _filas(conexion) == 1
    assert entradas.validar(seguira) == "beto"


def test_cerrar_de_cierra_tambien_las_de_confianza(entradas: AlmacenEntradas) -> None:
    entradas.abrir("ana")
    confiada = entradas.abrir("ana", confianza=True)
    assert entradas.cerrar_de("ana") == 2
    assert entradas.validar(confiada) is None


def test_caducidad_exacta(entradas: AlmacenEntradas, reloj: RelojFalso) -> None:
    codigo = entradas.abrir("ana")
    reloj.avanzar(minutes=29, seconds=59)
    assert entradas.validar(codigo) == "ana"
    reloj.avanzar(minutes=30)  # justo 30 min después del último uso
    assert entradas.validar(codigo) is None


def test_renovar_dentro_del_minuto_no_escribe(
    entradas: AlmacenEntradas, conexion: sqlite3.Connection, reloj: RelojFalso
) -> None:
    codigo = entradas.abrir("ana")
    inicial = ultimo_uso(conexion, codigo)
    cambios = conexion.total_changes
    reloj.avanzar(seconds=10)
    assert entradas.validar(codigo) == "ana"
    reloj.avanzar(seconds=10)
    assert entradas.validar(codigo) == "ana"
    assert conexion.total_changes == cambios
    assert ultimo_uso(conexion, codigo) == inicial
    reloj.avanzar(seconds=60)
    assert entradas.validar(codigo) == "ana"
    assert conexion.total_changes == cambios + 1
    assert ultimo_uso(conexion, codigo) != inicial


def test_solo_se_guarda_la_huella(
    entradas: AlmacenEntradas, conexion: sqlite3.Connection, ruta_base: Path
) -> None:
    codigo = entradas.abrir("ana")
    huella = hashlib.sha256(codigo.encode()).hexdigest()
    filas = conexion.execute("SELECT huella, usuario FROM entradas").fetchall()
    assert filas == [(huella, "ana")]
    conexion.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    contenido = b"".join(p.read_bytes() for p in ruta_base.parent.iterdir())
    assert codigo.encode() not in contenido
    assert huella.encode() in contenido


def test_cerrar(entradas: AlmacenEntradas) -> None:
    codigo = entradas.abrir("ana")
    entradas.cerrar(codigo)
    assert entradas.validar(codigo) is None
    entradas.cerrar(codigo)  # cerrar dos veces no es un error
    entradas.cerrar("no-existe")


def test_cerrar_de(entradas: AlmacenEntradas) -> None:
    a1, a2, a3 = (entradas.abrir("ana") for _ in range(3))
    b1 = entradas.abrir("beto")
    assert entradas.cerrar_de("ana", salvo=a2) == 2
    assert entradas.validar(a2) == "ana"
    assert entradas.validar(a1) is None
    assert entradas.validar(a3) is None
    assert entradas.validar(b1) == "beto"
    assert entradas.cerrar_de("ana") == 1
    assert entradas.validar(a2) is None
    assert entradas.cerrar_de("ana") == 0
    assert entradas.validar(b1) == "beto"


def test_poner_o_restablecer_la_contrasena_cierra_sus_entradas(
    conexion: sqlite3.Connection, reloj: RelojFalso
) -> None:
    """Recuperar una cuenta comprometida tiene que echar al intruso, no sólo cambiarla."""
    cerrojo = threading.Lock()
    usuarios = AlmacenUsuarios(conexion, cerrojo, reloj)
    entradas = AlmacenEntradas(conexion, cerrojo, reloj)
    for nombre in ("ana", "beto"):
        usuarios.crear(nombre, nombre.title(), "usuario", CLAVE, debe_cambiar=False)
    de_ana = [entradas.abrir("ana") for _ in range(2)]
    de_beto = entradas.abrir("beto")

    assert usuarios.poner_contrasena("ana", "recuperada-1", debe_cambiar=False) == 2
    assert all(entradas.validar(codigo) is None for codigo in de_ana)
    assert entradas.validar(de_beto) == "beto"

    otra = entradas.abrir("ana")
    usuarios.restablecer("ana")
    assert entradas.validar(otra) is None
    assert entradas.validar(de_beto) == "beto"


def test_abrir_con_sello_exige_la_misma_contrasena_y_la_cuenta_activa(
    conexion: sqlite3.Connection, reloj: RelojFalso
) -> None:
    cerrojo = threading.Lock()
    usuarios = AlmacenUsuarios(conexion, cerrojo, reloj)
    entradas = AlmacenEntradas(conexion, cerrojo, reloj)
    usuarios.crear("ana", "Ana", "usuario", CLAVE, debe_cambiar=False)
    _, sello = usuarios.comprobar_con_sello("ana", CLAVE)
    assert entradas.validar(entradas.abrir("ana", sello=sello)) == "ana"

    usuarios.modificar("ana", activo=False)
    with pytest.raises(CredencialesIncorrectas):
        entradas.abrir("ana", sello=sello)
    usuarios.modificar("ana", activo=True)
    usuarios.poner_contrasena("ana", "recuperada-1", debe_cambiar=False)
    with pytest.raises(CredencialesIncorrectas):
        entradas.abrir("ana", sello=sello)
    assert entradas.cerrar_de("ana") == 0


def test_barrer(entradas: AlmacenEntradas, reloj: RelojFalso) -> None:
    vieja = entradas.abrir("ana")
    reloj.avanzar(minutes=20)
    reciente = entradas.abrir("beto")
    reloj.avanzar(minutes=15)  # la vieja lleva 35 min sin uso; la reciente, 15
    assert entradas.barrer() == 1
    assert entradas.barrer() == 0
    assert entradas.validar(vieja) is None
    assert entradas.validar(reciente) == "beto"


def test_validar_una_caducada_la_borra(entradas: AlmacenEntradas, reloj: RelojFalso) -> None:
    codigo = entradas.abrir("ana")
    reloj.avanzar(minutes=31)
    assert entradas.validar(codigo) is None
    assert entradas.barrer() == 0


def test_otro_almacen_sobre_la_misma_base_valida(ruta_base: Path, reloj: RelojFalso) -> None:
    """Reinicio del servidor: las entradas viven en la base, no en memoria."""
    primera = abrir_base(ruta_base)
    cerrojo = threading.Lock()
    AlmacenUsuarios(primera, cerrojo, reloj).crear(
        "ana", "Ana", "usuario", CLAVE, debe_cambiar=False
    )
    codigo = AlmacenEntradas(primera, cerrojo, reloj).abrir("ana")
    primera.close()

    reloj.avanzar(minutes=10)
    nueva = abrir_base(ruta_base)
    try:
        otro = AlmacenEntradas(nueva, threading.Lock(), reloj)
        assert otro.validar(codigo) == "ana"
        reloj.avanzar(minutes=31)
        assert otro.validar(codigo) is None
    finally:
        nueva.close()


def test_usuario_inexistente_no_puede_tener_entrada(entradas: AlmacenEntradas) -> None:
    with pytest.raises(RecursoNoEncontrado, match="No existe ese usuario"):
        entradas.abrir("fantasma")


def test_validar_desde_varios_hilos(
    entradas: AlmacenEntradas, conexion: sqlite3.Connection, reloj: RelojFalso
) -> None:
    """Punto de revisión 1: sondeo y subidas a la vez, sin «database is locked»."""
    iniciales = [entradas.abrir("ana") for _ in range(4)]
    reloj.avanzar(seconds=120)  # todas piden renovar a la vez
    errores: list[BaseException] = []
    propias: list[str] = []
    candado_lista = threading.Lock()

    def trabajar(numero: int) -> None:
        try:
            for vuelta in range(50):
                codigo = iniciales[(numero + vuelta) % len(iniciales)]
                assert entradas.validar(codigo) == "ana"
                if vuelta % 10 == 0:
                    nuevo = entradas.abrir("beto")
                    assert entradas.validar(nuevo) == "beto"
                    with candado_lista:
                        propias.append(nuevo)
        except BaseException as error:
            errores.append(error)

    hilos = [threading.Thread(target=trabajar, args=(n,)) for n in range(8)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()

    assert errores == []
    assert len(propias) == 8 * 5
    esperado = reloj.ahora.isoformat(timespec="microseconds")
    assert {ultimo_uso(conexion, c) for c in iniciales} == {esperado}
    assert all(entradas.validar(c) == "ana" for c in iniciales)
    assert all(entradas.validar(c) == "beto" for c in propias)


def test_renovacion_omitida_adelanta_la_caducidad_hasta_un_minuto(
    entradas: AlmacenEntradas, reloj: RelojFalso
) -> None:
    """Lado estricto aceptado: la caducidad real queda entre 29 y 30 minutos."""
    codigo = entradas.abrir("ana")
    reloj.avanzar(seconds=59)
    assert entradas.validar(codigo) == "ana"  # no escribe: el último uso sigue en T0
    reloj.avanzar(minutes=29, seconds=1)  # T0 + 30 min; el uso real fue hace 29:01
    assert entradas.validar(codigo) is None


def test_barrer_en_el_limite_exacto(entradas: AlmacenEntradas, reloj: RelojFalso) -> None:
    justo = entradas.abrir("ana")
    reloj.avanzar(seconds=1)
    casi = entradas.abrir("beto")
    reloj.avanzar(minutes=29, seconds=59)  # la primera, 30:00 sin uso; la segunda, 29:59
    assert entradas.barrer() == 1
    assert entradas.validar(justo) is None
    assert entradas.validar(casi) == "beto"


def test_base_ocupada_da_servidor_ocupado(
    ruta_base: Path, reloj: RelojFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ajustes, "tiempo_espera_base_ms", 50)
    propia = abrir_base(ruta_base)
    otra = abrir_base(ruta_base)
    try:
        cerrojo = threading.Lock()
        AlmacenUsuarios(propia, cerrojo, reloj).crear(
            "ana", "Ana", "usuario", CLAVE, debe_cambiar=False
        )
        almacen = AlmacenEntradas(propia, cerrojo, reloj)
        otra.execute("BEGIN IMMEDIATE")  # otro proceso reteniendo la escritura
        with pytest.raises(ServidorOcupado):
            almacen.abrir("ana")
        otra.execute("ROLLBACK")
        assert almacen.validar(almacen.abrir("ana")) == "ana"
    finally:
        otra.close()
        propia.close()


class _OtraRenuevaEnMedio:
    """Conexión que, justo después de que ``validar`` lea la entrada, deja que
    «otra petición» la renueve: las dos leyeron el último uso viejo."""

    def __init__(self, real: sqlite3.Connection, momento: str) -> None:
        self.real = real
        self.momento = momento

    def execute(self, sql: str, *args: object) -> object:
        cursor = self.real.execute(sql, *args)  # type: ignore[arg-type]
        if sql.startswith("SELECT usuario, ultimo_uso"):
            fila = cursor.fetchone()
            self.real.execute("UPDATE entradas SET ultimo_uso = ?", (self.momento,))
            return _Fila(fila)
        return cursor

    def __getattr__(self, nombre: str) -> object:
        return getattr(self.real, nombre)


class _Fila:
    def __init__(self, fila: object) -> None:
        self.fila = fila

    def fetchone(self) -> object:
        return self.fila


def test_dos_renovaciones_simultaneas_escriben_una_sola_vez(
    entradas: AlmacenEntradas, conexion: sqlite3.Connection, reloj: RelojFalso
) -> None:
    codigo = entradas.abrir("ana")
    reloj.avanzar(seconds=61)
    renovada_por_la_otra = reloj.ahora.isoformat(timespec="microseconds")
    reloj.avanzar(seconds=1)
    entradas._conexion = _OtraRenuevaEnMedio(conexion, renovada_por_la_otra)  # type: ignore[assignment]
    cambios = conexion.total_changes
    assert entradas.validar(codigo) == "ana"
    # Sólo escribió «la otra»: ésta ya no tenía nada que renovar.
    assert conexion.total_changes == cambios + 1
    assert ultimo_uso(conexion, codigo) == renovada_por_la_otra


def test_con_la_base_ocupada_al_renovar_se_deja_pasar_sin_renovar(
    entradas: AlmacenEntradas,
    conexion: sqlite3.Connection,
    reloj: RelojFalso,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    codigo = entradas.abrir("ana")
    inicial = ultimo_uso(conexion, codigo)
    reloj.avanzar(seconds=120)

    def ocupada() -> object:
        raise ServidorOcupado("El servidor está ocupado; vuelva a intentarlo en unos segundos.")

    monkeypatch.setattr(entradas, "_transaccion", ocupada)
    with caplog.at_level("WARNING", logger="cruce_fuzzy"):
        assert entradas.validar(codigo) == "ana"
    assert ultimo_uso(conexion, codigo) == inicial  # no se renovó
    avisos = " ".join(r.getMessage() for r in caplog.records)
    assert "renovar" in avisos
    assert "ana" not in avisos and codigo not in avisos
    # Una caducada sigue sin valer aunque no se pueda borrar ahora (la barrerá el barrido).
    reloj.avanzar(minutes=30)
    assert entradas.validar(codigo) is None

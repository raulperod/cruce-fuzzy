"""Pruebas del gestor de sesiones y del saneado de nombres."""

from __future__ import annotations

import time
from pathlib import Path, PurePosixPath

import pytest

from config import ajustes
from errores import DemasiadasSesiones, DemasiadasSesionesPropias, SesionNoEncontrada
from servicios import sesiones
from servicios.sesiones import PATRON_ID, GestorSesiones, Sesion, generar_id, sanear_nombre


def _sesion_suelta(directorio: Path) -> Sesion:
    """Una sesión fuera de cualquier gestor, para lanzar tareas en ella."""
    return Sesion(identificador="x", directorio=directorio, creada=0.0, ultimo_acceso=0.0)


@pytest.fixture
def gestor(tmp_path: Path) -> GestorSesiones:
    instancia = GestorSesiones(raiz=tmp_path / "sesiones", minutos_expiracion=30)
    instancia.preparar()
    return instancia


def test_identificador_no_adivinable() -> None:
    identificadores = {generar_id() for _ in range(100)}
    assert len(identificadores) == 100
    assert all(PATRON_ID.match(valor) for valor in identificadores)


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        ("padron.csv", "padron.csv"),
        ("../../etc/passwd", "passwd"),
        (r"C:\Windows\System32\config.sys", "config.sys"),
        ("informe 2026 (final).xlsx", "informe 2026 (final).xlsx"),
        ("archivo;rm -rf.csv", "archivo_rm -rf.csv"),
        ("", "archivo"),
        (None, "archivo"),
    ],
)
def test_sanear_nombre(entrada: str | None, esperado: str) -> None:
    assert sanear_nombre(entrada) == esperado


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        (r"C:\Windows\System32\config.sys", "config.sys"),
        ("carpeta/sub/a.xlsx", "a.xlsx"),
        (r"..\..\x.csv", "x.csv"),
        ("../../etc/passwd", "passwd"),
        ("padron.csv", "padron.csv"),
    ],
)
def test_sanear_nombre_no_depende_del_sistema(
    monkeypatch: pytest.MonkeyPatch, entrada: str, esperado: str
) -> None:
    # Algunos navegadores envían la ruta completa de Windows, y en Linux «Path» no separa
    # por «\». sanear_nombre ya usa PureWindowsPath, que separa en cualquier sistema; el
    # parche queda de guarda: si alguien volviera a usar «Path», en Windows esta prueba
    # se comportaría como en Linux y fallaría.
    monkeypatch.setattr("servicios.sesiones.Path", PurePosixPath)
    assert sanear_nombre(entrada) == esperado


def test_nombre_muy_largo_se_recorta() -> None:
    assert len(sanear_nombre("a" * 500 + ".csv")) == 120


def test_crear_y_obtener(gestor: GestorSesiones) -> None:
    sesion = gestor.crear()
    assert sesion.directorio.is_dir()
    assert gestor.obtener(sesion.identificador) is sesion
    assert gestor.activas == 1


def test_el_acceso_renueva_la_caducidad(gestor: GestorSesiones) -> None:
    sesion = gestor.crear()
    sesion.ultimo_acceso = time.time() - 60
    anterior = sesion.ultimo_acceso
    gestor.obtener(sesion.identificador)
    assert sesion.ultimo_acceso > anterior


@pytest.mark.parametrize(
    "identificador",
    ["", "corto", "../../../etc/passwd", "a" * 43 + "/x", "a/b", "." * 43],
)
def test_identificadores_invalidos_no_llegan_al_disco(
    gestor: GestorSesiones, identificador: str
) -> None:
    with pytest.raises(SesionNoEncontrada):
        gestor.obtener(identificador)


def test_sesion_caducada_se_elimina(gestor: GestorSesiones) -> None:
    sesion = gestor.crear()
    directorio = sesion.directorio
    sesion.ultimo_acceso = time.time() - 31 * 60

    with pytest.raises(SesionNoEncontrada):
        gestor.obtener(sesion.identificador)
    assert not directorio.exists()
    assert gestor.activas == 0


def test_barrido(gestor: GestorSesiones) -> None:
    viva = gestor.crear()
    caducada = gestor.crear()
    caducada.ultimo_acceso = time.time() - 31 * 60

    assert gestor.barrer() == 1
    assert not caducada.directorio.exists()
    assert viva.directorio.is_dir()


def test_eliminar_borra_el_directorio(gestor: GestorSesiones) -> None:
    sesion = gestor.crear()
    (sesion.directorio / "a.parquet").write_bytes(b"datos")

    gestor.eliminar(sesion.identificador)
    assert not sesion.directorio.exists()
    with pytest.raises(SesionNoEncontrada):
        gestor.obtener(sesion.identificador)


def test_preparar_borra_restos_anteriores(tmp_path: Path) -> None:
    raiz = tmp_path / "sesiones"
    raiz.mkdir()
    resto = raiz / "sesion_de_otra_ejecucion"
    resto.mkdir()
    (resto / "a.csv").write_text("datos", encoding="utf-8")

    GestorSesiones(raiz=raiz).preparar()
    assert raiz.is_dir()
    assert not resto.exists()


def test_rutas_generadas_estan_dentro_de_la_sesion(gestor: GestorSesiones) -> None:
    sesion = gestor.crear()
    rutas = [
        sesion.ruta_origen("a", ".csv"),
        sesion.ruta_parquet("b"),
        sesion.ruta_descarga("abc123", ".xlsx"),
    ]
    for ruta in rutas:
        assert ruta.parent == sesion.directorio


def test_tope_de_sesiones_simultaneas(tmp_path: Path) -> None:
    gestor = GestorSesiones(raiz=tmp_path / "sesiones", max_sesiones=2)
    gestor.preparar()
    gestor.crear()
    gestor.crear()

    with pytest.raises(DemasiadasSesiones) as error:
        gestor.crear()
    assert "máximo permitido" in error.value.mensaje
    assert gestor.activas == 2


def test_el_tope_libera_las_caducadas_antes_de_rechazar(tmp_path: Path) -> None:
    """Una sesión abandonada no debe dejar fuera a un usuario nuevo."""
    gestor = GestorSesiones(raiz=tmp_path / "sesiones", max_sesiones=2)
    gestor.preparar()
    viva = gestor.crear()
    abandonada = gestor.crear()
    abandonada.ultimo_acceso = time.time() - 31 * 60

    nueva = gestor.crear()
    assert gestor.activas == 2
    assert not abandonada.directorio.exists()
    assert gestor.obtener(viva.identificador) is viva
    assert gestor.obtener(nueva.identificador) is nueva


def test_al_eliminar_se_libera_sitio(tmp_path: Path) -> None:
    gestor = GestorSesiones(raiz=tmp_path / "sesiones", max_sesiones=1)
    gestor.preparar()
    primera = gestor.crear()
    with pytest.raises(DemasiadasSesiones):
        gestor.crear()

    gestor.eliminar(primera.identificador)
    assert gestor.crear() is not None


def test_tope_de_sesiones_por_persona(tmp_path: Path) -> None:
    """Una persona sola no puede ocupar todas las sesiones del servidor."""
    gestor = GestorSesiones(raiz=tmp_path / "sesiones", max_sesiones=10, max_por_persona=2)
    gestor.preparar()
    gestor.crear("ana")
    gestor.crear("ana")

    with pytest.raises(DemasiadasSesionesPropias) as error:
        gestor.crear("ana")
    assert error.value.codigo == "DEMASIADAS_SESIONES_PROPIAS"
    assert error.value.estado_http == 429
    assert "máximo por persona" in error.value.mensaje
    assert "Terminar y borrar" in error.value.mensaje
    # Las demás siguen pudiendo trabajar.
    assert gestor.crear("beto").propietario == "beto"
    assert gestor.activas == 3


def test_sin_dueno_no_hay_tope_por_persona(tmp_path: Path) -> None:
    """Con el control apagado cada sesión es su propio dueño: sólo cuenta el tope global."""
    gestor = GestorSesiones(raiz=tmp_path / "sesiones", max_sesiones=5, max_por_persona=1)
    gestor.preparar()
    for _ in range(5):
        gestor.crear()
    with pytest.raises(DemasiadasSesiones) as error:
        gestor.crear()
    assert not isinstance(error.value, DemasiadasSesionesPropias)


def test_el_tope_por_persona_libera_sus_caducadas_antes_de_rechazar(tmp_path: Path) -> None:
    gestor = GestorSesiones(raiz=tmp_path / "sesiones", max_por_persona=2)
    gestor.preparar()
    viva = gestor.crear("ana")
    abandonada = gestor.crear("ana")
    abandonada.ultimo_acceso = time.time() - 31 * 60

    nueva = gestor.crear("ana")
    assert not abandonada.directorio.exists()
    assert gestor.obtener(viva.identificador) is viva
    assert gestor.obtener(nueva.identificador) is nueva


def test_el_tope_global_sigue_mandando_con_dueno(tmp_path: Path) -> None:
    gestor = GestorSesiones(raiz=tmp_path / "sesiones", max_sesiones=2, max_por_persona=5)
    gestor.preparar()
    gestor.crear("ana")
    gestor.crear("beto")
    with pytest.raises(DemasiadasSesiones) as error:
        gestor.crear("luis")
    assert error.value.codigo == "DEMASIADAS_SESIONES"


def test_el_tope_por_persona_sale_del_ajuste(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from config import Ajustes, ajustes

    assert Ajustes().max_sesiones_por_persona == 10
    monkeypatch.setenv("CRUCE_MAX_SESIONES_POR_PERSONA", "3")
    assert Ajustes().max_sesiones_por_persona == 3
    monkeypatch.setenv("CRUCE_MAX_SESIONES_POR_PERSONA", "0")
    with pytest.raises(ValueError):
        Ajustes()
    monkeypatch.setattr(ajustes, "max_sesiones_por_persona", 4)
    assert GestorSesiones(raiz=tmp_path / "sesiones").max_por_persona == 4


def test_error_inesperado_no_habla_del_cruce() -> None:
    """El mensaje genérico de una tarea que falla decía «durante el cruce» en
    todas las tareas (unir, comparar, separar…)."""
    import time as reloj

    from servicios.tareas import RegistroTareas

    registro = RegistroTareas()

    def falla(_informar: object) -> None:
        raise RuntimeError("fallo")

    sesion = _sesion_suelta(Path())
    tarea = registro.lanzar(sesion, falla, "unión", dueno="x")
    for _ in range(100):
        if tarea.estado == "error":
            break
        reloj.sleep(0.01)
    registro.cerrar()
    assert tarea.estado == "error"
    assert "cruce" not in (tarea.mensaje_error or "")


def test_la_estimacion_cuenta_desde_el_inicio_de_la_fase() -> None:
    """Un minuto abriendo el libro no es ritmo de escritura: con 10 de 100
    celdas escritas en un segundo, quedan unos 9 s, no 9 minutos."""
    from servicios.tareas import ESTADO_EJECUTANDO, Tarea

    ahora = time.time()
    tarea = Tarea(
        identificador="x",
        estado=ESTADO_EJECUTANDO,
        fase="escribiendo",
        procesadas=10,
        totales=100,
        iniciada=ahora - 60,
        inicio_fase=ahora - 1,
    )
    restantes = tarea.segundos_restantes
    assert restantes is not None
    assert 8 <= restantes <= 15


def test_cambiar_de_fase_reinicia_la_estimacion() -> None:
    """Lo que ya traía el primer aviso de la fase no cuenta como hecho en
    ella: hasta el siguiente aviso no hay estimación."""
    import threading
    import time as reloj

    from servicios.tareas import RegistroTareas

    registro = RegistroTareas()
    avisado = threading.Event()
    seguir = threading.Event()

    def trabajo(informar: object) -> None:
        informar("abriendo", 0, 1)  # type: ignore[operator]
        informar("escribiendo", 5, 10)  # type: ignore[operator]
        avisado.set()
        seguir.wait(5)

    sesion = _sesion_suelta(Path())
    tarea = registro.lanzar(sesion, trabajo, dueno="x")
    try:
        assert avisado.wait(5)
        assert tarea.fase == "escribiendo"
        assert tarea.procesadas_al_inicio_fase == 5
        assert tarea.inicio_fase is not None
        assert tarea.segundos_restantes is None
    finally:
        seguir.set()
        for _ in range(100):
            if tarea.estado != "ejecutando":
                break
            reloj.sleep(0.01)
        registro.cerrar()


def test_informar_varias_veces_la_misma_fase_no_reinicia_su_inicio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sólo cambiar de fase reinicia el inicio: los avisos de una misma fase
    siguen contando desde el primero, y la estimación lo refleja. El reloj es
    falso para que la cuenta sea exacta."""
    import threading
    import time as reloj

    from servicios.tareas import RegistroTareas

    ahora = [1000.0]
    monkeypatch.setattr(reloj, "time", lambda: ahora[0])
    registro = RegistroTareas()
    avisado = threading.Event()
    seguir = threading.Event()

    def trabajo(informar: object) -> None:
        informar("escribiendo", 2, 100)  # type: ignore[operator]
        ahora[0] = 1030.0
        informar("escribiendo", 12, 100)  # type: ignore[operator]
        avisado.set()
        seguir.wait(5)

    sesion = _sesion_suelta(Path())
    tarea = registro.lanzar(sesion, trabajo, dueno="x")
    try:
        assert avisado.wait(5)
        assert tarea.inicio_fase == 1000.0
        assert tarea.procesadas_al_inicio_fase == 2
        # 10 de avance en 30 s (3 s cada uno): quedan 88, o sea 264 s.
        assert tarea.segundos_restantes == 264.0
    finally:
        seguir.set()
        registro.cerrar()


def test_no_se_lanza_una_tarea_sobre_una_sesion_ya_eliminada(gestor: GestorSesiones) -> None:
    """La ruta obtuvo la sesión y, antes de lanzar la tarea, la retiró un «Salir»,
    una desactivación o el barrido: la tarea no debe quedar en cola sin cancelar,
    ocupando el hilo hasta fallar con la carpeta ya borrada."""
    from servicios.tareas import RegistroTareas

    registro = RegistroTareas()
    sesion = gestor.crear()
    gestor.eliminar(sesion.identificador)
    ejecutada: list[bool] = []

    def trabajo(_informar: object) -> None:
        ejecutada.append(True)

    try:
        with pytest.raises(SesionNoEncontrada):
            registro.lanzar(sesion, trabajo, dueno="x")
    finally:
        registro.cerrar()
    assert sesion.tareas == {}
    assert ejecutada == []


# --- Avisos para el registro de actividad -------------------------------------


def _esperar(condicion: object, segundos: float = 5.0) -> None:
    limite = time.monotonic() + segundos
    while not condicion() and time.monotonic() < limite:  # type: ignore[operator]
        time.sleep(0.01)


@pytest.mark.parametrize(
    ("trabajo", "esperado"),
    [
        ("bien", ("bien", 42)),
        ("falla", ("fallo", "COLUMNA_INEXISTENTE")),
        ("revienta", ("fallo", "ERROR_INTERNO")),
        ("cancela", ("cancelado", "TAREA_CANCELADA")),
    ],
)
def test_al_terminar_llega_despues_del_estado_final(
    trabajo: str, esperado: tuple[str, object]
) -> None:
    """Quien sondea ve ya el estado final cuando se avisa del fin: la espera del
    apunte no le alarga la barra de progreso."""
    import threading

    from errores import ColumnaInexistente, TareaCancelada
    from servicios.tareas import RegistroTareas

    lanzada = threading.Event()

    def funcion(_informar: object) -> int:
        lanzada.wait(5)  # que la prueba tenga ya la tarea
        if trabajo == "falla":
            raise ColumnaInexistente("La columna 'CURP' no existe.")
        if trabajo == "revienta":
            raise RuntimeError("fallo")
        if trabajo == "cancela":
            raise TareaCancelada("Cancelada.")
        return 42

    registro = RegistroTareas()
    vistos: list[tuple[str, object, str, bool]] = []
    tarea_lanzada: list[object] = []

    def al_terminar(resultado: str, valor: object) -> None:
        tarea = tarea_lanzada[0]
        vistos.append((resultado, valor, tarea.estado, tarea.terminada is not None))  # type: ignore[attr-defined]

    sesion = _sesion_suelta(Path())
    try:
        tarea_lanzada.append(registro.lanzar(sesion, funcion, al_terminar=al_terminar, dueno="x"))
        lanzada.set()
        _esperar(lambda: vistos)
    finally:
        registro.cerrar()
    ((resultado, valor, estado, terminada),) = vistos
    assert (resultado, valor) == esperado
    assert estado == ("completado" if trabajo == "bien" else "error")
    assert terminada


def test_un_fallo_al_avisar_del_fin_no_cambia_la_tarea(caplog: pytest.LogCaptureFixture) -> None:
    from servicios.tareas import RegistroTareas

    registro = RegistroTareas()
    avisado: list[bool] = []

    def al_terminar(_resultado: str, _valor: object) -> None:
        avisado.append(True)
        raise RuntimeError("DATO_QUE_NO_DEBE_SALIR")

    sesion = _sesion_suelta(Path())
    try:
        tarea = registro.lanzar(sesion, lambda _informar: "hecho", "prueba", al_terminar, dueno="x")
        _esperar(lambda: avisado)
        time.sleep(0.05)
    finally:
        registro.cerrar()
    assert tarea.estado == "completado"
    assert tarea.resultado == "hecho"
    assert tarea.codigo_error is None
    assert "DATO_QUE_NO_DEBE_SALIR" not in caplog.text
    assert any("prueba" in r.getMessage() for r in caplog.records)


def test_al_retirar_avisa_de_borradas_y_caducadas(tmp_path: Path) -> None:
    """Cada retirada con su motivo, y fuera del cerrojo del gestor: el observador
    puede volver a usarlo (y tardar) sin bloquear a nadie."""
    avisos: list[tuple[str, str]] = []

    def al_retirar(sesion: Sesion, motivo: str) -> None:
        avisos.append((sesion.identificador, motivo))
        assert gestor.activas >= 0  # bajo el cerrojo, esto se quedaría esperando

    gestor = GestorSesiones(raiz=tmp_path / "sesiones", minutos_expiracion=30)
    gestor.al_retirar = al_retirar
    gestor.preparar()

    borrada = gestor.crear("ana")
    gestor.eliminar(borrada.identificador, "ana")
    de_ana = [gestor.crear("ana").identificador for _ in range(2)]
    assert gestor.eliminar_de("ana") == de_ana
    caducadas = [gestor.crear("beto") for _ in range(3)]
    for sesion in caducadas:
        sesion.ultimo_acceso -= 31 * 60
    assert gestor.barrer() == 3
    al_pedirla = gestor.crear("beto")
    al_pedirla.ultimo_acceso -= 31 * 60
    with pytest.raises(SesionNoEncontrada):
        gestor.obtener(al_pedirla.identificador)
    al_crear = gestor.crear("beto")
    al_crear.ultimo_acceso -= 31 * 60
    gestor.crear("beto")  # crear barre antes las caducadas
    gestor.eliminar_todas()  # al parar el servidor no se avisa

    assert avisos == [
        (borrada.identificador, "borrada"),
        *[(identificador, "borrada") for identificador in de_ana],
        *[(sesion.identificador, "caducada") for sesion in caducadas],
        (al_pedirla.identificador, "caducada"),
        (al_crear.identificador, "caducada"),
    ]


def test_un_fallo_del_observador_no_impide_retirar(tmp_path: Path) -> None:
    def al_retirar(_sesion: Sesion, _motivo: str) -> None:
        raise RuntimeError("no se pudo apuntar")

    gestor = GestorSesiones(raiz=tmp_path / "sesiones", minutos_expiracion=30)
    gestor.al_retirar = al_retirar
    gestor.preparar()
    sesion = gestor.crear()
    sesion.ultimo_acceso -= 31 * 60
    assert gestor.barrer() == 1
    assert gestor.activas == 0
    assert not sesion.directorio.exists()


@pytest.mark.parametrize("fallo", ["archivo_borrado", "error_de_aplicacion"])
def test_una_tarea_de_una_sesion_retirada_acaba_cancelada(
    gestor: GestorSesiones, fallo: str
) -> None:
    """Retirar la sesión (terminar, salir, una baja) pide parar su tarea y borra su
    carpeta: la tarea suele fallar entonces por el archivo que ya no está. Eso no es
    una falla del trabajo sino la cancelación que se pidió."""
    import threading

    from errores import ArchivoCorrupto
    from servicios.tareas import RegistroTareas

    registro = RegistroTareas()
    sesion = gestor.crear("ana")
    empezada = threading.Event()
    vistos: list[tuple[str, object]] = []

    def trabajo(_informar: object) -> None:
        empezada.set()
        _esperar(lambda: not sesion.directorio.exists())
        if fallo == "error_de_aplicacion":
            raise ArchivoCorrupto("No se pudo leer el archivo.")
        (sesion.directorio / "a.parquet").read_bytes()

    try:
        tarea = registro.lanzar(
            sesion,
            trabajo,
            al_terminar=lambda resultado, valor: vistos.append((resultado, valor)),
            dueno="ana",
        )
        assert empezada.wait(5)
        gestor.eliminar(sesion.identificador, "ana")
        _esperar(lambda: vistos)
    finally:
        registro.cerrar()
    assert vistos == [("cancelado", "TAREA_CANCELADA")]
    assert tarea.estado == "error"
    assert tarea.codigo_error == "TAREA_CANCELADA"


@pytest.mark.parametrize("como", ["eliminar", "barrer", "eliminar_de", "obtener"])
def test_la_carpeta_se_borra_sin_el_cerrojo_del_gestor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, como: str
) -> None:
    """Borrar la carpeta de una sesión grande tarda (51 archivos y sus Parquet en la
    tarjeta de la Pi): con el cerrojo del gestor tomado, mientras tanto esperaban las
    peticiones de todas las sesiones. Mientras se borra, otro hilo toma el cerrojo."""
    import shutil
    import threading

    from servicios import sesiones as modulo

    gestor = GestorSesiones(raiz=tmp_path / "sesiones", minutos_expiracion=30)
    gestor.preparar()
    sesion = gestor.crear("ana")
    (sesion.directorio / "a.parquet").write_bytes(b"datos")
    libre: list[bool] = []
    original = shutil.rmtree

    def borrar(ruta: object, **opciones: object) -> None:
        resultado: list[bool] = []
        otro = threading.Thread(target=lambda: resultado.append(gestor._cerrojo.acquire(timeout=1)))
        otro.start()
        otro.join()
        if resultado[0]:
            gestor._cerrojo.release()
        libre.append(resultado[0])
        original(ruta, **opciones)  # type: ignore[call-overload]

    monkeypatch.setattr(modulo.shutil, "rmtree", borrar)
    if como == "eliminar":
        gestor.eliminar(sesion.identificador, "ana")
    elif como == "eliminar_de":
        gestor.eliminar_de("ana")
    else:
        sesion.ultimo_acceso -= 31 * 60
        if como == "barrer":
            gestor.barrer()
        else:
            with pytest.raises(SesionNoEncontrada):
                gestor.obtener(sesion.identificador)
    assert libre == [True]
    assert not sesion.directorio.exists()


def test_las_pruebas_no_tocan_la_carpeta_real() -> None:
    """Al arrancar y al parar se vacía la raíz: con la real se perderían las sesiones de
    una aplicación abierta en la misma máquina."""
    assert sesiones.gestor.raiz != ajustes.directorio_temporal

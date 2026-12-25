"""Tareas en segundo plano con informe de progreso.

El cruce se ejecuta en un hilo aparte porque rapidfuzz libera el GIL y usa los
núcleos de la máquina, repartidos entre los trabajos pesados en marcha
(``hilos_para_un_bloque``): el bucle de eventos queda libre para
atender las peticiones de progreso mientras tanto.

Hay **dos colas** (spec ``2026-11-06-dos-colas-de-tareas-design.md``, §3): la
pesada, con ``hilos_pesados`` hilos, para lo que tarda segundos o minutos, y la
ligera, con ``hilos_ligeros``, para lo que tarda menos de unos 2 s. Así un cruce de
un minuto no hace esperar a una vista previa. Un hilo pesado toma de la ligera si la
suya está vacía; un hilo ligero nunca toma un pesado. Dentro de cada cola los turnos
son por persona (``dueno``): primero quien tiene menos trabajos en marcha en esa
cola y, a igualdad, quien lleva más tiempo esperando. Lo que espera queda en estado
``pendiente``.
"""

from __future__ import annotations

import itertools
import logging
import os
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from config import ajustes
from errores import (
    ErrorAplicacion,
    RecursoNoEncontrado,
    ServidorOcupado,
    SesionNoEncontrada,
    TareaCancelada,
)

if TYPE_CHECKING:
    from servicios.sesiones import Sesion

registro = logging.getLogger("cruce_fuzzy.tareas")

AlTerminar = Callable[[str, Any], None]
"""Aviso del fin de una tarea: ``(resultado, valor)``; véase ``RegistroTareas.lanzar``."""

_MENSAJE_CANCELADA = "Se canceló a petición de la persona que la lanzó."
_MENSAJE_CERRANDO = (
    "El servidor se está deteniendo y no admite trabajos nuevos. "
    "Espere un momento, recargue la página y vuelva a lanzarlo."
)

Peso = Literal["pesado", "ligero"]
"""La cola de un trabajo. Sin indicarlo, pesado: lo prudente si no se sabe."""

SEGUNDOS_LIGERO_LENTO = 5.0
"""Un trabajo ligero que tarda más que esto deja un aviso en el registro del servidor:
o el umbral que lo clasificó como ligero está mal, o la máquina va más lenta."""

SEGUNDOS_CERRAR_TAREAS = 30.0
"""Lo que espera ``cerrar`` a que paren los trabajos en marcha. Junto con el plazo de
la cola de apuntes (``SEGUNDOS_CERRAR_COLA``, que ``main.py`` cierra después), por
debajo del ``TimeoutStopSec=90`` de la unidad de systemd."""

ESTADO_PENDIENTE = "pendiente"
ESTADO_EJECUTANDO = "ejecutando"
ESTADO_COMPLETADO = "completado"
ESTADO_ERROR = "error"


@dataclass
class Tarea:
    """Estado observable de una tarea en segundo plano."""

    identificador: str
    estado: str = ESTADO_PENDIENTE
    fase: str = "en cola"
    procesadas: int = 0
    totales: int = 0
    creada: float = field(default_factory=time.time)
    iniciada: float | None = None
    # Cuándo empezó la fase en curso y cuánto llevaba hecho al empezar: la
    # estimación cuenta desde aquí.
    inicio_fase: float | None = None
    procesadas_al_inicio_fase: int = 0
    terminada: float | None = None
    resultado: Any = None
    codigo_error: str | None = None
    mensaje_error: str | None = None
    # El ``detalle`` del error de la aplicación, para quien recoge el resultado.
    detalle_error: str | None = None
    # Se comprueba cada vez que la tarea informa de su progreso (una vez por
    # bloque en el cruce): parar cuesta, como mucho, lo que tarda un bloque.
    cancelada: bool = False

    @property
    def segundos_transcurridos(self) -> float:
        if self.iniciada is None:
            return 0.0
        final = self.terminada if self.terminada is not None else time.time()
        return final - self.iniciada

    @property
    def porcentaje(self) -> float:
        if self.estado == ESTADO_COMPLETADO:
            return 100.0
        if self.totales <= 0:
            return 0.0
        return round(min(self.procesadas * 100 / self.totales, 99.9), 1)

    @property
    def segundos_restantes(self) -> float | None:
        """Estimación lineal a partir de lo ya procesado en la fase en curso.

        Desde el inicio de la fase y no de la tarea: el tiempo de una fase
        anterior sin cuenta (abrir un libro grande, preparar los datos) no es
        ritmo de ésta, y contarlo inflaba la estimación (un libro de 80 000
        filas que tardaba un minuto en abrirse anunciaba media hora).

        Lo que ya traía el primer aviso de la fase no cuenta: el cruce avisa
        por primera vez al terminar su primer bloque, y ese bloque se hizo
        antes de que se supiera que la fase había empezado. Hasta el segundo
        aviso no hay estimación.
        """
        if self.estado != ESTADO_EJECUTANDO or self.totales <= 0:
            return None
        desde = self.inicio_fase if self.inicio_fase is not None else self.iniciada
        hechas_en_fase = self.procesadas - self.procesadas_al_inicio_fase
        if desde is None or hechas_en_fase <= 0:
            return None
        ritmo = (time.time() - desde) / hechas_en_fase
        return round(max(self.totales - self.procesadas, 0) * ritmo, 1)


@dataclass(eq=False)
class _Encargo:
    """Un trabajo en una cola del planificador."""

    dueno: str
    peso: Peso
    llegada: float
    # Desempata dos llegadas en el mismo instante del reloj: el orden de ``lanzar``.
    orden: int
    tarea: Tarea
    ejecutar: Callable[[], None]
    # La «vida» del planificador en la que entró: tras ``cerrar`` empieza otra, y lo
    # que termine después de la anterior ya no cuenta en los turnos de la nueva.
    generacion: int
    # La clase de trabajo («cruzar»), para «Estado del servidor».
    trabajo: str = ""
    # Una copia grande con openpyxl: nunca dos a la vez (spec §5.2).
    exclusiva: bool = False


@dataclass(frozen=True)
class TrabajoVisible:
    """Lo que se puede decir de un trabajo a quien administra: ni archivos ni sesión."""

    trabajo: str
    dueno: str
    en_cola: bool
    # Cuándo empezó o, si espera, cuándo llegó.
    desde: float
    porcentaje: float


class RegistroTareas:
    """Lanza tareas y guarda su estado para poder consultarlo.

    Los hilos son propios (``threading.Thread``, ``daemon``) y se crean al primer uso;
    tras ``cerrar`` se crean otros al lanzar de nuevo: la aplicación puede arrancarse
    y pararse varias veces en el mismo proceso (las pruebas lo hacen). Todo el estado
    del planificador está bajo **un solo cerrojo**, ``_condicion``; el trabajo se
    ejecuta fuera de él.
    """

    def __init__(self, hilos_pesados: int = 1, hilos_ligeros: int = 1) -> None:
        self._hilos_pesados = hilos_pesados
        self._hilos_ligeros = hilos_ligeros
        self._condicion = threading.Condition()
        self._colas: dict[Peso, list[_Encargo]] = {"pesado": [], "ligero": []}
        # Trabajos en marcha por (cola de la que salieron, dueño): decide los turnos.
        self._en_marcha: dict[tuple[Peso, str], int] = {}
        self._ejecutando: set[_Encargo] = set()
        self._hilos: list[threading.Thread] = []
        self._generacion = 0
        self._contador = itertools.count()
        # Mientras dura ``cerrar``: ``lanzar`` se rechaza, para no arrancar hilos de
        # una generación nueva a mitad del apagado.
        self._cerrando = False

    def _arrancar_hilos(self) -> None:
        """Crea los hilos de esta generación si aún no están. Con el cerrojo tomado."""
        if self._hilos:
            return
        pesados: list[Peso] = ["pesado"] * self._hilos_pesados
        ligeros: list[Peso] = ["ligero"] * self._hilos_ligeros
        clases = pesados + ligeros
        for numero, clase in enumerate(clases):
            hilo = threading.Thread(
                target=self._bucle,
                args=(clase, self._generacion),
                name=f"cruce-{clase}-{numero}",
                daemon=True,
            )
            self._hilos.append(hilo)
            hilo.start()

    def _hay_exclusiva_en_marcha(self) -> bool:
        """Si alguna exclusiva se está ejecutando. Con el cerrojo tomado."""
        return any(encargo.exclusiva for encargo in self._ejecutando)

    def _elegir(self, cola: list[_Encargo], saltar_exclusivas: bool = False) -> int | None:
        """El índice del siguiente de ``cola`` (spec §3.3), o ``None`` si no hay.

        Con ``saltar_exclusivas`` (ya hay una en marcha), las exclusivas no cuentan: se
        elige entre el resto, y si no queda nada, ``None``.

        La persona con menos trabajos en marcha en esa cola; a igualdad, la que tiene
        el que más espera. De ella, el más antiguo: la cola está en orden de llegada,
        así que el primero de cada persona es su más antiguo.
        """
        mejor: tuple[int, float, int] | None = None
        indice_mejor: int | None = None
        vistos: set[str] = set()
        for indice, encargo in enumerate(cola):
            if saltar_exclusivas and encargo.exclusiva:
                continue
            if encargo.dueno in vistos:
                continue
            vistos.add(encargo.dueno)
            clave = (
                self._en_marcha.get((encargo.peso, encargo.dueno), 0),
                encargo.llegada,
                encargo.orden,
            )
            if mejor is None or clave < mejor:
                mejor, indice_mejor = clave, indice
        return indice_mejor

    def _tomar(self, clase: Peso) -> _Encargo | None:
        """Saca de su cola el siguiente trabajo para un hilo de ``clase``. Con el cerrojo."""
        # Un hilo pesado toma de la ligera si la suya está vacía; uno ligero, sólo
        # de la ligera: un pesado nunca le quita el sitio a una vista previa.
        colas: list[Peso] = ["pesado", "ligero"] if clase == "pesado" else ["ligero"]
        # Mientras corre una exclusiva, otra espera aunque haya un hilo libre (§5.2).
        saltar = self._hay_exclusiva_en_marcha()
        for peso in colas:
            cola = self._colas[peso]
            indice = self._elegir(cola, saltar)
            if indice is not None:
                return cola.pop(indice)
        return None

    def _bucle(self, clase: Peso, generacion: int) -> None:
        while True:
            with self._condicion:
                while True:
                    if generacion != self._generacion:
                        return  # se cerró: este hilo ya no es de la generación viva
                    encargo = self._tomar(clase)
                    if encargo is not None:
                        break
                    self._condicion.wait()
                clave = (encargo.peso, encargo.dueno)
                self._en_marcha[clave] = self._en_marcha.get(clave, 0) + 1
                self._ejecutando.add(encargo)
            try:
                encargo.ejecutar()
            except BaseException:  # ``envoltorio`` ya captura las ``Exception``
                registro.exception("hilo de tareas: falla fuera de la tarea")
            finally:
                # Siempre, también si falló o se canceló: si no, su dueño se quedaría
                # sin turno para siempre.
                with self._condicion:
                    self._ejecutando.discard(encargo)
                    if encargo.generacion == self._generacion:
                        restantes = self._en_marcha.get(clave, 0) - 1
                        if restantes > 0:
                            self._en_marcha[clave] = restantes
                        else:
                            self._en_marcha.pop(clave, None)
                    self._condicion.notify_all()

    def trabajos(self) -> list[TrabajoVisible]:
        """Los que están en marcha y los que esperan, por orden de llegada en cada grupo."""
        with self._condicion:
            en_marcha = sorted(self._ejecutando, key=lambda encargo: encargo.orden)
            en_cola = sorted(
                (encargo for cola in self._colas.values() for encargo in cola),
                key=lambda encargo: encargo.orden,
            )
        return [
            *(
                TrabajoVisible(
                    encargo.trabajo,
                    encargo.dueno,
                    False,
                    encargo.tarea.iniciada or encargo.tarea.creada,
                    encargo.tarea.porcentaje,
                )
                for encargo in en_marcha
            ),
            *(
                TrabajoVisible(encargo.trabajo, encargo.dueno, True, encargo.tarea.creada, 0.0)
                for encargo in en_cola
                # Una cancelada sale de la cola al llegarle el turno: ya no espera nada.
                if not encargo.tarea.cancelada
            ),
        ]

    def pesados_en_marcha(self) -> int:
        """Cuántos trabajos de la cola pesada se están ejecutando ahora (spec §5.2).

        Los que salieron de la cola ligera no cuentan, aunque los ejecute un hilo
        pesado: ocupan un núcleo de una vista previa, no de un cruce.
        """
        with self._condicion:
            return sum(
                cuantos for (peso, _), cuantos in self._en_marcha.items() if peso == "pesado"
            )

    def lanzar(
        self,
        sesion: Sesion,
        funcion: Callable[[Callable[[str, int, int], None]], Any],
        etiqueta: str = "tarea",
        al_terminar: AlTerminar | None = None,
        *,
        dueno: str,
        peso: Peso = "pesado",
        cifra: int | None = None,
        exclusiva: bool = False,
        trabajo: str = "",
    ) -> Tarea:
        """Encola ``funcion``, que recibe un informador de progreso, en las tareas de ``sesion``.

        ``dueno`` es quien lo lanza, para los turnos (con el control de usuarios
        apagado, la sesión: cada pestaña es un dueño); ``peso``, la cola en que espera.
        ``cifra`` es la que usó la ruta para estimar el peso (comparaciones o celdas;
        ``servicios/peso.py``): sólo sale en el aviso de «trabajo ligero lento».
        ``exclusiva`` marca una copia grande con openpyxl: nunca corre junto a otra
        exclusiva. La que espera no frena la cola: se elige otro trabajo.

        Si la sesión ya se retiró (la ruta la obtuvo y entre tanto alguien salió,
        la desactivaron o caducó), no se encola nada: ``SesionNoEncontrada``, el
        mismo error que daría pedirla ahora. Sin esto la tarea quedaba en cola sin
        cancelar, ocupando el hilo hasta fallar con la carpeta ya borrada.

        ``al_terminar(resultado, valor)`` se llama en el hilo de la tarea cuando
        acaba, **después** de publicar su estado final: quien sondea ya la ve
        terminada aunque el aviso tarde (el registro de actividad puede esperar
        unos segundos a la base). ``resultado`` es ``"bien"``, ``"fallo"`` o
        ``"cancelado"``; ``valor``, lo que devolvió ``funcion`` si fue bien, o el
        código del error (nunca su mensaje, que puede citar columnas) si no. Una
        falla de ``al_terminar`` se registra sin datos y no cambia la tarea.

        Una tarea a la que se pidió parar acaba **cancelada** aunque caiga con otro
        error: retirar su sesión la cancela y borra su carpeta, y lo normal es que
        falle entonces leyendo un archivo que ya no está. Una
        tarea que no llegó a ejecutarse (el servidor se paró con ella en cola) no
        avisa.
        """
        tarea = Tarea(identificador=secrets.token_urlsafe(16))
        with self._condicion:
            if self._cerrando:
                raise ServidorOcupado(_MENSAJE_CERRANDO)
        with sesion.cerrojo_tareas:
            if sesion.eliminada:
                raise SesionNoEncontrada("La sesión no existe o ya caducó.")
            sesion.tareas[tarea.identificador] = tarea

        def informar(fase: str, procesadas: int, totales: int) -> None:
            if tarea.cancelada:
                raise TareaCancelada(_MENSAJE_CANCELADA)
            if fase != tarea.fase:
                tarea.inicio_fase = time.time()
                tarea.procesadas_al_inicio_fase = procesadas
            tarea.fase = fase
            tarea.procesadas = procesadas
            tarea.totales = totales

        def envoltorio() -> None:
            tarea.estado = ESTADO_EJECUTANDO
            inicio = tarea.iniciada = time.time()
            tarea.inicio_fase = tarea.iniciada
            resultado = "fallo"
            try:
                if tarea.cancelada:  # cancelada mientras esperaba en la cola
                    raise TareaCancelada(_MENSAJE_CANCELADA)
                tarea.resultado = funcion(informar)
                tarea.estado = ESTADO_COMPLETADO
                tarea.fase = "terminado"
                resultado = "bien"
            except BaseException as error:
                # También las que no son ``Exception`` (una ``SystemExit``, una
                # ``KeyboardInterrupt``): si no, la tarea se quedaba «ejecutando» para
                # siempre y la interfaz sondeaba sin fin. No se relanzan: en este
                # hilo sólo llegarían al bucle, que las registraría otra vez.
                tarea.estado = ESTADO_ERROR
                if tarea.cancelada or isinstance(error, TareaCancelada):
                    # Se pidió pararla. Retirar la sesión (terminar, salir, una baja)
                    # además borra su carpeta, y la tarea suele caer leyendo un
                    # archivo que ya no está: eso es la cancelación, no una falla.
                    resultado = "cancelado"
                    tarea.codigo_error = TareaCancelada.codigo
                    tarea.mensaje_error = (
                        error.mensaje if isinstance(error, TareaCancelada) else _MENSAJE_CANCELADA
                    )
                    registro.warning("%s cancelada", etiqueta)
                elif isinstance(error, ErrorAplicacion):
                    tarea.codigo_error = error.codigo
                    tarea.mensaje_error = error.mensaje
                    tarea.detalle_error = error.detalle
                    registro.warning("%s fallida: %s", etiqueta, error.codigo)
                else:
                    self._fallo_inesperado(tarea, etiqueta)
            finally:
                tarea.terminada = time.time()
            segundos = tarea.terminada - inicio
            if peso == "ligero" and segundos >= SEGUNDOS_LIGERO_LENTO:
                registro.warning(
                    "trabajo ligero lento: %s, %.1f s, %s",
                    etiqueta,
                    segundos,
                    "sin cifra" if cifra is None else f"cifra {cifra}",
                )
            if al_terminar is not None:
                valor = tarea.resultado if resultado == "bien" else tarea.codigo_error
                try:
                    al_terminar(resultado, valor)
                except Exception as error:
                    # Sólo la clase del error: su texto podría llevar datos.
                    registro.warning(
                        "%s: no se pudo avisar de su final (%s)", etiqueta, type(error).__name__
                    )

        with self._condicion:
            cerrando = self._cerrando
            if not cerrando:
                self._colas[peso].append(
                    _Encargo(
                        dueno=dueno,
                        peso=peso,
                        llegada=time.monotonic(),
                        orden=next(self._contador),
                        tarea=tarea,
                        ejecutar=envoltorio,
                        generacion=self._generacion,
                        trabajo=trabajo,
                        exclusiva=exclusiva,
                    )
                )
                self._arrancar_hilos()
                self._condicion.notify_all()
        if cerrando:
            # Empezó a cerrarse entre la comprobación de arriba y ésta: la tarea no
            # se queda en la sesión como pendiente que nadie ejecutará.
            with sesion.cerrojo_tareas:
                sesion.tareas.pop(tarea.identificador, None)
            raise ServidorOcupado(_MENSAJE_CERRANDO)
        return tarea

    @staticmethod
    def _fallo_inesperado(tarea: Tarea, etiqueta: str) -> None:
        """Una excepción que no es de la aplicación: ``ERROR_INTERNO`` y la traza al registro."""
        tarea.codigo_error = "ERROR_INTERNO"
        # Sin nombrar la tarea: este registro lo usan todas, y antes
        # decía «durante el cruce» también al unir o al comparar.
        tarea.mensaje_error = (
            "Se produjo un error inesperado. "
            "Vuelva a intentarlo; si persiste, avise al administrador."
        )
        registro.exception("%s fallida por error inesperado", etiqueta)

    @staticmethod
    def obtener(almacen: dict[str, Tarea], identificador: str) -> Tarea:
        tarea = almacen.get(identificador)
        if tarea is None:
            raise RecursoNoEncontrado("El cruce solicitado no existe en esta sesión.")
        return tarea

    @staticmethod
    def cancelar(almacen: dict[str, Tarea], identificador: str) -> Tarea:
        """Pide parar una tarea. Si ya terminó, no hace nada."""
        tarea = RegistroTareas.obtener(almacen, identificador)
        if tarea.estado in (ESTADO_PENDIENTE, ESTADO_EJECUTANDO):
            tarea.cancelada = True
        return tarea

    def cerrar(self, plazo: float | None = None) -> None:
        """Para el planificador: lo de cola se descarta y lo en marcha se cancela.

        Lo que esperaba en cola no se ejecuta ni avisa (``al_terminar``), como antes.
        Lo que está en marcha se marca cancelado (``main.py`` retira después todas
        las sesiones, que haría lo mismo) y se espera a que pare, como mucho
        ``plazo`` (``SEGUNDOS_CERRAR_TAREAS``): un trabajo lo nota al informar de su
        progreso y avisa de su final antes de que se cierre la cola de apuntes. Uno
        que no pare a tiempo sigue en su hilo (``daemon``) sin frenar el apagado.
        Si es una exclusiva, sigue en ``_ejecutando`` y cuenta como en marcha para la
        generación nueva: una exclusiva lanzada después espera a que acabe. Es lo
        correcto para la memoria, que sigue ocupada aunque su generación ya no
        cuente en los turnos. Mientras tanto ``lanzar`` se rechaza (``ServidorOcupado``);
        cuando termina, lanzar crea hilos nuevos.
        """
        espera = SEGUNDOS_CERRAR_TAREAS if plazo is None else plazo
        limite = time.monotonic() + espera
        with self._condicion:
            self._cerrando = True
            try:
                self._esperar_al_cerrar(limite)
            finally:
                self._cerrando = False

    def _esperar_al_cerrar(self, limite: float) -> None:
        """El cuerpo de ``cerrar``, con el cerrojo tomado."""
        self._generacion += 1
        for cola in self._colas.values():
            cola.clear()
        self._en_marcha.clear()
        self._hilos = []
        en_marcha = set(self._ejecutando)
        for encargo in en_marcha:
            encargo.tarea.cancelada = True
        self._condicion.notify_all()
        while en_marcha & self._ejecutando:
            restante = limite - time.monotonic()
            if restante <= 0:
                registro.warning(
                    "al cerrar, %d tareas siguen en marcha", len(en_marcha & self._ejecutando)
                )
                break
            self._condicion.wait(restante)


registro_tareas = RegistroTareas(ajustes.hilos_pesados, ajustes.hilos_ligeros)


def hilos_para_un_bloque() -> int:
    """Los hilos de rapidfuzz (``workers``) que tocan a un bloque de un trabajo pesado.

    Los núcleos entre los trabajos pesados en marcha, al menos uno. Se calcula al
    empezar cada bloque, así que un cruce recoge los núcleos que otro libera. La
    reciben ``ejecutar_cruce`` y ``buscar_duplicados`` como función, para que el
    motor no importe este módulo.
    """
    return max(1, (os.cpu_count() or 1) // max(1, registro_tareas.pesados_en_marcha()))

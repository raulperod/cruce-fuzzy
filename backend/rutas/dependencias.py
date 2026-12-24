"""Dependencias compartidas por todas las rutas."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from typing import Annotated, Any, TypeVar, cast

from fastapi import Depends, Path, Request, Response

from config import ajustes
from errores import (
    AccesoDenegado,
    CambioDeContrasenaPendiente,
    ConfiguracionInvalida,
    ErrorAplicacion,
    NoAutenticado,
    OrigenNoPermitido,
    RecursoNoEncontrado,
    SinAdministrador,
)
from servicios.acceso import actividad, almacenes
from servicios.actividad import Apunte, Resultado, cola_apuntes, sumar_perdido, validar
from servicios.sesiones import ArchivoSesion, MotivoRetirada, Sesion, gestor
from servicios.tareas import AlTerminar, Peso, Tarea, registro_tareas
from servicios.usuarios import AlEscribir, Usuario

COOKIE_ENTRADA = "cruce_entrada"
"""Nombre de la cookie que lleva el código de la entrada, sin la cookie segura."""


def nombre_cookie() -> str:
    """El nombre de la cookie de la entrada: con ``cookie_segura`` (la Raspberry), con el
    prefijo ``__Host-``. El navegador sólo acepta una cookie así si es ``Secure``, de la
    raíz (``Path=/``) y sin ``Domain``: otro subdominio del mismo dominio (por ejemplo,
    otra aplicación en el mismo túnel) no puede ponerla ni pisarla. Sin la cookie segura
    (las pruebas, un servidor de prueba por http) el prefijo no se admitiría: el nombre
    de siempre. Se lee en cada petición, como el ajuste."""
    return f"__Host-{COOKIE_ENTRADA}" if ajustes.cookie_segura else COOKIE_ENTRADA


def exigir_fila_uno(*archivos: ArchivoSesion) -> None:
    """En una tarea que aún supone los nombres en la fila 1: con otra escribiría o
    señalaría filas equivocadas."""
    if any(archivo.fila_cabecera != 1 for archivo in archivos):
        raise ConfiguracionInvalida(
            "En esta tarea, los nombres de las columnas tienen que estar en la fila 1. "
            "Quite lo que hay encima y vuelva a subirlo."
        )


_METODOS_QUE_NO_CAMBIAN = frozenset({"GET", "HEAD", "OPTIONS"})
_MARCA_CAMBIO_PENDIENTE = "_cruce_admite_cambio_pendiente"

_Funcion = TypeVar("_Funcion", bound=Callable[..., object])


def comprobar_origen(peticion: Request) -> None:
    """Rechaza un método que cambia algo enviado desde otro sitio web.

    El navegador pone ``Origin`` en toda petición que no sea GET de otro origen;
    si viene y no es el de la propia aplicación (esquema y host de la petición),
    la petición la lanzó otra página. Sin ``Origin`` (herramientas, o el mismo
    origen en navegadores antiguos) se deja pasar: la cookie ``SameSite=Strict``
    ya no viaja en una petición de otro sitio.
    """
    if peticion.method.upper() in _METODOS_QUE_NO_CAMBIAN:
        return
    origen = peticion.headers.get("origin")
    if origen is None:
        return
    propio = f"{peticion.url.scheme}://{peticion.url.netloc}"
    if origen.strip().rstrip("/").lower() != propio.lower():
        raise OrigenNoPermitido(
            "La petición viene de otra página web y se rechazó por seguridad. "
            "Abra la aplicación directamente desde su dirección habitual."
        )


def comprobar_administrador() -> None:
    """Sin ningún administrador activo, la aplicación no se puede usar."""
    usuarios, _ = almacenes()
    if not usuarios.hay_administrador():
        raise SinAdministrador(
            "La aplicación aún no tiene administrador. Quien la instaló debe crearlo "
            "en el servidor."
        )


def admite_cambio_pendiente(funcion: _Funcion) -> _Funcion:
    """Marca una ruta de ``/api/acceso/`` que se puede usar con el cambio de
    contraseña pendiente (quién soy, salir y cambiarla)."""
    setattr(funcion, _MARCA_CAMBIO_PENDIENTE, True)
    return funcion


def _admite_cambio_pendiente(peticion: Request) -> bool:
    """Si la ruta que atiende la petición lleva la marca.

    Se mira la función que FastAPI eligió, no el texto de la dirección: así no
    hay forma de escribir la dirección para parecer otra.
    """
    funcion = peticion.scope.get("endpoint")
    return getattr(funcion, _MARCA_CAMBIO_PENDIENTE, False) is True


RUTAS_PUBLICAS = frozenset({"/api/salud", "/api/acceso/entrar"})
"""Las únicas de ``/api`` que se atienden sin entrada (exactas, sin barra final)."""


def comprobar_entrada(peticion: Request) -> tuple[Usuario, str]:
    """La parte de ``verificar_acceso`` que no depende de la ruta.

    Administrador (503), cookie válida (401) y persona activa (401). Devuelve la
    persona y el código de su entrada. La usa también ``main.ExigirEntradaEnApi``
    antes de buscar la ruta, para que sin entrar una dirección inventada responda
    lo mismo que una que existe.
    """
    comprobar_administrador()
    usuarios, entradas = almacenes()
    codigo = peticion.cookies.get(nombre_cookie())
    nombre = entradas.validar(codigo) if codigo else None
    if codigo is None or nombre is None:
        raise NoAutenticado("Su sesión terminó o todavía no ha entrado. Vuelva a entrar.")
    usuario = usuarios.obtener(nombre)
    if usuario is None or not usuario.activo or usuario.usuario != nombre:
        entradas.cerrar(codigo)
        raise NoAutenticado("Su sesión terminó o todavía no ha entrado. Vuelva a entrar.")
    return usuario, codigo


def verificar_acceso(peticion: Request) -> Usuario | None:
    """Punto único de control de acceso.

    Con ``ajustes.autenticacion_activada`` en ``False`` no hace nada, como
    siempre, y devuelve ``None``. Activado, en este orden:

    * sin administrador → 503 ``SIN_ADMINISTRADOR``;
    * sin cookie, o con una que no vale o caducó → 401 ``NO_AUTENTICADO``;
    * usuario que ya no existe o está desactivado → 401 ``NO_AUTENTICADO``, y
      su entrada se cierra. Se comprueba en cada petición porque abrir una
      entrada y cerrar las de una persona al desactivarla no son atómicos: una
      entrada abierta justo a la vez sobreviviría al cierre;
    * debe cambiar la contraseña y la ruta no es de ``/api/acceso/`` (las
      marcadas con ``admite_cambio_pendiente``) → 403;
    * método que cambia algo con ``Origin`` de otro sitio → 403.

    El código de la entrada ya validado queda en ``peticion.state.codigo_entrada``
    para las rutas de acceso (salir, cambiar la contraseña).
    """
    if not ajustes.autenticacion_activada:
        return None
    usuario, codigo = comprobar_entrada(peticion)
    if usuario.debe_cambiar and not _admite_cambio_pendiente(peticion):
        raise CambioDeContrasenaPendiente("Antes de seguir tiene que cambiar su contraseña.")
    comprobar_origen(peticion)
    peticion.state.codigo_entrada = codigo
    return usuario


UsuarioActual = Annotated[Usuario | None, Depends(verificar_acceso)]


def no_almacenar(respuesta: Response) -> None:
    """Que ni el navegador ni un intermediario guarden la respuesta (llevan datos de acceso)."""
    respuesta.headers["Cache-Control"] = "no-store"


def exigir_administrador(usuario: UsuarioActual) -> Usuario:
    """Sólo quien administra ahora mismo (el papel se lee de la base en cada petición)."""
    if usuario is None or usuario.papel != "administrador":
        raise AccesoDenegado("Esta operación es sólo para administradores.")
    return usuario


AdministradorActual = Annotated[Usuario, Depends(exigir_administrador)]


def exigir_control_activado() -> None:
    """Las rutas de entrar, salir y cambiar la contraseña sólo existen con el control."""
    if not ajustes.autenticacion_activada:
        raise RecursoNoEncontrado(
            "El control de acceso no está activado en esta instalación: no hace falta entrar."
        )


def obtener_sesion(
    id_sesion: Annotated[str, Path(max_length=64)], usuario: UsuarioActual
) -> Sesion:
    """Recupera la sesión del identificador de la ruta y renueva su caducidad.

    Sólo si es de quien la pide: la de otra persona responde lo mismo que una
    que no existe (404). Con el control apagado, las sesiones no tienen dueño.
    """
    return gestor.obtener_de(id_sesion, None if usuario is None else usuario.usuario)


SesionActual = Annotated[Sesion, Depends(obtener_sesion)]


def ip_de(peticion: Request) -> str:
    """La IP del cliente (con ``--proxy-headers``, la del equipo y no la del proxy), o vacía.

    Vacía sólo si la petición no trae cliente (un servidor ASGI sin conexión TCP, como
    una prueba que no lo pone). Es también el equipo de los intentos fallidos
    (``servicios.usuarios.equipo_de``): esas peticiones compartirían uno solo. Detrás de
    uvicorn por TCP, también desde Caddy o el túnel, siempre lo hay.
    """
    return peticion.client.host if peticion.client is not None else ""


class Apuntador:
    """Apunta en el registro de actividad en nombre de quien hace la petición.

    Con el control de acceso apagado no hace nada (ni abre la base). Las rutas lo
    reciben con ``ApuntadorActual``; ``entrar``, que aún no tiene a la persona, lo
    construye con el usuario a mano.

    **Bloquea el hilo** mientras SQLite espera (``apuntar_sin_fallar``, además, lo
    que dure el reintento): desde una ruta ``def`` (FastAPI la ejecuta en su grupo
    de hilos) o, en una ``async``, dentro de ``asyncio.to_thread``. Nunca en el
    bucle de eventos.
    """

    def __init__(self, usuario: str, ip: str) -> None:
        self.usuario = usuario
        self.ip = ip

    def _apunte(
        self,
        tipo: str,
        trabajo: str,
        sesion: str,
        detalle: Mapping[str, object] | None,
        resultado: Resultado,
    ) -> Apunte:
        return Apunte(
            usuario=self.usuario,
            ip=self.ip,
            tipo=tipo,
            trabajo=trabajo,
            sesion=sesion,
            detalle=dict(detalle or {}),
            resultado=resultado,
        )

    def apuntar(
        self,
        tipo: str,
        *,
        trabajo: str = "",
        sesion: str = "",
        detalle: Mapping[str, object] | None = None,
        resultado: Resultado = "bien",
    ) -> None:
        """Apunte obligatorio: si la base está ocupada sube ``ServidorOcupado`` (503).

        Quien llama lo hace antes de responder y deja subir el error, para que la
        petición no termine bien sin su apunte (spec §4.1).
        """
        if not ajustes.autenticacion_activada:
            return
        actividad().apuntar(self._apunte(tipo, trabajo, sesion, detalle, resultado))

    def en_transaccion(
        self,
        tipo: str,
        *,
        trabajo: str = "",
        sesion: str = "",
        detalle: Mapping[str, object] | None = None,
        resultado: Resultado = "bien",
    ) -> AlEscribir | None:
        """El apunte obligatorio de un cambio, para escribirlo en su misma transacción.

        Se pasa como ``al_escribir`` al almacén que hace el cambio: el cambio y su
        apunte se confirman juntos o ninguno (spec §4.1), y si la base está ocupada
        la petición responde 503 sin haber cambiado nada. El apunte se valida
        **ahora**, antes de abrir la transacción. Con el control apagado, ``None``.

        Si lo que hay que apuntar depende de lo que se lea dentro de la transacción
        (``modificar`` en ``rutas/usuarios.py``), se preparan antes todos los posibles
        y dentro sólo se elige: con el cerrojo tomado, únicamente se escribe.
        """
        if not ajustes.autenticacion_activada:
            return None
        apunte = self._apunte(tipo, trabajo, sesion, detalle, resultado)
        validar(apunte)
        registro = actividad()

        def apuntar(conexion: sqlite3.Connection) -> None:
            registro.apuntar_en(conexion, apunte)

        return apuntar

    def apuntar_sin_fallar(
        self,
        tipo: str,
        *,
        trabajo: str = "",
        sesion: str = "",
        detalle: Mapping[str, object] | None = None,
        resultado: Resultado = "bien",
    ) -> None:
        """Para lo que ya ocurrió (salir...): reintenta y, si no, lo cuenta como perdido."""
        if not ajustes.autenticacion_activada:
            return
        actividad().apuntar_con_reintento(self._apunte(tipo, trabajo, sesion, detalle, resultado))

    def apuntar_diferido(
        self,
        tipo: str,
        *,
        trabajo: str = "",
        sesion: str = "",
        detalle: Mapping[str, object] | None = None,
        resultado: Resultado = "bien",
    ) -> None:
        """Como ``apuntar_sin_fallar``, pero sin esperar: lo escribe ``cola_apuntes``.

        Para lo que ya ocurrió y puede ser más de un apunte (las sesiones borradas al
        salir o en una baja): con la base ocupada, la petición no espera 5 s por cada
        uno. Si no se llega a escribir, cuenta como perdido.
        """
        if not ajustes.autenticacion_activada:
            return
        cola_apuntes.encolar(actividad(), self._apunte(tipo, trabajo, sesion, detalle, resultado))

    def al_terminar(
        self,
        trabajo: str,
        sesion: str,
        detalle: Mapping[str, object],
        cifras: Callable[[Any], Mapping[str, object]] | None = None,
    ) -> AlTerminar | None:
        """El aviso de fin de una tarea que apunta ``TRABAJO_TERMINADO`` (o ``None`` apagado).

        Lleva el ``detalle`` del lanzamiento más, si fue bien, las ``cifras`` que se
        sacan de lo que devolvió la tarea; si no, el código del error como
        ``motivo``. Ya ocurrió, así que con reintento (spec §4.1), pero no en el hilo
        de la tarea: se prepara ahí y lo escribe ``cola_apuntes``, para que la tarea
        siguiente de la cola no espere a la base. Si no se puede ni preparar (las
        ``cifras`` fallan), cuenta como perdido. El registro se toma **ahora**: si el
        servidor se para y se rehacen los almacenes, el aviso tardío no escribe en la
        base de otro.
        """
        if not ajustes.autenticacion_activada:
            return None
        registro = actividad()
        inicial = dict(detalle)

        def avisar(resultado: str, valor: Any) -> None:
            try:
                final = dict(inicial)
                if resultado == "bien":
                    if cifras is not None:
                        final.update(cifras(valor))
                elif isinstance(valor, str):
                    final["motivo"] = valor
                apunte = self._apunte(
                    "TRABAJO_TERMINADO", trabajo, sesion, final, cast(Resultado, resultado)
                )
            except Exception:
                sumar_perdido()
                raise  # la tarea lo registra sin datos y sigue igual
            cola_apuntes.encolar(registro, apunte)

        return avisar


def apuntador(peticion: Request, usuario: UsuarioActual) -> Apuntador:
    """El ``Apuntador`` de la persona que hace la petición (vacío con el control apagado)."""
    return Apuntador("" if usuario is None else usuario.usuario, ip_de(peticion))


ApuntadorActual = Annotated[Apuntador, Depends(apuntador)]


_PRESUPUESTO_NOMBRES = 3000
"""Bytes de nombres de archivo que caben en un apunte (el detalle admite 4096)."""


def nombres_para_apunte(nombres: Sequence[str], clave: str = "archivos") -> dict[str, object]:
    """Los nombres de archivo que caben en un apunte, para su ``detalle``.

    Unir y consolidar admiten 50 archivos de hasta 120 caracteres: juntos pasarían
    del tope del ``detalle``. Se guardan los primeros en ``clave`` y, si no caben
    todos, cuántos faltan en ``{clave}_mas`` (una cifra; no «y N más» en la lista,
    que se leería como el nombre de un archivo).
    """
    elegidos: list[str] = []
    ocupado = 0
    for nombre in nombres:
        coste = len(json.dumps(nombre, ensure_ascii=False).encode()) + 1
        if ocupado + coste > _PRESUPUESTO_NOMBRES:
            break
        elegidos.append(nombre)
        ocupado += coste
    detalle: dict[str, object] = {clave: elegidos}
    if len(elegidos) < len(nombres):
        detalle[f"{clave}_mas"] = len(nombres) - len(elegidos)
    return detalle


def lanzar_trabajo(
    apuntador: Apuntador,
    sesion: Sesion,
    funcion: Callable[[Callable[[str, int, int], None]], Any],
    etiqueta: str,
    *,
    trabajo: str,
    detalle: Mapping[str, object],
    cifras: Callable[[Any], Mapping[str, object]] | None = None,
    peso: Peso = "pesado",
    cifra: int | None = None,
    exclusiva: bool = False,
) -> Tarea:
    """Encola un trabajo en segundo plano con sus dos apuntes.

    El dueño, para los turnos de las colas, es la persona que entró; con el control
    de usuarios apagado, la sesión de trabajo (cada pestaña cuenta como alguien).
    ``peso`` es la cola (``servicios/peso.py``) y ``cifra``, la que usó la ruta para
    estimarlo; sólo va al aviso de «trabajo ligero lento» del registro del servidor.
    ``exclusiva`` (``servicios/peso.py``, ``es_exclusiva``): una copia grande con
    openpyxl, que no corre junto a otra igual.

    ``TRABAJO_LANZADO`` es obligatorio y va **antes** de encolar: si la base está
    ocupada sube ``ServidorOcupado`` (503) y no se encola nada. ``TRABAJO_TERMINADO``
    lo apunta la propia tarea al acabar (``Apuntador.al_terminar``). En ``detalle``
    sólo nombres de archivo mostrados, opciones cerradas y cifras: nunca un nombre
    de columna. Bloquea mientras apunta: desde una ruta ``async``, en
    ``asyncio.to_thread``.
    """
    apuntador.apuntar(
        "TRABAJO_LANZADO", trabajo=trabajo, sesion=sesion.identificador, detalle=detalle
    )
    al_terminar = apuntador.al_terminar(trabajo, sesion.identificador, detalle, cifras)
    try:
        return registro_tareas.lanzar(
            sesion,
            funcion,
            etiqueta,
            al_terminar,
            dueno=sesion.propietario or sesion.identificador,
            peso=peso,
            cifra=cifra,
            exclusiva=exclusiva,
        )
    except ErrorAplicacion as error:
        # Sesión retirada o servidor cerrándose: la tarea no existe y nadie avisará de
        # su fin, así que el ``TRABAJO_LANZADO`` ya apuntado se cierra aquí.
        if al_terminar is not None:
            al_terminar("cancelado", error.codigo)
        raise


def apuntar_sesion_retirada(sesion: Sesion, motivo: MotivoRetirada) -> None:
    """Observador de ``gestor``: una sesión caducada la apunta el sistema.

    Las borradas no: las apunta la ruta que las borra (terminar, salir, la baja),
    que sabe quién lo hizo. Se llama fuera del cerrojo del gestor y nunca en el
    bucle de eventos (el barrido va en ``asyncio.to_thread``; ``crear`` y
    ``obtener``, en rutas y dependencias ``def``). Con reintento: la sesión ya se
    retiró y no se puede deshacer (spec §4.1); lo escribe ``cola_apuntes``, para que
    ``crear`` (que barre antes) no haga esperar a quien abre una sesión. Si ni se
    puede encolar (la base ya se cerró), cuenta como perdido.
    """
    if motivo != "caducada" or not ajustes.autenticacion_activada or sesion.propietario is None:
        return
    try:
        registro = actividad()
    except Exception:
        sumar_perdido()
        raise  # el gestor lo registra sin datos y la sesión se retira igual
    cola_apuntes.encolar(
        registro,
        Apunte(
            usuario="sistema",
            ip="",
            tipo="SESION_CADUCADA",
            sesion=sesion.identificador,
            detalle={"dueno": sesion.propietario},
        ),
    )

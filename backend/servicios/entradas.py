"""Entradas: el código que identifica a una persona tras poner su contraseña.

No importa FastAPI. En la base sólo se guarda la huella SHA-256 del código, nunca
el código: quien lea el archivo de la base no puede entrar con lo que ve. El
código es de 256 bits al azar, así que basta un hash rápido (no hace falta
scrypt) y buscar por huella no filtra nada que sirva por tiempo de respuesta.

Una entrada caduca tras ``minutos_inactividad_entrada`` sin uso. Validar la
renueva, pero la escritura se hace como mucho una vez cada
``segundos_renovar_entrada``: la interfaz sondea cada medio segundo y escribir
en cada petición no aportaría nada.

Consecuencia aceptada, del lado estricto: una renovación omitida adelanta la
caducidad hasta ``segundos_renovar_entrada``. Abierta en T0 y usada en T0+59 s
(sin escribir), a T0+30 min ya habrá caducado aunque el último uso real fuera
hace 29 min 1 s. La caducidad real queda entre 29 y 30 minutos tras el último
uso. No se «arregla» hacia el lado laxo: una entrada nunca dura más de lo dicho.

Una entrada **de confianza** («Confiar en este navegador» al entrar) guarda en
``caduca`` su fin: ``dias_navegador_confianza`` desde que se abre. Vale hasta esa
hora exacta sin mirar la inactividad (plazo fijo, no deslizante: aunque se use a
diario, al cumplirse pide la contraseña). ``ultimo_uso`` se sigue renovando igual,
pero no cuenta para ella. La regla de las dos clases está en ``_VIGENTE``.
"""

from __future__ import annotations

import logging
import secrets
import sqlite3
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime, timedelta

from config import ajustes
from errores import CredencialesIncorrectas, RecursoNoEncontrado, ServidorOcupado
from servicios.base_datos import ahora_utc, huella_entrada, iso_utc, transaccion
from servicios.usuarios import MENSAJE_CREDENCIALES, AlEscribir

registro = logging.getLogger("cruce_fuzzy.entradas")

# Un código legítimo mide 43 caracteres; lo que pase de aquí ni se calcula.
_MAX_LONGITUD_CODIGO = 128

# Cuándo una entrada sigue valiendo, en SQL: la normal, por la inactividad; la de
# confianza, hasta su ``caduca``. Parámetros con nombre ``:limite`` y ``:ahora``.
_VIGENTE = "((caduca IS NULL AND ultimo_uso > :limite) OR (caduca IS NOT NULL AND caduca > :ahora))"


def _codigo_admisible(codigo: object) -> bool:
    """Si merece la pena buscarlo: un texto no vacío de longitud razonable."""
    return isinstance(codigo, str) and 0 < len(codigo) <= _MAX_LONGITUD_CODIGO


class AlmacenEntradas:
    """Entradas guardadas en la base de usuarios.

    Comparte conexión, cerrojo y reloj con ``AlmacenUsuarios``.
    """

    def __init__(
        self,
        conexion: sqlite3.Connection,
        cerrojo: threading.Lock,
        reloj: Callable[[], datetime] = ahora_utc,
    ) -> None:
        self._conexion = conexion
        self._cerrojo = cerrojo
        self._reloj = reloj

    def _transaccion(self) -> AbstractContextManager[sqlite3.Connection]:
        return transaccion(self._conexion, self._cerrojo)

    def _limite(self) -> datetime:
        """Último uso a partir del cual (o antes) una entrada ya caducó."""
        return self._reloj() - timedelta(minutes=ajustes.minutos_inactividad_entrada)

    def abrir(
        self,
        usuario: str,
        sello: str | None = None,
        *,
        reemplaza: str | None = None,
        al_escribir: AlEscribir | None = None,
        confianza: bool = False,
    ) -> str:
        """Crea una entrada y devuelve su código, que no se vuelve a poder ver.

        Con ``sello`` (el de ``AlmacenUsuarios.comprobar_con_sello``), la entrada
        sólo se crea si, en esta misma transacción, la cuenta sigue activa y con
        esa misma contraseña. Así se cierra la carrera de entrar con la contraseña
        vieja mientras otra petición la cambia y cierra las entradas: o la entrada
        se abre antes del cambio (y el cierre la borra), o ya no se abre.

        ``reemplaza`` es el código de la entrada que ya traía el navegador: se
        cierra en la misma transacción, para no dejarla huérfana hasta que caduque.
        ``al_escribir`` (el apunte ``ENTRADA``) va también en ella: si falla, ni se
        abre la nueva ni se cierra la anterior.

        Con ``confianza``, vale ``dias_navegador_confianza`` desde ahora, sin mirar la
        inactividad (véase el docstring del módulo).
        """
        codigo = secrets.token_urlsafe(32)
        momento = self._reloj()
        ahora = iso_utc(momento)
        caduca = (
            iso_utc(momento + timedelta(days=ajustes.dias_navegador_confianza))
            if confianza
            else None
        )
        try:
            with self._transaccion() as conexion:
                if sello is None:
                    conexion.execute(
                        "INSERT INTO entradas (huella, usuario, creada, ultimo_uso, caduca) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (huella_entrada(codigo), usuario, ahora, ahora, caduca),
                    )
                else:
                    creadas = conexion.execute(
                        "INSERT INTO entradas (huella, usuario, creada, ultimo_uso, caduca) "
                        "SELECT ?, usuario, ?, ?, ? FROM usuarios "
                        "WHERE usuario = ? AND activo = 1 AND hash_contrasena = ?",
                        (huella_entrada(codigo), ahora, ahora, caduca, usuario, sello),
                    ).rowcount
                    if creadas == 0:
                        # Mismo mensaje que una contraseña errónea: la vieja ya no vale.
                        raise CredencialesIncorrectas(MENSAJE_CREDENCIALES)
                if _codigo_admisible(reemplaza):
                    conexion.execute(
                        "DELETE FROM entradas WHERE huella = ?", (huella_entrada(str(reemplaza)),)
                    )
                if al_escribir is not None:
                    al_escribir(conexion)
        except sqlite3.IntegrityError:
            raise RecursoNoEncontrado("No existe ese usuario.") from None
        return codigo

    def validar(self, codigo: str) -> str | None:
        """El usuario dueño del código, o ``None`` si no existe o caducó."""
        if not isinstance(codigo, str) or not 0 < len(codigo) <= _MAX_LONGITUD_CODIGO:
            return None
        huella = huella_entrada(codigo)
        ahora = self._reloj()
        limite = iso_utc(self._limite())
        momentos = {"limite": limite, "ahora": iso_utc(ahora)}
        with self._cerrojo:
            fila = self._conexion.execute(
                "SELECT usuario, ultimo_uso, caduca FROM entradas WHERE huella = ?", (huella,)
            ).fetchone()
        if fila is None:
            return None
        usuario, ultimo_uso, caduca = str(fila[0]), str(fila[1]), fila[2]
        vigente = ultimo_uso > limite if caduca is None else str(caduca) > momentos["ahora"]
        if not vigente:
            self._borrar_si_caducada(huella, momentos)
            return None
        umbral_renovar = iso_utc(ahora - timedelta(seconds=ajustes.segundos_renovar_entrada))
        if ultimo_uso > umbral_renovar:
            return usuario
        try:
            with self._transaccion() as conexion:
                # Otra petición pudo renovarla mientras tanto (las dos leyeron el
                # último uso viejo): sólo se escribe si todavía toca, así que la
                # segunda no escribe. Si no cambió nada, se mira por qué: la
                # renovó otra (vale) o la cerraron o caducó (no vale).
                renovadas = conexion.execute(
                    "UPDATE entradas SET ultimo_uso = :ahora "
                    f"WHERE huella = :huella AND {_VIGENTE} AND ultimo_uso <= :umbral",
                    {**momentos, "huella": huella, "umbral": umbral_renovar},
                ).rowcount
                if renovadas:
                    return usuario
                sigue = conexion.execute(
                    f"SELECT 1 FROM entradas WHERE huella = :huella AND {_VIGENTE}",
                    {**momentos, "huella": huella},
                ).fetchone()
        except ServidorOcupado:
            # La entrada ya se leyó y es válida; sólo falló apuntar el uso. Cerrar
            # el paso por eso (503) sería peor: se deja pasar y renovará otra.
            registro.warning("No se pudo renovar una entrada (base ocupada); se deja pasar")
            return usuario
        return usuario if sigue is not None else None

    def _borrar_si_caducada(self, huella: str, momentos: dict[str, str]) -> None:
        try:
            with self._transaccion() as conexion:
                conexion.execute(
                    f"DELETE FROM entradas WHERE huella = :huella AND NOT {_VIGENTE}",
                    {**momentos, "huella": huella},
                )
        except ServidorOcupado:
            # Caducada vale lo mismo borrada o no: la quitará el barrido.
            registro.warning("No se pudo borrar una entrada caducada (base ocupada)")

    def cerrar(self, codigo: str) -> None:
        """Cierra una entrada; si ya no existe, no pasa nada."""
        if not isinstance(codigo, str) or not 0 < len(codigo) <= _MAX_LONGITUD_CODIGO:
            return
        with self._transaccion() as conexion:
            conexion.execute("DELETE FROM entradas WHERE huella = ?", (huella_entrada(codigo),))

    def cerrar_de(self, usuario: str, salvo: str | None = None) -> int:
        """Cierra todas las entradas de una persona, menos ``salvo``. Devuelve cuántas."""
        with self._transaccion() as conexion:
            if salvo is None:
                cursor = conexion.execute("DELETE FROM entradas WHERE usuario = ?", (usuario,))
            else:
                cursor = conexion.execute(
                    "DELETE FROM entradas WHERE usuario = ? AND huella != ?",
                    (usuario, huella_entrada(salvo)),
                )
            return cursor.rowcount

    def barrer(self) -> int:
        """Borra las caducadas. Devuelve cuántas."""
        momentos = {"limite": iso_utc(self._limite()), "ahora": iso_utc(self._reloj())}
        with self._transaccion() as conexion:
            borradas = conexion.execute(
                f"DELETE FROM entradas WHERE NOT {_VIGENTE}", momentos
            ).rowcount
        if borradas:
            registro.info("Entradas caducadas barridas: %d", borradas)
        return borradas

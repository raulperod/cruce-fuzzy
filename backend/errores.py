"""Errores de dominio con mensajes en español para el usuario final.

Cada error lleva un ``codigo`` estable (para el frontend) y un ``mensaje``
comprensible por una persona no técnica. Nunca deben incluir contenido de los
datos del usuario.
"""

from __future__ import annotations

import re

# Rutas de Windows (C:\...), rutas UNC (\\servidor\...) y rutas POSIX (/a/b/c).
_RUTAS = re.compile(r"(?:[A-Za-z]:\\|\\\\|/)(?:[\w .()\-]+[\\/])*[\w .()\-]*")


def sin_rutas(texto: str | None) -> str | None:
    """Sustituye cualquier ruta del sistema por un marcador.

    Las bibliotecas que envolvemos (calamine, polars) incluyen la ruta completa
    del archivo en sus mensajes de error, y esa ruta contiene el identificador
    de la sesión, que es justo la credencial de acceso. Se depura aquí, en el
    constructor, para que ningún punto del código pueda saltárselo por olvido.
    """
    if not texto:
        return texto
    return _RUTAS.sub("<ruta>", texto)


class ErrorAplicacion(Exception):
    """Error controlado de la aplicación."""

    codigo: str = "ERROR_INTERNO"
    estado_http: int = 400

    def __init__(self, mensaje: str, detalle: str | None = None) -> None:
        super().__init__(mensaje)
        self.mensaje = mensaje
        self.detalle = sin_rutas(detalle)

    def como_dict(self) -> dict[str, object]:
        return {"error": {"codigo": self.codigo, "mensaje": self.mensaje, "detalle": self.detalle}}


class ArchivoVacio(ErrorAplicacion):
    codigo = "ARCHIVO_VACIO"


class ArchivoCorrupto(ErrorAplicacion):
    codigo = "ARCHIVO_CORRUPTO"


class FormatoNoSoportado(ErrorAplicacion):
    codigo = "FORMATO_NO_SOPORTADO"
    estado_http = 415


class ArchivoNoGuardado(ErrorAplicacion):
    """Se leyó bien, pero no se pudo poner en su sitio dentro de la sesión (el disco)."""

    codigo = "ARCHIVO_NO_GUARDADO"
    estado_http = 500


class ArchivoDemasiadoGrande(ErrorAplicacion):
    codigo = "ARCHIVO_DEMASIADO_GRANDE"
    estado_http = 413


class ExportacionDemasiadoGrande(ErrorAplicacion):
    """La descarga del registro de actividad pasaría del tope de filas."""

    codigo = "EXPORTACION_DEMASIADO_GRANDE"
    estado_http = 413


class HojaInexistente(ErrorAplicacion):
    codigo = "HOJA_INEXISTENTE"


class ColumnaInexistente(ErrorAplicacion):
    codigo = "COLUMNA_INEXISTENTE"


class ColumnaSinDatos(ErrorAplicacion):
    codigo = "COLUMNA_SIN_DATOS"


class ConfiguracionInvalida(ErrorAplicacion):
    codigo = "CONFIGURACION_INVALIDA"


class DemasiadasCeldas(ConfiguracionInvalida):
    """Una copia con openpyxl de más celdas que ``ajustes.max_celdas_formato``.

    Es una ``ConfiguracionInvalida`` (400) con su propio código, para que la
    interfaz pueda ofrecer la salida alternativa (en Limpiar, sólo los datos).
    """

    codigo = "DEMASIADAS_CELDAS"


class DecisionNoValida(ErrorAplicacion):
    """Una decisión a mano sobre un cruce que no se puede aplicar a sus filas."""

    codigo = "DECISION_NO_VALIDA"


class ParejaOcupada(ErrorAplicacion):
    """En uno a uno, dos filas de A con la misma fila de B."""

    codigo = "PAREJA_OCUPADA"


class DemasiadasFilas(ErrorAplicacion):
    codigo = "DEMASIADAS_FILAS"


class HojaDemasiadoGrande(ErrorAplicacion):
    """La hoja de un .xlsx llega tan lejos (la última fila y la última columna con
    algo) que leerla agotaría la memoria: ``ajustes.max_area_hoja_excel``."""

    codigo = "HOJA_DEMASIADO_GRANDE"


class DemasiadasColumnas(ErrorAplicacion):
    """El archivo tiene más columnas que ``ajustes.max_columnas_archivo``.

    También una cabecera de CSV que no cabe entera en la muestra que se lee para
    detectar el formato: ningún archivo real tiene una primera fila tan larga.
    """

    codigo = "DEMASIADAS_COLUMNAS"


class DemasiadasSesiones(ErrorAplicacion):
    """El servidor ya tiene abiertas todas las sesiones que admite (entre todos)."""

    codigo = "DEMASIADAS_SESIONES"
    estado_http = 503


class DemasiadasSesionesPropias(DemasiadasSesiones):
    """La persona ya tiene abiertas todas las sesiones que admite cada una.

    Es suyo, no del servidor: 429 y no 503, y otro código para que el registro y la
    interfaz no digan que el servidor está lleno.
    """

    codigo = "DEMASIADAS_SESIONES_PROPIAS"
    estado_http = 429


class SesionNoEncontrada(ErrorAplicacion):
    codigo = "SESION_NO_ENCONTRADA"
    estado_http = 404


class RecursoNoEncontrado(ErrorAplicacion):
    codigo = "RECURSO_NO_ENCONTRADO"
    estado_http = 404


class ResultadoCaducado(ErrorAplicacion):
    """Los archivos cambiaron después de calcular el resultado."""

    codigo = "RESULTADO_CADUCADO"
    estado_http = 409


class TareaNoTerminada(ErrorAplicacion):
    codigo = "CRUCE_EN_CURSO"
    estado_http = 409


class ConsolidacionEnCurso(ErrorAplicacion):
    """Otra operación sobre el base de Consolidar está en curso.

    Cubre las cinco que ponen su marca (aplicar, deshacer, cargar otro base, cambiar su
    hoja y calcular el informe) cuando llega otra a la vez, quitar un devuelto con
    cualquiera de ellas en curso y subir uno durante un deshacer, la carga de otro base
    o un cambio de hoja. También la descarga del base, si se pide la huella a mitad.
    """

    codigo = "CONSOLIDACION_EN_CURSO"
    estado_http = 409


class TareaCancelada(ErrorAplicacion):
    """La persona pidió parar la tarea; no es una falla."""

    codigo = "TAREA_CANCELADA"
    estado_http = 409


class CredencialesIncorrectas(ErrorAplicacion):
    """Usuario o contraseña que no valen; el mensaje no dice cuál."""

    codigo = "CREDENCIALES_INCORRECTAS"
    estado_http = 401

    # El nombre normalizado si la cuenta existe, o vacío. Sólo para el registro de
    # actividad (no viaja al cliente: ``como_dict`` no lo incluye). Lo pone quien
    # ya consultó la cuenta, sin gastar una consulta más.
    usuario_existente: str = ""


class CuentaBloqueada(ErrorAplicacion):
    """Demasiados intentos fallidos seguidos."""

    codigo = "CUENTA_BLOQUEADA"
    estado_http = 403

    # Como en ``CredencialesIncorrectas``: sólo para el registro de actividad.
    usuario_existente: str = ""
    minutos: int = 0
    # Si el bloqueo lo acaba de poner este intento (sólo ése se apunta).
    bloquea_ahora: bool = False
    # Si la contraseña sí se evaluó (el bloqueo lo puso otra petición mientras se
    # calculaba scrypt), el motivo con que apuntar ese intento fallido; vacío si se
    # rechazó antes de evaluarla, con el bloqueo ya puesto (eso no se apunta).
    motivo_fallo: str = ""


class DemasiadosIntentos(ErrorAplicacion):
    """Demasiados intentos fallidos desde un mismo equipo, con cualquier nombre.

    No es ``CuentaBloqueada``: bloquea al equipo para todos los nombres y no dice
    nada de ninguna cuenta (ni si existe). 429, como lo que es: demasiadas peticiones.
    """

    codigo = "DEMASIADOS_INTENTOS"
    estado_http = 429

    # Como en ``CuentaBloqueada``: sólo para el registro de actividad.
    usuario_existente: str = ""
    minutos: int = 0
    bloquea_ahora: bool = False
    motivo_fallo: str = ""
    # El mismo intento que bloqueó al equipo bloqueó también ese nombre en él: hay que
    # apuntar los dos bloqueos, cada uno con sus minutos.
    minutos_cuenta: int = 0


class UsuarioYaExiste(ErrorAplicacion):
    """Ya hay un usuario con ese nombre."""

    codigo = "USUARIO_YA_EXISTE"
    estado_http = 409


class UltimoAdministrador(ErrorAplicacion):
    """La operación dejaría la aplicación sin administradores activos."""

    codigo = "ULTIMO_ADMINISTRADOR"
    estado_http = 409


class ContrasenaNoValida(ErrorAplicacion):
    """La contraseña incumple una regla; el mensaje dice cuál."""

    codigo = "CONTRASENA_NO_VALIDA"
    estado_http = 422


class UsuarioNoValido(ErrorAplicacion):
    """El usuario, el nombre o el papel incumplen las reglas."""

    codigo = "USUARIO_NO_VALIDO"
    estado_http = 422


class NoAutenticado(ErrorAplicacion):
    """Falta la entrada, o caducó."""

    codigo = "NO_AUTENTICADO"
    estado_http = 401


class CambioDeContrasenaPendiente(ErrorAplicacion):
    """Hay que cambiar la contraseña antes de seguir."""

    codigo = "CAMBIO_DE_CONTRASENA_PENDIENTE"
    estado_http = 403


class AccesoDenegado(ErrorAplicacion):
    """La persona no tiene permiso para esta operación."""

    codigo = "ACCESO_DENEGADO"
    estado_http = 403


class OrigenNoPermitido(ErrorAplicacion):
    """La petición viene de otro sitio web."""

    codigo = "ORIGEN_NO_PERMITIDO"
    estado_http = 403


class SinAdministrador(ErrorAplicacion):
    """No hay ningún administrador activo: nadie podría gobernar la aplicación."""

    codigo = "SIN_ADMINISTRADOR"
    estado_http = 503


class ServidorOcupado(ErrorAplicacion):
    """La base de usuarios no respondió a tiempo; basta con reintentar."""

    codigo = "SERVIDOR_OCUPADO"
    estado_http = 503


class ConexionNoSegura(ErrorAplicacion):
    """Se intentó entrar por http:// con la cookie segura: el navegador la tiraría."""

    codigo = "CONEXION_NO_SEGURA"
    estado_http = 403


class BaseDeOtraVersion(ErrorAplicacion):
    """La base de usuarios la escribió una versión más nueva: no se sabe leerla."""

    codigo = "BASE_DE_OTRA_VERSION"
    estado_http = 503

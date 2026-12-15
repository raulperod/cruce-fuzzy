"""Esquemas de las reglas de validación de datos que se escriben en el Excel.

Sólo llevan nombres de columnas, opciones y textos de aviso, nunca datos del
archivo. Es el servidor quien decide qué regla es válida (regla de seguridad 6).
"""

from __future__ import annotations

import datetime as dt
import math
import re
from collections.abc import Callable
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    Field,
    SecretStr,
    TypeAdapter,
    ValidationError,
    ValidationInfo,
    ValidatorFunctionWrapHandler,
    WrapValidator,
    model_validator,
)

from config import ajustes
from errores import ConfiguracionInvalida
from modelos.comunes import NombreColumna

OperadorValor = Literal[
    "entre", "mayor_que", "menor_que", "mayor_o_igual", "menor_o_igual", "igual_a"
]
TipoValor = Literal["lista", "entero", "decimal", "fecha", "hora"]
# Las 18 tramas de Excel, con nombre propio (su ``patternType``, en
# ``servicios.reglas_validacion.TRAMAS_EXCEL``). La pendiente admite además «ninguna».
Trama = Literal[
    "solida",
    "gris_75",
    "gris_50",
    "gris_25",
    "gris_12",
    "gris_6",
    "horizontal_gruesa",
    "vertical_gruesa",
    "diagonal_baja_gruesa",
    "diagonal_sube_gruesa",
    "cuadricula_gruesa",
    "enrejado_grueso",
    "horizontal_fina",
    "vertical_fina",
    "diagonal_baja_fina",
    "diagonal_sube_fina",
    "cuadricula_fina",
    "enrejado_fino",
]
TramaPendiente = Literal["ninguna", Trama]

_PATRON_COLOR = r"^#[0-9A-Fa-f]{6}$"
_PATRON_FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_PATRON_HORA = re.compile(r"^\d{2}:\d{2}$")
_PATRON_ENTERO = re.compile(r"^-?\d+$")
# Día cero de los números de serie de Excel (el que cuenta bien desde marzo de 1900).
_ORIGEN_EXCEL = dt.date(1899, 12, 30)
# Excel no guarda fechas anteriores (su número de serie sería negativo).
_PRIMERA_FECHA_EXCEL = dt.date(1900, 1, 1)


class _FueraDeExcel(ValueError):
    """Una fecha bien escrita pero que Excel no puede guardar."""


_EJEMPLO_POR_TIPO = {
    "entero": "un número entero, como 25",
    "decimal": "un número, como 2.5",
    "fecha": "una fecha con el formato AAAA-MM-DD, como 2026-01-31",
    "hora": "una hora con el formato HH:MM, como 18:30",
}


def _interpretar(texto: str, tipo: str) -> float:
    """Convierte el texto de un límite en el número que Excel guarda.

    Fecha: número de serie (días desde 1899-12-30). Hora: fracción del día.
    Lanza `ValueError` con un mensaje en español si el texto no es del tipo.
    """
    texto = texto.strip()
    try:
        if tipo == "entero" and _PATRON_ENTERO.match(texto):
            return float(int(texto))
        if tipo == "decimal":
            numero = float(texto)
            if math.isfinite(numero):
                return numero
        if tipo == "fecha" and _PATRON_FECHA.match(texto):
            fecha = dt.date.fromisoformat(texto)
            if not _PRIMERA_FECHA_EXCEL <= fecha <= dt.date.max:
                raise _FueraDeExcel(
                    f"«{texto}» no es válido: Excel sólo admite fechas entre "
                    "1900-01-01 y 9999-12-31."
                )
            return float((fecha - _ORIGEN_EXCEL).days)
        if tipo == "hora" and _PATRON_HORA.match(texto):
            hora = dt.time.fromisoformat(texto)
            return (hora.hour * 60 + hora.minute) / 1440
    except _FueraDeExcel:
        raise
    except ValueError:
        pass
    raise ValueError(f"«{texto}» no es válido: se esperaba {_EJEMPLO_POR_TIPO[tipo]}.")


# Lo que no cabe en el XML de un .xlsx: los caracteres de control salvo el tabulador y
# los saltos de línea (pegar desde Word mete «\x0b» por un salto de línea), los
# sustitutos sueltos de UTF-16 y los dos «no caracteres» del final del plano básico.
_NO_ADMITE_EXCEL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]")


def _comprobar_texto_excel(maximo: int) -> Callable[[str, ValidationInfo], str]:
    """El validador de ``TextoExcel``: que el texto quepa en un .xlsx y en Excel.

    Revisión de seguridad del 7-11-2026: un carácter de control en una opción de
    lista hacía fallar la tarea con un error interno de openpyxl, cuyo mensaje (con la
    opción entera) llegaba al registro del servidor; en un mensaje o en el valor de una
    condición dejaba un XML que Excel pide reparar. Y la longitud: ``max_length`` cuenta
    caracteres de Python, pero Excel cuenta en UTF-16, donde un emoji son dos. Los
    mensajes de error nombran el campo y nunca repiten el texto.
    """

    def comprobar(valor: str, info: ValidationInfo) -> str:
        nombre, femenino = _CAMPOS.get(info.field_name or "", ("un texto de la regla", False))
        if _NO_ADMITE_EXCEL.search(valor):
            raise ValueError(
                f"{nombre[0].upper()}{nombre[1:]} lleva un carácter invisible que Excel no "
                "admite (suele colarse al pegar texto desde otro programa). Bórrelo y "
                "escríbalo de nuevo a mano."
            )
        if len(valor.encode("utf-16-le")) // 2 > maximo:
            raise ValueError(
                f"{nombre[0].upper()}{nombre[1:]} es demasiado "
                f"{'larga' if femenino else 'largo'} para Excel: como máximo {maximo} "
                "caracteres (algunos símbolos, como los emojis, cuentan por dos)."
            )
        return valor

    return comprobar


def TextoExcel(maximo: int, minimo: int = 0) -> Any:  # noqa: N802 (es un tipo)
    """Un texto de las reglas que va al .xlsx: con su tope en caracteres de Python
    (para el esquema y el mensaje de siempre) y, además, el de Excel."""
    return Annotated[
        str,
        Field(min_length=minimo, max_length=maximo),
        AfterValidator(_comprobar_texto_excel(maximo)),
    ]


class Presentacion(BaseModel):
    """Avisos, colores y tramas con que Excel muestra la regla. Los colores de error
    y de bloqueo son el fondo; su trama, por defecto, sólida (lo de siempre). La marca
    de pendiente pinta la celda mientras está vacía, y por defecto no se pone."""

    titulo_error: TextoExcel(32) = ""  # type: ignore[valid-type]
    mensaje_error: TextoExcel(225) = ""  # type: ignore[valid-type]
    titulo_ayuda: TextoExcel(32) = ""  # type: ignore[valid-type]
    mensaje_ayuda: TextoExcel(255) = ""  # type: ignore[valid-type]
    color_bloqueada: str = Field(default="#D9D9D9", pattern=_PATRON_COLOR)
    color_error: str = Field(default="#FF9999", pattern=_PATRON_COLOR)
    trama_error: Trama = "solida"
    color_trama_error: str = Field(default="#C00000", pattern=_PATRON_COLOR)
    trama_bloqueada: Trama = "solida"
    color_trama_bloqueada: str = Field(default="#7F7F7F", pattern=_PATRON_COLOR)
    trama_pendiente: TramaPendiente = "ninguna"
    color_trama_pendiente: str = Field(default="#A6A6A6", pattern=_PATRON_COLOR)
    color_pendiente: str = Field(default="#FFFFFF", pattern=_PATRON_COLOR)


class ReglaValores(BaseModel):
    clase: Literal["valores"]
    columna: NombreColumna
    tipo: TipoValor
    valores: list[TextoExcel(255, minimo=1)] | None = Field(  # type: ignore[valid-type]
        default=None, max_length=ajustes.max_valores_lista
    )
    operador: OperadorValor | None = None
    valor_1: TextoExcel(255) | None = None  # type: ignore[valid-type]
    valor_2: TextoExcel(255) | None = None  # type: ignore[valid-type]
    presentacion: Presentacion = Presentacion()

    @model_validator(mode="after")
    def _comprobar(self) -> Self:
        if self.tipo == "lista":
            if not self.valores:
                raise ValueError("Una lista necesita al menos una opción.")
            if len(set(self.valores)) != len(self.valores):
                raise ValueError("La lista tiene opciones repetidas.")
            if self.operador or self.valor_1 is not None or self.valor_2 is not None:
                raise ValueError("Una lista no lleva operador ni límites.")
            return self
        if self.valores is not None:
            raise ValueError("Las opciones de lista sólo valen para el tipo «lista».")
        if self.operador is None or not self.valor_1:
            raise ValueError("Falta indicar la condición y el valor de la regla.")
        if self.operador == "entre":
            if not self.valor_2:
                raise ValueError("Para «entre» hacen falta el valor mínimo y el máximo.")
        elif self.valor_2 is not None:
            raise ValueError("El segundo valor sólo se usa con «entre».")
        minimo = _interpretar(self.valor_1, self.tipo)
        if self.valor_2 is not None:
            maximo = _interpretar(self.valor_2, self.tipo)
            if minimo > maximo:
                raise ValueError("El valor mínimo no puede ser mayor que el máximo.")
        return self

    def limites_excel(self) -> tuple[float, float | None]:
        """Los límites como los guarda Excel: fecha en número de serie, hora en fracción."""
        if self.tipo == "lista" or self.valor_1 is None:
            raise ValueError("Una lista no tiene límites numéricos.")
        segundo = _interpretar(self.valor_2, self.tipo) if self.valor_2 is not None else None
        return _interpretar(self.valor_1, self.tipo), segundo


class Condicion(BaseModel):
    columna: NombreColumna
    operador: Literal["igual_a", "distinto_de", "vacia", "no_vacia"]
    valor: TextoExcel(255) | None = None  # type: ignore[valid-type]

    @model_validator(mode="after")
    def _comprobar(self) -> Self:
        pide_valor = self.operador in ("igual_a", "distinto_de")
        if pide_valor and self.valor is None:
            raise ValueError("Esta condición necesita un valor con el que comparar.")
        if not pide_valor and self.valor is not None:
            raise ValueError("Esta condición no lleva valor.")
        return self


class ReglaDependencia(BaseModel):
    clase: Literal["dependencia"]
    columna: NombreColumna
    efecto: Literal["solo_si", "no_si", "obligatoria_si"]
    condiciones: list[Condicion] = Field(min_length=1, max_length=ajustes.max_condiciones_regla)
    combinar: Literal["todas", "alguna"] = "todas"
    presentacion: Presentacion = Presentacion()


Regla = Annotated[ReglaValores | ReglaDependencia, Field(discriminator="clase")]


class OpcionesReglas(BaseModel):
    reglas: list[Regla] = Field(min_length=1, max_length=ajustes.max_reglas_validacion)
    columnas_captura: list[NombreColumna] = Field(default_factory=list, max_length=500)
    proteger: bool = False
    contrasena: SecretStr | None = None

    @model_validator(mode="after")
    def _comprobar(self) -> Self:
        if self.contrasena is not None and not 1 <= len(self.contrasena.get_secret_value()) <= 255:
            raise ValueError("La contraseña debe tener entre 1 y 255 caracteres.")
        if self.proteger and self.contrasena is None:
            raise ValueError("Para proteger la hoja hay que escribir una contraseña.")
        if not self.proteger and self.contrasena is not None:
            raise ValueError("Se escribió una contraseña pero no se pidió proteger la hoja.")
        return self


# Cómo se llama cada campo de las reglas ante quien las escribe, y si es femenino
# (para concordar «demasiado larga»). Se busca por el último nombre de la ubicación
# del error; nunca por el valor recibido.
_CAMPOS: dict[str, tuple[str, bool]] = {
    "columna": ("la columna", True),
    "tipo": ("el tipo de dato", False),
    "valores": ("las opciones de la lista", True),
    "operador": ("el operador", False),
    "valor_1": ("el primer valor", False),
    "valor_2": ("el segundo valor", False),
    "efecto": ("el efecto", False),
    "condiciones": ("las condiciones", True),
    "combinar": ("cómo se combinan las condiciones", False),
    "valor": ("el valor de la condición", False),
    "titulo_error": ("el título del error", False),
    "mensaje_error": ("el mensaje de error", False),
    "titulo_ayuda": ("el título de la ayuda", False),
    "mensaje_ayuda": ("el mensaje de ayuda", False),
    "color_bloqueada": ("el color de la celda bloqueada", False),
    "color_error": ("el color de la celda con error", False),
    "trama_error": ("la trama de la celda con error", True),
    "color_trama_error": ("el color de la trama de la celda con error", False),
    "trama_bloqueada": ("la trama de la celda bloqueada", True),
    "color_trama_bloqueada": ("el color de la trama de la celda bloqueada", False),
    "trama_pendiente": ("la trama del campo pendiente", True),
    "color_trama_pendiente": ("el color de la trama del campo pendiente", False),
    "color_pendiente": ("el color del campo pendiente", False),
    "columnas_captura": ("las columnas de captura", True),
    "proteger": ("la casilla de proteger", False),
    "contrasena": ("la contraseña", True),
}

# Motivos de los errores que no escribe un validador propio (los del tipo o los
# límites del esquema), en español y sin el valor recibido. ``{campo}`` es el
# nombre del campo con su artículo; ``{larga}`` concuerda con su género.
_MOTIVOS_GENERICOS = {
    "missing": "Falta {campo}.",
    "string_too_short": "Falta {campo}.",
    "string_too_long": "{Campo} es demasiado {larga}: como máximo {max_length} caracteres.",
    "too_long": "Hay demasiados elementos en {campo}: como máximo {max_length}.",
    "string_pattern_mismatch": ("{Campo} no es válido: se esperaba un código como #FF9999."),
    "literal_error": "{Campo} no es {valido}. Elija una de las opciones de la lista.",
    "union_tag_invalid": "{Campo} no es {valido}. Elija una de las opciones de la lista.",
    # Un sustituto suelto de UTF-16: pydantic lo rechaza antes que `TextoExcel`.
    "string_unicode": (
        "{Campo} lleva un carácter invisible que Excel no admite (suele colarse al pegar "
        "texto desde otro programa). Bórrelo y escríbalo de nuevo a mano."
    ),
}
_MOTIVOS_SIN_CAMPO = {
    "missing": "Falta un dato obligatorio.",
    "string_too_short": "Falta un texto obligatorio.",
    "string_too_long": "Un texto es demasiado largo: como máximo {max_length} caracteres.",
    "too_long": "Hay demasiados elementos: como máximo {max_length}.",
    "string_pattern_mismatch": "Un color no es válido: se esperaba un código como #FF9999.",
    "literal_error": "Una de las opciones elegidas no es válida.",
    "union_tag_invalid": "Una de las opciones elegidas no es válida.",
}


def _campo_de(ubicacion: tuple[Any, ...]) -> tuple[str, bool] | None:
    """El nombre en español del campo donde falló, según la ubicación del error."""
    for elemento in reversed(ubicacion):
        if isinstance(elemento, str):
            return _CAMPOS.get(elemento)
    return None


def _motivo(fallo: Any) -> str:
    """El texto en español de un error de pydantic. Nunca usa ``input``: en la
    petición viaja la contraseña de protección."""
    tipo = fallo.get("type", "")
    if tipo == "value_error":
        return str(fallo.get("msg", "")).removeprefix("Value error, ")
    ubicacion = tuple(fallo.get("loc", ()))
    if tipo == "too_short":
        return {
            ("reglas",): "Añada al menos una regla.",
        }.get(ubicacion, "Falta al menos un elemento.")
    campo = _campo_de(ubicacion)
    if campo is None:
        plantilla = _MOTIVOS_SIN_CAMPO.get(tipo)
        if plantilla is None:
            return "Las reglas tienen un dato incorrecto o incompleto."
        datos: dict[str, Any] = {}
    else:
        nombre, femenino = campo
        plantilla = _MOTIVOS_GENERICOS.get(tipo, "{Campo} no tiene el formato esperado.")
        datos = {
            "campo": nombre,
            "Campo": nombre[0].upper() + nombre[1:],
            "larga": "larga" if femenino else "largo",
            "valido": "válida" if femenino else "válido",
        }
    try:
        return plantilla.format(**datos, **(fallo.get("ctx") or {}))
    except (KeyError, IndexError):
        return plantilla.split(":")[0].format(**datos) + "."


def _columna_de(datos: Any, ubicacion: tuple[Any, ...]) -> str | None:
    """La columna de la regla donde está el error, leída de lo recibido."""
    if len(ubicacion) < 2 or ubicacion[0] != "reglas" or not isinstance(ubicacion[1], int):
        return None
    if not isinstance(datos, dict) or not isinstance(datos.get("reglas"), list):
        return None
    reglas = datos["reglas"]
    if not 0 <= ubicacion[1] < len(reglas) or not isinstance(reglas[ubicacion[1]], dict):
        return None
    columna = reglas[ubicacion[1]].get("columna")
    return columna[:300] if isinstance(columna, str) and columna else None


def _convertir_fallos(datos: Any, validar: Callable[[Any], Any]) -> Any:
    """Convierte el error de validación de las reglas en ``ConfiguracionInvalida``.

    El 422 genérico de ``main.py`` sólo dice «datos incorrectos»; aquí se da el
    motivo del primer error, que los validadores ya escriben en español, con la
    columna de la regla delante. ``ConfiguracionInvalida`` no es ``ValueError``,
    así que pydantic no la envuelve y llega tal cual al manejador de la aplicación.
    """
    try:
        return validar(datos)
    except ValidationError as error:
        fallo = error.errors(include_url=False, include_input=False)[0]
        motivo = _motivo(fallo)
        columna = _columna_de(datos, tuple(fallo.get("loc", ())))
        if columna is not None:
            motivo = f'Columna "{columna}": {motivo}'
        raise ConfiguracionInvalida(motivo) from None


def _validar_peticion(datos: Any, validar: ValidatorFunctionWrapHandler) -> Any:
    """El validador de ``OpcionesReglasPeticion``: véase ``_convertir_fallos``."""
    return _convertir_fallos(datos, validar)


# Las opciones tal como llegan en una petición: el mismo esquema (y la misma
# documentación de la API), pero un error sale como 400 ``CONFIGURACION_INVALIDA``
# con su motivo en español en vez del 422 genérico.
OpcionesReglasPeticion = Annotated[OpcionesReglas, WrapValidator(_validar_peticion)]


_adaptador_opciones = TypeAdapter(OpcionesReglas)


def validar_opciones_reglas(datos: Any) -> OpcionesReglas:
    """Valida unas reglas ya recibidas (un diccionario) con el mismo camino que
    ``OpcionesReglasPeticion``: un error sale como ``ConfiguracionInvalida`` con su
    motivo en español y sin el valor recibido.

    Para quien las recibe dentro de otra petición (Separar) y no quiere que el
    error de las reglas tape el de los demás campos: se llama cuando el resto ya
    es válido.
    """
    opciones: OpcionesReglas = _convertir_fallos(datos, _adaptador_opciones.validate_python)
    return opciones


class RespuestaColumnasReglas(BaseModel):
    columnas: list[str]
    filas: int
    # Un .csv o un .xls se entrega como .xlsx de datos, sin formato original.
    sale_sin_formato: bool


class RespuestaRevisarReglas(BaseModel):
    reglas: int
    columnas_con_reglas: int
    # Validaciones de datos previas del libro que las nuevas reemplazan.
    sustituidas: int
    avisos: list[str]

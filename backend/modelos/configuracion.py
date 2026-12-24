"""Formato del archivo de configuración guardada.

Es la única autoridad sobre qué es un archivo válido: la interfaz lo arma al
guardar, pero al cargarlo lo decide el servidor (regla de seguridad 6). Sólo
lleva nombres de columnas y opciones, nunca datos ni nombres de archivo.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Literal, Self, get_args

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from config import ajustes
from errores import ErrorAplicacion
from modelos.comunes import NombreColumna
from modelos.consolidacion import OpcionesClaveEntrada, ParejaEntrada
from modelos.cruce import Algoritmo, OpcionesNormalizacionEntrada, OtroDato
from modelos.reglas import Regla
from modelos.revision import ColumnaRevisionEntrada, ComparacionEntrada
from servicios.cruce_varios import columna_repetida
from servicios.depuracion import ReglaConservar
from servicios.revision_archivo import validar

Tarea = Literal[
    "cruce",
    "consolidar",
    "separar",
    "duplicados",
    "comparar",
    "limpiar",
    "reglas",
    "revisar",
]
# `NombreColumna` vive en `comunes` (se re-exporta aquí: otros módulos lo importan de este).
# `MayusculasLimpieza` la usan este módulo y `modelos/limpieza.py`, que importa de aquí
# (también `NombreColumna`): si viviera en `limpieza.py`, cada uno importaría del otro.
MayusculasLimpieza = Literal["sin_cambio", "mayusculas", "minusculas", "titulo"]


def _dentro_de_otra_frase(error: ErrorAplicacion) -> ValueError:
    """El mensaje sale entre paréntesis: «(revisar: la columna…)»."""
    mensaje = error.mensaje.rstrip(".")
    return ValueError(mensaje[0].lower() + mensaje[1:])


class NormalizacionGuardada(OpcionesNormalizacionEntrada):
    """La limpieza de una configuración, con sus abreviaturas ya comprobadas."""

    @model_validator(mode="after")
    def _abreviaturas_que_valen(self) -> Self:
        try:
            self.a_normalizar()
        except ErrorAplicacion as error:
            raise _dentro_de_otra_frase(error) from error
        return self


class ConfiguracionCruce(BaseModel):
    columna_a: NombreColumna
    columna_b: NombreColumna
    # Uno guardado antes de que se compararan varios datos no los lleva.
    unir_a: list[NombreColumna] = Field(default_factory=list, max_length=3)
    unir_b: list[NombreColumna] = Field(default_factory=list, max_length=3)
    otros_datos: list[OtroDato] = Field(default_factory=list, max_length=3)
    # Las dos o ninguna; un archivo guardado antes de que existieran no las lleva.
    columna_exacta_a: NombreColumna | None = None
    columna_exacta_b: NombreColumna | None = None
    umbral: int = Field(ge=0, le=100)
    algoritmo: Algoritmo
    normalizacion: NormalizacionGuardada = Field(default_factory=NormalizacionGuardada)
    permitir_multiples: bool = True
    salida_a: list[NombreColumna] = Field(default_factory=list, max_length=500)
    salida_b: list[NombreColumna] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def _exacta_en_los_dos(self) -> Self:
        if (self.columna_exacta_a is None) != (self.columna_exacta_b is None):
            raise ValueError("la columna que debe coincidir exacta va en los dos archivos")
        return self

    @model_validator(mode="after")
    def _una_columna_una_vez(self) -> Self:
        for principal, unidas, otras, exacta in (
            (
                self.columna_a,
                self.unir_a,
                [c for otro in self.otros_datos for c in otro.columnas_a],
                self.columna_exacta_a,
            ),
            (
                self.columna_b,
                self.unir_b,
                [c for otro in self.otros_datos for c in otro.columnas_b],
                self.columna_exacta_b,
            ),
        ):
            repetida = columna_repetida([principal, *unidas, *otras], exacta)
            if repetida is not None:
                raise ValueError(f"la columna «{repetida}» está elegida dos veces")
        return self


class ConfiguracionConsolidar(BaseModel):
    columna_clave_base: NombreColumna
    columna_clave_aportacion: NombreColumna
    opciones_clave: OpcionesClaveEntrada = Field(default_factory=OpcionesClaveEntrada)
    parejas: list[ParejaEntrada] = Field(min_length=1, max_length=200)
    permitir_borrado: bool = False
    aplicar_a_clave_repetida_base: bool = False


class ConfiguracionReglas(BaseModel):
    """Las reglas de captura guardadas. Sin contraseña, y `extra="forbid"` para que
    un archivo que la lleve se rechace en vez de aceptarla o ignorarla en silencio."""

    model_config = ConfigDict(extra="forbid")

    reglas: list[Regla] = Field(min_length=1, max_length=ajustes.max_reglas_validacion)
    columnas_captura: list[NombreColumna] = Field(default_factory=list, max_length=500)
    proteger: bool = False

    def columnas_nombradas(self) -> list[str]:
        """Las columnas que aparecen en las reglas, sus condiciones y las de captura,
        sin repetir y en orden de aparición."""
        vistas: dict[str, None] = {}
        for regla in self.reglas:
            vistas.setdefault(regla.columna)
            if regla.clase == "dependencia":
                for condicion in regla.condiciones:
                    vistas.setdefault(condicion.columna)
        for columna in self.columnas_captura:
            vistas.setdefault(columna)
        return list(vistas)


class ConfiguracionSeparar(BaseModel):
    columnas: list[NombreColumna] = Field(min_length=1, max_length=2)
    reglas: ConfiguracionReglas | None = None

    @model_validator(mode="after")
    def _distintas(self) -> Self:
        if len(set(self.columnas)) != len(self.columnas):
            raise ValueError("las columnas deben ser distintas")
        return self


class ConfiguracionDuplicados(BaseModel):
    columna: NombreColumna
    columna_exacta: NombreColumna | None = None
    umbral: int = Field(ge=ajustes.umbral_minimo_duplicados, le=100)
    algoritmo: Algoritmo
    normalizacion: NormalizacionGuardada = Field(default_factory=NormalizacionGuardada)
    # Qué fila se conserva en cada grupo; las decisiones a mano no se guardan.
    regla: ReglaConservar = "completa"
    columna_fecha: NombreColumna | None = None

    @model_validator(mode="after")
    def _con_su_columna(self) -> Self:
        if self.regla == "reciente" and self.columna_fecha is None:
            raise ValueError("la regla «la más reciente» necesita una columna de fecha")
        return self


class ConfiguracionComparar(BaseModel):
    columna_clave_original: NombreColumna
    columna_clave_nueva: NombreColumna
    opciones_clave: OpcionesClaveEntrada = Field(default_factory=OpcionesClaveEntrada)
    # Las excluidas y no las incluidas: una columna nueva el mes siguiente se
    # compara sin tener que tocar la configuración.
    columnas_excluidas: list[NombreColumna] = Field(default_factory=list, max_length=500)


class ColumnaConfigLimpiar(BaseModel):
    nombre: NombreColumna
    espacios: bool
    mayusculas: MayusculasLimpieza
    quitar_acentos: bool
    conservar_enie: bool


class ConfiguracionLimpiar(BaseModel):
    columnas: list[ColumnaConfigLimpiar] = Field(
        min_length=1, max_length=ajustes.max_columnas_limpieza
    )

    @model_validator(mode="after")
    def _sin_repetir(self) -> Self:
        vistas: set[str] = set()
        for columna in self.columnas:
            if columna.nombre in vistas:
                raise ValueError(f"la columna «{columna.nombre}» está repetida")
            vistas.add(columna.nombre)
        return self


class ConfiguracionRevisar(BaseModel):
    columnas: list[ColumnaRevisionEntrada] = Field(max_length=500)
    comparacion: ComparacionEntrada | None = None

    @model_validator(mode="after")
    def _se_puede_revisar(self) -> Self:
        """Lo mismo que al lanzar la revisión, salvo que las columnas existan."""
        columnas = [columna.a_revisar() for columna in self.columnas]
        comparacion = self.comparacion.a_comparar() if self.comparacion else None
        nombradas = [columna.nombre for columna in columnas]
        nombradas += comparacion.columnas() if comparacion else []
        try:
            validar(columnas, comparacion, nombradas)
        except ErrorAplicacion as error:
            raise _dentro_de_otra_frase(error) from error
        return self


class ArchivoConfiguracion(BaseModel):
    """El archivo entero. Lleva exactamente el objeto de su ``tarea``."""

    formato: Literal["crucefuzzy-configuracion"]
    # Estricto: una versión escrita como texto no se acepta como número.
    version: StrictInt = Field(ge=1)
    tarea: Tarea
    nombre: str | None = Field(default=None, min_length=1, max_length=120)
    guardada: dt.date | None = None
    cruce: ConfiguracionCruce | None = None
    consolidar: ConfiguracionConsolidar | None = None
    separar: ConfiguracionSeparar | None = None
    duplicados: ConfiguracionDuplicados | None = None
    comparar: ConfiguracionComparar | None = None
    limpiar: ConfiguracionLimpiar | None = None
    reglas: ConfiguracionReglas | None = None
    revisar: ConfiguracionRevisar | None = None

    @model_validator(mode="after")
    def _solo_su_tarea(self) -> Self:
        presentes = {nombre for nombre in get_args(Tarea) if getattr(self, nombre) is not None}
        if presentes != {self.tarea}:
            raise ValueError(f"debe llevar sólo la sección «{self.tarea}»")
        return self


# --- Petición y respuesta de «resolver» -----------------------------------------


class SolicitudResolver(BaseModel):
    """El contenido del archivo tal cual: se valida después con
    ``leer_configuracion`` para dar mensajes propios en vez del 422 genérico."""

    tarea_abierta: Tarea
    configuracion: dict[str, Any]


class ColumnaResuelta(BaseModel):
    campo: str
    indice: int | None
    guardada: str
    estado: Literal["encontrada", "sugerida", "ausente", "pendiente"]
    columna: str | None
    parecido: int | None


class RespuestaResolver(BaseModel):
    tarea: Tarea
    nombre: str | None
    opciones: dict[str, Any]
    columnas: list[ColumnaResuelta]

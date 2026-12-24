"""Configuraciones guardadas: leer el archivo y emparejar sus columnas con las
de los archivos nuevos.

No sabe nada de FastAPI: recibe el contenido ya leído y nombres de columnas.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import ValidationError
from rapidfuzz import fuzz, process

from config import ajustes
from errores import ConfiguracionInvalida
from modelos.configuracion import ArchivoConfiguracion, Tarea
from servicios.normalizacion import normalizar_texto

VERSION_CONFIGURACION = 1

_NOMBRE_TAREA: dict[str, str] = {
    "cruce": "Cruzar",
    "consolidar": "Consolidar",
    "separar": "Separar",
    "duplicados": "Encontrar duplicados",
    "comparar": "Comparar dos versiones",
    "limpiar": "Limpiar columnas",
    "reglas": "Reglas de captura",
    "revisar": "Revisar un archivo",
}


def leer_configuracion(datos: object, tarea_abierta: Tarea) -> ArchivoConfiguracion:
    """Valida el contenido de un archivo de configuración para la tarea abierta.

    Lo que más se da (no es una configuración, es de otra versión, es de otra
    tarea) se comprueba antes que el resto, para dar un mensaje concreto en
    vez del genérico de un valor no válido.
    """
    if not isinstance(datos, dict) or datos.get("formato") != "crucefuzzy-configuracion":
        raise ConfiguracionInvalida("Este archivo no es una configuración de CruceFuzzy.")
    version = datos.get("version")
    # «"2"» o «2.0» también son una versión más nueva: pydantic los convertiría.
    try:
        numero_version = float(version) if version is not None else None
    except (TypeError, ValueError):
        numero_version = None
    if numero_version is not None and numero_version > VERSION_CONFIGURACION:
        raise ConfiguracionInvalida(
            "Esta configuración se guardó con una versión más nueva de CruceFuzzy. "
            "Actualice la aplicación para usarla."
        )
    tarea = datos.get("tarea")
    if isinstance(tarea, str) and tarea in _NOMBRE_TAREA and tarea != tarea_abierta:
        raise ConfiguracionInvalida(
            f"Este archivo es una configuración de {_NOMBRE_TAREA[tarea]}, "
            f"no de {_NOMBRE_TAREA[tarea_abierta]}."
        )
    try:
        return ArchivoConfiguracion.model_validate(datos)
    except ValidationError as error:
        raise ConfiguracionInvalida(
            f"La configuración tiene un valor que no es válido ({_campo(error)})."
        ) from error


def _campo(error: ValidationError) -> str:
    """El primer campo que falló y por qué, en lenguaje llano: «cruce.umbral:
    debe ser como mucho 100». La persona que editó el archivo sabe así qué
    corregir sin leer un error técnico."""
    detalle = error.errors()[0]
    ubicacion = ".".join(str(parte) for parte in detalle.get("loc", ())) or "archivo"
    return f"{ubicacion}: {_motivo(detalle.get('type', ''), detalle.get('ctx') or {})}"


def _motivo(tipo: str, contexto: dict[str, Any]) -> str:
    if tipo == "missing":
        return "falta"
    if tipo in ("less_than_equal", "less_than"):
        return f"debe ser como mucho {contexto.get('le', contexto.get('lt'))}"
    if tipo in ("greater_than_equal", "greater_than"):
        return f"debe ser al menos {contexto.get('ge', contexto.get('gt'))}"
    if tipo == "string_too_long":
        return f"admite como mucho {contexto.get('max_length')} caracteres"
    if tipo == "string_too_short":
        return "no puede estar vacío"
    if tipo == "too_long":
        return f"admite como mucho {contexto.get('max_length')} elementos"
    if tipo == "too_short":
        return f"necesita al menos {contexto.get('min_length')}"
    if tipo == "literal_error":
        return "no es una de las opciones permitidas"
    if tipo == "value_error":
        # Los de los validadores del modelo ya vienen escritos en español.
        return str(contexto.get("error", "no es válido"))
    return "no tiene el formato esperado"


# --- Emparejar un nombre de columna -------------------------------------------

EstadoColumna = Literal["encontrada", "sugerida", "ausente", "pendiente"]


@dataclass(frozen=True)
class Resolucion:
    """Qué columna del archivo nuevo corresponde a una guardada.

    ``parecido`` (0-100) sólo acompaña a las sugeridas: dice cuánto se parece.
    """

    estado: EstadoColumna
    columna: str | None
    parecido: int | None


def forma_canonica(nombre: str) -> str:
    """El nombre sin lo que no lo distingue: mayúsculas, acentos, espacios de
    más y separadores (``_``, ``-``, ``.``). «Nombre_Completo» y «NOMBRE
    COMPLETO» son la misma columna."""
    return normalizar_texto(nombre.replace("_", " "))


def emparejar_columna(guardada: str, columnas: Sequence[str]) -> Resolucion:
    """Busca en ``columnas`` la que corresponde a ``guardada``.

    Primero por igualdad de forma canónica; si varias coinciden y ninguna está
    escrita igual, no se elige en silencio: se sugiere la primera. Después,
    por parecido con rapidfuzz, sólo si la mejor llega al umbral y le saca
    margen a la segunda. Son cabeceras (decenas), no filas.
    """
    forma = forma_canonica(guardada)
    formas = [forma_canonica(columna) for columna in columnas]
    # Un nombre hecho sólo de signos («%», «#») se queda vacío al normalizarlo:
    # todos esos parecerían la misma columna. Sólo vale el idéntico.
    if not forma:
        if guardada in columnas:
            return Resolucion("encontrada", guardada, None)
        return Resolucion("ausente", None, None)

    iguales = [columna for columna, otra in zip(columnas, formas, strict=True) if otra == forma]
    if guardada in iguales:
        return Resolucion("encontrada", guardada, None)
    if len(iguales) == 1:
        return Resolucion("encontrada", iguales[0], None)
    if iguales:
        return Resolucion("sugerida", iguales[0], 100)

    mejores = process.extract(forma, formas, scorer=fuzz.token_sort_ratio, limit=2)
    if not mejores:
        return Resolucion("ausente", None, None)
    _, puntuacion, indice = mejores[0]
    segunda = mejores[1][1] if len(mejores) > 1 else 0.0
    if (
        puntuacion >= ajustes.umbral_sugerencia_columna
        and puntuacion - segunda >= ajustes.margen_sugerencia_columna
    ):
        return Resolucion("sugerida", columnas[indice], round(puntuacion))
    return Resolucion("ausente", None, None)


# --- Resolver una configuración entera ----------------------------------------

Origen = Literal["a", "b", "base", "devueltos"]


@dataclass(frozen=True)
class CampoResuelto:
    """Un campo de la configuración y lo que se encontró para él.

    ``indice`` es la posición dentro de una lista (``salida_a``, ``parejas``,
    ``columnas``); ``None`` en los campos simples. Los nombres de ``campo``
    son fijos: la interfaz los usa para saber dónde aplicar cada resultado.
    """

    campo: str
    indice: int | None
    guardada: str
    resolucion: Resolucion


def _campos(configuracion: ArchivoConfiguracion) -> list[tuple[str, int | None, str, Origen]]:
    """Cada nombre guardado, con el campo al que pertenece y el archivo donde
    hay que buscarlo (especificación, 4.2)."""
    if configuracion.cruce is not None:
        cruce = configuracion.cruce
        # Las exactas, sólo si se guardaron: las dos o ninguna.
        exacta_a: list[tuple[str, int | None, str, Origen]] = []
        exacta_b: list[tuple[str, int | None, str, Origen]] = []
        if cruce.columna_exacta_a is not None and cruce.columna_exacta_b is not None:
            exacta_a = [("columna_exacta_a", None, cruce.columna_exacta_a, "a")]
            exacta_b = [("columna_exacta_b", None, cruce.columna_exacta_b, "b")]
        otros: dict[Origen, list[tuple[str, int | None, str, Origen]]] = {"a": [], "b": []}
        for numero, dato in enumerate(cruce.otros_datos):
            for i, nombre in enumerate(dato.columnas_a):
                otros["a"].append((f"otros_datos.{numero}.columnas_a", i, nombre, "a"))
            for i, nombre in enumerate(dato.columnas_b):
                otros["b"].append((f"otros_datos.{numero}.columnas_b", i, nombre, "b"))
        return [
            ("columna_a", None, cruce.columna_a, "a"),
            *[("unir_a", i, nombre, "a") for i, nombre in enumerate(cruce.unir_a)],
            *otros["a"],
            *exacta_a,
            *[("salida_a", i, nombre, "a") for i, nombre in enumerate(cruce.salida_a)],
            ("columna_b", None, cruce.columna_b, "b"),
            *[("unir_b", i, nombre, "b") for i, nombre in enumerate(cruce.unir_b)],
            *otros["b"],
            *exacta_b,
            *[("salida_b", i, nombre, "b") for i, nombre in enumerate(cruce.salida_b)],
        ]
    if configuracion.consolidar is not None:
        consolidar = configuracion.consolidar
        return [
            ("columna_clave_base", None, consolidar.columna_clave_base, "base"),
            *[
                ("parejas.destino", i, pareja.destino, "base")
                for i, pareja in enumerate(consolidar.parejas)
            ],
            ("columna_clave_aportacion", None, consolidar.columna_clave_aportacion, "devueltos"),
            *[
                ("parejas.origen", i, pareja.origen, "devueltos")
                for i, pareja in enumerate(consolidar.parejas)
            ],
        ]
    if configuracion.comparar is not None:
        # Las columnas excluidas no se emparejan por parecido: excluir una
        # equivocada ocultaría cambios. La interfaz las cruza por la forma.
        comparar = configuracion.comparar
        return [
            ("columna_clave_original", None, comparar.columna_clave_original, "a"),
            ("columna_clave_nueva", None, comparar.columna_clave_nueva, "b"),
        ]
    if configuracion.duplicados is not None:
        duplicados = configuracion.duplicados
        campos: list[tuple[str, int | None, str, Origen]] = [
            ("columna", None, duplicados.columna, "a")
        ]
        if duplicados.columna_exacta is not None:
            campos.append(("columna_exacta", None, duplicados.columna_exacta, "a"))
        if duplicados.regla == "reciente" and duplicados.columna_fecha is not None:
            campos.append(("columna_fecha", None, duplicados.columna_fecha, "a"))
        return campos
    if configuracion.limpiar is not None:
        return [
            ("columnas", i, columna.nombre, "a")
            for i, columna in enumerate(configuracion.limpiar.columnas)
        ]
    if configuracion.revisar is not None:
        revisar = configuracion.revisar
        guardadas = revisar.comparacion.model_dump(exclude_none=True) if revisar.comparacion else {}
        return [
            *[("columnas", i, columna.nombre, "a") for i, columna in enumerate(revisar.columnas)],
            *[(f"comparacion.{dato}", None, nombre, "a") for dato, nombre in guardadas.items()],
        ]
    if configuracion.reglas is not None:
        return [
            ("reglas.columnas", i, nombre, "a")
            for i, nombre in enumerate(configuracion.reglas.columnas_nombradas())
        ]
    assert configuracion.separar is not None
    separar = configuracion.separar
    campos_separar: list[tuple[str, int | None, str, Origen]] = [
        ("columnas", i, nombre, "base") for i, nombre in enumerate(separar.columnas)
    ]
    if separar.reglas is not None:
        campos_separar += [
            ("reglas.columnas", i, nombre, "base")
            for i, nombre in enumerate(separar.reglas.columnas_nombradas())
        ]
    return campos_separar


def resolver(
    configuracion: ArchivoConfiguracion,
    columnas_por_origen: Mapping[Origen, Sequence[str] | None],
) -> list[CampoResuelto]:
    """Empareja cada columna guardada con las del archivo donde le toca estar.

    Si ese archivo todavía no se ha subido, el campo queda ``pendiente``: la
    configuración se puede cargar antes que los archivos.
    """
    resultado = []
    for campo, indice, guardada, origen in _campos(configuracion):
        columnas = columnas_por_origen.get(origen)
        resolucion = (
            Resolucion("pendiente", None, None)
            if columnas is None
            else emparejar_columna(guardada, columnas)
        )
        resultado.append(CampoResuelto(campo, indice, guardada, resolucion))
    return resultado


def opciones_de(configuracion: ArchivoConfiguracion) -> dict[str, Any]:
    """Las opciones que no dependen de los archivos, listas para aplicar."""
    if configuracion.cruce is not None:
        return configuracion.cruce.model_dump(
            include={"umbral", "algoritmo", "normalizacion", "permitir_multiples"}
        ) | {"importancias": [dato.importancia for dato in configuracion.cruce.otros_datos]}
    if configuracion.consolidar is not None:
        return configuracion.consolidar.model_dump(
            include={"opciones_clave", "permitir_borrado", "aplicar_a_clave_repetida_base"}
        )
    if configuracion.comparar is not None:
        return configuracion.comparar.model_dump(include={"opciones_clave", "columnas_excluidas"})
    if configuracion.duplicados is not None:
        return configuracion.duplicados.model_dump(
            include={"umbral", "algoritmo", "normalizacion", "regla"}
        )
    if configuracion.limpiar is not None:
        return {
            "columnas": [
                columna.model_dump(exclude={"nombre"}) for columna in configuracion.limpiar.columnas
            ]
        }
    if configuracion.revisar is not None:
        # La comparación son sólo nombres: va en los campos que se emparejan.
        return {
            "columnas": [
                columna.model_dump(mode="json", exclude={"nombre"})
                for columna in configuracion.revisar.columnas
            ]
        }
    if configuracion.reglas is not None:
        return configuracion.reglas.model_dump()
    if configuracion.separar is not None and configuracion.separar.reglas is not None:
        return {"reglas": configuracion.separar.reglas.model_dump()}
    return {}

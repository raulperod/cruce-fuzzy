"""Configuraciones guardadas: el formato del archivo y el emparejamiento de
columnas. Son funciones puras del servicio; la API se prueba aparte."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from errores import ConfiguracionInvalida
from servicios.configuraciones import (
    CampoResuelto,
    Resolucion,
    emparejar_columna,
    forma_canonica,
    leer_configuracion,
    opciones_de,
    resolver,
)

EJEMPLO_CRUCE: dict[str, Any] = {
    "formato": "crucefuzzy-configuracion",
    "version": 1,
    "tarea": "cruce",
    "nombre": "Padrón contra expedientes",
    "guardada": "2026-10-08",
    "cruce": {
        "columna_a": "NOMBRE",
        "columna_b": "NOMBRE COMPLETO",
        "umbral": 85,
        "algoritmo": "token_sort_ratio",
        "normalizacion": {
            "minusculas": True,
            "quitar_acentos": True,
            "colapsar_espacios": True,
            "quitar_puntuacion": True,
        },
        "permitir_multiples": False,
        "salida_a": ["NOMBRE", "CLAVE"],
        "salida_b": ["FOLIO", "ESTATUS"],
    },
}


def archivo_cruce(**cambios: Any) -> dict[str, Any]:
    """El ejemplo de la especificación; ``cruce__umbral=101`` cambia un campo
    anidado."""
    datos = copy.deepcopy(EJEMPLO_CRUCE)
    for clave, valor in cambios.items():
        if "__" in clave:
            seccion, campo = clave.split("__", 1)
            datos[seccion][campo] = valor
        else:
            datos[clave] = valor
    return datos


def mensaje_de(datos: object, tarea: str = "cruce") -> str:
    with pytest.raises(ConfiguracionInvalida) as error:
        leer_configuracion(datos, tarea)  # type: ignore[arg-type]
    return error.value.mensaje


# --- Formato del archivo -------------------------------------------------------


def test_lee_una_configuracion_de_cruce_valida() -> None:
    configuracion = leer_configuracion(archivo_cruce(), "cruce")
    assert configuracion.cruce is not None
    assert configuracion.cruce.umbral == 85


def test_rechaza_lo_que_no_es_configuracion() -> None:
    for datos in ([], {}, {"formato": "otra"}):
        assert mensaje_de(datos) == "Este archivo no es una configuración de CruceFuzzy."


def test_rechaza_una_version_mas_nueva() -> None:
    assert mensaje_de(archivo_cruce(version=2)) == (
        "Esta configuración se guardó con una versión más nueva de CruceFuzzy. "
        "Actualice la aplicación para usarla."
    )


def test_rechaza_otra_tarea() -> None:
    assert mensaje_de(archivo_cruce(), "consolidar") == (
        "Este archivo es una configuración de Cruzar, no de Consolidar."
    )


def test_nombra_el_campo_fuera_de_limites() -> None:
    assert "cruce.umbral" in mensaje_de(archivo_cruce(cruce__umbral=101))


def test_exige_el_objeto_de_su_tarea() -> None:
    datos = archivo_cruce()
    datos["consolidar"] = datos.pop("cruce")
    mensaje_de(datos)


def test_separar_admite_una_o_dos_columnas_distintas() -> None:
    def separar(columnas: list[str]) -> dict[str, Any]:
        return {
            "formato": "crucefuzzy-configuracion",
            "version": 1,
            "tarea": "separar",
            "separar": {"columnas": columnas},
        }

    for buenas in (["A"], ["A", "B"]):
        leer_configuracion(separar(buenas), "separar")
    for malas in ([], ["A", "A"], ["A", "B", "C"]):
        mensaje_de(separar(malas), "separar")


def test_campos_desconocidos_se_ignoran() -> None:
    datos = archivo_cruce(extra=1)
    datos["cruce"]["extra"] = 1
    leer_configuracion(datos, "cruce")


# --- Emparejar un nombre de columna -------------------------------------------


def test_forma_canonica() -> None:
    formas = {
        forma_canonica(nombre)
        for nombre in (
            "  Nombre_Completo ",
            "NOMBRE COMPLETO",
            "nombre-completo",
            "Nómbre.Completo",
        )
    }
    assert len(formas) == 1


def test_identica_es_encontrada() -> None:
    assert emparejar_columna("FOLIO", ["FOLIO", "AREA"]) == Resolucion("encontrada", "FOLIO", None)


def test_igual_salvo_forma_es_encontrada() -> None:
    assert emparejar_columna("NOMBRE COMPLETO", ["Nombre_completo "]) == Resolucion(
        "encontrada", "Nombre_completo ", None
    )


def test_ambigua_prefiere_la_identica() -> None:
    assert emparejar_columna("Nombre", ["NOMBRE", "Nombre"]) == Resolucion(
        "encontrada", "Nombre", None
    )


def test_ambigua_sin_identica_es_sugerida() -> None:
    """Dos columnas que sólo difieren en mayúsculas: nunca se elige una en
    silencio si ninguna está escrita igual."""
    assert emparejar_columna("nombre", ["NOMBRE", "Nombre"]) == Resolucion(
        "sugerida", "NOMBRE", 100
    )


def test_parecida_con_margen_es_sugerida() -> None:
    resolucion = emparejar_columna("NOMBRE COMPLETO", ["NOMBRE COMPL.", "FOLIO"])
    assert resolucion.estado == "sugerida"
    assert resolucion.columna == "NOMBRE COMPL."
    assert resolucion.parecido is not None and resolucion.parecido >= 80


def test_parecida_sin_margen_es_ausente() -> None:
    assert emparejar_columna("NOMBRE", ["NOMBRE 1", "NOMBRE 2"]).estado == "ausente"


def test_poco_parecida_es_ausente() -> None:
    assert emparejar_columna("CURP", ["FOLIO", "AREA"]) == Resolucion("ausente", None, None)


# --- Resolver una configuración entera ----------------------------------------


def por_campo(campos: list[CampoResuelto]) -> dict[tuple[str, int | None], Resolucion]:
    return {(campo.campo, campo.indice): campo.resolucion for campo in campos}


def test_resolver_cruce_con_los_dos_archivos() -> None:
    configuracion = leer_configuracion(archivo_cruce(), "cruce")
    resultado = por_campo(
        resolver(
            configuracion,
            {"a": ["NOMBRE", "CLAVE"], "b": ["NOMBRE COMPL.", "FOLIO", "ESTATUS"]},
        )
    )
    assert resultado[("columna_a", None)].estado == "encontrada"
    sugerida = resultado[("columna_b", None)]
    assert (sugerida.estado, sugerida.columna) == ("sugerida", "NOMBRE COMPL.")
    assert sugerida.parecido is not None and sugerida.parecido >= 80
    assert resultado[("salida_b", 0)].estado == "encontrada"
    assert resultado[("salida_b", 1)].estado == "encontrada"


def test_resolver_sin_un_archivo_deja_pendiente() -> None:
    configuracion = leer_configuracion(archivo_cruce(), "cruce")
    campos = resolver(configuracion, {"a": ["NOMBRE", "CLAVE"], "b": None})
    de_b = [c for c in campos if c.campo in ("columna_b", "salida_b")]
    assert de_b and all(c.resolucion == Resolucion("pendiente", None, None) for c in de_b)


def test_resolver_consolidar_usa_destino_y_origen() -> None:
    datos = {
        "formato": "crucefuzzy-configuracion",
        "version": 1,
        "tarea": "consolidar",
        "consolidar": {
            "columna_clave_base": "FOLIO",
            "columna_clave_aportacion": "FOLIO",
            "parejas": [{"destino": "ESTATUS", "origen": "Estatus devuelto"}],
        },
    }
    resultado = por_campo(
        resolver(
            leer_configuracion(datos, "consolidar"),
            {"base": ["FOLIO", "ESTATUS"], "devueltos": ["FOLIO", "RESPONSABLE"]},
        )
    )
    assert resultado[("parejas.destino", 0)].estado == "encontrada"
    assert resultado[("parejas.origen", 0)].estado == "ausente"
    assert resultado[("columna_clave_aportacion", None)].estado == "encontrada"


def test_resolver_separar() -> None:
    datos = {
        "formato": "crucefuzzy-configuracion",
        "version": 1,
        "tarea": "separar",
        "separar": {"columnas": ["AREA ASIGNADA"]},
    }
    resultado = por_campo(
        resolver(leer_configuracion(datos, "separar"), {"base": ["Area asignada", "FOLIO"]})
    )
    assert resultado[("columnas", 0)] == Resolucion("encontrada", "Area asignada", None)


def test_opciones_de_cruce() -> None:
    opciones = opciones_de(leer_configuracion(archivo_cruce(), "cruce"))
    assert opciones["umbral"] == 85
    assert opciones["algoritmo"] == "token_sort_ratio"
    assert opciones["permitir_multiples"] is False


def test_rechaza_una_version_mas_nueva_escrita_como_texto() -> None:
    """Revisión final: «"2"» o «2.0» se colaban como versión 1 válida."""
    for version in ("2", 2.0):
        mensaje_de(archivo_cruce(version=version))


def test_una_tarea_que_no_es_texto_no_rompe() -> None:
    """Revisión final: «"tarea": ["cruce"]» daba un error 500."""
    assert "no es válido" in mensaje_de(archivo_cruce(tarea=["cruce"]))


# --- Pendientes menores de la revisión final ------------------------------------


def test_el_mensaje_dice_el_limite() -> None:
    assert "(cruce.umbral: debe ser como mucho 100)" in mensaje_de(archivo_cruce(cruce__umbral=101))


def test_el_mensaje_dice_lo_que_falta() -> None:
    datos = archivo_cruce()
    del datos["cruce"]["columna_a"]
    assert "(cruce.columna_a: falta)" in mensaje_de(datos)


def test_el_mensaje_explica_las_columnas_repetidas() -> None:
    datos = {
        "formato": "crucefuzzy-configuracion",
        "version": 1,
        "tarea": "separar",
        "separar": {"columnas": ["A", "A"]},
    }
    assert "las columnas deben ser distintas" in mensaje_de(datos, "separar")


def test_nombres_solo_de_signos_no_se_sugieren_entre_si() -> None:
    """«%» y «#» quedan vacíos al quitarles los signos: no son la misma columna."""
    assert emparejar_columna("%", ["#", "*"]) == Resolucion("ausente", None, None)
    assert emparejar_columna("%", ["#", "%"]) == Resolucion("encontrada", "%", None)


def test_listas_en_su_limite() -> None:
    salida = [f"C{i}" for i in range(500)]
    leer_configuracion(archivo_cruce(cruce__salida_a=salida), "cruce")
    assert "cruce.salida_a" in mensaje_de(archivo_cruce(cruce__salida_a=[*salida, "X"]))

    def consolidar(parejas: int) -> dict[str, Any]:
        return {
            "formato": "crucefuzzy-configuracion",
            "version": 1,
            "tarea": "consolidar",
            "consolidar": {
                "columna_clave_base": "FOLIO",
                "columna_clave_aportacion": "FOLIO",
                "parejas": [{"destino": f"D{i}", "origen": f"O{i}"} for i in range(parejas)],
            },
        }

    leer_configuracion(consolidar(200), "consolidar")
    assert "consolidar.parejas" in mensaje_de(consolidar(201), "consolidar")


# --- Encontrar duplicados --------------------------------------------------------


def archivo_duplicados(**seccion: Any) -> dict[str, Any]:
    datos: dict[str, Any] = {
        "columna": "Nombre completo",
        "columna_exacta": "FECHA_NAC",
        "umbral": 90,
        "algoritmo": "token_sort_ratio",
    }
    datos.update(seccion)
    return {
        "formato": "crucefuzzy-configuracion",
        "version": 1,
        "tarea": "duplicados",
        "duplicados": {clave: valor for clave, valor in datos.items() if valor is not None},
    }


def test_duplicados_valida() -> None:
    configuracion = leer_configuracion(archivo_duplicados(), "duplicados")
    assert configuracion.duplicados is not None
    assert configuracion.duplicados.columna_exacta == "FECHA_NAC"
    sin_exacta = leer_configuracion(archivo_duplicados(columna_exacta=None), "duplicados")
    assert sin_exacta.duplicados is not None and sin_exacta.duplicados.columna_exacta is None
    assert "duplicados.umbral: debe ser como mucho 100" in mensaje_de(
        archivo_duplicados(umbral=101), "duplicados"
    )
    assert "duplicados.umbral: debe ser al menos 50" in mensaje_de(
        archivo_duplicados(umbral=40), "duplicados"
    )


def test_duplicados_en_otra_tarea() -> None:
    assert mensaje_de(archivo_duplicados(), "cruce") == (
        "Este archivo es una configuración de Encontrar duplicados, no de Cruzar."
    )
    assert mensaje_de(archivo_cruce(), "duplicados") == (
        "Este archivo es una configuración de Cruzar, no de Encontrar duplicados."
    )


def test_duplicados_con_dos_secciones() -> None:
    datos = archivo_duplicados()
    datos["cruce"] = copy.deepcopy(EJEMPLO_CRUCE["cruce"])
    mensaje_de(datos, "duplicados")


def test_resolver_duplicados() -> None:
    configuracion = leer_configuracion(archivo_duplicados(), "duplicados")
    pendientes = resolver(configuracion, {"a": None})
    assert [c.campo for c in pendientes] == ["columna", "columna_exacta"]
    assert all(c.resolucion.estado == "pendiente" for c in pendientes)

    campos = por_campo(resolver(configuracion, {"a": ["NOMBRE COMPLETO", "FECHA NAC"]}))
    assert campos[("columna", None)].estado == "encontrada"
    assert campos[("columna", None)].columna == "NOMBRE COMPLETO"
    assert campos[("columna_exacta", None)].estado == "encontrada"
    assert opciones_de(configuracion)["umbral"] == 90
    # La de antes de que hubiera reglas sigue valiendo, con la de por defecto.
    assert opciones_de(configuracion)["regla"] == "completa"
    assert set(opciones_de(configuracion)) == {"umbral", "algoritmo", "normalizacion", "regla"}


def test_duplicados_con_la_regla_de_la_mas_reciente() -> None:
    datos = archivo_duplicados(regla="reciente", columna_fecha="FECHA ALTA")
    configuracion = leer_configuracion(datos, "duplicados")
    assert opciones_de(configuracion)["regla"] == "reciente"
    assert "columna_fecha" not in opciones_de(configuracion)
    campos = por_campo(resolver(configuracion, {"a": ["NOMBRE COMPLETO", "fecha_alta"]}))
    assert campos[("columna_fecha", None)].columna == "fecha_alta"
    campos = por_campo(resolver(configuracion, {"a": ["NOMBRE COMPLETO"]}))
    assert campos[("columna_fecha", None)].columna is None
    mensaje_de(archivo_duplicados(regla="reciente"), "duplicados")
    mensaje_de(archivo_duplicados(regla="otra"), "duplicados")


# --- Comparar dos versiones -------------------------------------------------------


def archivo_comparar(**seccion: Any) -> dict[str, Any]:
    datos: dict[str, Any] = {
        "columna_clave_original": "Folio",
        "columna_clave_nueva": "FOLIO",
        "columnas_excluidas": ["FECHA CAPTURA"],
    }
    datos.update(seccion)
    return {
        "formato": "crucefuzzy-configuracion",
        "version": 1,
        "tarea": "comparar",
        "comparar": datos,
    }


def test_comparar_valida() -> None:
    configuracion = leer_configuracion(archivo_comparar(), "comparar")
    assert configuracion.comparar is not None
    assert configuracion.comparar.columnas_excluidas == ["FECHA CAPTURA"]
    assert "admite como mucho 500 elementos" in mensaje_de(
        archivo_comparar(columnas_excluidas=[f"C{i}" for i in range(501)]), "comparar"
    )


def test_comparar_en_otra_tarea() -> None:
    assert mensaje_de(archivo_comparar(), "cruce") == (
        "Este archivo es una configuración de Comparar dos versiones, no de Cruzar."
    )


def test_resolver_comparar() -> None:
    configuracion = leer_configuracion(archivo_comparar(), "comparar")
    pendientes = resolver(configuracion, {"a": None, "b": None})
    assert [c.campo for c in pendientes] == ["columna_clave_original", "columna_clave_nueva"]
    assert all(c.resolucion.estado == "pendiente" for c in pendientes)
    campos = por_campo(resolver(configuracion, {"a": ["FOLIO", "X"], "b": ["folio", "X"]}))
    assert campos[("columna_clave_original", None)].columna == "FOLIO"
    assert campos[("columna_clave_nueva", None)].columna == "folio"
    opciones = opciones_de(configuracion)
    assert opciones["columnas_excluidas"] == ["FECHA CAPTURA"]
    assert opciones["opciones_clave"]["recortar_espacios"] is True


# --- Limpiar columnas ---------------------------------------------------------------


def columna_limpiar(nombre: str, **cambios: Any) -> dict[str, Any]:
    datos: dict[str, Any] = {
        "nombre": nombre,
        "espacios": True,
        "mayusculas": "titulo",
        "quitar_acentos": False,
        "conservar_enie": True,
    }
    datos.update(cambios)
    return datos


def archivo_limpiar(columnas: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if columnas is None:
        columnas = [columna_limpiar("Nombre completo"), columna_limpiar("MUNICIPIO")]
    return {
        "formato": "crucefuzzy-configuracion",
        "version": 1,
        "tarea": "limpiar",
        "limpiar": {"columnas": columnas},
    }


def test_configuracion_limpiar_valida() -> None:
    configuracion = leer_configuracion(archivo_limpiar(), "limpiar")
    assert configuracion.limpiar is not None
    assert [c.nombre for c in configuracion.limpiar.columnas] == ["Nombre completo", "MUNICIPIO"]
    assert configuracion.limpiar.columnas[0].mayusculas == "titulo"
    assert mensaje_de(archivo_limpiar(), "cruce") == (
        "Este archivo es una configuración de Limpiar columnas, no de Cruzar."
    )
    assert mensaje_de(archivo_cruce(), "limpiar") == (
        "Este archivo es una configuración de Cruzar, no de Limpiar columnas."
    )
    datos = archivo_limpiar()
    datos["cruce"] = copy.deepcopy(EJEMPLO_CRUCE["cruce"])
    mensaje_de(datos, "limpiar")


def test_limpiar_rechaza_repetidas_y_mas_de_30() -> None:
    repetida = mensaje_de(
        archivo_limpiar([columna_limpiar("Nombre"), columna_limpiar("Nombre")]), "limpiar"
    )
    assert "limpiar: la columna «Nombre» está repetida" in repetida
    treinta = [columna_limpiar(f"C{i}") for i in range(30)]
    leer_configuracion(archivo_limpiar(treinta), "limpiar")
    assert "limpiar.columnas: admite como mucho 30 elementos" in mensaje_de(
        archivo_limpiar([*treinta, columna_limpiar("C30")]), "limpiar"
    )
    assert "limpiar.columnas: necesita al menos 1" in mensaje_de(archivo_limpiar([]), "limpiar")


def test_limpiar_mayusculas_fuera_de_lista() -> None:
    assert "limpiar.columnas.0.mayusculas: no es una de las opciones permitidas" in mensaje_de(
        archivo_limpiar([columna_limpiar("Nombre", mayusculas="gritando")]), "limpiar"
    )


def test_resolver_limpiar_y_sus_opciones() -> None:
    configuracion = leer_configuracion(
        archivo_limpiar([columna_limpiar("Nombre_Completo"), columna_limpiar("X", espacios=False)]),
        "limpiar",
    )
    pendientes = resolver(configuracion, {"a": None})
    assert [(c.campo, c.indice) for c in pendientes] == [("columnas", 0), ("columnas", 1)]
    assert all(c.resolucion.estado == "pendiente" for c in pendientes)
    campos = por_campo(resolver(configuracion, {"a": ["NOMBRE COMPLETO", "Y"]}))
    assert campos[("columnas", 0)].estado == "encontrada"
    assert campos[("columnas", 0)].columna == "NOMBRE COMPLETO"
    assert campos[("columnas", 1)].estado == "ausente"
    opciones = opciones_de(configuracion)
    assert set(opciones) == {"columnas"}
    assert opciones["columnas"][1] == {
        "espacios": False,
        "mayusculas": "titulo",
        "quitar_acentos": False,
        "conservar_enie": True,
    }


def test_archivo_de_otra_tarea_con_la_seccion_limpiar_se_rechaza() -> None:
    """Un archivo de Cruzar que además trae «limpiar» no es de una sola tarea."""
    datos = archivo_cruce()
    datos["limpiar"] = archivo_limpiar()["limpiar"]
    assert "debe llevar sólo la sección" in mensaje_de(datos, "cruce")


# --- Revisar un archivo --------------------------------------------------------------


def archivo_revisar(columnas: Any = None, comparacion: Any = None) -> dict[str, Any]:
    if columnas is None:
        columnas = [
            {"nombre": "Fecha de alta", "revision": "fecha", "desde": "2020-01-01"},
            {"nombre": "Folio", "obligatoria": True, "sin_repetir": True},
        ]
    return {
        "formato": "crucefuzzy-configuracion",
        "version": 1,
        "tarea": "revisar",
        "revisar": {"columnas": columnas, "comparacion": comparacion},
    }


def test_configuracion_revisar_de_otra_tarea() -> None:
    assert mensaje_de(archivo_revisar(), "cruce") == (
        "Este archivo es una configuración de Revisar un archivo, no de Cruzar."
    )
    assert mensaje_de(archivo_cruce(), "revisar") == (
        "Este archivo es una configuración de Cruzar, no de Revisar un archivo."
    )


def test_resolver_revisar_y_sus_opciones() -> None:
    comparacion = {"curp": "CURP", "sexo": "Sexo"}
    configuracion = leer_configuracion(archivo_revisar(comparacion=comparacion), "revisar")
    pendientes = resolver(configuracion, {"a": None})
    # De la comparación, sólo lo que se guardó.
    assert [(c.campo, c.indice) for c in pendientes] == [
        ("columnas", 0),
        ("columnas", 1),
        ("comparacion.curp", None),
        ("comparacion.sexo", None),
    ]
    campos = por_campo(
        resolver(configuracion, {"a": ["FECHA_DE_ALTA", "CURP", "SEXO DEL ALUMNO", "FECHAS ALTA"]})
    )
    assert campos[("columnas", 0)].columna == "FECHA_DE_ALTA"
    assert campos[("columnas", 1)].estado == "ausente"
    assert campos[("comparacion.curp", None)].estado == "encontrada"
    assert opciones_de(configuracion) == {
        "columnas": [
            {
                "revision": "fecha",
                "obligatoria": False,
                "sin_repetir": False,
                "desde": "2020-01-01",
                "hasta": None,
                "permitir_futuras": False,
            },
            {
                "revision": None,
                "obligatoria": True,
                "sin_repetir": True,
                "desde": None,
                "hasta": None,
                "permitir_futuras": False,
            },
        ]
    }


def test_revisar_solo_con_la_comparacion() -> None:
    datos = archivo_revisar([], {"curp": "CURP", "rfc": "RFC"})
    configuracion = leer_configuracion(datos, "revisar")
    assert [c.campo for c in resolver(configuracion, {"a": None})] == [
        "comparacion.curp",
        "comparacion.rfc",
    ]


@pytest.mark.parametrize(
    ("columnas", "comparacion", "motivo"),
    [
        ([], None, "elija qué revisar"),
        ([{"nombre": "A", "obligatoria": True}] * 2, None, "«A» está elegida más de una vez"),
        (
            [{"nombre": "A", "revision": "fecha", "desde": "2021-01-01", "hasta": "2020-01-01"}],
            None,
            "la fecha inicial es posterior a la final",
        ),
        ([{"nombre": "A", "revision": "edad"}], None, "no es una de las opciones permitidas"),
        ([], {"curp": "A"}, "elija con qué columna se compara la CURP"),
        ([{"nombre": f"C{n}", "obligatoria": True} for n in range(51)], None, "50"),
    ],
)
def test_revisar_no_valida(columnas: Any, comparacion: Any, motivo: str) -> None:
    mensaje = mensaje_de(archivo_revisar(columnas, comparacion), "revisar")
    assert motivo in mensaje and ".)" not in mensaje


# --- Reglas de captura ---------------------------------------------------------


def regla_valores(columna: str) -> dict[str, Any]:
    return {"clase": "valores", "columna": columna, "tipo": "lista", "valores": ["SI", "NO"]}


def regla_dependencia(columna: str, condicion: str) -> dict[str, Any]:
    return {
        "clase": "dependencia",
        "columna": columna,
        "efecto": "obligatoria_si",
        "condiciones": [{"columna": condicion, "operador": "no_vacia"}],
    }


def archivo_reglas(**seccion: Any) -> dict[str, Any]:
    datos: dict[str, Any] = {
        "reglas": [
            regla_valores("Estatus"),
            regla_dependencia("Motivo", "Estatus"),
            regla_valores("Motivo"),
        ],
        "columnas_captura": ["Observaciones", "Estatus"],
        "proteger": True,
    }
    datos.update(seccion)
    return {
        "formato": "crucefuzzy-configuracion",
        "version": 1,
        "tarea": "reglas",
        "reglas": datos,
    }


def test_reglas_ida_y_vuelta() -> None:
    configuracion = leer_configuracion(archivo_reglas(), "reglas")
    assert configuracion.reglas is not None
    assert len(configuracion.reglas.reglas) == 3
    assert configuracion.reglas.proteger is True
    volcado = opciones_de(configuracion)
    assert volcado["columnas_captura"] == ["Observaciones", "Estatus"]
    assert volcado["reglas"][1]["clase"] == "dependencia"
    # Lo volcado vuelve a leerse igual.
    otra = leer_configuracion(archivo_reglas(**volcado), "reglas")
    assert otra.reglas is not None
    assert otra.reglas.model_dump() == configuracion.reglas.model_dump()


def test_configuracion_sin_tramas_se_carga() -> None:
    # Un archivo de antes de las tramas: la presentación sólo con textos y los dos colores.
    archivo = archivo_reglas()
    archivo["reglas"]["reglas"][0]["presentacion"] = {
        "titulo_error": "",
        "mensaje_error": "",
        "titulo_ayuda": "",
        "mensaje_ayuda": "",
        "color_bloqueada": "#D9D9D9",
        "color_error": "#FF9999",
    }
    configuracion = leer_configuracion(archivo, "reglas")
    assert configuracion.reglas is not None
    presentacion = configuracion.reglas.reglas[0].presentacion
    assert (presentacion.trama_error, presentacion.trama_pendiente) == ("solida", "ninguna")


def test_configuracion_con_tramas_ida_y_vuelta() -> None:
    archivo = archivo_reglas()
    archivo["reglas"]["reglas"][0]["presentacion"] = {
        "trama_error": "diagonal_sube_fina",
        "trama_pendiente": "gris_12",
    }
    configuracion = leer_configuracion(archivo, "reglas")
    assert configuracion.reglas is not None
    volcado = configuracion.reglas.model_dump()
    assert volcado["reglas"][0]["presentacion"]["trama_error"] == "diagonal_sube_fina"
    otra = leer_configuracion(archivo_reglas(**volcado), "reglas")
    assert otra.reglas is not None
    assert otra.reglas.reglas[0].presentacion.trama_pendiente == "gris_12"


def test_reglas_con_contrasena_se_rechaza() -> None:
    mensaje = mensaje_de(archivo_reglas(contrasena="secreta"), "reglas")
    assert "reglas.contrasena" in mensaje
    assert "secreta" not in mensaje
    separar = archivo_separar_con_reglas()
    separar["separar"]["reglas"]["contrasena"] = "secreta"
    assert "separar.reglas.contrasena" in mensaje_de(separar, "separar")


def archivo_separar_con_reglas() -> dict[str, Any]:
    return {
        "formato": "crucefuzzy-configuracion",
        "version": 1,
        "tarea": "separar",
        "separar": {
            "columnas": ["AREA"],
            "reglas": archivo_reglas()["reglas"],
        },
    }


def test_separar_antiguo_sigue_valido() -> None:
    datos = {
        "formato": "crucefuzzy-configuracion",
        "version": 1,
        "tarea": "separar",
        "separar": {"columnas": ["AREA"]},
    }
    configuracion = leer_configuracion(datos, "separar")
    assert configuracion.separar is not None
    assert configuracion.separar.reglas is None
    assert opciones_de(configuracion) == {}
    assert [c.campo for c in resolver(configuracion, {"base": ["AREA"]})] == ["columnas"]


def test_columnas_nombradas_sin_repetir() -> None:
    configuracion = leer_configuracion(archivo_reglas(), "reglas")
    assert configuracion.reglas is not None
    assert configuracion.reglas.columnas_nombradas() == ["Estatus", "Motivo", "Observaciones"]


def test_resolver_reglas_sugiere_parecida() -> None:
    configuracion = leer_configuracion(archivo_reglas(), "reglas")
    pendientes = resolver(configuracion, {"a": None})
    assert [(c.campo, c.indice) for c in pendientes] == [("reglas.columnas", i) for i in range(3)]
    campos = por_campo(resolver(configuracion, {"a": ["ESTATUS", "Motivos", "Otra", "Zeta"]}))
    assert campos[("reglas.columnas", 0)].estado == "encontrada"
    assert campos[("reglas.columnas", 1)] == Resolucion("sugerida", "Motivos", 92)
    assert campos[("reglas.columnas", 2)].estado == "ausente"


def test_resolver_separar_con_reglas_usa_la_base() -> None:
    configuracion = leer_configuracion(archivo_separar_con_reglas(), "separar")
    campos = resolver(configuracion, {"base": ["AREA", "Estatus", "Motivo", "Observaciones"]})
    assert [(c.campo, c.indice, c.guardada) for c in campos] == [
        ("columnas", 0, "AREA"),
        ("reglas.columnas", 0, "Estatus"),
        ("reglas.columnas", 1, "Motivo"),
        ("reglas.columnas", 2, "Observaciones"),
    ]
    assert all(c.resolucion.estado == "encontrada" for c in campos)
    assert opciones_de(configuracion)["reglas"]["proteger"] is True


# --- Cruzar: las columnas exactas -----------------------------------------------


def test_cruce_admite_columnas_exactas() -> None:
    configuracion = leer_configuracion(
        archivo_cruce(cruce__columna_exacta_a="NACIMIENTO", cruce__columna_exacta_b="FECHA_NAC"),
        "cruce",
    )
    assert configuracion.cruce is not None
    assert configuracion.cruce.columna_exacta_a == "NACIMIENTO"
    assert configuracion.cruce.columna_exacta_b == "FECHA_NAC"


def test_un_cruce_guardado_antes_no_lleva_columnas_exactas() -> None:
    configuracion = leer_configuracion(archivo_cruce(), "cruce")
    assert configuracion.cruce is not None
    assert configuracion.cruce.columna_exacta_a is None
    assert configuracion.cruce.columna_exacta_b is None
    campos = {campo.campo for campo in resolver(configuracion, {})}
    assert campos == {"columna_a", "columna_b", "salida_a", "salida_b"}


@pytest.mark.parametrize("campo", ["columna_exacta_a", "columna_exacta_b"])
def test_cruce_rechaza_una_sola_columna_exacta(campo: str) -> None:
    assert "cruce" in mensaje_de(archivo_cruce(**{f"cruce__{campo}": "NACIMIENTO"}))


def test_cruce_empareja_las_columnas_exactas() -> None:
    configuracion = leer_configuracion(
        archivo_cruce(cruce__columna_exacta_a="NACIMIENTO", cruce__columna_exacta_b="NACIMIENTO"),
        "cruce",
    )

    def exactas(a: list[str], b: list[str]) -> list[tuple[str, str | None]]:
        campos = {c.campo: c.resolucion for c in resolver(configuracion, {"a": a, "b": b})}
        return [
            (campos[campo].estado, campos[campo].columna)
            for campo in ("columna_exacta_a", "columna_exacta_b")
        ]

    # Cada una se busca sólo en su archivo.
    assert exactas(["Nacimiento"], ["NACIMIENTOS"]) == [
        ("encontrada", "Nacimiento"),
        ("sugerida", "NACIMIENTOS"),
    ]
    assert exactas(["NACIMIENTO"], ["OTRA"]) == [("encontrada", "NACIMIENTO"), ("ausente", None)]


# --- Cruzar: varios datos --------------------------------------------------------

DOS_DATOS = {
    "cruce__unir_a": ["MATERNO"],
    "cruce__otros_datos": [
        {"columnas_a": ["DOMICILIO"], "columnas_b": ["CALLE", "COLONIA"], "importancia": "alta"}
    ],
}


def test_cruce_admite_varios_datos() -> None:
    configuracion = leer_configuracion(archivo_cruce(**DOS_DATOS), "cruce")
    assert configuracion.cruce is not None
    assert (configuracion.cruce.unir_a, configuracion.cruce.unir_b) == (["MATERNO"], [])
    # Las columnas se resuelven contra los archivos; lo que cuenta cada dato, no.
    assert opciones_de(configuracion)["importancias"] == ["alta"]


def test_un_cruce_guardado_antes_compara_un_solo_dato() -> None:
    configuracion = leer_configuracion(archivo_cruce(), "cruce")
    assert configuracion.cruce is not None and configuracion.cruce.unir_a == []
    assert opciones_de(configuracion)["importancias"] == []


def test_cruce_empareja_las_columnas_de_cada_dato() -> None:
    configuracion = leer_configuracion(archivo_cruce(**DOS_DATOS), "cruce")
    columnas = {"a": ["Materno", "domicilio"], "b": ["CALLE"]}
    campos = {
        (c.campo, c.indice): (c.resolucion.estado, c.resolucion.columna)
        for c in resolver(configuracion, columnas)
    }
    assert campos[("unir_a", 0)] == ("encontrada", "Materno")
    assert campos[("otros_datos.0.columnas_a", 0)] == ("encontrada", "domicilio")
    assert campos[("otros_datos.0.columnas_b", 0)] == ("encontrada", "CALLE")
    assert campos[("otros_datos.0.columnas_b", 1)] == ("ausente", None)


@pytest.mark.parametrize(
    "cambios",
    [
        {"cruce__unir_a": ["MATERNO", "MATERNO"]},
        DOS_DATOS | {"cruce__unir_a": ["DOMICILIO"]},
        DOS_DATOS | {"cruce__columna_exacta_a": "MATERNO", "cruce__columna_exacta_b": "X"},
    ],
)
def test_cruce_rechaza_una_columna_dos_veces(cambios: dict[str, Any]) -> None:
    assert "dos veces" in mensaje_de(archivo_cruce(**cambios))


def test_cruce_rechaza_demasiados_datos() -> None:
    otro = DOS_DATOS["cruce__otros_datos"]
    assert "3 elementos" in mensaje_de(archivo_cruce(cruce__otros_datos=otro * 4))

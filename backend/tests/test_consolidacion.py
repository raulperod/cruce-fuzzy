"""Pruebas del cálculo y la aplicación de cambios sobre el archivo base."""

from __future__ import annotations

import datetime as dt
from typing import Any

import polars as pl
import pytest

from errores import ColumnaInexistente, ConfiguracionInvalida
from servicios import consolidacion
from servicios.consolidacion import (
    MAX_GRUPOS_SEPARAR,
    TIPO_BORRADO,
    TIPO_CONFLICTO,
    TIPO_MODIFICACION,
    TIPO_RELLENO,
    Aportacion,
    Cambio,
    OpcionesClave,
    OpcionesConsolidacion,
    ParejaColumnas,
    agrupar_por_columnas,
    aplicar,
    calcular_informe,
    normalizar_clave,
    resolver_conflicto,
    seleccionar,
)
from servicios.normalizacion import canonizar_par

# Imita la estructura real: una clave compuesta y columnas que llegan vacías
# porque son justo las que la gente rellena.
BASE = pl.DataFrame(
    {
        "id_key": ["SO/AB/001/20260901/0001", "SO/AB/002/20260901/0002", "SO/AB/003/20260901/0003"],
        "nombre_detenido": ["JUAN PEREZ", "ANA LOPEZ", "LUIS RUIZ"],
        "id_puesta": [None, None, None],
        "autoridad_puesta": [None, None, None],
        "comentarios": ["revisar", None, "pendiente"],
    },
    schema_overrides={"id_puesta": pl.String, "autoridad_puesta": pl.String},
)

PAREJAS = [
    ParejaColumnas(destino="id_puesta", origen="ID PUESTA"),
    ParejaColumnas(destino="autoridad_puesta", origen="AUTORIDAD"),
]


def aportacion(nombre: str, filas: dict[str, list]) -> Aportacion:
    return Aportacion(nombre=nombre, datos=pl.DataFrame(filas), columna_clave="CLAVE")


# --- Clave -----------------------------------------------------------------


def test_normalizacion_de_clave_por_defecto() -> None:
    serie = pl.Series("k", ["  ab-1 ", "AB-1", "áb-1"])
    resultado = normalizar_clave(serie, OpcionesClave()).to_list()
    assert resultado[0] == resultado[1] == "AB-1"
    assert resultado[2] != "AB-1"  # sin quitar acentos siguen siendo distintas


def test_clave_ignorando_acentos() -> None:
    serie = pl.Series("k", ["ÁB-1", "AB-1"])
    opciones = OpcionesClave(ignorar_acentos=True)
    valores = normalizar_clave(serie, opciones).to_list()
    assert valores[0] == valores[1]


def test_clave_ignorando_ceros_a_la_izquierda() -> None:
    """Excel convierte '007' en 7 al abrir y guardar: hay que poder igualarlos."""
    serie = pl.Series("k", ["007", "7", "000"])
    valores = normalizar_clave(serie, OpcionesClave(ignorar_ceros_izquierda=True)).to_list()
    assert valores[0] == valores[1] == "7"
    assert valores[2] == "0"  # nunca se queda en nada


def test_clave_numerica_se_compara_como_texto() -> None:
    assert normalizar_clave(pl.Series("k", [7, 8]), OpcionesClave()).to_list() == ["7", "8"]


# --- Cálculo de cambios ----------------------------------------------------


def test_relleno_de_columnas_vacias() -> None:
    devuelto = aportacion(
        "equipo1.xlsx",
        {
            "CLAVE": ["SO/AB/001/20260901/0001", "SO/AB/002/20260901/0002"],
            "ID PUESTA": ["PUE-1", "PUE-2"],
            "AUTORIDAD": ["JUZGADO 1", "JUZGADO 2"],
        },
    )
    informe = calcular_informe(BASE, "id_key", [devuelto], PAREJAS)

    assert informe.estadisticas["total_cambios"] == 4
    assert informe.estadisticas["rellenos"] == 4
    assert informe.estadisticas["filas_afectadas"] == 2
    assert all(cambio.tipo == TIPO_RELLENO for cambio in informe.cambios)
    assert informe.cambios[0].clave == "SO/AB/001/20260901/0001"
    assert informe.cambios[0].valor_actual == ""
    assert informe.cambios[0].valor_nuevo == "PUE-1"


def test_no_sobrescribe_con_vacio() -> None:
    """Que alguien no rellenara su celda no puede borrar lo que ya había."""
    devuelto = aportacion(
        "equipo1.xlsx",
        {
            "CLAVE": ["SO/AB/001/20260901/0001"],
            "ID PUESTA": [None],
            "AUTORIDAD": ["   "],
        },
    )
    informe = calcular_informe(BASE, "id_key", [devuelto], PAREJAS)
    assert informe.cambios == []
    assert informe.estadisticas["borrados"] == 0


def test_borrado_solo_si_se_pide() -> None:
    parejas = [ParejaColumnas(destino="comentarios", origen="COMENT")]
    devuelto = aportacion("equipo1.xlsx", {"CLAVE": ["SO/AB/001/20260901/0001"], "COMENT": [""]})

    sin_permiso = calcular_informe(BASE, "id_key", [devuelto], parejas)
    assert sin_permiso.cambios == []

    opciones = OpcionesConsolidacion(permitir_borrado=True)
    con_permiso = calcular_informe(BASE, "id_key", [devuelto], parejas, opciones)
    assert [c.tipo for c in con_permiso.cambios] == [TIPO_BORRADO]


def test_modificacion_de_un_valor_existente() -> None:
    parejas = [ParejaColumnas(destino="comentarios", origen="COMENT")]
    devuelto = aportacion(
        "equipo1.xlsx", {"CLAVE": ["SO/AB/001/20260901/0001"], "COMENT": ["ya revisado"]}
    )
    informe = calcular_informe(BASE, "id_key", [devuelto], parejas)

    assert [c.tipo for c in informe.cambios] == [TIPO_MODIFICACION]
    assert informe.cambios[0].valor_actual == "revisar"
    assert informe.cambios[0].valor_nuevo == "ya revisado"


def test_valor_igual_no_es_cambio() -> None:
    parejas = [ParejaColumnas(destino="nombre_detenido", origen="NOMBRE")]
    devuelto = aportacion(
        "equipo1.xlsx", {"CLAVE": ["SO/AB/001/20260901/0001"], "NOMBRE": ["JUAN PEREZ"]}
    )
    assert calcular_informe(BASE, "id_key", [devuelto], parejas).cambios == []


def test_las_fechas_no_generan_cambios_falsos() -> None:
    """La misma fecha escrita de otra forma no es un cambio."""
    base = pl.DataFrame(
        {"k": ["1", "2"], "fecha": [dt.datetime(2026, 9, 1), dt.datetime(2026, 9, 2)]}
    )
    devuelto = Aportacion(
        nombre="equipo1.xlsx",
        datos=pl.DataFrame({"CLAVE": ["1", "2"], "F": ["01/09/2026", "03/09/2026"]}),
        columna_clave="CLAVE",
    )
    informe = calcular_informe(base, "k", [devuelto], [ParejaColumnas(destino="fecha", origen="F")])

    assert len(informe.cambios) == 1  # sólo la que de verdad cambió
    assert informe.cambios[0].valor_actual == "2026-09-02"
    assert informe.cambios[0].valor_nuevo == "2026-09-03"


# --- Incidencias -----------------------------------------------------------


def test_filas_sin_correspondencia_se_avisan_y_no_se_agregan() -> None:
    devuelto = aportacion(
        "equipo1.xlsx",
        {"CLAVE": ["SO/AB/001/20260901/0001", "INVENTADA/999"], "ID PUESTA": ["PUE-1", "PUE-X"]},
    )
    parejas = [ParejaColumnas(destino="id_puesta", origen="ID PUESTA")]
    informe = calcular_informe(BASE, "id_key", [devuelto], parejas)

    assert len(informe.cambios) == 1
    incidencia = next(i for i in informe.incidencias if i.tipo == "SIN_CORRESPONDENCIA")
    assert incidencia.cantidad == 1
    assert incidencia.origen == "equipo1.xlsx"
    # Se puede revisar cuál fue: la fila 1 (la 0 emparejó) con su clave tal cual venía.
    assert [(d.fila, d.clave) for d in incidencia.detalles] == [(1, "INVENTADA/999")]


def test_clave_duplicada_en_la_base_se_deja_fuera() -> None:
    base = pl.DataFrame({"k": ["A", "A", "B"], "dato": [None, None, None]})
    devuelto = aportacion("equipo1.xlsx", {"CLAVE": ["A", "B"], "D": ["x", "y"]})
    informe = calcular_informe(base, "k", [devuelto], [ParejaColumnas(destino="dato", origen="D")])

    assert len(informe.cambios) == 1  # sólo la fila B, la A es ambigua
    assert informe.cambios[0].clave == "B"
    incidencia = next(i for i in informe.incidencias if i.tipo == "CLAVE_DUPLICADA_BASE")
    # Las dos filas con clave "A" quedan disponibles para revisar, no sólo el conteo.
    assert [(d.fila, d.clave) for d in incidencia.detalles] == [(0, "A"), (1, "A")]


def test_clave_duplicada_en_la_base_se_puede_aplicar_a_todas() -> None:
    """La persona puede decidir escribir en todas las filas que comparten clave."""
    base = pl.DataFrame({"k": ["A", "A", "B"], "dato": ["viejo", None, None]})
    devuelto = aportacion("equipo1.xlsx", {"CLAVE": ["A", "B"], "D": ["x", "y"]})
    opciones = OpcionesConsolidacion(aplicar_a_clave_repetida_base=True)
    informe = calcular_informe(
        base, "k", [devuelto], [ParejaColumnas(destino="dato", origen="D")], opciones
    )

    # Las dos filas con clave "A" reciben el mismo valor devuelto, cada una
    # clasificada según lo que ya tenía (una se rellena, la otra se modifica).
    cambios_a = sorted((c for c in informe.cambios if c.clave == "A"), key=lambda c: c.fila_base)
    assert [c.fila_base for c in cambios_a] == [0, 1]
    assert [c.tipo for c in cambios_a] == [TIPO_MODIFICACION, TIPO_RELLENO]
    assert all(c.valor_nuevo == "x" for c in cambios_a)
    incidencia = next(i for i in informe.incidencias if i.tipo == "CLAVE_DUPLICADA_BASE")
    assert "se escribirá el mismo dato" in incidencia.detalle


def test_clave_inservible_nunca_se_aplica_a_todas() -> None:
    """Si la 'clave' es un único valor repetido en toda la base, no es una
    clave de verdad: no se escribe en el archivo entero aunque se pida."""
    base = pl.DataFrame({"k": ["MISMO", "MISMO", "MISMO"], "dato": [None, None, None]})
    devuelto = aportacion("equipo1.xlsx", {"CLAVE": ["MISMO"], "D": ["x"]})
    opciones = OpcionesConsolidacion(aplicar_a_clave_repetida_base=True)
    informe = calcular_informe(
        base, "k", [devuelto], [ParejaColumnas(destino="dato", origen="D")], opciones
    )
    assert informe.cambios == []
    incidencia = next(i for i in informe.incidencias if i.tipo == "CLAVE_DUPLICADA_BASE")
    assert "se dejan fuera" in incidencia.detalle


def test_clave_duplicada_en_lo_devuelto_se_deja_fuera() -> None:
    devuelto = aportacion(
        "equipo1.xlsx",
        {
            "CLAVE": ["SO/AB/001/20260901/0001", "SO/AB/001/20260901/0001"],
            "ID PUESTA": ["PUE-1", "PUE-2"],
        },
    )
    informe = calcular_informe(
        BASE, "id_key", [devuelto], [ParejaColumnas(destino="id_puesta", origen="ID PUESTA")]
    )

    assert informe.cambios == []
    incidencia = next(i for i in informe.incidencias if i.tipo == "CLAVE_DUPLICADA_APORTACION")
    assert [d.fila for d in incidencia.detalles] == [0, 1]


def test_clave_vacia_se_avisa() -> None:
    devuelto = aportacion("equipo1.xlsx", {"CLAVE": [""], "ID PUESTA": ["PUE-1"]})
    informe = calcular_informe(
        BASE, "id_key", [devuelto], [ParejaColumnas(destino="id_puesta", origen="ID PUESTA")]
    )
    incidencia = next(i for i in informe.incidencias if i.tipo == "CLAVE_VACIA")
    assert [(d.fila, d.clave) for d in incidencia.detalles] == [(0, "")]


def test_los_detalles_de_una_incidencia_se_acotan() -> None:
    """Con muchas filas repetidas no se manda cada una: sólo las primeras."""
    claves = ["DUP"] * 600
    devuelto = aportacion(
        "equipo1.xlsx", {"CLAVE": claves, "ID PUESTA": [f"v{i}" for i in range(600)]}
    )
    informe = calcular_informe(
        BASE, "id_key", [devuelto], [ParejaColumnas(destino="id_puesta", origen="ID PUESTA")]
    )
    incidencia = next(i for i in informe.incidencias if i.tipo == "CLAVE_DUPLICADA_APORTACION")
    assert incidencia.cantidad == 1  # una sola clave repetida...
    assert len(incidencia.detalles) == 500  # ...pero se acota a 500 filas mostradas


# --- Varios archivos a la vez ----------------------------------------------


def test_varios_archivos_sobre_filas_distintas() -> None:
    """El caso normal del reparto: cada quien llena sus filas."""
    parejas = [ParejaColumnas(destino="id_puesta", origen="ID PUESTA")]
    uno = aportacion("equipo1.xlsx", {"CLAVE": ["SO/AB/001/20260901/0001"], "ID PUESTA": ["A"]})
    dos = aportacion("equipo2.xlsx", {"CLAVE": ["SO/AB/002/20260901/0002"], "ID PUESTA": ["B"]})

    informe = calcular_informe(BASE, "id_key", [uno, dos], parejas)
    assert len(informe.cambios) == 2
    assert informe.estadisticas["conflictos"] == 0
    assert {c.origen for c in informe.cambios} == {"equipo1.xlsx", "equipo2.xlsx"}


def test_dos_archivos_con_el_mismo_valor_no_es_conflicto() -> None:
    parejas = [ParejaColumnas(destino="id_puesta", origen="ID PUESTA")]
    uno = aportacion("equipo1.xlsx", {"CLAVE": ["SO/AB/001/20260901/0001"], "ID PUESTA": ["A"]})
    dos = aportacion("equipo2.xlsx", {"CLAVE": ["SO/AB/001/20260901/0001"], "ID PUESTA": ["A"]})

    informe = calcular_informe(BASE, "id_key", [uno, dos], parejas)
    assert len(informe.cambios) == 1
    assert informe.cambios[0].tipo == TIPO_RELLENO
    assert informe.cambios[0].origen == "equipo1.xlsx, equipo2.xlsx"


def test_dos_archivos_con_valores_distintos_es_conflicto() -> None:
    parejas = [ParejaColumnas(destino="id_puesta", origen="ID PUESTA")]
    uno = aportacion("equipo1.xlsx", {"CLAVE": ["SO/AB/001/20260901/0001"], "ID PUESTA": ["A"]})
    dos = aportacion("equipo2.xlsx", {"CLAVE": ["SO/AB/001/20260901/0001"], "ID PUESTA": ["B"]})

    informe = calcular_informe(BASE, "id_key", [uno, dos], parejas)
    cambio = informe.cambios[0]
    assert cambio.tipo == TIPO_CONFLICTO
    assert [(a.origen, a.valor) for a in cambio.alternativas] == [
        ("equipo1.xlsx", "A"),
        ("equipo2.xlsx", "B"),
    ]
    assert informe.estadisticas["conflictos"] == 1

    # Y no se aplica ninguno mientras nadie decida.
    assert seleccionar(informe.cambios, set()) == []


# --- Selección y aplicación ------------------------------------------------


def test_las_exclusiones_dejan_fuera_cambios_concretos() -> None:
    devuelto = aportacion(
        "equipo1.xlsx",
        {
            "CLAVE": ["SO/AB/001/20260901/0001", "SO/AB/002/20260901/0002"],
            "ID PUESTA": ["PUE-1", "PUE-2"],
            "AUTORIDAD": ["J1", "J2"],
        },
    )
    informe = calcular_informe(BASE, "id_key", [devuelto], PAREJAS)
    assert len(seleccionar(informe.cambios, set())) == 4

    excluido = informe.cambios[0].identificador
    restantes = seleccionar(informe.cambios, {excluido})
    assert len(restantes) == 3
    assert all(c.identificador != excluido for c in restantes)


def test_aplicar_sobre_columnas_vacias() -> None:
    devuelto = aportacion(
        "equipo1.xlsx",
        {"CLAVE": ["SO/AB/002/20260901/0002"], "ID PUESTA": ["PUE-2"], "AUTORIDAD": ["J2"]},
    )
    informe = calcular_informe(BASE, "id_key", [devuelto], PAREJAS)
    resultado = aplicar(BASE, seleccionar(informe.cambios, set()))

    assert resultado.get_column("id_puesta").to_list() == [None, "PUE-2", None]
    assert resultado.get_column("autoridad_puesta").to_list() == [None, "J2", None]
    # El resto del archivo no se toca.
    assert resultado.get_column("nombre_detenido").to_list() == BASE["nombre_detenido"].to_list()
    assert resultado.height == BASE.height
    assert resultado.columns == BASE.columns


def test_aplicar_columna_sin_tipo_porque_venia_entera_vacia() -> None:
    base = pl.DataFrame({"k": ["A"], "vacia": [None]})
    devuelto = aportacion("equipo1.xlsx", {"CLAVE": ["A"], "V": ["texto"]})
    informe = calcular_informe(base, "k", [devuelto], [ParejaColumnas(destino="vacia", origen="V")])
    resultado = aplicar(base, seleccionar(informe.cambios, set()))
    assert resultado.get_column("vacia").to_list() == ["texto"]


def test_aplicar_cuando_el_tipo_no_encaja_pasa_la_columna_a_texto() -> None:
    base = pl.DataFrame({"k": ["A", "B"], "numero": [1, 2]})
    devuelto = aportacion("equipo1.xlsx", {"CLAVE": ["A"], "N": ["no es un número"]})
    informe = calcular_informe(
        base, "k", [devuelto], [ParejaColumnas(destino="numero", origen="N")]
    )
    resultado = aplicar(base, seleccionar(informe.cambios, set()))

    assert resultado.get_column("numero").to_list() == ["no es un número", "2"]


def test_aplicar_sin_cambios_devuelve_la_base_intacta() -> None:
    assert aplicar(BASE, []).equals(BASE)


# --- Validación ------------------------------------------------------------


def test_columna_clave_inexistente() -> None:
    devuelto = aportacion("equipo1.xlsx", {"CLAVE": ["A"], "ID PUESTA": ["x"]})
    with pytest.raises(ColumnaInexistente):
        calcular_informe(BASE, "no_existe", [devuelto], PAREJAS)


def test_columna_de_origen_inexistente() -> None:
    devuelto = aportacion("equipo1.xlsx", {"CLAVE": ["A"], "OTRA": ["x"]})
    with pytest.raises(ColumnaInexistente) as error:
        calcular_informe(BASE, "id_key", [devuelto], PAREJAS)
    assert "equipo1.xlsx" in error.value.mensaje


def test_sin_columnas_que_actualizar() -> None:
    devuelto = aportacion("equipo1.xlsx", {"CLAVE": ["A"]})
    with pytest.raises(ConfiguracionInvalida):
        calcular_informe(BASE, "id_key", [devuelto], [])


def test_una_columna_de_destino_repetida() -> None:
    devuelto = aportacion("equipo1.xlsx", {"CLAVE": ["A"], "X": ["1"], "Y": ["2"]})
    parejas = [
        ParejaColumnas(destino="id_puesta", origen="X"),
        ParejaColumnas(destino="id_puesta", origen="Y"),
    ]
    with pytest.raises(ConfiguracionInvalida) as error:
        calcular_informe(BASE, "id_key", [devuelto], parejas)
    assert "más de una vez" in error.value.mensaje


def test_resolver_un_conflicto_eligiendo_el_archivo() -> None:
    parejas = [ParejaColumnas(destino="id_puesta", origen="ID PUESTA")]
    uno = aportacion("equipo1.xlsx", {"CLAVE": ["SO/AB/001/20260901/0001"], "ID PUESTA": ["A"]})
    dos = aportacion("equipo2.xlsx", {"CLAVE": ["SO/AB/001/20260901/0001"], "ID PUESTA": ["B"]})
    informe = calcular_informe(BASE, "id_key", [uno, dos], parejas)

    resuelto = resolver_conflicto(informe.cambios[0], "equipo2.xlsx")
    assert resuelto.tipo == TIPO_RELLENO
    assert resuelto.valor_nuevo == "B"
    assert resuelto.origen == "equipo2.xlsx"
    assert seleccionar([resuelto], set()) == [resuelto]


def test_resolver_con_un_archivo_que_no_propone_nada() -> None:
    parejas = [ParejaColumnas(destino="id_puesta", origen="ID PUESTA")]
    uno = aportacion("equipo1.xlsx", {"CLAVE": ["SO/AB/001/20260901/0001"], "ID PUESTA": ["A"]})
    dos = aportacion("equipo2.xlsx", {"CLAVE": ["SO/AB/001/20260901/0001"], "ID PUESTA": ["B"]})
    informe = calcular_informe(BASE, "id_key", [uno, dos], parejas)

    with pytest.raises(ConfiguracionInvalida):
        resolver_conflicto(informe.cambios[0], "equipo3.xlsx")


# --- Separar por columna -----------------------------------------------------


def test_agrupa_por_los_valores_distintos_de_una_columna() -> None:
    base = pl.DataFrame({"k": ["1", "2", "3", "4"], "area": ["Norte", "Sur", "Norte", "Sur"]})
    grupos = agrupar_por_columnas(base, ["area"])

    assert [(g.ruta, g.filas) for g in grupos] == [(("Norte",), (0, 2)), (("Sur",), (1, 3))]


def test_agrupar_por_columna_junta_los_vacios_en_un_solo_grupo() -> None:
    base = pl.DataFrame({"k": ["1", "2", "3"], "area": ["Norte", None, ""]})
    grupos = agrupar_por_columnas(base, ["area"])

    vacio = next(g for g in grupos if g.ruta == ("(vacío)",))
    assert vacio.filas == (1, 2)


def test_agrupar_por_columna_columna_inexistente() -> None:
    base = pl.DataFrame({"k": ["1"], "area": ["Norte"]})
    with pytest.raises(ColumnaInexistente):
        agrupar_por_columnas(base, ["no_existe"])


def test_agrupar_por_columna_rechaza_una_columna_con_un_solo_valor() -> None:
    """Separar por una columna que no distingue nada no generaría más que una copia."""
    base = pl.DataFrame({"k": ["1", "2", "3"], "area": ["Norte", "Norte", "Norte"]})
    with pytest.raises(ConfiguracionInvalida):
        agrupar_por_columnas(base, ["area"])


def test_agrupar_por_columna_rechaza_demasiados_valores_distintos() -> None:
    """Una columna casi-clave (como un folio) generaría un archivo por fila."""
    base = pl.DataFrame(
        {
            "k": [str(i) for i in range(MAX_GRUPOS_SEPARAR + 1)],
            "folio": [str(i) for i in range(MAX_GRUPOS_SEPARAR + 1)],
        }
    )
    with pytest.raises(ConfiguracionInvalida) as error:
        agrupar_por_columnas(base, ["folio"])
    assert str(MAX_GRUPOS_SEPARAR) in error.value.mensaje


def test_agrupar_por_dos_columnas_crea_carpeta_y_archivo() -> None:
    """La primera columna es la carpeta; la segunda, el archivo dentro."""
    base = pl.DataFrame(
        {
            "k": ["1", "2", "3", "4"],
            "area": ["Norte", "Norte", "Sur", "Sur"],
            "estatus": ["Activo", "Cerrado", "Activo", "Activo"],
        }
    )
    grupos = agrupar_por_columnas(base, ["area", "estatus"])

    assert [(g.ruta, g.filas) for g in grupos] == [
        (("Norte", "Activo"), (0,)),
        (("Norte", "Cerrado"), (1,)),
        (("Sur", "Activo"), (2, 3)),
    ]


def test_agrupar_por_dos_columnas_rechaza_la_misma_columna_dos_veces() -> None:
    base = pl.DataFrame({"k": ["1", "2"], "area": ["Norte", "Sur"]})
    with pytest.raises(ConfiguracionInvalida) as error:
        agrupar_por_columnas(base, ["area", "area"])
    assert "distintas" in error.value.mensaje


def test_agrupar_por_columnas_rechaza_mas_de_dos() -> None:
    base = pl.DataFrame({"k": ["1"], "area": ["Norte"], "estatus": ["Activo"]})
    with pytest.raises(ConfiguracionInvalida):
        agrupar_por_columnas(base, ["k", "area", "estatus"])


def test_agrupar_por_dos_columnas_valida_la_primera_antes_que_la_combinacion() -> None:
    """Si ya la primera columna (la carpeta) no sirve, no hace falta mirar la segunda."""
    base = pl.DataFrame(
        {"k": ["1", "2", "3"], "area": ["Norte", "Norte", "Norte"], "estatus": ["A", "B", "C"]}
    )
    with pytest.raises(ConfiguracionInvalida) as error:
        agrupar_por_columnas(base, ["area", "estatus"])
    assert "«area»" in error.value.mensaje


def test_agrupar_por_dos_columnas_rechaza_demasiadas_combinaciones() -> None:
    """Aunque cada columna por separado tenga pocos valores, la combinación puede
    dispararse: 20 áreas x 20 estatus son 400 archivos, más del tope."""
    base = pl.DataFrame(
        {
            "k": [str(i) for i in range(400)],
            "area": [f"area-{i % 20}" for i in range(400)],
            "estatus": [f"estatus-{i // 20}" for i in range(400)],
        }
    )
    with pytest.raises(ConfiguracionInvalida) as error:
        agrupar_por_columnas(base, ["area", "estatus"])
    assert "combinación" in error.value.mensaje


# --- El informe sin recorrer cada fila en Python -------------------------------------


def _cambios_fila_a_fila(
    columna: str,
    columna_base: pl.Series,
    columna_nueva: pl.Series,
    filas_base: Any,
    filas_nuevas: Any,
    claves_originales: pl.Series,
    origen: str,
    permitir_borrado: bool,
) -> list[Cambio]:
    """La implementación de antes, fila a fila, para comparar."""
    canon_base, canon_nueva = canonizar_par(columna_base, columna_nueva)
    actuales = canon_base.gather(filas_base).to_list()
    nuevos = canon_nueva.gather(filas_nuevas).to_list()
    cambios = []
    for posicion, (actual, nuevo) in enumerate(zip(actuales, nuevos, strict=True)):
        tipo = consolidacion._clasificar(actual, nuevo)
        if tipo is None or (tipo == TIPO_BORRADO and not permitir_borrado):
            continue
        fila_base = int(filas_base[posicion])
        cambios.append(
            Cambio(
                fila_base=fila_base,
                clave=claves_originales[fila_base],
                columna=columna,
                valor_actual=actual,
                valor_nuevo=nuevo,
                tipo=tipo,
                origen=origen,
                valor_crudo=columna_nueva[int(filas_nuevas[posicion])],
            )
        )
    return cambios


def _al_azar(semilla: int, filas: int) -> tuple[pl.DataFrame, list[Aportacion]]:
    import random

    azar = random.Random(semilla)
    valores = ["", "ana", "ANA", " ana ", "luis", "1", "1.0", "01/09/2026", "2026-09-01"]

    def columna() -> list[Any]:
        return [azar.choice([*valores, None]) for _ in range(filas)]

    claves = [f"F{azar.randrange(filas):04d}" for _ in range(filas)]
    base = pl.DataFrame(
        {
            "CLAVE": claves,
            "NOMBRE": columna(),
            "FECHA": [
                azar.choice([None, dt.date(2026, 9, 1), dt.date(2026, 1, 2)]) for _ in range(filas)
            ],
            "IMPORTE": [azar.choice([None, 1.0, 2.5, 0.0]) for _ in range(filas)],
        }
    )
    aportaciones = [
        Aportacion(
            nombre=f"devuelto{numero}.xlsx",
            datos=pl.DataFrame(
                {
                    "CLAVE": azar.sample(claves, filas // 2),
                    "NOMBRE": columna()[: filas // 2],
                    "FECHA": columna()[: filas // 2],
                    "IMPORTE": [azar.choice(["", "1", "2.50", None]) for _ in range(filas // 2)],
                }
            ),
            columna_clave="CLAVE",
        )
        for numero in range(3)
    ]
    return base, aportaciones


@pytest.mark.parametrize("borrar", [False, True])
@pytest.mark.parametrize("repetidas", [False, True])
@pytest.mark.parametrize("semilla", range(4))
def test_el_informe_da_lo_mismo_que_fila_a_fila(
    monkeypatch: pytest.MonkeyPatch, semilla: int, borrar: bool, repetidas: bool
) -> None:
    """Recorrer cada fila emparejada en Python (contra la regla 2 de rendimiento)
    costaba 2,4 s con un millón de cambios. El informe nuevo es idéntico."""
    base, aportaciones = _al_azar(semilla, 400)
    parejas = [ParejaColumnas(origen=c, destino=c) for c in ("NOMBRE", "FECHA", "IMPORTE")]
    opciones = OpcionesConsolidacion(
        permitir_borrado=borrar, aplicar_a_clave_repetida_base=repetidas
    )
    nuevo = calcular_informe(base, "CLAVE", aportaciones, parejas, opciones)
    monkeypatch.setattr(consolidacion, "_cambios_de_pareja", _cambios_fila_a_fila)
    antes = calcular_informe(base, "CLAVE", aportaciones, parejas, opciones)
    assert nuevo.cambios
    assert nuevo == antes

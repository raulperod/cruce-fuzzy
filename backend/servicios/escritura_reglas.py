"""Escribe en una hoja de Excel las reglas de captura ya planificadas.

Pone las validaciones de datos y el formato condicional que calculó
`reglas_validacion.planificar`, la hoja oculta con las listas y, si se pide, la
protección de la hoja. Se trabaja sobre una copia del libro: nunca sobre el
archivo que subió la persona usuaria (regla de seguridad 10).
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import PatternFill
from openpyxl.styles import Protection as ProteccionCelda
from openpyxl.utils import get_column_letter
from openpyxl.utils.cell import range_boundaries
from openpyxl.worksheet.cell_range import MultiCellRange
from openpyxl.worksheet.datavalidation import DataValidation

from errores import ArchivoCorrupto, ConfiguracionInvalida
from modelos.reglas import OpcionesReglas
from servicios.comentarios_hilo import leer_hilos, restaurar_hilos
from servicios.escritura_base import (
    _NS_HOJA,
    _NS_X14,
    _NS_XM,
    _abrir_libro,
    _escribir_dato,
    _restaurar_x14,
    _xml_de_hoja,
    verificar_correspondencia,
)
from servicios.proteccion_excel import proteger_hoja, proteger_libro
from servicios.reglas_validacion import PlanReglas, RellenoPlan, planificar
from servicios.vinculos_externos import leer_vinculos, restaurar_vinculos

registro = logging.getLogger("cruce_fuzzy.escritura_reglas")

_MAX_FILA_EXCEL = 1_048_576
_MAX_COLUMNA_EXCEL = 16_384
NOMBRE_BASE_HOJA_LISTAS = "Reglas_listas"
SIN_FILAS = "El archivo no tiene filas de datos: no hay dónde poner reglas."

_Rectangulo = tuple[int, int, int, int]  # columna mínima, fila mínima, columna máxima, fila máxima


@dataclass(frozen=True)
class Proteccion:
    contrasena: str = field(repr=False)
    columnas_captura: frozenset[int]  # índices base 1


@dataclass(frozen=True)
class ResultadoReglas:
    sustituidas: int
    plan: PlanReglas


def nombre_hoja_listas(libro: Any) -> str:
    """`Reglas_listas`, o `Reglas_listas2`, `Reglas_listas3`… si ya existe."""
    existentes = {nombre.lower() for nombre in libro.sheetnames}
    nombre, numero = NOMBRE_BASE_HOJA_LISTAS, 1
    while nombre.lower() in existentes:
        numero += 1
        nombre = f"{NOMBRE_BASE_HOJA_LISTAS}{numero}"
    return nombre


def _rectangulo(rango: str) -> _Rectangulo:
    min_col, min_fila, max_col, max_fila = range_boundaries(rango)
    return (
        min_col or 1,
        min_fila or 1,
        max_col or _MAX_COLUMNA_EXCEL,
        max_fila or _MAX_FILA_EXCEL,
    )


def _texto_rectangulo(r: _Rectangulo) -> str:
    inicio = f"{get_column_letter(r[0])}{r[1]}"
    fin = f"{get_column_letter(r[2])}{r[3]}"
    return inicio if inicio == fin else f"{inicio}:{fin}"


def _restar_columna(
    r: _Rectangulo, columna: int, primera_fila: int, ultima_fila: int
) -> list[_Rectangulo]:
    """Lo que queda de ``r`` sin las filas de datos de ``columna``."""
    c1, f1, c2, f2 = r
    if not (c1 <= columna <= c2 and f1 <= ultima_fila and f2 >= primera_fila):
        return [r]
    quedan: list[_Rectangulo] = []
    if columna > c1:
        quedan.append((c1, f1, columna - 1, f2))
    if columna < c2:
        quedan.append((columna + 1, f1, c2, f2))
    if f1 < primera_fila:
        quedan.append((columna, f1, columna, primera_fila - 1))
    if f2 > ultima_fila:
        quedan.append((columna, ultima_fila + 1, columna, f2))
    return quedan


def _sin_columnas(
    sqref: str, columnas: Iterable[int], primera_fila: int, ultima_fila: int
) -> tuple[str, bool]:
    """``sqref`` sin las filas de datos de ``columnas``, y si se quitó algo."""
    columnas = list(columnas)
    partes: list[str] = []
    tocado = False
    for rango in sqref.split():
        pendientes = [_rectangulo(rango)]
        for columna in columnas:
            pendientes = [
                resto
                for r in pendientes
                for resto in _restar_columna(r, columna, primera_fila, ultima_fila)
            ]
        if pendientes == [_rectangulo(rango)]:
            partes.append(rango)
        else:
            tocado = True
            partes.extend(_texto_rectangulo(r) for r in pendientes)
    return " ".join(partes), tocado


def _quitar_validaciones(
    hoja: Any, columnas: list[int], primera_fila: int, ultima_fila: int
) -> int:
    """Quita de las validaciones previas lo que cae en las filas de datos de
    ``columnas``; el resto de cada una se queda. Devuelve cuántas se tocaron."""
    afectadas = 0
    conservadas = []
    for validacion in hoja.data_validations.dataValidation:
        nuevo, tocado = _sin_columnas(str(validacion.sqref), columnas, primera_fila, ultima_fila)
        if tocado:
            afectadas += 1
            if not nuevo:
                continue
            validacion.sqref = MultiCellRange(nuevo)
        conservadas.append(validacion)
    hoja.data_validations.dataValidation = conservadas
    return afectadas


def _crear_hoja_listas(libro: Any, plan: PlanReglas) -> None:
    hoja_listas = libro.create_sheet(nombre_hoja_listas(libro))
    hoja_listas.sheet_state = "hidden"
    for posicion, opciones in enumerate(plan.listas, start=1):
        for fila, opcion in enumerate(opciones, start=1):
            _escribir_dato(hoja_listas.cell(row=fila, column=posicion), opcion)


def _relleno(relleno: RellenoPlan) -> PatternFill:
    """El relleno de una regla de formato condicional. El sólido, exactamente como antes
    de las tramas (los dos colores, el del fondo); una trama, con su color y el fondo."""
    if relleno.tipo == "solid":
        fondo = "FF" + relleno.color_fondo
        return PatternFill(fill_type="solid", start_color=fondo, end_color=fondo)
    return PatternFill(
        fill_type=relleno.tipo,
        fgColor="FF" + relleno.color_trama,
        bgColor="FF" + relleno.color_fondo,
    )


def _poner_formato_condicional(
    hoja: Any, plan: PlanReglas, primera_fila: int, ultima_fila: int
) -> None:
    """Las reglas nuevas, por delante de las que ya había (en cada columna, el error,
    luego el bloqueo y al final el campo pendiente, todas con «parar si es verdad»: una
    celda vacía bloqueada u obligatoria se ve con su aviso, no con la marca). Todas se
    renumeran, para que ninguna prioridad se repita."""
    nuevas: list[tuple[str, FormulaRule]] = []
    for columna in plan.columnas:
        rango = f"{columna.letra}{primera_fila}:{columna.letra}{ultima_fila}"
        for formula, relleno in (
            (columna.formula_error, columna.relleno_error),
            (columna.formula_bloqueada, columna.relleno_bloqueada),
            (columna.formula_pendiente, columna.relleno_pendiente),
        ):
            if formula is not None and relleno is not None:
                nuevas.append(
                    (
                        rango,
                        FormulaRule(formula=[formula], stopIfTrue=True, fill=_relleno(relleno)),
                    )
                )
    if not nuevas:
        return
    previas = [
        (str(conjunto.sqref), regla)
        for conjunto in hoja.conditional_formatting
        for regla in conjunto.rules
    ]
    previas.sort(key=lambda par: par[1].priority or 0)
    for numero, (_, regla) in enumerate(nuevas, start=1):
        regla.priority = numero
    for numero, (_, regla) in enumerate(previas, start=len(nuevas) + 1):
        regla.priority = numero
    hoja.conditional_formatting._cf_rules.clear()
    for rango, regla in [*nuevas, *previas]:
        hoja.conditional_formatting.add(rango, regla)
    hoja.conditional_formatting.max_priority = len(nuevas) + len(previas)


def _proteger(
    libro: Any,
    hoja: Any,
    plan: PlanReglas,
    primera_fila: int,
    ultima_fila: int,
    proteccion: Proteccion,
) -> None:
    abiertas = {c.indice for c in plan.columnas} | set(proteccion.columnas_captura)
    # Una sola vez: `max_row` recorre toda la hoja en cada consulta.
    filas, columnas = max(hoja.max_row, ultima_fila), hoja.max_column
    desbloqueada = ProteccionCelda(locked=False)
    bloqueada = ProteccionCelda(locked=True)
    for fila in hoja.iter_rows(min_row=1, max_row=filas, max_col=columnas):
        for celda in fila:
            es_dato = celda.column in abiertas and celda.row >= primera_fila
            if es_dato and celda.row <= ultima_fila:
                celda.protection = desbloqueada
            elif celda.protection.locked is False:
                celda.protection = bloqueada
    # El estilo de una columna o de una fila entera vale para sus celdas sin escribir,
    # también las de debajo de los datos: si el original las dejaba desbloqueadas, se
    # podría escribir ahí con la hoja protegida.
    for dimension in [*hoja.column_dimensions.values(), *hoja.row_dimensions.values()]:
        if dimension.protection.locked is False:
            dimension.protection = bloqueada
    proteger_hoja(hoja, proteccion.contrasena)
    proteger_libro(libro, proteccion.contrasena)


def aplicar_reglas(
    libro: Any,
    hoja: Any,
    plan: PlanReglas,
    ultima_fila: int,
    proteccion: Proteccion | None,
    *,
    fila_cabecera: int = 1,
) -> int:
    """Escribe el plan en ``hoja``. Devuelve cuántas validaciones previas se
    sustituyeron (total o parcialmente). El plan se hizo con la misma ``fila_cabecera``."""
    primera_fila = fila_cabecera + 1
    # Antes de crear la hoja de listas: el plan se hizo con el nombre libre.
    if plan.listas:
        _crear_hoja_listas(libro, plan)

    con_validacion = [c for c in plan.columnas if c.validacion is not None]
    sustituidas = _quitar_validaciones(
        hoja, [c.indice for c in con_validacion], primera_fila, ultima_fila
    )
    for columna in con_validacion:
        v = columna.validacion
        assert v is not None
        hoja.add_data_validation(
            DataValidation(
                type=v.tipo,
                operator=v.operador,
                formula1=v.formula1,
                formula2=v.formula2,
                allow_blank=v.permitir_blancos,
                showErrorMessage=True,
                errorStyle="stop",
                errorTitle=v.titulo_error,
                error=v.mensaje_error,
                showInputMessage=bool(v.titulo_ayuda or v.mensaje_ayuda),
                promptTitle=v.titulo_ayuda or None,
                prompt=v.mensaje_ayuda or None,
                sqref=f"{columna.letra}{primera_fila}:{columna.letra}{ultima_fila}",
            )
        )

    _poner_formato_condicional(hoja, plan, primera_fila, ultima_fila)
    if proteccion is not None:
        _proteger(libro, hoja, plan, primera_fila, ultima_fila, proteccion)
    return sustituidas


def contar_validaciones_previas(
    ruta: Path, hoja: str, indices: Iterable[int], ultima_fila: int, *, fila_cabecera: int = 1
) -> int:
    """Cuántas validaciones del libro (normales y «x14») caen en las filas de
    datos de esas columnas, leyendo el XML y sin cargar el libro."""
    xml = _xml_de_hoja(ruta, hoja)
    if xml is None:
        return 0
    columnas = list(indices)
    rangos = [nodo.get("sqref", "") for nodo in xml.iter(f"{{{_NS_HOJA}}}dataValidation")]
    for nodo in xml.iter(f"{{{_NS_X14}}}dataValidation"):
        rangos.append(nodo.findtext(f"{{{_NS_XM}}}sqref") or "")
    return sum(
        1 for sqref in rangos if _sin_columnas(sqref, columnas, fila_cabecera + 1, ultima_fila)[1]
    )


def posiciones_de_captura(columnas_base: list[str], nombres: list[str]) -> frozenset[int]:
    posiciones = set()
    for nombre in nombres:
        if nombre not in columnas_base:
            raise ConfiguracionInvalida(
                f"Una de las columnas para capturar («{nombre}») no está en el archivo. "
                "Elija sólo columnas del archivo."
            )
        posiciones.add(columnas_base.index(nombre) + 1)
    return frozenset(posiciones)


def escribir_con_reglas(
    ruta_origen: Path,
    hoja_activa: str,
    columnas_base: list[str],
    total_filas: int,
    opciones: OpcionesReglas,
    destino: Path,
    *,
    fila_cabecera: int = 1,
) -> ResultadoReglas:
    """Copia el libro a ``destino`` con las reglas de captura escritas."""
    if total_filas < 1:
        raise ConfiguracionInvalida(SIN_FILAS)
    if ruta_origen.suffix.lower() != ".xlsx":
        raise ConfiguracionInvalida(
            "Para escribir las reglas, el archivo debe ser .xlsx. "
            "Vuelva a guardarlo en ese formato."
        )
    try:
        libro = _abrir_libro(ruta_origen)
    except Exception as error:
        raise ArchivoCorrupto(
            "No se pudo abrir el archivo para escribir las reglas.",
            detalle=str(error)[:300],
        ) from error

    try:
        if hoja_activa not in libro.sheetnames:
            raise ConfiguracionInvalida(f"La hoja '{hoja_activa}' ya no está en el archivo.")
        hoja = libro[hoja_activa]
        verificar_correspondencia(hoja, columnas_base, "del archivo", fila_cabecera=fila_cabecera)
        plan = planificar(
            opciones.reglas, columnas_base, nombre_hoja_listas(libro), fila_cabecera=fila_cabecera
        )

        proteccion: Proteccion | None = None
        if opciones.proteger:
            assert opciones.contrasena is not None
            proteccion = Proteccion(
                opciones.contrasena.get_secret_value(),
                posiciones_de_captura(columnas_base, opciones.columnas_captura),
            )
        # Primero lo «x14»: así las validaciones que Excel guardaba aparte se
        # sustituyen igual que las demás, y el formato condicional se renumera entero.
        _restaurar_x14(libro, ruta_origen)
        sustituidas = aplicar_reglas(
            libro, hoja, plan, total_filas + fila_cabecera, proteccion, fila_cabecera=fila_cabecera
        )
        libro.save(destino)
    finally:
        libro.close()
    restaurar_hilos(leer_hilos(ruta_origen), destino)
    restaurar_vinculos(leer_vinculos(ruta_origen), destino)

    registro.info(
        "reglas escritas: %d reglas en %d columnas, %d validaciones previas sustituidas",
        plan.reglas,
        plan.columnas_con_reglas,
        sustituidas,
    )
    return ResultadoReglas(sustituidas, plan)


__all__ = [
    "SIN_FILAS",
    "Proteccion",
    "ResultadoReglas",
    "aplicar_reglas",
    "contar_validaciones_previas",
    "escribir_con_reglas",
    "nombre_hoja_listas",
    "posiciones_de_captura",
]

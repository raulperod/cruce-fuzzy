"""«Poner reglas de captura»: escribir en una copia del archivo las reglas de Excel
(listas, rangos, dependencias entre columnas) con las que se capturarán los datos.

El archivo se sube a la ranura ``a`` de la sesión propia de la tarea con el endpoint de
siempre. Nada de aquí escribe sobre el archivo subido: el resultado es una copia
nueva, siempre ``.xlsx`` (un ``.csv`` o un ``.xls`` salen como libro de sólo datos).

La copia se genera en segundo plano con ``rutas/generacion.py``. La contraseña de
protección, si la hay, se saca de su ``SecretStr`` sólo al escribir (dentro de
``escribir_con_reglas``) y nunca llega a un registro, a un apunte ni a una respuesta.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from pathlib import Path

import polars as pl
from fastapi import APIRouter, status

from config import ajustes
from errores import ConfiguracionInvalida
from modelos.cruce import Progreso, RespuestaLanzamientoTarea
from modelos.reglas import (
    OpcionesReglas,
    OpcionesReglasPeticion,
    RespuestaColumnasReglas,
    RespuestaRevisarReglas,
)
from modelos.salida import RespuestaSalida
from rutas.dependencias import ApuntadorActual, SesionActual
from rutas.generacion import (
    huella_parquets,
    lanzar_generacion,
    progreso_generacion,
    resultado_generacion,
)
from servicios.escritura_reglas import (
    NOMBRE_BASE_HOJA_LISTAS,
    SIN_FILAS,
    contar_validaciones_previas,
    escribir_con_reglas,
    posiciones_de_captura,
)
from servicios.generacion_salida import escribir_xlsx
from servicios.imagenes import aviso_de_dibujos
from servicios.peso import (
    CeldasDeCopia,
    celdas_de_la_copia,
    comprobar_tope_copia,
    es_exclusiva,
    peso_openpyxl,
)
from servicios.reglas_validacion import PlanReglas, avisos_por_tipos, planificar
from servicios.sesiones import ArchivoSesion

registro = logging.getLogger("cruce_fuzzy.reglas")
router = APIRouter(prefix="/sesion/{id_sesion}/reglas", tags=["reglas"])

RANURA = "a"
TRABAJO = "reglas"


def _sale_sin_formato(archivo: ArchivoSesion) -> bool:
    return archivo.extension != ".xlsx"


def _validar(archivo: ArchivoSesion, opciones: OpcionesReglas) -> PlanReglas:
    """Comprueba la petición contra las cabeceras del archivo, sin leer datos.

    Se hace antes de poner nada en cola ni apuntar: un error sale al lanzar, con el
    envoltorio de siempre, y no a mitad de la tarea.
    """
    if archivo.filas < 1:
        raise ConfiguracionInvalida(SIN_FILAS)
    cabeceras = archivo.nombres_columnas
    plan = planificar(
        opciones.reglas, cabeceras, NOMBRE_BASE_HOJA_LISTAS, fila_cabecera=archivo.fila_cabecera
    )
    posiciones_de_captura(cabeceras, opciones.columnas_captura)
    return plan


def _comprobar_tope(archivo: ArchivoSesion, copia: CeldasDeCopia) -> None:
    if archivo.filas > ajustes.max_filas_excel:
        raise ConfiguracionInvalida(
            f"El archivo tiene {archivo.filas:,} filas y Excel admite como máximo "
            f"{ajustes.max_filas_excel:,}. Divida el archivo antes de poner las reglas.".replace(
                ",", " "
            )
        )
    # El mismo tope y el mismo código (``DEMASIADAS_CELDAS``) que las demás copias con
    # openpyxl (con el libro entero, que openpyxl abre). Aquí no hay salida sin
    # formato: las reglas viven en el formato.
    comprobar_tope_copia(
        copia,
        "El archivo",
        "escribirle reglas",
        "Divídalo en varios archivos.",
    )


@router.get("/columnas", response_model=RespuestaColumnasReglas)
def columnas(sesion: SesionActual) -> RespuestaColumnasReglas:
    """Las columnas del archivo, sus filas de datos y si el resultado perderá su formato."""
    archivo = sesion.archivo(RANURA)
    return RespuestaColumnasReglas(
        columnas=archivo.nombres_columnas,
        filas=archivo.filas,
        sale_sin_formato=_sale_sin_formato(archivo),
    )


@router.post("/revisar", response_model=RespuestaRevisarReglas)
async def revisar(sesion: SesionActual, opciones: OpcionesReglasPeticion) -> RespuestaRevisarReglas:
    """Cuántas reglas y columnas saldrían, los avisos y cuántas validaciones que ya
    tiene el libro se reemplazarían. No escribe nada y no se apunta."""
    archivo = sesion.archivo(RANURA)

    def calcular() -> RespuestaRevisarReglas:
        plan = _validar(archivo, opciones)
        sustituidas = 0
        if archivo.extension == ".xlsx":
            sustituidas = contar_validaciones_previas(
                sesion.ruta_origen(RANURA, archivo.extension),
                archivo.hoja_activa or "",
                [c.indice for c in plan.columnas if c.validacion is not None],
                archivo.filas + archivo.fila_cabecera,
                fila_cabecera=archivo.fila_cabecera,
            )
        return RespuestaRevisarReglas(
            reglas=plan.reglas,
            columnas_con_reglas=plan.columnas_con_reglas,
            sustituidas=sustituidas,
            avisos=plan.avisos
            + avisos_por_tipos(
                opciones.reglas,
                {str(c["nombre"]): str(c["tipo"]) for c in archivo.columnas},
                es_csv=archivo.extension == ".csv",
            ),
        )

    return await asyncio.to_thread(calcular)


@router.post(
    "/generar", response_model=RespuestaLanzamientoTarea, status_code=status.HTTP_202_ACCEPTED
)
def generar(
    sesion: SesionActual, apuntador: ApuntadorActual, opciones: OpcionesReglasPeticion
) -> RespuestaLanzamientoTarea:
    """Pone en cola la copia con las reglas (véase ``rutas/generacion.py``). Se sirve
    con ``GET /descargas/{id}``, que la borra al entregarla."""
    archivo = sesion.archivo(RANURA)
    plan = _validar(archivo, opciones)
    # Un .xlsx se copia entero con openpyxl; un .csv o un .xls pasan antes a un libro
    # sólo con los datos (sin estimación del libro: ``None``).
    copia = celdas_de_la_copia(archivo, sesion.ruta_origen(RANURA, archivo.extension))
    _comprobar_tope(archivo, copia)
    base = Path(archivo.nombre_mostrado).stem[:60] or "archivo"
    # Se escribe con openpyxl celda a celda (también un .csv o un .xls, tras pasarlo a
    # un libro de datos): por las celdas del libro (spec de las dos colas, §4).
    celdas = copia.cifra

    def escribir(destino: Path) -> int:
        if archivo.extension == ".xlsx":
            escribir_con_reglas(
                sesion.ruta_origen(RANURA, archivo.extension),
                archivo.hoja_activa or "",
                archivo.nombres_columnas,
                archivo.filas,
                opciones,
                destino,
                fila_cabecera=archivo.fila_cabecera,
            )
            return archivo.filas
        # .csv y .xls: primero un libro sólo con los datos, y a él las reglas.
        hoja = (archivo.hoja_activa or "Datos")[:31]
        temporal = sesion.ruta_descarga(secrets.token_urlsafe(12), ".xlsx")
        try:
            escribir_xlsx(
                pl.read_parquet(sesion.ruta_parquet(RANURA)),
                temporal,
                nombre_hoja=hoja,
                max_filas=ajustes.max_filas_excel,
            )
            escribir_con_reglas(
                temporal, hoja, archivo.nombres_columnas, archivo.filas, opciones, destino
            )
        finally:
            temporal.unlink(missing_ok=True)
        return archivo.filas

    respuesta = lanzar_generacion(
        apuntador,
        sesion,
        escribir,
        nombre=f"{base}_con_reglas.xlsx",
        extension=".xlsx",
        trabajo=TRABAJO,
        # Cuántas reglas y columnas, nunca cuáles; la contraseña, sólo si hay (0 o 1).
        detalle={
            "archivos": [archivo.nombre_mostrado],
            "formato": "xlsx",
            "reglas": plan.reglas,
            "columnas_con_reglas": plan.columnas_con_reglas,
            "protegida": 1 if opciones.proteger else 0,
        },
        huella=lambda: huella_parquets(sesion, (RANURA,)),
        mensaje_caducado=(
            "El archivo cambió mientras se preparaba la descarga: vuelva a revisar las reglas."
        ),
        peso=peso_openpyxl(celdas),
        cifra=celdas,
        exclusiva=es_exclusiva(celdas),
        aviso=lambda: aviso_de_dibujos(sesion.ruta_origen(RANURA, archivo.extension)),
    )
    registro.info(
        "reglas encoladas: %d filas, %d reglas, %d columnas, formato %s",
        archivo.filas,
        plan.reglas,
        plan.columnas_con_reglas,
        archivo.extension,
    )
    return respuesta


@router.get("/generar/{id_generacion}/progreso", response_model=Progreso)
def progreso_generar(sesion: SesionActual, id_generacion: str) -> Progreso:
    return progreso_generacion(sesion, id_generacion, TRABAJO)


@router.get("/generar/{id_generacion}/resultado", response_model=RespuestaSalida)
def resultado_generar(sesion: SesionActual, id_generacion: str) -> RespuestaSalida:
    """El archivo ya generado, listo para descargar por /descargas/{id_generacion}."""
    return resultado_generacion(sesion, id_generacion, TRABAJO)

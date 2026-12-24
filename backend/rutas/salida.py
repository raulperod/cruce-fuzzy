"""Vista previa del resultado, generación del archivo y descarga."""

from __future__ import annotations

import asyncio
import contextlib
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import polars as pl
from fastapi import APIRouter, status
from fastapi.responses import FileResponse
from starlette.types import Receive, Scope, Send

from config import ajustes
from errores import ColumnaInexistente, DecisionNoValida, RecursoNoEncontrado
from modelos.cruce import Progreso, RespuestaLanzamientoTarea
from modelos.salida import (
    CandidatoSalida,
    ConteosCruce,
    DecisionEntrada,
    DetalleFilaPrevia,
    RespuestaCandidatos,
    RespuestaSalida,
    RespuestaVistaPrevia,
    SeleccionColumnas,
    SolicitudCandidatos,
    SolicitudSalida,
    SolicitudVistaPrevia,
)
from rutas.cruce import leer_datos, resultado_completado
from rutas.dependencias import ApuntadorActual, SesionActual
from rutas.generacion import (
    huella_parquets,
    lanzar_generacion,
    progreso_generacion,
    resultado_generacion,
)
from servicios.cruce_fuzzy import (
    ESTADO_CRUZADO,
    ESTADO_SIN_CRUCE,
    CandidatosB,
    ExactosLado,
    ResultadoCruce,
    mejores_candidatos,
    motivo_sin_cruce,
    preparar_candidatos_b,
    preparar_exactos,
)
from servicios.cruce_varios import (
    Parecidos,
    VariosB,
    mejores_candidatos_varios,
    parecidos_con_todo_b,
    preparar_varios_b,
)
from servicios.generacion_salida import (
    FILTRO_DUDOSO,
    construir_resultado,
    escribir,
    filtrar_tabla,
)
from servicios.normalizacion import a_texto
from servicios.peso import peso_descarga
from servicios.revision_cruce import (
    REVISION_QUITADA,
    Decision,
    aplicar_decisiones,
    buscar_candidatos,
    buscar_candidatos_varios,
)
from servicios.sesiones import Sesion

# Cuántas filas de B se ofrecen al revisar una de A, sin buscar y buscando.
_CANDIDATOS = 5
_CANDIDATOS_BUSCANDO = 20

router = APIRouter(prefix="/sesion/{id_sesion}/cruce/{id_tarea}", tags=["salida"])
router_descargas = APIRouter(prefix="/sesion/{id_sesion}/descargas", tags=["salida"])

_PATRON_DESCARGA = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_TIPOS = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv; charset=utf-8",
    "zip": "application/zip",
}


def _validar_columnas(sesion: Sesion, seleccion: SeleccionColumnas) -> None:
    for ranura, columnas in (("a", seleccion.columnas_a), ("b", seleccion.columnas_b)):
        if not columnas:
            continue
        disponibles = set(sesion.archivo(ranura).nombres_columnas)
        faltan = [nombre for nombre in columnas if nombre not in disponibles]
        if faltan:
            raise ColumnaInexistente(
                f"Estas columnas no existen en el Archivo {ranura.upper()}: "
                + ", ".join(faltan[:5])
            )


def _leer_columnas(sesion: Sesion, ranura: str, columnas: list[str]) -> pl.DataFrame:
    """Lee del Parquet únicamente las columnas pedidas, con todas sus filas."""
    if not columnas:
        return pl.DataFrame()
    return pl.read_parquet(sesion.ruta_parquet(ranura), columns=columnas)


def _pesos(resultado: ResultadoCruce) -> list[int]:
    return [dato.peso for dato in resultado.datos]


def _comprobar_archivos(sesion: Sesion, resultado: ResultadoCruce) -> None:
    if huella_parquets(sesion, ("a", "b")) != resultado.huella:
        raise DecisionNoValida(
            "Los archivos cambiaron después de cruzar y lo que revisó ya no les "
            "corresponde. Vuelva a cruzar."
        )


def _tabla_revisada(
    sesion: Sesion, resultado: ResultadoCruce, decisiones: list[DecisionEntrada]
) -> pl.DataFrame:
    """La tabla del cruce con lo decidido a mano (``servicios/revision_cruce.py``).

    Con el resultado abierto se puede volver a subir un archivo: si ya no es el del
    cruce, las filas elegidas serían otras, así que se dice en vez de adivinar.
    """
    if decisiones:
        _comprobar_archivos(sesion, resultado)

    return aplicar_decisiones(
        resultado.tabla,
        [Decision(d.indice_a, d.accion, d.indice_b) for d in decisiones],
        lambda: leer_datos(sesion, "a", resultado.datos),
        lambda: leer_datos(sesion, "b", resultado.datos),
        resultado.config,
        _pesos(resultado),
    )


def _dudosas(resultado: ResultadoCruce, revisada: pl.DataFrame) -> pl.DataFrame:
    """Las dudosas del programa, con lo decidido. Salen de la tabla original: si decidir
    una la sacara de la lista, las demás cambiarían de sitio mientras se revisan."""
    originales = filtrar_tabla(
        resultado.tabla, estado=FILTRO_DUDOSO, umbral=resultado.config.umbral
    )
    return revisada[originales.get_column("indice_a")]


def _incompletas(resultado: ResultadoCruce, revisada: pl.DataFrame) -> pl.DataFrame:
    """Las que el programa cruzó sin poder comparar todos los datos, con lo decidido."""
    if len(resultado.datos) < 2:
        return revisada.clear()
    originales = resultado.tabla.filter(pl.col("comparados") < len(resultado.datos))
    return revisada[originales.get_column("indice_a")]


def _filtrar_revisada(
    resultado: ResultadoCruce, revisada: pl.DataFrame, solicitud: SolicitudVistaPrevia
) -> pl.DataFrame:
    if solicitud.fila is not None:
        return revisada.filter(pl.col("indice_a") == solicitud.fila)
    if solicitud.estado == "DUDOSO":
        return _dudosas(resultado, revisada)
    if solicitud.estado == "INCOMPLETO":
        return _incompletas(resultado, revisada)
    if solicitud.estado == "REVISADO":
        return revisada.filter(pl.col("revision").is_not_null())
    return filtrar_tabla(revisada, estado=None if solicitud.estado == "TODOS" else solicitud.estado)


def _contar(resultado: ResultadoCruce, revisada: pl.DataFrame) -> ConteosCruce:
    cruzadas = int((revisada.get_column("estado") == ESTADO_CRUZADO).sum())
    dudosas = _dudosas(resultado, revisada).get_column("revision")
    return ConteosCruce(
        cruzadas=cruzadas,
        sin_cruce=revisada.height - cruzadas,
        dudosas=len(dudosas),
        dudosas_revisadas=dudosas.count(),
        incompletas=_incompletas(resultado, revisada).height,
        revisadas=revisada.get_column("revision").count(),
    )


def _b_preparado(sesion: Sesion, resultado: ResultadoCruce) -> CandidatosB | VariosB:
    """B listo para buscar en él. Se guarda con el resultado, atado a su archivo: si se
    vuelve a subir B o se cambia su hoja, la huella cambia y se prepara de nuevo."""
    huella = huella_parquets(sesion, ("b",))
    guardado = resultado.candidatos_b
    if guardado is None or guardado[0] != huella:
        datos_b = leer_datos(sesion, "b", resultado.datos)
        guardado = (
            huella,
            preparar_candidatos_b(datos_b[0], resultado.config)
            if len(datos_b) == 1
            else preparar_varios_b(datos_b, resultado.config),
        )
        resultado.candidatos_b = guardado
    preparado: CandidatosB | VariosB = guardado[1]
    return preparado


def _exactos_de_la_pagina(
    sesion: Sesion, resultado: ResultadoCruce, indices_a: pl.Series
) -> tuple[ExactosLado, ExactosLado] | None:
    """La columna exacta de las filas de A de la página y la de todo B. ``None`` si el
    cruce no la llevaba, o si se volvió a subir un archivo que ya no la tiene."""
    exacta_a, exacta_b = resultado.columna_exacta_a, resultado.columna_exacta_b
    if exacta_a is None or exacta_b is None:
        return None
    if (
        exacta_a not in sesion.archivo("a").nombres_columnas
        or exacta_b not in sesion.archivo("b").nombres_columnas
    ):
        return None
    huella = huella_parquets(sesion, ("b",))
    guardado = resultado.exactos_b
    if guardado is None or guardado[0] != huella:
        columna_b = pl.read_parquet(sesion.ruta_parquet("b"), columns=[exacta_b]).to_series()
        guardado = (huella, preparar_exactos(columna_b))
        resultado.exactos_b = guardado
    columna_a = pl.read_parquet(sesion.ruta_parquet("a"), columns=[exacta_a]).to_series()
    return preparar_exactos(columna_a.gather(indices_a)), guardado[1]


def _detalles_de_filas(
    sesion: Sesion, resultado: ResultadoCruce, tabla: pl.DataFrame, trozo: pl.DataFrame
) -> list[DetalleFilaPrevia]:
    """Repetidos y mejor candidato de las filas de una página de la vista previa.

    Sólo se calcula para las filas que se van a mostrar: el mejor candidato de
    una fila sin cruce sale de comparar esa fila con toda la columna de B, y
    hacerlo para el archivo entero sería otro cruce completo.
    """
    usados = tabla.filter(pl.col("indice_b").is_not_null()).get_column("indice_b")
    repetidos = set(usados.filter(usados.is_duplicated()).unique().to_list())

    candidatos: dict[int, tuple[str, int]] = {}
    motivos: dict[int, dict[str, Any]] = {}
    sin_cruce = trozo.filter(pl.col("estado") == ESTADO_SIN_CRUCE)
    if sin_cruce.height:
        indices_a = sin_cruce.get_column("indice_a").cast(pl.UInt32)
        datos_a = [dato.gather(indices_a) for dato in leer_datos(sesion, "a", resultado.datos)]
        preparado = _b_preparado(sesion, resultado)
        mejores = (
            mejores_candidatos_varios(datos_a, preparado, _pesos(resultado), resultado.config)
            if isinstance(preparado, VariosB)
            else mejores_candidatos(datos_a[0], preparado, resultado.config)
        )
        for indice_a, mejor in zip(indices_a.to_list(), mejores, strict=True):
            if mejor is not None:
                candidatos[indice_a] = (preparado.textos_b[mejor[0]] or "", mejor[1])

        exactos = _exactos_de_la_pagina(sesion, resultado, indices_a)
        if exactos is not None:
            de_a, de_b = exactos
            # A la que quitó una persona no la dejó sin pareja la columna exacta.
            quitadas = set(
                sin_cruce.filter(pl.col("revision") == REVISION_QUITADA)
                .get_column("indice_a")
                .to_list()
            )
            for posicion, (indice_a, mejor) in enumerate(
                zip(indices_a.to_list(), mejores, strict=True)
            ):
                if indice_a in quitadas:
                    continue
                motivo = motivo_sin_cruce(
                    de_a.claves[posicion],
                    de_b.claves[mejor[0]] if mejor else None,
                    mejor[1] if mejor else None,
                    resultado.config.umbral,
                    resultado.desplazadas is not None and bool(resultado.desplazadas[indice_a]),
                )
                motivos[indice_a] = {"motivo": motivo}
                if motivo == "exacto_distinto" and mejor is not None:
                    motivos[indice_a] |= {
                        "exacto_a": de_a.textos[posicion],
                        "exacto_b": de_b.textos[mejor[0]],
                    }

    detalles = []
    de_cada_dato = [f"parecido_{i}" for i in range(len(resultado.datos))]
    varios = len(de_cada_dato) > 1
    for indice_a, indice_b, revision, *parecidos in trozo.select(
        "indice_a", "indice_b", "revision", *(de_cada_dato if varios else [])
    ).iter_rows():
        candidato = candidatos.get(indice_a)
        detalles.append(
            DetalleFilaPrevia(
                indice_a=indice_a,
                revision=revision,
                repetido=indice_b is not None and indice_b in repetidos,
                candidato=candidato[0] if candidato else None,
                puntuacion_candidato=candidato[1] if candidato else None,
                parecidos=parecidos if varios and indice_b is not None else None,
                **motivos.get(indice_a, {}),
            )
        )
    return detalles


def _celdas_salida(tabla: pl.DataFrame, solicitud: SolicitudSalida, datos: int) -> int:
    """Filas × columnas del archivo que se va a generar, sin leer datos del Parquet.

    Las columnas elegidas de cada lado más las del resultado (puntuación, estado, valor
    comparado de B; si se decidió algo, la revisión; con varios datos, el parecido de cada
    uno y cuántos se compararon); las filas, las que van a salir.
    """
    finales = (4 if solicitud.decisiones else 3) + (datos + 1 if datos > 1 else 0)
    return tabla.height * (len(solicitud.columnas_a) + len(solicitud.columnas_b) + finales)


def _nombre_propuesto(sesion: Sesion, formato: str, solo_sin_cruce: bool) -> str:
    base = Path(sesion.archivo("a").nombre_mostrado).stem[:60] or "resultado"
    sufijo = "_sin_cruce" if solo_sin_cruce else ""
    return f"cruce_{base}{sufijo}.{formato}"


@router.post("/vista_previa", response_model=RespuestaVistaPrevia)
async def vista_previa(
    sesion: SesionActual, id_tarea: str, solicitud: SolicitudVistaPrevia
) -> RespuestaVistaPrevia:
    """Trozo del resultado con las columnas elegidas, filtrable por estado."""
    resultado = resultado_completado(sesion, id_tarea)
    _validar_columnas(sesion, solicitud)

    def construir() -> RespuestaVistaPrevia:
        revisada = _tabla_revisada(sesion, resultado, solicitud.decisiones)
        filtrada = _filtrar_revisada(resultado, revisada, solicitud)
        trozo = filtrar_tabla(
            filtrada, limite=solicitud.limite, desplazamiento=solicitud.desplazamiento
        )
        marco = construir_resultado(
            _leer_columnas(sesion, "a", solicitud.columnas_a),
            _leer_columnas(sesion, "b", solicitud.columnas_b),
            trozo,
            solicitud.columnas_a,
            solicitud.columnas_b,
        )
        return RespuestaVistaPrevia(
            columnas=list(marco.columns),
            filas=_celdas(marco),
            total=filtrada.height,
            detalles=_detalles_de_filas(sesion, resultado, revisada, trozo),
            umbral=resultado.config.umbral,
            conteos=_contar(resultado, revisada),
        )

    return await asyncio.to_thread(construir)


def _celdas(marco: pl.DataFrame) -> list[list[str | None]]:
    return [[None if v is None else str(v) for v in fila] for fila in marco.iter_rows()]


def _situacion_exacta(clave_a: str, clave_b: str) -> Literal["igual", "distinto", "sin_dato"]:
    if not clave_a or not clave_b:
        return "sin_dato"
    return "igual" if clave_a == clave_b else "distinto"


@router.post("/candidatos", response_model=RespuestaCandidatos)
async def candidatos(
    sesion: SesionActual, id_tarea: str, solicitud: SolicitudCandidatos
) -> RespuestaCandidatos:
    """La fila de A, su pareja y las de B que podrían serlo, para decidir a mano.

    Es una consulta, como la vista previa: no se apunta en el registro de actividad, y la
    búsqueda no se escribe en ninguno.
    """
    resultado = resultado_completado(sesion, id_tarea)
    _validar_columnas(sesion, solicitud)

    def construir() -> RespuestaCandidatos:
        _comprobar_archivos(sesion, resultado)
        indice_a = solicitud.indice_a
        if indice_a >= resultado.tabla.height:
            raise DecisionNoValida("Esa fila no está en el resultado. Vuelva a cruzar.")
        revisada = _tabla_revisada(sesion, resultado, solicitud.decisiones)
        datos_a = leer_datos(sesion, "a", resultado.datos)
        crudos_a = datos_a[0]
        valor_a = a_texto(crudos_a.slice(indice_a, 1)).item() or ""
        preparado = _b_preparado(sesion, resultado)
        exactos = _exactos_de_la_pagina(sesion, resultado, pl.Series([indice_a], dtype=pl.UInt32))

        propia = revisada.row(indice_a, named=True)
        actual: int | None = propia["indice_b"]
        limite = solicitud.limite or (
            _CANDIDATOS if solicitud.busqueda is None else _CANDIDATOS_BUSCANDO
        )
        clave_a = exactos[0].claves[0] if exactos else None
        claves_b = exactos[1].claves if exactos else None
        con_todo_b: Parecidos | None = None
        # Una más, por si entre ellas está la actual, que va aparte.
        if isinstance(preparado, VariosB):
            fila_a = [dato.slice(indice_a, 1) for dato in datos_a]
            parejas, hay_mas = buscar_candidatos_varios(
                [dato.item() for dato in fila_a],
                preparado,
                _pesos(resultado),
                resultado.config,
                clave_a=clave_a,
                claves_b=claves_b,
                busqueda=solicitud.busqueda,
                limite=limite + 1,
            )
            con_todo_b = next(
                parecidos_con_todo_b(fila_a, preparado, _pesos(resultado), resultado.config)
            )
        else:
            parejas, hay_mas = buscar_candidatos(
                valor_a,
                preparado,
                resultado.config,
                clave_a=clave_a,
                claves_b=claves_b,
                busqueda=solicitud.busqueda,
                limite=limite + 1,
            )
        otras = [pareja for pareja in parejas if pareja[0] != actual]
        hay_mas = hay_mas or len(otras) > limite
        otras = otras[:limite]

        filas = ([(actual, int(propia["puntuacion"]))] if actual is not None else []) + otras
        indices = [fila for fila, _ in filas]
        usos = revisada.filter(
            pl.col("indice_b").is_in(indices) & (pl.col("indice_a") != indice_a)
        ).unique("indice_b", keep="first", maintain_order=True)
        quienes = a_texto(crudos_a.gather(usos.get_column("indice_a"))).to_list()
        usada_por = {
            fila_b: (quien or "", fila_a)
            for fila_b, fila_a, quien in zip(
                usos.get_column("indice_b").to_list(),
                usos.get_column("indice_a").to_list(),
                quienes,
                strict=True,
            )
        }

        def celdas(ranura: str, columnas: list[str], de: list[int]) -> list[list[str | None]]:
            if not columnas:
                return [[] for _ in de]
            return _celdas(_leer_columnas(sesion, ranura, columnas).select(columnas)[de])

        salida = [
            CandidatoSalida(
                indice_b=fila,
                valor=preparado.textos_b[fila] or "",
                puntuacion=puntuacion,
                parecidos=con_todo_b.de(fila) if con_todo_b else None,
                celdas=suyas,
                exacto=exactos[1].textos[fila] if exactos else None,
                situacion_exacta=(
                    _situacion_exacta(exactos[0].claves[0], exactos[1].claves[fila])
                    if exactos
                    else None
                ),
                usada_por=usada_por[fila][0] if fila in usada_por else None,
                usada_por_fila=usada_por[fila][1] if fila in usada_por else None,
            )
            for (fila, puntuacion), suyas in zip(
                filas, celdas("b", solicitud.columnas_b, indices), strict=True
            )
        ]
        return RespuestaCandidatos(
            valor_a=valor_a,
            exacto_a=exactos[0].textos[0] if exactos else None,
            celdas_a=celdas("a", solicitud.columnas_a, [indice_a])[0],
            actual=salida[0] if actual is not None else None,
            candidatos=salida[1:] if actual is not None else salida,
            hay_mas=hay_mas,
            uno_a_uno=not resultado.config.permitir_multiples,
        )

    return await asyncio.to_thread(construir)


@router.post(
    "/salida", response_model=RespuestaLanzamientoTarea, status_code=status.HTTP_202_ACCEPTED
)
def generar_salida(
    sesion: SesionActual, apuntador: ApuntadorActual, id_tarea: str, solicitud: SolicitudSalida
) -> RespuestaLanzamientoTarea:
    """Pone en cola la generación del archivo resultado (véase ``rutas/generacion.py``)."""
    resultado = resultado_completado(sesion, id_tarea)
    _validar_columnas(sesion, solicitud)
    # Aquí y no dentro de la tarea: una decisión que no vale se dice antes de encolar.
    tabla = filtrar_tabla(
        _tabla_revisada(sesion, resultado, solicitud.decisiones),
        estado=ESTADO_SIN_CRUCE if solicitud.solo_sin_cruce else None,
    )
    celdas = _celdas_salida(tabla, solicitud, len(resultado.datos))
    nombres_datos = [dato.columnas_a[0] for dato in resultado.datos]

    def generar(destino: Path) -> int:
        marco = construir_resultado(
            _leer_columnas(sesion, "a", solicitud.columnas_a),
            _leer_columnas(sesion, "b", solicitud.columnas_b),
            tabla,
            solicitud.columnas_a,
            solicitud.columnas_b,
            con_revision=bool(solicitud.decisiones),
            nombres_datos=nombres_datos if len(nombres_datos) > 1 else (),
        )
        escribir(marco, destino, solicitud.formato, max_filas=ajustes.max_filas_excel)
        return marco.height

    return lanzar_generacion(
        apuntador,
        sesion,
        generar,
        nombre=_nombre_propuesto(sesion, solicitud.formato, solicitud.solo_sin_cruce),
        extension=f".{solicitud.formato}",
        trabajo="cruzar",
        detalle={
            "archivos": [sesion.archivo("a").nombre_mostrado, sesion.archivo("b").nombre_mostrado],
            "formato": solicitud.formato,
        },
        huella=lambda: huella_parquets(sesion, ("a", "b")),
        mensaje_caducado=(
            "Los archivos cambiaron mientras se preparaba la descarga: vuelva a cruzar."
        ),
        peso=peso_descarga(solicitud.formato, celdas),
        cifra=celdas,
        decisiones=len(solicitud.decisiones),
    )


@router.get("/salida/{id_generacion}/progreso", response_model=Progreso)
def progreso_salida(sesion: SesionActual, id_generacion: str) -> Progreso:
    return progreso_generacion(sesion, id_generacion, "cruzar")


@router.get("/salida/{id_generacion}/resultado", response_model=RespuestaSalida)
def resultado_salida(sesion: SesionActual, id_generacion: str) -> RespuestaSalida:
    """El archivo ya generado, listo para descargar por /descargas/{id_generacion}."""
    return resultado_generacion(sesion, id_generacion, "cruzar")


class EntregaUnaVez(FileResponse):
    """Un ``FileResponse`` que, al acabar, borra el archivo entregado **pase lo que pase**.

    Con ``background``, Starlette sólo limpia si el envío termina sin error: una falla de
    la red o del disco a mitad, o el servidor parándose durante la entrega, dejaban el
    archivo (y su marca de «entregándose», que lo protege del barrido) hasta que
    caducaba la sesión. Aquí la limpieza va en un ``finally``. Un cliente que se va
    no llega a esto: uvicorn deja de enviar sin error y el envío termina normal.
    """

    def __init__(self, *args: object, al_terminar: Callable[[], None], **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self._al_terminar = al_terminar

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._al_terminar()


@router_descargas.get("/{id_descarga}")
def descargar(sesion: SesionActual, apuntador: ApuntadorActual, id_descarga: str) -> FileResponse:
    """Entrega el archivo generado y lo borra del disco a continuación.

    Cada descarga se genera bajo demanda, así que volver a pedirla es cuestión
    de repetir la generación; el archivo no se queda en el servidor esperando.

    Es el único punto por el que sale un resultado: aquí se apunta
    ``RESULTADO_DESCARGADO``, antes de entregarlo. Sin apunte (base ocupada),
    503 y no se entrega ni se borra: se puede volver a pedir.
    """
    if not _PATRON_DESCARGA.match(id_descarga or ""):
        raise RecursoNoEncontrado("La descarga solicitada no existe.")
    with sesion.cerrojo_descargas:
        descarga = sesion.descargas.get(id_descarga)
        if descarga is None or not descarga.ruta.exists():
            raise RecursoNoEncontrado(
                "La descarga solicitada ya no está disponible. Vuelva a generarla."
            )
        # Desde aquí, el barrido de las generadas sin pedir no la toca.
        descarga.sirviendo = True

    def limpiar() -> None:
        # Bajo el cerrojo de las descargas, como el barrido; y sólo la suya: si la
        # entrada ya no es ésta, no es de esta entrega. Un archivo que Windows aún
        # tiene abierto no se puede borrar: lo recogerá el fin de la sesión.
        with sesion.cerrojo_descargas:
            if sesion.descargas.get(id_descarga) is descarga:
                del sesion.descargas[id_descarga]
            with contextlib.suppress(OSError):
                descarga.ruta.unlink(missing_ok=True)

    extension = descarga.ruta.suffix.lstrip(".")
    detalle: dict[str, object] = {"archivo": descarga.nombre, "formato": extension}
    if descarga.decisiones:
        detalle["decisiones"] = descarga.decisiones
    if descarga.quitadas:
        detalle["quitadas"] = descarga.quitadas
    try:
        apuntador.apuntar(
            "RESULTADO_DESCARGADO",
            trabajo=descarga.trabajo,
            sesion=sesion.identificador,
            detalle=detalle,
        )
    except BaseException:
        # No se entrega: se puede volver a pedir (o barrer).
        with sesion.cerrojo_descargas:
            descarga.sirviendo = False
        raise
    return EntregaUnaVez(
        path=descarga.ruta,
        filename=descarga.nombre,
        media_type=_TIPOS.get(extension, "application/octet-stream"),
        al_terminar=limpiar,
    )

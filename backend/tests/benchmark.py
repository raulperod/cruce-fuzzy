"""Medición de tiempos del cruce con datos sintéticos.

Uso desde el directorio ``backend``::

    .venv/Scripts/python.exe tests/benchmark.py
    .venv/Scripts/python.exe tests/benchmark.py --tamanos 1000,10000 --sin-escritura
    .venv/Scripts/python.exe tests/benchmark.py --concurrencia

Genera dos columnas de nombres: el Archivo B contiene una parte de los valores
del Archivo A con alteraciones realistas (erratas, acentos, orden de apellidos)
y otra parte de nombres nuevos que no deben cruzar.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import random
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import ajustes
from servicios import generacion_salida
from servicios.comparacion import ConfiguracionComparacion, comparar_versiones
from servicios.consolidacion import TIPO_MODIFICACION, Cambio, OpcionesClave, aplicar
from servicios.cruce_fuzzy import (
    COMPARACIONES_POR_SEGUNDO,
    ConfiguracionCruce,
    ejecutar_cruce,
    prever_comparaciones,
)
from servicios.cruce_varios import PESO_PRINCIPAL, PESOS, ejecutar_cruce_varios, prever_varios
from servicios.duplicados import ConfiguracionDuplicados, buscar_duplicados
from servicios.escritura_base import (
    escribir_base_actualizada,
    escribir_limpieza,
    escribir_union_con_formato,
)
from servicios.generacion_salida import construir_resultado, escribir, escribir_xlsx
from servicios.lectura_archivos import guardar_parquet
from servicios.limpieza import ColumnaALimpiar, OpcionesLimpieza, limpiar
from servicios.peso import es_exclusiva
from servicios.sesiones import Sesion
from servicios.tareas import ESTADO_COMPLETADO, Peso, Tarea, registro_tareas
from servicios.union import planificar, tipos_utiles, unir

# fmt: off
NOMBRES = [
    "JOSE", "MARIA", "LUIS", "ANA", "CARLOS", "SOFIA", "MIGUEL", "LUCIA",
    "JUAN", "GUADALUPE", "PEDRO", "ROSA", "JORGE", "ELENA", "RAUL", "PATRICIA",
]
APELLIDOS = [
    "PEREZ", "GARCIA", "LOPEZ", "MARTINEZ", "HERNANDEZ", "GONZALEZ", "RAMIREZ",
    "TORRES", "FLORES", "RIVERA", "MUNOZ", "ALVAREZ", "ROMERO", "NAVARRO",
]
# fmt: on
ACENTOS = {"A": "Á", "E": "É", "I": "Í", "O": "Ó", "U": "Ú", "N": "Ñ"}


def _nombre(azar: random.Random) -> str:
    return (
        f"{azar.choice(NOMBRES)} {azar.choice(NOMBRES)} "
        f"{azar.choice(APELLIDOS)} {azar.choice(APELLIDOS)}"
    )


def _alterar(valor: str, azar: random.Random) -> str:
    """Introduce una alteración típica de captura manual."""
    opcion = azar.randrange(5)
    partes = valor.split()
    if opcion == 0 and len(partes) >= 4:  # apellidos intercambiados
        partes[-1], partes[-2] = partes[-2], partes[-1]
        return " ".join(partes)
    if opcion == 1:  # errata: se pierde una letra
        posicion = azar.randrange(len(valor))
        return valor[:posicion] + valor[posicion + 1 :]
    if opcion == 2:  # acento añadido
        for llano, acentuado in ACENTOS.items():
            if llano in valor:
                return valor.replace(llano, acentuado, 1)
        return valor
    if opcion == 3:  # puntuación y espacios de más
        return f"  {partes[0]}.  {' '.join(partes[1:])} "
    return valor.lower()


def generar_datos(filas: int, semilla: int = 7) -> tuple[pl.Series, pl.Series]:
    """Devuelve dos columnas comparables con ~80 % de solapamiento."""
    azar = random.Random(semilla)
    # El sufijo controla cuántos valores repetidos hay: es lo que hace que la
    # deduplicación tenga efecto, igual que en un padrón real.
    lado_a = [f"{_nombre(azar)} {numero % max(filas // 3, 1)}" for numero in range(filas)]

    lado_b: list[str] = []
    for valor in lado_a:
        if azar.random() < 0.8:
            lado_b.append(_alterar(valor, azar))
        else:
            lado_b.append(f"{_nombre(azar)} {azar.randrange(10**6)}")
    azar.shuffle(lado_b)
    return pl.Series("a", lado_a), pl.Series("b", lado_b)


def _medir(
    serie_a: pl.Series, serie_b: pl.Series, config: ConfiguracionCruce
) -> tuple[dict[str, float], list[int | None]]:
    resultado = ejecutar_cruce(serie_a, serie_b, config)
    estadisticas = resultado.estadisticas

    marco_a = pl.DataFrame({"NOMBRE": serie_a})
    marco_b = pl.DataFrame({"NOMBRE": serie_b})
    inicio = time.perf_counter()
    salida = construir_resultado(marco_a, marco_b, resultado.tabla, ["NOMBRE"], ["NOMBRE"])
    segundos_salida = time.perf_counter() - inicio

    return (
        {
            "filas": estadisticas.filas_a,
            "unicos_norm_a": estadisticas.unicos_normalizados_a,
            "unicos_norm_b": estadisticas.unicos_normalizados_b,
            "comparaciones": estadisticas.comparaciones,
            "preparacion": estadisticas.segundos_preparacion,
            "comparacion": estadisticas.segundos_comparacion,
            "resolucion": estadisticas.segundos_resolucion,
            "total": estadisticas.segundos_total,
            "salida": segundos_salida,
            "cruzadas": estadisticas.cruzadas,
            "porcentaje": estadisticas.porcentaje_cruce,
            "filas_salida": salida.height,
        },
        resultado.tabla.get_column("indice_b").to_list(),
    )


def _fila(datos: dict[str, float], etiqueta: str) -> str:
    return (
        f"{etiqueta:>18} | {datos['unicos_norm_a']:>9,} | {datos['unicos_norm_b']:>9,} | "
        f"{datos['comparaciones']:>15,} | {datos['preparacion']:>7.2f} | "
        f"{datos['comparacion']:>7.2f} | {datos['resolucion']:>7.2f} | "
        f"{datos['salida']:>7.2f} | {datos['total']:>7.2f} | {datos['porcentaje']:>6.1f}%"
    ).replace(",", " ")


def ejecutar(tamanos: list[int], escribir: bool) -> None:
    cabecera = (
        f"{'caso':>18} | {'únicos A':>9} | {'únicos B':>9} | {'comparaciones':>15} | "
        f"{'prep.':>7} | {'comp.':>7} | {'resol.':>7} | {'salida':>7} | {'TOTAL':>7} | {'cruce':>7}"
    )
    print(cabecera)
    print("-" * len(cabecera))

    for filas in tamanos:
        serie_a, serie_b = generar_datos(filas)
        medida, _ = _medir(serie_a, serie_b, ConfiguracionCruce())
        print(_fila(medida, f"{filas:,}".replace(",", " ") + " filas"))

    if escribir:
        serie_a, serie_b = generar_datos(50_000)
        resultado = ejecutar_cruce(serie_a, serie_b, ConfiguracionCruce())
        marco = construir_resultado(
            pl.DataFrame({"NOMBRE": serie_a}),
            pl.DataFrame({"NOMBRE": serie_b}),
            resultado.tabla,
            ["NOMBRE"],
            ["NOMBRE"],
        )
        destino = Path(__file__).parent / "benchmark_resultado.xlsx"
        inicio = time.perf_counter()
        escribir_xlsx(marco, destino)
        print(
            f"\nEscritura de {marco.height:,} filas en .xlsx: "
            f"{time.perf_counter() - inicio:.2f} s ({destino.stat().st_size / 1e6:.1f} MB)".replace(
                ",", " "
            )
        )
        destino.unlink()


def ejecutar_exacta(tamanos: list[int]) -> None:
    """El cruce con columna exacta: con 5 000 fechas (muchos grupos pequeños) y con un
    folio por fila (tantos grupos como filas). El 80 % de las filas de B son una de A,
    con el nombre alterado y el mismo dato.

    «previsión» es lo que tarda en saber cuántas comparaciones habrá, antes de lanzar.
    """
    cabecera = (
        f"{'caso':>26} | {'comparaciones':>15} | {'previsión':>9} | {'TOTAL':>7} | {'cruzadas':>8}"
    )
    print(cabecera)
    print("-" * len(cabecera))
    dia_cero = dt.date(1950, 1, 1)
    for filas in tamanos:
        serie_a, _ = generar_datos(filas)
        for etiqueta, folios in (("5 000 fechas", False), ("un folio por fila", True)):
            azar = random.Random(17)

            def dato(numero: int, folios: bool = folios, azar: random.Random = azar) -> str:
                if folios:
                    return f"F{numero:07d}"
                return f"{dia_cero + dt.timedelta(days=azar.randrange(5_000)):%d/%m/%Y}"

            lado_a = [(nombre, dato(numero)) for numero, nombre in enumerate(serie_a)]
            lado_b = [
                (_alterar(nombre, azar), exacto)
                if azar.random() < 0.8
                else (_nombre(azar), dato(filas + numero))
                for numero, (nombre, exacto) in enumerate(lado_a)
            ]
            azar.shuffle(lado_b)
            nombres_b = pl.Series("b", [nombre for nombre, _ in lado_b])
            exacta_a = pl.Series("exacta_a", [exacto for _, exacto in lado_a])
            exacta_b = pl.Series("exacta_b", [exacto for _, exacto in lado_b])

            inicio = time.perf_counter()
            prever_comparaciones(serie_a, nombres_b, exacta_a, exacta_b)
            prevision = time.perf_counter() - inicio
            medida = ejecutar_cruce(
                serie_a, nombres_b, ConfiguracionCruce(), exacta_a=exacta_a, exacta_b=exacta_b
            ).estadisticas
            caso = f"{filas:,} filas, {etiqueta}".replace(",", " ", 1)
            print(
                f"{caso:>26} | {medida.comparaciones:>15,} | {prevision:>9.2f} | "
                f"{medida.segundos_total:>7.2f} | {medida.cruzadas:>8,}".replace(",", " ")
            )


def _con_domicilio(filas: int) -> tuple[list[pl.Series], list[pl.Series], list[int]]:
    """Nombre, domicilio y municipio de cada lado, y a quién corresponde cada fila de B (de
    ``filas`` en adelante, a nadie). El 80 % de las filas de B son una de A,
    con todo alterado; a una de cada diez le falta el domicilio, y a otra el municipio."""
    azar = random.Random(23)
    calles = [" ".join(_nombre(azar).split()[:2]) for _ in range(3_000)]
    municipios = [f"{_nombre(azar).split()[0]} {numero}" for numero in range(72)]

    def domicilio() -> str:
        return f"Calle {azar.choice(calles)} {azar.randrange(1, 2_000)} Col. {azar.choice(calles)}"

    def con_huecos(valor: str) -> str:
        return "" if azar.random() < 0.1 else valor

    lado_a = [(nombre, domicilio(), azar.choice(municipios)) for nombre in generar_datos(filas)[0]]
    con_quien = []
    for numero, (nombre, calle, municipio) in enumerate(lado_a):
        if azar.random() < 0.8:
            suya = (_alterar(nombre, azar), _alterar(calle, azar), municipio)
            con_quien.append((numero, suya))
        else:
            con_quien.append(
                (filas + numero, (_nombre(azar), domicilio(), azar.choice(municipios)))
            )
    azar.shuffle(con_quien)
    lado_b = [fila for _, fila in con_quien]

    def series(lado: list[tuple[str, str, str]]) -> list[pl.Series]:
        nombres, domicilios, zonas = zip(*lado, strict=True)
        return [
            pl.Series(nombres),
            pl.Series([con_huecos(valor) for valor in domicilios]),
            pl.Series([con_huecos(valor) for valor in zonas]),
        ]

    return series(lado_a), series(lado_b), [numero for numero, _ in con_quien]


def ejecutar_varios(filas: int, filas_exacta: int) -> None:
    """El cruce por nombre, domicilio y municipio, frente al de sólo el nombre, también con
    un umbral bajo; y lo mismo con columna exacta: un folio por fila, 5 000 fechas, 500
    claves y 72 municipios.

    «previsto» es lo que se anuncia antes de lanzar, con ``COMPARACIONES_POR_SEGUNDO``.
    """
    cabecera = f"{'caso':>36} | {'previsión':>9} | {'previsto':>8} | {'TOTAL':>7} | {'cruzadas':>8}"
    print(cabecera)
    print("-" * len(cabecera))

    def medir(
        caso: str,
        datos_a: list[pl.Series],
        datos_b: list[pl.Series],
        pesos: list[int],
        exactas: tuple[pl.Series, pl.Series] | None = None,
        umbral: int = 85,
    ) -> None:
        a, b = exactas or (None, None)
        config = ConfiguracionCruce(umbral=umbral)
        inicio = time.perf_counter()
        if len(pesos) > 1:
            comparaciones, _ = prever_varios(datos_a, datos_b, pesos, config, a, b)
        elif a is not None and b is not None:
            comparaciones, _ = prever_comparaciones(datos_a[0], datos_b[0], a, b)
        else:
            comparaciones = datos_a[0].n_unique() * datos_b[0].n_unique()
        prevision = time.perf_counter() - inicio
        resultado = (
            ejecutar_cruce_varios(datos_a, datos_b, pesos, config, exacta_a=a, exacta_b=b)
            if len(pesos) > 1
            else ejecutar_cruce(datos_a[0], datos_b[0], config, exacta_a=a, exacta_b=b)
        )
        medida = resultado.estadisticas
        print(
            f"{caso:>36} | {prevision:>9.2f} | {comparaciones / COMPARACIONES_POR_SEGUNDO:>8.2f} | "
            f"{medida.segundos_total:>7.2f} | {medida.cruzadas:>8,}".replace(",", " "),
            flush=True,
        )

    media, alta = PESOS["media"], PESOS["alta"]
    datos_a, datos_b, _ = _con_domicilio(filas)
    for caso, pesos in (
        ("sólo el nombre", [PESO_PRINCIPAL]),
        ("y dos datos de importancia media", [PESO_PRINCIPAL, media, media]),
        ("y dos datos de importancia alta", [PESO_PRINCIPAL, alta, alta]),
    ):
        medir(caso, datos_a[: len(pesos)], datos_b[: len(pesos)], pesos)

    medir("dos medios y umbral 70", datos_a, datos_b, [PESO_PRINCIPAL, media, media], umbral=70)

    print(f"\n{filas_exacta} filas con columna exacta")
    datos_a, datos_b, quien = _con_domicilio(filas_exacta)
    azar = random.Random(29)
    for caso, valores in (
        ("un folio", None),
        ("5 000 fechas", 5_000),
        ("500 claves", 500),
        ("municipio", 72),
    ):
        suyos = [
            str(numero if valores is None else azar.randrange(valores))
            for numero in range(2 * filas_exacta)
        ]
        exactas = (
            pl.Series(suyos[:filas_exacta]),
            pl.Series([suyos[numero] for numero in quien]),
        )
        medir(f"{caso}, sólo el nombre", datos_a[:1], datos_b[:1], [PESO_PRINCIPAL], exactas)
        medir(f"{caso}, y dos medios", datos_a, datos_b, [PESO_PRINCIPAL, media, media], exactas)


def ejecutar_revision(filas: int) -> None:
    """Decidir las parejas a mano, por la API y con columna exacta: la vista previa sin
    decisiones y con 5 000, y el panel (la primera vez prepara B) y su buscador."""
    from fastapi.testclient import TestClient

    from main import app
    from servicios.sesiones import gestor

    azar = random.Random(17)
    nombres, _ = generar_datos(filas)
    fechas = [f"{dt.date(1950, 1, 1) + dt.timedelta(days=azar.randrange(5_000))}" for _ in nombres]
    de_b = [(_alterar(nombre, azar), fecha) for nombre, fecha in zip(nombres, fechas, strict=True)]
    azar.shuffle(de_b)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as carpeta:
        raiz = Path(carpeta)
        gestor.raiz = raiz / "sesiones"
        lados = {"a": list(zip(nombres, fechas, strict=True)), "b": de_b}
        for ranura, pares in lados.items():
            pl.DataFrame(pares, schema=["NOMBRE", "FECHA"], orient="row").write_csv(
                raiz / f"{ranura}.csv"
            )
        with TestClient(app) as cliente:
            sesion = cliente.post("/api/sesion").json()["identificador"]
            for ranura in lados:
                with (raiz / f"{ranura}.csv").open("rb") as archivo:
                    cliente.post(
                        f"/api/sesion/{sesion}/archivos/{ranura}",
                        files={"archivo": (f"{ranura}.csv", archivo)},
                    ).raise_for_status()
            base = f"/api/sesion/{sesion}/cruce"
            comparadas = {"columna_a": "NOMBRE", "columna_b": "NOMBRE"}
            exactas = {"columna_exacta_a": "FECHA", "columna_exacta_b": "FECHA"}
            lanzado = cliente.post(base, json=comparadas | exactas)
            lanzado.raise_for_status()
            url = f"{base}/{lanzado.json()['id_tarea']}"
            while cliente.get(f"{url}/progreso").json()["estado"] != "completado":
                time.sleep(0.05)

            def medir(ruta: str, **cuerpo: object) -> float:
                columnas = {"columnas_a": ["NOMBRE", "FECHA"], "columnas_b": ["NOMBRE", "FECHA"]}
                inicio = time.perf_counter()
                cliente.post(f"{url}/{ruta}", json=columnas | cuerpo).raise_for_status()
                return time.perf_counter() - inicio

            def varias(ruta: str, **cuerpo: object) -> str:
                tiempos = sorted(medir(ruta, **cuerpo) for _ in range(5))
                return f"{tiempos[2]:.2f} s (de {tiempos[0]:.2f} a {tiempos[-1]:.2f})"

            decisiones = [
                {"indice_a": fila, "accion": "usar", "indice_b": fila} for fila in range(5_000)
            ]
            print(f"{filas} filas por lado")
            print(f"panel, la primera vez        {medir('candidatos', indice_a=0):.2f} s")
            print(f"panel, las siguientes        {varias('candidatos', indice_a=1)}")
            buscando = varias("candidatos", indice_a=1, busqueda="mar")
            print(f"panel, buscando              {buscando}")
            con = varias("candidatos", indice_a=1, decisiones=decisiones)
            print(f"panel con 5 000 decisiones   {con}")
            for estado in ("TODOS", "SIN_CRUCE"):
                sin = varias("vista_previa", estado=estado)
                con = varias("vista_previa", estado=estado, decisiones=decisiones)
                print(f"vista previa {estado:<15} {sin}\n   con 5 000 decisiones      {con}")


def ejecutar_depurar(filas: int) -> None:
    """Depurar los duplicados, por la API: la vista previa la primera vez (cuenta las
    celdas sin dato), las siguientes y con 5 000 grupos decididos, y las descargas."""
    from fastapi.testclient import TestClient

    from main import app
    from servicios.sesiones import gestor

    azar = random.Random(17)
    # Un tercio, repetidos con el nombre alterado; 10 columnas y una de cada cinco celdas vacía.
    nombres, _ = generar_datos(filas * 2 // 3)
    lista = list(nombres) + [_alterar(nombre, azar) for nombre in nombres[: filas // 3]]
    azar.shuffle(lista)
    datos: dict[str, list[str]] = {"NOMBRE": lista}
    datos["ALTA"] = [f"{azar.randrange(1, 29):02d}/03/{azar.randrange(1990, 2026)}" for _ in lista]
    for numero in range(8):
        datos[f"C{numero}"] = [azar.choice(["", "S/D", "a", "b", "c"]) for _ in lista]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as carpeta:
        raiz = Path(carpeta)
        gestor.raiz = raiz / "sesiones"
        pl.DataFrame(datos).write_csv(raiz / "a.csv")
        with TestClient(app) as cliente:
            sesion = cliente.post("/api/sesion").json()["identificador"]
            with (raiz / "a.csv").open("rb") as archivo:
                cliente.post(
                    f"/api/sesion/{sesion}/archivos/a", files={"archivo": ("a.csv", archivo)}
                ).raise_for_status()
            base = f"/api/sesion/{sesion}/duplicados"
            # Con columna exacta la búsqueda es corta: aquí no se mide.
            lanzado = cliente.post(base, json={"columna": "NOMBRE", "columna_exacta": "C0"})
            url = f"{base}/{lanzado.json()['id_tarea']}"

            def terminar(ruta: str) -> None:
                while cliente.get(f"{ruta}/progreso").json()["estado"] != "completado":
                    time.sleep(0.02)

            terminar(url)

            def previa(**cuerpo: object) -> float:
                inicio = time.perf_counter()
                cliente.post(f"{url}/vista_previa", json=cuerpo).raise_for_status()
                return time.perf_counter() - inicio

            def varias(**cuerpo: object) -> str:
                tiempos = sorted(previa(**cuerpo) for _ in range(5))
                return f"{tiempos[2]:.2f} s (de {tiempos[0]:.2f} a {tiempos[-1]:.2f})"

            grupos = cliente.get(f"{url}/resumen").json()["grupos"]
            decisiones = [{"grupo": n + 1, "todas": True} for n in range(min(5_000, grupos))]
            fecha = {"regla": "reciente", "columna_fecha": "ALTA"}
            print(f"{len(lista)} filas, {grupos} grupos")
            print(f"vista previa, la primera vez  {previa():.2f} s")
            print(f"las siguientes                {varias()}")
            print(f"la más reciente               {varias(**fecha)}")
            print(f"con {len(decisiones)} decisiones          {varias(decisiones=decisiones)}")
            print(f"panel de un grupo, con ellas  {varias(decisiones=decisiones, grupo=1)}")
            for formato in ("csv", "xlsx"):
                inicio = time.perf_counter()
                salida = cliente.post(
                    f"{url}/salida", json={"formato": formato, "filas": "depurado"}
                ).json()
                terminar(f"{url}/salida/{salida['id_tarea']}")
                print(f"archivo depurado .{formato:<12} {time.perf_counter() - inicio:.2f} s")


def ejecutar_revisar(filas: int) -> None:
    """Revisar un archivo, por la API: 10 columnas revisadas, la CURP contra su fila con
    el nombre completo en una sola columna (lo más lento), y uno de cada 20 datos mal."""
    from fastapi.testclient import TestClient

    from main import app
    from servicios.claves_oficiales import letras_del_nombre
    from servicios.sesiones import gestor

    azar = random.Random(29)
    cabecera = ["CURP", "NOMBRE COMPLETO", "SEXO", "FECHA NACIMIENTO", "RFC"]
    cabecera += ["CORREO", "TELEFONO", "CP", "FOLIO", "FECHA ALTA"]
    datos = []
    for numero in range(filas):
        # Tres partes sin partículas: la CURP se arma con ellas y tiene que cuadrar.
        nombre, paterno, materno = (_nombre(azar).split()[0] for _ in range(3))
        letras = letras_del_nombre(nombre, paterno, materno)
        dia, sexo = f"{azar.randrange(50, 99)}0{azar.randrange(1, 10)}15", azar.choice("HM")
        fila = [
            f"{letras[:4]}{dia}{sexo}DF{letras[4:]}0{azar.randrange(10)}",
            f"{nombre} {paterno} {materno}",
            sexo,
            f"15/{dia[2:4]}/19{dia[:2]}",
            f"{letras[:4]}{dia}AB{azar.randrange(10)}",
            f"persona{numero}@ejemplo.mx",
            f"55{numero:08d}",
            "83000",
            str(numero),
            f"{azar.randrange(1, 29):02d}/03/{azar.randrange(1990, 2026)}",
        ]
        datos.append([dato[:-1] if azar.random() < 0.05 else dato for dato in fila])
    tipos = {"RFC": "rfc", "CORREO": "correo", "TELEFONO": "telefono", "CP": "cp"}
    tipos |= {"CURP": "curp", "FECHA NACIMIENTO": "fecha", "FECHA ALTA": "fecha"}
    cuerpo = {
        "columnas": [
            {
                "nombre": n,
                "revision": tipos.get(n),
                "obligatoria": True,
                "sin_repetir": n == "FOLIO",
            }
            for n in cabecera
        ],
        "comparacion": {
            "curp": "CURP",
            "nombre": "NOMBRE COMPLETO",
            "sexo": "SEXO",
            "nacimiento": "FECHA NACIMIENTO",
            "rfc": "RFC",
        },
    }
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as carpeta:
        raiz = Path(carpeta)
        gestor.raiz = raiz / "sesiones"
        marco = pl.DataFrame(datos, schema=cabecera, orient="row")
        generacion_salida.escribir_xlsx(marco, raiz / "a.xlsx")
        with TestClient(app) as cliente:
            sesion = cliente.post("/api/sesion").json()["identificador"]
            with (raiz / "a.xlsx").open("rb") as archivo:
                cliente.post(
                    f"/api/sesion/{sesion}/archivos/a", files={"archivo": ("a.xlsx", archivo)}
                ).raise_for_status()
            base = f"/api/sesion/{sesion}/revision"

            def medir(que: str, hacer: Callable[[], object]) -> None:
                inicio = time.perf_counter()
                hacer()
                print(f"{que:<30} {time.perf_counter() - inicio:.2f} s")

            def terminar(ruta: str, solicitud: object) -> str:
                lanzada = cliente.post(ruta, json=solicitud)
                if lanzada.status_code != 202:
                    raise RuntimeError(lanzada.text)
                url = f"{ruta}/{lanzada.json()['id_tarea']}"
                while (estado := cliente.get(f"{url}/progreso").json())["estado"] != "completado":
                    if estado["estado"] == "error":
                        raise RuntimeError(estado["mensaje_error"])
                    time.sleep(0.02)
                return url

            medir("lo que se propone", lambda: cliente.get(f"{base}/columnas"))
            sin_comparar = {"columnas": cuerpo["columnas"]}
            medir("sin comparar la CURP", lambda: terminar(base, sin_comparar))
            medir("con la CURP contra la fila", lambda: terminar(base, cuerpo))
            url = terminar(base, cuerpo)
            resumen = cliente.get(f"{url}/resumen").json()
            cuantos = f"{resumen['errores']} errores, {resumen['por_confirmar']} por confirmar"
            print(f"{filas} filas: {cuantos}")
            medir("resumen", lambda: cliente.get(f"{url}/resumen"))
            medir("una página de la lista", lambda: cliente.post(f"{url}/problemas", json={}))
            medir("la lista .xlsx", lambda: terminar(f"{url}/salida", {"formato": "lista"}))
            if cliente.get(f"{base}/columnas").json()["copia"]:
                medir("la copia marcada", lambda: terminar(f"{url}/salida", {"formato": "copia"}))
            else:
                print("la copia marcada no se ofrece: pasa del tope de celdas")


def ejecutar_duplicados(tamanos: list[int]) -> None:
    """Encontrar duplicados: el archivo contra sí mismo, sin y con columna exacta.

    La columna exacta reparte las filas en 5 000 valores al azar, como una
    fecha de nacimiento: muchos conjuntos pequeños en vez de uno grande.
    """
    cabecera = (
        f"{'caso':>24} | {'únicos':>9} | {'comparaciones':>15} | {'TOTAL':>7} | "
        f"{'M comp/s':>8} | {'grupos':>7}"
    )
    print(cabecera)
    print("-" * len(cabecera))
    for filas in tamanos:
        _, serie = generar_datos(filas)
        azar = random.Random(11)
        exacta = pl.Series("exacta", [str(azar.randrange(5_000)) for _ in range(filas)])
        for etiqueta, columna_exacta in (("sin exacta", None), ("con exacta", exacta)):
            resultado = buscar_duplicados(serie, columna_exacta, ConfiguracionDuplicados(umbral=90))
            datos = resultado.estadisticas
            ritmo = datos.comparaciones / max(datos.segundos_total, 1e-9) / 1e6
            caso = f"{filas:,} filas, {etiqueta}".replace(",", " ")
            print(
                f"{caso:>24} | {datos.unicos:>9,} | {datos.comparaciones:>15,} | "
                f"{datos.segundos_total:>7.2f} | {ritmo:>8.0f} | {datos.grupos:>7,}".replace(
                    ",", " "
                )
            )


def ejecutar_comparar(tamanos: list[int]) -> None:
    """Comparar dos versiones: 10 columnas, un 5 % de celdas cambiadas, un 1 %
    de filas quitadas y otro 1 % añadidas, con el orden barajado."""
    cabecera = f"{'filas':>10} | {'cambios':>10} | {'añadidas':>9} | {'quitadas':>9} | {'TOTAL':>7}"
    print(cabecera)
    print("-" * len(cabecera))
    for filas in tamanos:
        azar = random.Random(13)
        datos = {"FOLIO": [f"F{numero:07d}" for numero in range(filas)]}
        for columna in range(9):
            datos[f"C{columna}"] = [_nombre(azar) for _ in range(filas)]
        original = pl.DataFrame(datos)
        nueva = original.sample(fraction=0.99, seed=5, shuffle=True)
        cambiar = {
            f"C{c}": pl.when(pl.int_range(pl.len()) % 20 == c)
            .then(pl.lit("CAMBIADO"))
            .otherwise(pl.col(f"C{c}"))
            for c in range(9)
        }
        nueva = nueva.with_columns(**cambiar)
        extra = original.head(filas // 100).with_columns(
            pl.concat_str(pl.lit("N"), pl.col("FOLIO")).alias("FOLIO")
        )
        nueva = pl.concat([nueva, extra])
        resultado = comparar_versiones(
            original, nueva, ConfiguracionComparacion("FOLIO", "FOLIO", OpcionesClave())
        )
        datos_resultado = resultado.estadisticas
        print(
            f"{filas:>10,} | {datos_resultado.celdas_cambiadas:>10,} | "
            f"{datos_resultado.anadidas:>9,} | {datos_resultado.quitadas:>9,} | "
            f"{datos_resultado.segundos_total:>7.2f}".replace(",", " ")
        )


def ejecutar_unir(tamanos: list[int]) -> None:
    """Unir 10 archivos de 10 columnas: la mitad con una columna más y uno con
    las columnas en otro orden."""
    print(f"{'filas':>10} | {'columnas':>8} | {'TOTAL':>7}")
    print("-" * 33)
    for filas in tamanos:
        azar = random.Random(17)
        marcos: list[pl.DataFrame] = []
        for parte in range(10):
            datos = {f"C{c}": [_nombre(azar) for _ in range(filas // 10)] for c in range(10)}
            marco = pl.DataFrame(datos)
            if parte % 2:
                marco = marco.with_columns(pl.lit("nota").alias("OBS"))
            if parte == 3:
                marco = marco.select(list(reversed(marco.columns)))
            marcos.append(marco)
        nombres = [f"parte{i}.xlsx" for i in range(10)]
        inicio = time.perf_counter()
        plan = planificar(
            [(n, m.columns, tipos_utiles(m)) for n, m in zip(nombres, marcos, strict=True)]
        )
        resultado = unir(marcos, nombres, plan)
        segundos = time.perf_counter() - inicio
        filas_unidas = f"{resultado.datos.height:,}".replace(",", " ")
        print(f"{filas_unidas:>10} | {resultado.datos.width:>8} | {segundos:>7.2f}")


def ejecutar_limpiar(tamanos: list[int]) -> None:
    """Limpiar 5 columnas de nombres sucios con todas las limpiezas y Tipo Título."""
    print(f"{'filas':>10} | {'columnas':>8} | {'cambian':>10} | {'LIMPIAR':>7}")
    print("-" * 46)
    opciones = OpcionesLimpieza(mayusculas="titulo", quitar_acentos=True)
    for filas in tamanos:
        azar = random.Random(23)
        datos = pl.DataFrame(
            {
                f"C{c}": [
                    f"  {_alterar(_nombre(azar), azar).lower()}  de  la O " for _ in range(filas)
                ]
                for c in range(5)
            }
        )
        columnas = [ColumnaALimpiar(nombre, opciones) for nombre in datos.columns]
        inicio = time.perf_counter()
        resultado = limpiar(datos, columnas)
        segundos = time.perf_counter() - inicio
        cambian = f"{resultado.cambios.height:,}".replace(",", " ")
        print(f"{filas:>10} | {datos.width:>8} | {cambian:>10} | {segundos:>7.2f}")


def ejecutar_cabecera(filas: int, columnas: int = 10, veces: int = 3) -> None:
    """Leer un archivo normal y el mismo con un título de tres filas encima. El mejor de
    ``veces``: lo que interesa es lo que cuesta la lectura, no lo que hiciera el equipo."""
    from servicios.lectura_archivos import leer_archivo

    print(f"{'archivo':>8} | {'encima':>6} | {'fila':>4} | {'LEER':>6}")
    print("-" * 34)
    azar = random.Random(41)
    nombres = [_nombre(azar) for _ in range(5000)]
    datos = pl.DataFrame(
        {
            f"COLUMNA {c}": [nombres[(numero * (c + 3)) % 5000] for numero in range(filas)]
            for c in range(columnas)
        }
    )
    with tempfile.TemporaryDirectory() as carpeta:
        for encima in (0, 3):
            titulo = [["PADRÓN 2026"] + [None] * (columnas - 1)] + [[None] * columnas] * 2
            arriba = pl.DataFrame(titulo[:encima], schema=datos.schema, orient="row")
            cabecera = pl.DataFrame([datos.columns], schema=datos.schema, orient="row")
            todo = pl.concat([arriba, cabecera, datos])
            for extension in ("xlsx", "csv"):
                ruta = Path(carpeta) / f"{encima}.{extension}"
                if extension == "csv":
                    todo.write_csv(ruta, include_header=False)
                else:
                    todo.write_excel(ruta, include_header=False)
                tiempos = []
                for _ in range(veces):
                    inicio = time.perf_counter()
                    leido = leer_archivo(ruta)
                    tiempos.append(time.perf_counter() - inicio)
                assert leido.datos.shape == (filas, columnas)
                fila = getattr(leido, "fila_cabecera", 1)
                print(f"{extension:>8} | {encima:>6} | {fila:>4} | {min(tiempos):>6.3f}")


LIMITE_CLOUDFLARE = 100.0  # segundos hasta el primer byte; después, un 524
MARGEN_CLOUDFLARE = 80.0  # el de rendimiento.md: por encima, demasiado cerca del corte


def _marcas_corte(segundos: float) -> str:
    """Las dos columnas del corte de Cloudflare: el margen de 80 s y los 100 s."""
    margen = "SI" if segundos > MARGEN_CLOUDFLARE else "no"
    corte = "SI" if segundos > LIMITE_CLOUDFLARE else "no"
    return f"{margen:>6} | {corte:>7}"


def ejecutar_descarga(filas: int, columnas: int) -> None:
    """Lo que tarda en generarse la descarga del cruce con el peor caso de Excel.

    Dos lados de ``filas`` filas y ``columnas`` columnas cada uno, cruzados por
    igualdad (la tabla de índices se construye directamente: no se mide el
    cruce). Medido así, ``POST /salida`` dentro de la petición pasaba de los 100 s
    de Cloudflare: desde la Tarea 4b se genera en segundo plano, y esta cifra es
    lo que tarda esa tarea. Los temporales van a la carpeta temporal del sistema
    y se borran al terminar.
    """
    nombres = [f"C{c}" for c in range(columnas)]
    azar = random.Random(31)
    nombres_posibles = [_nombre(azar) for _ in range(1000)]
    lado = pl.DataFrame(
        {
            nombre: [nombres_posibles[(numero * (c + 3)) % 1000] for numero in range(filas)]
            for c, nombre in enumerate(nombres)
        }
    )
    indices = pl.int_range(filas, dtype=pl.UInt32, eager=True)
    tabla = pl.DataFrame(
        {
            "indice_a": indices,
            "indice_b": indices,
            "puntuacion": pl.Series([100] * filas, dtype=pl.UInt8),
            "estado": ["CRUZADO"] * filas,
            "valor_comparado_b": ["x"] * filas,
        }
    )
    marco = construir_resultado(lado, lado, tabla, nombres, nombres)
    del lado, tabla

    escritor = "Rust" if generacion_salida._cruce_xlsx is not None else "xlsxwriter"
    print(f"Escritor .xlsx: {escritor}")
    print(
        f"{'formato':>8} | {'filas':>10} | {'columnas':>8} | {'segundos':>8} | "
        f"{'> 80 s':>6} | {'> 100 s':>7}"
    )
    print("-" * 63)
    with tempfile.TemporaryDirectory(prefix="benchmark_descarga_") as carpeta:
        for formato in ("xlsx", "csv"):
            ruta = Path(carpeta) / f"resultado.{formato}"
            inicio = time.perf_counter()
            escribir(marco, ruta, formato, max_filas=ajustes.max_filas_excel)
            segundos = time.perf_counter() - inicio
            tamano = ruta.stat().st_size / 1_048_576
            print(
                f"{formato:>8} | {marco.height:>10,} | {marco.width:>8} | "
                f"{segundos:>8.2f} | {_marcas_corte(segundos)}   ({tamano:,.0f} MB)".replace(
                    ",", " "
                )
            )


def ejecutar_aplicar(filas: int, columnas: int, proporcion: float = 0.05) -> None:
    """Lo que tarda ``POST /consolidacion/aplicar`` por dentro con un base grande.

    Un base sintético de ``filas`` × ``columnas`` (más la clave) en .xlsx y un 5 %
    de sus celdas cambiadas. Se mide por separado lo que hace la ruta: aplicar los
    cambios a los datos con polars y guardar el Parquet, y abrir, escribir y
    guardar el libro con openpyxl (``escribir_base_actualizada``, la que conserva
    el formato). Aplicar sigue dentro de la petición: esta cifra dice si cabe en
    los 100 s de Cloudflare.
    """
    nombres = ["FOLIO", *[f"C{c}" for c in range(columnas)]]
    azar = random.Random(41)
    posibles = [_nombre(azar) for _ in range(1000)]
    base = pl.DataFrame(
        {
            "FOLIO": [f"F{numero:07d}" for numero in range(filas)],
            **{
                nombre: [posibles[(numero * (c + 3)) % 1000] for numero in range(filas)]
                for c, nombre in enumerate(nombres[1:])
            },
        }
    )
    celdas = azar.sample(range(filas * columnas), int(filas * columnas * proporcion))
    cambios = []
    for celda in celdas:
        fila, columna = divmod(celda, columnas)
        nombre = nombres[columna + 1]
        nuevo = f"{base[fila, nombre]} NUEVO"
        cambios.append(
            Cambio(
                fila_base=fila,
                clave=base[fila, "FOLIO"],
                columna=nombre,
                valor_actual=base[fila, nombre],
                valor_nuevo=nuevo,
                tipo=TIPO_MODIFICACION,
                origen="devuelto.xlsx",
                valor_crudo=nuevo,
            )
        )

    cabecera = ("filas", "columnas", "celdas", "datos", "libro", "> 80 s", "> 100 s")
    anchos = (10, 8, 8, 7, 7, 6, 7)
    print(" | ".join(f"{texto:>{ancho}}" for texto, ancho in zip(cabecera, anchos, strict=True)))
    print("-" * 73)
    with tempfile.TemporaryDirectory(prefix="benchmark_aplicar_") as carpeta:
        origen = Path(carpeta) / "base.xlsx"
        escribir_xlsx(base, origen, nombre_hoja="Datos")

        inicio = time.perf_counter()
        guardar_parquet(aplicar(base, cambios), Path(carpeta) / "base.parquet")
        datos = time.perf_counter() - inicio

        inicio = time.perf_counter()
        escribir_base_actualizada(origen, "Datos", nombres, cambios, Path(carpeta) / "nueva.xlsx")
        libro = time.perf_counter() - inicio

        print(
            f"{filas:>10,} | {base.width:>8} | {len(cambios):>8,} | {datos:>7.2f} | "
            f"{libro:>7.2f} | {_marcas_corte(datos + libro)}".replace(",", " ")
        )


# ---------------------------------------------------------------------------
# Concurrencia: las dos colas (spec 2026-11-06-dos-colas-de-tareas-design.md, §5)
# ---------------------------------------------------------------------------

UMBRAL_MEMORIA_MB = 4.5 * 1024  # §5.2: por encima, las copias grandes van exclusivas
CELDAS_COPIA = 2_000_000  # §5.1, punto 3: el tope max_celdas_formato


def _miles(cifra: float) -> str:
    """Una cifra entera con espacio como separador de miles, sin tocar el resto del texto."""
    return f"{cifra:,.0f}".replace(",", " ")


def pico_memoria_mb() -> tuple[float, float | None]:
    """El pico de memoria **total** del proceso hasta ahora, en MB (no un incremento).

    docs/convenciones/rendimiento.md, «Sobre medir la memoria»: para dimensionar vale el total. Sin
    dependencias nuevas: en Windows, ``GetProcessMemoryInfo`` (lo mismo que leería
    psutil, que no está instalado); en Linux, ``ru_maxrss``. Devuelve (pico de la
    memoria residente, pico de la memoria privada comprometida o ``None`` en Linux).
    """
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class _Contadores(ctypes.Structure):
            _fields_ = (
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            )

        contadores = _Contadores()
        contadores.cb = ctypes.sizeof(contadores)
        kernel = ctypes.WinDLL("kernel32")
        psapi = ctypes.WinDLL("psapi")
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = (
            wintypes.HANDLE,
            ctypes.POINTER(_Contadores),
            wintypes.DWORD,
        )
        if not psapi.GetProcessMemoryInfo(
            kernel.GetCurrentProcess(), ctypes.byref(contadores), contadores.cb
        ):
            raise OSError("No se pudo leer la memoria del proceso.")
        return contadores.PeakWorkingSetSize / 1_048_576, contadores.PeakPagefileUsage / 1_048_576
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, None  # KB en Linux


@dataclass
class _Medida:
    """Cuándo se lanzó, empezó y terminó un trabajo del planificador (``perf_counter``)."""

    lanzado: float
    tarea: Tarea | None = None
    inicio: float = 0.0
    fin: float = 0.0
    hecho: threading.Event = field(default_factory=threading.Event)

    @property
    def espera(self) -> float:
        return self.inicio - self.lanzado

    @property
    def duracion(self) -> float:
        return self.fin - self.inicio

    @property
    def total(self) -> float:
        return self.fin - self.lanzado

    def esperar(self) -> None:
        self.hecho.wait()
        if self.tarea is None or self.tarea.estado != ESTADO_COMPLETADO:
            mensaje = None if self.tarea is None else self.tarea.mensaje_error
            raise RuntimeError(f"Un trabajo de la medición falló: {mensaje}")


Trabajo = Callable[[Callable[[str, int, int], None]], object]


def _lanzar_medido(
    sesion: Sesion, trabajo: Trabajo, dueno: str, peso: Peso, exclusiva: bool = False
) -> _Medida:
    """Lanza ``trabajo`` en el planificador de verdad (``registro_tareas``) y lo cronometra."""
    medida = _Medida(lanzado=time.perf_counter())

    def funcion(informar: Callable[[str, int, int], None]) -> object:
        medida.inicio = time.perf_counter()
        try:
            return trabajo(informar)
        finally:
            medida.fin = time.perf_counter()

    medida.tarea = registro_tareas.lanzar(
        sesion,
        funcion,
        "medida",
        lambda _resultado, _valor: medida.hecho.set(),
        dueno=dueno,
        peso=peso,
        exclusiva=exclusiva,
    )
    return medida


class _Nucleos:
    """Los hilos de cada bloque del cruce según la opción de §5.2.

    (a) ``-1``, todos, como hoy; (b) ``max(1, núcleos // pesados en marcha)``,
    recalculado en cada bloque. Los pesados en marcha son los cruces de la medición,
    los únicos trabajos pesados que hay mientras se mide.
    """

    def __init__(self, opcion: str) -> None:
        self.opcion = opcion
        self._en_marcha = 0
        self._cerrojo = threading.Lock()

    def cruce(self, serie_a: pl.Series, serie_b: pl.Series) -> Trabajo:
        def trabajo(informar: Callable[[str, int, int], None]) -> object:
            with self._cerrojo:
                self._en_marcha += 1
            try:
                return ejecutar_cruce(
                    serie_a, serie_b, ConfiguracionCruce(), informar, hilos_por_bloque=self.hilos
                )
            finally:
                with self._cerrojo:
                    self._en_marcha -= 1

        return trabajo

    def hilos(self) -> int:
        if self.opcion == "a":
            return -1
        with self._cerrojo:
            return max(1, (os.cpu_count() or 1) // max(1, self._en_marcha))


def _marco_csv(filas: int, columnas: int = 10) -> pl.DataFrame:
    """Una salida del cruce de ``filas`` filas, 10 columnas por lado (23 en total)."""
    nombres = [f"C{c}" for c in range(columnas)]
    azar = random.Random(37)
    posibles = [_nombre(azar) for _ in range(1000)]
    lado = pl.DataFrame(
        {
            nombre: [posibles[(numero * (c + 3)) % 1000] for numero in range(filas)]
            for c, nombre in enumerate(nombres)
        }
    )
    indices = pl.int_range(filas, dtype=pl.UInt32, eager=True)
    tabla = pl.DataFrame(
        {
            "indice_a": indices,
            "indice_b": indices,
            "puntuacion": pl.Series([100] * filas, dtype=pl.UInt8),
            "estado": ["CRUZADO"] * filas,
            "valor_comparado_b": ["x"] * filas,
        }
    )
    return construir_resultado(lado, lado, tabla, nombres, nombres)


def _csvs(
    sesion: Sesion, marco: pl.DataFrame, carpeta: Path, veces: int, dueno: str
) -> list[_Medida]:
    """``veces`` descargas ``.csv`` ligeras, una detrás de otra."""
    medidas = []
    for numero in range(veces):
        ruta = carpeta / f"{dueno}_{numero}.csv"

        def trabajo(_informar: Callable[[str, int, int], None], ruta: Path = ruta) -> object:
            return escribir(marco, ruta, "csv")

        medida = _lanzar_medido(sesion, trabajo, dueno, "ligero")
        medida.esperar()
        ruta.unlink()
        medidas.append(medida)
    return medidas


def _cruces_a_la_vez(
    sesion: Sesion,
    pares: list[tuple[pl.Series, pl.Series]],
    opcion: str,
    marco: pl.DataFrame,
    carpeta: Path,
    veces_csv: int,
) -> tuple[float, list[_Medida], list[_Medida]]:
    """Puntos 1 y 2: los cruces lanzados a la vez (cada uno de una persona) y,
    mientras comparan, las descargas ``.csv``. Devuelve (total, cruces, csv)."""
    nucleos = _Nucleos(opcion)
    inicio = time.perf_counter()
    cruces = [
        _lanzar_medido(sesion, nucleos.cruce(a, b), f"persona{numero}", "pesado")
        for numero, (a, b) in enumerate(pares)
    ]
    while not all(medida.inicio for medida in cruces):
        time.sleep(0.01)
    time.sleep(1.0)  # ya en la comparación, que es lo que ocupa los núcleos
    csvs = _csvs(sesion, marco, carpeta, veces_csv, f"csv_{opcion}")
    for medida in cruces:
        medida.esperar()
    if max(medida.fin for medida in csvs) > min(medida.fin for medida in cruces):
        raise RuntimeError("Un .csv terminó con algún cruce ya parado: la medida no vale.")
    return max(medida.fin for medida in cruces) - inicio, cruces, csvs


def ejecutar_concurrencia(
    filas: int, filas_csv: int, repeticiones: int, veces_csv: int, exclusiva: bool = True
) -> None:
    """Las cuatro medidas de §5.1 y las dos reglas de §5.2, en el planificador real.

    1. Dos cruces de ``filas`` filas (unos 50 000 únicos por lado) a la vez, frente
       a uno detrás de otro.
    2. Mientras corren, un ``.csv`` de ``filas_csv`` filas: lo que tarda en empezar
       y en terminar (desde que se lanza), frente a solo.
    3. Dos copias con openpyxl de 2 000 000 de celdas a la vez: el pico de memoria
       total. Cada caso en un proceso nuevo (``--memoria-openpyxl``): el pico que dan
       Windows y Linux es el del proceso entero desde que arrancó, y los cruces de
       antes no deben contar. Con ``exclusiva`` (por defecto), las copias llevan la
       marca que les pone el servidor (``es_exclusiva``) y no van a la vez: se mide lo
       que ocurre de verdad. Sin ella (``--sin-exclusiva``), van a la vez: es lo que
       mide la regla de memoria de §5.2. También se mide una sola copia de cada clase,
       como referencia.
    4. Las dos opciones de núcleos, (a) y (b), en los puntos 1 y 2.

    Las repeticiones alternan el orden de (a) y (b), para que ninguna salga
    favorecida por ir siempre primero; las reglas se aplican a las medianas.
    """
    print(
        f"Concurrencia: Python {sys.version.split()[0]}, {os.cpu_count()} núcleos, "
        f"{time.strftime('%Y-%m-%d %H:%M')}; hilos pesados {ajustes.hilos_pesados}, "
        f"ligeros {ajustes.hilos_ligeros}"
    )
    pares = [generar_datos(filas, semilla=7), generar_datos(filas, semilla=8)]
    marco = _marco_csv(filas_csv)
    totales: dict[str, list[float]] = {"secuencial": [], "a": [], "b": []}
    csv_tiempos: dict[str, list[float]] = {"solo": [], "a": [], "b": []}
    csv_esperas: dict[str, list[float]] = {"solo": [], "a": [], "b": []}

    with tempfile.TemporaryDirectory(prefix="benchmark_concurrencia_") as nombre_carpeta:
        carpeta = Path(nombre_carpeta)
        ahora = time.time()
        sesion = Sesion(
            identificador="medida", directorio=carpeta, creada=ahora, ultimo_acceso=ahora
        )
        try:
            for medida in _csvs(sesion, marco, carpeta, veces_csv, "csv_solo"):
                csv_tiempos["solo"].append(medida.total)
                csv_esperas["solo"].append(medida.espera)
            print(
                f"csv solo: {marco.height:,} filas x {marco.width} columnas; mediana de "
                f"{veces_csv}: empieza {statistics.median(csv_esperas['solo']) * 1000:.1f} ms, "
                f"termina {statistics.median(csv_tiempos['solo']):.3f} s".replace(",", " ")
            )
            for repeticion in range(repeticiones):
                inicio = time.perf_counter()
                for a, b in pares:
                    datos = ejecutar_cruce(a, b, ConfiguracionCruce()).estadisticas
                    print(
                        f"  cruce suelto: {datos.unicos_normalizados_a:,} x "
                        f"{datos.unicos_normalizados_b:,} únicos, "
                        f"{datos.segundos_total:.2f} s".replace(",", " ")
                    )
                segundos = time.perf_counter() - inicio
                totales["secuencial"].append(segundos)
                print(f"[{repeticion + 1}] dos cruces uno detrás de otro: {segundos:.2f} s")
                for opcion in ("a", "b") if repeticion % 2 == 0 else ("b", "a"):
                    total, cruces, csvs = _cruces_a_la_vez(
                        sesion, pares, opcion, marco, carpeta, veces_csv
                    )
                    totales[opcion].append(total)
                    csv_tiempos[opcion].extend(medida.total for medida in csvs)
                    csv_esperas[opcion].extend(medida.espera for medida in csvs)
                    print(
                        f"[{repeticion + 1}] ({opcion}) dos cruces a la vez: {total:.2f} s "
                        f"(cada uno {', '.join(f'{m.duracion:.2f}' for m in cruces)} s); "
                        f"csv: empieza {statistics.median(m.espera for m in csvs) * 1000:.1f} ms "
                        f"(máx. {max(m.espera for m in csvs) * 1000:.1f}), termina "
                        f"{statistics.median(m.total for m in csvs):.3f} s "
                        f"(máx. {max(m.total for m in csvs):.3f})"
                    )
        finally:
            registro_tareas.cerrar()

    if exclusiva:
        print(
            "Memoria, con la marca de exclusiva (como en el servidor: las copias de más de "
            f"{_miles(ajustes.celdas_exclusiva_openpyxl)} celdas, una detrás de otra); cada "
            "caso en un proceso nuevo, pico total del proceso:"
        )
    else:
        print(
            "Memoria, sin la marca de exclusiva (--sin-exclusiva: las dos copias a la vez, "
            "lo que mide la regla de §5.2); cada caso en un proceso nuevo, pico total del "
            "proceso:"
        )
    picos: list[float] = []
    una_copia: dict[str, float] = {}
    for clase in ("unir", "limpiar"):
        for copias in (1, 2):
            salida = subprocess.run(
                [
                    sys.executable,
                    str(Path(__file__).resolve()),
                    "--memoria-openpyxl",
                    clase,
                    "--copias",
                    str(copias),
                    *([] if exclusiva else ["--sin-exclusiva"]),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                check=True,
            )
            resumen, pico = _lineas_del_caso(salida.stdout)
            print(f"  {resumen}")
            if copias == 2:
                picos.append(pico)
            else:
                una_copia[clase] = pico

    total_a, total_b = statistics.median(totales["a"]), statistics.median(totales["b"])
    csv_a, csv_b = statistics.median(csv_tiempos["a"]), statistics.median(csv_tiempos["b"])
    csv_solo = statistics.median(csv_tiempos["solo"])
    print("Resumen (medianas):")
    print(
        f"  punto 1: uno detrás de otro {statistics.median(totales['secuencial']):.2f} s; "
        f"a la vez (a) {total_a:.2f} s, (b) {total_b:.2f} s; "
        f"(a) frente a (b): {(total_a / total_b - 1) * 100:+.1f} %"
    )
    print(
        f"  punto 2: csv solo {csv_solo:.3f} s; con dos cruces (a) {csv_a:.3f} s "
        f"(x{csv_a / csv_solo:.2f}), (b) {csv_b:.3f} s (x{csv_b / csv_solo:.2f}); "
        f"lo más que tardó en empezar: (a) {max(csv_esperas['a']) * 1000:.1f} ms, "
        f"(b) {max(csv_esperas['b']) * 1000:.1f} ms"
    )
    csv_lento = csv_a > 2 * csv_solo
    total_peor = total_a > 1.10 * total_b
    print(
        f"  regla de núcleos (§5.2): csv (a) > 2 x solo: {'SI' if csv_lento else 'no'}; "
        f"total (a) > 1,10 x (b): {'SI' if total_peor else 'no'} "
        f"-> opción ({'b' if csv_lento or total_peor else 'a'})"
    )
    pico = max(picos)
    referencia = (
        f"una sola copia: unir {_miles(una_copia['unir'])} MB, "
        f"limpiar {_miles(una_copia['limpiar'])} MB"
    )
    if exclusiva:
        # Con la marca, dos copias grandes no van a la vez: el pico de dos debe ser el
        # de una sola. Es lo que se espera del servidor, no la regla (que mide sin ella).
        cabe = "cabe" if pico <= UMBRAL_MEMORIA_MB else "NO CABE"
        print(
            f"  memoria con la marca de exclusiva: pico de dos copias {_miles(pico)} MB "
            f"({referencia}); tope de §1, {_miles(UMBRAL_MEMORIA_MB)} MB -> {cabe}. "
            "La regla de §5.2 se mide con --sin-exclusiva"
        )
    else:
        decision = "copias exclusivas" if pico > UMBRAL_MEMORIA_MB else "sin marca de exclusiva"
        print(
            f"  regla de memoria (§5.2), sin la marca: pico de dos copias a la vez "
            f"{_miles(pico)} MB ({referencia}) frente a {_miles(UMBRAL_MEMORIA_MB)} MB -> "
            f"{decision}"
        )


def _libro_de_copia(
    filas: int, columnas: int, carpeta: Path, nombre: str
) -> tuple[Path, pl.DataFrame]:
    """Un ``.xlsx`` de ``filas`` x ``columnas`` con nombres, y sus datos."""
    azar = random.Random(43)
    posibles = [_nombre(azar) for _ in range(1000)]
    datos = pl.DataFrame(
        {
            f"C{c}": [posibles[(numero * (c + 3)) % 1000] for numero in range(filas)]
            for c in range(columnas)
        }
    )
    ruta = carpeta / nombre
    escribir_xlsx(datos, ruta, nombre_hoja="Datos")
    return ruta, datos


# Las dos líneas que el caso de memoria (en su propio proceso) le pasa a quien lo lanzó,
# marcadas: así un aviso o un registro que salga por la misma salida no las descoloca
# (antes se tomaban las dos últimas líneas).
_MARCA_RESUMEN = "RESUMEN: "
_MARCA_PICO = "PICO_RESIDENTE_MB: "


def _lineas_del_caso(salida: str) -> tuple[str, float]:
    """El resumen y el pico residente que imprimió ``medir_memoria_openpyxl``."""
    resumen = pico = None
    for linea in salida.splitlines():
        if linea.startswith(_MARCA_RESUMEN):
            resumen = linea[len(_MARCA_RESUMEN) :]
        elif linea.startswith(_MARCA_PICO):
            pico = float(linea[len(_MARCA_PICO) :])
    if resumen is None or pico is None:
        raise RuntimeError(f"el caso de memoria no dio sus cifras; su salida: {salida[-2000:]}")
    return resumen, pico


def medir_memoria_openpyxl(
    clase: str, copias: int, exclusiva: bool = True, columnas: int = 10
) -> None:
    """Punto 3, en un proceso propio: ``copias`` copias con openpyxl.

    ``unir``: la unión con el formato del primero, con 2 000 000 de celdas en total
    (el tope ``max_celdas_formato``): el primero es pequeño y openpyxl escribe celda
    a celda las demás. ``limpiar``: la copia de limpiar de un libro de 2 000 000 de
    celdas, que openpyxl carga entero (como las otras copias que abren el libro:
    separar y la copia marcada). Cada copia es un trabajo pesado de una persona
    distinta, en el planificador real. Con ``exclusiva`` llevan la marca que les
    pondría el servidor (``es_exclusiva``: de más de ``celdas_exclusiva_openpyxl``
    celdas) y van una detrás de otra; sin ella, con dos hilos pesados, a la vez.

    Imprime una línea para leer y, en la última, el pico residente en MB (para
    ``ejecutar_concurrencia``).
    """
    filas = CELDAS_COPIA // columnas
    with tempfile.TemporaryDirectory(prefix="benchmark_memoria_") as nombre_carpeta:
        carpeta = Path(nombre_carpeta)
        ahora = time.time()
        sesion = Sesion(
            identificador="medida", directorio=carpeta, creada=ahora, ultimo_acceso=ahora
        )
        trabajos: list[Trabajo] = []
        if clase == "unir":
            filas_primero = 1_000
            ruta, primero = _libro_de_copia(filas_primero, columnas, carpeta, "primero.xlsx")
            resto = _libro_de_copia(filas - filas_primero, columnas, carpeta, "resto.xlsx")[1]
            nombres = ["primero.xlsx", "resto.xlsx"]
            marcos = [primero, resto]
            plan = planificar(
                [(n, m.columns, tipos_utiles(m)) for n, m in zip(nombres, marcos, strict=True)]
            )
            union = unir(marcos, nombres, plan, con_origen=False)
            del resto, marcos
            for numero in range(copias):

                def copia_unir(
                    informar: Callable[[str, int, int], None],
                    destino: Path = carpeta / f"union_{numero}.xlsx",
                ) -> object:
                    return escribir_union_con_formato(
                        ruta, "Datos", primero.columns, filas_primero, union, destino, informar
                    )

                trabajos.append(copia_unir)
        else:
            ruta, datos = _libro_de_copia(filas, columnas, carpeta, "base.xlsx")
            azar = random.Random(47)
            celdas = azar.sample(range(filas * columnas), filas * columnas // 20)
            filas_cambio = [celda // columnas for celda in celdas]
            columnas_cambio = [f"C{celda % columnas}" for celda in celdas]
            cambios = pl.DataFrame(
                {
                    "fila": filas_cambio,
                    "columna": columnas_cambio,
                    "antes": [
                        datos[fila, columna]
                        for fila, columna in zip(filas_cambio, columnas_cambio, strict=True)
                    ],
                    "despues": ["LIMPIO"] * len(celdas),
                }
            )
            nombres_columnas = datos.columns
            del datos
            for numero in range(copias):

                def copia_limpiar(
                    informar: Callable[[str, int, int], None],
                    destino: Path = carpeta / f"limpia_{numero}.xlsx",
                ) -> object:
                    return escribir_limpieza(
                        ruta, "Datos", nombres_columnas, cambios, destino, informar
                    )

                trabajos.append(copia_limpiar)
        antes = pico_memoria_mb()[0]
        inicio = time.perf_counter()
        try:
            medidas = [
                _lanzar_medido(
                    sesion,
                    trabajo,
                    f"persona{numero}",
                    "pesado",
                    exclusiva and es_exclusiva(CELDAS_COPIA),
                )
                for numero, trabajo in enumerate(trabajos)
            ]
            for medida in medidas:
                medida.esperar()
        finally:
            registro_tareas.cerrar()
        segundos = time.perf_counter() - inicio
        residente, privada = pico_memoria_mb()
        privada_texto = "" if privada is None else f", {_miles(privada)} MB privada"
        marca = (
            "con la marca de exclusiva"
            if exclusiva and es_exclusiva(CELDAS_COPIA)
            else "sin la marca de exclusiva"
        )
        print(
            f"{_MARCA_RESUMEN}{clase}, {copias} copia(s) de {_miles(CELDAS_COPIA)} celdas, "
            f"{marca}: "
            f"{segundos:.1f} s (cada una {', '.join(f'{m.duracion:.1f}' for m in medidas)} s); "
            f"pico antes de las copias {_miles(antes)} MB; PICO {_miles(residente)} MB "
            f"residente{privada_texto}"
        )
        print(f"{_MARCA_PICO}{residente:.1f}")


def main() -> None:
    analizador = argparse.ArgumentParser(description="Benchmark del cruce difuso")
    analizador.add_argument("--tamanos", default="1000,10000,50000")
    analizador.add_argument("--sin-escritura", action="store_true")
    analizador.add_argument(
        "--exacta", action="store_true", help="medir el cruce con columna exacta"
    )
    analizador.add_argument("--unir", action="store_true", help="medir «Unir varios archivos»")
    analizador.add_argument("--limpiar", action="store_true", help="medir «Limpiar columnas»")
    analizador.add_argument(
        "--revisar", action="store_true", help="medir «Revisar un archivo», por la API"
    )
    analizador.add_argument(
        "--comparar", action="store_true", help="medir «Comparar dos versiones»"
    )
    analizador.add_argument(
        "--duplicados", action="store_true", help="medir «Encontrar duplicados» en vez del cruce"
    )
    analizador.add_argument(
        "--descarga",
        action="store_true",
        help="medir la generación de la descarga del cruce con max_filas_excel filas",
    )
    analizador.add_argument(
        "--escritor",
        choices=("rust", "xlsxwriter"),
        default="rust",
        help="con --descarga: el escritor de .xlsx (xlsxwriter fuerza el de respaldo)",
    )
    analizador.add_argument(
        "--aplicar",
        action="store_true",
        help="medir «aplicar» de Consolidar: base de 100 000 filas, 5 %% de celdas cambiadas",
    )
    analizador.add_argument(
        "--columnas",
        type=int,
        default=10,
        help="con --descarga: columnas por lado; con --aplicar: del base (10)",
    )
    analizador.add_argument(
        "--concurrencia",
        action="store_true",
        help="medir las dos colas (spec de las dos colas, §5): cruces a la vez, un .csv "
        "mientras tanto, la memoria de dos copias con openpyxl y las dos opciones de núcleos",
    )
    analizador.add_argument(
        "--repeticiones", type=int, default=2, help="con --concurrencia: rondas (2)"
    )
    # Uso interno de --concurrencia: cada medida de memoria en un proceso nuevo.
    analizador.add_argument(
        "--memoria-openpyxl", choices=("unir", "limpiar"), help=argparse.SUPPRESS
    )
    analizador.add_argument(
        "--revision", action="store_true", help="medir decidir las parejas a mano, por la API"
    )
    analizador.add_argument(
        "--varios",
        action="store_true",
        help="medir el cruce por varios datos (20 000 filas, y 100 000 con columna exacta)",
    )
    analizador.add_argument(
        "--depurar", action="store_true", help="medir la depuración de duplicados, por la API"
    )
    analizador.add_argument(
        "--cabecera",
        action="store_true",
        help="medir la lectura con y sin un título encima (100 000 filas por 10 columnas)",
    )
    analizador.add_argument("--copias", type=int, default=2, help=argparse.SUPPRESS)
    analizador.add_argument(
        "--sin-exclusiva",
        action="store_true",
        help="con --concurrencia: las copias con openpyxl sin la marca de exclusiva, a la "
        "vez (lo que mide la regla de memoria de la spec, §5.2)",
    )
    argumentos = analizador.parse_args()

    if argumentos.memoria_openpyxl:
        medir_memoria_openpyxl(
            argumentos.memoria_openpyxl,
            argumentos.copias,
            exclusiva=not argumentos.sin_exclusiva,
        )
        return
    if argumentos.concurrencia:
        ejecutar_concurrencia(
            50_000,
            100_000,
            argumentos.repeticiones,
            veces_csv=5,
            exclusiva=not argumentos.sin_exclusiva,
        )
        return

    if argumentos.aplicar:
        ejecutar_aplicar(100_000, argumentos.columnas)
        return

    if argumentos.descarga:
        if argumentos.escritor == "xlsxwriter":
            generacion_salida._cruce_xlsx = None
        ejecutar_descarga(ajustes.max_filas_excel, argumentos.columnas)
        return

    if argumentos.cabecera:
        ejecutar_cabecera(100_000)
        return
    if argumentos.limpiar:
        ejecutar_limpiar([int(valor) for valor in argumentos.tamanos.split(",")])
        return
    if argumentos.unir:
        ejecutar_unir([int(valor) for valor in argumentos.tamanos.split(",")])
        return
    if argumentos.comparar:
        ejecutar_comparar([int(valor) for valor in argumentos.tamanos.split(",")])
        return
    if argumentos.exacta:
        ejecutar_exacta([int(valor) for valor in argumentos.tamanos.split(",")])
        return
    if argumentos.varios:
        ejecutar_varios(20_000, 100_000)
        return
    if argumentos.revision:
        ejecutar_revision(int(argumentos.tamanos.split(",")[-1]))
        return
    if argumentos.revisar:
        ejecutar_revisar(int(argumentos.tamanos.split(",")[-1]))
        return
    if argumentos.depurar:
        ejecutar_depurar(int(argumentos.tamanos.split(",")[-1]))
        return
    if argumentos.duplicados:
        ejecutar_duplicados([int(valor) for valor in argumentos.tamanos.split(",")])
        return

    ejecutar(
        [int(valor) for valor in argumentos.tamanos.split(",")],
        escribir=not argumentos.sin_escritura,
    )


if __name__ == "__main__":
    main()

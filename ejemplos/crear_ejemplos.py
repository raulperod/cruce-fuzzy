"""Genera archivos de ejemplo para probar la aplicación.

Los datos son inventados. Están construidos a propósito con las dificultades
reales de un cruce de padrones: acentos que se pierden, apellidos
intercambiados, erratas de captura, nombres abreviados, valores repetidos,
filas sin equivalente y una columna con texto que una hoja de cálculo
interpretaría como fórmula.

Uso:  python ejemplos/crear_ejemplos.py
"""

from __future__ import annotations

import csv
import datetime as dt
import io
from pathlib import Path
from typing import Any

import xlsxwriter

CARPETA = Path(__file__).resolve().parent

# El Archivo A imita una exportación de un sistema antiguo: separador de punto
# y coma y codificación cp1252, que es lo que sale de muchas herramientas en
# equipos en español.
PADRON = [
    ["NOMBRE", "CLAVE", "MUNICIPIO", "OBSERVACIONES"],
    ["José Pérez Muñoz", "00071", "Cuauhtémoc", "titular"],
    ["María-José González Núñez", "00042", "Coyoacán", "titular"],
    ["Luis Ramírez Ortiz", "00100", "Iztapalapa", "sin expediente"],
    ["Ana Sofía Núñez Peña", "00113", "Tlalpan", "titular"],
    ["Ángel Iñíguez Peña", "00205", "Benito Juárez", "revisión pendiente"],
    ["Ma. Guadalupe Torres Lara", "00318", "Xochimilco", "abreviado en origen"],
    ["Carlos Alberto Flores Rivera", "00420", "Azcapotzalco", "titular"],
    ["Patricia Hernández Solís", "00511", "Miguel Hidalgo", "titular"],
    ["Jorge Luis Martínez Gil", "00622", "Álvaro Obregón", "sin expediente"],
    ["Elena Vázquez Domínguez", "00733", "Tláhuac", "titular"],
    ["Pedro Navarro Alcántara", "00844", "Gustavo A. Madero", "titular"],
    ["Rosa María Aguilar Cruz", "00955", "Venustiano Carranza", "duplicado"],
    ["Rosa María Aguilar Cruz", "00956", "Venustiano Carranza", "duplicado"],
    ["Sofía Beltrán Ocampo", "01066", "Cuajimalpa", "sin expediente"],
    ["Miguel Ángel Ríos Castañeda", "01177", "Magdalena Contreras", "titular"],
]

# El Archivo B imita otro sistema: Excel de dos hojas, con los nombres
# capturados sin acentos y con los apellidos a veces intercambiados.
EXPEDIENTES = [
    ["NOMBRE COMPLETO", "EXPEDIENTE", "FECHA"],
    ["JOSE PEREZ MUNOZ", "EXP-2026-001", "2026-01-15"],
    ["GONZALEZ NUNEZ MARIA JOSE", "EXP-2026-002", "2026-01-18"],
    ["ANA SOFIA NUNES PENA", "EXP-2026-003", "2026-02-02"],
    ["ANGEL INIGUEZ PENA", "EXP-2026-004", "2026-02-07"],
    ["MARIA GUADALUPE TORRES LARA", "EXP-2026-005", "2026-02-11"],
    ["CARLOS ALBERTO FLORES RIVERA", "EXP-2026-006", "2026-03-01"],
    ["PATRICIA HERNANDES SOLIS", "EXP-2026-007", "2026-03-04"],
    ["VAZQUEZ DOMINGUEZ ELENA", "EXP-2026-008", "2026-03-09"],
    ["PEDRO NAVARRO ALCANTARA", "EXP-2026-009", "2026-03-14"],
    ["ROSA MARIA AGUILAR CRUZ", "EXP-2026-010", "2026-03-20"],
    ["MIGUEL A. RIOS CASTANEDA", "EXP-2026-011", "2026-04-02"],
    ["FERNANDO SALAZAR MEJIA", "EXP-2026-012", "2026-04-05"],
    ["LETICIA CAMPOS ARELLANO", "EXP-2026-013", "2026-04-11"],
]

BAJAS = [
    ["MOTIVO", "TOTAL"],
    ["Duplicado", 2],
    ["Fuera de ámbito", 5],
]


def crear_padron(destino: Path) -> Path:
    memoria = io.StringIO()
    csv.writer(memoria, delimiter=";", lineterminator="\n").writerows(PADRON)
    destino.write_bytes(memoria.getvalue().encode("cp1252"))
    return destino


def crear_expedientes(destino: Path) -> Path:
    libro = xlsxwriter.Workbook(str(destino), {"strings_to_formulas": False})
    for nombre, filas in (("Expedientes", EXPEDIENTES), ("Resumen de bajas", BAJAS)):
        hoja = libro.add_worksheet(nombre)
        for numero, fila in enumerate(filas):
            hoja.write_row(numero, 0, fila)
    libro.close()
    return destino


# ---------------------------------------------------------------------------
# Ejemplos para la consolidación de un archivo base
# ---------------------------------------------------------------------------

# Un formato que se reparte por áreas: las dos últimas columnas llegan vacías
# porque son justo las que cada área tiene que rellenar.
BASE_CONSOLIDACION = [
    ["FOLIO", "ASUNTO", "AREA ASIGNADA", "RESPONSABLE", "ESTATUS"],
    ["EXP-0001", "Solicitud de información", "Jurídico", None, None],
    ["EXP-0002", "Queja ciudadana", "Jurídico", None, None],
    ["EXP-0003", "Revisión de expediente", "Jurídico", None, None],
    ["EXP-0004", "Solicitud de copias", "Archivo", None, None],
    ["EXP-0005", "Consulta de antecedentes", "Archivo", None, None],
    ["EXP-0006", "Reposición de documento", "Archivo", None, None],
    ["EXP-0007", "Notificación pendiente", "Notificaciones", None, None],
    ["EXP-0008", "Cédula sin entregar", "Notificaciones", None, None],
]

# Lo que devuelve cada área: sólo rellenan sus filas. La fila EXP-0004 la
# rellenan las dos con valores distintos, para que se vea un conflicto.
DEVUELTO_JURIDICO = [
    ["FOLIO", "RESPONSABLE", "ESTATUS"],
    ["EXP-0001", "Lic. Ana Beltrán", "Concluido"],
    ["EXP-0002", "Lic. Ana Beltrán", "En trámite"],
    ["EXP-0003", "Lic. Mario Sandoval", "En trámite"],
    ["EXP-0004", "Lic. Mario Sandoval", "En trámite"],
]

DEVUELTO_ARCHIVO = [
    ["FOLIO", "RESPONSABLE", "ESTATUS"],
    ["EXP-0004", "C. Rosa Iñiguez", "Concluido"],
    ["EXP-0005", "C. Rosa Iñiguez", "Concluido"],
    ["EXP-0006", "C. Pedro Valenzuela", None],
    ["EXP-9999", "C. Pedro Valenzuela", "Concluido"],
]


# «Encontrar duplicados»: la misma persona escrita de varias formas, dos
# homónimos con distinta fecha de nacimiento, una cadena dudosa (la primera y
# la última no se parecen lo bastante entre sí) y un nombre vacío.
PADRON_DUPLICADOS: list[list[Any]] = [
    ["NOMBRE", "FECHA_NACIMIENTO", "MUNICIPIO"],
    ["María Guadalupe Hernández Ruiz", dt.date(1978, 4, 2), "Hermosillo"],
    ["Pedro Alonso Vega", dt.date(1990, 1, 15), "Cajeme"],
    ["Juan Carlos López Martínez", dt.date(1985, 3, 12), "Navojoa"],
    ["Ana Lucia Torres Mendoza", dt.date(1995, 9, 9), "Guaymas"],
    ["Roberto Sánchez Díaz", dt.date(1969, 11, 23), "Hermosillo"],
    ["MARIA GUADALUPE HERNANDEZ RUIZ", dt.date(1978, 4, 2), "Hermosillo"],
    ["Lucía Fernanda Ibarra Soto", dt.date(2001, 6, 30), "Nogales"],
    ["Juan Carlos López Martínez", dt.date(1992, 7, 30), "Hermosillo"],
    ["Ana Lucia Torres Mendosa", dt.date(1995, 9, 9), "Guaymas"],
    ["Óscar Duarte Félix", dt.date(1983, 2, 14), "Caborca"],
    [None, dt.date(1977, 8, 8), "Cajeme"],
    ["Roberto Sanchez Dias", dt.date(1969, 11, 23), "Hermosillo"],
    ["Ma. Guadalupe Hernandez Ruiz", dt.date(1978, 4, 2), "Hermosillo"],
    ["Fernanda Rosas Quintero", dt.date(1999, 12, 1), "Agua Prieta"],
    ["Ana Luisa Tores Mendosa", dt.date(1995, 9, 9), "Guaymas"],
    ["Héctor Manuel Valenzuela", dt.date(1974, 5, 19), "Navojoa"],
    ["Gabriela Ochoa Ruiz", dt.date(1988, 10, 10), "Nogales"],
    ["Ricardo Montaño Leyva", dt.date(1993, 3, 3), "San Luis Río Colorado"],
    ["Teresa Acosta Bojórquez", dt.date(1965, 7, 7), "Cajeme"],
    ["Daniel Esquer Moreno", dt.date(1997, 1, 21), "Hermosillo"],
    ["Patricia Gil Enríquez", dt.date(1980, 9, 1), "Guaymas"],
]


def crear_padron_con_duplicados(destino: Path) -> Path:
    """Padrón con duplicados escritos de forma distinta, en Excel con fechas."""
    libro = xlsxwriter.Workbook(str(destino), {"strings_to_formulas": False})
    hoja = libro.add_worksheet("Padrón")
    negrita = libro.add_format({"bold": True})
    fecha = libro.add_format({"num_format": "dd/mm/yyyy"})
    hoja.write_row(0, 0, PADRON_DUPLICADOS[0], negrita)
    for numero, fila in enumerate(PADRON_DUPLICADOS[1:], start=1):
        for posicion, valor in enumerate(fila):
            if isinstance(valor, dt.date):
                hoja.write_datetime(numero, posicion, dt.datetime.combine(valor, dt.time()), fecha)
            elif valor is not None:
                hoja.write(numero, posicion, valor)
    hoja.set_column(0, 0, 34)
    hoja.set_column(1, 2, 20)
    libro.close()
    return destino


# «Comparar dos versiones»: un seguimiento que se repartió y el que devuelve
# el área. La devuelta tiene cambios de los tres tipos, una fila añadida y otra
# quitada, una fecha escrita como texto que es la misma (no debe salir como
# cambio), un folio repetido y una columna nueva.
VERSION_ORIGINAL: list[list[Any]] = [
    ["FOLIO", "NOMBRE", "AREA", "RESPONSABLE", "ESTATUS", "FECHA_LIMITE"],
    *[
        [
            f"EXP-{numero:03d}",
            nombre,
            area,
            responsable,
            estatus,
            dt.date(2026, 10, numero),
        ]
        for numero, (nombre, area, responsable, estatus) in enumerate(
            [
                ("Ana Ruiz", "Jurídico", "Luis", "Pendiente"),
                ("Pedro Vega", "Archivo", "Marta", "En proceso"),
                ("Lucía Soto", "Jurídico", "Luis", "Pendiente"),
                ("Óscar Félix", "Archivo", "Marta", "Concluido"),
                ("Gabriela Ochoa", "Jurídico", "Luis", "Pendiente"),
                ("Daniel Esquer", "Archivo", "Marta", "Pendiente"),
                ("Teresa Acosta", "Jurídico", "Luis", "En proceso"),
                ("Ricardo Montaño", "Archivo", "Marta", "Pendiente"),
                ("Patricia Gil", "Jurídico", "Luis", "Concluido"),
                ("Héctor Valenzuela", "Archivo", "", "Pendiente"),
                ("Fernanda Rosas", "Jurídico", "Luis", "Pendiente"),
                ("Juan Carlos López", "Archivo", "Luis", "En proceso"),
                ("María Hernández", "Jurídico", "Marta", "Pendiente"),
                ("Roberto Sánchez", "Archivo", "Marta", "Pendiente"),
                ("Pedro Alonso", "Jurídico", "Luis", "Concluido"),
            ],
            start=1,
        )
    ],
]


def _version_devuelta() -> list[list[Any]]:
    filas = [list(fila) for fila in VERSION_ORIGINAL]
    filas[0].append("OBSERVACIONES")
    por_folio = {fila[0]: fila for fila in filas[1:]}
    for fila in filas[1:]:
        fila.append("")
    por_folio["EXP-003"][4] = "En proceso"  # modificada
    por_folio["EXP-005"][2] = "Archivo"  # modificada
    por_folio["EXP-008"][4] = "Concluido"  # modificada
    por_folio["EXP-010"][3] = "Marta"  # rellenada
    por_folio["EXP-012"][3] = ""  # borrada
    por_folio["EXP-006"][5] = "06/10/2026"  # la misma fecha, escrita como texto
    por_folio["EXP-007"][6] = "Llamar el lunes"  # columna nueva
    filas.remove(por_folio["EXP-014"])  # quitada
    filas.append(  # repetida: no se sabe cuál es la buena
        ["EXP-011", "Fernanda Rosas Q.", "Jurídico", "Luis", "Pendiente", dt.date(2026, 10, 11), ""]
    )
    filas.append(  # añadida
        ["EXP-016", "Lorena Quintero", "Archivo", "Marta", "Pendiente", dt.date(2026, 10, 16), ""]
    )
    return filas


def _escribir_version(destino: Path, filas: list[list[Any]]) -> Path:
    """Con color de cabecera y lista desplegable en ESTATUS, como un formato real."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.title = "Seguimiento"
    for fila in filas:
        hoja.append(fila)
    for celda in hoja[1]:
        celda.font = Font(bold=True, color="FFFFFF")
        celda.fill = PatternFill("solid", fgColor="1F4E79")
    for numero in range(2, len(filas) + 1):
        if isinstance(hoja.cell(row=numero, column=6).value, dt.date):
            hoja.cell(row=numero, column=6).number_format = "dd/mm/yyyy"
    lista = DataValidation(type="list", formula1='"Pendiente,En proceso,Concluido"')
    hoja.add_data_validation(lista)
    lista.add(f"E2:E{len(filas) + 20}")
    for letra, ancho in zip("ABCDEFG", (10, 22, 12, 14, 13, 14, 20), strict=True):
        hoja.column_dimensions[letra].width = ancho
    hoja.freeze_panes = "A2"
    libro.save(destino)
    return destino


def crear_versiones(carpeta: Path) -> tuple[Path, Path]:
    return (
        _escribir_version(carpeta / "version_original.xlsx", VERSION_ORIGINAL),
        _escribir_version(carpeta / "version_devuelta.xlsx", _version_devuelta()),
    )


def crear_partes_union(carpeta: Path) -> list[Path]:
    """Tres partes del mismo seguimiento, como las devolverían tres áreas.

    La primera conserva el formato (cabecera de color y lista desplegable); la
    segunda es un CSV con una columna más; la tercera trae las columnas en otro
    orden y una fecha escrita a mano.
    """
    from openpyxl import Workbook

    carpeta.mkdir(exist_ok=True)
    cabecera, *filas = VERSION_ORIGINAL
    primera = _escribir_version(carpeta / "parte_1_juridico.xlsx", [cabecera, *filas[:5]])

    segunda = carpeta / "parte_2_archivo.csv"
    with segunda.open("w", encoding="utf-8", newline="") as salida:
        escritor = csv.writer(salida)
        escritor.writerow([*cabecera, "OBSERVACIONES"])
        for numero, fila in enumerate(filas[5:9]):
            *resto, fecha = fila
            escritor.writerow([*resto, fecha.isoformat(), "Revisar" if numero == 1 else ""])

    orden = ["ESTATUS", "FOLIO", "NOMBRE", "AREA", "RESPONSABLE", "FECHA_LIMITE"]
    posiciones = [cabecera.index(nombre) for nombre in orden]
    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.title = "Seguimiento"
    hoja.append(orden)
    for numero, fila in enumerate(filas[9:]):
        valores = [fila[i] for i in posiciones]
        if numero == 2:
            valores[-1] = valores[-1].strftime("%d/%m/%Y")  # escrita a mano
        hoja.append(valores)
    tercera = carpeta / "parte_3_archivo.xlsx"
    libro.save(tercera)
    return [primera, segunda, tercera]


def crear_base_consolidacion(destino: Path) -> Path:
    """Base con formato: cabecera de color, anchos y panel inmovilizado."""
    libro = xlsxwriter.Workbook(str(destino), {"strings_to_formulas": False})
    hoja = libro.add_worksheet("Seguimiento")
    cabecera = libro.add_format(
        {"bold": True, "font_color": "#FFFFFF", "bg_color": "#1F4E79", "border": 1}
    )
    for posicion, nombre in enumerate(BASE_CONSOLIDACION[0]):
        hoja.write(0, posicion, nombre, cabecera)
        hoja.set_column(posicion, posicion, 28)
    for numero, fila in enumerate(BASE_CONSOLIDACION[1:], start=1):
        for posicion, valor in enumerate(fila):
            if valor is not None:
                hoja.write(numero, posicion, valor)
    hoja.freeze_panes(1, 0)
    hoja.autofilter(0, 0, len(BASE_CONSOLIDACION) - 1, len(BASE_CONSOLIDACION[0]) - 1)
    libro.close()
    return destino


def crear_devuelto(destino: Path, filas: list[list[Any]]) -> Path:
    libro = xlsxwriter.Workbook(str(destino), {"strings_to_formulas": False})
    hoja = libro.add_worksheet("Seguimiento")
    for numero, fila in enumerate(filas):
        for posicion, valor in enumerate(fila):
            if valor is not None:
                hoja.write(numero, posicion, valor)
    libro.close()
    return destino


# «Limpiar columnas»: un padrón capturado a mano. Espacios dobles y finales, un
# espacio duro (el que deja pegar desde una web), minúsculas y mayúsculas con
# partículas, acentos y Ñ, una celda con fórmula y una columna de fechas, que no
# se ofrece para limpiar. La fórmula lleva su resultado guardado, como lo deja
# Excel: sin él, la lectura la vería vacía y no habría nada que proteger.
PADRON_SUCIO: list[list[Any]] = [
    ["NOMBRE", "MUNICIPIO", "FECHA_ALTA"],
    ["  JUAN  DE LA CRUZ  ", "Hermosillo", dt.date(2024, 1, 15)],
    ["maría-josé   NÚÑEZ", "Cajeme  ", dt.date(2024, 2, 3)],
    ["Ana\u00a0Sofía  del Río", "Navojoa", dt.date(2024, 2, 20)],
    ["PEDRO PEÑA Y PEÑA", "  Guaymas", dt.date(2024, 3, 9)],
    ["josé   MUÑOZ ", "Nogales", dt.date(2024, 3, 28)],
    ["Lucía Ibarra", "Hermosillo", dt.date(2024, 4, 11)],
    ["", "Caborca", dt.date(2024, 5, 2)],
    ["   Óscar  DUARTE  ", "Cajeme", dt.date(2024, 5, 30)],
]
FILA_CON_FORMULA = 7  # la fila (de datos, desde 1) cuyo nombre es una fórmula


def crear_padron_sucio(destino: Path) -> Path:
    """Padrón con nombres mal escritos, cabecera de color y lista de municipios."""
    libro = xlsxwriter.Workbook(str(destino), {"strings_to_formulas": False})
    hoja = libro.add_worksheet("Padrón")
    cabecera = libro.add_format({"bold": True, "font_color": "#FFFFFF", "bg_color": "#1F4E79"})
    fecha = libro.add_format({"num_format": "dd/mm/yyyy"})
    for posicion, nombre in enumerate(PADRON_SUCIO[0]):
        hoja.write(0, posicion, nombre, cabecera)
    for numero, fila in enumerate(PADRON_SUCIO[1:], start=1):
        nombre, municipio, alta = fila
        if numero == FILA_CON_FORMULA:
            hoja.write_formula(numero, 0, '=CONCATENATE("  ana   ", "RUÍZ ")', None, "  ana   RUÍZ ")
        else:
            hoja.write(numero, 0, nombre)
        hoja.write(numero, 1, municipio)
        hoja.write_datetime(numero, 2, dt.datetime.combine(alta, dt.time()), fecha)
    hoja.data_validation(
        1,
        1,
        len(PADRON_SUCIO) + 20,
        1,
        {
            "validate": "list",
            "source": ["Hermosillo", "Cajeme", "Navojoa", "Guaymas", "Nogales", "Caborca"],
        },
    )
    hoja.set_column(0, 0, 32)
    hoja.set_column(1, 2, 18)
    hoja.freeze_panes(1, 0)
    libro.close()
    return destino


def main() -> None:
    padron = crear_padron(CARPETA / "padron_ejemplo.csv")
    expedientes = crear_expedientes(CARPETA / "expedientes_ejemplo.xlsx")

    print("Archivos de ejemplo creados:")
    print(f"  A: {padron.name}       ({len(PADRON) - 1} filas, CSV con ';' en cp1252)")
    print(f"  B: {expedientes.name}  ({len(EXPEDIENTES) - 1} filas, Excel de dos hojas)")
    print()
    print("Para probar: columna NOMBRE contra NOMBRE COMPLETO, umbral 80,")
    print("algoritmo token_sort_ratio. Cruzan 12 de las 15 filas (80 %).")

    base = crear_base_consolidacion(CARPETA / "seguimiento_base.xlsx")
    juridico = crear_devuelto(CARPETA / "devuelto_juridico.xlsx", DEVUELTO_JURIDICO)
    archivo = crear_devuelto(CARPETA / "devuelto_archivo.xlsx", DEVUELTO_ARCHIVO)

    print()
    print("Para probar la consolidación:")
    print(f"  base:      {base.name}      (8 filas; RESPONSABLE y ESTATUS vacías)")
    print(f"  devueltos: {juridico.name}, {archivo.name}")
    print("  clave FOLIO; actualizar RESPONSABLE y ESTATUS.")
    print("  Salen 9 rellenos y 2 conflictos: las dos áreas llenaron EXP-0004 con")
    print("  valores distintos, y el conflicto se marca en cada una de las dos")
    print("  columnas. Además 1 fila sin correspondencia (EXP-9999, que no está")
    print("  en la base) y 1 celda vacía que no borra nada (ESTATUS de EXP-0006).")

    duplicados = crear_padron_con_duplicados(CARPETA / "padron_con_duplicados.xlsx")
    print()
    print("Para probar «Encontrar duplicados»:")
    print(f"  archivo: {duplicados.name}  ({len(PADRON_DUPLICADOS) - 1} filas)")
    print("  columna NOMBRE, umbral 90. Con FECHA_NACIMIENTO como exacta salen 3")
    print("  grupos (uno por revisar: Ana Lucía / Ana Luisa) y los dos Juan Carlos")
    print("  quedan separados; sin ella, salen 4 grupos. Una fila no tiene nombre.")

    original, devuelta = crear_versiones(CARPETA)
    print()
    print("Para probar «Comparar dos versiones»:")
    print(f"  original: {original.name}   devuelta: {devuelta.name}")
    print("  clave FOLIO. Salen 5 celdas cambiadas (3 modificadas, 1 rellenada y")
    print("  1 borrada), 1 fila añadida (EXP-016), 1 quitada (EXP-014), el folio")
    print("  EXP-011 repetido en la devuelta y la columna nueva OBSERVACIONES. La")
    print("  fecha de EXP-006, escrita como texto, no sale como cambio.")

    partes = crear_partes_union(CARPETA / "partes_union")
    print()
    print("Para probar «Unir varios archivos»:")
    print(f"  carpeta {partes[0].parent.name}: " + ", ".join(p.name for p in partes))
    print("  Salen 15 filas y 8 columnas (con ARCHIVO). OBSERVACIONES sólo está en el")
    print("  CSV, y FECHA_LIMITE se une como texto porque en el CSV es texto. Con el")
    print("  formato del primero, el resultado conserva su cabecera y su lista de ESTATUS.")

    sucio = crear_padron_sucio(CARPETA / "padron_sucio.xlsx")
    print()
    print("Para probar «Limpiar columnas»:")
    print(f"  archivo: {sucio.name}  ({len(PADRON_SUCIO) - 1} filas)")
    print("  NOMBRE con espacios, Título y quitar acentos (conservando la Ñ): cambian")
    print("  las 8 celdas, pero una es una fórmula y no se toca (sale el aviso): se")
    print("  escriben 7. MUNICIPIO con espacios: cambian 2. En total, 10 celdas por")
    print("  ver y 9 escritas. FECHA_ALTA no se ofrece (es de fechas). El resultado")
    print("  conserva la cabecera de color y la lista de municipios.")


if __name__ == "__main__":
    main()

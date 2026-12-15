"""Los comentarios con hilo de Excel 365 sobreviven a las copias con openpyxl.

openpyxl no los entiende: al abrir sólo ve la nota que Excel guarda junto a
cada uno (con autor ``tc={id}`` y el texto «[Comentario encadenado]…»), y al
guardar descarta el comentario con hilo. Estas pruebas inyectan las partes tal
como las escribe Excel, porque un libro hecho con openpyxl no las tendría.
"""

from __future__ import annotations

import random
import re
import time
import zipfile
from pathlib import Path

import polars as pl
import pytest
from openpyxl import load_workbook
from openpyxl.comments import Comment

from servicios.consolidacion import Cambio, GrupoSeparado
from servicios.escritura_base import (
    escribir_base_actualizada,
    escribir_limpieza,
    escribir_union_con_formato,
    escribir_version_marcada,
    separar_por_columna,
)
from tests.test_escritura_base import (
    COLUMNAS_DATOS,
    PRIMERO,
    _cambios,
    _cambios_limpieza,
    _union,
    libro_con_estilo,
)

_NS = "http://schemas.microsoft.com/office/spreadsheetml/2018/threadedcomments"
_TIPO_REL_HILO = "http://schemas.microsoft.com/office/2017/10/relationships/threadedComment"
_TIPO_REL_PERSONA = "http://schemas.microsoft.com/office/2017/10/relationships/person"
_PERSONA = "{11111111-1111-1111-1111-111111111111}"

# (celda, id, id del padre o None, texto)
HILOS = [
    ("A1", "{AAAAAAAA-0000-0000-0000-000000000001}", None, "Escriba el área"),
    ("B3", "{AAAAAAAA-0000-0000-0000-000000000002}", None, "Revisar estatus"),
    (
        "B3",
        "{AAAAAAAA-0000-0000-0000-000000000003}",
        "{AAAAAAAA-0000-0000-0000-000000000002}",
        "Ya revisado",
    ),
    ("C4", "{AAAAAAAA-0000-0000-0000-000000000004}", None, "Falta responsable"),
]


def _nota_de_excel(texto: str) -> str:
    return (
        "[Comentario encadenado]\n\nSu versión de Excel le permite leer este comentario "
        f"encadenado; sin embargo, las ediciones que se hagan en él se quitarán…\n\nComentario:\n"
        f"    {texto}"
    )


Hilo = tuple[str, str, str | None, str]


def libro_con_hilos(
    ruta: Path,
    hilos: list[Hilo] | None = None,
    otra_hoja: list[Hilo] | None = None,
    comillas: str = '"',
) -> Path:
    """`libro_con_estilo` con comentarios con hilo como los guarda Excel 365.

    ``hilos`` van en la hoja «Datos» (por defecto, `HILOS`); ``otra_hoja``, en
    una segunda hoja «Otra». ``comillas`` es la comilla de los atributos."""
    por_hoja = {"Datos": HILOS if hilos is None else hilos}
    libro_con_estilo(ruta)
    libro = load_workbook(ruta)
    if otra_hoja is not None:
        libro.create_sheet("Otra")["A1"] = "OTRA"
        por_hoja["Otra"] = otra_hoja
    for titulo, lista in por_hoja.items():
        for celda, identificador, padre, texto in lista:
            if padre is None:
                libro[titulo][celda].comment = Comment(_nota_de_excel(texto), f"tc={identificador}")
    libro.save(ruta)

    q = comillas
    with zipfile.ZipFile(ruta) as paquete:
        partes = {nombre: paquete.read(nombre) for nombre in paquete.namelist()}
    tipos = ""
    for numero, lista in enumerate(por_hoja.values(), start=1):
        comentarios = "".join(
            f"<threadedComment ref={q}{celda}{q} dT={q}2026-10-01T10:00:00.00{q} "
            f"personId={q}{_PERSONA}{q} id={q}{identificador}{q}"
            + (f" parentId={q}{padre}{q}" if padre else "")
            + f"><text>{texto}</text></threadedComment>"
            for celda, identificador, padre, texto in lista
        )
        partes[f"xl/threadedComments/threadedComment{numero}.xml"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<ThreadedComments xmlns="{_NS}" '
            'xmlns:x="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f"{comentarios}</ThreadedComments>"
        ).encode()
        rels = f"xl/worksheets/_rels/sheet{numero}.xml.rels"
        partes[rels] = (
            partes[rels]
            .decode()
            .replace(
                "</Relationships>",
                f'<Relationship Id="rIdHilo" Type="{_TIPO_REL_HILO}" '
                f'Target="../threadedComments/threadedComment{numero}.xml"/></Relationships>',
            )
            .encode()
        )
        tipos += (
            f'<Override PartName="/xl/threadedComments/threadedComment{numero}.xml" '
            'ContentType="application/vnd.ms-excel.threadedcomments+xml"/>'
        )
    partes["xl/persons/person.xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<personList xmlns="{_NS}" '
        'xmlns:x="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<person displayName="Ana" id="{_PERSONA}" userId="ana" providerId="None"/>'
        "</personList>"
    ).encode()
    partes["xl/_rels/workbook.xml.rels"] = (
        partes["xl/_rels/workbook.xml.rels"]
        .decode()
        .replace(
            "</Relationships>",
            f'<Relationship Id="rIdPersona" Type="{_TIPO_REL_PERSONA}" '
            'Target="persons/person.xml"/></Relationships>',
        )
        .encode()
    )
    partes["[Content_Types].xml"] = (
        partes["[Content_Types].xml"]
        .decode()
        .replace(
            "</Types>",
            tipos + '<Override PartName="/xl/persons/person.xml" '
            'ContentType="application/vnd.ms-excel.person+xml"/></Types>',
        )
        .encode()
    )
    with zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED) as paquete:
        for nombre, contenido in partes.items():
            paquete.writestr(nombre, contenido)
    return ruta


def hilos_de(ruta: Path, hoja: int = 1) -> dict[str, list[tuple[str, str | None, str]]]:
    """Los comentarios con hilo de una hoja del libro (por su número), por
    celda, comprobando que el paquete los enlaza como Excel espera (relación de
    la hoja, tipo de contenido y lista de personas). Sin ellos, vacío."""
    with zipfile.ZipFile(ruta) as paquete:
        nombres = set(paquete.namelist())
        rels_hoja = paquete.read(f"xl/worksheets/_rels/sheet{hoja}.xml.rels").decode()
        destinos = re.findall(rf'Type="{re.escape(_TIPO_REL_HILO)}" Target="([^"]+)"', rels_hoja)
        destinos += re.findall(rf'Target="([^"]+)" Type="{re.escape(_TIPO_REL_HILO)}"', rels_hoja)
        if not destinos:
            if hoja == 1:
                assert not any("threadedComment" in n for n in nombres)
            return {}
        (destino,) = destinos
        parte = "xl/" + destino.replace("../", "")
        assert parte in nombres
        tipos = paquete.read("[Content_Types].xml").decode()
        assert f'PartName="/{parte}"' in tipos
        assert "application/vnd.ms-excel.person+xml" in tipos
        assert _TIPO_REL_PERSONA in paquete.read("xl/_rels/workbook.xml.rels").decode()
        assert "xl/persons/person.xml" in nombres
        xml = paquete.read(parte).decode()
    resultado: dict[str, list[tuple[str, str | None, str]]] = {}
    for etiqueta, texto in re.findall(
        r"(<threadedComment [^>]*>)<text>(.*?)</text></threadedComment>", xml
    ):
        atributos = {
            nombre: valor for nombre, _, valor in re.findall(r"""(\w+)=(["'])(.*?)\2""", etiqueta)
        }
        resultado.setdefault(atributos["ref"], []).append(
            (atributos["id"], atributos.get("parentId"), texto)
        )
    return resultado


def _actualizar(origen: Path, destino: Path) -> Path:
    cambio = Cambio(
        fila_base=0,
        clave="1",
        columna="RESPONSABLE",
        valor_actual="",
        valor_nuevo="Ana",
        tipo="relleno",
        origen="equipo.xlsx",
        valor_crudo="Ana",
    )
    return escribir_base_actualizada(origen, "Datos", COLUMNAS_DATOS, [cambio], destino)


def test_separar_mueve_cada_hilo_con_su_fila(tmp_path: Path) -> None:
    """La cabecera va a todos los archivos; los de una fila, con esa fila a su
    nueva posición. Las respuestas acompañan a su comentario."""
    origen = libro_con_hilos(tmp_path / "origen.xlsx")
    directorio = tmp_path / "salida"
    directorio.mkdir()
    sur, norte = separar_por_columna(
        origen,
        "Datos",
        COLUMNAS_DATOS,
        3,
        [GrupoSeparado(("SUR",), (1,)), GrupoSeparado(("NORTE",), (0, 2))],
        directorio,
    )

    cabecera = [(HILOS[0][1], None, "Escriba el área")]
    assert hilos_de(sur.archivo_temporal) == {
        "A1": cabecera,
        # La fila 3 del original (índice 1) es la primera de datos del archivo.
        "B2": [(HILOS[1][1], None, "Revisar estatus"), (HILOS[2][1], HILOS[1][1], "Ya revisado")],
    }
    # La fila 4 del original (índice 2) es la segunda de datos de «NORTE».
    assert hilos_de(norte.archivo_temporal) == {
        "A1": cabecera,
        "C3": [(HILOS[3][1], None, "Falta responsable")],
    }


def test_actualizar_conserva_los_hilos(tmp_path: Path) -> None:
    origen = libro_con_hilos(tmp_path / "origen.xlsx")
    destino = _actualizar(origen, tmp_path / "actualizado.xlsx")
    assert hilos_de(destino) == hilos_de(origen)
    assert load_workbook(destino)["Datos"]["C2"].value == "Ana"


def test_actualizar_dos_rondas_seguidas(tmp_path: Path) -> None:
    """La segunda ronda de Consolidar abre la salida de la primera."""
    origen = libro_con_hilos(tmp_path / "origen.xlsx")
    primera = _actualizar(origen, tmp_path / "ronda1.xlsx")
    segunda = _actualizar(primera, tmp_path / "ronda2.xlsx")
    assert hilos_de(segunda) == hilos_de(origen)
    with zipfile.ZipFile(segunda) as paquete:
        assert [n for n in paquete.namelist() if "persons/" in n] == ["xl/persons/person.xml"]


def test_actualizar_conserva_los_hilos_de_otra_hoja(tmp_path: Path) -> None:
    otra: list[Hilo] = [("A1", "{BBBBBBBB-0000-0000-0000-000000000001}", None, "En la otra")]
    origen = libro_con_hilos(tmp_path / "origen.xlsx", otra_hoja=otra)
    destino = _actualizar(origen, tmp_path / "actualizado.xlsx")
    assert hilos_de(destino) == hilos_de(origen)
    assert hilos_de(destino, hoja=2) == {"A1": [(otra[0][1], None, "En la otra")]}


def test_atributos_con_comillas_simples(tmp_path: Path) -> None:
    origen = libro_con_hilos(tmp_path / "origen.xlsx", comillas="'")
    destino = _actualizar(origen, tmp_path / "actualizado.xlsx")
    assert hilos_de(destino) == hilos_de(origen)
    assert len(hilos_de(destino)) == 3


def test_respuesta_antes_que_su_comentario(tmp_path: Path) -> None:
    """Excel escribe el comentario antes que sus respuestas, pero el orden del
    XML no es una garantía: la respuesta no se pierde."""
    origen = libro_con_hilos(tmp_path / "origen.xlsx", hilos=[HILOS[2], *HILOS[:2], HILOS[3]])
    destino = _actualizar(origen, tmp_path / "actualizado.xlsx")
    assert {celda: sorted(lista) for celda, lista in hilos_de(destino).items()} == {
        celda: sorted(lista) for celda, lista in hilos_de(origen).items()
    }
    assert len(hilos_de(destino)["B3"]) == 2


def test_un_fallo_al_restaurar_no_tumba_la_operacion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si poner los comentarios con hilo falla, el archivo sale como si no los
    tuviera (con las notas) en vez de perder la operación entera."""
    import servicios.comentarios_hilo as modulo

    def fallar(*_: object) -> dict[str, str]:
        raise OSError("disco lleno")

    monkeypatch.setattr(modulo, "_autores_de_las_notas", fallar)
    origen = libro_con_hilos(tmp_path / "origen.xlsx")
    destino = _actualizar(origen, tmp_path / "actualizado.xlsx")
    assert hilos_de(destino) == {}
    assert load_workbook(destino)["Datos"]["B3"].comment is not None
    assert not destino.with_name(destino.name + ".hilos").exists()


def test_limpiar_conserva_los_hilos(tmp_path: Path) -> None:
    origen = libro_con_hilos(tmp_path / "origen.xlsx")
    destino = tmp_path / "limpio.xlsx"
    escribir_limpieza(
        origen,
        "Datos",
        COLUMNAS_DATOS,
        _cambios_limpieza((0, "ESTATUS", "En trámite", "EN TRÁMITE")),
        destino,
    )
    assert hilos_de(destino) == hilos_de(origen)


def test_unir_con_formato_conserva_los_hilos_del_primero(tmp_path: Path) -> None:
    origen = libro_con_hilos(tmp_path / "primero.xlsx")
    resultado = _union(PRIMERO, pl.DataFrame({"AREA": ["OESTE"], "ESTATUS": ["Listo"]}))
    destino = escribir_union_con_formato(
        origen, "Datos", COLUMNAS_DATOS, 3, resultado, tmp_path / "unido.xlsx"
    )
    assert hilos_de(destino) == hilos_de(origen)


def test_copia_marcada_no_pone_un_hilo_sobre_su_propia_nota(tmp_path: Path) -> None:
    """La copia marcada pone en cada celda cambiada una nota con el valor
    anterior. Donde lo hace, el hilo del original ya no corresponde a la nota de
    la celda y no se pone; en las demás celdas, sí."""
    origen = libro_con_hilos(tmp_path / "nueva.xlsx")
    destino = escribir_version_marcada(
        origen,
        "Datos",
        COLUMNAS_DATOS,
        _cambios((1, "ESTATUS", "modificado", "Pendiente", "En trámite")),
        [],
        0,
        tmp_path / "marcada.xlsx",
        100,
    )
    esperado = hilos_de(origen)
    del esperado["B3"]
    assert hilos_de(destino) == esperado
    assert "Pendiente" in (load_workbook(destino)["Datos"]["B3"].comment.text or "")


def test_sin_hilos_no_se_anade_nada(tmp_path: Path) -> None:
    origen = libro_con_estilo(tmp_path / "origen.xlsx")
    directorio = tmp_path / "salida"
    directorio.mkdir()
    (resultado,) = separar_por_columna(
        origen, "Datos", COLUMNAS_DATOS, 3, [GrupoSeparado(("TODO",), (0, 1, 2))], directorio
    )
    with zipfile.ZipFile(resultado.archivo_temporal) as paquete:
        assert not any("threadedComment" in n or "persons/" in n for n in paquete.namelist())


# --- El recorrido de los elementos: lineal y con tope --------------------------------

# La expresión que se usaba antes, para comprobar que el recorrido da lo mismo.
_ELEMENTO_ANTES = re.compile(r"<threadedComment\b[^>]*?(?:/>|>.*?</threadedComment>)", re.DOTALL)


def _como_antes(xml: str) -> list[tuple[int, int]]:
    return [(elemento.start(), elemento.end()) for elemento in _ELEMENTO_ANTES.finditer(xml)]


@pytest.mark.parametrize(
    "xml",
    [
        "",
        "<ThreadedComments></ThreadedComments>",
        '<a><threadedComment ref="A1" id="{1}"><text>uno</text></threadedComment></a>',
        "<threadedComment ref='A1' id='{1}'/><threadedComment ref='B2' id='{2}'/>",
        '<threadedComment ref="A1" id="{1}"/><threadedComment ref="B2" id="{2}">'
        "<text>a</text></threadedComment>",
        # Una apertura sin cierre seguida de una con «/>»: la segunda sí vale.
        '<threadedComment ref="A1"><text>sin cierre</text><threadedComment ref="B2"/>',
        # Otro elemento que empieza igual («s» detrás) no cuenta.
        "<threadedComments><threadedComment ref='A1'/></threadedComments>",
        "<threadedComment_x/><threadedCommentá/><threadedComment/>",
        # Un «/» que no va justo antes del «>», y uno justo después del nombre.
        '<threadedComment a="/" ref="A1">x</threadedComment><threadedComment/>',
        "<threadedComment",
        "<threadedComment ref='A1'",
        "<threadedComment ref='A1'>sin cierre",
        "<threadedComment>a<threadedComment>b</threadedComment>c</threadedComment>",
        "<threadedComment<threadedComment/>>",
        "</threadedComment><threadedComment>x</threadedComment>",
    ],
)
def test_el_recorrido_da_lo_mismo_que_la_expresion(xml: str) -> None:
    from servicios.comentarios_hilo import _elementos

    assert _elementos(xml) == _como_antes(xml)


def test_el_recorrido_da_lo_mismo_con_textos_al_azar() -> None:
    from servicios.comentarios_hilo import _elementos

    azar = random.Random(11)
    trozos = ["<threadedComment", " ref='A1'", ">", "/>", "</threadedComment>", "x", "s", "/"]
    for _ in range(3_000):
        xml = "".join(azar.choice(trozos) for _ in range(azar.randint(0, 25)))
        assert _elementos(xml) == _como_antes(xml), xml


def test_miles_de_aperturas_sin_cierre_no_tardan(tmp_path: Path) -> None:
    """Con la expresión de antes, cada apertura sin cierre recorría el resto del
    texto: 20 000 tardaban minutos en el hilo de la copia. Ahora, lineal."""
    from servicios.comentarios_hilo import _elementos, leer_hilos

    abiertos = '<threadedComment ref="A1" id="{1}"><text>x</text>' * 20_000
    inicio = time.perf_counter()
    assert _elementos(abiertos) == []
    assert time.perf_counter() - inicio < 1

    # Lo mismo leyendo el libro entero: sin ningún comentario que poner.
    origen = libro_con_hilos(tmp_path / "origen.xlsx")
    with zipfile.ZipFile(origen) as paquete:
        partes = {nombre: paquete.read(nombre) for nombre in paquete.namelist()}
    parte = "xl/threadedComments/threadedComment1.xml"
    partes[parte] = partes[parte].replace(b"</ThreadedComments>", abiertos.encode())
    with zipfile.ZipFile(origen, "w", zipfile.ZIP_DEFLATED) as paquete:
        for nombre, contenido in partes.items():
            paquete.writestr(nombre, contenido)
    inicio = time.perf_counter()
    hilos = leer_hilos(origen)
    assert time.perf_counter() - inicio < 1
    # Los válidos de delante siguen ahí; las aperturas sin cierre no son comentarios.
    assert hilos is not None
    assert {c.ref for c in hilos.hojas["Datos"].comentarios} == {c for c, *_ in HILOS}


def test_una_parte_de_hilos_demasiado_grande_se_ignora(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Por encima del tope, el libro se trata como si no tuviera comentarios con hilo:
    sale con las notas, y el aviso no lleva datos (ni el nombre del libro)."""
    import servicios.comentarios_hilo as modulo

    origen = libro_con_hilos(tmp_path / "padron_secreto.xlsx")
    assert modulo.leer_hilos(origen) is not None
    monkeypatch.setattr(modulo, "MAX_BYTES_PARTE_HILOS", 100)
    with caplog.at_level("WARNING", logger="cruce_fuzzy.comentarios_hilo"):
        assert modulo.leer_hilos(origen) is None
        destino = _actualizar(origen, tmp_path / "actualizado.xlsx")
    assert hilos_de(destino) == {}
    assert load_workbook(destino)["Datos"]["B3"].comment is not None
    assert "con las notas" in caplog.text
    assert "padron_secreto" not in caplog.text
    assert "threadedComment" not in caplog.text


def test_una_lista_de_personas_demasiado_grande_se_ignora(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import servicios.comentarios_hilo as modulo

    origen = libro_con_hilos(tmp_path / "origen.xlsx")
    with zipfile.ZipFile(origen) as paquete:
        partes = {nombre: paquete.read(nombre) for nombre in paquete.namelist()}
    # Muchas personas: la lista pasa a ser la parte grande.
    otras = "".join(
        f'<person displayName="Persona {numero}" id="{{{numero:08d}-0000-0000-0000-'
        f'000000000000}}" userId="p{numero}" providerId="None"/>'
        for numero in range(200)
    )
    partes["xl/persons/person.xml"] = partes["xl/persons/person.xml"].replace(
        b"</personList>", otras.encode() + b"</personList>"
    )
    with zipfile.ZipFile(origen, "w", zipfile.ZIP_DEFLATED) as paquete:
        for nombre, contenido in partes.items():
            paquete.writestr(nombre, contenido)
    tamano_hilos = len(partes["xl/threadedComments/threadedComment1.xml"])
    assert len(partes["xl/persons/person.xml"]) > tamano_hilos
    assert modulo.leer_hilos(origen) is not None
    monkeypatch.setattr(modulo, "MAX_BYTES_PARTE_HILOS", tamano_hilos)
    assert modulo.leer_hilos(origen) is None

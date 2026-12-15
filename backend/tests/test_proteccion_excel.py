"""Pruebas del hash de contraseña de Excel y de la protección de hojas y libros."""

import base64
import io
import zipfile

from openpyxl import Workbook

from servicios.proteccion_excel import hash_excel, proteger_hoja, proteger_libro

# Vectores medidos con Excel real.
SAL_PRUEBA = base64.b64decode("v7c93h6FcnfCUGKTsTXFXA==")
HASH_PRUEBA = (
    "sE1jIGR/pjlhGEe8pPRVQWE0SK5L8I6iKAAQmAMPWhtxz6yDSwgtvgexB2r60LtLMtxapHD/gDPnXCWKsuo0bw=="
)
SAL_NO_ASCII = base64.b64decode("kc9pRTKmYO5vz9WqwLvCEw==")
HASH_NO_ASCII = (
    "nWBuH5+mm/c5eUF9de3wN+FCjp7avlAiB0CydHXgjfC0xOkt46aJuigxqPLAAFiqsuTBpxWQdFJXWrdWl3sGxg=="
)


def _xml_guardado(libro: Workbook, parte: str) -> str:
    destino = io.BytesIO()
    libro.save(destino)
    with zipfile.ZipFile(destino) as zip_:
        return zip_.read(parte).decode("utf-8")


def test_hash_coincide_con_excel() -> None:
    assert hash_excel("prueba", SAL_PRUEBA) == HASH_PRUEBA


def test_hash_con_caracteres_no_ascii() -> None:
    assert hash_excel("Peña✓2026", SAL_NO_ASCII) == HASH_NO_ASCII


def test_sal_distinta_cada_vez() -> None:
    def sal_de(libro: Workbook) -> str:
        proteger_hoja(libro.active, "prueba")
        return str(libro.active.protection.saltValue)

    assert sal_de(Workbook()) != sal_de(Workbook())


def test_proteger_hoja_escribe_sha512() -> None:
    libro = Workbook()
    proteger_hoja(libro.active, "prueba")
    xml = _xml_guardado(libro, "xl/worksheets/sheet1.xml")
    assert 'algorithmName="SHA-512"' in xml
    assert 'spinCount="100000"' in xml
    assert "hashValue=" in xml and "saltValue=" in xml
    assert "password=" not in xml
    proteccion = libro.active.protection
    assert proteccion.sheet is True
    assert proteccion.selectLockedCells is True
    assert proteccion.selectUnlockedCells is False
    assert proteccion.autoFilter is False


def test_proteger_libro_escribe_sha512() -> None:
    libro = Workbook()
    proteger_libro(libro, "prueba")
    xml = _xml_guardado(libro, "xl/workbook.xml")
    assert 'workbookAlgorithmName="SHA-512"' in xml
    assert 'lockStructure="1"' in xml
    assert 'workbookSpinCount="100000"' in xml
    assert "workbookPassword=" not in xml


def test_original_ya_protegido_pierde_el_hash_antiguo() -> None:
    # Un libro que ya venía protegido trae el hash de 16 bits («password=»), que se
    # rompe en segundos: no puede quedarse junto al SHA-512 nuevo.
    from openpyxl import load_workbook
    from openpyxl.workbook.protection import WorkbookProtection

    original = Workbook()
    original.active.protection.sheet = True
    original.active.protection.password = "vieja"
    original.security = WorkbookProtection(
        workbookPassword="vieja", revisionsPassword="vieja", lockStructure=True
    )
    copia = io.BytesIO()
    original.save(copia)
    libro = load_workbook(copia)
    assert 'password="' in _xml_guardado(libro, "xl/worksheets/sheet1.xml")
    proteger_hoja(libro.active, "nueva")
    proteger_libro(libro, "nueva")
    hoja = _xml_guardado(libro, "xl/worksheets/sheet1.xml")
    assert 'algorithmName="SHA-512"' in hoja
    assert " password=" not in hoja
    xml_libro = _xml_guardado(libro, "xl/workbook.xml")
    assert 'workbookAlgorithmName="SHA-512"' in xml_libro
    assert "workbookPassword=" not in xml_libro
    assert "revisionsPassword=" not in xml_libro

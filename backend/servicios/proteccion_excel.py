"""Contraseña de Excel (SHA-512) y protección de hojas y libros con openpyxl.

Nunca se usa el atributo `password` de openpyxl: escribe el hash antiguo de 16 bits,
que se rompe en segundos. Aquí se escribe el algoritmo moderno que usa Excel, y se
quita el antiguo si el original ya lo traía.
"""

import base64
import hashlib
import secrets
from typing import Any

VUELTAS_POR_DEFECTO = 100_000
ALGORITMO = "SHA-512"


def hash_excel(contrasena: str, sal: bytes, vueltas: int = VUELTAS_POR_DEFECTO) -> str:
    """Hash de la contraseña tal como lo calcula Excel, en base64."""
    resumen = hashlib.sha512(sal + contrasena.encode("utf-16-le")).digest()
    for i in range(vueltas):
        resumen = hashlib.sha512(resumen + i.to_bytes(4, "little")).digest()
    return base64.b64encode(resumen).decode("ascii")


def _sal_y_hash(contrasena: str) -> tuple[str, str]:
    sal = secrets.token_bytes(16)
    return base64.b64encode(sal).decode("ascii"), hash_excel(contrasena, sal)


def proteger_hoja(hoja: Any, contrasena: str) -> None:
    """Protege la hoja: sin seleccionar celdas bloqueadas, pero con filtros permitidos."""
    sal, resumen = _sal_y_hash(contrasena)
    proteccion = hoja.protection
    proteccion.sheet = True
    # En openpyxl, True significa que la acción está PROHIBIDA.
    proteccion.selectLockedCells = True
    proteccion.selectUnlockedCells = False
    proteccion.autoFilter = False
    proteccion.algorithmName = ALGORITMO
    proteccion.saltValue = sal
    proteccion.hashValue = resumen
    proteccion.spinCount = VUELTAS_POR_DEFECTO
    # Si el original ya venía protegido, trae el hash de 16 bits en «password».
    # Su «setter» volvería a calcularlo: se vacía el campo de debajo.
    proteccion._password = None


def proteger_libro(libro: Any, contrasena: str) -> None:
    """Protege la estructura del libro (no se pueden añadir, mover ni borrar hojas)."""
    from openpyxl.workbook.protection import WorkbookProtection

    sal, resumen = _sal_y_hash(contrasena)
    if libro.security is None:
        libro.security = WorkbookProtection()
    seguridad = libro.security
    seguridad.lockStructure = True
    seguridad.workbookAlgorithmName = ALGORITMO
    seguridad.workbookSaltValue = sal
    seguridad.workbookHashValue = resumen
    seguridad.workbookSpinCount = VUELTAS_POR_DEFECTO
    # Igual que en la hoja: fuera el hash de 16 bits que trajera el original.
    seguridad._workbook_password = None
    # Y el de revisiones (seguimiento de cambios), que también es de 16 bits.
    seguridad._revisions_password = None

"""Tipos compartidos por varios módulos de esquemas (evita importaciones circulares)."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

# Nombre de una columna tal como viene en el archivo del usuario.
NombreColumna = Annotated[str, Field(min_length=1, max_length=300)]

# Una fila o el principio de una página. El tope sobra para cualquier archivo; sin él, un
# número que no cabe en el entero de la tabla acababa en un error interno.
Posicion = Annotated[int, Field(ge=0, le=1_000_000_000)]

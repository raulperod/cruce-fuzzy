"""Tipos compartidos por varios módulos de esquemas (evita importaciones circulares)."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

# Nombre de una columna tal como viene en el archivo del usuario.
NombreColumna = Annotated[str, Field(min_length=1, max_length=300)]

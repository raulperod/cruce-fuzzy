"""Esquemas de entrada y salida relacionados con los archivos cargados."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from config import ajustes

Ranura = Literal["a", "b"]

# El trabajo de la pestaña que sube el archivo, para el registro de actividad. Las
# ranuras A y B las comparten cuatro trabajos y la del base, dos: sólo la interfaz
# sabe cuál es. Opcional (un cliente antiguo no lo envía) y cerrado: cualquier otro
# valor da 422 y nunca llega al apunte.
TrabajoRanuras = Literal["cruzar", "duplicados", "comparar", "limpiar", "reglas", "revisar"]
TrabajoBase = Literal["consolidar", "separar"]


class InfoColumna(BaseModel):
    """Metadatos de una columna, para los listados."""

    nombre: str
    tipo: str
    no_nulos: int
    # Valores distintos: sirve para proponer la columna clave y para avisar si
    # la elegida no identifica cada fila.
    unicos: int = 0
    unicos_exactos: bool = True
    ejemplos: list[str] = Field(default_factory=list)


class VistaPrevia(BaseModel):
    """Primeras filas de un archivo, ya convertidas a texto."""

    columnas: list[str]
    filas: list[list[str | None]]


class InfoArchivo(BaseModel):
    """Todo lo que la interfaz necesita saber de un archivo cargado."""

    # Texto libre y no Literal["a","b"]: la consolidación usa otras ranuras
    # ("base", "ap_..."). Lo que hay que validar es el parámetro de la ruta,
    # y eso sigue haciéndose con el tipo Ranura.
    ranura: str
    nombre_mostrado: str
    formato: str
    tamano_bytes: int
    filas: int
    columnas: list[InfoColumna]
    vista_previa: VistaPrevia
    hojas: list[str] = Field(default_factory=list)
    hoja_activa: str | None = None
    codificacion: str | None = None
    delimitador: str | None = None
    fila_cabecera: int = 1
    avisos: list[str] = Field(default_factory=list)


class PerfilColumna(BaseModel):
    """Perfil de la columna que el usuario está a punto de comparar."""

    nombre: str
    tipo: str
    total: int
    no_nulos: int
    vacios: int
    unicos: int
    longitud_media: float
    ejemplos: list[str] = Field(default_factory=list)


class SolicitudHoja(BaseModel):
    """Cambio de hoja, o de la fila de los nombres de las columnas, de un archivo ya
    cargado. Sin ``hoja`` se queda la de ahora; sin ``fila_cabecera`` se propone otra vez."""

    hoja: str | None = Field(default=None, min_length=1, max_length=200)
    fila_cabecera: int | None = Field(default=None, ge=1, le=ajustes.max_filas_cabecera)

    @model_validator(mode="after")
    def _algo_que_cambiar(self) -> SolicitudHoja:
        if self.hoja is None and self.fila_cabecera is None:
            raise ValueError("Indique la hoja o la fila de los nombres de las columnas.")
        return self


class RespuestaPrimerasFilas(BaseModel):
    """Las primeras filas tal como están en el archivo, para elegir la de los nombres."""

    filas: list[list[str | None]]
    # Cuántas columnas más hay a la derecha de las que se enseñan.
    columnas_fuera: int
    fila_cabecera: int


class RespuestaSesion(BaseModel):
    identificador: str
    expira_en_minutos: int


class Salud(BaseModel):
    estado: str
    version: str
    # Sólo con el control de acceso apagado: la salud se ve sin entrar, y con
    # el control activo no se dice cuánta gente está trabajando.
    sesiones_activas: int | None = None
    # Sólo con el control activo: apuntes del registro de actividad que no se
    # pudieron escribir ni reintentándolo desde que arrancó el servidor.
    apuntes_perdidos: int | None = None

"""Rutas generales: estado del servicio, sesiones y catálogo de algoritmos.

``router_salud`` va aparte porque queda fuera del control de acceso: es lo que
consulta quien vigila que el servicio está en pie.
"""

from __future__ import annotations

from fastapi import APIRouter, status

from config import ajustes
from errores import SesionNoEncontrada
from modelos.archivos import RespuestaSesion, Salud
from modelos.cruce import ClaseDeAbreviaturas, InfoAlgoritmo, PalabraConAbreviaturas
from rutas.dependencias import ApuntadorActual, UsuarioActual
from servicios.abreviaturas import CLASES
from servicios.actividad import apuntes_perdidos
from servicios.cruce_fuzzy import DESCRIPCION_ALGORITMOS
from servicios.sesiones import gestor

router = APIRouter(tags=["general"])
router_salud = APIRouter(tags=["general"])


@router_salud.get("/salud", response_model=Salud, response_model_exclude_none=True)
def salud() -> Salud:
    """Estado del servicio.

    Con el control activo, sin contar las sesiones abiertas y con cuántos apuntes del
    registro de actividad se perdieron (para quien vigila el servicio).
    """
    activado = ajustes.autenticacion_activada
    return Salud(
        estado="correcto",
        version=ajustes.version,
        sesiones_activas=None if activado else gestor.activas,
        apuntes_perdidos=apuntes_perdidos() if activado else None,
    )


@router.get("/algoritmos", response_model=list[InfoAlgoritmo])
def algoritmos() -> list[InfoAlgoritmo]:
    """Catálogo de algoritmos con su explicación, para mostrarla en el paso 3."""
    return [
        InfoAlgoritmo(nombre=nombre, descripcion=descripcion)
        for nombre, descripcion in DESCRIPCION_ALGORITMOS.items()
    ]


@router.get("/abreviaturas", response_model=list[ClaseDeAbreviaturas])
def abreviaturas() -> list[ClaseDeAbreviaturas]:
    """La lista incluida, para enseñarla junto a la limpieza."""
    return [
        ClaseDeAbreviaturas(
            nombre=nombre,
            palabras=[
                PalabraConAbreviaturas(significado=significado, abreviaturas=list(formas))
                for significado, formas in pares
            ],
        )
        for nombre, pares in CLASES
    ]


@router.post("/sesion", response_model=RespuestaSesion, status_code=status.HTTP_201_CREATED)
def crear_sesion(usuario: UsuarioActual) -> RespuestaSesion:
    """Crea una sesión con su directorio temporal aislado, a nombre de quien la pide."""
    sesion = gestor.crear(None if usuario is None else usuario.usuario)
    return RespuestaSesion(
        identificador=sesion.identificador,
        expira_en_minutos=ajustes.minutos_expiracion_sesion,
    )


@router.delete("/sesion/{id_sesion}", status_code=status.HTTP_204_NO_CONTENT)
def eliminar_sesion(id_sesion: str, usuario: UsuarioActual, apuntador: ApuntadorActual) -> None:
    """Borra la sesión y todo su contenido del disco, si es de quien lo pide.

    La de otra persona responde igual que una que ya no existe (204) y no se toca.
    Antes de borrar la propia se apunta ``SESION_BORRADA``: sin apunte, 503 y la
    sesión sigue ahí. Una que no existe o es de otra persona no se apunta.
    """
    propietario = None if usuario is None else usuario.usuario
    try:
        gestor.obtener_de(id_sesion, propietario)
    except SesionNoEncontrada:
        pass
    else:
        apuntador.apuntar(
            "SESION_BORRADA",
            sesion=id_sesion,
            detalle={"dueno": propietario or "", "motivo": "TERMINAR"},
        )
    gestor.eliminar(id_sesion, propietario)

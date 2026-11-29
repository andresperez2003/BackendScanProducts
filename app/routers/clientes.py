"""Clientes de la empresa (f013).

Administradores y cajeros los crean, editan y buscan. Activar, desactivar y
eliminar es solo de administradores. "Consumidor final" no se edita ni se elimina.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.crud import cliente as crud_cliente
from app.dependency import get_db, get_usuario_actual, get_usuario_admin
from app.exceptions import SoloAdministradores
from app.models.usuario import Usuario
from app.schemas.cliente import ClienteCreate, ClientePatch, ClienteRead, ClienteUpdate
from app.schemas.comun import IdPath

router = APIRouter(prefix="/clientes", tags=["clientes"])


@router.get("/", response_model=list[ClienteRead])
def listar_clientes(
    q: Annotated[str | None, Query(max_length=100)] = None,
    activo: bool | None = None,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
):
    """Clientes de la empresa: "Consumidor final" primero y después por nombre.

    - `?q=`: texto en el nombre, el documento (puntos y espacios no importan) o el teléfono.
    - `?activo=true|false`.
    """
    return crud_cliente.listar(db, usuario.empresa_id, q, activo)


@router.post("/", response_model=ClienteRead, status_code=201)
def crear_cliente(
    datos: ClienteCreate,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
):
    """409 si el documento ya lo tiene otro cliente de la empresa."""
    return crud_cliente.crear(db, usuario.empresa_id, datos)


@router.get("/{cliente_id}", response_model=ClienteRead)
def obtener_cliente(
    cliente_id: IdPath,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
):
    return crud_cliente.obtener(db, usuario.empresa_id, cliente_id)


@router.put("/{cliente_id}", response_model=ClienteRead)
def actualizar_cliente(
    cliente_id: IdPath,
    datos: ClienteUpdate,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
):
    """Reemplaza los datos (no cambia `activo`). 409 documento repetido o "Consumidor final"."""
    return crud_cliente.actualizar(db, usuario.empresa_id, cliente_id, datos)


@router.patch("/{cliente_id}", response_model=ClienteRead)
def actualizar_cliente_parcial(
    cliente_id: IdPath,
    datos: ClientePatch,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
):
    """Cambia lo enviado. `activo` (desactivar o activar) solo lo cambia un administrador."""
    if "activo" in datos.model_fields_set and not usuario.es_admin:
        raise SoloAdministradores()
    return crud_cliente.actualizar_parcial(db, usuario.empresa_id, cliente_id, datos)


@router.delete("/{cliente_id}", status_code=204)
def eliminar_cliente(
    cliente_id: IdPath,
    db: Session = Depends(get_db),
    admin: Usuario = Depends(get_usuario_admin),
):
    """Solo administradores. 409 si es "Consumidor final" (y, desde f016, si tiene facturas)."""
    crud_cliente.eliminar(db, admin.empresa_id, cliente_id)

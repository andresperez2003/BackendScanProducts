"""Pedidos de mostrador y a domicilio (f014). Administradores y cajeros pueden todo esto,
salvo cancelar: el cajero solo cancela los borradores que él creó (f015).

Facturar (y con eso confirmar un domicilio) crea su comprobante de venta (f016).
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.crud import factura as crud_factura
from app.crud import pedido as crud_pedido
from app.dependency import get_db, get_usuario_actual
from app.models.usuario import Usuario
from app.schemas.comun import IdPath, IdQuery
from app.schemas.factura import FacturaDetalle, Facturar
from app.schemas.pedido import (
    CambioEstado,
    Cancelacion,
    EstadoPedido,
    PedidoCreate,
    PedidoDetalle,
    PedidoRead,
    PedidoUpdate,
    TipoPedido,
)

router = APIRouter(prefix="/pedidos", tags=["pedidos"])


@router.get("/", response_model=list[PedidoRead])
def listar_pedidos(
    tipo: TipoPedido | None = None,
    estado: EstadoPedido | None = None,
    cliente_id: IdQuery = None,
    desde: datetime | None = None,
    hasta: datetime | None = None,
    limite: Annotated[int, Query(ge=1, le=1000)] = 200,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
):
    """Pedidos de la empresa, del más reciente al más viejo (por número)."""
    return crud_pedido.listar(db, usuario.empresa_id, tipo, estado, cliente_id, desde, hasta, limite)


@router.post("/", response_model=PedidoDetalle, status_code=201)
def crear_pedido(
    datos: PedidoCreate,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
):
    """Crea el pedido en borrador. Sin `cliente_id` va a "Consumidor final".

    409 si un producto está inactivo, no tiene precio o no hay stock suficiente,
    o si el cliente está desactivado. 404 si el producto o el cliente es de otra empresa.
    """
    return crud_pedido.crear(db, usuario.empresa_id, usuario.id, datos)


@router.get("/{pedido_id}", response_model=PedidoDetalle)
def obtener_pedido(
    pedido_id: IdPath,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
):
    return crud_pedido.obtener(db, usuario.empresa_id, pedido_id)


@router.put("/{pedido_id}", response_model=PedidoDetalle)
def actualizar_pedido(
    pedido_id: IdPath,
    datos: PedidoUpdate,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
):
    """Reemplaza el pedido. Solo en borrador (409 si no)."""
    return crud_pedido.actualizar(db, usuario.empresa_id, pedido_id, datos)


@router.post("/{pedido_id}/estado", response_model=PedidoDetalle)
def cambiar_estado_pedido(
    pedido_id: IdPath,
    datos: CambioEstado,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
):
    """Avanza un domicilio: confirmado → en_camino → entregado. 409 si se salta un estado."""
    return crud_pedido.cambiar_estado(db, usuario.empresa_id, pedido_id, usuario.id, datos.estado)


@router.post("/{pedido_id}/cancelar", response_model=PedidoDetalle)
def cancelar_pedido(
    pedido_id: IdPath,
    datos: Cancelacion,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
):
    """Cancela un pedido en borrador con su motivo (f015); no se borra.

    409 si no está en borrador (lo facturado se anula con su factura, f021) o ya
    está cancelado. 403 si un cajero intenta cancelar un pedido que no creó él.
    """
    return crud_pedido.cancelar(db, usuario.empresa_id, pedido_id, usuario, datos.motivo)


@router.post("/{pedido_id}/facturar", response_model=FacturaDetalle, status_code=201)
def facturar_pedido(
    pedido_id: IdPath,
    datos: Facturar,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
):
    """Crea el comprobante de venta del pedido en borrador (f016), con sus pagos (f017),
    y descuenta el stock (f018). El mostrador queda facturado; el domicilio, confirmado.

    Todo o nada: si algo falla no se guarda nada ni se gasta el número.
    409: el pedido no está en borrador · faltan el NIT o la dirección de la empresa ·
    un producto está inactivo o sin stock (`productos` con el detalle de todos).
    422: los pagos superan el total, o "Consumidor final" no paga el total.
    """
    return crud_factura.facturar(db, usuario.empresa_id, pedido_id, usuario.id, datos)

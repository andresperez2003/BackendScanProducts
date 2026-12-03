"""Comprobantes de venta (f016) y sus pagos (f017). Administradores y cajeros.

Un comprobante se crea facturando un pedido (POST /pedidos/{id}/facturar) y
nunca se edita ni se borra: solo se anula (f021).
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.crud import factura as crud_factura
from app.dependency import get_db, get_usuario_actual
from app.models.usuario import Usuario
from app.schemas.comun import IdPath, IdQuery
from app.schemas.factura import EstadoFactura, EstadoPago, FacturaDetalle, FacturaRead, PagosCreate

router = APIRouter(prefix="/facturas", tags=["facturas"])


@router.get("/", response_model=list[FacturaRead])
def listar_facturas(
    desde: datetime | None = None,
    hasta: datetime | None = None,
    cliente_id: IdQuery = None,
    usuario_id: IdQuery = None,
    estado: EstadoFactura | None = None,
    estado_pago: EstadoPago | None = None,
    con_saldo: bool | None = None,
    limite: Annotated[int, Query(ge=1, le=1000)] = 200,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
):
    """Del más reciente al más viejo. `con_saldo=true`: lo que los clientes todavía deben."""
    return crud_factura.listar(
        db, usuario.empresa_id, desde, hasta, cliente_id, usuario_id, estado, estado_pago, con_saldo, limite
    )


@router.get("/{factura_id}", response_model=FacturaDetalle)
def obtener_factura(
    factura_id: IdPath,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
):
    return crud_factura.obtener(db, usuario.empresa_id, factura_id)


@router.post("/{factura_id}/pagos", response_model=FacturaDetalle, status_code=201)
def registrar_pagos(
    factura_id: IdPath,
    datos: PagosCreate,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
):
    """Pagos después de facturar (contraentrega o abono). 409 si ya está pagado;
    422 si los pagos superan el saldo."""
    return crud_factura.registrar_pagos(db, usuario.empresa_id, factura_id, usuario.id, datos.pagos)

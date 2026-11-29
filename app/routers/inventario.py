from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.crud import inventario as crud_inventario
from app.dependency import get_db, get_empresa_actual
from app.models.empresa import Empresa
from app.schemas.comun import IdQuery
from app.schemas.inventario import MovimientoRead

router = APIRouter(prefix="/inventario", tags=["inventario"])


@router.get("/movimientos", response_model=list[MovimientoRead])
def listar_movimientos(
    product_id: IdQuery = None,
    tracking_id: IdQuery = None,
    desde: datetime | None = None,
    hasta: datetime | None = None,
    limite: Annotated[int, Query(ge=1, le=1000)] = 200,
    db: Session = Depends(get_db),
    empresa: Empresa = Depends(get_empresa_actual),
):
    """Historial de entradas, ajustes y (desde f016) ventas, del más reciente al más viejo.

    Lo consultan el administrador y el cajero. `desde` incluido, `hasta` excluido
    (ISO 8601; sin zona horaria se toma en UTC).
    """
    return crud_inventario.listar(
        db, empresa.id, product_id, tracking_id, desde, hasta, limite
    )

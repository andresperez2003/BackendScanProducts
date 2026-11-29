"""Stock por lote y movimientos de inventario (f012).

La cantidad de un lote solo cambia aquí, y cada cambio deja un movimiento:
así la suma de los movimientos de un lote es siempre igual a su `quantity`.
"""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.exceptions import SeguimientoNoEncontrado, StockInsuficiente, StockMaximo
from app.models.movimiento import MovimientoInventario
from app.models.tracking import Tracking
from app.schemas.inventario import AjusteCreate

# La columna es INTEGER: por encima de esto PostgreSQL fallaría con un 500.
STOCK_MAX_LOTE = 2_000_000_000


def bloquear_lote(db: Session, empresa_id: int, tracking_id: int) -> Tracking:
    """El lote con su fila bloqueada (SELECT ... FOR UPDATE) hasta el commit o rollback.

    Dos peticiones que mueven el mismo lote esperan su turno, así ninguna lo
    deja en negativo (igual que la reserva de lecturas del plan).
    """
    tracking = db.scalar(
        select(Tracking)
        .where(Tracking.id == tracking_id, Tracking.empresa_id == empresa_id)
        # Solo la fila del lote, no la del producto ni la del proveedor.
        .with_for_update(of=Tracking)
        .execution_options(populate_existing=True)
    )
    if tracking is None:
        # No existe o es de otra empresa (no se revela cuál de los dos).
        raise SeguimientoNoEncontrado()
    return tracking


def registrar(
    db: Session,
    tracking: Tracking,
    tipo: str,
    cantidad: int,
    usuario_id: int,
    nota: str | None = None,
) -> MovimientoInventario:
    """Suma `cantidad` (con signo) al lote y deja el movimiento. No hace commit.

    El lote ya debe estar bloqueado con `bloquear_lote` (o ser nuevo).
    409 si quedaría negativo o por encima del máximo.
    """
    nueva = tracking.quantity + cantidad
    if nueva < 0:
        disponible = tracking.quantity
        db.rollback()  # suelta el bloqueo
        raise StockInsuficiente(disponible)
    if nueva > STOCK_MAX_LOTE:
        db.rollback()
        raise StockMaximo()
    tracking.quantity = nueva
    movimiento = MovimientoInventario(
        empresa_id=tracking.empresa_id,
        tracking=tracking,
        tipo=tipo,
        cantidad=cantidad,
        saldo=nueva,
        usuario_id=usuario_id,
        nota=nota,
    )
    db.add(movimiento)
    return movimiento


def ajustar(
    db: Session, empresa_id: int, tracking_id: int, usuario_id: int, datos: AjusteCreate
) -> MovimientoInventario:
    tracking = bloquear_lote(db, empresa_id, tracking_id)
    movimiento = registrar(db, tracking, "ajuste", datos.cantidad, usuario_id, datos.motivo)
    db.commit()
    db.refresh(movimiento)
    return movimiento


def listar(
    db: Session,
    empresa_id: int,
    product_id: int | None = None,
    tracking_id: int | None = None,
    desde: datetime | None = None,
    hasta: datetime | None = None,
    limite: int = 200,
) -> list[MovimientoInventario]:
    """Movimientos de la empresa, del más reciente al más viejo.

    `desde` incluido y `hasta` excluido; una fecha sin zona horaria se toma en UTC.
    """
    consulta = select(MovimientoInventario).where(MovimientoInventario.empresa_id == empresa_id)
    if tracking_id is not None:
        consulta = consulta.where(MovimientoInventario.tracking_id == tracking_id)
    if product_id is not None:
        consulta = consulta.where(
            MovimientoInventario.tracking_id.in_(
                select(Tracking.id).where(Tracking.product_id == product_id)
            )
        )
    if desde is not None:
        consulta = consulta.where(MovimientoInventario.created_at >= _con_zona(desde))
    if hasta is not None:
        consulta = consulta.where(MovimientoInventario.created_at < _con_zona(hasta))
    consulta = consulta.order_by(
        MovimientoInventario.created_at.desc(), MovimientoInventario.id.desc()
    ).limit(limite)
    return list(db.scalars(consulta))


def _con_zona(momento: datetime) -> datetime:
    return momento if momento.tzinfo else momento.replace(tzinfo=UTC)

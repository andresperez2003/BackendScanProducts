"""Stock por producto y movimientos de inventario (f012; por producto desde f031).

El stock de un producto solo cambia aquí, y cada cambio deja un movimiento:
así la suma de los movimientos de un producto es siempre igual a su `stock`.
Los seguimientos (lotes y vencimientos) no pasan por aquí.
"""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.exceptions import ProductoNoEncontrado, StockInsuficiente, StockMaximo
from app.models.movimiento import MovimientoInventario
from app.models.product import Product
from app.schemas.inventario import AjusteCreate, EntradaCreate

# La columna es INTEGER: por encima de esto PostgreSQL fallaría con un 500.
STOCK_MAX_PRODUCTO = 2_000_000_000


def bloquear_producto(db: Session, empresa_id: int, product_id: int) -> Product:
    """El producto con su fila bloqueada (SELECT ... FOR UPDATE) hasta el commit o rollback.

    Dos peticiones que mueven el stock del mismo producto esperan su turno,
    así ninguna lo deja en negativo (igual que la reserva de lecturas del plan).
    """
    product = db.scalar(
        select(Product)
        .where(Product.id == product_id, Product.empresa_id == empresa_id)
        # Solo la fila del producto, no la del proveedor. NO KEY UPDATE (key_share):
        # dos movimientos del mismo producto se esperan, pero no frena las claves
        # foráneas que apuntan al producto (ítems de pedidos y comprobantes).
        .with_for_update(of=Product, key_share=True)
        .execution_options(populate_existing=True)
    )
    if product is None:
        # No existe o es de otra empresa (no se revela cuál de los dos).
        raise ProductoNoEncontrado()
    return product


def registrar(
    db: Session,
    product: Product,
    tipo: str,
    cantidad: int,
    usuario_id: int,
    nota: str | None = None,
    factura=None,
) -> MovimientoInventario:
    """Suma `cantidad` (con signo) al stock y deja el movimiento. No hace commit.

    `factura`: el comprobante de una venta (f018); entradas y ajustes no llevan.

    El producto ya debe estar bloqueado con `bloquear_producto` (o ser nuevo).
    409 si quedaría negativo o por encima del máximo.
    """
    nuevo = product.stock + cantidad
    if nuevo < 0:
        disponible, nombre = product.stock, product.name
        db.rollback()  # suelta el bloqueo
        raise StockInsuficiente(nombre, disponible)
    if nuevo > STOCK_MAX_PRODUCTO:
        db.rollback()
        raise StockMaximo()
    product.stock = nuevo
    movimiento = MovimientoInventario(
        empresa_id=product.empresa_id,
        product=product,
        tipo=tipo,
        cantidad=cantidad,
        saldo=nuevo,
        usuario_id=usuario_id,
        nota=nota,
        factura=factura,
    )
    db.add(movimiento)
    return movimiento


def entrada(
    db: Session, empresa_id: int, product_id: int, usuario_id: int, datos: EntradaCreate
) -> MovimientoInventario:
    product = bloquear_producto(db, empresa_id, product_id)
    return _guardar(db, registrar(db, product, "entrada", datos.cantidad, usuario_id, datos.nota))


def ajustar(
    db: Session, empresa_id: int, product_id: int, usuario_id: int, datos: AjusteCreate
) -> MovimientoInventario:
    product = bloquear_producto(db, empresa_id, product_id)
    return _guardar(db, registrar(db, product, "ajuste", datos.cantidad, usuario_id, datos.motivo))


def _guardar(db: Session, movimiento: MovimientoInventario) -> MovimientoInventario:
    db.commit()
    db.refresh(movimiento)
    return movimiento


def listar(
    db: Session,
    empresa_id: int,
    product_id: int | None = None,
    desde: datetime | None = None,
    hasta: datetime | None = None,
    limite: int = 200,
) -> list[MovimientoInventario]:
    """Movimientos de la empresa, del más reciente al más viejo.

    `desde` incluido y `hasta` excluido; una fecha sin zona horaria se toma en UTC.
    """
    consulta = select(MovimientoInventario).where(MovimientoInventario.empresa_id == empresa_id)
    if product_id is not None:
        consulta = consulta.where(MovimientoInventario.product_id == product_id)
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

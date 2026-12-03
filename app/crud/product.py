from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.crud import inventario as crud_inventario
from app.crud import supplier as crud_supplier
from app.crud.busqueda import patron_contiene
from app.exceptions import (
    CodigoBarrasDuplicado,
    ProductoConMovimientos,
    ProductoConPedidos,
    ProductoConSeguimientos,
    ProductoNoEncontrado,
    ProveedorNoEncontrado,
)
from app.models.movimiento import MovimientoInventario
from app.models.pedido import PedidoItem
from app.models.product import Product
from app.models.tracking import Tracking
from app.schemas.product import ProductCreate, ProductPatch, ProductUpdate


def crear(db: Session, empresa_id: int, usuario_id: int, datos: ProductCreate) -> Product:
    """El producto y, si trae stock inicial, su movimiento de entrada (f031), juntos."""
    # El proveedor tiene que ser de la misma empresa
    crud_supplier.obtener(db, empresa_id, datos.supplier_id)
    _verificar_codigo_libre(db, empresa_id, datos.barcode)
    product = Product(**datos.model_dump(exclude={"stock_inicial"}), empresa_id=empresa_id, stock=0)
    db.add(product)
    if datos.stock_inicial:
        crud_inventario.registrar(db, product, "entrada", datos.stock_inicial, usuario_id, "Stock inicial")
    _guardar(db, datos.barcode)
    db.refresh(product)
    return product


def listar(
    db: Session,
    empresa_id: int,
    supplier_id: int | None = None,
    barcode: str | None = None,
    q: str | None = None,
    active: bool | None = None,
) -> list[Product]:
    """Productos de la empresa. Los filtros se combinan (todos deben cumplirse).

    - barcode: exacto (lo que manda el lector); devuelve uno o ninguno.
    - q: texto en el nombre, el SKU o el código de barras, sin distinguir mayúsculas.
    """
    consulta = select(Product).where(Product.empresa_id == empresa_id)
    if supplier_id is not None:
        consulta = consulta.where(Product.supplier_id == supplier_id)
    if barcode is not None:
        consulta = consulta.where(Product.barcode == barcode.strip())
    if q is not None and q.strip():
        patron = patron_contiene(q)
        consulta = consulta.where(
            or_(
                Product.name.ilike(patron, escape="\\"),
                Product.sku.ilike(patron, escape="\\"),
                Product.barcode.ilike(patron, escape="\\"),
            )
        )
    if active is not None:
        consulta = consulta.where(Product.active == active)
    return list(db.scalars(consulta.order_by(Product.id)))


def obtener(db: Session, empresa_id: int, product_id: int) -> Product:
    """Devuelve el producto si es de la empresa; si no, ProductoNoEncontrado."""
    product = db.scalar(
        select(Product).where(Product.id == product_id, Product.empresa_id == empresa_id)
    )
    if product is None:
        raise ProductoNoEncontrado()
    return product


def actualizar(db: Session, empresa_id: int, product_id: int, datos: ProductUpdate) -> Product:
    return _aplicar_cambios(db, empresa_id, product_id, datos.model_dump())


def actualizar_parcial(
    db: Session, empresa_id: int, product_id: int, datos: ProductPatch
) -> Product:
    return _aplicar_cambios(db, empresa_id, product_id, datos.model_dump(exclude_unset=True))


def _aplicar_cambios(db: Session, empresa_id: int, product_id: int, cambios: dict) -> Product:
    product = obtener(db, empresa_id, product_id)
    if "supplier_id" in cambios:
        crud_supplier.obtener(db, empresa_id, cambios["supplier_id"])
    if "barcode" in cambios:
        _verificar_codigo_libre(db, empresa_id, cambios["barcode"], product.id)
    for campo, valor in cambios.items():
        setattr(product, campo, valor)
    _guardar(db, cambios.get("barcode"))
    db.refresh(product)
    return product


def _verificar_codigo_libre(
    db: Session, empresa_id: int, barcode: str | None, product_id: int | None = None
) -> None:
    """409 si otro producto de la empresa ya usa ese código de barras."""
    if barcode is None:
        return
    consulta = select(Product.id).where(
        Product.empresa_id == empresa_id, Product.barcode == barcode
    )
    if product_id is not None:
        consulta = consulta.where(Product.id != product_id)
    if db.scalar(consulta.limit(1)) is not None:
        raise CodigoBarrasDuplicado(barcode)


def _guardar(db: Session, barcode: str | None) -> None:
    """Commit que traduce los errores de integridad a 404 o 409.

    El proveedor y el código se validan antes, pero otra petición puede
    eliminar el proveedor o usar el código justo entre esa validación y el
    commit; sin esto la API respondería 500.
    """
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        restriccion = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
        if restriccion == "uq_products_empresa_barcode":
            raise CodigoBarrasDuplicado(barcode or "") from None
        raise ProveedorNoEncontrado() from None


def eliminar(db: Session, empresa_id: int, product_id: int) -> None:
    # Bloqueado: así no entra un ajuste entre la verificación y el borrado.
    product = crud_inventario.bloquear_producto(db, empresa_id, product_id)
    if _tiene_seguimientos(db, product.id):
        db.rollback()
        raise ProductoConSeguimientos()
    # f014: un producto que está en pedidos se desactiva en vez de eliminarse.
    if db.scalar(select(PedidoItem.id).where(PedidoItem.product_id == product.id).limit(1)) is not None:
        db.rollback()
        raise ProductoConPedidos()
    # f031: con ajustes o ventas también, para no perder su historial. Si solo
    # tiene entradas (ej. el stock inicial de uno creado por error), se van con él.
    otro = db.scalar(
        select(MovimientoInventario.id)
        .where(MovimientoInventario.product_id == product.id, MovimientoInventario.tipo != "entrada")
        .limit(1)
    )
    if otro is not None:
        db.rollback()
        raise ProductoConMovimientos()
    db.delete(product)
    try:
        db.commit()
    except IntegrityError:
        # Otra petición creó un seguimiento entre la verificación y el commit:
        # la clave foránea lo impide y se responde igual que arriba.
        db.rollback()
        raise ProductoConSeguimientos() from None


def _tiene_seguimientos(db: Session, product_id: int) -> bool:
    primero = db.scalar(select(Tracking.id).where(Tracking.product_id == product_id).limit(1))
    return primero is not None

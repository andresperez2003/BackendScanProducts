from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
    select,
)
from sqlalchemy.orm import Mapped, column_property, mapped_column, relationship

from app.database import Base
from app.models.product import Product
from app.models.supplier import Supplier


class Tracking(Base):
    """Seguimiento de un lote de un producto y su fecha de vencimiento.

    El proveedor no se guarda aquí: se obtiene a través del producto.
    """

    __tablename__ = "trackings"
    # Un mismo producto no puede repetir número de lote.
    __table_args__ = (
        UniqueConstraint("product_id", "batch", name="uq_trackings_product_batch"),
        CheckConstraint("quantity >= 0", name="ck_trackings_quantity"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    batch: Mapped[str] = mapped_column(String(50))
    due_date: Mapped[date | None]
    # Sin ondelete: la base impide borrar un producto que tenga seguimientos
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    # Unidades que quedan en el lote (f012). Solo cambia con un movimiento
    # de inventario (app/crud/inventario.py), nunca directamente.
    quantity: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    empresa_id: Mapped[int] = mapped_column(
        ForeignKey("empresas.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    product: Mapped[Product] = relationship(lazy="joined")

    @property
    def supplier(self) -> Supplier:
        return self.product.supplier


# Stock total del producto: la suma de sus lotes (f012). Se calcula en la misma
# consulta del producto; está aquí porque Tracking importa Product.
Product.stock = column_property(
    select(func.coalesce(func.sum(Tracking.quantity), 0))
    .where(Tracking.product_id == Product.id)
    .correlate_except(Tracking)
    .scalar_subquery()
)

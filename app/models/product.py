from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.supplier import Supplier


class Product(Base):
    """El producto y su stock para vender. El lote y la fecha de vencimiento
    están en sus seguimientos (Tracking), que no mueven el stock (f031)."""

    __tablename__ = "products"
    __table_args__ = (
        # Un código de barras identifica un solo producto dentro de la empresa,
        # pero otra empresa puede usar el mismo. Varios NULL no chocan.
        UniqueConstraint("empresa_id", "barcode", name="uq_products_empresa_barcode"),
        CheckConstraint("price >= 0", name="ck_products_price"),
        CheckConstraint("cost IS NULL OR cost >= 0", name="ck_products_cost"),
        CheckConstraint("stock >= 0", name="ck_products_stock"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    unit: Mapped[str] = mapped_column(String(30))
    # Sin ondelete: la base impide borrar un proveedor que tenga productos
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"), index=True)
    empresa_id: Mapped[int] = mapped_column(
        ForeignKey("empresas.id", ondelete="CASCADE"), index=True
    )
    # Precio de venta en pesos enteros y SIN IVA (f011). 0 = sin precio: no se vende.
    price: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    barcode: Mapped[str | None] = mapped_column(String(50))
    sku: Mapped[str | None] = mapped_column(String(50))
    # Costo de compra: solo lo ve un administrador.
    cost: Mapped[int | None] = mapped_column(Integer)
    # Inactivo: sigue en el inventario pero no aparece para vender.
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # Solo cuenta si la empresa cobra IVA pero no a todos los productos.
    aplica_iva: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # Unidades para vender (f031; antes, en f012, era la suma de los lotes). Solo
    # cambia con un movimiento de inventario (app/crud/inventario.py), nunca directamente.
    stock: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Lo pone la base al insertar; se usa para las estadísticas de registros por mes.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # "joined": se carga en la misma consulta, así un seguimiento trae su
    # producto y su proveedor sin consultas extra.
    supplier: Mapped[Supplier] = relationship(lazy="joined")

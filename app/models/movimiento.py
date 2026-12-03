from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.factura import Factura  # noqa: F401  (para la relación)
from app.models.product import Product
from app.models.usuario import Usuario

# Entrada: llegan unidades. Ajuste: conteo o corrección del administrador.
# Venta, devolución y anulación las registran las facturas (f016 en adelante).
TIPOS = ("entrada", "venta", "ajuste", "devolucion", "anulacion")


class MovimientoInventario(Base):
    """Cada cambio en el stock de un producto (f012; por producto desde f031).

    El stock de un producto es siempre la suma de sus movimientos: nunca se
    edita directamente. `saldo` es el stock del producto justo después.
    """

    __tablename__ = "movimientos_inventario"
    __table_args__ = (
        CheckConstraint(f"tipo IN {TIPOS}", name="ck_movimientos_tipo"),
        CheckConstraint("saldo >= 0", name="ck_movimientos_saldo"),
        # Solo la entrada puede ser 0 (un lote que se registró sin unidades, antes de f031).
        CheckConstraint("cantidad <> 0 OR tipo = 'entrada'", name="ck_movimientos_cantidad"),
        # f018: lo que viene de una venta lleva su comprobante; entradas y ajustes no.
        CheckConstraint(
            "(tipo IN ('venta', 'devolucion', 'anulacion')) = (factura_id IS NOT NULL)",
            name="ck_movimientos_factura",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    empresa_id: Mapped[int] = mapped_column(
        ForeignKey("empresas.id", ondelete="CASCADE"), index=True
    )
    # CASCADE: solo se puede eliminar un producto que no tiene más que entradas
    # (ver crud/product.py); con ajustes o ventas se desactiva.
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True
    )
    tipo: Mapped[str] = mapped_column(String(12))
    cantidad: Mapped[int] = mapped_column(Integer)
    saldo: Mapped[int] = mapped_column(Integer)
    # Quién lo hizo. Los usuarios no se borran (se desactivan).
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"), index=True)
    nota: Mapped[str | None] = mapped_column(String(200))
    # f018. DEFERRED: al borrar una empresa, la cascada puede borrar el comprobante antes.
    factura_id: Mapped[int | None] = mapped_column(
        ForeignKey("facturas.id", deferrable=True, initially="DEFERRED"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    product: Mapped[Product] = relationship(lazy="joined")
    usuario: Mapped[Usuario] = relationship(lazy="joined")
    factura: Mapped["Factura | None"] = relationship(lazy="joined")  # noqa: F821

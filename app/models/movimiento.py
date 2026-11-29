from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.tracking import Tracking
from app.models.usuario import Usuario

# Entrada: al crear el lote. Ajuste: conteo o corrección del administrador.
# Venta, devolución y anulación las registran las facturas (f016 en adelante).
TIPOS = ("entrada", "venta", "ajuste", "devolucion", "anulacion")


class MovimientoInventario(Base):
    """Cada cambio en la cantidad de un lote (f012).

    La cantidad de un lote es siempre la suma de sus movimientos: nunca se
    edita directamente. `saldo` es la cantidad del lote justo después.
    """

    __tablename__ = "movimientos_inventario"
    __table_args__ = (
        CheckConstraint(f"tipo IN {TIPOS}", name="ck_movimientos_tipo"),
        CheckConstraint("saldo >= 0", name="ck_movimientos_saldo"),
        # Solo la entrada puede ser 0 (un lote que se registra sin unidades).
        CheckConstraint("cantidad <> 0 OR tipo = 'entrada'", name="ck_movimientos_cantidad"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    empresa_id: Mapped[int] = mapped_column(
        ForeignKey("empresas.id", ondelete="CASCADE"), index=True
    )
    # CASCADE: solo se puede eliminar un lote que no tiene más que su entrada.
    tracking_id: Mapped[int] = mapped_column(
        ForeignKey("trackings.id", ondelete="CASCADE"), index=True
    )
    tipo: Mapped[str] = mapped_column(String(12))
    cantidad: Mapped[int] = mapped_column(Integer)
    saldo: Mapped[int] = mapped_column(Integer)
    # Quién lo hizo. Los usuarios no se borran (se desactivan).
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"), index=True)
    nota: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    tracking: Mapped[Tracking] = relationship(lazy="joined")
    usuario: Mapped[Usuario] = relationship(lazy="joined")

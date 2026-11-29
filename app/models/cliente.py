from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, String, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.empresa import Empresa

TIPOS_DOCUMENTO = ("CC", "NIT", "CE", "PAS")

# Documento que la DIAN usa para las ventas a "Consumidor final".
DOCUMENTO_CONSUMIDOR_FINAL = "222222222222"
NOMBRE_CONSUMIDOR_FINAL = "Consumidor final"


class Cliente(Base):
    """A quién le vende la empresa (f013). Cada empresa tiene su "Consumidor final"."""

    __tablename__ = "clientes"
    __table_args__ = (
        # El documento se guarda normalizado (sin puntos ni espacios): no se repite en la empresa.
        UniqueConstraint("empresa_id", "numero_documento", name="uq_clientes_empresa_documento"),
        CheckConstraint(f"tipo_documento IN {TIPOS_DOCUMENTO}", name="ck_clientes_tipo_documento"),
        # Un solo "Consumidor final" por empresa.
        Index(
            "uq_clientes_consumidor_final",
            "empresa_id",
            unique=True,
            postgresql_where=text("es_consumidor_final"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    empresa_id: Mapped[int] = mapped_column(
        ForeignKey("empresas.id", ondelete="CASCADE"), index=True
    )
    tipo_documento: Mapped[str] = mapped_column(String(3))
    numero_documento: Mapped[str] = mapped_column(String(20))
    nombre: Mapped[str] = mapped_column(String(100))
    telefono: Mapped[str | None] = mapped_column(String(20))
    correo: Mapped[str | None] = mapped_column(String(254))
    direccion: Mapped[str | None] = mapped_column(String(200))
    es_consumidor_final: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Desactivado: no aparece para vender, pero sus facturas lo siguen mostrando.
    activo: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    empresa: Mapped[Empresa] = relationship()


def consumidor_final(empresa_id: int | None = None) -> Cliente:
    """El cliente "Consumidor final" de una empresa (al registrarla o en la migración)."""
    return Cliente(
        empresa_id=empresa_id,
        tipo_documento="CC",
        numero_documento=DOCUMENTO_CONSUMIDOR_FINAL,
        nombre=NOMBRE_CONSUMIDOR_FINAL,
        es_consumidor_final=True,
        activo=True,
    )

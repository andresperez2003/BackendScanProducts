from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.plan import Plan


class Empresa(Base):
    """Cuenta de una empresa. Quién entra y con qué contraseña está en `usuarios` (f010)."""

    __tablename__ = "empresas"
    __table_args__ = (
        CheckConstraint(
            "iva_porcentaje IS NULL OR iva_porcentaje BETWEEN 0 AND 100",
            name="ck_empresas_iva_porcentaje",
        ),
        # Cobrar IVA sin decir cuánto no tiene sentido.
        CheckConstraint(
            "NOT iva_activo OR iva_porcentaje IS NOT NULL", name="ck_empresas_iva_activo"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(100))
    # Plan de la lectura de fotos; None = sin plan (no puede leer fotos).
    # Solo cuentan las lecturas desde plan_desde; plan_hasta None = no vence (la demo).
    # RESTRICT: un plan que alguna empresa tiene no se puede borrar, solo desactivar.
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("planes.id", ondelete="RESTRICT"))
    plan_desde: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    plan_hasta: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # IVA (f011): desactivado por defecto. Se suma al precio (que no lo incluye).
    # Al desactivarlo el porcentaje se conserva para cuando se vuelva a activar.
    iva_activo: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    iva_porcentaje: Mapped[int | None] = mapped_column(Integer)
    # True: a todos los productos; False: solo a los que tienen aplica_iva.
    iva_todos: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")

    # Datos para el comprobante de venta (f016). NIT y dirección son obligatorios para facturar.
    nit: Mapped[str | None] = mapped_column(String(20))
    direccion: Mapped[str | None] = mapped_column(String(200))
    telefono: Mapped[str | None] = mapped_column(String(20))

    plan: Mapped[Plan | None] = relationship()

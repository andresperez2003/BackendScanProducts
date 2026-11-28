from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.plan import Plan


class Empresa(Base):
    """Cuenta de una empresa. Quién entra y con qué contraseña está en `usuarios` (f010)."""

    __tablename__ = "empresas"

    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(100))
    # Plan de la lectura de fotos; None = sin plan (no puede leer fotos).
    # Solo cuentan las lecturas desde plan_desde; plan_hasta None = no vence (la demo).
    # RESTRICT: un plan que alguna empresa tiene no se puede borrar, solo desactivar.
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("planes.id", ondelete="RESTRICT"))
    plan_desde: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    plan_hasta: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    plan: Mapped[Plan | None] = relationship()

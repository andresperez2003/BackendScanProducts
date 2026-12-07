from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.usuario import Usuario


class RecuperacionContrasena(Base):
    """Un enlace para restablecer la contraseña (f032).

    Del token solo se guarda su SHA-256: quien lea la base no puede usar los
    enlaces. Sirve una vez (`usado_en`) y hasta `expira_en`; pedir otro hace
    vencer los anteriores. Las filas también cuentan cuántos enlaces se pidieron
    en la última hora.
    """

    __tablename__ = "recuperaciones_contrasena"

    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expira_en: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    usado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    usuario: Mapped[Usuario] = relationship()

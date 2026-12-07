from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.empresa import Empresa

ROLES = ("admin", "cajero")


class Usuario(Base):
    """Persona que entra a la app en nombre de una empresa (f010).

    El nombre de usuario es único en todo el sistema: el login no pide la empresa.
    Los usuarios no se borran (sus ventas los referencian): se desactivan.
    El rol se lee de aquí en cada petición, así un cambio aplica de inmediato.
    """

    __tablename__ = "usuarios"
    __table_args__ = (CheckConstraint("rol IN ('admin', 'cajero')", name="ck_usuarios_rol"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    empresa_id: Mapped[int] = mapped_column(ForeignKey("empresas.id", ondelete="CASCADE"), index=True)
    nombre: Mapped[str] = mapped_column(String(100))
    usuario: Mapped[str] = mapped_column(String(50), unique=True)
    # f032: a donde llega el enlace para recuperar la contraseña. Obligatorio
    # para los administradores (lo exigen los schemas y el CRUD, no la base:
    # los administradores de antes no lo tienen). No es único: una persona
    # puede llevar varias empresas con el mismo correo.
    correo: Mapped[str | None] = mapped_column(String(254), index=True)
    contrasena: Mapped[str] = mapped_column(String(255))
    rol: Mapped[str] = mapped_column(String(10))
    activo: Mapped[bool] = mapped_column(default=True, server_default="true")
    # Va dentro de cada token. Cambiar la contraseña o desactivar al usuario la
    # incrementa y todos los tokens emitidos antes dejan de ser válidos.
    version_token: Mapped[int] = mapped_column(default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    empresa: Mapped[Empresa] = relationship()

    @property
    def es_admin(self) -> bool:
        return self.rol == "admin"

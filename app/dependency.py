from collections.abc import Generator

from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.crud import administrador as crud_admin
from app.crud import usuario as crud_usuario
from app.database import SessionLocal
from app.exceptions import SoloAdministradores, TokenInvalido
from app.models.administrador import Administrador
from app.models.empresa import Empresa
from app.models.usuario import Usuario
from app.security import decodificar_token

# auto_error=False para responder con nuestro TokenInvalido (en español)
# en vez del 401 "Not authenticated" de FastAPI.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)
oauth2_scheme_admin = OAuth2PasswordBearer(
    tokenUrl="/admin/auth/login", scheme_name="Administrador", auto_error=False
)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_usuario_actual(
    token: str | None = Depends(oauth2_scheme), db: Session = Depends(get_db)
) -> Usuario:
    """El usuario del token. Desactivado o con otra versión del token → 401."""
    if token is None:
        raise TokenInvalido("No autenticado")
    usuario_id, version_token = decodificar_token(token)
    usuario = crud_usuario.obtener(db, usuario_id)
    # Versión distinta: el token es de antes de un cambio de contraseña o de desactivarlo.
    if usuario is None or not usuario.activo or usuario.version_token != version_token:
        raise TokenInvalido()
    return usuario


def get_empresa_actual(usuario: Usuario = Depends(get_usuario_actual)) -> Empresa:
    """La empresa del usuario: cualquier rol (administrador o cajero)."""
    return usuario.empresa


def get_usuario_admin(usuario: Usuario = Depends(get_usuario_actual)) -> Usuario:
    """Solo administradores de la empresa: un cajero recibe 403 (f010)."""
    if not usuario.es_admin:
        raise SoloAdministradores()
    return usuario


def get_empresa_admin(usuario: Usuario = Depends(get_usuario_admin)) -> Empresa:
    """La empresa, si quien pide es su administrador."""
    return usuario.empresa


def get_admin_actual(
    token: str | None = Depends(oauth2_scheme_admin), db: Session = Depends(get_db)
) -> Administrador:
    """Administrador del panel (superadmin). Solo acepta tokens de tipo admin."""
    if token is None:
        raise TokenInvalido("No autenticado")
    admin_id, version_token = decodificar_token(token, tipo="admin")
    admin = crud_admin.obtener(db, admin_id)
    if admin is None or admin.version_token != version_token:
        raise TokenInvalido()
    return admin

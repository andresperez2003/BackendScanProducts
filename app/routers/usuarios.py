"""Usuarios de la empresa (f010). Todo es solo para administradores de la empresa.

No hay DELETE: los usuarios se desactivan (activo=false), porque sus ventas los referencian.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.crud import usuario as crud_usuario
from app.dependency import get_db, get_usuario_admin
from app.models.usuario import Usuario
from app.schemas.comun import IdPath
from app.schemas.usuario import (
    RestablecerContrasena,
    UsuarioCreate,
    UsuarioPatch,
    UsuarioRead,
    UsuarioUpdate,
)

router = APIRouter(prefix="/usuarios", tags=["usuarios"])


@router.get("/", response_model=list[UsuarioRead])
def listar_usuarios(db: Session = Depends(get_db), admin: Usuario = Depends(get_usuario_admin)):
    """Usuarios de la empresa, por nombre (incluidos los desactivados)."""
    return crud_usuario.listar(db, admin.empresa_id)


@router.post("/", response_model=UsuarioRead, status_code=201)
def crear_usuario(datos: UsuarioCreate, db: Session = Depends(get_db), admin: Usuario = Depends(get_usuario_admin)):
    """409 si el nombre de usuario ya existe (en cualquier empresa)."""
    return crud_usuario.crear(db, admin.empresa_id, datos)


@router.get("/{usuario_id}", response_model=UsuarioRead)
def obtener_usuario(usuario_id: IdPath, db: Session = Depends(get_db), admin: Usuario = Depends(get_usuario_admin)):
    return crud_usuario.de_empresa(db, admin.empresa_id, usuario_id)


@router.put("/{usuario_id}", response_model=UsuarioRead)
def actualizar_usuario(
    usuario_id: IdPath,
    datos: UsuarioUpdate,
    db: Session = Depends(get_db),
    admin: Usuario = Depends(get_usuario_admin),
):
    """Desactivar cierra sus sesiones. 409 si la empresa se quedaría sin administrador activo."""
    return crud_usuario.actualizar(db, admin, usuario_id, datos.model_dump())


@router.patch("/{usuario_id}", response_model=UsuarioRead)
def actualizar_usuario_parcial(
    usuario_id: IdPath,
    datos: UsuarioPatch,
    db: Session = Depends(get_db),
    admin: Usuario = Depends(get_usuario_admin),
):
    return crud_usuario.actualizar(db, admin, usuario_id, datos.model_dump(exclude_unset=True, exclude_none=True))


@router.post("/{usuario_id}/restablecer-contrasena", status_code=204)
def restablecer_contrasena(
    usuario_id: IdPath,
    datos: RestablecerContrasena,
    db: Session = Depends(get_db),
    admin: Usuario = Depends(get_usuario_admin),
):
    """Contraseña nueva para un usuario que la olvidó; cierra sus sesiones.

    Para la propia se usa POST /auth/cambiar-contrasena (409 aquí).
    """
    crud_usuario.restablecer_contrasena(db, admin, usuario_id, datos.contrasena_nueva)

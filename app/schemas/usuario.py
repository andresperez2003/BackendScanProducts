from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.schemas.empresa import Contrasena, EmpresaRead, Nombre, Usuario

Rol = Literal["admin", "cajero"]


class UsuarioCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nombre: Nombre
    usuario: Usuario
    contrasena: Contrasena
    rol: Rol = "cajero"


class UsuarioUpdate(BaseModel):
    # forbid: la contraseña no se cambia aquí (ver restablecer-contrasena).
    model_config = ConfigDict(extra="forbid")

    nombre: Nombre
    usuario: Usuario
    rol: Rol
    activo: bool


class UsuarioPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nombre: Nombre | None = None
    usuario: Usuario | None = None
    rol: Rol | None = None
    activo: bool | None = None


class RestablecerContrasena(BaseModel):
    """El administrador le pone una contraseña nueva a otro usuario de su empresa."""

    model_config = ConfigDict(extra="forbid")

    contrasena_nueva: Contrasena


class UsuarioRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nombre: str
    usuario: str
    rol: Rol
    activo: bool
    created_at: datetime


class Sesion(BaseModel):
    """GET /auth/me: quién inició sesión y de qué empresa es."""

    usuario: UsuarioRead
    empresa: EmpresaRead

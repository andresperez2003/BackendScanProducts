from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.exceptions import ADMIN_SIN_CORREO
from app.schemas.cliente import Correo
from app.schemas.empresa import CONTRASENA_MAX, Contrasena, CorreoObligatorio, EmpresaRead, Nombre, Usuario

Rol = Literal["admin", "cajero"]


class UsuarioCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nombre: Nombre
    usuario: Usuario
    contrasena: Contrasena
    rol: Rol = "cajero"
    correo: Correo = None

    # f032: el administrador recupera su contraseña por correo; el cajero puede
    # no tenerlo (se la restablece su administrador).
    @model_validator(mode="after")
    def _admin_con_correo(self):
        if self.rol == "admin" and self.correo is None:
            raise ValueError(ADMIN_SIN_CORREO)
        return self


class UsuarioUpdate(BaseModel):
    """PUT reemplaza todo: sin `correo`, queda sin correo (un administrador activo no puede)."""

    # forbid: la contraseña no se cambia aquí (ver restablecer-contrasena).
    model_config = ConfigDict(extra="forbid")

    nombre: Nombre
    usuario: Usuario
    rol: Rol
    activo: bool
    correo: Correo = None


class UsuarioPatch(BaseModel):
    """Solo cambia lo enviado; null no cambia nada."""

    model_config = ConfigDict(extra="forbid")

    nombre: Nombre | None = None
    usuario: Usuario | None = None
    rol: Rol | None = None
    activo: bool | None = None
    correo: Correo = None


class RestablecerContrasena(BaseModel):
    """El administrador le pone una contraseña nueva a otro usuario de su empresa."""

    model_config = ConfigDict(extra="forbid")

    contrasena_nueva: Contrasena


class CambioCorreo(BaseModel):
    """POST /auth/cambiar-correo: el propio correo, con la contraseña actual (f032).

    Pide la contraseña porque el correo da acceso a la cuenta: con un token
    robado no se puede poner otro correo y después "recuperar" la contraseña.
    """

    model_config = ConfigDict(extra="forbid")

    contrasena: str = Field(max_length=CONTRASENA_MAX)
    correo: CorreoObligatorio


# ---------------------------------------------------------------- recuperar la contraseña (f032)

UsuarioOCorreo = Annotated[str, AfterValidator(str.strip), Field(min_length=1, max_length=254)]
# token_urlsafe(32) son 43 caracteres; el límite evita hashear textos enormes.
TokenRecuperacion = Annotated[str, Field(min_length=1, max_length=100)]


class RecuperarContrasena(BaseModel):
    """El nombre de usuario o el correo (con "@")."""

    model_config = ConfigDict(extra="forbid")

    usuario_o_correo: UsuarioOCorreo


class EnlaceRecuperacion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: TokenRecuperacion


class RestablecerConEnlace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: TokenRecuperacion
    contrasena_nueva: Contrasena


class Mensaje(BaseModel):
    detail: str


class UsuarioRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nombre: str
    usuario: str
    correo: str | None
    rol: Rol
    activo: bool
    created_at: datetime


class Sesion(BaseModel):
    """GET /auth/me: quién inició sesión y de qué empresa es."""

    usuario: UsuarioRead
    empresa: EmpresaRead

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

USUARIO_MAX = 50
CONTRASENA_MIN = 8
# Límite para que nadie mande contraseñas enormes y fuerce hashes lentos.
CONTRASENA_MAX = 128

Nombre = Annotated[str, Field(min_length=1, max_length=100)]
Usuario = Annotated[str, Field(min_length=1, max_length=USUARIO_MAX)]
Contrasena = Annotated[str, Field(min_length=CONTRASENA_MIN, max_length=CONTRASENA_MAX)]


class EmpresaCreate(BaseModel):
    """Registro público: crea la empresa y su primer usuario administrador."""

    nombre: Nombre
    usuario: Usuario
    contrasena: Contrasena


class EmpresaUpdate(BaseModel):
    # forbid: el usuario y la contraseña ya no son de la empresa sino de cada
    # usuario (f010): mandarlos aquí da 422 en vez de ignorarse en silencio.
    model_config = ConfigDict(extra="forbid")

    nombre: Nombre


class EmpresaPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nombre: Nombre | None = None


class CambioContrasena(BaseModel):
    contrasena_actual: str = Field(max_length=CONTRASENA_MAX)
    contrasena_nueva: Contrasena


class EmpresaRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nombre: str

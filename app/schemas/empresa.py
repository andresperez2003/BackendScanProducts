from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

USUARIO_MAX = 50
CONTRASENA_MIN = 8
# Límite para que nadie mande contraseñas enormes y fuerce hashes lentos.
CONTRASENA_MAX = 128

Nombre = Annotated[str, Field(min_length=1, max_length=100)]
Usuario = Annotated[str, Field(min_length=1, max_length=USUARIO_MAX)]
Contrasena = Annotated[str, Field(min_length=CONTRASENA_MIN, max_length=CONTRASENA_MAX)]
PorcentajeIva = Annotated[int, Field(ge=0, le=100)]


class EmpresaCreate(BaseModel):
    """Registro público: crea la empresa y su primer usuario administrador."""

    nombre: Nombre
    usuario: Usuario
    contrasena: Contrasena


class EmpresaUpdate(BaseModel):
    """PUT reemplaza todo: si no se mandan los campos del IVA, queda desactivado."""

    # forbid: el usuario y la contraseña ya no son de la empresa sino de cada
    # usuario (f010): mandarlos aquí da 422 en vez de ignorarse en silencio.
    model_config = ConfigDict(extra="forbid")

    nombre: Nombre
    # IVA (f011). El porcentaje es obligatorio si se activa.
    iva_activo: bool = False
    iva_porcentaje: PorcentajeIva | None = None
    iva_todos: bool = True

    @model_validator(mode="after")
    def _porcentaje_si_activo(self):
        if self.iva_activo and self.iva_porcentaje is None:
            raise ValueError("Para cobrar IVA hay que indicar el porcentaje")
        return self


class EmpresaPatch(BaseModel):
    """Solo cambia lo enviado. Activar el IVA sin porcentaje (ni uno guardado) da 422."""

    model_config = ConfigDict(extra="forbid")

    nombre: Nombre | None = None
    iva_activo: bool | None = None
    iva_porcentaje: PorcentajeIva | None = None
    iva_todos: bool | None = None


class CambioContrasena(BaseModel):
    contrasena_actual: str = Field(max_length=CONTRASENA_MAX)
    contrasena_nueva: Contrasena


class EmpresaRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nombre: str
    iva_activo: bool
    iva_porcentaje: int | None
    iva_todos: bool

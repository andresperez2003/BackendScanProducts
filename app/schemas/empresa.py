from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.schemas.cliente import Telefono, error_de_documento, normalizar_correo, normalizar_documento

USUARIO_MAX = 50
CONTRASENA_MIN = 8
# Límite para que nadie mande contraseñas enormes y fuerce hashes lentos.
CONTRASENA_MAX = 128

Nombre = Annotated[str, Field(min_length=1, max_length=100)]
Usuario = Annotated[str, Field(min_length=1, max_length=USUARIO_MAX)]
Contrasena = Annotated[str, Field(min_length=CONTRASENA_MIN, max_length=CONTRASENA_MAX)]
PorcentajeIva = Annotated[int, Field(ge=0, le=100)]


def _correo_obligatorio(texto: str) -> str:
    correo = normalizar_correo(texto)
    if correo is None:
        raise ValueError("El correo es obligatorio")
    return correo


# f032: el correo de un administrador, por donde recupera su contraseña.
# Mismo formato que el de los clientes (f013), guardado en minúsculas.
CorreoObligatorio = Annotated[str, Field(max_length=254), AfterValidator(_correo_obligatorio)]


def _nit(texto: str | None) -> str | None:
    """Como el NIT de un cliente (f013): '900.123.456-7' → '900123456-7'."""
    if texto is None or not texto.strip():
        return None
    numero = normalizar_documento(texto)
    error = error_de_documento("NIT", numero)
    if error:
        raise ValueError(error)
    return numero


def _opcional(texto: str | None) -> str | None:
    if texto is None:
        return None
    return texto.strip() or None


# Datos para el comprobante de venta (f016). Vacío = sin dato.
Nit = Annotated[str | None, Field(default=None, max_length=20), AfterValidator(_nit)]
Direccion = Annotated[str | None, Field(default=None, max_length=200), AfterValidator(_opcional)]


class EmpresaCreate(BaseModel):
    """Registro público: crea la empresa y su primer usuario administrador."""

    nombre: Nombre
    usuario: Usuario
    # f032: obligatorio, porque es el administrador.
    correo: CorreoObligatorio
    contrasena: Contrasena


class EmpresaUpdate(BaseModel):
    """PUT reemplaza todo: si no se mandan los campos del IVA, queda desactivado,
    y si no se mandan el NIT, la dirección o el teléfono, quedan vacíos."""

    # forbid: el usuario y la contraseña ya no son de la empresa sino de cada
    # usuario (f010): mandarlos aquí da 422 en vez de ignorarse en silencio.
    model_config = ConfigDict(extra="forbid")

    nombre: Nombre
    # IVA (f011). El porcentaje es obligatorio si se activa.
    iva_activo: bool = False
    iva_porcentaje: PorcentajeIva | None = None
    iva_todos: bool = True
    # f016
    nit: Nit = None
    direccion: Direccion = None
    telefono: Telefono = None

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
    # f016. Aquí null no cambia nada; para borrarlos se usa PUT.
    nit: Nit = None
    direccion: Direccion = None
    telefono: Telefono = None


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
    nit: str | None
    direccion: str | None
    telefono: str | None

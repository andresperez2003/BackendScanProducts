import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

TipoDocumento = Literal["CC", "NIT", "CE", "PAS"]

# Forma del número de cada tipo, ya normalizado (sin puntos ni espacios, en mayúsculas).
FORMATOS_DOCUMENTO = {
    "CC": (re.compile(r"\d{3,10}"), "La cédula debe tener entre 3 y 10 dígitos"),
    "NIT": (re.compile(r"\d{5,10}(-\d)?"), "El NIT debe tener entre 5 y 10 dígitos y, si quieres, el dígito de verificación (900123456-7)"),
    "CE": (re.compile(r"[A-Z0-9]{3,15}"), "La cédula de extranjería debe tener entre 3 y 15 letras o dígitos"),
    "PAS": (re.compile(r"[A-Z0-9]{3,20}"), "El pasaporte debe tener entre 3 y 20 letras o dígitos"),
}
_CORREO = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_TELEFONO = re.compile(r"[0-9+() -]{7,20}")


def normalizar_documento(numero: str) -> str:
    """'1.020.304 050' → '1020304050'. Así el mismo documento escrito distinto no se repite."""
    return re.sub(r"[.\s]", "", numero).upper()


def error_de_documento(tipo: str, numero: str) -> str | None:
    """El mensaje si el número (ya normalizado) no sirve para ese tipo; None si sirve."""
    formato, mensaje = FORMATOS_DOCUMENTO[tipo]
    return None if formato.fullmatch(numero) else mensaje


def _opcional(texto: str | None) -> str | None:
    if texto is None:
        return None
    return texto.strip() or None


def normalizar_correo(texto: str | None) -> str | None:
    """'  Ana@Correo.CO ' → 'ana@correo.co'; vacío → None. También para los usuarios (f032)."""
    texto = _opcional(texto)
    if texto is None:
        return None
    if not _CORREO.fullmatch(texto):
        raise ValueError("El correo no es válido")
    return texto.lower()


def _telefono(texto: str | None) -> str | None:
    texto = _opcional(texto)
    if texto is not None and not _TELEFONO.fullmatch(texto):
        raise ValueError("El teléfono solo admite números, espacios, +, guiones y paréntesis (7 a 20)")
    return texto


Nombre = Annotated[str, AfterValidator(str.strip), Field(min_length=1, max_length=100)]
NumeroDocumento = Annotated[str, Field(min_length=1, max_length=30), AfterValidator(normalizar_documento)]
Telefono = Annotated[str | None, Field(default=None, max_length=30), AfterValidator(_telefono)]
Correo = Annotated[str | None, Field(default=None, max_length=254), AfterValidator(normalizar_correo)]
Direccion = Annotated[str | None, Field(default=None, max_length=200), AfterValidator(_opcional)]


class ClienteCreate(BaseModel):
    tipo_documento: TipoDocumento
    numero_documento: NumeroDocumento
    nombre: Nombre
    telefono: Telefono = None
    correo: Correo = None
    direccion: Direccion = None

    @model_validator(mode="after")
    def _documento_valido(self):
        mensaje = error_de_documento(self.tipo_documento, self.numero_documento)
        if mensaje:
            raise ValueError(mensaje)
        return self


class ClienteUpdate(ClienteCreate):
    """PUT reemplaza los datos (los opcionales que no se mandan quedan vacíos). No cambia `activo`."""


class ClientePatch(BaseModel):
    """Solo cambia lo enviado. `activo` solo lo cambia un administrador.

    null borra teléfono, correo o dirección; en los demás campos da 422.
    """

    tipo_documento: TipoDocumento | None = None
    numero_documento: NumeroDocumento | None = None
    nombre: Nombre | None = None
    telefono: Telefono = None
    correo: Correo = None
    direccion: Direccion = None
    activo: bool | None = None

    @model_validator(mode="after")
    def _sin_null(self):
        for campo in self.model_fields_set - {"telefono", "correo", "direccion"}:
            if getattr(self, campo) is None:
                raise ValueError(f"'{campo}' no puede ser null")
        return self


class ClienteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tipo_documento: TipoDocumento
    numero_documento: str
    nombre: str
    telefono: str | None
    correo: str | None
    direccion: str | None
    es_consumidor_final: bool
    activo: bool
    created_at: datetime

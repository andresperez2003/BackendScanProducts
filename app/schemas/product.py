from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.schemas.comun import Id

# Los precios son INTEGER en PostgreSQL (pesos enteros, sin decimales).
PRECIO_MAX = 2_000_000_000
CODIGO_MAX = 50


def _vacio_a_none(valor: str | None) -> str | None:
    """Quita espacios a los lados; un texto vacío es "sin código"."""
    if valor is None:
        return None
    valor = valor.strip()
    return valor or None


Precio = Annotated[int, Field(ge=0, le=PRECIO_MAX)]
# Sin espacios por dentro: un lector de código de barras nunca los manda.
CodigoBarras = Annotated[
    str | None,
    Field(default=None, max_length=CODIGO_MAX, pattern=r"^\s*\S*\s*$"),
    AfterValidator(_vacio_a_none),
]
Sku = Annotated[str | None, Field(default=None, max_length=CODIGO_MAX), AfterValidator(_vacio_a_none)]


class ProductBase(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    unit: str = Field(min_length=1, max_length=30)
    supplier_id: Id


class ProductCreate(ProductBase):
    # Obligatorio para que nadie cree productos olvidando el precio; 0 es válido
    # (queda "sin precio" y no se puede vender hasta completarlo).
    price: Precio
    barcode: CodigoBarras = None
    sku: Sku = None
    cost: Precio | None = None
    active: bool = True
    aplica_iva: bool = True


class ProductUpdate(ProductCreate):
    """PUT reemplaza todo: un campo opcional que no se manda vuelve a su valor por defecto."""


class ProductPatch(BaseModel):
    """Solo se modifican los campos enviados.

    null se rechaza con 422, salvo en barcode, sku y cost, donde null lo borra.
    """

    name: str | None = Field(default=None, min_length=1, max_length=100)
    unit: str | None = Field(default=None, min_length=1, max_length=30)
    supplier_id: Id | None = None
    price: Precio | None = None
    barcode: CodigoBarras = None
    sku: Sku = None
    cost: Precio | None = None
    active: bool | None = None
    aplica_iva: bool | None = None

    @model_validator(mode="after")
    def _sin_null(self):
        for campo in self.model_fields_set - {"barcode", "sku", "cost"}:
            if getattr(self, campo) is None:
                raise ValueError(f"'{campo}' no puede ser null")
        return self


class ProductRead(ProductBase):
    """Lo que ve cualquier usuario: sin el costo de compra."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    price: int
    barcode: str | None
    sku: str | None
    active: bool
    aplica_iva: bool
    # Solo lectura (f012): la suma de las cantidades de sus lotes.
    stock: int
    # Solo lectura: no está en ProductCreate/Update, así que el cliente no puede cambiarlos.
    created_at: datetime


class ProductReadAdmin(ProductRead):
    """Lo que ve un administrador: también el costo."""

    cost: int | None

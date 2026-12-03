from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

from app.schemas.comun import CANTIDAD_MAX


def _sin_espacios_a_los_lados(texto: str) -> str:
    return texto.strip()


def _vacia_a_none(texto: str | None) -> str | None:
    if texto is None:
        return None
    return texto.strip() or None


Motivo = Annotated[str, AfterValidator(_sin_espacios_a_los_lados), Field(max_length=200)]
NotaOpcional = Annotated[str | None, Field(default=None, max_length=200), AfterValidator(_vacia_a_none)]


class EntradaCreate(BaseModel):
    """Llegaron unidades del producto (f031): administrador o cajero."""

    cantidad: int = Field(ge=1, le=CANTIDAD_MAX)
    # Opcional: de dónde vino (ej. "Compra a Alpina", "Lote L-45").
    nota: NotaOpcional = None


class AjusteCreate(BaseModel):
    """Ajuste del stock de un producto (solo administrador): suma o resta unidades."""

    # Positiva suma (se encontraron); negativa resta (daño, pérdida, vencido, conteo).
    cantidad: int = Field(ge=-CANTIDAD_MAX, le=CANTIDAD_MAX)
    motivo: Motivo

    @field_validator("cantidad")
    @classmethod
    def _distinta_de_cero(cls, valor: int) -> int:
        if valor == 0:
            raise ValueError("Un ajuste de 0 unidades no cambia nada")
        return valor

    @field_validator("motivo")
    @classmethod
    def _motivo_obligatorio(cls, valor: str) -> str:
        if not valor:
            raise ValueError("El motivo del ajuste es obligatorio")
        return valor


class UsuarioResumen(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nombre: str
    usuario: str


class ProductoDelMovimiento(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    unit: str


class ComprobanteDelMovimiento(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    numero: int


class MovimientoRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tipo: Literal["entrada", "venta", "ajuste", "devolucion", "anulacion"]
    # Con signo: + entra, − sale.
    cantidad: int
    # Stock del producto justo después de este movimiento.
    saldo: int
    nota: str | None
    created_at: datetime
    product: ProductoDelMovimiento
    usuario: UsuarioResumen
    # f018: el comprobante de una venta; null en entradas y ajustes.
    factura: ComprobanteDelMovimiento | None

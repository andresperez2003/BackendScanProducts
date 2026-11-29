from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

from app.schemas.tracking import CANTIDAD_MAX


def _sin_espacios_a_los_lados(texto: str) -> str:
    return texto.strip()


Motivo = Annotated[str, AfterValidator(_sin_espacios_a_los_lados), Field(max_length=200)]


class AjusteCreate(BaseModel):
    """Ajuste de un lote (solo administrador): suma o resta unidades."""

    # Positiva suma (llegaron más, se encontraron); negativa resta (daño, pérdida, conteo).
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


class ProductoDelLote(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    unit: str


class LoteResumen(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    batch: str
    product: ProductoDelLote


class MovimientoRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tipo: Literal["entrada", "venta", "ajuste", "devolucion", "anulacion"]
    # Con signo: + entra, − sale.
    cantidad: int
    # Cantidad del lote justo después de este movimiento.
    saldo: int
    nota: str | None
    created_at: datetime
    tracking: LoteResumen
    usuario: UsuarioResumen

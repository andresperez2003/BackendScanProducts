from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.schemas.cliente import Telefono
from app.schemas.comun import Id
from app.schemas.factura import FacturaResumen
from app.schemas.inventario import UsuarioResumen
from app.schemas.product import PRECIO_MAX

TipoPedido = Literal["mostrador", "domicilio"]
EstadoPedido = Literal["borrador", "confirmado", "en_camino", "entregado", "facturado", "cancelado"]

CANTIDAD_MAX_ITEM = 10_000
ITEMS_MAX = 100


def _opcional(texto: str | None) -> str | None:
    if texto is None:
        return None
    return texto.strip() or None


Direccion = Annotated[str | None, Field(default=None, max_length=200), AfterValidator(_opcional)]
Notas = Annotated[str | None, Field(default=None, max_length=500), AfterValidator(_opcional)]


class ItemPedidoIn(BaseModel):
    product_id: Id
    # Enteras: no se vende por peso.
    cantidad: int = Field(ge=1, le=CANTIDAD_MAX_ITEM)


class PedidoCreate(BaseModel):
    """El pedido con todos sus productos. Sin `cliente_id`, va a "Consumidor final".

    El precio y el IVA no se mandan: se copian del producto al agregarlo.
    """

    tipo: TipoPedido
    cliente_id: Id | None = None
    items: list[ItemPedidoIn] = Field(min_length=1, max_length=ITEMS_MAX)
    direccion_entrega: Direccion = None
    telefono_contacto: Telefono = None
    costo_envio: int = Field(default=0, ge=0, le=PRECIO_MAX)
    notas: Notas = None

    @model_validator(mode="after")
    def _reglas(self):
        productos = [item.product_id for item in self.items]
        if len(productos) != len(set(productos)):
            raise ValueError("Un producto va una sola vez: suma la cantidad en vez de repetirlo")
        if self.tipo == "domicilio" and (not self.direccion_entrega or not self.telefono_contacto):
            raise ValueError("Un domicilio necesita dirección de entrega y teléfono de contacto")
        if self.tipo == "mostrador" and self.costo_envio:
            raise ValueError("El costo de envío es solo para los domicilios")
        return self


class PedidoUpdate(PedidoCreate):
    """PUT reemplaza el pedido (solo en borrador). Los productos que ya estaban
    conservan el precio con que se agregaron; los nuevos toman el precio de hoy."""


class CambioEstado(BaseModel):
    estado: EstadoPedido


class Cancelacion(BaseModel):
    """POST /pedidos/{id}/cancelar (f015). El motivo queda en el pedido y en su historial."""

    motivo: Annotated[str, AfterValidator(str.strip), Field(min_length=3, max_length=200)]


class ProductoDelItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    unit: str


class ItemPedidoRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product: ProductoDelItem
    cantidad: int
    precio_unitario: int
    iva_porcentaje: int
    # Calculados: precio × cantidad, su IVA (redondeado al peso) y la suma.
    subtotal: int
    iva: int
    total: int


class ClienteDelPedido(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nombre: str
    tipo_documento: str
    numero_documento: str
    telefono: str | None
    direccion: str | None
    es_consumidor_final: bool


class HistorialRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    estado_anterior: EstadoPedido | None
    estado_nuevo: EstadoPedido
    usuario: UsuarioResumen
    nota: str | None
    created_at: datetime


class PedidoRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    numero: int
    tipo: TipoPedido
    estado: EstadoPedido
    cliente: ClienteDelPedido
    usuario: UsuarioResumen
    direccion_entrega: str | None
    telefono_contacto: str | None
    costo_envio: int
    notas: str | None
    # f015: solo en los cancelados.
    motivo_cancelacion: str | None
    cancelador: UsuarioResumen | None
    cancelado_en: datetime | None
    # f016: su comprobante, si ya se facturó.
    factura: FacturaResumen | None
    items: list[ItemPedidoRead]
    subtotal: int
    iva_total: int
    total: int
    created_at: datetime
    updated_at: datetime


class PedidoDetalle(PedidoRead):
    """Con el historial de estados, del más viejo al más reciente."""

    historial: list[HistorialRead]

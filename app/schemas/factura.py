"""Comprobante de venta (f016) y pagos (f017). En el código se llama `factura`."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.schemas.inventario import UsuarioResumen
from app.schemas.product import PRECIO_MAX

Metodo = Literal["efectivo", "tarjeta", "transferencia"]
EstadoFactura = Literal["emitida", "anulada"]
EstadoPago = Literal["pendiente", "parcial", "pagada"]

# Pagos por petición: efectivo + tarjeta + transferencia ya es un pago mixto completo.
PAGOS_MAX = 5


def _opcional(texto: str | None) -> str | None:
    if texto is None:
        return None
    return texto.strip() or None


Monto = Annotated[int, Field(ge=1, le=PRECIO_MAX)]


class PagoIn(BaseModel):
    """Un pago. `monto` es lo que se abona; en efectivo, `recibido` es el billete
    que entregó el cliente (si no se manda, se toma igual al monto) y el cambio lo
    calcula el servidor."""

    metodo: Metodo
    monto: Monto
    recibido: Monto | None = None
    # Número de la transferencia o del voucher.
    referencia: Annotated[str | None, Field(default=None, max_length=50), AfterValidator(_opcional)] = None

    @model_validator(mode="after")
    def _recibido_solo_en_efectivo(self):
        if self.recibido is not None:
            if self.metodo != "efectivo":
                raise ValueError("Lo recibido y el cambio son solo para el efectivo")
            if self.recibido < self.monto:
                raise ValueError("Lo recibido en efectivo no puede ser menos que el monto")
        return self


def _un_solo_efectivo(pagos: list[PagoIn]) -> list[PagoIn]:
    if sum(pago.metodo == "efectivo" for pago in pagos) > 1:
        raise ValueError("Va un solo pago en efectivo: el cambio sale de uno")
    return pagos


class Facturar(BaseModel):
    """POST /pedidos/{id}/facturar. Sin pagos, todo queda pendiente (solo un cliente registrado)."""

    pagos: Annotated[list[PagoIn], Field(default_factory=list, max_length=PAGOS_MAX), AfterValidator(_un_solo_efectivo)]


class PagosCreate(BaseModel):
    """POST /facturas/{id}/pagos: lo que el cliente paga después (contraentrega o abono)."""

    pagos: Annotated[list[PagoIn], Field(min_length=1, max_length=PAGOS_MAX), AfterValidator(_un_solo_efectivo)]


class PagoRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    metodo: Metodo
    monto: int
    recibido: int | None
    cambio: int | None
    referencia: str | None
    usuario: UsuarioResumen
    created_at: datetime


class FacturaItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    nombre: str
    unidad: str
    cantidad: int
    precio_unitario: int
    iva_porcentaje: int
    subtotal: int
    iva: int
    total: int


class PedidoDelComprobante(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    numero: int
    tipo: Literal["mostrador", "domicilio"]
    estado: str


class FacturaResumen(BaseModel):
    """Lo que trae un pedido de su comprobante."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    numero: int
    total: int
    pagado: int
    saldo: int
    estado: EstadoFactura
    estado_pago: EstadoPago


class FacturaRead(FacturaResumen):
    """Para la lista de comprobantes."""

    pedido: PedidoDelComprobante
    cliente_id: int
    cliente_nombre: str
    cliente_tipo_documento: str
    cliente_numero_documento: str
    usuario: UsuarioResumen
    subtotal: int
    iva_total: int
    descuento_total: int
    costo_envio: int
    created_at: datetime


class FacturaDetalle(FacturaRead):
    """Con todo lo que se imprime: la copia de la empresa y del cliente, los ítems y los pagos."""

    empresa_nombre: str
    empresa_nit: str
    empresa_direccion: str
    empresa_telefono: str | None
    cliente_direccion: str | None
    cliente_telefono: str | None
    items: list[FacturaItemRead]
    pagos: list[PagoRead]

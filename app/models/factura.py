"""Comprobante de venta (f016) y sus pagos (f017).

En la pantalla y en lo impreso es el "Comprobante de venta": un documento
interno, no una factura electrónica DIAN. En el código se llama `factura`
(el pedido ya tiene el estado `facturado` desde f014).

Nunca se edita ni se borra: solo se anula (f021). Por eso copia los datos de
la empresa, del cliente y de cada producto: si después cambian, el comprobante no.
"""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.usuario import Usuario

ESTADOS = ("emitida", "anulada")
ESTADOS_PAGO = ("pendiente", "parcial", "pagada")
METODOS = ("efectivo", "tarjeta", "transferencia")

# Las claves hacia pedidos, clientes, usuarios y productos se revisan al confirmar
# (DEFERRED, como en f014): al borrar una empresa, la cascada borra esas filas
# antes que los comprobantes.
_DIFERIDA = {"deferrable": True, "initially": "DEFERRED"}


class Factura(Base):
    __tablename__ = "facturas"
    __table_args__ = (
        UniqueConstraint("empresa_id", "numero", name="uq_facturas_empresa_numero"),
        UniqueConstraint("pedido_id", name="uq_facturas_pedido"),
        CheckConstraint(f"estado IN {ESTADOS}", name="ck_facturas_estado"),
        CheckConstraint(f"estado_pago IN {ESTADOS_PAGO}", name="ck_facturas_estado_pago"),
        CheckConstraint("numero > 0", name="ck_facturas_numero"),
        CheckConstraint(
            "subtotal >= 0 AND iva_total >= 0 AND descuento_total >= 0 AND costo_envio >= 0",
            name="ck_facturas_valores",
        ),
        # Los totales siempre cuadran (f016).
        CheckConstraint(
            "total = subtotal + iva_total + costo_envio - descuento_total", name="ck_facturas_total"
        ),
        # Nunca se paga más que el total (f017).
        CheckConstraint("pagado >= 0 AND pagado <= total", name="ck_facturas_pagado"),
        CheckConstraint(
            "(estado_pago = 'pendiente') = (pagado = 0) AND (estado_pago = 'pagada') = (pagado = total)",
            name="ck_facturas_estado_pago_coherente",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    empresa_id: Mapped[int] = mapped_column(ForeignKey("empresas.id", ondelete="CASCADE"), index=True)
    # Consecutivo por empresa: 1, 2, 3… sin huecos (independiente del número de pedido).
    numero: Mapped[int] = mapped_column(Integer)
    pedido_id: Mapped[int] = mapped_column(ForeignKey("pedidos.id", **_DIFERIDA))
    cliente_id: Mapped[int] = mapped_column(ForeignKey("clientes.id", **_DIFERIDA), index=True)
    # Quién facturó.
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", **_DIFERIDA), index=True)

    # Copia de la empresa y del cliente al facturar.
    empresa_nombre: Mapped[str] = mapped_column(String(100))
    empresa_nit: Mapped[str] = mapped_column(String(20))
    empresa_direccion: Mapped[str] = mapped_column(String(200))
    empresa_telefono: Mapped[str | None] = mapped_column(String(20))
    cliente_nombre: Mapped[str] = mapped_column(String(100))
    cliente_tipo_documento: Mapped[str] = mapped_column(String(3))
    cliente_numero_documento: Mapped[str] = mapped_column(String(20))
    cliente_direccion: Mapped[str | None] = mapped_column(String(200))
    cliente_telefono: Mapped[str | None] = mapped_column(String(20))

    subtotal: Mapped[int] = mapped_column(Integer)
    iva_total: Mapped[int] = mapped_column(Integer)
    # En 0 hasta f022 (descuentos).
    descuento_total: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    costo_envio: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    total: Mapped[int] = mapped_column(Integer)
    # Suma de los pagos. Lo que falta (total − pagado) es la deuda del cliente (f017, f027).
    pagado: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    estado: Mapped[str] = mapped_column(String(10), default="emitida", server_default="emitida")
    estado_pago: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)

    usuario: Mapped[Usuario] = relationship(lazy="joined")
    pedido: Mapped["Pedido"] = relationship(lazy="joined", viewonly=True)  # noqa: F821
    items: Mapped[list["FacturaItem"]] = relationship(
        cascade="all, delete-orphan", lazy="selectin", order_by="FacturaItem.id"
    )
    pagos: Mapped[list["Pago"]] = relationship(
        back_populates="factura", cascade="all, delete-orphan", lazy="selectin", order_by="Pago.id"
    )

    @property
    def saldo(self) -> int:
        return self.total - self.pagado

    def recalcular_pago(self) -> None:
        """`pagado` y `estado_pago` a partir de los pagos."""
        self.pagado = sum(pago.monto for pago in self.pagos)
        if self.pagado == 0:
            self.estado_pago = "pendiente"
        elif self.pagado == self.total:
            self.estado_pago = "pagada"
        else:
            self.estado_pago = "parcial"


class FacturaItem(Base):
    """Copia de un producto vendido: nombre, cantidad, precio e IVA, con sus totales guardados."""

    __tablename__ = "factura_items"
    __table_args__ = (
        CheckConstraint("cantidad > 0", name="ck_factura_items_cantidad"),
        CheckConstraint("precio_unitario >= 0", name="ck_factura_items_precio"),
        CheckConstraint("iva_porcentaje BETWEEN 0 AND 100", name="ck_factura_items_iva_porcentaje"),
        CheckConstraint("subtotal = precio_unitario * cantidad", name="ck_factura_items_subtotal"),
        CheckConstraint("total = subtotal + iva", name="ck_factura_items_total"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    factura_id: Mapped[int] = mapped_column(ForeignKey("facturas.id", ondelete="CASCADE"), index=True)
    # Para los reportes y la anulación (f021). Un producto vendido no se elimina (está en un pedido).
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", **_DIFERIDA), index=True)
    nombre: Mapped[str] = mapped_column(String(100))
    unidad: Mapped[str] = mapped_column(String(30))
    cantidad: Mapped[int] = mapped_column(Integer)
    precio_unitario: Mapped[int] = mapped_column(Integer)
    iva_porcentaje: Mapped[int] = mapped_column(Integer)
    subtotal: Mapped[int] = mapped_column(Integer)
    iva: Mapped[int] = mapped_column(Integer)
    total: Mapped[int] = mapped_column(Integer)


class Pago(Base):
    """Un pago de un comprobante (f017). En efectivo guarda lo recibido y el cambio."""

    __tablename__ = "pagos"
    __table_args__ = (
        CheckConstraint(f"metodo IN {METODOS}", name="ck_pagos_metodo"),
        CheckConstraint("monto > 0", name="ck_pagos_monto"),
        # Recibido y cambio, solo en efectivo, y cuadran: cambio = recibido − monto.
        CheckConstraint(
            "(metodo = 'efectivo') = (recibido IS NOT NULL AND cambio IS NOT NULL)", name="ck_pagos_efectivo"
        ),
        CheckConstraint("recibido IS NULL OR (recibido >= monto AND cambio = recibido - monto)", name="ck_pagos_cambio"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    empresa_id: Mapped[int] = mapped_column(ForeignKey("empresas.id", ondelete="CASCADE"), index=True)
    factura_id: Mapped[int] = mapped_column(ForeignKey("facturas.id", ondelete="CASCADE"), index=True)
    metodo: Mapped[str] = mapped_column(String(13))
    # Lo que se abona al comprobante.
    monto: Mapped[int] = mapped_column(Integer)
    recibido: Mapped[int | None] = mapped_column(Integer)
    cambio: Mapped[int | None] = mapped_column(Integer)
    # Opcional: número de la transferencia o del voucher.
    referencia: Mapped[str | None] = mapped_column(String(50))
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", **_DIFERIDA), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    factura: Mapped[Factura] = relationship(back_populates="pagos")
    usuario: Mapped[Usuario] = relationship(lazy="joined")

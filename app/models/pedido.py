from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.iva import iva_de
from app.models.cliente import Cliente
from app.models.factura import Factura  # noqa: F401  (para la relación)
from app.models.product import Product
from app.models.usuario import Usuario

TIPOS = ("mostrador", "domicilio")
ESTADOS = ("borrador", "confirmado", "en_camino", "entregado", "facturado", "cancelado")


class Pedido(Base):
    """Lo que pide un cliente, en mostrador o a domicilio (f014).

    Mostrador: borrador → facturado. Domicilio: borrador → confirmado (se
    factura al confirmar, f016) → en_camino → entregado. Ambos: cancelado (f015).
    Facturar está en app/crud/factura.py.
    """

    __tablename__ = "pedidos"
    __table_args__ = (
        UniqueConstraint("empresa_id", "numero", name="uq_pedidos_empresa_numero"),
        CheckConstraint(f"tipo IN {TIPOS}", name="ck_pedidos_tipo"),
        CheckConstraint(f"estado IN {ESTADOS}", name="ck_pedidos_estado"),
        CheckConstraint("costo_envio >= 0", name="ck_pedidos_costo_envio"),
        # Un domicilio sin dirección o sin teléfono no se puede entregar.
        CheckConstraint(
            "tipo = 'mostrador' OR (direccion_entrega IS NOT NULL AND telefono_contacto IS NOT NULL)",
            name="ck_pedidos_domicilio_entrega",
        ),
        CheckConstraint("tipo = 'domicilio' OR costo_envio = 0", name="ck_pedidos_envio_solo_domicilio"),
        # f015: los datos de la cancelación están si y solo si el pedido está cancelado.
        CheckConstraint(
            "(estado = 'cancelado') = (motivo_cancelacion IS NOT NULL AND cancelado_por IS NOT NULL "
            "AND cancelado_en IS NOT NULL)",
            name="ck_pedidos_cancelacion",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    empresa_id: Mapped[int] = mapped_column(ForeignKey("empresas.id", ondelete="CASCADE"), index=True)
    # Consecutivo por empresa: #1, #2… (no es el número de la factura).
    numero: Mapped[int] = mapped_column(Integer)
    tipo: Mapped[str] = mapped_column(String(10))
    estado: Mapped[str] = mapped_column(String(12), default="borrador", server_default="borrador")
    # Sin ondelete: un cliente con pedidos no se elimina (se desactiva).
    cliente_id: Mapped[int] = mapped_column(ForeignKey("clientes.id"), index=True)
    # Quién lo creó.
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"), index=True)
    direccion_entrega: Mapped[str | None] = mapped_column(String(200))
    telefono_contacto: Mapped[str | None] = mapped_column(String(20))
    costo_envio: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    notas: Mapped[str | None] = mapped_column(String(500))
    # f015: también quedan en el historial; aquí para mostrarlos en la lista sin pedir cada detalle.
    motivo_cancelacion: Mapped[str | None] = mapped_column(String(200))
    cancelado_por: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    cancelado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    cliente: Mapped[Cliente] = relationship(lazy="joined")
    usuario: Mapped[Usuario] = relationship(lazy="joined", foreign_keys=[usuario_id])
    cancelador: Mapped[Usuario | None] = relationship(lazy="joined", foreign_keys=[cancelado_por])
    items: Mapped[list["PedidoItem"]] = relationship(
        back_populates="pedido",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="PedidoItem.id",
    )
    historial: Mapped[list["PedidoHistorial"]] = relationship(
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="PedidoHistorial.id",
    )
    # f016: su comprobante, si ya se facturó (solo lectura desde aquí).
    factura: Mapped["Factura | None"] = relationship(  # noqa: F821
        primaryjoin="Pedido.id == foreign(Factura.pedido_id)", viewonly=True, uselist=False, lazy="selectin"
    )

    @property
    def subtotal(self) -> int:
        return sum(item.subtotal for item in self.items)

    @property
    def iva_total(self) -> int:
        return sum(item.iva for item in self.items)

    @property
    def total(self) -> int:
        return self.subtotal + self.iva_total + self.costo_envio


class PedidoItem(Base):
    """Un producto del pedido. El precio y el IVA se copian al agregarlo:
    si después cambia el producto, el pedido no cambia."""

    __tablename__ = "pedido_items"
    __table_args__ = (
        # Un producto va una sola vez por pedido (se suma la cantidad).
        UniqueConstraint("pedido_id", "product_id", name="uq_pedido_items_producto"),
        CheckConstraint("cantidad > 0", name="ck_pedido_items_cantidad"),
        CheckConstraint("precio_unitario >= 0", name="ck_pedido_items_precio"),
        CheckConstraint("iva_porcentaje BETWEEN 0 AND 100", name="ck_pedido_items_iva"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    pedido_id: Mapped[int] = mapped_column(ForeignKey("pedidos.id", ondelete="CASCADE"), index=True)
    # Sin ondelete: un producto que está en pedidos no se elimina (se desactiva).
    # Se revisa al confirmar la transacción (DEFERRED): al borrar una empresa, la
    # cascada borra sus productos antes que los ítems de sus pedidos.
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", deferrable=True, initially="DEFERRED"), index=True
    )
    cantidad: Mapped[int] = mapped_column(Integer)
    precio_unitario: Mapped[int] = mapped_column(Integer)
    iva_porcentaje: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    pedido: Mapped[Pedido] = relationship(back_populates="items")
    product: Mapped[Product] = relationship(lazy="joined")

    @property
    def subtotal(self) -> int:
        return self.precio_unitario * self.cantidad

    @property
    def iva(self) -> int:
        return iva_de(self.subtotal, self.iva_porcentaje)

    @property
    def total(self) -> int:
        return self.subtotal + self.iva


class PedidoHistorial(Base):
    """Cada cambio de estado del pedido, con quién y cuándo (también su creación)."""

    __tablename__ = "pedido_historial"
    __table_args__ = (CheckConstraint(f"estado_nuevo IN {ESTADOS}", name="ck_pedido_historial_estado"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    pedido_id: Mapped[int] = mapped_column(ForeignKey("pedidos.id", ondelete="CASCADE"), index=True)
    # None: el pedido se acaba de crear.
    estado_anterior: Mapped[str | None] = mapped_column(String(12))
    estado_nuevo: Mapped[str] = mapped_column(String(12))
    # DEFERRED por la misma razón: la cascada de la empresa borra sus usuarios antes que este historial.
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", deferrable=True, initially="DEFERRED"))
    # El motivo, cuando hace falta (ej. al cancelar, f015).
    nota: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    usuario: Mapped[Usuario] = relationship(lazy="joined")

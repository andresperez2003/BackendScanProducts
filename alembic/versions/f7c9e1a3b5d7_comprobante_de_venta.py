"""comprobante de venta, pagos y stock que sale al vender (f016, f017, f018)

Revision ID: f7c9e1a3b5d7
Revises: e6b8d0f2a4c5
Create Date: 2026-12-03 10:00:00.000000

- `empresas`: NIT, dirección y teléfono (opcionales; para facturar hacen falta NIT y dirección).
- `facturas`, `factura_items` y `pagos`: el comprobante de venta con su copia de la
  empresa, del cliente y de los productos, y sus pagos.
- `movimientos_inventario.factura_id`: las ventas (y después devoluciones y
  anulaciones) llevan su comprobante; entradas y ajustes no. Hasta hoy no hay
  ventas, así que los movimientos existentes cumplen la regla.

Downgrade: quita las tablas y las columnas (se pierden los comprobantes y los pagos).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f7c9e1a3b5d7'
down_revision: Union[str, Sequence[str], None] = 'e6b8d0f2a4c5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DIFERIDA = {"deferrable": True, "initially": "DEFERRED"}


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('empresas', sa.Column('nit', sa.String(length=20), nullable=True))
    op.add_column('empresas', sa.Column('direccion', sa.String(length=200), nullable=True))
    op.add_column('empresas', sa.Column('telefono', sa.String(length=20), nullable=True))

    op.create_table(
        'facturas',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('empresa_id', sa.Integer(), nullable=False),
        sa.Column('numero', sa.Integer(), nullable=False),
        sa.Column('pedido_id', sa.Integer(), nullable=False),
        sa.Column('cliente_id', sa.Integer(), nullable=False),
        sa.Column('usuario_id', sa.Integer(), nullable=False),
        sa.Column('empresa_nombre', sa.String(length=100), nullable=False),
        sa.Column('empresa_nit', sa.String(length=20), nullable=False),
        sa.Column('empresa_direccion', sa.String(length=200), nullable=False),
        sa.Column('empresa_telefono', sa.String(length=20), nullable=True),
        sa.Column('cliente_nombre', sa.String(length=100), nullable=False),
        sa.Column('cliente_tipo_documento', sa.String(length=3), nullable=False),
        sa.Column('cliente_numero_documento', sa.String(length=20), nullable=False),
        sa.Column('cliente_direccion', sa.String(length=200), nullable=True),
        sa.Column('cliente_telefono', sa.String(length=20), nullable=True),
        sa.Column('subtotal', sa.Integer(), nullable=False),
        sa.Column('iva_total', sa.Integer(), nullable=False),
        sa.Column('descuento_total', sa.Integer(), server_default='0', nullable=False),
        sa.Column('costo_envio', sa.Integer(), server_default='0', nullable=False),
        sa.Column('total', sa.Integer(), nullable=False),
        sa.Column('pagado', sa.Integer(), server_default='0', nullable=False),
        sa.Column('estado', sa.String(length=10), server_default='emitida', nullable=False),
        sa.Column('estado_pago', sa.String(length=10), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("estado IN ('emitida', 'anulada')", name='ck_facturas_estado'),
        sa.CheckConstraint("estado_pago IN ('pendiente', 'parcial', 'pagada')", name='ck_facturas_estado_pago'),
        sa.CheckConstraint('numero > 0', name='ck_facturas_numero'),
        sa.CheckConstraint(
            'subtotal >= 0 AND iva_total >= 0 AND descuento_total >= 0 AND costo_envio >= 0',
            name='ck_facturas_valores',
        ),
        sa.CheckConstraint('total = subtotal + iva_total + costo_envio - descuento_total', name='ck_facturas_total'),
        sa.CheckConstraint('pagado >= 0 AND pagado <= total', name='ck_facturas_pagado'),
        sa.CheckConstraint(
            "(estado_pago = 'pendiente') = (pagado = 0) AND (estado_pago = 'pagada') = (pagado = total)",
            name='ck_facturas_estado_pago_coherente',
        ),
        sa.ForeignKeyConstraint(['empresa_id'], ['empresas.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['pedido_id'], ['pedidos.id'], **DIFERIDA),
        sa.ForeignKeyConstraint(['cliente_id'], ['clientes.id'], **DIFERIDA),
        sa.ForeignKeyConstraint(['usuario_id'], ['usuarios.id'], **DIFERIDA),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('empresa_id', 'numero', name='uq_facturas_empresa_numero'),
        sa.UniqueConstraint('pedido_id', name='uq_facturas_pedido'),
    )
    op.create_index(op.f('ix_facturas_empresa_id'), 'facturas', ['empresa_id'])
    op.create_index(op.f('ix_facturas_cliente_id'), 'facturas', ['cliente_id'])
    op.create_index(op.f('ix_facturas_usuario_id'), 'facturas', ['usuario_id'])
    op.create_index(op.f('ix_facturas_created_at'), 'facturas', ['created_at'])

    op.create_table(
        'factura_items',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('factura_id', sa.Integer(), nullable=False),
        sa.Column('product_id', sa.Integer(), nullable=False),
        sa.Column('nombre', sa.String(length=100), nullable=False),
        sa.Column('unidad', sa.String(length=30), nullable=False),
        sa.Column('cantidad', sa.Integer(), nullable=False),
        sa.Column('precio_unitario', sa.Integer(), nullable=False),
        sa.Column('iva_porcentaje', sa.Integer(), nullable=False),
        sa.Column('subtotal', sa.Integer(), nullable=False),
        sa.Column('iva', sa.Integer(), nullable=False),
        sa.Column('total', sa.Integer(), nullable=False),
        sa.CheckConstraint('cantidad > 0', name='ck_factura_items_cantidad'),
        sa.CheckConstraint('precio_unitario >= 0', name='ck_factura_items_precio'),
        sa.CheckConstraint('iva_porcentaje BETWEEN 0 AND 100', name='ck_factura_items_iva_porcentaje'),
        sa.CheckConstraint('subtotal = precio_unitario * cantidad', name='ck_factura_items_subtotal'),
        sa.CheckConstraint('total = subtotal + iva', name='ck_factura_items_total'),
        sa.ForeignKeyConstraint(['factura_id'], ['facturas.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['product_id'], ['products.id'], **DIFERIDA),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_factura_items_factura_id'), 'factura_items', ['factura_id'])
    op.create_index(op.f('ix_factura_items_product_id'), 'factura_items', ['product_id'])

    op.create_table(
        'pagos',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('empresa_id', sa.Integer(), nullable=False),
        sa.Column('factura_id', sa.Integer(), nullable=False),
        sa.Column('metodo', sa.String(length=13), nullable=False),
        sa.Column('monto', sa.Integer(), nullable=False),
        sa.Column('recibido', sa.Integer(), nullable=True),
        sa.Column('cambio', sa.Integer(), nullable=True),
        sa.Column('referencia', sa.String(length=50), nullable=True),
        sa.Column('usuario_id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("metodo IN ('efectivo', 'tarjeta', 'transferencia')", name='ck_pagos_metodo'),
        sa.CheckConstraint('monto > 0', name='ck_pagos_monto'),
        sa.CheckConstraint(
            "(metodo = 'efectivo') = (recibido IS NOT NULL AND cambio IS NOT NULL)", name='ck_pagos_efectivo'
        ),
        sa.CheckConstraint(
            'recibido IS NULL OR (recibido >= monto AND cambio = recibido - monto)', name='ck_pagos_cambio'
        ),
        sa.ForeignKeyConstraint(['empresa_id'], ['empresas.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['factura_id'], ['facturas.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['usuario_id'], ['usuarios.id'], **DIFERIDA),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_pagos_empresa_id'), 'pagos', ['empresa_id'])
    op.create_index(op.f('ix_pagos_factura_id'), 'pagos', ['factura_id'])
    op.create_index(op.f('ix_pagos_usuario_id'), 'pagos', ['usuario_id'])

    op.add_column('movimientos_inventario', sa.Column('factura_id', sa.Integer(), nullable=True))
    op.create_foreign_key(
        'movimientos_inventario_factura_id_fkey', 'movimientos_inventario', 'facturas',
        ['factura_id'], ['id'], **DIFERIDA,
    )
    op.create_index(op.f('ix_movimientos_inventario_factura_id'), 'movimientos_inventario', ['factura_id'])
    op.create_check_constraint(
        'ck_movimientos_factura', 'movimientos_inventario',
        "(tipo IN ('venta', 'devolucion', 'anulacion')) = (factura_id IS NOT NULL)",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('ck_movimientos_factura', 'movimientos_inventario', type_='check')
    # Sin comprobantes, las ventas quedan como ajustes (la regla de f012 sigue: suma = stock).
    op.execute(
        "UPDATE movimientos_inventario SET tipo = 'ajuste', "
        "nota = LEFT(COALESCE(nota || ' · ', '') || 'Venta (al revertir f016)', 200) "
        "WHERE tipo IN ('venta', 'devolucion', 'anulacion')"
    )
    op.drop_index(op.f('ix_movimientos_inventario_factura_id'), table_name='movimientos_inventario')
    op.drop_constraint('movimientos_inventario_factura_id_fkey', 'movimientos_inventario', type_='foreignkey')
    op.drop_column('movimientos_inventario', 'factura_id')

    op.drop_table('pagos')
    op.drop_table('factura_items')
    op.drop_table('facturas')

    op.drop_column('empresas', 'telefono')
    op.drop_column('empresas', 'direccion')
    op.drop_column('empresas', 'nit')

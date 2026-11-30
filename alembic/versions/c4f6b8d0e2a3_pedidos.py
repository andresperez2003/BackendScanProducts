"""pedidos de mostrador y a domicilio (f014)

Revision ID: c4f6b8d0e2a3
Revises: b3e5a7c9d1f2
Create Date: 2026-11-29 18:00:00.000000

Crea `pedidos`, `pedido_items` (precio e IVA copiados al agregar el producto)
y `pedido_historial` (cada cambio de estado).

Downgrade: borra las tres tablas con todos los pedidos.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c4f6b8d0e2a3'
down_revision: Union[str, Sequence[str], None] = 'b3e5a7c9d1f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ESTADOS = "('borrador', 'confirmado', 'en_camino', 'entregado', 'facturado', 'cancelado')"


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'pedidos',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('empresa_id', sa.Integer(), nullable=False),
        sa.Column('numero', sa.Integer(), nullable=False),
        sa.Column('tipo', sa.String(length=10), nullable=False),
        sa.Column('estado', sa.String(length=12), server_default='borrador', nullable=False),
        sa.Column('cliente_id', sa.Integer(), nullable=False),
        sa.Column('usuario_id', sa.Integer(), nullable=False),
        sa.Column('direccion_entrega', sa.String(length=200), nullable=True),
        sa.Column('telefono_contacto', sa.String(length=20), nullable=True),
        sa.Column('costo_envio', sa.Integer(), server_default='0', nullable=False),
        sa.Column('notas', sa.String(length=500), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("tipo IN ('mostrador', 'domicilio')", name='ck_pedidos_tipo'),
        sa.CheckConstraint(f"estado IN {ESTADOS}", name='ck_pedidos_estado'),
        sa.CheckConstraint('costo_envio >= 0', name='ck_pedidos_costo_envio'),
        sa.CheckConstraint(
            "tipo = 'mostrador' OR (direccion_entrega IS NOT NULL AND telefono_contacto IS NOT NULL)",
            name='ck_pedidos_domicilio_entrega',
        ),
        sa.CheckConstraint("tipo = 'domicilio' OR costo_envio = 0", name='ck_pedidos_envio_solo_domicilio'),
        sa.ForeignKeyConstraint(['empresa_id'], ['empresas.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['cliente_id'], ['clientes.id']),
        sa.ForeignKeyConstraint(['usuario_id'], ['usuarios.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('empresa_id', 'numero', name='uq_pedidos_empresa_numero'),
    )
    op.create_index(op.f('ix_pedidos_empresa_id'), 'pedidos', ['empresa_id'])
    op.create_index(op.f('ix_pedidos_cliente_id'), 'pedidos', ['cliente_id'])
    op.create_index(op.f('ix_pedidos_usuario_id'), 'pedidos', ['usuario_id'])
    op.create_index(op.f('ix_pedidos_created_at'), 'pedidos', ['created_at'])

    op.create_table(
        'pedido_items',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('pedido_id', sa.Integer(), nullable=False),
        sa.Column('product_id', sa.Integer(), nullable=False),
        sa.Column('cantidad', sa.Integer(), nullable=False),
        sa.Column('precio_unitario', sa.Integer(), nullable=False),
        sa.Column('iva_porcentaje', sa.Integer(), server_default='0', nullable=False),
        sa.CheckConstraint('cantidad > 0', name='ck_pedido_items_cantidad'),
        sa.CheckConstraint('precio_unitario >= 0', name='ck_pedido_items_precio'),
        sa.CheckConstraint('iva_porcentaje BETWEEN 0 AND 100', name='ck_pedido_items_iva'),
        sa.ForeignKeyConstraint(['pedido_id'], ['pedidos.id'], ondelete='CASCADE'),
        # DEFERRED: al borrar una empresa, la cascada borra sus productos antes que estos ítems.
        sa.ForeignKeyConstraint(['product_id'], ['products.id'], deferrable=True, initially='DEFERRED'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('pedido_id', 'product_id', name='uq_pedido_items_producto'),
    )
    op.create_index(op.f('ix_pedido_items_pedido_id'), 'pedido_items', ['pedido_id'])
    op.create_index(op.f('ix_pedido_items_product_id'), 'pedido_items', ['product_id'])

    op.create_table(
        'pedido_historial',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('pedido_id', sa.Integer(), nullable=False),
        sa.Column('estado_anterior', sa.String(length=12), nullable=True),
        sa.Column('estado_nuevo', sa.String(length=12), nullable=False),
        sa.Column('usuario_id', sa.Integer(), nullable=False),
        sa.Column('nota', sa.String(length=200), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint(f"estado_nuevo IN {ESTADOS}", name='ck_pedido_historial_estado'),
        sa.ForeignKeyConstraint(['pedido_id'], ['pedidos.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['usuario_id'], ['usuarios.id'], deferrable=True, initially='DEFERRED'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_pedido_historial_pedido_id'), 'pedido_historial', ['pedido_id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_pedido_historial_pedido_id'), table_name='pedido_historial')
    op.drop_table('pedido_historial')
    op.drop_index(op.f('ix_pedido_items_product_id'), table_name='pedido_items')
    op.drop_index(op.f('ix_pedido_items_pedido_id'), table_name='pedido_items')
    op.drop_table('pedido_items')
    op.drop_index(op.f('ix_pedidos_created_at'), table_name='pedidos')
    op.drop_index(op.f('ix_pedidos_usuario_id'), table_name='pedidos')
    op.drop_index(op.f('ix_pedidos_cliente_id'), table_name='pedidos')
    op.drop_index(op.f('ix_pedidos_empresa_id'), table_name='pedidos')
    op.drop_table('pedidos')

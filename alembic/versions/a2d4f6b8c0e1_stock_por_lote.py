"""stock por lote y movimientos de inventario (f012)

Revision ID: a2d4f6b8c0e1
Revises: f1c3a5e7b9d2
Create Date: 2026-11-29 10:00:00.000000

trackings vuelve a tener cantidad (`quantity`, se quitó el 8 oct 2026), y cada
cambio queda en `movimientos_inventario`. Los lotes que ya existen quedan en 0
y sin movimientos (la suma de sus movimientos, 0, es igual a su cantidad): hay
que cargarles las unidades con un ajuste.

Downgrade: quita la tabla y la columna; se pierden las cantidades y el historial.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a2d4f6b8c0e1'
down_revision: Union[str, Sequence[str], None] = 'f1c3a5e7b9d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('trackings', sa.Column('quantity', sa.Integer(), server_default='0', nullable=False))
    op.create_check_constraint('ck_trackings_quantity', 'trackings', 'quantity >= 0')

    op.create_table(
        'movimientos_inventario',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('empresa_id', sa.Integer(), nullable=False),
        sa.Column('tracking_id', sa.Integer(), nullable=False),
        sa.Column('tipo', sa.String(length=12), nullable=False),
        sa.Column('cantidad', sa.Integer(), nullable=False),
        sa.Column('saldo', sa.Integer(), nullable=False),
        sa.Column('usuario_id', sa.Integer(), nullable=False),
        sa.Column('nota', sa.String(length=200), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint(
            "tipo IN ('entrada', 'venta', 'ajuste', 'devolucion', 'anulacion')", name='ck_movimientos_tipo'
        ),
        sa.CheckConstraint('saldo >= 0', name='ck_movimientos_saldo'),
        sa.CheckConstraint("cantidad <> 0 OR tipo = 'entrada'", name='ck_movimientos_cantidad'),
        sa.ForeignKeyConstraint(['empresa_id'], ['empresas.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['tracking_id'], ['trackings.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['usuario_id'], ['usuarios.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_movimientos_inventario_empresa_id'), 'movimientos_inventario', ['empresa_id'])
    op.create_index(op.f('ix_movimientos_inventario_tracking_id'), 'movimientos_inventario', ['tracking_id'])
    op.create_index(op.f('ix_movimientos_inventario_usuario_id'), 'movimientos_inventario', ['usuario_id'])
    op.create_index(op.f('ix_movimientos_inventario_created_at'), 'movimientos_inventario', ['created_at'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_movimientos_inventario_created_at'), table_name='movimientos_inventario')
    op.drop_index(op.f('ix_movimientos_inventario_usuario_id'), table_name='movimientos_inventario')
    op.drop_index(op.f('ix_movimientos_inventario_tracking_id'), table_name='movimientos_inventario')
    op.drop_index(op.f('ix_movimientos_inventario_empresa_id'), table_name='movimientos_inventario')
    op.drop_table('movimientos_inventario')
    op.drop_constraint('ck_trackings_quantity', 'trackings', type_='check')
    op.drop_column('trackings', 'quantity')

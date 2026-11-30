"""cancelar pedido (f015)

Revision ID: d5a7c9e1f3b4
Revises: c4f6b8d0e2a3
Create Date: 2026-11-30 10:00:00.000000

Agrega a `pedidos` el motivo, quién y cuándo se canceló. También quedan en
el historial; aquí están para mostrarlos en la lista. La base exige que estén
llenos si y solo si el pedido está cancelado (hasta hoy ninguno lo está).

Downgrade: quita las columnas (el historial conserva el motivo en `nota`).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd5a7c9e1f3b4'
down_revision: Union[str, Sequence[str], None] = 'c4f6b8d0e2a3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('pedidos', sa.Column('motivo_cancelacion', sa.String(length=200), nullable=True))
    op.add_column('pedidos', sa.Column('cancelado_por', sa.Integer(), nullable=True))
    op.add_column('pedidos', sa.Column('cancelado_en', sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key('pedidos_cancelado_por_fkey', 'pedidos', 'usuarios', ['cancelado_por'], ['id'])
    op.create_check_constraint(
        'ck_pedidos_cancelacion', 'pedidos',
        "(estado = 'cancelado') = (motivo_cancelacion IS NOT NULL AND cancelado_por IS NOT NULL "
        "AND cancelado_en IS NOT NULL)",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('ck_pedidos_cancelacion', 'pedidos', type_='check')
    op.drop_constraint('pedidos_cancelado_por_fkey', 'pedidos', type_='foreignkey')
    op.drop_column('pedidos', 'cancelado_en')
    op.drop_column('pedidos', 'cancelado_por')
    op.drop_column('pedidos', 'motivo_cancelacion')

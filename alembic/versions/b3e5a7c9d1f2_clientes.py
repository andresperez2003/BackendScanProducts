"""clientes por empresa (f013)

Revision ID: b3e5a7c9d1f2
Revises: a2d4f6b8c0e1
Create Date: 2026-11-29 14:00:00.000000

Crea la tabla `clientes` y le da a cada empresa existente su cliente
"Consumidor final" (CC 222222222222, el documento que usa la DIAN).

Downgrade: borra la tabla con todos los clientes.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b3e5a7c9d1f2'
down_revision: Union[str, Sequence[str], None] = 'a2d4f6b8c0e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'clientes',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('empresa_id', sa.Integer(), nullable=False),
        sa.Column('tipo_documento', sa.String(length=3), nullable=False),
        sa.Column('numero_documento', sa.String(length=20), nullable=False),
        sa.Column('nombre', sa.String(length=100), nullable=False),
        sa.Column('telefono', sa.String(length=20), nullable=True),
        sa.Column('correo', sa.String(length=254), nullable=True),
        sa.Column('direccion', sa.String(length=200), nullable=True),
        sa.Column('es_consumidor_final', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('activo', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("tipo_documento IN ('CC', 'NIT', 'CE', 'PAS')", name='ck_clientes_tipo_documento'),
        sa.ForeignKeyConstraint(['empresa_id'], ['empresas.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('empresa_id', 'numero_documento', name='uq_clientes_empresa_documento'),
    )
    op.create_index(op.f('ix_clientes_empresa_id'), 'clientes', ['empresa_id'])
    op.create_index(
        'uq_clientes_consumidor_final', 'clientes', ['empresa_id'],
        unique=True, postgresql_where=sa.text('es_consumidor_final'),
    )
    op.execute(
        "INSERT INTO clientes (empresa_id, tipo_documento, numero_documento, nombre, es_consumidor_final) "
        "SELECT id, 'CC', '222222222222', 'Consumidor final', true FROM empresas"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('uq_clientes_consumidor_final', table_name='clientes')
    op.drop_index(op.f('ix_clientes_empresa_id'), table_name='clientes')
    op.drop_table('clientes')

"""precios del producto e IVA por empresa (f011)

Revision ID: f1c3a5e7b9d2
Revises: e4b7a1c9d2f0
Create Date: 2026-11-28 22:00:00.000000

products: precio de venta (pesos enteros, sin IVA), código de barras único
por empresa, SKU, costo, activo y si cobra IVA. Los productos que ya existen
quedan con precio 0 ("sin precio") y activos: hay que completarles el precio.

empresas: IVA desactivado por defecto, porcentaje y si se cobra a todos.

Downgrade: quita las columnas; se pierden precios, códigos y la configuración del IVA.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f1c3a5e7b9d2'
down_revision: Union[str, Sequence[str], None] = 'e4b7a1c9d2f0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('products', sa.Column('price', sa.Integer(), server_default='0', nullable=False))
    op.add_column('products', sa.Column('barcode', sa.String(length=50), nullable=True))
    op.add_column('products', sa.Column('sku', sa.String(length=50), nullable=True))
    op.add_column('products', sa.Column('cost', sa.Integer(), nullable=True))
    op.add_column('products', sa.Column('active', sa.Boolean(), server_default='true', nullable=False))
    op.add_column('products', sa.Column('aplica_iva', sa.Boolean(), server_default='true', nullable=False))
    op.create_unique_constraint('uq_products_empresa_barcode', 'products', ['empresa_id', 'barcode'])
    op.create_check_constraint('ck_products_price', 'products', 'price >= 0')
    op.create_check_constraint('ck_products_cost', 'products', 'cost IS NULL OR cost >= 0')

    op.add_column('empresas', sa.Column('iva_activo', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('empresas', sa.Column('iva_porcentaje', sa.Integer(), nullable=True))
    op.add_column('empresas', sa.Column('iva_todos', sa.Boolean(), server_default='true', nullable=False))
    op.create_check_constraint(
        'ck_empresas_iva_porcentaje', 'empresas',
        'iva_porcentaje IS NULL OR iva_porcentaje BETWEEN 0 AND 100',
    )
    op.create_check_constraint(
        'ck_empresas_iva_activo', 'empresas', 'NOT iva_activo OR iva_porcentaje IS NOT NULL'
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('ck_empresas_iva_activo', 'empresas', type_='check')
    op.drop_constraint('ck_empresas_iva_porcentaje', 'empresas', type_='check')
    op.drop_column('empresas', 'iva_todos')
    op.drop_column('empresas', 'iva_porcentaje')
    op.drop_column('empresas', 'iva_activo')

    op.drop_constraint('ck_products_cost', 'products', type_='check')
    op.drop_constraint('ck_products_price', 'products', type_='check')
    op.drop_constraint('uq_products_empresa_barcode', 'products', type_='unique')
    op.drop_column('products', 'aplica_iva')
    op.drop_column('products', 'active')
    op.drop_column('products', 'cost')
    op.drop_column('products', 'sku')
    op.drop_column('products', 'barcode')
    op.drop_column('products', 'price')

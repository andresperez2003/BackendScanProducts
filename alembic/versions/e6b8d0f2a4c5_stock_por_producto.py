"""stock por producto, seguimientos aparte (f031)

Revision ID: e6b8d0f2a4c5
Revises: d5a7c9e1f3b4
Create Date: 2026-12-02 10:00:00.000000

El stock para vender pasa del lote (f012) al producto, y los seguimientos
quedan solo para los vencimientos:

- `products.stock` se llena con la suma actual de sus lotes: nadie pierde unidades.
- Los movimientos apuntan al producto en vez de al lote. El lote del que venían
  queda escrito en la nota ("Lote L-45") y el saldo se recalcula por producto,
  en orden, así la suma de los movimientos sigue siendo igual al stock.
- `trackings.quantity` pasa a ser la **cantidad recibida** (informativa): la de su
  movimiento de entrada. Los lotes de antes de f012 (sin entrada) conservan la suya.

Downgrade: el stock vuelve a los lotes con su cantidad recibida (cada lote queda
con una sola entrada) y se pierde el historial de movimientos y el stock del producto.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e6b8d0f2a4c5'
down_revision: Union[str, Sequence[str], None] = 'd5a7c9e1f3b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('products', sa.Column('stock', sa.Integer(), server_default='0', nullable=False))
    op.create_check_constraint('ck_products_stock', 'products', 'stock >= 0')
    op.execute(
        "UPDATE products p SET stock = s.total "
        "FROM (SELECT product_id, SUM(quantity) AS total FROM trackings GROUP BY product_id) s "
        "WHERE s.product_id = p.id"
    )

    op.add_column('movimientos_inventario', sa.Column('product_id', sa.Integer(), nullable=True))
    op.execute(
        "UPDATE movimientos_inventario m SET product_id = t.product_id, "
        "nota = LEFT(CASE WHEN m.nota IS NULL THEN 'Lote ' || t.batch "
        "ELSE m.nota || ' · Lote ' || t.batch END, 200) "
        "FROM trackings t WHERE t.id = m.tracking_id"
    )
    # Saldo por producto: el acumulado de sus movimientos, del más viejo al más nuevo.
    op.execute(
        "UPDATE movimientos_inventario m SET saldo = s.saldo FROM ("
        "  SELECT id, SUM(cantidad) OVER (PARTITION BY product_id ORDER BY created_at, id) AS saldo"
        "  FROM movimientos_inventario"
        ") s WHERE s.id = m.id"
    )
    # La cantidad del lote pasa a ser la que se recibió (su entrada).
    op.execute(
        "UPDATE trackings t SET quantity = m.cantidad FROM movimientos_inventario m "
        "WHERE m.tracking_id = t.id AND m.tipo = 'entrada'"
    )

    op.alter_column('movimientos_inventario', 'product_id', nullable=False)
    op.create_foreign_key(
        'movimientos_inventario_product_id_fkey', 'movimientos_inventario', 'products',
        ['product_id'], ['id'], ondelete='CASCADE',
    )
    op.create_index(op.f('ix_movimientos_inventario_product_id'), 'movimientos_inventario', ['product_id'])
    op.drop_index(op.f('ix_movimientos_inventario_tracking_id'), table_name='movimientos_inventario')
    op.drop_constraint('movimientos_inventario_tracking_id_fkey', 'movimientos_inventario', type_='foreignkey')
    op.drop_column('movimientos_inventario', 'tracking_id')


def downgrade() -> None:
    """Downgrade schema."""
    # Los movimientos por producto no se pueden repartir entre lotes: se borran y
    # cada lote vuelve con una entrada igual a su cantidad recibida, a nombre de
    # un administrador de la empresa (toda empresa tiene uno desde f010).
    op.execute("DELETE FROM movimientos_inventario")
    op.drop_index(op.f('ix_movimientos_inventario_product_id'), table_name='movimientos_inventario')
    op.drop_constraint('movimientos_inventario_product_id_fkey', 'movimientos_inventario', type_='foreignkey')
    op.drop_column('movimientos_inventario', 'product_id')

    op.add_column('movimientos_inventario', sa.Column('tracking_id', sa.Integer(), nullable=True))
    op.execute(
        "INSERT INTO movimientos_inventario (empresa_id, tracking_id, tipo, cantidad, saldo, usuario_id, nota) "
        "SELECT t.empresa_id, t.id, 'entrada', t.quantity, t.quantity, "
        "  (SELECT MIN(u.id) FROM usuarios u WHERE u.empresa_id = t.empresa_id AND u.rol = 'admin'), "
        "  'Cantidad recibida (al revertir f031)' "
        "FROM trackings t"
    )
    op.alter_column('movimientos_inventario', 'tracking_id', nullable=False)
    op.create_foreign_key(
        'movimientos_inventario_tracking_id_fkey', 'movimientos_inventario', 'trackings',
        ['tracking_id'], ['id'], ondelete='CASCADE',
    )
    op.create_index(op.f('ix_movimientos_inventario_tracking_id'), 'movimientos_inventario', ['tracking_id'])

    op.drop_constraint('ck_products_stock', 'products', type_='check')
    op.drop_column('products', 'stock')

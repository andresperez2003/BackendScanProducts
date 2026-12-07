"""recuperar contraseña (f032)

Revision ID: a8d0f2b4c6e8
Revises: f7c9e1a3b5d7
Create Date: 2026-12-06 10:00:00.000000

- `usuarios.correo`: a donde llega el enlace. Queda vacío en los usuarios que
  ya existen; la app se lo pide a cada administrador al entrar (el correo es
  obligatorio para los administradores, pero eso lo exige la app, no la base).
- `recuperaciones_contrasena`: los enlaces pedidos, con el hash del token.

Downgrade: quita la tabla y la columna (se pierden los correos).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a8d0f2b4c6e8'
down_revision: Union[str, Sequence[str], None] = 'f7c9e1a3b5d7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('usuarios', sa.Column('correo', sa.String(length=254), nullable=True))
    op.create_index(op.f('ix_usuarios_correo'), 'usuarios', ['correo'], unique=False)

    op.create_table(
        'recuperaciones_contrasena',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('usuario_id', sa.Integer(), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('expira_en', sa.DateTime(timezone=True), nullable=False),
        sa.Column('usado_en', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['usuario_id'], ['usuarios.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token_hash'),
    )
    op.create_index(
        op.f('ix_recuperaciones_contrasena_usuario_id'), 'recuperaciones_contrasena', ['usuario_id'], unique=False
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_recuperaciones_contrasena_usuario_id'), table_name='recuperaciones_contrasena')
    op.drop_table('recuperaciones_contrasena')
    op.drop_index(op.f('ix_usuarios_correo'), table_name='usuarios')
    op.drop_column('usuarios', 'correo')

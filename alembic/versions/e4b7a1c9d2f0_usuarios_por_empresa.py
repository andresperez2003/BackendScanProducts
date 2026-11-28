"""usuarios por empresa (f010)

Revision ID: e4b7a1c9d2f0
Revises: d8a2c5e91f37
Create Date: 2026-11-28 20:00:00.000000

Cada empresa pasa a tener usuarios con rol (admin o cajero). El usuario y la
contraseña de cada empresa existente se convierten en su primer administrador,
así sigue entrando igual que antes. Después se quitan esas columnas de empresas.

Downgrade: devuelve a cada empresa el usuario y la contraseña de su primer
administrador. Los demás usuarios (y sus roles) se pierden.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e4b7a1c9d2f0'
down_revision: Union[str, Sequence[str], None] = 'd8a2c5e91f37'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'usuarios',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('empresa_id', sa.Integer(), nullable=False),
        sa.Column('nombre', sa.String(length=100), nullable=False),
        sa.Column('usuario', sa.String(length=50), nullable=False),
        sa.Column('contrasena', sa.String(length=255), nullable=False),
        sa.Column('rol', sa.String(length=10), nullable=False),
        sa.Column('activo', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('version_token', sa.Integer(), server_default='0', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("rol IN ('admin', 'cajero')", name='ck_usuarios_rol'),
        sa.ForeignKeyConstraint(['empresa_id'], ['empresas.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('usuario'),
    )
    op.create_index(op.f('ix_usuarios_empresa_id'), 'usuarios', ['empresa_id'], unique=False)

    # La cuenta de cada empresa pasa a ser su primer administrador. El nombre de
    # la persona empieza siendo su usuario. Los intentos de login (bloqueos) no
    # cambian: siguen guardados por nombre de usuario.
    op.execute(
        """
        INSERT INTO usuarios (empresa_id, nombre, usuario, contrasena, rol, version_token)
        SELECT id, usuario, usuario, contrasena, 'admin', version_token
        FROM empresas
        ORDER BY id
        """
    )

    # Al quitar la columna, PostgreSQL quita también su restricción UNIQUE.
    op.drop_column('empresas', 'usuario')
    op.drop_column('empresas', 'contrasena')
    op.drop_column('empresas', 'version_token')


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column('empresas', sa.Column('usuario', sa.String(length=50), nullable=True))
    op.add_column('empresas', sa.Column('contrasena', sa.String(length=255), nullable=True))
    op.add_column('empresas', sa.Column('version_token', sa.Integer(), server_default='0', nullable=False))
    op.execute(
        """
        UPDATE empresas e
        SET usuario = u.usuario, contrasena = u.contrasena, version_token = u.version_token
        FROM (
            SELECT DISTINCT ON (empresa_id) empresa_id, usuario, contrasena, version_token
            FROM usuarios
            WHERE rol = 'admin'
            ORDER BY empresa_id, id
        ) u
        WHERE u.empresa_id = e.id
        """
    )
    # No debería pasar (siempre queda un administrador), pero sin esto el NOT NULL fallaría.
    # La contraseña '!' no es un hash válido: esa empresa no puede entrar hasta restablecerla.
    op.execute("UPDATE empresas SET usuario = 'empresa_' || id, contrasena = '!' WHERE usuario IS NULL")
    op.alter_column('empresas', 'usuario', nullable=False)
    op.alter_column('empresas', 'contrasena', nullable=False)
    op.create_unique_constraint('empresas_usuario_key', 'empresas', ['usuario'])

    op.drop_index(op.f('ix_usuarios_empresa_id'), table_name='usuarios')
    op.drop_table('usuarios')

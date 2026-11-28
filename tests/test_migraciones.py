"""p015 · Migración de empresas a usuarios (f010), con Alembic sobre una base aparte.

Crea la base "scanproducts_migraciones", la lleva hasta antes de f010, mete
empresas como estaban en el MVP y comprueba la subida y la bajada.
"""

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from app.config import get_settings
from app.security import hashear_contrasena, verificar_contrasena

MIG_DB = "scanproducts_migraciones"
ANTES_DE_F010 = "d8a2c5e91f37"
F010 = "e4b7a1c9d2f0"


def _url(nombre_db: str) -> str:
    return get_settings().model_copy(update={"postgres_db": nombre_db}).database_url


@pytest.fixture
def alembic_cfg(monkeypatch):
    """Base vacía y una configuración de Alembic que apunta a ella."""
    admin = create_engine(_url("postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{MIG_DB}" WITH (FORCE)'))
        conn.execute(text(f'CREATE DATABASE "{MIG_DB}"'))

    # alembic/env.py toma la URL de get_settings(): se cambia la base y se limpia el caché.
    monkeypatch.setenv("POSTGRES_DB", MIG_DB)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    get_settings.cache_clear()
    cfg = Config("alembic.ini")
    engine = create_engine(_url(MIG_DB))
    yield cfg, engine

    engine.dispose()
    monkeypatch.undo()
    get_settings.cache_clear()
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{MIG_DB}" WITH (FORCE)'))
    admin.dispose()


def _empresas_del_mvp(engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO empresas (nombre, usuario, contrasena, version_token) VALUES "
                "('Acme', 'acme', :h1, 3), ('Molino', 'molino', :h2, 0)"
            ),
            {"h1": hashear_contrasena("clave-acme-1"), "h2": hashear_contrasena("clave-molino-1")},
        )


def test_subir_convierte_cada_empresa_en_su_administrador(alembic_cfg):
    cfg, engine = alembic_cfg
    command.upgrade(cfg, ANTES_DE_F010)
    _empresas_del_mvp(engine)

    command.upgrade(cfg, F010)

    with engine.connect() as conn:
        filas = conn.execute(
            text(
                "SELECT e.nombre, u.usuario, u.nombre, u.rol, u.activo, u.version_token, u.contrasena "
                "FROM usuarios u JOIN empresas e ON e.id = u.empresa_id ORDER BY u.id"
            )
        ).all()
    assert [f[:6] for f in filas] == [
        ("Acme", "acme", "acme", "admin", True, 3),
        ("Molino", "molino", "molino", "admin", True, 0),
    ]
    # La misma contraseña de siempre sigue sirviendo.
    assert verificar_contrasena("clave-acme-1", filas[0][6])
    columnas = {c["name"] for c in inspect(engine).get_columns("empresas")}
    assert not {"usuario", "contrasena", "version_token"} & columnas


def test_el_usuario_sigue_siendo_unico(alembic_cfg):
    cfg, engine = alembic_cfg
    command.upgrade(cfg, ANTES_DE_F010)
    _empresas_del_mvp(engine)
    command.upgrade(cfg, F010)

    with engine.begin() as conn:
        empresa_id = conn.scalar(text("SELECT id FROM empresas WHERE nombre = 'Molino'"))
        with pytest.raises(Exception, match="usuarios_usuario_key"):
            conn.execute(
                text(
                    "INSERT INTO usuarios (empresa_id, nombre, usuario, contrasena, rol) "
                    "VALUES (:e, 'x', 'acme', 'x', 'cajero')"
                ),
                {"e": empresa_id},
            )


def test_bajar_devuelve_el_usuario_del_primer_administrador(alembic_cfg):
    cfg, engine = alembic_cfg
    command.upgrade(cfg, ANTES_DE_F010)
    _empresas_del_mvp(engine)
    command.upgrade(cfg, F010)
    with engine.begin() as conn:
        acme = conn.scalar(text("SELECT id FROM empresas WHERE nombre = 'Acme'"))
        # Un cajero, que al bajar se pierde.
        conn.execute(
            text("INSERT INTO usuarios (empresa_id, nombre, usuario, contrasena, rol) VALUES (:e, 'C', 'caja', 'x', 'cajero')"),
            {"e": acme},
        )

    command.downgrade(cfg, ANTES_DE_F010)

    with engine.connect() as conn:
        filas = conn.execute(text("SELECT nombre, usuario, version_token, contrasena FROM empresas ORDER BY id")).all()
        assert not inspect(conn).has_table("usuarios")
    assert [f[:3] for f in filas] == [("Acme", "acme", 3), ("Molino", "molino", 0)]
    assert verificar_contrasena("clave-acme-1", filas[0][3])


def test_subir_y_bajar_sin_empresas(alembic_cfg):
    cfg, engine = alembic_cfg
    command.upgrade(cfg, "head")
    command.downgrade(cfg, ANTES_DE_F010)
    command.upgrade(cfg, "head")

    assert inspect(engine).has_table("usuarios")

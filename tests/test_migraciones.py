"""p015 · Migraciones con Alembic sobre una base aparte.

Crea la base "scanproducts_migraciones", la lleva hasta antes de cada cambio,
mete datos como estaban entonces y comprueba la subida y la bajada:
empresas a usuarios (f010), precios e IVA (f011), stock por lote (f012), clientes (f013), pedidos (f014), cancelar pedidos (f015), stock por producto (f031), comprobante de venta (f016–f018) y recuperar contraseña (f032).
"""

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text

import app.models  # noqa: F401  (registra todos los modelos en Base.metadata)
from app.config import get_settings
from app.database import Base
from app.security import hashear_contrasena, verificar_contrasena

MIG_DB = "scanproducts_migraciones"
ANTES_DE_F010 = "d8a2c5e91f37"
F010 = "e4b7a1c9d2f0"
F011 = "f1c3a5e7b9d2"
F012 = "a2d4f6b8c0e1"
F013 = "b3e5a7c9d1f2"
F014 = "c4f6b8d0e2a3"
F015 = "d5a7c9e1f3b4"
F031 = "e6b8d0f2a4c5"
F016 = "f7c9e1a3b5d7"
F032 = "a8d0f2b4c6e8"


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


# --- f011: precios del producto e IVA ---


def _producto_de_antes(engine) -> None:
    with engine.begin() as conn:
        empresa = conn.scalar(text("SELECT id FROM empresas WHERE nombre = 'Acme'"))
        proveedor = conn.scalar(
            text("INSERT INTO suppliers (name, empresa_id) VALUES ('P', :e) RETURNING id"),
            {"e": empresa},
        )
        conn.execute(
            text(
                "INSERT INTO products (name, unit, supplier_id, empresa_id) "
                "VALUES ('Leche', 'l', :s, :e), ('Queso', 'kg', :s, :e)"
            ),
            {"s": proveedor, "e": empresa},
        )


def test_subir_f011_deja_los_productos_sin_precio_y_activos(alembic_cfg):
    cfg, engine = alembic_cfg
    command.upgrade(cfg, ANTES_DE_F010)
    _empresas_del_mvp(engine)
    command.upgrade(cfg, F010)
    _producto_de_antes(engine)

    command.upgrade(cfg, F011)

    with engine.connect() as conn:
        productos = conn.execute(
            text("SELECT price, barcode, sku, cost, active, aplica_iva FROM products ORDER BY id")
        ).all()
        empresas = conn.execute(
            text("SELECT iva_activo, iva_porcentaje, iva_todos FROM empresas ORDER BY id")
        ).all()
    assert productos == [(0, None, None, None, True, True)] * 2
    assert empresas == [(False, None, True)] * 2


def test_f011_codigo_unico_por_empresa_en_la_base(alembic_cfg):
    cfg, engine = alembic_cfg
    command.upgrade(cfg, ANTES_DE_F010)
    _empresas_del_mvp(engine)
    command.upgrade(cfg, F010)
    _producto_de_antes(engine)
    command.upgrade(cfg, F011)

    with engine.begin() as conn:
        conn.execute(text("UPDATE products SET barcode = '7701' WHERE name = 'Leche'"))
        with pytest.raises(Exception, match="uq_products_empresa_barcode"):
            conn.execute(text("UPDATE products SET barcode = '7701' WHERE name = 'Queso'"))


def test_f011_iva_activo_sin_porcentaje_lo_frena_la_base(alembic_cfg):
    cfg, engine = alembic_cfg
    command.upgrade(cfg, ANTES_DE_F010)
    _empresas_del_mvp(engine)
    command.upgrade(cfg, F011)

    with engine.begin() as conn:
        with pytest.raises(Exception, match="ck_empresas_iva_activo"):
            conn.execute(text("UPDATE empresas SET iva_activo = true"))


def test_bajar_f011_quita_las_columnas_y_conserva_los_productos(alembic_cfg):
    cfg, engine = alembic_cfg
    command.upgrade(cfg, ANTES_DE_F010)
    _empresas_del_mvp(engine)
    command.upgrade(cfg, F010)
    _producto_de_antes(engine)
    command.upgrade(cfg, F011)

    command.downgrade(cfg, F010)

    columnas = {c["name"] for c in inspect(engine).get_columns("products")}
    assert not {"price", "barcode", "sku", "cost", "active", "aplica_iva"} & columnas
    columnas = {c["name"] for c in inspect(engine).get_columns("empresas")}
    assert not {"iva_activo", "iva_porcentaje", "iva_todos"} & columnas
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM products")) == 2


# --- f012: stock por lote ---


def _lote_de_antes(engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO trackings (batch, product_id, empresa_id) "
                "SELECT 'L-VIEJO', id, empresa_id FROM products WHERE name = 'Leche'"
            )
        )


def test_subir_f012_deja_los_lotes_en_cero_y_sin_movimientos(alembic_cfg):
    cfg, engine = alembic_cfg
    command.upgrade(cfg, ANTES_DE_F010)
    _empresas_del_mvp(engine)
    command.upgrade(cfg, F010)
    _producto_de_antes(engine)
    command.upgrade(cfg, F011)
    _lote_de_antes(engine)

    command.upgrade(cfg, F012)

    with engine.connect() as conn:
        assert conn.execute(text("SELECT batch, quantity FROM trackings")).all() == [("L-VIEJO", 0)]
        assert conn.scalar(text("SELECT count(*) FROM movimientos_inventario")) == 0


def test_f012_la_base_frena_cantidades_negativas(alembic_cfg):
    cfg, engine = alembic_cfg
    command.upgrade(cfg, ANTES_DE_F010)
    _empresas_del_mvp(engine)
    command.upgrade(cfg, F010)
    _producto_de_antes(engine)
    command.upgrade(cfg, F011)
    _lote_de_antes(engine)
    command.upgrade(cfg, F012)

    with engine.begin() as conn:
        with pytest.raises(Exception, match="ck_trackings_quantity"):
            conn.execute(text("UPDATE trackings SET quantity = -1"))


def test_bajar_f012_quita_la_cantidad_y_el_historial(alembic_cfg):
    cfg, engine = alembic_cfg
    command.upgrade(cfg, ANTES_DE_F010)
    _empresas_del_mvp(engine)
    command.upgrade(cfg, F010)
    _producto_de_antes(engine)
    command.upgrade(cfg, F011)
    _lote_de_antes(engine)
    command.upgrade(cfg, F012)

    command.downgrade(cfg, F011)

    assert not inspect(engine).has_table("movimientos_inventario")
    assert "quantity" not in {c["name"] for c in inspect(engine).get_columns("trackings")}
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM trackings")) == 1


# --- f013: clientes ---


def test_subir_f013_da_a_cada_empresa_su_consumidor_final(alembic_cfg):
    cfg, engine = alembic_cfg
    command.upgrade(cfg, ANTES_DE_F010)
    _empresas_del_mvp(engine)

    command.upgrade(cfg, F013)

    with engine.connect() as conn:
        filas = conn.execute(
            text(
                "SELECT e.nombre, c.tipo_documento, c.numero_documento, c.nombre, c.es_consumidor_final, c.activo "
                "FROM clientes c JOIN empresas e ON e.id = c.empresa_id ORDER BY e.id"
            )
        ).all()
    assert filas == [
        ("Acme", "CC", "222222222222", "Consumidor final", True, True),
        ("Molino", "CC", "222222222222", "Consumidor final", True, True),
    ]


def test_bajar_f013_quita_los_clientes(alembic_cfg):
    cfg, engine = alembic_cfg
    command.upgrade(cfg, ANTES_DE_F010)
    _empresas_del_mvp(engine)
    command.upgrade(cfg, F013)

    command.downgrade(cfg, F012)

    assert not inspect(engine).has_table("clientes")
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM empresas")) == 2


# --- f014: pedidos ---


def test_f014_la_base_exige_entrega_en_los_domicilios(alembic_cfg):
    cfg, engine = alembic_cfg
    command.upgrade(cfg, ANTES_DE_F010)
    _empresas_del_mvp(engine)
    command.upgrade(cfg, F014)

    with engine.begin() as conn:
        empresa, cliente, usuario = conn.execute(
            text(
                "SELECT e.id, c.id, u.id FROM empresas e JOIN clientes c ON c.empresa_id = e.id "
                "JOIN usuarios u ON u.empresa_id = e.id WHERE e.nombre = 'Acme'"
            )
        ).one()
        with pytest.raises(Exception, match="ck_pedidos_domicilio_entrega"):
            conn.execute(
                text(
                    "INSERT INTO pedidos (empresa_id, numero, tipo, cliente_id, usuario_id) "
                    "VALUES (:e, 1, 'domicilio', :c, :u)"
                ),
                {"e": empresa, "c": cliente, "u": usuario},
            )


def test_bajar_f014_quita_los_pedidos(alembic_cfg):
    cfg, engine = alembic_cfg
    command.upgrade(cfg, ANTES_DE_F010)
    _empresas_del_mvp(engine)
    command.upgrade(cfg, F014)

    command.downgrade(cfg, F013)

    for tabla in ("pedidos", "pedido_items", "pedido_historial"):
        assert not inspect(engine).has_table(tabla)
    assert inspect(engine).has_table("clientes")


# --- f015: cancelar pedido ---


def test_subir_y_bajar_f015(alembic_cfg):
    cfg, engine = alembic_cfg
    command.upgrade(cfg, ANTES_DE_F010)
    _empresas_del_mvp(engine)
    command.upgrade(cfg, F015)
    columnas = {c["name"] for c in inspect(engine).get_columns("pedidos")}
    assert {"motivo_cancelacion", "cancelado_por", "cancelado_en"} <= columnas

    command.downgrade(cfg, F014)

    columnas = {c["name"] for c in inspect(engine).get_columns("pedidos")}
    assert not {"motivo_cancelacion", "cancelado_por", "cancelado_en"} & columnas


# --- f031: stock por producto, seguimientos aparte ---


def _stock_en_lotes(engine) -> None:
    """Como quedaba con f012: Leche en dos lotes (10 y 5, al primero se le
    restaron 3) y Queso con un lote de antes de f012, cargado con un ajuste."""
    with engine.begin() as conn:
        empresa, usuario = conn.execute(
            text("SELECT e.id, u.id FROM empresas e JOIN usuarios u ON u.empresa_id = e.id WHERE e.nombre = 'Acme'")
        ).one()
        lotes = {}
        for batch, producto, cantidad in (("A", "Leche", 7), ("B", "Leche", 5), ("Q-1", "Queso", 4)):
            lotes[batch] = conn.scalar(
                text(
                    "INSERT INTO trackings (batch, product_id, empresa_id, quantity) "
                    "SELECT :b, id, empresa_id, :c FROM products WHERE name = :p RETURNING id"
                ),
                {"b": batch, "p": producto, "c": cantidad},
            )
        for lote, tipo, cantidad, saldo, nota in (
            ("A", "entrada", 10, 10, None),
            ("B", "entrada", 5, 5, None),
            ("A", "ajuste", -3, 7, "Dañado"),
            ("Q-1", "ajuste", 4, 4, "Carga"),
        ):
            conn.execute(
                text(
                    "INSERT INTO movimientos_inventario (empresa_id, tracking_id, tipo, cantidad, saldo, usuario_id, nota) "
                    "VALUES (:e, :t, :tipo, :c, :s, :u, :n)"
                ),
                {"e": empresa, "t": lotes[lote], "tipo": tipo, "c": cantidad, "s": saldo, "u": usuario, "n": nota},
            )


def _hasta_f015_con_stock(cfg, engine) -> None:
    command.upgrade(cfg, ANTES_DE_F010)
    _empresas_del_mvp(engine)
    command.upgrade(cfg, F010)
    _producto_de_antes(engine)
    command.upgrade(cfg, F015)
    _stock_en_lotes(engine)


def test_subir_f031_pasa_el_stock_al_producto_sin_perder_unidades(alembic_cfg):
    cfg, engine = alembic_cfg
    _hasta_f015_con_stock(cfg, engine)

    command.upgrade(cfg, F031)

    with engine.connect() as conn:
        stock = conn.execute(text("SELECT name, stock FROM products ORDER BY name")).all()
        movimientos = conn.execute(
            text(
                "SELECT p.name, m.tipo, m.cantidad, m.saldo, m.nota FROM movimientos_inventario m "
                "JOIN products p ON p.id = m.product_id ORDER BY m.id"
            )
        ).all()
        recibido = conn.execute(text("SELECT batch, quantity FROM trackings ORDER BY batch")).all()
    assert stock == [("Leche", 12), ("Queso", 4)]
    # El saldo se recalcula por producto y la nota conserva el lote.
    assert movimientos == [
        ("Leche", "entrada", 10, 10, "Lote A"),
        ("Leche", "entrada", 5, 15, "Lote B"),
        ("Leche", "ajuste", -3, 12, "Dañado · Lote A"),
        ("Queso", "ajuste", 4, 4, "Carga · Lote Q-1"),
    ]
    # El lote queda con lo que recibió (su entrada); el de antes de f012, con lo que tenía.
    assert recibido == [("A", 10), ("B", 5), ("Q-1", 4)]
    assert "tracking_id" not in {c["name"] for c in inspect(engine).get_columns("movimientos_inventario")}


def test_f031_la_base_frena_stock_negativo(alembic_cfg):
    cfg, engine = alembic_cfg
    _hasta_f015_con_stock(cfg, engine)
    command.upgrade(cfg, F031)

    with engine.begin() as conn:
        with pytest.raises(Exception, match="ck_products_stock"):
            conn.execute(text("UPDATE products SET stock = -1"))


def test_bajar_f031_devuelve_el_stock_a_los_lotes(alembic_cfg):
    cfg, engine = alembic_cfg
    _hasta_f015_con_stock(cfg, engine)
    command.upgrade(cfg, F031)

    command.downgrade(cfg, F015)

    assert "stock" not in {c["name"] for c in inspect(engine).get_columns("products")}
    with engine.connect() as conn:
        entradas = conn.execute(
            text(
                "SELECT t.batch, m.tipo, m.cantidad, m.saldo, t.quantity FROM movimientos_inventario m "
                "JOIN trackings t ON t.id = m.tracking_id ORDER BY t.batch"
            )
        ).all()
    # Cada lote vuelve con una entrada igual a lo que recibió.
    assert entradas == [("A", "entrada", 10, 10, 10), ("B", "entrada", 5, 5, 5), ("Q-1", "entrada", 4, 4, 4)]


# --- f016–f018: comprobante de venta, pagos y ventas ---


def _una_venta(engine) -> None:
    """Un comprobante de Leche con su pago y su movimiento de venta, como lo deja facturar."""
    with engine.begin() as conn:
        empresa, usuario, cliente = conn.execute(
            text(
                "SELECT e.id, u.id, c.id FROM empresas e JOIN usuarios u ON u.empresa_id = e.id "
                "JOIN clientes c ON c.empresa_id = e.id WHERE e.nombre = 'Acme'"
            )
        ).one()
        producto = conn.scalar(text("SELECT id FROM products WHERE name = 'Leche'"))
        pedido = conn.scalar(
            text(
                "INSERT INTO pedidos (empresa_id, numero, tipo, estado, cliente_id, usuario_id) "
                "VALUES (:e, 1, 'mostrador', 'facturado', :c, :u) RETURNING id"
            ),
            {"e": empresa, "c": cliente, "u": usuario},
        )
        factura = conn.scalar(
            text(
                "INSERT INTO facturas (empresa_id, numero, pedido_id, cliente_id, usuario_id, empresa_nombre, empresa_nit, "
                "empresa_direccion, cliente_nombre, cliente_tipo_documento, cliente_numero_documento, subtotal, iva_total, "
                "total, pagado, estado_pago) VALUES (:e, 1, :p, :c, :u, 'Acme', '900123456', 'Cra 1', 'Consumidor final', "
                "'CC', '222222222222', 2000, 0, 2000, 2000, 'pagada') RETURNING id"
            ),
            {"e": empresa, "p": pedido, "c": cliente, "u": usuario},
        )
        conn.execute(
            text(
                "INSERT INTO pagos (empresa_id, factura_id, metodo, monto, recibido, cambio, usuario_id) "
                "VALUES (:e, :f, 'efectivo', 2000, 5000, 3000, :u)"
            ),
            {"e": empresa, "f": factura, "u": usuario},
        )
        conn.execute(text("UPDATE products SET stock = stock - 2 WHERE id = :p"), {"p": producto})
        conn.execute(
            text(
                "INSERT INTO movimientos_inventario (empresa_id, product_id, tipo, cantidad, saldo, usuario_id, nota, factura_id) "
                "SELECT :e, :p, 'venta', -2, stock, :u, 'Comprobante N.º 1', :f FROM products WHERE id = :p"
            ),
            {"e": empresa, "p": producto, "u": usuario, "f": factura},
        )


def test_subir_f016_deja_las_empresas_sin_datos_y_exige_comprobante_en_las_ventas(alembic_cfg):
    cfg, engine = alembic_cfg
    _hasta_f015_con_stock(cfg, engine)

    command.upgrade(cfg, F016)

    with engine.connect() as conn:
        assert conn.execute(text("SELECT nit, direccion, telefono FROM empresas")).all() == [(None, None, None)] * 2
        assert conn.scalar(text("SELECT count(*) FROM movimientos_inventario WHERE factura_id IS NOT NULL")) == 0
    with engine.begin() as conn:
        with pytest.raises(Exception, match="ck_movimientos_factura"):
            conn.execute(text("UPDATE movimientos_inventario SET tipo = 'venta'"))


def test_bajar_f016_quita_los_comprobantes_y_las_ventas_quedan_como_ajustes(alembic_cfg):
    cfg, engine = alembic_cfg
    _hasta_f015_con_stock(cfg, engine)
    command.upgrade(cfg, F016)
    _una_venta(engine)

    command.downgrade(cfg, F031)

    for tabla in ("facturas", "factura_items", "pagos"):
        assert not inspect(engine).has_table(tabla)
    assert "nit" not in {c["name"] for c in inspect(engine).get_columns("empresas")}
    with engine.connect() as conn:
        venta = conn.execute(text("SELECT tipo, cantidad, nota FROM movimientos_inventario WHERE cantidad = -2")).one()
        # La suma de los movimientos sigue igual al stock (f012).
        descuadres = conn.scalar(
            text(
                "SELECT count(*) FROM products p WHERE p.stock <> "
                "(SELECT COALESCE(SUM(cantidad), 0) FROM movimientos_inventario m WHERE m.product_id = p.id)"
            )
        )
    assert venta == ("ajuste", -2, "Comprobante N.º 1 · Venta (al revertir f016)")
    assert descuadres == 0


# --- f032: recuperar contraseña ---


def _hasta_f016_con_usuarios(cfg, engine) -> None:
    _hasta_f015_con_stock(cfg, engine)
    command.upgrade(cfg, F016)


def test_subir_f032_deja_a_los_usuarios_sin_correo_y_pueden_entrar(alembic_cfg):
    cfg, engine = alembic_cfg
    _hasta_f016_con_usuarios(cfg, engine)
    with engine.connect() as conn:
        antes = conn.execute(text("SELECT id, usuario, contrasena, version_token FROM usuarios ORDER BY id")).all()

    command.upgrade(cfg, F032)

    with engine.connect() as conn:
        despues = conn.execute(
            text("SELECT id, usuario, contrasena, version_token, correo FROM usuarios ORDER BY id")
        ).all()
    assert antes
    assert [tuple(fila[:4]) for fila in despues] == [tuple(fila) for fila in antes]
    assert {fila.correo for fila in despues} == {None}
    assert inspect(engine).has_table("recuperaciones_contrasena")


def test_bajar_f032_quita_los_correos_y_los_enlaces(alembic_cfg):
    cfg, engine = alembic_cfg
    _hasta_f016_con_usuarios(cfg, engine)
    command.upgrade(cfg, F032)
    with engine.begin() as conn:
        conn.execute(text("UPDATE usuarios SET correo = 'dueno@x.co'"))
        conn.execute(
            text(
                "INSERT INTO recuperaciones_contrasena (usuario_id, token_hash, expira_en) "
                "SELECT id, md5(id::text) || md5(usuario), now() FROM usuarios"
            )
        )

    command.downgrade(cfg, F016)

    assert not inspect(engine).has_table("recuperaciones_contrasena")
    assert "correo" not in {c["name"] for c in inspect(engine).get_columns("usuarios")}
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM usuarios")) > 0


# --- Las migraciones y los modelos describen la misma base ---


def test_las_migraciones_coinciden_con_los_modelos(alembic_cfg):
    """Los tests crean las tablas desde los modelos (create_all) y producción
    con las migraciones: si se olvida una columna o restricción en la
    migración, este test lo detecta.
    """
    cfg, engine = alembic_cfg
    command.upgrade(cfg, "head")

    with engine.connect() as conn:
        diferencias = compare_metadata(MigrationContext.configure(conn), Base.metadata)

    assert diferencias == []

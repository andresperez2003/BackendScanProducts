"""p029 · Operaciones simultáneas y datos confirmados (f012, f014, f031).

A diferencia del resto, estos tests necesitan datos confirmados (commit) y
varias conexiones a la vez: cada uno crea su empresa y la borra al terminar.
El stock se bloquea por producto (f031); las ventas (f016/f018) usarán el
mismo bloqueo y sus casos se agregan aquí.
"""

import threading

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.crud import empresa as crud_empresa
from app.crud import inventario as crud_inventario
from app.crud import product as crud_product
from app.crud import supplier as crud_supplier
from app.exceptions import StockInsuficiente
from app.models.product import Product
from app.models.usuario import Usuario
from app.schemas.empresa import EmpresaCreate
from app.schemas.inventario import AjusteCreate
from app.schemas.product import ProductCreate
from app.schemas.supplier import SupplierCreate

USUARIO = "concurrencia_inventario"


@pytest.fixture
def producto_de_uno(engine):
    """Un producto con 1 unidad, confirmado en la base. Devuelve (empresa_id, usuario_id, product_id)."""
    with Session(engine) as db:
        empresa = crud_empresa.crear(
            db, EmpresaCreate(nombre="Concurrencia", usuario=USUARIO, contrasena="clave-concurrencia")
        )
        usuario = db.query(Usuario).filter_by(usuario=USUARIO).one()
        proveedor = crud_supplier.crear(db, empresa.id, SupplierCreate(name="P"))
        producto = crud_product.crear(
            db,
            empresa.id,
            usuario.id,
            ProductCreate(name="Último", unit="u", supplier_id=proveedor.id, price=1, stock_inicial=1),
        )
        ids = (empresa.id, usuario.id, producto.id)
    yield ids
    with Session(engine) as db:
        crud_empresa.eliminar(db, ids[0])


def test_dos_salidas_del_ultimo_a_la_vez_una_pasa_y_la_otra_recibe_409(engine, producto_de_uno):
    empresa_id, usuario_id, product_id = producto_de_uno
    resultado = {}

    def ajuste_de_b():
        with Session(engine) as db:
            try:
                crud_inventario.ajustar(
                    db, empresa_id, product_id, usuario_id, AjusteCreate(cantidad=-1, motivo="B")
                )
                resultado["b"] = "pasó"
            except StockInsuficiente as error:
                resultado["b"] = error.status_code

    with Session(engine) as db_a:
        # A bloquea el producto (como lo hará una venta) y todavía no confirma.
        producto_a = crud_inventario.bloquear_producto(db_a, empresa_id, product_id)
        hilo_b = threading.Thread(target=ajuste_de_b)
        hilo_b.start()
        hilo_b.join(timeout=0.5)
        # B tiene que estar esperando el bloqueo, no haber leído la cantidad vieja.
        assert hilo_b.is_alive(), "B no esperó el bloqueo del producto"

        crud_inventario.registrar(db_a, producto_a, "ajuste", -1, usuario_id, "A")
        db_a.commit()

    hilo_b.join(timeout=10)
    assert not hilo_b.is_alive()
    assert resultado["b"] == 409
    with Session(engine) as db:
        assert db.get(Product, product_id).stock == 0


def test_dos_ajustes_a_la_vez_suman_los_dos(engine, producto_de_uno):
    """Sin el bloqueo, uno pisaría al otro (los dos leerían 1 y escribirían 6)."""
    empresa_id, usuario_id, product_id = producto_de_uno
    barrera = threading.Barrier(2)
    errores = []

    def sumar():
        barrera.wait()
        with Session(engine) as db:
            try:
                crud_inventario.ajustar(
                    db, empresa_id, product_id, usuario_id, AjusteCreate(cantidad=5, motivo="Llegada")
                )
            except Exception as error:  # noqa: BLE001 — se revisa abajo
                errores.append(error)

    hilos = [threading.Thread(target=sumar) for _ in range(2)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join(timeout=10)

    assert errores == []
    with Session(engine) as db:
        assert db.get(Product, product_id).stock == 11


# --- f014: pedidos con datos confirmados ---


def _pedido(engine, empresa_id, usuario_id, product_id):
    from app.crud import pedido as crud_pedido
    from app.schemas.pedido import PedidoCreate

    with Session(engine) as db:
        datos = PedidoCreate(tipo="mostrador", items=[{"product_id": product_id, "cantidad": 1}])
        return crud_pedido.crear(db, empresa_id, usuario_id, datos).numero


@pytest.fixture
def producto_de_diez(engine, producto_de_uno):
    """El mismo producto, con 10 unidades. Devuelve (empresa_id, usuario_id, product_id)."""
    empresa_id, usuario_id, product_id = producto_de_uno
    with Session(engine) as db:
        producto = db.get(Product, product_id)
        crud_inventario.registrar(db, producto, "ajuste", 9, usuario_id, "Para pedidos")
        db.commit()
        return empresa_id, usuario_id, product_id


def test_dos_pedidos_a_la_vez_reciben_numeros_distintos(engine, producto_de_diez):
    empresa_id, usuario_id, product_id = producto_de_diez
    barrera = threading.Barrier(4)
    numeros, errores = [], []

    def crear():
        barrera.wait()
        try:
            numeros.append(_pedido(engine, empresa_id, usuario_id, product_id))
        except Exception as error:  # noqa: BLE001 — se revisa abajo
            errores.append(error)

    hilos = [threading.Thread(target=crear) for _ in range(4)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join(timeout=10)

    assert errores == []
    assert sorted(numeros) == [1, 2, 3, 4]


def test_eliminar_una_empresa_con_pedidos_confirmando_de_verdad(engine, producto_de_diez):
    """Las claves de pedido_items y pedido_historial se revisan al confirmar (DEFERRED):
    la cascada de la empresa borra usuarios y productos antes que esas filas."""
    from app.models.pedido import PedidoHistorial

    empresa_id, usuario_id, product_id = producto_de_diez
    _pedido(engine, empresa_id, usuario_id, product_id)

    with Session(engine) as db:
        assert crud_empresa.eliminar(db, empresa_id) is True
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(PedidoHistorial)) == 0
    # El fixture intenta borrarla otra vez: ya no está y no pasa nada.


def test_la_clave_diferida_sigue_protegiendo_al_producto(engine, producto_de_diez):
    """Borrar a mano un producto que está en un pedido falla al confirmar."""
    from sqlalchemy.exc import IntegrityError

    empresa_id, usuario_id, product_id = producto_de_diez
    _pedido(engine, empresa_id, usuario_id, product_id)

    with Session(engine) as db:
        db.execute(text("DELETE FROM products WHERE id = :p"), {"p": product_id})
        with pytest.raises(IntegrityError, match="pedido_items_product_id_fkey"):
            db.commit()

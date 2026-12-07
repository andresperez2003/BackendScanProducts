"""p029 · Operaciones simultáneas y datos confirmados (f012, f014, f016, f018, f031, f032).

A diferencia del resto, estos tests necesitan datos confirmados (commit) y
varias conexiones a la vez: cada uno crea su empresa y la borra al terminar.
El stock se bloquea por producto (f031), también al vender (f016/f018), y el
número de comprobante sale de la fila bloqueada de la empresa.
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
from app.models.movimiento import MovimientoInventario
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
            db, EmpresaCreate(nombre="Concurrencia", usuario=USUARIO, correo="concurrencia@empresa.co", contrasena="clave-concurrencia")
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


# --- f016/f018: ventas con datos confirmados ---


def _lista_para_facturar(engine, empresa_id):
    from app.models.empresa import Empresa

    with Session(engine) as db:
        empresa = db.get(Empresa, empresa_id)
        empresa.nit, empresa.direccion = "900123456-7", "Cra 7 # 12-30"
        db.commit()


def _facturar(engine, empresa_id, usuario_id, pedido_id, monto):
    from app.crud import factura as crud_factura
    from app.schemas.factura import Facturar

    with Session(engine) as db:
        datos = Facturar(pagos=[{"metodo": "efectivo", "monto": monto}])
        return crud_factura.facturar(db, empresa_id, pedido_id, usuario_id, datos).numero


def _pedido_id(engine, empresa_id, usuario_id, product_id, cantidad=1):
    from app.crud import pedido as crud_pedido
    from app.schemas.pedido import PedidoCreate

    with Session(engine) as db:
        datos = PedidoCreate(tipo="mostrador", items=[{"product_id": product_id, "cantidad": cantidad}])
        return crud_pedido.crear(db, empresa_id, usuario_id, datos).id


def _en_paralelo(funciones):
    barrera = threading.Barrier(len(funciones))
    resultados, errores = [], []

    def correr(funcion):
        barrera.wait()
        try:
            resultados.append(funcion())
        except Exception as error:  # noqa: BLE001 — se revisa en cada test
            errores.append(error)

    hilos = [threading.Thread(target=correr, args=(funcion,)) for funcion in funciones]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join(timeout=15)
    return resultados, errores


def test_dos_ventas_a_la_vez_de_la_ultima_unidad_una_pasa_y_la_otra_recibe_409(engine, producto_de_uno):
    from app.exceptions import ProductosNoDisponibles

    empresa_id, usuario_id, product_id = producto_de_uno
    _lista_para_facturar(engine, empresa_id)
    pedidos = [_pedido_id(engine, empresa_id, usuario_id, product_id) for _ in range(2)]

    numeros, errores = _en_paralelo([lambda p=p: _facturar(engine, empresa_id, usuario_id, p, 1) for p in pedidos])

    assert numeros == [1]
    assert len(errores) == 1 and isinstance(errores[0], ProductosNoDisponibles)
    with Session(engine) as db:
        assert db.get(Product, product_id).stock == 0


def test_cuatro_ventas_a_la_vez_reciben_numeros_distintos(engine, producto_de_diez):
    empresa_id, usuario_id, product_id = producto_de_diez
    _lista_para_facturar(engine, empresa_id)
    pedidos = [_pedido_id(engine, empresa_id, usuario_id, product_id) for _ in range(4)]

    numeros, errores = _en_paralelo([lambda p=p: _facturar(engine, empresa_id, usuario_id, p, 1) for p in pedidos])

    assert errores == []
    assert sorted(numeros) == [1, 2, 3, 4]
    with Session(engine) as db:
        assert db.get(Product, product_id).stock == 6


def test_eliminar_una_empresa_con_comprobantes_confirmando_de_verdad(engine, producto_de_diez):
    """Comprobantes, ítems, pagos y ventas se van con la empresa (claves DEFERRED)."""
    from app.models.factura import Factura, Pago

    empresa_id, usuario_id, product_id = producto_de_diez
    _lista_para_facturar(engine, empresa_id)
    _facturar(engine, empresa_id, usuario_id, _pedido_id(engine, empresa_id, usuario_id, product_id), 1)

    with Session(engine) as db:
        assert crud_empresa.eliminar(db, empresa_id) is True
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(Factura).where(Factura.empresa_id == empresa_id)) == 0
        assert db.scalar(select(func.count()).select_from(Pago).where(Pago.empresa_id == empresa_id)) == 0


def test_cuatro_ventas_a_la_vez_de_productos_distintos_reciben_numeros_distintos(engine, producto_de_uno):
    """Sin un producto en común, lo único que las pone en fila es el bloqueo de la empresa."""
    empresa_id, usuario_id, product_id = producto_de_uno
    _lista_para_facturar(engine, empresa_id)
    with Session(engine) as db:
        proveedor = db.get(Product, product_id).supplier_id
        otros = [
            crud_product.crear(
                db, empresa_id, usuario_id,
                ProductCreate(name=f"Otro {n}", unit="u", supplier_id=proveedor, price=1, stock_inicial=1),
            ).id
            for n in range(3)
        ]
    pedidos = [_pedido_id(engine, empresa_id, usuario_id, p) for p in [product_id, *otros]]

    numeros, errores = _en_paralelo([lambda p=p: _facturar(engine, empresa_id, usuario_id, p, 1) for p in pedidos])

    assert errores == []
    assert sorted(numeros) == [1, 2, 3, 4]


def test_una_venta_espera_al_ajuste_del_mismo_producto(engine, producto_de_uno):
    """El ajuste no bloquea la empresa: lo que pone en fila a la venta es el bloqueo del producto."""
    from app.exceptions import ProductosNoDisponibles

    empresa_id, usuario_id, product_id = producto_de_uno
    _lista_para_facturar(engine, empresa_id)
    pedido = _pedido_id(engine, empresa_id, usuario_id, product_id)
    resultado = {}

    def venta():
        try:
            resultado["venta"] = _facturar(engine, empresa_id, usuario_id, pedido, 1)
        except ProductosNoDisponibles as error:
            resultado["venta"] = error.status_code

    with Session(engine) as db_a:
        # A: un ajuste que se lleva la última unidad, todavía sin confirmar.
        producto_a = crud_inventario.bloquear_producto(db_a, empresa_id, product_id)
        hilo = threading.Thread(target=venta)
        hilo.start()
        hilo.join(timeout=0.5)
        assert hilo.is_alive(), "La venta no esperó el bloqueo del producto"
        crud_inventario.registrar(db_a, producto_a, "ajuste", -1, usuario_id, "Se dañó")
        db_a.commit()

    hilo.join(timeout=10)
    assert resultado["venta"] == 409
    with Session(engine) as db:
        assert db.get(Product, product_id).stock == 0
        suma = db.scalar(select(func.sum(MovimientoInventario.cantidad)).where(MovimientoInventario.product_id == product_id))
        assert suma == 0


# --- f032: el mismo enlace para restablecer la contraseña, dos veces a la vez ---


@pytest.fixture
def enlace_confirmado(engine, monkeypatch):
    """Un enlace de recuperación confirmado en la base. Devuelve (usuario_id, token)."""
    from app.crud import recuperacion as crud_recuperacion

    with Session(engine) as db:
        empresa = crud_empresa.crear(
            db, EmpresaCreate(nombre="Recuperar", usuario="concurrencia_recuperar", correo="r@x.co", contrasena="clave-vieja-1")
        )
        [enlace] = crud_recuperacion.pedir(db, "concurrencia_recuperar")
        usuario_id = db.query(Usuario).filter_by(usuario="concurrencia_recuperar").one().id
        empresa_id = empresa.id
    yield usuario_id, enlace.enlace.split("#token=")[1]
    with Session(engine) as db:
        crud_empresa.eliminar(db, empresa_id)


def test_el_mismo_enlace_dos_veces_a_la_vez_solo_sirve_una(engine, enlace_confirmado):
    """Sin el bloqueo de la fila, los dos leerían "sin usar" y los dos cambiarían la contraseña."""
    from app.crud import recuperacion as crud_recuperacion
    from app.exceptions import EnlaceRecuperacionInvalido
    from app.security import verificar_contrasena

    usuario_id, token = enlace_confirmado
    resultado = {}

    def segundo():
        with Session(engine) as db:
            try:
                crud_recuperacion.restablecer(db, token, "clave-de-b-2")
                resultado["b"] = "pasó"
            except EnlaceRecuperacionInvalido as error:
                resultado["b"] = error.status_code

    with Session(engine) as db_a:
        # A ya tomó el enlace (como lo hace restablecer) y todavía no confirma.
        recuperacion = crud_recuperacion._vigente(db_a, token, bloquear=True)
        hilo = threading.Thread(target=segundo)
        hilo.start()
        hilo.join(timeout=0.5)
        assert hilo.is_alive(), "B no esperó el bloqueo del enlace"
        recuperacion.usado_en = func.now()
        db_a.commit()

    hilo.join(timeout=10)
    assert resultado["b"] == 400
    with Session(engine) as db:
        assert verificar_contrasena("clave-vieja-1", db.get(Usuario, usuario_id).contrasena)

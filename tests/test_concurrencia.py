"""p029 · Operaciones simultáneas sobre el mismo lote (f012).

A diferencia del resto, estos tests necesitan datos confirmados (commit) y
varias conexiones a la vez: cada uno crea su empresa y la borra al terminar.
Las ventas (f016/f018) usarán el mismo bloqueo; sus casos se agregan aquí.
"""

import threading

import pytest
from sqlalchemy.orm import Session

from app.crud import empresa as crud_empresa
from app.crud import inventario as crud_inventario
from app.crud import product as crud_product
from app.crud import supplier as crud_supplier
from app.crud import tracking as crud_tracking
from app.exceptions import StockInsuficiente
from app.models.tracking import Tracking
from app.models.usuario import Usuario
from app.schemas.empresa import EmpresaCreate
from app.schemas.inventario import AjusteCreate
from app.schemas.product import ProductCreate
from app.schemas.supplier import SupplierCreate
from app.schemas.tracking import TrackingCreate

USUARIO = "concurrencia_inventario"


@pytest.fixture
def lote_de_uno(engine):
    """Un lote con 1 unidad, confirmado en la base. Devuelve (empresa_id, usuario_id, tracking_id)."""
    with Session(engine) as db:
        empresa = crud_empresa.crear(
            db, EmpresaCreate(nombre="Concurrencia", usuario=USUARIO, contrasena="clave-concurrencia")
        )
        usuario = db.query(Usuario).filter_by(usuario=USUARIO).one()
        proveedor = crud_supplier.crear(db, empresa.id, SupplierCreate(name="P"))
        producto = crud_product.crear(
            db, empresa.id, ProductCreate(name="Último", unit="u", supplier_id=proveedor.id, price=1)
        )
        lote = crud_tracking.crear(
            db, empresa.id, usuario.id, TrackingCreate(batch="UNO", product_id=producto.id, quantity=1)
        )
        ids = (empresa.id, usuario.id, lote.id)
    yield ids
    with Session(engine) as db:
        crud_empresa.eliminar(db, ids[0])


def test_dos_salidas_del_ultimo_a_la_vez_una_pasa_y_la_otra_recibe_409(engine, lote_de_uno):
    empresa_id, usuario_id, tracking_id = lote_de_uno
    resultado = {}

    def ajuste_de_b():
        with Session(engine) as db:
            try:
                crud_inventario.ajustar(
                    db, empresa_id, tracking_id, usuario_id, AjusteCreate(cantidad=-1, motivo="B")
                )
                resultado["b"] = "pasó"
            except StockInsuficiente as error:
                resultado["b"] = error.status_code

    with Session(engine) as db_a:
        # A bloquea el lote (como lo hará una venta) y todavía no confirma.
        lote_a = crud_inventario.bloquear_lote(db_a, empresa_id, tracking_id)
        hilo_b = threading.Thread(target=ajuste_de_b)
        hilo_b.start()
        hilo_b.join(timeout=0.5)
        # B tiene que estar esperando el bloqueo, no haber leído la cantidad vieja.
        assert hilo_b.is_alive(), "B no esperó el bloqueo del lote"

        crud_inventario.registrar(db_a, lote_a, "ajuste", -1, usuario_id, "A")
        db_a.commit()

    hilo_b.join(timeout=10)
    assert not hilo_b.is_alive()
    assert resultado["b"] == 409
    with Session(engine) as db:
        assert db.get(Tracking, tracking_id).quantity == 0


def test_dos_ajustes_a_la_vez_suman_los_dos(engine, lote_de_uno):
    """Sin el bloqueo, uno pisaría al otro (los dos leerían 1 y escribirían 6)."""
    empresa_id, usuario_id, tracking_id = lote_de_uno
    barrera = threading.Barrier(2)
    errores = []

    def sumar():
        barrera.wait()
        with Session(engine) as db:
            try:
                crud_inventario.ajustar(
                    db, empresa_id, tracking_id, usuario_id, AjusteCreate(cantidad=5, motivo="Llegada")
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
        assert db.get(Tracking, tracking_id).quantity == 11

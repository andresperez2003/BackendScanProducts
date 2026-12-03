"""p018 · Stock por producto y movimientos de inventario (f012; por producto desde f031)."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.crud.inventario import STOCK_MAX_PRODUCTO
from app.models.movimiento import MovimientoInventario
from app.models.product import Product

PRODUCTOS = "/products/"
LOTES = "/trackings/"
MOVIMIENTOS = "/inventario/movimientos"


def _entrada(client, headers, product_id, cantidad, nota=None):
    cuerpo = {"cantidad": cantidad} | ({"nota": nota} if nota is not None else {})
    return client.post(f"{PRODUCTOS}{product_id}/entradas", json=cuerpo, headers=headers)


def _ajustar(client, headers, product_id, cantidad, motivo="Conteo físico"):
    return client.post(
        f"{PRODUCTOS}{product_id}/ajustes", json={"cantidad": cantidad, "motivo": motivo}, headers=headers
    )


def _stock(client, headers, product_id):
    return client.get(f"{PRODUCTOS}{product_id}", headers=headers).json()["stock"]


def _suma_de_movimientos(db, product_id):
    return db.scalar(
        select(func.coalesce(func.sum(MovimientoInventario.cantidad), 0)).where(
            MovimientoInventario.product_id == product_id
        )
    )


@pytest.fixture
def con_diez(client, headers_auth, product):
    """"Leche" con 10 unidades que entraron."""
    assert _entrada(client, headers_auth, product["id"], 10).status_code == 201
    return product


# --- Entradas ---


def test_la_entrada_suma_al_stock_y_deja_el_movimiento(client, headers_auth, admin_uno, product):
    respuesta = _entrada(client, headers_auth, product["id"], 12, "Compra a Alpina")

    assert respuesta.status_code == 201
    entrada = respuesta.json()
    assert (entrada["tipo"], entrada["cantidad"], entrada["saldo"], entrada["nota"]) == (
        "entrada", 12, 12, "Compra a Alpina"
    )
    assert entrada["usuario"] == {"id": admin_uno.id, "nombre": admin_uno.nombre, "usuario": "empresa_uno"}
    assert entrada["product"] == {"id": product["id"], "name": "Leche", "unit": "l"}
    assert _stock(client, headers_auth, product["id"]) == 12


def test_el_cajero_registra_entradas(client, headers_cajero, cajero, product):
    respuesta = _entrada(client, headers_cajero, product["id"], 4)

    assert respuesta.status_code == 201
    assert respuesta.json()["usuario"]["id"] == cajero.id


@pytest.mark.parametrize(("nota", "guardada"), [(None, None), ("", None), ("   ", None), ("  Lote L-45  ", "Lote L-45")])
def test_la_nota_de_la_entrada_es_opcional(client, headers_auth, product, nota, guardada):
    cuerpo = {"cantidad": 1} | ({} if nota is None else {"nota": nota})

    respuesta = client.post(f"{PRODUCTOS}{product['id']}/entradas", json=cuerpo, headers=headers_auth)

    assert respuesta.json()["nota"] == guardada


@pytest.mark.parametrize(
    "cuerpo",
    [
        {"cantidad": 0},
        {"cantidad": -1},
        {"cantidad": 1.5},
        {"cantidad": "diez"},
        {"cantidad": None},
        {"cantidad": 1_000_001},
        {"cantidad": 1, "nota": "x" * 201},
        {},
    ],
)
def test_entrada_invalida_da_422(client, headers_auth, product, cuerpo):
    respuesta = client.post(f"{PRODUCTOS}{product['id']}/entradas", json=cuerpo, headers=headers_auth)

    assert respuesta.status_code == 422


def test_no_se_registra_entrada_en_otra_empresa(client, headers_otra_empresa, headers_auth, product):
    assert _entrada(client, headers_otra_empresa, product["id"], 5).status_code == 404
    assert _stock(client, headers_auth, product["id"]) == 0


def test_entrada_de_producto_inexistente_da_404(client, headers_auth):
    assert _entrada(client, headers_auth, 999999, 5).status_code == 404


def test_entrada_por_encima_del_maximo_da_409(client, headers_auth, db, product):
    fila = db.get(Product, product["id"])
    fila.stock = STOCK_MAX_PRODUCTO
    db.commit()

    respuesta = _entrada(client, headers_auth, product["id"], 1)

    assert respuesta.status_code == 409
    assert "máximo" in respuesta.json()["detail"]


# --- Stock inicial al crear el producto ---


def _crear_producto(client, headers, supplier_id, **extra):
    cuerpo = {"name": "Kumis", "unit": "u", "supplier_id": supplier_id, "price": 1000} | extra
    return client.post(PRODUCTOS, json=cuerpo, headers=headers)


def test_crear_con_stock_inicial_deja_su_entrada(client, headers_auth, admin_uno, supplier):
    producto = _crear_producto(client, headers_auth, supplier["id"], stock_inicial=12).json()

    assert producto["stock"] == 12
    movimientos = client.get(MOVIMIENTOS, params={"product_id": producto["id"]}, headers=headers_auth).json()
    assert [(m["tipo"], m["cantidad"], m["saldo"], m["nota"], m["usuario"]["id"]) for m in movimientos] == [
        ("entrada", 12, 12, "Stock inicial", admin_uno.id)
    ]


def test_crear_sin_stock_inicial_no_deja_movimientos(client, headers_auth, db, supplier):
    producto = _crear_producto(client, headers_auth, supplier["id"]).json()

    assert producto["stock"] == 0
    assert _suma_de_movimientos(db, producto["id"]) == 0
    assert db.scalar(select(func.count()).select_from(MovimientoInventario)) == 0


@pytest.mark.parametrize("stock_inicial", [-1, 2.5, "diez", 1_000_001])
def test_stock_inicial_invalido(client, headers_auth, db, supplier, stock_inicial):
    assert _crear_producto(client, headers_auth, supplier["id"], stock_inicial=stock_inicial).status_code == 422
    assert db.scalar(select(func.count()).select_from(Product)) == 0


def test_el_stock_no_se_puede_mandar_directo_al_crear(client, headers_auth, supplier):
    assert _crear_producto(client, headers_auth, supplier["id"], stock=500).json()["stock"] == 0


@pytest.mark.parametrize("metodo", ["put", "patch"])
def test_editar_el_producto_no_cambia_el_stock(client, headers_auth, con_diez, supplier, metodo):
    cuerpo = {"name": "Leche", "unit": "l", "supplier_id": supplier["id"], "price": 4500, "stock": 99, "stock_inicial": 99}

    respuesta = getattr(client, metodo)(f"{PRODUCTOS}{con_diez['id']}", json=cuerpo, headers=headers_auth)

    assert respuesta.status_code == 200
    assert respuesta.json()["stock"] == 10


# --- Ajustes ---


def test_ajuste_suma_y_resta(client, headers_auth, con_diez):
    mas = _ajustar(client, headers_auth, con_diez["id"], 5, "Se encontraron")
    menos = _ajustar(client, headers_auth, con_diez["id"], -12, "Se dañaron")

    assert mas.status_code == 201
    assert (mas.json()["tipo"], mas.json()["cantidad"], mas.json()["saldo"]) == ("ajuste", 5, 15)
    assert (menos.json()["cantidad"], menos.json()["saldo"], menos.json()["nota"]) == (-12, 3, "Se dañaron")
    assert _stock(client, headers_auth, con_diez["id"]) == 3


def test_ajuste_hasta_dejar_el_stock_en_cero(client, headers_auth, con_diez):
    respuesta = _ajustar(client, headers_auth, con_diez["id"], -10)

    assert respuesta.status_code == 201
    assert respuesta.json()["saldo"] == 0


def test_ajuste_que_deja_negativo_da_409_y_no_cambia_nada(client, headers_auth, db, con_diez):
    respuesta = _ajustar(client, headers_auth, con_diez["id"], -11)

    assert respuesta.status_code == 409
    assert respuesta.json() == {"detail": "No hay suficiente stock de Leche: quedan 10", "disponible": 10}
    assert _stock(client, headers_auth, con_diez["id"]) == 10
    assert _suma_de_movimientos(db, con_diez["id"]) == 10


@pytest.mark.parametrize(
    "cuerpo",
    [
        {"cantidad": 5},
        {"cantidad": 5, "motivo": ""},
        {"cantidad": 5, "motivo": "   "},
        {"cantidad": 5, "motivo": "x" * 201},
        {"cantidad": 0, "motivo": "Nada"},
        {"cantidad": 1.5, "motivo": "Medio"},
        {"cantidad": 1_000_001, "motivo": "Mucho"},
        {"motivo": "Sin cantidad"},
    ],
)
def test_ajuste_invalido_da_422(client, headers_auth, product, cuerpo):
    respuesta = client.post(f"{PRODUCTOS}{product['id']}/ajustes", json=cuerpo, headers=headers_auth)

    assert respuesta.status_code == 422


def test_el_motivo_se_guarda_sin_espacios_a_los_lados(client, headers_auth, product):
    assert _ajustar(client, headers_auth, product["id"], 1, "  Conteo  ").json()["nota"] == "Conteo"


def test_el_cajero_no_ajusta(client, headers_cajero, headers_auth, con_diez):
    assert _ajustar(client, headers_cajero, con_diez["id"], 5).status_code == 403
    assert _stock(client, headers_auth, con_diez["id"]) == 10


def test_no_se_ajusta_el_producto_de_otra_empresa(client, headers_otra_empresa, headers_auth, con_diez):
    assert _ajustar(client, headers_otra_empresa, con_diez["id"], 5).status_code == 404
    assert _stock(client, headers_auth, con_diez["id"]) == 10


def test_ajuste_de_producto_inexistente_da_404(client, headers_auth):
    assert _ajustar(client, headers_auth, 999999, 5).status_code == 404


def test_la_suma_de_los_movimientos_es_igual_al_stock(client, headers_auth, db, con_diez):
    for cantidad in (7, -3, -14, 20, -1):
        assert _ajustar(client, headers_auth, con_diez["id"], cantidad).status_code == 201
    assert _entrada(client, headers_auth, con_diez["id"], 4).status_code == 201
    # Uno que no pasa no debe dejar rastro.
    assert _ajustar(client, headers_auth, con_diez["id"], -500).status_code == 409

    db.expire_all()
    producto = db.get(Product, con_diez["id"])
    assert producto.stock == 23
    assert _suma_de_movimientos(db, con_diez["id"]) == producto.stock
    # El saldo del último movimiento también coincide.
    ultimo = client.get(MOVIMIENTOS, params={"product_id": con_diez["id"], "limite": 1}, headers=headers_auth).json()
    assert ultimo[0]["saldo"] == 23


def test_el_cajero_tambien_ve_el_stock(client, headers_cajero, con_diez):
    assert _stock(client, headers_cajero, con_diez["id"]) == 10
    assert client.get(PRODUCTOS, headers=headers_cajero).json()[0]["stock"] == 10


# --- Los seguimientos no mueven el stock (f031) ---


def test_crear_un_lote_no_cambia_el_stock_ni_deja_movimientos(client, headers_auth, db, con_diez):
    lote = client.post(
        LOTES, json={"batch": "L-NUEVO", "product_id": con_diez["id"], "quantity": 24}, headers=headers_auth
    )

    assert lote.status_code == 201
    assert lote.json()["quantity"] == 24
    assert _stock(client, headers_auth, con_diez["id"]) == 10
    assert db.scalar(select(func.count()).select_from(MovimientoInventario)) == 1  # solo la entrada de con_diez


def test_la_cantidad_recibida_es_opcional(client, headers_auth, product):
    lote = client.post(LOTES, json={"batch": "SIN", "product_id": product["id"]}, headers=headers_auth)

    assert lote.status_code == 201
    assert lote.json()["quantity"] == 0


@pytest.mark.parametrize("metodo", ["put", "patch"])
def test_la_cantidad_recibida_se_edita_sin_tocar_el_stock(client, headers_auth, con_diez, tracking, metodo):
    cuerpo = {"batch": "L-001", "due_date": None, "product_id": con_diez["id"], "quantity": 99}

    respuesta = getattr(client, metodo)(f"{LOTES}{tracking['id']}", json=cuerpo, headers=headers_auth)

    assert respuesta.status_code == 200
    assert respuesta.json()["quantity"] == 99
    assert _stock(client, headers_auth, con_diez["id"]) == 10


@pytest.mark.parametrize("cuerpo", [{"quantity": -1}, {"quantity": 1_000_001}, {"quantity": 2.5}, {"quantity": None}])
def test_cantidad_recibida_invalida(client, headers_auth, tracking, cuerpo):
    assert client.patch(f"{LOTES}{tracking['id']}", json=cuerpo, headers=headers_auth).status_code == 422


def test_un_lote_se_elimina_aunque_el_producto_tenga_ajustes(client, headers_auth, con_diez, tracking):
    _ajustar(client, headers_auth, con_diez["id"], -3)

    assert client.delete(f"{LOTES}{tracking['id']}", headers=headers_auth).status_code == 204
    assert _stock(client, headers_auth, con_diez["id"]) == 7


# --- Eliminar un producto ---


def test_eliminar_un_producto_con_solo_entradas(client, headers_auth, db, supplier):
    """Ej. se creó por error con su stock inicial: se va con sus entradas."""
    producto = _crear_producto(client, headers_auth, supplier["id"], stock_inicial=5).json()
    _entrada(client, headers_auth, producto["id"], 2)

    assert client.delete(f"{PRODUCTOS}{producto['id']}", headers=headers_auth).status_code == 204
    assert db.scalar(select(func.count()).select_from(MovimientoInventario)) == 0


def test_un_producto_con_ajustes_no_se_elimina(client, headers_auth, con_diez):
    _ajustar(client, headers_auth, con_diez["id"], -10)

    respuesta = client.delete(f"{PRODUCTOS}{con_diez['id']}", headers=headers_auth)

    assert respuesta.status_code == 409
    assert "desactívalo" in respuesta.json()["detail"]
    assert client.get(f"{PRODUCTOS}{con_diez['id']}", headers=headers_auth).status_code == 200


# --- Historial ---


def test_historial_del_mas_reciente_al_mas_viejo(client, headers_auth, con_diez):
    _ajustar(client, headers_auth, con_diez["id"], 1, "Primero")
    _ajustar(client, headers_auth, con_diez["id"], 2, "Segundo")

    movimientos = client.get(MOVIMIENTOS, headers=headers_auth).json()

    assert [m["nota"] for m in movimientos] == ["Segundo", "Primero", None]


def test_historial_por_producto(client, headers_auth, supplier, con_diez):
    otro = _crear_producto(client, headers_auth, supplier["id"], stock_inicial=2).json()

    del_producto = client.get(MOVIMIENTOS, params={"product_id": con_diez["id"]}, headers=headers_auth).json()
    del_otro = client.get(MOVIMIENTOS, params={"product_id": otro["id"]}, headers=headers_auth).json()

    assert [(m["product"]["name"], m["cantidad"]) for m in del_producto] == [("Leche", 10)]
    assert [(m["product"]["name"], m["cantidad"]) for m in del_otro] == [("Kumis", 2)]


def test_historial_por_fechas(client, headers_auth, con_diez):
    ahora = datetime.now(UTC)
    antes = (ahora - timedelta(days=1)).isoformat()
    despues = (ahora + timedelta(days=1)).isoformat()

    dentro = client.get(MOVIMIENTOS, params={"desde": antes, "hasta": despues}, headers=headers_auth).json()
    futuro = client.get(MOVIMIENTOS, params={"desde": despues}, headers=headers_auth).json()
    pasado = client.get(MOVIMIENTOS, params={"hasta": antes}, headers=headers_auth).json()

    assert len(dentro) == 1
    assert futuro == []
    assert pasado == []


def test_historial_con_limite(client, headers_auth, product):
    for _ in range(3):
        _entrada(client, headers_auth, product["id"], 1)

    assert len(client.get(MOVIMIENTOS, params={"limite": 2}, headers=headers_auth).json()) == 2


@pytest.mark.parametrize("params", [{"limite": 0}, {"limite": 1001}, {"desde": "ayer"}, {"product_id": 0}])
def test_historial_parametros_invalidos(client, headers_auth, params):
    assert client.get(MOVIMIENTOS, params=params, headers=headers_auth).status_code == 422


def test_el_cajero_ve_el_historial(client, headers_cajero, con_diez):
    assert len(client.get(MOVIMIENTOS, headers=headers_cajero).json()) == 1


def test_historial_no_muestra_otra_empresa(client, headers_otra_empresa, con_diez):
    """p030: ni el listado ni el filtro por un producto ajeno devuelven nada."""
    assert client.get(MOVIMIENTOS, headers=headers_otra_empresa).json() == []
    ajeno = client.get(MOVIMIENTOS, params={"product_id": con_diez["id"]}, headers=headers_otra_empresa)
    assert ajeno.json() == []


def test_historial_necesita_sesion(client):
    assert client.get(MOVIMIENTOS).status_code == 401

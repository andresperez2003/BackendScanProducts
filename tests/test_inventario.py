"""p018 · Stock por lote y movimientos de inventario (f012)."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.models.movimiento import MovimientoInventario
from app.models.tracking import Tracking

LOTES = "/trackings/"
MOVIMIENTOS = "/inventario/movimientos"


def _ajustar(client, headers, tracking_id, cantidad, motivo="Conteo físico"):
    return client.post(
        f"{LOTES}{tracking_id}/ajustes", json={"cantidad": cantidad, "motivo": motivo}, headers=headers
    )


def _crear_lote(client, headers, product_id, batch, quantity):
    respuesta = client.post(
        LOTES, json={"batch": batch, "due_date": None, "product_id": product_id, "quantity": quantity}, headers=headers
    )
    assert respuesta.status_code == 201, respuesta.text
    return respuesta.json()


def _suma_de_movimientos(db, tracking_id):
    return db.scalar(
        select(func.coalesce(func.sum(MovimientoInventario.cantidad), 0)).where(
            MovimientoInventario.tracking_id == tracking_id
        )
    )


# --- Crear el lote registra la entrada ---


def test_crear_lote_registra_un_movimiento_de_entrada(client, headers_auth, admin_uno, tracking):
    movimientos = client.get(MOVIMIENTOS, params={"tracking_id": tracking["id"]}, headers=headers_auth).json()

    assert len(movimientos) == 1
    entrada = movimientos[0]
    assert (entrada["tipo"], entrada["cantidad"], entrada["saldo"], entrada["nota"]) == ("entrada", 10, 10, None)
    assert entrada["usuario"] == {"id": admin_uno.id, "nombre": admin_uno.nombre, "usuario": "empresa_uno"}
    assert entrada["tracking"] == {
        "id": tracking["id"],
        "batch": "L-001",
        "product": {"id": tracking["product_id"], "name": "Leche", "unit": "l"},
    }


def test_el_cajero_que_crea_el_lote_queda_en_la_entrada(client, headers_cajero, cajero, product):
    lote = _crear_lote(client, headers_cajero, product["id"], "CAJ-1", 4)

    entrada = client.get(MOVIMIENTOS, params={"tracking_id": lote["id"]}, headers=headers_cajero).json()[0]

    assert entrada["usuario"]["id"] == cajero.id


def test_lote_con_cero_unidades(client, headers_auth, db, product):
    lote = _crear_lote(client, headers_auth, product["id"], "VACIO", 0)

    assert lote["quantity"] == 0
    assert _suma_de_movimientos(db, lote["id"]) == 0


@pytest.mark.parametrize("cantidad", [-1, 2.5, "diez", None, 1_000_001])
def test_cantidad_del_lote_invalida(client, headers_auth, product, cantidad):
    respuesta = client.post(
        LOTES, json={"batch": "X", "product_id": product["id"], "quantity": cantidad}, headers=headers_auth
    )

    assert respuesta.status_code == 422


def test_cantidad_obligatoria_al_crear(client, headers_auth, product):
    respuesta = client.post(LOTES, json={"batch": "X", "product_id": product["id"]}, headers=headers_auth)

    assert respuesta.status_code == 422


def test_lote_duplicado_no_deja_movimiento(client, headers_auth, db, product, tracking):
    respuesta = client.post(
        LOTES, json={"batch": "L-001", "product_id": product["id"], "quantity": 3}, headers=headers_auth
    )

    assert respuesta.status_code == 409
    assert db.scalar(select(func.count()).select_from(MovimientoInventario)) == 1


# --- La cantidad no se edita directamente ---


@pytest.mark.parametrize("metodo", ["put", "patch"])
def test_la_cantidad_no_se_edita_con_put_ni_patch(client, headers_auth, tracking, metodo):
    cuerpo = {"batch": "L-001", "due_date": None, "product_id": tracking["product_id"], "quantity": 99}

    respuesta = getattr(client, metodo)(f"{LOTES}{tracking['id']}", json=cuerpo, headers=headers_auth)

    assert respuesta.status_code == 422
    assert "ajuste" in str(respuesta.json()["detail"])
    assert client.get(f"{LOTES}{tracking['id']}", headers=headers_auth).json()["quantity"] == 10


def test_editar_el_lote_conserva_su_cantidad(client, headers_auth, tracking):
    respuesta = client.patch(f"{LOTES}{tracking['id']}", json={"batch": "L-NUEVO"}, headers=headers_auth)

    assert respuesta.json()["quantity"] == 10


# --- Ajustes ---


def test_ajuste_suma_y_resta(client, headers_auth, tracking):
    mas = _ajustar(client, headers_auth, tracking["id"], 5, "Llegaron más")
    menos = _ajustar(client, headers_auth, tracking["id"], -12, "Se dañaron")

    assert mas.status_code == 201
    assert (mas.json()["tipo"], mas.json()["cantidad"], mas.json()["saldo"]) == ("ajuste", 5, 15)
    assert (menos.json()["cantidad"], menos.json()["saldo"], menos.json()["nota"]) == (-12, 3, "Se dañaron")
    assert client.get(f"{LOTES}{tracking['id']}", headers=headers_auth).json()["quantity"] == 3


def test_ajuste_hasta_dejar_el_lote_en_cero(client, headers_auth, tracking):
    respuesta = _ajustar(client, headers_auth, tracking["id"], -10)

    assert respuesta.status_code == 201
    assert respuesta.json()["saldo"] == 0


def test_ajuste_que_deja_negativo_da_409_y_no_cambia_nada(client, headers_auth, db, tracking):
    respuesta = _ajustar(client, headers_auth, tracking["id"], -11)

    assert respuesta.status_code == 409
    assert respuesta.json() == {"detail": "No hay suficiente stock en el lote: quedan 10", "disponible": 10}
    assert client.get(f"{LOTES}{tracking['id']}", headers=headers_auth).json()["quantity"] == 10
    assert _suma_de_movimientos(db, tracking["id"]) == 10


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
def test_ajuste_invalido_da_422(client, headers_auth, tracking, cuerpo):
    respuesta = client.post(f"{LOTES}{tracking['id']}/ajustes", json=cuerpo, headers=headers_auth)

    assert respuesta.status_code == 422


def test_el_motivo_se_guarda_sin_espacios_a_los_lados(client, headers_auth, tracking):
    assert _ajustar(client, headers_auth, tracking["id"], 1, "  Conteo  ").json()["nota"] == "Conteo"


def test_el_cajero_no_ajusta(client, headers_cajero, headers_auth, tracking):
    assert _ajustar(client, headers_cajero, tracking["id"], 5).status_code == 403
    assert client.get(f"{LOTES}{tracking['id']}", headers=headers_auth).json()["quantity"] == 10


def test_no_se_ajusta_el_lote_de_otra_empresa(client, headers_otra_empresa, headers_auth, tracking):
    assert _ajustar(client, headers_otra_empresa, tracking["id"], 5).status_code == 404
    assert client.get(f"{LOTES}{tracking['id']}", headers=headers_auth).json()["quantity"] == 10


def test_ajuste_de_lote_inexistente_da_404(client, headers_auth):
    assert _ajustar(client, headers_auth, 999999, 5).status_code == 404


def test_la_suma_de_los_movimientos_es_igual_a_la_cantidad(client, headers_auth, db, tracking):
    for cantidad in (7, -3, -14, 20, -1):
        assert _ajustar(client, headers_auth, tracking["id"], cantidad).status_code == 201
    # Uno que no pasa no debe dejar rastro.
    assert _ajustar(client, headers_auth, tracking["id"], -500).status_code == 409

    db.expire_all()
    lote = db.get(Tracking, tracking["id"])
    assert lote.quantity == 19
    assert _suma_de_movimientos(db, tracking["id"]) == lote.quantity
    # El saldo del último movimiento también coincide.
    ultimo = client.get(MOVIMIENTOS, params={"tracking_id": tracking["id"], "limite": 1}, headers=headers_auth).json()
    assert ultimo[0]["saldo"] == 19


# --- Stock del producto ---


def test_el_producto_trae_el_stock_de_todos_sus_lotes(client, headers_auth, product, tracking):
    _crear_lote(client, headers_auth, product["id"], "L-002", 7)
    otro = _crear_lote(client, headers_auth, product["id"], "L-003", 3)
    _ajustar(client, headers_auth, otro["id"], -1)

    uno = client.get(f"/products/{product['id']}", headers=headers_auth).json()
    lista = client.get("/products/", headers=headers_auth).json()

    assert uno["stock"] == 19
    assert lista[0]["stock"] == 19


def test_producto_sin_lotes_tiene_stock_cero(client, headers_auth, product):
    assert client.get(f"/products/{product['id']}", headers=headers_auth).json()["stock"] == 0


def test_el_cajero_tambien_ve_el_stock(client, headers_cajero, product, tracking):
    assert client.get(f"/products/{product['id']}", headers=headers_cajero).json()["stock"] == 10


def test_el_stock_no_se_puede_mandar_al_crear_el_producto(client, headers_auth, supplier):
    cuerpo = {"name": "X", "unit": "u", "supplier_id": supplier["id"], "price": 1, "stock": 500}

    assert client.post("/products/", json=cuerpo, headers=headers_auth).json()["stock"] == 0


# --- Eliminar un lote ---


def test_eliminar_un_lote_con_solo_su_entrada(client, headers_auth, db, tracking):
    assert client.delete(f"{LOTES}{tracking['id']}", headers=headers_auth).status_code == 204

    assert db.scalar(select(func.count()).select_from(MovimientoInventario)) == 0


def test_un_lote_con_ajustes_no_se_elimina(client, headers_auth, tracking):
    _ajustar(client, headers_auth, tracking["id"], -10)

    respuesta = client.delete(f"{LOTES}{tracking['id']}", headers=headers_auth)

    assert respuesta.status_code == 409
    assert "ajusta su cantidad a 0" in respuesta.json()["detail"]
    assert client.get(f"{LOTES}{tracking['id']}", headers=headers_auth).status_code == 200


# --- Historial ---


def test_historial_del_mas_reciente_al_mas_viejo(client, headers_auth, tracking):
    _ajustar(client, headers_auth, tracking["id"], 1, "Primero")
    _ajustar(client, headers_auth, tracking["id"], 2, "Segundo")

    movimientos = client.get(MOVIMIENTOS, headers=headers_auth).json()

    assert [m["nota"] for m in movimientos] == ["Segundo", "Primero", None]


def test_historial_por_producto(client, headers_auth, supplier, product, tracking):
    otro = client.post(
        "/products/", json={"name": "Kumis", "unit": "u", "supplier_id": supplier["id"], "price": 1}, headers=headers_auth
    ).json()
    _crear_lote(client, headers_auth, otro["id"], "K-1", 2)

    del_producto = client.get(MOVIMIENTOS, params={"product_id": product["id"]}, headers=headers_auth).json()

    assert [m["tracking"]["batch"] for m in del_producto] == ["L-001"]


def test_historial_por_fechas(client, headers_auth, db, tracking):
    ahora = datetime.now(UTC)
    antes = (ahora - timedelta(days=1)).isoformat()
    despues = (ahora + timedelta(days=1)).isoformat()

    dentro = client.get(MOVIMIENTOS, params={"desde": antes, "hasta": despues}, headers=headers_auth).json()
    futuro = client.get(MOVIMIENTOS, params={"desde": despues}, headers=headers_auth).json()
    pasado = client.get(MOVIMIENTOS, params={"hasta": antes}, headers=headers_auth).json()

    assert len(dentro) == 1
    assert futuro == []
    assert pasado == []


def test_historial_con_limite(client, headers_auth, tracking):
    for _ in range(3):
        _ajustar(client, headers_auth, tracking["id"], 1)

    assert len(client.get(MOVIMIENTOS, params={"limite": 2}, headers=headers_auth).json()) == 2


@pytest.mark.parametrize("params", [{"limite": 0}, {"limite": 1001}, {"desde": "ayer"}, {"tracking_id": 0}])
def test_historial_parametros_invalidos(client, headers_auth, params):
    assert client.get(MOVIMIENTOS, params=params, headers=headers_auth).status_code == 422


def test_historial_no_muestra_otra_empresa(client, headers_otra_empresa, tracking):
    """p030: ni el listado ni el filtro por un lote ajeno devuelven nada."""
    assert client.get(MOVIMIENTOS, headers=headers_otra_empresa).json() == []
    ajeno = client.get(MOVIMIENTOS, params={"tracking_id": tracking["id"]}, headers=headers_otra_empresa)
    assert ajeno.json() == []


def test_historial_necesita_sesion(client):
    assert client.get(MOVIMIENTOS).status_code == 401

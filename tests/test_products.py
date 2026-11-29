from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.crud import product as crud_product
from app.models.product import Product
from app.models.supplier import Supplier
from app.models.tracking import Tracking

URL = "/products/"


# Lo que devuelve la API en los campos opcionales que no se mandan (f011).
POR_DEFECTO = {"barcode": None, "sku": None, "cost": None, "active": True, "aplica_iva": True, "stock": 0}


def _datos(supplier_id, **cambios):
    return {"name": "Queso", "unit": "kg", "supplier_id": supplier_id, "price": 3000} | cambios


# --- POST /products ---


def test_crear_product(client, headers_auth, supplier):
    respuesta = client.post(URL, json=_datos(supplier["id"]), headers=headers_auth)

    assert respuesta.status_code == 201
    cuerpo = respuesta.json()
    assert isinstance(cuerpo["id"], int)
    assert cuerpo | {"id": None, "created_at": None} == _datos(supplier["id"]) | POR_DEFECTO | {
        "id": None,
        "created_at": None,
    }


def test_crear_product_ya_no_tiene_lote_fecha_ni_cantidad(client, headers_auth, supplier):
    """Lote y fecha viven en el seguimiento y la cantidad ya no existe: se ignoran aquí."""
    datos = _datos(supplier["id"]) | {"batch": "X-1", "due_date": "2027-01-01", "quantity": 5}

    cuerpo = client.post(URL, json=datos, headers=headers_auth).json()

    assert "batch" not in cuerpo
    assert "due_date" not in cuerpo
    assert "quantity" not in cuerpo
    assert "total_quantity" not in cuerpo


def test_crear_product_sin_token(client, supplier):
    respuesta = client.post(URL, json=_datos(supplier["id"]))

    assert respuesta.status_code == 401


def test_crear_product_supplier_inexistente(client, headers_auth):
    respuesta = client.post(URL, json=_datos(999999), headers=headers_auth)

    assert respuesta.status_code == 404
    assert respuesta.json()["detail"] == "Proveedor no encontrado"


def test_crear_product_supplier_de_otra_empresa(client, supplier, headers_otra_empresa):
    respuesta = client.post(URL, json=_datos(supplier["id"]), headers=headers_otra_empresa)

    assert respuesta.status_code == 404


def test_crear_product_falta_campo(client, headers_auth, supplier):
    datos = _datos(supplier["id"])
    del datos["unit"]

    respuesta = client.post(URL, json=datos, headers=headers_auth)

    assert respuesta.status_code == 422


# --- GET /products ---


def test_listar_products_solo_de_mi_empresa(client, headers_auth, product, headers_otra_empresa):
    otro_supplier = client.post(
        "/suppliers/", json={"name": "Ajeno"}, headers=headers_otra_empresa
    ).json()
    client.post(URL, json=_datos(otro_supplier["id"]), headers=headers_otra_empresa)

    respuesta = client.get(URL, headers=headers_auth)

    assert respuesta.status_code == 200
    assert respuesta.json() == [product]


def test_listar_products_por_supplier(client, headers_auth, supplier, product):
    otro_supplier = client.post("/suppliers/", json={"name": "Otro"}, headers=headers_auth).json()
    client.post(URL, json=_datos(otro_supplier["id"]), headers=headers_auth)

    respuesta = client.get(URL, params={"supplier_id": supplier["id"]}, headers=headers_auth)

    assert respuesta.status_code == 200
    assert respuesta.json() == [product]


def test_obtener_product(client, headers_auth, product):
    respuesta = client.get(f"{URL}{product['id']}", headers=headers_auth)

    assert respuesta.status_code == 200
    assert respuesta.json() == product


def test_obtener_product_inexistente(client, headers_auth):
    respuesta = client.get(f"{URL}999999", headers=headers_auth)

    assert respuesta.status_code == 404
    assert respuesta.json()["detail"] == "Producto no encontrado"


def test_obtener_product_de_otra_empresa(client, product, headers_otra_empresa):
    respuesta = client.get(f"{URL}{product['id']}", headers=headers_otra_empresa)

    assert respuesta.status_code == 404


@pytest.mark.parametrize("metodo", ["get", "patch", "delete"])
def test_product_id_fuera_de_rango(client, headers_auth, metodo):
    kwargs = {"json": {"name": "X"}} if metodo == "patch" else {}

    respuesta = getattr(client, metodo)(f"{URL}99999999999", headers=headers_auth, **kwargs)

    assert respuesta.status_code == 422


def test_listar_products_supplier_id_fuera_de_rango(client, headers_auth):
    respuesta = client.get(f"{URL}?supplier_id=99999999999", headers=headers_auth)

    assert respuesta.status_code == 422


def test_crear_product_supplier_id_fuera_de_rango(client, headers_auth):
    respuesta = client.post(URL, json=_datos(99999999999), headers=headers_auth)

    assert respuesta.status_code == 422


def test_crear_product_carrera_supplier_eliminado(client, headers_auth, monkeypatch):
    """Simula que el proveedor se eliminó entre la validación y el commit."""
    monkeypatch.setattr(crud_product.crud_supplier, "obtener", lambda *args: None)

    respuesta = client.post(URL, json=_datos(999999), headers=headers_auth)

    assert respuesta.status_code == 404
    assert respuesta.json()["detail"] == "Proveedor no encontrado"


# --- PUT /products/{id} ---


def test_actualizar_product(client, headers_auth, supplier, product):
    nuevos = _datos(supplier["id"], name="Yogur", unit="unidad")

    respuesta = client.put(f"{URL}{product['id']}", json=nuevos, headers=headers_auth)

    assert respuesta.status_code == 200
    assert respuesta.json() == nuevos | POR_DEFECTO | {
        "id": product["id"],
        "created_at": product["created_at"],
    }


def test_actualizar_product_falta_campo(client, headers_auth, product):
    respuesta = client.put(f"{URL}{product['id']}", json={"name": "Solo nombre"}, headers=headers_auth)

    assert respuesta.status_code == 422


# --- PATCH /products/{id} ---


def test_patch_product_unit(client, headers_auth, product):
    respuesta = client.patch(f"{URL}{product['id']}", json={"unit": "ml"}, headers=headers_auth)

    assert respuesta.status_code == 200
    assert respuesta.json() == product | {"unit": "ml"}


def test_patch_product_null_en_obligatorio(client, headers_auth, product):
    respuesta = client.patch(f"{URL}{product['id']}", json={"name": None}, headers=headers_auth)

    assert respuesta.status_code == 422


def test_patch_product_cambiar_supplier(client, headers_auth, product):
    otro = client.post("/suppliers/", json={"name": "Otro"}, headers=headers_auth).json()

    respuesta = client.patch(
        f"{URL}{product['id']}", json={"supplier_id": otro["id"]}, headers=headers_auth
    )

    assert respuesta.status_code == 200
    assert respuesta.json()["supplier_id"] == otro["id"]


def test_patch_product_supplier_de_otra_empresa(client, headers_auth, product, headers_otra_empresa):
    ajeno = client.post("/suppliers/", json={"name": "Ajeno"}, headers=headers_otra_empresa).json()

    respuesta = client.patch(
        f"{URL}{product['id']}", json={"supplier_id": ajeno["id"]}, headers=headers_auth
    )

    assert respuesta.status_code == 404
    assert client.get(f"{URL}{product['id']}", headers=headers_auth).json() == product


def test_patch_product_de_otra_empresa(client, headers_auth, product, headers_otra_empresa):
    respuesta = client.patch(
        f"{URL}{product['id']}", json={"name": "Hackeado"}, headers=headers_otra_empresa
    )

    assert respuesta.status_code == 404
    assert client.get(f"{URL}{product['id']}", headers=headers_auth).json() == product


# --- DELETE /products/{id} ---


def test_eliminar_product(client, headers_auth, supplier, product):
    respuesta = client.delete(f"{URL}{product['id']}", headers=headers_auth)

    assert respuesta.status_code == 204
    assert client.get(f"{URL}{product['id']}", headers=headers_auth).status_code == 404
    # Sin productos, el proveedor ya se puede eliminar
    assert client.delete(f"/suppliers/{supplier['id']}", headers=headers_auth).status_code == 204


def test_eliminar_product_con_seguimientos(client, headers_auth, product, tracking):
    respuesta = client.delete(f"{URL}{product['id']}", headers=headers_auth)

    assert respuesta.status_code == 409
    assert respuesta.json()["detail"] == "El producto tiene seguimientos asociados"
    assert client.get(f"{URL}{product['id']}", headers=headers_auth).status_code == 200


def test_eliminar_product_tras_borrar_sus_seguimientos(client, headers_auth, product, tracking):
    client.delete(f"/trackings/{tracking['id']}", headers=headers_auth)

    assert client.delete(f"{URL}{product['id']}", headers=headers_auth).status_code == 204


def test_eliminar_product_carrera_con_nuevo_seguimiento(
    client, headers_auth, product, tracking, monkeypatch
):
    """Simula que el seguimiento se creó entre la verificación y el commit."""
    monkeypatch.setattr(crud_product, "_tiene_seguimientos", lambda db, product_id: False)

    respuesta = client.delete(f"{URL}{product['id']}", headers=headers_auth)

    assert respuesta.status_code == 409
    assert client.get(f"{URL}{product['id']}", headers=headers_auth).status_code == 200


def test_eliminar_product_de_otra_empresa(client, headers_auth, product, headers_otra_empresa):
    respuesta = client.delete(f"{URL}{product['id']}", headers=headers_otra_empresa)

    assert respuesta.status_code == 404
    assert client.get(f"{URL}{product['id']}", headers=headers_auth).status_code == 200


# --- Eliminar la empresa ---


def test_eliminar_empresa_borra_sus_suppliers_products_y_trackings(
    client, db, empresa_existente, headers_auth, tracking
):
    respuesta = client.delete(f"/empresas/{empresa_existente['id']}", headers=headers_auth)

    assert respuesta.status_code == 204
    db.expire_all()
    assert db.scalars(select(Supplier)).all() == []
    assert db.scalars(select(Product)).all() == []
    assert db.scalars(select(Tracking)).all() == []


# --- created_at ---


def test_crear_product_devuelve_created_at(client, headers_auth, supplier):
    antes = datetime.now(UTC)

    cuerpo = client.post(URL, json=_datos(supplier["id"]), headers=headers_auth).json()

    creado = datetime.fromisoformat(cuerpo["created_at"])
    assert abs(creado - antes) < timedelta(minutes=1)


def test_created_at_no_lo_puede_poner_el_cliente(client, headers_auth, supplier):
    datos = _datos(supplier["id"]) | {"created_at": "2000-01-01T00:00:00Z"}

    cuerpo = client.post(URL, json=datos, headers=headers_auth).json()

    assert not cuerpo["created_at"].startswith("2000")


def test_actualizar_product_no_cambia_created_at(client, headers_auth, supplier, product):
    respuesta = client.put(
        f"{URL}{product['id']}",
        json=_datos(supplier["id"]) | {"created_at": "2000-01-01T00:00:00Z"},
        headers=headers_auth,
    )

    assert respuesta.json()["created_at"] == product["created_at"]


# --- f011 · p016: precio, códigos, búsqueda y activo ---


def _crear(client, headers, supplier_id, **cambios):
    respuesta = client.post(URL, json=_datos(supplier_id, **cambios), headers=headers)
    assert respuesta.status_code == 201, respuesta.text
    return respuesta.json()


def test_crear_product_con_todos_los_campos(client, headers_auth, supplier):
    datos = _datos(
        supplier["id"], barcode="7701234567890", sku="QS-01", cost=2100, active=False, aplica_iva=False
    )

    cuerpo = client.post(URL, json=datos, headers=headers_auth).json()

    assert {campo: cuerpo[campo] for campo in datos} == datos


def test_crear_product_sin_precio_da_422(client, headers_auth, supplier):
    datos = _datos(supplier["id"])
    del datos["price"]

    assert client.post(URL, json=datos, headers=headers_auth).status_code == 422


def test_precio_cero_es_valido(client, headers_auth, supplier):
    """Queda "sin precio": se guarda, pero no se podrá vender (f014)."""
    assert _crear(client, headers_auth, supplier["id"], price=0)["price"] == 0


@pytest.mark.parametrize(
    "campo, valor",
    [
        ("price", -1),
        ("price", 12.5),
        ("price", "mil"),
        ("price", 2_000_000_001),
        ("cost", -5),
        ("cost", 3.7),
        ("barcode", "770 123"),
        ("barcode", "7" * 51),
        ("sku", "S" * 51),
    ],
)
def test_crear_product_valores_invalidos(client, headers_auth, supplier, campo, valor):
    respuesta = client.post(URL, json=_datos(supplier["id"], **{campo: valor}), headers=headers_auth)

    assert respuesta.status_code == 422


def test_codigo_y_sku_vacios_quedan_en_null(client, headers_auth, supplier):
    cuerpo = _crear(client, headers_auth, supplier["id"], barcode="  ", sku="")

    assert cuerpo["barcode"] is None
    assert cuerpo["sku"] is None


def test_codigo_se_guarda_sin_espacios_a_los_lados(client, headers_auth, supplier):
    assert _crear(client, headers_auth, supplier["id"], barcode=" 123 ")["barcode"] == "123"


def test_codigo_de_barras_repetido_en_la_empresa_da_409(client, headers_auth, supplier):
    _crear(client, headers_auth, supplier["id"], barcode="7701")

    respuesta = client.post(
        URL, json=_datos(supplier["id"], name="Otro", barcode="7701"), headers=headers_auth
    )

    assert respuesta.status_code == 409
    assert respuesta.json()["detail"] == "El código de barras '7701' ya lo tiene otro producto"


def test_codigo_repetido_al_editar_da_409(client, headers_auth, supplier, product):
    _crear(client, headers_auth, supplier["id"], barcode="7701")

    respuesta = client.patch(f"{URL}{product['id']}", json={"barcode": "7701"}, headers=headers_auth)

    assert respuesta.status_code == 409
    assert client.get(f"{URL}{product['id']}", headers=headers_auth).json()["barcode"] is None


def test_editar_conservando_su_propio_codigo(client, headers_auth, supplier):
    creado = _crear(client, headers_auth, supplier["id"], barcode="7701")

    respuesta = client.put(
        f"{URL}{creado['id']}", json=_datos(supplier["id"], name="Queso fresco", barcode="7701"),
        headers=headers_auth,
    )

    assert respuesta.status_code == 200


def test_varios_productos_sin_codigo(client, headers_auth, supplier):
    _crear(client, headers_auth, supplier["id"])
    _crear(client, headers_auth, supplier["id"], name="Otro")


def test_mismo_codigo_en_otra_empresa(client, headers_auth, supplier, headers_otra_empresa):
    """p030: el código es único por empresa, no en todo el sistema."""
    _crear(client, headers_auth, supplier["id"], barcode="7701")
    ajeno = client.post("/suppliers/", json={"name": "Ajeno"}, headers=headers_otra_empresa).json()

    _crear(client, headers_otra_empresa, ajeno["id"], barcode="7701")


def test_codigo_repetido_en_carrera_da_409(client, headers_auth, supplier, monkeypatch):
    """Otra petición usó el código entre la verificación y el commit: la base lo frena."""
    _crear(client, headers_auth, supplier["id"], barcode="7701")
    monkeypatch.setattr(crud_product, "_verificar_codigo_libre", lambda *args: None)

    respuesta = client.post(URL, json=_datos(supplier["id"], barcode="7701"), headers=headers_auth)

    assert respuesta.status_code == 409


def test_buscar_por_codigo_de_barras_devuelve_uno(client, headers_auth, supplier):
    buscado = _crear(client, headers_auth, supplier["id"], barcode="7701")
    _crear(client, headers_auth, supplier["id"], name="Parecido", barcode="77012")

    respuesta = client.get(URL, params={"barcode": "7701"}, headers=headers_auth)

    assert respuesta.status_code == 200
    assert [p["id"] for p in respuesta.json()] == [buscado["id"]]


def test_buscar_por_codigo_inexistente_devuelve_lista_vacia(client, headers_auth, product):
    assert client.get(URL, params={"barcode": "000"}, headers=headers_auth).json() == []


def test_buscar_por_codigo_no_ve_otra_empresa(client, headers_auth, supplier, headers_otra_empresa):
    _crear(client, headers_auth, supplier["id"], barcode="7701")

    assert client.get(URL, params={"barcode": "7701"}, headers=headers_otra_empresa).json() == []


@pytest.mark.parametrize("texto", ["queso", "QUES", "qs-0", "7701"])
def test_buscar_q_por_nombre_sku_o_codigo(client, headers_auth, supplier, texto):
    buscado = _crear(client, headers_auth, supplier["id"], name="Queso", sku="QS-01", barcode="7701")
    _crear(client, headers_auth, supplier["id"], name="Leche", sku="LC-01", barcode="8800")

    respuesta = client.get(URL, params={"q": texto}, headers=headers_auth)

    assert [p["id"] for p in respuesta.json()] == [buscado["id"]]


def test_buscar_q_trata_comodines_como_texto(client, headers_auth, supplier):
    _crear(client, headers_auth, supplier["id"], name="Queso")

    assert client.get(URL, params={"q": "%"}, headers=headers_auth).json() == []
    assert client.get(URL, params={"q": "_"}, headers=headers_auth).json() == []


def test_buscar_q_vacio_devuelve_todos(client, headers_auth, supplier, product):
    assert len(client.get(URL, params={"q": "  "}, headers=headers_auth).json()) == 1


def test_filtrar_activos_e_inactivos(client, headers_auth, supplier, product):
    inactivo = _crear(client, headers_auth, supplier["id"], name="Viejo", active=False)

    activos = client.get(URL, params={"active": "true"}, headers=headers_auth).json()
    inactivos = client.get(URL, params={"active": "false"}, headers=headers_auth).json()

    assert [p["id"] for p in activos] == [product["id"]]
    assert [p["id"] for p in inactivos] == [inactivo["id"]]


def test_filtros_se_combinan(client, headers_auth, supplier):
    _crear(client, headers_auth, supplier["id"], name="Queso viejo", active=False)
    activo = _crear(client, headers_auth, supplier["id"], name="Queso nuevo")

    respuesta = client.get(URL, params={"q": "queso", "active": "true"}, headers=headers_auth)

    assert [p["id"] for p in respuesta.json()] == [activo["id"]]


def test_desactivar_y_activar_con_patch(client, headers_auth, product):
    url = f"{URL}{product['id']}"

    assert client.patch(url, json={"active": False}, headers=headers_auth).json()["active"] is False
    assert client.patch(url, json={"active": True}, headers=headers_auth).json()["active"] is True


@pytest.mark.parametrize("campo", ["barcode", "sku", "cost"])
def test_patch_null_borra_los_opcionales(client, headers_auth, supplier, campo):
    creado = _crear(client, headers_auth, supplier["id"], barcode="7701", sku="QS", cost=10)

    respuesta = client.patch(f"{URL}{creado['id']}", json={campo: None}, headers=headers_auth)

    assert respuesta.status_code == 200
    assert respuesta.json()[campo] is None


@pytest.mark.parametrize("campo", ["price", "active", "aplica_iva"])
def test_patch_null_en_campos_obligatorios_nuevos(client, headers_auth, product, campo):
    respuesta = client.patch(f"{URL}{product['id']}", json={campo: None}, headers=headers_auth)

    assert respuesta.status_code == 422


def test_patch_precio(client, headers_auth, product):
    respuesta = client.patch(f"{URL}{product['id']}", json={"price": 5200}, headers=headers_auth)

    assert respuesta.json()["price"] == 5200


def test_put_sin_opcionales_los_devuelve_a_su_valor_por_defecto(client, headers_auth, supplier):
    creado = _crear(client, headers_auth, supplier["id"], barcode="7701", cost=10, active=False)

    cuerpo = client.put(f"{URL}{creado['id']}", json=_datos(supplier["id"]), headers=headers_auth).json()

    assert {campo: cuerpo[campo] for campo in POR_DEFECTO} == POR_DEFECTO


# --- f011: el costo solo lo ve el administrador ---


def test_admin_ve_el_costo(client, headers_auth, supplier):
    creado = _crear(client, headers_auth, supplier["id"], cost=2100)

    assert client.get(f"{URL}{creado['id']}", headers=headers_auth).json()["cost"] == 2100
    assert client.get(URL, headers=headers_auth).json()[0]["cost"] == 2100


def test_cajero_no_ve_el_costo(client, headers_auth, headers_cajero, supplier):
    creado = _crear(client, headers_auth, supplier["id"], cost=2100)

    uno = client.get(f"{URL}{creado['id']}", headers=headers_cajero).json()
    lista = client.get(URL, headers=headers_cajero).json()

    assert "cost" not in uno
    assert "cost" not in lista[0]
    # El precio de venta sí lo ve.
    assert uno["price"] == 3000


def test_cajero_no_ve_el_costo_en_la_busqueda(client, headers_auth, headers_cajero, supplier):
    _crear(client, headers_auth, supplier["id"], cost=2100, barcode="7701")

    encontrado = client.get(URL, params={"barcode": "7701"}, headers=headers_cajero).json()

    assert "cost" not in encontrado[0]


def test_seguimiento_no_expone_el_costo(client, headers_cajero, product, tracking):
    cuerpo = client.get(f"/trackings/{tracking['id']}", headers=headers_cajero).json()

    assert "cost" not in cuerpo["product"]

"""p014 · Matriz de permisos por rol (f010).

Cada endpoint de la app con el token de un cajero. Lo que es solo de
administradores responde 403 y no cambia nada; lo demás funciona igual.
Al agregar endpoints nuevos (f011 en adelante), se agregan aquí.
"""

import pytest

from app.models.cliente import Cliente
from app.models.product import Product
from app.models.supplier import Supplier
from app.models.tracking import Tracking

MENSAJE = "Esta acción es solo para los administradores de la empresa"


@pytest.fixture
def cliente_uno(client, headers_auth):
    """Un cliente de "Empresa Uno" (f013). Pasaporte: _armar convierte a int los textos de solo dígitos."""
    cuerpo = {"tipo_documento": "PAS", "numero_documento": "AB123", "nombre": "Cliente Uno"}
    respuesta = client.post("/clientes/", json=cuerpo, headers=headers_auth)
    assert respuesta.status_code == 201
    return respuesta.json()


@pytest.fixture
def pedido_uno(client, headers_auth, product, tracking):
    """Un pedido en borrador de "Empresa Uno" (f014). Antes, 10 unidades de "Leche" (f031)."""
    client.post(f"/products/{product['id']}/entradas", json={"cantidad": 10}, headers=headers_auth)
    cuerpo = {"tipo": "mostrador", "items": [{"product_id": product["id"], "cantidad": 1}]}
    respuesta = client.post("/pedidos/", json=cuerpo, headers=headers_auth)
    assert respuesta.status_code == 201
    return respuesta.json()


@pytest.fixture
def ids(empresa_existente, admin_uno, cajero, supplier, product, tracking, cliente_uno, pedido_uno):
    """Ids de los recursos de "Empresa Uno" que se usan en las rutas."""
    return {
        "empresa": empresa_existente["id"],
        "admin": admin_uno.id,
        "cajero": cajero.id,
        "supplier": supplier["id"],
        "product": product["id"],
        "tracking": tracking["id"],
        "cliente": cliente_uno["id"],
        "pedido": pedido_uno["id"],
    }


# (método, ruta, cuerpo) que el cajero NO puede usar.
SOLO_ADMIN = [
    ("GET", "/auth/planes", None),
    ("PUT", "/empresas/{empresa}", {"nombre": "Hackeada"}),
    ("PATCH", "/empresas/{empresa}", {"nombre": "Hackeada"}),
    ("DELETE", "/empresas/{empresa}", None),
    ("POST", "/suppliers/", {"name": "Nuevo"}),
    ("PUT", "/suppliers/{supplier}", {"name": "Cambio"}),
    ("PATCH", "/suppliers/{supplier}", {"name": "Cambio"}),
    ("DELETE", "/suppliers/{supplier}", None),
    ("POST", "/products/", {"name": "Nuevo", "unit": "u", "supplier_id": "{supplier}", "price": 1}),
    ("PUT", "/products/{product}", {"name": "Cambio", "unit": "u", "supplier_id": "{supplier}", "price": 1}),
    ("PATCH", "/products/{product}", {"name": "Cambio"}),
    ("DELETE", "/products/{product}", None),
    ("PUT", "/trackings/{tracking}", {"batch": "X-1", "due_date": None, "product_id": "{product}"}),
    ("PATCH", "/trackings/{tracking}", {"batch": "X-1"}),
    ("DELETE", "/trackings/{tracking}", None),
    ("POST", "/products/{product}/ajustes", {"cantidad": 5, "motivo": "Conteo"}),
    ("GET", "/usuarios/", None),
    ("POST", "/usuarios/", {"nombre": "Yo", "usuario": "yo_admin", "contrasena": "clave-1234", "rol": "admin", "correo": "yo@empresa.co"}),
    ("GET", "/usuarios/{admin}", None),
    ("PUT", "/usuarios/{cajero}", {"nombre": "Yo", "usuario": "cajero_uno", "rol": "admin", "activo": True, "correo": "yo@empresa.co"}),
    ("PATCH", "/usuarios/{cajero}", {"rol": "admin", "correo": "yo@empresa.co"}),
    ("POST", "/usuarios/{admin}/restablecer-contrasena", {"contrasena_nueva": "hackeada-1"}),
    # f013: el cajero no desactiva ni elimina clientes.
    ("PATCH", "/clientes/{cliente}", {"activo": False}),
    ("DELETE", "/clientes/{cliente}", None),
]

# (método, ruta, cuerpo, status) que el cajero SÍ puede usar.
PERMITIDO = [
    ("GET", "/auth/me", None, 200),
    ("GET", "/auth/plan", None, 200),
    ("GET", "/empresas/{empresa}", None, 200),
    ("GET", "/suppliers/", None, 200),  # lectura: la usan los filtros de Seguimiento
    ("GET", "/suppliers/{supplier}", None, 200),
    ("GET", "/products/", None, 200),
    ("GET", "/products/{product}", None, 200),
    ("GET", "/trackings/", None, 200),
    ("GET", "/trackings/{tracking}", None, 200),
    ("POST", "/trackings/", {"batch": "CAJ-1", "due_date": "2027-01-01", "product_id": "{product}", "quantity": 3}, 201),
    ("GET", "/inventario/movimientos", None, 200),
    # f031: el cajero registra entradas (llegó mercancía), pero no ajusta.
    ("POST", "/products/{product}/entradas", {"cantidad": 2}, 201),
    # f013: el cajero crea, edita y busca clientes.
    ("GET", "/clientes/", None, 200),
    ("GET", "/clientes/{cliente}", None, 200),
    ("POST", "/clientes/", {"tipo_documento": "PAS", "numero_documento": "CAJ99", "nombre": "Nuevo"}, 201),
    ("PUT", "/clientes/{cliente}", {"tipo_documento": "PAS", "numero_documento": "AB123", "nombre": "Cambio"}, 200),
    ("PATCH", "/clientes/{cliente}", {"telefono": "300 123 4567"}, 200),
    # f014: el cajero crea pedidos, edita borradores y cambia estados (este, en borrador, da 409).
    ("GET", "/pedidos/", None, 200),
    ("GET", "/pedidos/{pedido}", None, 200),
    ("POST", "/pedidos/", {"tipo": "mostrador", "items": [{"product_id": "{product}", "cantidad": 1}]}, 201),
    ("PUT", "/pedidos/{pedido}", {"tipo": "mostrador", "items": [{"product_id": "{product}", "cantidad": 2}]}, 200),
    ("POST", "/pedidos/{pedido}/estado", {"estado": "en_camino"}, 409),
    # f016/f017: el cajero factura y cobra (aquí la empresa no tiene NIT: 409 de datos, no de permiso).
    ("POST", "/pedidos/{pedido}/facturar", {"pagos": []}, 409),
    ("GET", "/facturas/", None, 200),
    ("POST", "/facturas/999999/pagos", {"pagos": [{"metodo": "tarjeta", "monto": 1}]}, 404),
]


def _armar(texto_o_cuerpo, ids):
    """Reemplaza "{product}", "{supplier}"… por los ids reales (en la ruta y en el cuerpo)."""
    if texto_o_cuerpo is None:
        return None
    if isinstance(texto_o_cuerpo, str):
        texto = texto_o_cuerpo.format(**ids)
        return int(texto) if texto.isdigit() else texto
    if isinstance(texto_o_cuerpo, list):
        return [_armar(valor, ids) for valor in texto_o_cuerpo]
    if isinstance(texto_o_cuerpo, dict):
        return {campo: _armar(valor, ids) for campo, valor in texto_o_cuerpo.items()}
    return texto_o_cuerpo


def _pedir(client, metodo, ruta, cuerpo, headers):
    return client.request(metodo, ruta, json=cuerpo, headers=headers)


@pytest.mark.parametrize(("metodo", "ruta", "cuerpo"), SOLO_ADMIN, ids=[f"{m} {r}" for m, r, _ in SOLO_ADMIN])
def test_el_cajero_no_puede(client, ids, headers_cajero, metodo, ruta, cuerpo):
    respuesta = _pedir(client, metodo, _armar(ruta, ids), _armar(cuerpo, ids), headers_cajero)

    assert respuesta.status_code == 403
    assert respuesta.json()["detail"] == MENSAJE


@pytest.mark.parametrize(
    ("metodo", "ruta", "cuerpo", "status"), PERMITIDO, ids=[f"{m} {r}" for m, r, _, _ in PERMITIDO]
)
def test_el_cajero_si_puede(client, ids, headers_cajero, metodo, ruta, cuerpo, status):
    respuesta = _pedir(client, metodo, _armar(ruta, ids), _armar(cuerpo, ids), headers_cajero)

    assert respuesta.status_code == status


@pytest.mark.parametrize(("metodo", "ruta", "cuerpo"), SOLO_ADMIN, ids=[f"{m} {r}" for m, r, _ in SOLO_ADMIN])
def test_el_admin_si_puede(client, ids, headers_auth, metodo, ruta, cuerpo):
    """Lo que el cajero no puede, el administrador sí: nunca 401 ni 403.

    Puede haber otra regla que lo frene (ej. 409 al borrar un proveedor con productos).
    """
    # Restablecer la propia contraseña no se permite: se prueba con la del cajero.
    ruta = ruta.replace("{admin}/restablecer", "{cajero}/restablecer")
    respuesta = _pedir(client, metodo, _armar(ruta, ids), _armar(cuerpo, ids), headers_auth)

    assert respuesta.status_code in (200, 201, 204, 409), respuesta.text


def test_lo_que_el_cajero_no_puede_no_cambia_nada(client, db, ids, headers_cajero):
    for metodo, ruta, cuerpo in SOLO_ADMIN:
        _pedir(client, metodo, _armar(ruta, ids), _armar(cuerpo, ids), headers_cajero)

    db.expire_all()
    assert db.get(Supplier, ids["supplier"]).name == "Proveedor Uno"
    assert db.get(Product, ids["product"]).name == "Leche"
    assert db.get(Tracking, ids["tracking"]).batch == "L-001"
    assert db.get(Tracking, ids["tracking"]).quantity == 10
    assert db.get(Product, ids["product"]).stock == 10
    assert db.query(Supplier).count() == 1
    assert db.get(Cliente, ids["cliente"]).activo is True


def test_el_cajero_puede_leer_fotos(client, headers_cajero):
    """La lectura pasa el permiso: con un archivo que no es imagen, el error es de la foto (415)."""
    respuesta = client.post("/trackings/photo", files={"foto": ("x.txt", b"no soy una foto", "text/plain")}, headers=headers_cajero)

    assert respuesta.status_code == 415


def test_un_token_del_panel_no_sirve_en_la_app(client, db, empresa_existente):
    from app.crud import administrador as crud_admin
    from app.security import crear_token

    admin = crud_admin.crear(db, "Equipo", "equipo", "clave-equipo-1")
    token = crear_token(admin.id, 0, tipo="admin")

    assert client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_un_token_de_usuario_no_sirve_en_el_panel(client, headers_auth):
    assert client.get("/admin/empresas", headers=headers_auth).status_code == 401

"""p017 · IVA por empresa (f011): configuración y a qué productos se cobra.

El cálculo con redondeo dentro de la factura se prueba con f016.
"""

import pytest

from app.iva import porcentaje_aplicable
from app.models.empresa import Empresa
from app.models.product import Product


def _url(empresa):
    return f"/empresas/{empresa['id']}"


def _iva(cuerpo):
    return {campo: cuerpo[campo] for campo in ("iva_activo", "iva_porcentaje", "iva_todos")}


# --- Configuración por la API ---


def test_iva_desactivado_por_defecto(client, empresa_existente, headers_auth):
    cuerpo = client.get(_url(empresa_existente), headers=headers_auth).json()

    assert _iva(cuerpo) == {"iva_activo": False, "iva_porcentaje": None, "iva_todos": True}


def test_activar_iva_con_put(client, empresa_existente, headers_auth):
    datos = {"nombre": "Empresa Uno", "iva_activo": True, "iva_porcentaje": 19, "iva_todos": False}

    respuesta = client.put(_url(empresa_existente), json=datos, headers=headers_auth)

    assert respuesta.status_code == 200
    assert _iva(respuesta.json()) == {"iva_activo": True, "iva_porcentaje": 19, "iva_todos": False}


def test_la_sesion_trae_el_iva(client, empresa_existente, headers_cajero):
    """El cajero lo necesita para mostrar el total en el POS."""
    empresa = client.get("/auth/me", headers=headers_cajero).json()["empresa"]

    assert empresa["iva_activo"] is False


def test_activar_iva_sin_porcentaje_con_put_da_422(client, empresa_existente, headers_auth):
    datos = {"nombre": "Empresa Uno", "iva_activo": True}

    assert client.put(_url(empresa_existente), json=datos, headers=headers_auth).status_code == 422


@pytest.mark.parametrize("porcentaje", [-1, 101, 12.5, "diez"])
def test_porcentaje_fuera_de_rango_da_422(client, empresa_existente, headers_auth, porcentaje):
    respuesta = client.patch(
        _url(empresa_existente),
        json={"iva_activo": True, "iva_porcentaje": porcentaje},
        headers=headers_auth,
    )

    assert respuesta.status_code == 422


@pytest.mark.parametrize("porcentaje", [0, 100])
def test_porcentaje_en_los_limites(client, empresa_existente, headers_auth, porcentaje):
    respuesta = client.patch(
        _url(empresa_existente),
        json={"iva_activo": True, "iva_porcentaje": porcentaje},
        headers=headers_auth,
    )

    assert respuesta.status_code == 200


def test_activar_iva_sin_porcentaje_con_patch_da_422(client, empresa_existente, headers_auth):
    respuesta = client.patch(_url(empresa_existente), json={"iva_activo": True}, headers=headers_auth)

    assert respuesta.status_code == 422
    assert respuesta.json()["detail"] == "Para cobrar IVA hay que indicar el porcentaje"
    assert client.get(_url(empresa_existente), headers=headers_auth).json()["iva_activo"] is False


def test_desactivar_conserva_el_porcentaje_y_se_puede_reactivar(
    client, empresa_existente, headers_auth
):
    url = _url(empresa_existente)
    client.patch(url, json={"iva_activo": True, "iva_porcentaje": 19}, headers=headers_auth)

    apagado = client.patch(url, json={"iva_activo": False}, headers=headers_auth).json()
    encendido = client.patch(url, json={"iva_activo": True}, headers=headers_auth)

    assert apagado["iva_porcentaje"] == 19
    assert encendido.status_code == 200
    assert _iva(encendido.json()) == {"iva_activo": True, "iva_porcentaje": 19, "iva_todos": True}


def test_patch_solo_el_nombre_no_toca_el_iva(client, empresa_existente, headers_auth):
    url = _url(empresa_existente)
    client.patch(url, json={"iva_activo": True, "iva_porcentaje": 5}, headers=headers_auth)

    cuerpo = client.patch(url, json={"nombre": "Otro nombre"}, headers=headers_auth).json()

    assert _iva(cuerpo) == {"iva_activo": True, "iva_porcentaje": 5, "iva_todos": True}


def test_put_sin_campos_del_iva_lo_desactiva(client, empresa_existente, headers_auth):
    """PUT reemplaza todo: lo documentado es mandar siempre los campos del IVA."""
    url = _url(empresa_existente)
    client.patch(url, json={"iva_activo": True, "iva_porcentaje": 19}, headers=headers_auth)

    cuerpo = client.put(url, json={"nombre": "Empresa Uno"}, headers=headers_auth).json()

    assert cuerpo["iva_activo"] is False


def test_el_cajero_no_cambia_el_iva(client, empresa_existente, headers_cajero, headers_auth):
    respuesta = client.patch(
        _url(empresa_existente),
        json={"iva_activo": True, "iva_porcentaje": 19},
        headers=headers_cajero,
    )

    assert respuesta.status_code == 403
    assert client.get(_url(empresa_existente), headers=headers_auth).json()["iva_activo"] is False


def test_no_cambia_el_iva_de_otra_empresa(client, empresa_existente, headers_otra_empresa):
    respuesta = client.patch(
        _url(empresa_existente),
        json={"iva_activo": True, "iva_porcentaje": 19},
        headers=headers_otra_empresa,
    )

    assert respuesta.status_code == 403


# --- A qué productos se les cobra (regla pura) ---


def _empresa(activo, porcentaje, todos):
    return Empresa(nombre="X", iva_activo=activo, iva_porcentaje=porcentaje, iva_todos=todos)


@pytest.mark.parametrize(
    "activo, porcentaje, todos, aplica_iva, esperado",
    [
        # Desactivado: nunca, aunque haya porcentaje guardado.
        (False, None, True, True, 0),
        (False, 19, True, True, 0),
        (False, 19, False, True, 0),
        # Cobrar a todos: también a los que no están marcados.
        (True, 19, True, True, 19),
        (True, 19, True, False, 19),
        # Solo a los marcados.
        (True, 19, False, True, 19),
        (True, 19, False, False, 0),
        (True, 0, True, True, 0),
    ],
)
def test_porcentaje_aplicable(activo, porcentaje, todos, aplica_iva, esperado):
    product = Product(name="Queso", unit="kg", aplica_iva=aplica_iva)

    assert porcentaje_aplicable(_empresa(activo, porcentaje, todos), product) == esperado

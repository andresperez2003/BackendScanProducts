"""p020 · Pedidos y sus estados (f014).

Facturar el mostrador y confirmar el domicilio llegan con f016: para probar
en_camino y entregado, el pedido se deja en "confirmado" directo en la base.
"""

import pytest
from sqlalchemy import func, select

from app.iva import iva_de
from app.models.pedido import Pedido

URL = "/pedidos/"


@pytest.fixture
def leche(client, headers_auth, product):
    """"Leche" con precio 4.500 y 10 unidades (una entrada, f031)."""
    respuesta = client.post(f"/products/{product['id']}/entradas", json={"cantidad": 10}, headers=headers_auth)
    assert respuesta.status_code == 201
    return product


@pytest.fixture
def cliente_ana(client, headers_auth):
    cuerpo = {"tipo_documento": "CC", "numero_documento": "1020304050", "nombre": "Ana", "direccion": "Cra 7", "telefono": "300 111 2233"}
    return client.post("/clientes/", json=cuerpo, headers=headers_auth).json()


def _mostrador(product_id, cantidad=2, **cambios):
    return {"tipo": "mostrador", "items": [{"product_id": product_id, "cantidad": cantidad}]} | cambios


def _domicilio(product_id, cantidad=2, **cambios):
    datos = {
        "tipo": "domicilio",
        "items": [{"product_id": product_id, "cantidad": cantidad}],
        "direccion_entrega": "Calle 10 # 5-20",
        "telefono_contacto": "300 555 1234",
        "costo_envio": 5000,
    }
    return datos | cambios


def _crear(client, headers, datos):
    respuesta = client.post(URL, json=datos, headers=headers)
    assert respuesta.status_code == 201, respuesta.text
    return respuesta.json()


def _producto(client, headers, supplier_id, name, price, unidades, **extra):
    cuerpo = {"name": name, "unit": "u", "supplier_id": supplier_id, "price": price, "stock_inicial": unidades}
    return client.post("/products/", json=cuerpo | extra, headers=headers).json()


def _dejar_en(db, pedido_id, estado):
    """Pone el pedido en ese estado directo en la base (para los que aún no tienen ruta, ej. f016)."""
    pedido = db.get(Pedido, pedido_id)
    pedido.estado = estado
    if estado == "cancelado":
        # f015: la base exige los datos de la cancelación.
        pedido.motivo_cancelacion = "Prueba"
        pedido.cancelado_por = pedido.usuario_id
        pedido.cancelado_en = func.now()
    db.commit()


def _estado(client, headers, pedido_id, estado):
    return client.post(f"{URL}{pedido_id}/estado", json={"estado": estado}, headers=headers)


# --- Crear ---


def test_crear_pedido_de_mostrador(client, headers_auth, admin_uno, leche):
    pedido = _crear(client, headers_auth, _mostrador(leche["id"]))

    assert (pedido["numero"], pedido["tipo"], pedido["estado"]) == (1, "mostrador", "borrador")
    assert pedido["usuario"]["id"] == admin_uno.id
    assert pedido["cliente"]["es_consumidor_final"] is True
    [item] = pedido["items"]
    assert item["product"] == {"id": leche["id"], "name": "Leche", "unit": "l"}
    assert (item["cantidad"], item["precio_unitario"], item["iva_porcentaje"]) == (2, 4500, 0)
    assert (item["subtotal"], item["iva"], item["total"]) == (9000, 0, 9000)
    assert (pedido["subtotal"], pedido["iva_total"], pedido["costo_envio"], pedido["total"]) == (9000, 0, 0, 9000)


def test_crear_pedido_a_domicilio(client, headers_auth, leche, cliente_ana):
    pedido = _crear(client, headers_auth, _domicilio(leche["id"], cliente_id=cliente_ana["id"]))

    assert pedido["cliente"]["nombre"] == "Ana"
    assert (pedido["direccion_entrega"], pedido["telefono_contacto"]) == ("Calle 10 # 5-20", "300 555 1234")
    assert pedido["total"] == 9000 + 5000


def test_el_cajero_crea_pedidos(client, headers_cajero, cajero, leche):
    assert _crear(client, headers_cajero, _mostrador(leche["id"]))["usuario"]["id"] == cajero.id


def test_el_numero_es_consecutivo_por_empresa(client, headers_auth, headers_otra_empresa, leche):
    assert [_crear(client, headers_auth, _mostrador(leche["id"], 1))["numero"] for _ in range(3)] == [1, 2, 3]

    proveedor = client.post("/suppliers/", json={"name": "P"}, headers=headers_otra_empresa).json()
    ajeno = _producto(client, headers_otra_empresa, proveedor["id"], "Pan", 100, 5)
    assert _crear(client, headers_otra_empresa, _mostrador(ajeno["id"], 1))["numero"] == 1


def test_crear_deja_la_creacion_en_el_historial(client, headers_auth, admin_uno, leche):
    pedido = _crear(client, headers_auth, _mostrador(leche["id"]))

    [creacion] = pedido["historial"]
    assert (creacion["estado_anterior"], creacion["estado_nuevo"]) == (None, "borrador")
    assert creacion["usuario"]["id"] == admin_uno.id


def test_iva_copiado_al_agregar_y_redondeado_por_item(client, headers_auth, empresa_existente, supplier):
    client.patch(f"/empresas/{empresa_existente['id']}", json={"iva_activo": True, "iva_porcentaje": 19, "iva_todos": False}, headers=headers_auth)
    con_iva = _producto(client, headers_auth, supplier["id"], "Gaseosa", 2350, 10)
    sin_iva = _producto(client, headers_auth, supplier["id"], "Arroz", 3000, 10, aplica_iva=False)

    pedido = _crear(client, headers_auth, {"tipo": "mostrador", "items": [{"product_id": con_iva["id"], "cantidad": 3}, {"product_id": sin_iva["id"], "cantidad": 1}]})

    gaseosa, arroz = pedido["items"]
    # 2350 × 3 = 7050; 19 % = 1339,5 → 1340
    assert (gaseosa["iva_porcentaje"], gaseosa["subtotal"], gaseosa["iva"]) == (19, 7050, 1340)
    assert (arroz["iva_porcentaje"], arroz["iva"]) == (0, 0)
    assert (pedido["subtotal"], pedido["iva_total"], pedido["total"]) == (10050, 1340, 11390)


def test_iva_de_redondea_al_peso():
    assert [iva_de(base, 19) for base in (100, 7050, 1, 3, 0)] == [19, 1340, 0, 1, 0]


# --- Validaciones al crear ---


@pytest.mark.parametrize("falta", ["direccion_entrega", "telefono_contacto"])
def test_domicilio_exige_direccion_y_telefono(client, headers_auth, leche, falta):
    datos = _domicilio(leche["id"])
    datos[falta] = "   "

    respuesta = client.post(URL, json=datos, headers=headers_auth)

    assert respuesta.status_code == 422
    assert "dirección de entrega y teléfono" in str(respuesta.json())


def test_mostrador_sin_costo_de_envio(client, headers_auth, leche):
    assert client.post(URL, json=_mostrador(leche["id"], costo_envio=3000), headers=headers_auth).status_code == 422


@pytest.mark.parametrize(
    "items",
    [[], [{"product_id": 1, "cantidad": 0}], [{"product_id": 1, "cantidad": 1.5}], [{"product_id": 1, "cantidad": 10_001}]],
)
def test_items_invalidos(client, headers_auth, items):
    assert client.post(URL, json={"tipo": "mostrador", "items": items}, headers=headers_auth).status_code == 422


def test_producto_repetido_en_el_pedido(client, headers_auth, leche):
    items = [{"product_id": leche["id"], "cantidad": 1}] * 2

    respuesta = client.post(URL, json={"tipo": "mostrador", "items": items}, headers=headers_auth)

    assert respuesta.status_code == 422
    assert "suma la cantidad" in str(respuesta.json())


def test_sin_stock_suficiente_da_409(client, headers_auth, leche):
    respuesta = client.post(URL, json=_mostrador(leche["id"], 11), headers=headers_auth)

    assert respuesta.status_code == 409
    assert respuesta.json() == {"detail": "No hay suficiente stock de Leche: quedan 10 l", "product_id": leche["id"]}


def test_justo_el_stock_que_hay(client, headers_auth, leche):
    assert client.post(URL, json=_mostrador(leche["id"], 10), headers=headers_auth).status_code == 201


def test_producto_sin_precio_o_inactivo_da_409(client, headers_auth, supplier):
    sin_precio = _producto(client, headers_auth, supplier["id"], "Croissant", 0, 5)
    inactivo = _producto(client, headers_auth, supplier["id"], "Avena", 100, 5, active=False)

    uno = client.post(URL, json=_mostrador(sin_precio["id"], 1), headers=headers_auth)
    otro = client.post(URL, json=_mostrador(inactivo["id"], 1), headers=headers_auth)

    assert (uno.status_code, otro.status_code) == (409, 409)
    assert "no tiene precio" in uno.json()["detail"]
    assert "inactivo" in otro.json()["detail"]


def test_un_producto_rechazado_no_deja_pedido(client, headers_auth, db, leche):
    client.post(URL, json=_mostrador(leche["id"], 99), headers=headers_auth)

    assert db.scalars(select(Pedido)).all() == []


def test_cliente_desactivado_da_409(client, headers_auth, leche, cliente_ana):
    client.patch(f"/clientes/{cliente_ana['id']}", json={"activo": False}, headers=headers_auth)

    respuesta = client.post(URL, json=_mostrador(leche["id"], cliente_id=cliente_ana["id"]), headers=headers_auth)

    assert respuesta.status_code == 409
    assert "desactivado" in respuesta.json()["detail"]


def test_producto_o_cliente_de_otra_empresa_da_404(client, headers_auth, headers_otra_empresa, leche, cliente_ana):
    proveedor = client.post("/suppliers/", json={"name": "P"}, headers=headers_otra_empresa).json()
    ajeno = _producto(client, headers_otra_empresa, proveedor["id"], "Pan", 100, 5)

    assert client.post(URL, json=_mostrador(ajeno["id"]), headers=headers_auth).status_code == 404
    assert client.post(URL, json=_mostrador(leche["id"], cliente_id=cliente_ana["id"]), headers=headers_otra_empresa).status_code == 404


# --- Editar (solo en borrador) ---


def test_editar_borrador_conserva_el_precio_de_los_que_ya_estaban(client, headers_auth, supplier, leche):
    pedido = _crear(client, headers_auth, _mostrador(leche["id"], 2))
    client.patch(f"/products/{leche['id']}", json={"price": 9999}, headers=headers_auth)
    pan = _producto(client, headers_auth, supplier["id"], "Pan", 3000, 5)

    respuesta = client.put(
        f"{URL}{pedido['id']}",
        json={"tipo": "mostrador", "items": [{"product_id": leche["id"], "cantidad": 3}, {"product_id": pan["id"], "cantidad": 1}]},
        headers=headers_auth,
    )

    assert respuesta.status_code == 200
    leche_item, pan_item = respuesta.json()["items"]
    assert (leche_item["cantidad"], leche_item["precio_unitario"]) == (3, 4500)
    assert pan_item["precio_unitario"] == 3000
    assert respuesta.json()["numero"] == pedido["numero"]


def test_editar_quita_productos_y_cambia_a_domicilio(client, headers_auth, supplier, leche, cliente_ana):
    pan = _producto(client, headers_auth, supplier["id"], "Pan", 3000, 5)
    pedido = _crear(client, headers_auth, {"tipo": "mostrador", "items": [{"product_id": leche["id"], "cantidad": 1}, {"product_id": pan["id"], "cantidad": 1}]})

    cuerpo = client.put(f"{URL}{pedido['id']}", json=_domicilio(pan["id"], 1, cliente_id=cliente_ana["id"]), headers=headers_auth).json()

    assert [i["product"]["name"] for i in cuerpo["items"]] == ["Pan"]
    assert (cuerpo["tipo"], cuerpo["cliente"]["nombre"], cuerpo["costo_envio"]) == ("domicilio", "Ana", 5000)


def test_editar_valida_el_stock(client, headers_auth, leche):
    pedido = _crear(client, headers_auth, _mostrador(leche["id"], 2))

    respuesta = client.put(f"{URL}{pedido['id']}", json=_mostrador(leche["id"], 50), headers=headers_auth)

    assert respuesta.status_code == 409
    assert client.get(f"{URL}{pedido['id']}", headers=headers_auth).json()["items"][0]["cantidad"] == 2


@pytest.mark.parametrize("estado", ["confirmado", "en_camino", "entregado", "facturado", "cancelado"])
def test_fuera_de_borrador_no_se_edita(client, headers_auth, db, leche, estado):
    pedido = _crear(client, headers_auth, _domicilio(leche["id"]))
    _dejar_en(db, pedido["id"], estado)

    respuesta = client.put(f"{URL}{pedido['id']}", json=_domicilio(leche["id"], 1), headers=headers_auth)

    assert respuesta.status_code == 409
    assert "solo se edita en borrador" in respuesta.json()["detail"]


def test_el_cajero_edita_borradores(client, headers_auth, headers_cajero, leche):
    pedido = _crear(client, headers_auth, _mostrador(leche["id"]))

    assert client.put(f"{URL}{pedido['id']}", json=_mostrador(leche["id"], 1), headers=headers_cajero).status_code == 200


# --- Estados ---


def test_flujo_de_domicilio_desde_confirmado(client, headers_auth, headers_cajero, db, admin_uno, cajero, leche):
    pedido = _crear(client, headers_auth, _domicilio(leche["id"]))
    _dejar_en(db, pedido["id"], "confirmado")

    en_camino = _estado(client, headers_cajero, pedido["id"], "en_camino")
    entregado = _estado(client, headers_auth, pedido["id"], "entregado")

    assert (en_camino.status_code, entregado.status_code) == (200, 200)
    historial = entregado.json()["historial"]
    assert [(h["estado_anterior"], h["estado_nuevo"], h["usuario"]["id"]) for h in historial[-2:]] == [
        ("confirmado", "en_camino", cajero.id),
        ("en_camino", "entregado", admin_uno.id),
    ]
    assert entregado.json()["estado"] == "entregado"


@pytest.mark.parametrize(
    "tipo, desde, hacia, mensaje",
    [
        ("domicilio", "borrador", "entregado", "primero se confirma"),
        ("domicilio", "borrador", "en_camino", "primero se confirma"),
        ("domicilio", "confirmado", "entregado", "solo pasa a en camino"),
        ("domicilio", "en_camino", "confirmado", "al facturarlo"),
        ("domicilio", "entregado", "en_camino", "ya no cambia de estado"),
        ("domicilio", "borrador", "confirmado", "al facturarlo"),
        ("mostrador", "borrador", "facturado", "al facturarlo"),
        ("mostrador", "borrador", "en_camino", "solo se factura"),
        ("mostrador", "borrador", "cancelado", "/cancelar"),
        ("domicilio", "cancelado", "en_camino", "ya no cambia de estado"),
    ],
)
def test_no_se_saltan_estados(client, headers_auth, db, leche, tipo, desde, hacia, mensaje):
    pedido = _crear(client, headers_auth, (_domicilio if tipo == "domicilio" else _mostrador)(leche["id"]))
    if desde != "borrador":
        _dejar_en(db, pedido["id"], desde)

    respuesta = _estado(client, headers_auth, pedido["id"], hacia)

    assert respuesta.status_code == 409
    assert mensaje in respuesta.json()["detail"]
    db.expire_all()
    assert db.get(Pedido, pedido["id"]).estado == desde


def test_estado_desconocido_da_422(client, headers_auth, leche):
    pedido = _crear(client, headers_auth, _mostrador(leche["id"]))

    assert _estado(client, headers_auth, pedido["id"], "perdido").status_code == 422


def test_un_cambio_rechazado_no_deja_historial(client, headers_auth, leche):
    pedido = _crear(client, headers_auth, _domicilio(leche["id"]))
    _estado(client, headers_auth, pedido["id"], "entregado")

    assert len(client.get(f"{URL}{pedido['id']}", headers=headers_auth).json()["historial"]) == 1


# --- Listar y filtrar ---


def test_listar_del_mas_reciente_al_mas_viejo_con_filtros(client, headers_auth, db, leche, cliente_ana):
    uno = _crear(client, headers_auth, _mostrador(leche["id"], 1))
    dos = _crear(client, headers_auth, _domicilio(leche["id"], 1, cliente_id=cliente_ana["id"]))
    tres = _crear(client, headers_auth, _domicilio(leche["id"], 1))
    _dejar_en(db, tres["id"], "confirmado")

    def numeros(**params):
        return [p["numero"] for p in client.get(URL, params=params, headers=headers_auth).json()]

    assert numeros() == [3, 2, 1]
    assert numeros(tipo="domicilio") == [3, 2]
    assert numeros(estado="borrador") == [2, 1]
    assert numeros(cliente_id=cliente_ana["id"]) == [2]
    assert numeros(tipo="mostrador", estado="confirmado") == []
    assert numeros(limite=1) == [3]
    assert uno["id"] != dos["id"]


def test_listar_por_fechas(client, headers_auth, leche):
    _crear(client, headers_auth, _mostrador(leche["id"], 1))

    assert len(client.get(URL, params={"desde": "2000-01-01T00:00:00Z"}, headers=headers_auth).json()) == 1
    assert client.get(URL, params={"hasta": "2000-01-01T00:00:00Z"}, headers=headers_auth).json() == []


@pytest.mark.parametrize("params", [{"tipo": "otro"}, {"estado": "x"}, {"limite": 0}, {"cliente_id": 0}])
def test_listar_parametros_invalidos(client, headers_auth, params):
    assert client.get(URL, params=params, headers=headers_auth).status_code == 422


def test_el_cajero_ve_todos_los_pedidos(client, headers_auth, headers_cajero, leche):
    _crear(client, headers_auth, _mostrador(leche["id"], 1))

    assert len(client.get(URL, headers=headers_cajero).json()) == 1


# --- Otra empresa y reglas sobre productos y clientes ---


@pytest.mark.parametrize("accion", ["get", "put", "estado"])
def test_pedido_de_otra_empresa_da_404(client, headers_auth, headers_otra_empresa, leche, accion):
    pedido = _crear(client, headers_auth, _mostrador(leche["id"]))
    url = f"{URL}{pedido['id']}"

    if accion == "get":
        respuesta = client.get(url, headers=headers_otra_empresa)
    elif accion == "put":
        respuesta = client.put(url, json=_mostrador(leche["id"], 1), headers=headers_otra_empresa)
    else:
        respuesta = _estado(client, headers_otra_empresa, pedido["id"], "en_camino")

    assert respuesta.status_code == 404
    assert client.get(URL, headers=headers_otra_empresa).json() == []


def test_un_producto_en_pedidos_no_se_elimina(client, headers_auth, leche, tracking):
    _crear(client, headers_auth, _mostrador(leche["id"]))
    client.delete(f"/trackings/{tracking['id']}", headers=headers_auth)

    respuesta = client.delete(f"/products/{leche['id']}", headers=headers_auth)

    assert respuesta.status_code == 409
    assert respuesta.json()["detail"] == "El producto está en pedidos: desactívalo en vez de eliminarlo"


def test_un_cliente_con_pedidos_no_se_elimina(client, headers_auth, leche, cliente_ana):
    _crear(client, headers_auth, _mostrador(leche["id"], cliente_id=cliente_ana["id"]))

    respuesta = client.delete(f"/clientes/{cliente_ana['id']}", headers=headers_auth)

    assert respuesta.status_code == 409
    assert "desactívalo" in respuesta.json()["detail"]


def test_eliminar_la_empresa_borra_sus_pedidos(client, db, empresa_existente, headers_auth, leche):
    _crear(client, headers_auth, _mostrador(leche["id"]))

    assert client.delete(f"/empresas/{empresa_existente['id']}", headers=headers_auth).status_code == 204
    db.expire_all()
    assert db.scalars(select(Pedido)).all() == []


@pytest.mark.parametrize("metodo", ["get", "put"])
def test_id_fuera_de_rango(client, headers_auth, metodo):
    kwargs = {"json": _mostrador(1)} if metodo == "put" else {}

    assert getattr(client, metodo)(f"{URL}99999999999", headers=headers_auth, **kwargs).status_code == 422


# --- f015 · p021: cancelar ---


def _cancelar(client, headers, pedido_id, motivo="El cliente ya no lo quiere"):
    return client.post(f"{URL}{pedido_id}/cancelar", json={"motivo": motivo}, headers=headers)


def test_cancelar_un_borrador(client, headers_auth, admin_uno, leche):
    pedido = _crear(client, headers_auth, _mostrador(leche["id"]))

    respuesta = _cancelar(client, headers_auth, pedido["id"], "  El cliente se arrepintió  ")

    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert cuerpo["estado"] == "cancelado"
    assert cuerpo["motivo_cancelacion"] == "El cliente se arrepintió"
    assert cuerpo["cancelador"]["id"] == admin_uno.id
    assert cuerpo["cancelado_en"] is not None
    ultimo = cuerpo["historial"][-1]
    assert (ultimo["estado_anterior"], ultimo["estado_nuevo"], ultimo["nota"]) == ("borrador", "cancelado", "El cliente se arrepintió")


def test_el_cancelado_sigue_en_la_lista_con_su_motivo(client, headers_auth, leche):
    pedido = _crear(client, headers_auth, _mostrador(leche["id"]))
    _cancelar(client, headers_auth, pedido["id"])

    [cancelado] = client.get(URL, params={"estado": "cancelado"}, headers=headers_auth).json()

    assert cancelado["id"] == pedido["id"]
    assert cancelado["motivo_cancelacion"] == "El cliente ya no lo quiere"


def test_los_no_cancelados_no_traen_datos_de_cancelacion(client, headers_auth, leche):
    pedido = _crear(client, headers_auth, _mostrador(leche["id"]))

    assert (pedido["motivo_cancelacion"], pedido["cancelador"], pedido["cancelado_en"]) == (None, None, None)


@pytest.mark.parametrize("motivo", ["", "  ", "no", "x" * 201])
def test_el_motivo_es_obligatorio(client, headers_auth, leche, motivo):
    pedido = _crear(client, headers_auth, _mostrador(leche["id"]))

    assert _cancelar(client, headers_auth, pedido["id"], motivo).status_code == 422
    assert client.get(f"{URL}{pedido['id']}", headers=headers_auth).json()["estado"] == "borrador"


def test_sin_cuerpo_da_422(client, headers_auth, leche):
    pedido = _crear(client, headers_auth, _mostrador(leche["id"]))

    assert client.post(f"{URL}{pedido['id']}/cancelar", headers=headers_auth).status_code == 422


@pytest.mark.parametrize(
    "tipo, estado",
    [("mostrador", "facturado"), ("domicilio", "confirmado"), ("domicilio", "en_camino"), ("domicilio", "entregado")],
)
def test_lo_facturado_no_se_cancela_se_anula_la_factura(client, headers_auth, db, leche, tipo, estado):
    pedido = _crear(client, headers_auth, (_domicilio if tipo == "domicilio" else _mostrador)(leche["id"]))
    _dejar_en(db, pedido["id"], estado)

    respuesta = _cancelar(client, headers_auth, pedido["id"])

    assert respuesta.status_code == 409
    assert "anular el comprobante" in respuesta.json()["detail"]
    db.expire_all()
    assert db.get(Pedido, pedido["id"]).estado == estado


def test_no_se_cancela_dos_veces(client, headers_auth, leche):
    pedido = _crear(client, headers_auth, _mostrador(leche["id"]))
    _cancelar(client, headers_auth, pedido["id"], "Primera vez")

    respuesta = _cancelar(client, headers_auth, pedido["id"], "Segunda vez")

    assert respuesta.status_code == 409
    assert respuesta.json()["detail"] == "El pedido ya está cancelado"
    cuerpo = client.get(f"{URL}{pedido['id']}", headers=headers_auth).json()
    assert cuerpo["motivo_cancelacion"] == "Primera vez"
    assert [h["estado_nuevo"] for h in cuerpo["historial"]] == ["borrador", "cancelado"]


def test_un_cancelado_no_se_edita_ni_avanza(client, headers_auth, leche):
    pedido = _crear(client, headers_auth, _domicilio(leche["id"]))
    _cancelar(client, headers_auth, pedido["id"])

    assert client.put(f"{URL}{pedido['id']}", json=_domicilio(leche["id"], 1), headers=headers_auth).status_code == 409
    assert _estado(client, headers_auth, pedido["id"], "en_camino").status_code == 409


def test_el_cajero_cancela_sus_propios_borradores(client, headers_cajero, cajero, leche):
    pedido = _crear(client, headers_cajero, _mostrador(leche["id"]))

    respuesta = _cancelar(client, headers_cajero, pedido["id"])

    assert respuesta.status_code == 200
    assert respuesta.json()["cancelador"]["id"] == cajero.id


def test_el_cajero_no_cancela_los_de_otro(client, headers_auth, headers_cajero, db, leche):
    pedido = _crear(client, headers_auth, _mostrador(leche["id"]))

    respuesta = _cancelar(client, headers_cajero, pedido["id"])

    assert respuesta.status_code == 403
    assert respuesta.json()["detail"] == "Solo puedes cancelar los pedidos que tú creaste"
    db.expire_all()
    assert db.get(Pedido, pedido["id"]).estado == "borrador"


def test_el_admin_cancela_el_borrador_de_un_cajero(client, headers_auth, headers_cajero, leche):
    pedido = _crear(client, headers_cajero, _mostrador(leche["id"]))

    assert _cancelar(client, headers_auth, pedido["id"]).status_code == 200


def test_no_se_cancela_el_de_otra_empresa(client, headers_auth, headers_otra_empresa, leche):
    pedido = _crear(client, headers_auth, _mostrador(leche["id"]))

    assert _cancelar(client, headers_otra_empresa, pedido["id"]).status_code == 404


def test_cancelar_no_toca_el_stock(client, headers_auth, leche):
    """El borrador no reservó stock (f014): no hay nada que liberar."""
    pedido = _crear(client, headers_auth, _mostrador(leche["id"], 4))

    _cancelar(client, headers_auth, pedido["id"])

    assert client.get(f"/products/{leche['id']}", headers=headers_auth).json()["stock"] == 10


def test_la_base_exige_los_datos_de_la_cancelacion(client, headers_auth, db, leche):
    pedido = _crear(client, headers_auth, _mostrador(leche["id"]))
    fila = db.get(Pedido, pedido["id"])
    fila.estado = "cancelado"

    with pytest.raises(Exception, match="ck_pedidos_cancelacion"):
        db.flush()

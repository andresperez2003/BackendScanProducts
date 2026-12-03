"""p022 comprobantes, p023 numeración, p024 pagos y p025 stock al vender (f016, f017, f018)."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.iva import iva_de
from app.models.factura import Factura
from app.models.movimiento import MovimientoInventario
from app.models.product import Product
from tests.conftest import usuario_de

FACTURAS = "/facturas/"


# ---------------------------------------------------------------- ayudas


def _datos_empresa(client, headers, empresa_id, **cambios):
    cuerpo = {"nit": "900.123.456-7", "direccion": "Cra 7 # 12-30", "telefono": "601 555 0101"} | cambios
    respuesta = client.patch(f"/empresas/{empresa_id}", json=cuerpo, headers=headers)
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()


def _producto(client, headers, supplier_id, name, price, stock, **extra):
    cuerpo = {"name": name, "unit": "u", "supplier_id": supplier_id, "price": price, "stock_inicial": stock} | extra
    respuesta = client.post("/products/", json=cuerpo, headers=headers)
    assert respuesta.status_code == 201, respuesta.text
    return respuesta.json()


def _pedido(client, headers, items, **extra):
    cuerpo = {"tipo": "mostrador", "items": [{"product_id": p, "cantidad": c} for p, c in items]} | extra
    respuesta = client.post("/pedidos/", json=cuerpo, headers=headers)
    assert respuesta.status_code == 201, respuesta.text
    return respuesta.json()


def _facturar(client, headers, pedido_id, pagos=()):
    return client.post(f"/pedidos/{pedido_id}/facturar", json={"pagos": list(pagos)}, headers=headers)


def _efectivo(monto, recibido=None):
    return {"metodo": "efectivo", "monto": monto} | ({"recibido": recibido} if recibido is not None else {})


def _stock(client, headers, product_id):
    return client.get(f"/products/{product_id}", headers=headers).json()["stock"]


def _cuantas(db):
    return db.scalar(select(func.count()).select_from(Factura))


@pytest.fixture
def con_datos(client, headers_auth, empresa_existente):
    """ "Empresa Uno" con NIT, dirección y teléfono: ya puede facturar."""
    return _datos_empresa(client, headers_auth, empresa_existente["id"])


@pytest.fixture
def leche(client, headers_auth, supplier):
    """Leche a $ 4.500 con 10 unidades."""
    return _producto(client, headers_auth, supplier["id"], "Leche", 4500, 10)


@pytest.fixture
def ana(client, headers_auth):
    cuerpo = {"tipo_documento": "CC", "numero_documento": "1020304050", "nombre": "Ana Gómez", "telefono": "300 123 4567", "direccion": "Cra 1 # 2-3"}
    respuesta = client.post("/clientes/", json=cuerpo, headers=headers_auth)
    assert respuesta.status_code == 201
    return respuesta.json()


# ---------------------------------------------------------------- datos de la empresa (f016)


def test_la_empresa_guarda_nit_direccion_y_telefono(client, headers_auth, empresa_existente):
    empresa = _datos_empresa(client, headers_auth, empresa_existente["id"])

    # El NIT se guarda como el de un cliente (f013): sin puntos.
    assert (empresa["nit"], empresa["direccion"], empresa["telefono"]) == ("900123456-7", "Cra 7 # 12-30", "601 555 0101")


@pytest.mark.parametrize("cuerpo", [{"nit": "ABC"}, {"nit": "1234"}, {"telefono": "llámame"}, {"direccion": "x" * 201}])
def test_datos_de_la_empresa_invalidos(client, headers_auth, empresa_existente, cuerpo):
    assert client.patch(f"/empresas/{empresa_existente['id']}", json=cuerpo, headers=headers_auth).status_code == 422


def test_patch_conserva_los_datos_y_put_los_reemplaza(client, headers_auth, empresa_existente, con_datos):
    url = f"/empresas/{empresa_existente['id']}"
    assert client.patch(url, json={"nombre": "Nueva"}, headers=headers_auth).json()["nit"] == "900123456-7"

    vaciada = client.put(url, json={"nombre": "Nueva"}, headers=headers_auth).json()

    assert (vaciada["nit"], vaciada["direccion"], vaciada["telefono"]) == (None, None, None)


# ---------------------------------------------------------------- facturar (p022)


def test_facturar_un_mostrador_pagado_en_efectivo(client, headers_auth, db, admin_uno, con_datos, leche):
    pedido = _pedido(client, headers_auth, [(leche["id"], 2)])

    respuesta = _facturar(client, headers_auth, pedido["id"], [_efectivo(9000, recibido=10000)])

    assert respuesta.status_code == 201, respuesta.text
    comprobante = respuesta.json()
    assert comprobante["numero"] == 1
    assert {k: comprobante[k] for k in ("subtotal", "iva_total", "descuento_total", "costo_envio", "total", "pagado", "saldo")} == {
        "subtotal": 9000, "iva_total": 0, "descuento_total": 0, "costo_envio": 0, "total": 9000, "pagado": 9000, "saldo": 0,
    }
    assert (comprobante["estado"], comprobante["estado_pago"]) == ("emitida", "pagada")
    assert comprobante["pedido"] == {"id": pedido["id"], "numero": pedido["numero"], "tipo": "mostrador", "estado": "facturado"}
    assert comprobante["usuario"]["id"] == admin_uno.id
    pago = comprobante["pagos"][0]
    assert (pago["metodo"], pago["monto"], pago["recibido"], pago["cambio"]) == ("efectivo", 9000, 10000, 1000)
    # Copia de la empresa y del cliente ("Consumidor final").
    assert (comprobante["empresa_nombre"], comprobante["empresa_nit"], comprobante["empresa_direccion"]) == (
        "Empresa Uno", "900123456-7", "Cra 7 # 12-30"
    )
    assert (comprobante["cliente_nombre"], comprobante["cliente_numero_documento"]) == ("Consumidor final", "222222222222")
    item = comprobante["items"][0]
    assert {k: item[k] for k in ("product_id", "nombre", "unidad", "cantidad", "precio_unitario", "subtotal", "iva", "total")} == {
        "product_id": leche["id"], "nombre": "Leche", "unidad": "u", "cantidad": 2,
        "precio_unitario": 4500, "subtotal": 9000, "iva": 0, "total": 9000,
    }


def test_al_facturar_el_pedido_queda_facturado_y_con_su_comprobante(client, headers_auth, con_datos, leche):
    pedido = _pedido(client, headers_auth, [(leche["id"], 2)])
    comprobante = _facturar(client, headers_auth, pedido["id"], [_efectivo(9000)]).json()

    detalle = client.get(f"/pedidos/{pedido['id']}", headers=headers_auth).json()

    assert detalle["estado"] == "facturado"
    assert detalle["historial"][-1]["nota"] == "Comprobante N.º 1"
    assert detalle["factura"] == {
        "id": comprobante["id"], "numero": 1, "total": 9000, "pagado": 9000, "saldo": 0,
        "estado": "emitida", "estado_pago": "pagada",
    }
    lista = client.get("/pedidos/", headers=headers_auth).json()
    assert lista[0]["factura"]["numero"] == 1


def test_el_criterio_del_cambio(client, headers_auth, supplier, con_datos):
    """f017: efectivo 50.000 para un total de 43.500 → cambio 6.500."""
    mercado = _producto(client, headers_auth, supplier["id"], "Mercado", 43500, 1)
    pedido = _pedido(client, headers_auth, [(mercado["id"], 1)])

    pago = _facturar(client, headers_auth, pedido["id"], [_efectivo(43500, recibido=50000)]).json()["pagos"][0]

    assert pago["cambio"] == 6500


def test_efectivo_sin_recibido_es_exacto(client, headers_auth, con_datos, leche):
    pedido = _pedido(client, headers_auth, [(leche["id"], 1)])

    pago = _facturar(client, headers_auth, pedido["id"], [_efectivo(4500)]).json()["pagos"][0]

    assert (pago["recibido"], pago["cambio"]) == (4500, 0)


def test_con_iva_los_totales_cuadran(client, headers_auth, empresa_existente, supplier, con_datos):
    client.patch(
        f"/empresas/{empresa_existente['id']}", json={"iva_activo": True, "iva_porcentaje": 19}, headers=headers_auth
    )
    gaseosa = _producto(client, headers_auth, supplier["id"], "Gaseosa", 2350, 10)
    pan = _producto(client, headers_auth, supplier["id"], "Pan", 3000, 10)
    pedido = _pedido(client, headers_auth, [(gaseosa["id"], 3), (pan["id"], 1)])
    total = 7050 + iva_de(7050, 19) + 3000 + iva_de(3000, 19)

    comprobante = _facturar(client, headers_auth, pedido["id"], [{"metodo": "tarjeta", "monto": total}]).json()

    assert comprobante["iva_total"] == iva_de(7050, 19) + iva_de(3000, 19) == 1340 + 570
    assert comprobante["total"] == comprobante["subtotal"] + comprobante["iva_total"] == total
    assert sum(i["total"] for i in comprobante["items"]) + comprobante["costo_envio"] == comprobante["total"]
    assert [i["iva_porcentaje"] for i in comprobante["items"]] == [19, 19]


def test_un_domicilio_queda_confirmado_con_su_envio_y_puede_quedar_debiendo(client, headers_auth, con_datos, leche, ana):
    pedido = _pedido(
        client, headers_auth, [(leche["id"], 2)], tipo="domicilio", cliente_id=ana["id"],
        direccion_entrega="Cra 1 # 2-3", telefono_contacto="300 123 4567", costo_envio=5000,
    )

    comprobante = _facturar(client, headers_auth, pedido["id"]).json()

    assert comprobante["pedido"]["estado"] == "confirmado"
    assert (comprobante["total"], comprobante["costo_envio"], comprobante["pagado"], comprobante["saldo"]) == (14000, 5000, 0, 14000)
    assert comprobante["estado_pago"] == "pendiente"
    assert (comprobante["cliente_nombre"], comprobante["cliente_direccion"]) == ("Ana Gómez", "Cra 1 # 2-3")
    # Con saldo, el domicilio sigue su camino (lo que debe queda en la cuenta de Ana).
    for estado in ("en_camino", "entregado"):
        assert client.post(f"/pedidos/{pedido['id']}/estado", json={"estado": estado}, headers=headers_auth).status_code == 200


def test_el_comprobante_no_cambia_si_cambian_el_producto_el_cliente_o_la_empresa(
    client, headers_auth, empresa_existente, con_datos, leche, ana
):
    pedido = _pedido(client, headers_auth, [(leche["id"], 1)], cliente_id=ana["id"])
    comprobante = _facturar(client, headers_auth, pedido["id"], [_efectivo(4500)]).json()

    client.patch(f"/products/{leche['id']}", json={"name": "Leche deslactosada", "price": 9999}, headers=headers_auth)
    client.patch(f"/clientes/{ana['id']}", json={"nombre": "Ana María"}, headers=headers_auth)
    _datos_empresa(client, headers_auth, empresa_existente["id"], nit="800111222-3", direccion="Otra")

    despues = client.get(f"{FACTURAS}{comprobante['id']}", headers=headers_auth).json()
    assert (despues["items"][0]["nombre"], despues["items"][0]["precio_unitario"]) == ("Leche", 4500)
    assert despues["cliente_nombre"] == "Ana Gómez"
    assert (despues["empresa_nit"], despues["empresa_direccion"]) == ("900123456-7", "Cra 7 # 12-30")


@pytest.mark.parametrize("metodo", ["put", "patch", "delete"])
def test_un_comprobante_no_se_edita_ni_se_borra(client, headers_auth, con_datos, leche, metodo):
    pedido = _pedido(client, headers_auth, [(leche["id"], 1)])
    comprobante = _facturar(client, headers_auth, pedido["id"], [_efectivo(4500)]).json()

    respuesta = client.request(metodo.upper(), f"{FACTURAS}{comprobante['id']}", json={"total": 1}, headers=headers_auth)

    assert respuesta.status_code == 405


def test_sin_nit_ni_direccion_no_se_factura_y_no_cambia_nada(client, headers_auth, db, leche):
    pedido = _pedido(client, headers_auth, [(leche["id"], 2)])

    respuesta = _facturar(client, headers_auth, pedido["id"], [_efectivo(9000)])

    assert respuesta.status_code == 409
    assert respuesta.json()["faltan"] == ["nit", "direccion"]
    assert "Mi empresa" in respuesta.json()["detail"]
    assert client.get(f"/pedidos/{pedido['id']}", headers=headers_auth).json()["estado"] == "borrador"
    assert _stock(client, headers_auth, leche["id"]) == 10
    assert _cuantas(db) == 0


def test_sin_direccion_tampoco(client, headers_auth, empresa_existente, leche):
    client.patch(f"/empresas/{empresa_existente['id']}", json={"nit": "900123456"}, headers=headers_auth)
    pedido = _pedido(client, headers_auth, [(leche["id"], 1)])

    respuesta = _facturar(client, headers_auth, pedido["id"], [_efectivo(4500)])

    assert (respuesta.status_code, respuesta.json()["faltan"]) == (409, ["direccion"])


def test_un_pedido_se_factura_una_sola_vez(client, headers_auth, con_datos, leche):
    pedido = _pedido(client, headers_auth, [(leche["id"], 1)])
    _facturar(client, headers_auth, pedido["id"], [_efectivo(4500)])

    otra_vez = _facturar(client, headers_auth, pedido["id"], [_efectivo(4500)])

    assert otra_vez.status_code == 409
    assert otra_vez.json()["detail"] == "El pedido ya tiene el comprobante N.º 1"
    assert _stock(client, headers_auth, leche["id"]) == 9


def test_un_pedido_cancelado_no_se_factura(client, headers_auth, con_datos, leche):
    pedido = _pedido(client, headers_auth, [(leche["id"], 1)])
    client.post(f"/pedidos/{pedido['id']}/cancelar", json={"motivo": "Se fue"}, headers=headers_auth)

    respuesta = _facturar(client, headers_auth, pedido["id"], [_efectivo(4500)])

    assert (respuesta.status_code, respuesta.json()["detail"]) == (409, "El pedido está cancelado: no se puede facturar")


def test_un_producto_desactivado_despues_del_pedido_no_se_factura(client, headers_auth, db, con_datos, leche):
    """Decisión del 3 dic 2026: aunque el pedido ya lo tuviera, hay que quitarlo."""
    pedido = _pedido(client, headers_auth, [(leche["id"], 1)])
    client.patch(f"/products/{leche['id']}", json={"active": False}, headers=headers_auth)

    respuesta = _facturar(client, headers_auth, pedido["id"], [_efectivo(4500)])

    assert respuesta.status_code == 409
    assert respuesta.json()["detail"] == "Leche está inactivo: quítalo del pedido o actívalo"
    assert respuesta.json()["productos"][0] | {"mensaje": None} == {
        "product_id": leche["id"], "nombre": "Leche", "pedido": 1, "disponible": 10, "activo": False, "mensaje": None,
    }
    assert _cuantas(db) == 0


def test_sin_stock_se_informan_todos_los_productos_y_no_se_guarda_nada(client, headers_auth, db, supplier, con_datos, leche):
    pan = _producto(client, headers_auth, supplier["id"], "Pan", 3000, 5)
    pedido = _pedido(client, headers_auth, [(leche["id"], 8), (pan["id"], 5)])
    # Mientras tanto se vendió en otro lado.
    client.post(f"/products/{leche['id']}/ajustes", json={"cantidad": -5, "motivo": "Otro lado"}, headers=headers_auth)
    client.post(f"/products/{pan['id']}/ajustes", json={"cantidad": -4, "motivo": "Otro lado"}, headers=headers_auth)

    respuesta = _facturar(client, headers_auth, pedido["id"], [_efectivo(51000)])

    assert respuesta.status_code == 409
    productos = respuesta.json()["productos"]
    assert [(p["nombre"], p["pedido"], p["disponible"]) for p in productos] == [("Leche", 8, 5), ("Pan", 5, 1)]
    assert respuesta.json()["detail"].startswith("2 productos no se pueden vender")
    assert (_stock(client, headers_auth, leche["id"]), _stock(client, headers_auth, pan["id"])) == (5, 1)
    assert _cuantas(db) == 0
    assert db.scalar(select(func.count()).select_from(MovimientoInventario).where(MovimientoInventario.tipo == "venta")) == 0


def test_no_se_factura_el_pedido_de_otra_empresa(client, headers_auth, headers_otra_empresa, con_datos, leche):
    pedido = _pedido(client, headers_auth, [(leche["id"], 1)])

    assert _facturar(client, headers_otra_empresa, pedido["id"], [_efectivo(4500)]).status_code == 404


def test_el_cajero_factura_y_queda_como_quien_vendio(client, headers_auth, headers_cajero, cajero, con_datos, leche):
    pedido = _pedido(client, headers_cajero, [(leche["id"], 1)])

    comprobante = _facturar(client, headers_cajero, pedido["id"], [_efectivo(4500)]).json()

    assert comprobante["usuario"]["id"] == cajero.id
    assert comprobante["pagos"][0]["usuario"]["id"] == cajero.id


# ---------------------------------------------------------------- numeración (p023)


def test_la_numeracion_es_consecutiva_e_independiente_de_los_pedidos(client, headers_auth, con_datos, leche):
    uno = _pedido(client, headers_auth, [(leche["id"], 1)])
    cancelado = _pedido(client, headers_auth, [(leche["id"], 1)])
    client.post(f"/pedidos/{cancelado['id']}/cancelar", json={"motivo": "No vino"}, headers=headers_auth)
    tres = _pedido(client, headers_auth, [(leche["id"], 1)])

    numeros = [_facturar(client, headers_auth, p["id"], [_efectivo(4500)]).json()["numero"] for p in (uno, tres)]

    assert [uno["numero"], tres["numero"]] == [1, 3]
    assert numeros == [1, 2]


def test_una_venta_que_falla_no_gasta_el_numero(client, headers_auth, con_datos, leche):
    falla = _pedido(client, headers_auth, [(leche["id"], 10)])
    client.post(f"/products/{leche['id']}/ajustes", json={"cantidad": -1, "motivo": "Daño"}, headers=headers_auth)
    assert _facturar(client, headers_auth, falla["id"], [_efectivo(45000)]).status_code == 409

    bien = _pedido(client, headers_auth, [(leche["id"], 1)])

    assert _facturar(client, headers_auth, bien["id"], [_efectivo(4500)]).json()["numero"] == 1


def test_cada_empresa_empieza_en_1(client, db, headers_auth, headers_otra_empresa, con_datos, leche):
    _facturar(client, headers_auth, _pedido(client, headers_auth, [(leche["id"], 1)])["id"], [_efectivo(4500)])
    _facturar(client, headers_auth, _pedido(client, headers_auth, [(leche["id"], 1)])["id"], [_efectivo(4500)])
    ajena = usuario_de(db, "empresa_ajena").empresa_id
    _datos_empresa(client, headers_otra_empresa, ajena)
    proveedor = client.post("/suppliers/", json={"name": "P"}, headers=headers_otra_empresa).json()
    pan = _producto(client, headers_otra_empresa, proveedor["id"], "Pan", 1000, 3)

    comprobante = _facturar(client, headers_otra_empresa, _pedido(client, headers_otra_empresa, [(pan["id"], 1)])["id"], [_efectivo(1000)])

    assert comprobante.json()["numero"] == 1


def test_la_base_no_repite_numeros(client, headers_auth, db, con_datos, leche):
    _facturar(client, headers_auth, _pedido(client, headers_auth, [(leche["id"], 1)])["id"], [_efectivo(4500)])
    segunda = _facturar(client, headers_auth, _pedido(client, headers_auth, [(leche["id"], 1)])["id"], [_efectivo(4500)]).json()
    fila = db.get(Factura, segunda["id"])
    fila.numero = 1

    with pytest.raises(IntegrityError, match="uq_facturas_empresa_numero"):
        db.flush()


# ---------------------------------------------------------------- pagos (p024)


def test_pago_mixto_que_cuadra_queda_pagado(client, headers_auth, con_datos, leche):
    pedido = _pedido(client, headers_auth, [(leche["id"], 2)])
    pagos = [_efectivo(5000, recibido=10000), {"metodo": "transferencia", "monto": 4000, "referencia": "  NEQ-123 "}]

    comprobante = _facturar(client, headers_auth, pedido["id"], pagos).json()

    assert comprobante["estado_pago"] == "pagada"
    assert [(p["metodo"], p["monto"], p["cambio"], p["referencia"]) for p in comprobante["pagos"]] == [
        ("efectivo", 5000, 5000, None), ("transferencia", 4000, None, "NEQ-123"),
    ]


def test_no_se_paga_mas_que_el_total(client, headers_auth, db, con_datos, leche):
    pedido = _pedido(client, headers_auth, [(leche["id"], 2)])

    respuesta = _facturar(client, headers_auth, pedido["id"], [_efectivo(5000), {"metodo": "tarjeta", "monto": 5000}])

    assert respuesta.status_code == 422
    assert respuesta.json()["detail"] == "Los pagos suman $ 10.000 y el total es $ 9.000: no se puede pagar de más"
    assert _cuantas(db) == 0


@pytest.mark.parametrize("pagos", [[], [_efectivo(4000)]], ids=["sin pagar", "pago parcial"])
def test_consumidor_final_paga_el_total(client, headers_auth, db, con_datos, leche, pagos):
    """Decisión del 3 dic 2026: no tiene cuenta, ni siquiera en un domicilio."""
    pedido = _pedido(client, headers_auth, [(leche["id"], 2)])

    respuesta = _facturar(client, headers_auth, pedido["id"], pagos)

    assert respuesta.status_code == 422
    assert "Consumidor final" in respuesta.json()["detail"]
    assert "elige o crea el cliente" in respuesta.json()["detail"]
    assert _cuantas(db) == 0


def test_consumidor_final_a_domicilio_tambien_paga_el_total(client, headers_auth, con_datos, leche):
    pedido = _pedido(
        client, headers_auth, [(leche["id"], 1)], tipo="domicilio",
        direccion_entrega="Cra 9", telefono_contacto="300 000 0000", costo_envio=2000,
    )

    assert _facturar(client, headers_auth, pedido["id"]).status_code == 422
    assert _facturar(client, headers_auth, pedido["id"], [_efectivo(6500)]).status_code == 201


def test_un_cliente_registrado_puede_quedar_debiendo_una_parte(client, headers_auth, con_datos, leche, ana):
    pedido = _pedido(client, headers_auth, [(leche["id"], 2)], cliente_id=ana["id"])

    comprobante = _facturar(client, headers_auth, pedido["id"], [{"metodo": "tarjeta", "monto": 4000}]).json()

    assert (comprobante["estado_pago"], comprobante["pagado"], comprobante["saldo"]) == ("parcial", 4000, 5000)


@pytest.mark.parametrize(
    "pagos",
    [
        [_efectivo(1000), _efectivo(1000)],
        [_efectivo(5000, recibido=4000)],
        [{"metodo": "tarjeta", "monto": 1000, "recibido": 2000}],
        [{"metodo": "efectivo", "monto": 0}],
        [{"metodo": "cheque", "monto": 1000}],
        [{"metodo": "tarjeta", "monto": 1000, "referencia": "x" * 51}],
        [{"metodo": "tarjeta", "monto": 1}] * 6,
    ],
    ids=["dos en efectivo", "recibido menor", "recibido en tarjeta", "monto 0", "metodo raro", "referencia larga", "mas de 5"],
)
def test_pagos_invalidos_dan_422(client, headers_auth, con_datos, leche, ana, pagos):
    pedido = _pedido(client, headers_auth, [(leche["id"], 2)], cliente_id=ana["id"])

    assert _facturar(client, headers_auth, pedido["id"], pagos).status_code == 422


def test_pagos_despues_hasta_quedar_pagado(client, headers_auth, headers_cajero, con_datos, leche, ana):
    pedido = _pedido(client, headers_auth, [(leche["id"], 2)], cliente_id=ana["id"])
    comprobante = _facturar(client, headers_auth, pedido["id"]).json()
    url = f"{FACTURAS}{comprobante['id']}/pagos"

    abono = client.post(url, json={"pagos": [{"metodo": "transferencia", "monto": 3000}]}, headers=headers_cajero)
    assert abono.status_code == 201
    assert (abono.json()["estado_pago"], abono.json()["saldo"]) == ("parcial", 6000)

    de_mas = client.post(url, json={"pagos": [_efectivo(7000)]}, headers=headers_auth)
    assert de_mas.status_code == 422
    assert de_mas.json()["detail"] == "Los pagos suman $ 7.000 y el saldo es $ 6.000: no se puede pagar de más"

    resto = client.post(url, json={"pagos": [_efectivo(6000, recibido=10000)]}, headers=headers_auth)
    assert (resto.json()["estado_pago"], resto.json()["saldo"], resto.json()["pagos"][-1]["cambio"]) == ("pagada", 0, 4000)

    ya_pagado = client.post(url, json={"pagos": [_efectivo(1)]}, headers=headers_auth)
    assert (ya_pagado.status_code, ya_pagado.json()["detail"]) == (409, "El comprobante N.º 1 ya está pagado")


def test_pagos_despues_validaciones(client, headers_auth, headers_otra_empresa, con_datos, leche, ana):
    pedido = _pedido(client, headers_auth, [(leche["id"], 2)], cliente_id=ana["id"])
    comprobante = _facturar(client, headers_auth, pedido["id"]).json()
    url = f"{FACTURAS}{comprobante['id']}/pagos"

    assert client.post(url, json={"pagos": []}, headers=headers_auth).status_code == 422
    assert client.post(url, json={"pagos": [_efectivo(100)]}, headers=headers_otra_empresa).status_code == 404
    assert client.post(f"{FACTURAS}999999/pagos", json={"pagos": [_efectivo(100)]}, headers=headers_auth).status_code == 404


# ---------------------------------------------------------------- stock al vender (p025)


def test_la_venta_descuenta_el_stock_con_un_movimiento_por_producto(client, headers_auth, db, supplier, con_datos, leche):
    pan = _producto(client, headers_auth, supplier["id"], "Pan", 3000, 5)
    pedido = _pedido(client, headers_auth, [(pan["id"], 2), (leche["id"], 3)])

    comprobante = _facturar(client, headers_auth, pedido["id"], [_efectivo(19500)]).json()

    assert (_stock(client, headers_auth, leche["id"]), _stock(client, headers_auth, pan["id"])) == (7, 3)
    ventas = client.get("/inventario/movimientos", params={"product_id": leche["id"]}, headers=headers_auth).json()
    assert (ventas[0]["tipo"], ventas[0]["cantidad"], ventas[0]["saldo"], ventas[0]["nota"]) == ("venta", -3, 7, "Comprobante N.º 1")
    assert ventas[0]["factura"] == {"id": comprobante["id"], "numero": 1}
    assert ventas[1]["factura"] is None  # el stock inicial
    for product_id in (leche["id"], pan["id"]):
        suma = db.scalar(select(func.sum(MovimientoInventario.cantidad)).where(MovimientoInventario.product_id == product_id))
        assert suma == db.get(Product, product_id).stock


def test_la_base_exige_el_comprobante_en_las_ventas_y_solo_en_ellas(client, headers_auth, db, con_datos, leche):
    entrada = db.scalar(select(MovimientoInventario).where(MovimientoInventario.product_id == leche["id"]))
    entrada.tipo = "venta"

    with pytest.raises(IntegrityError, match="ck_movimientos_factura"):
        db.flush()


def test_la_base_hace_cuadrar_los_totales_y_lo_pagado(client, headers_auth, db, con_datos, leche, ana):
    pedido = _pedido(client, headers_auth, [(leche["id"], 2)], cliente_id=ana["id"])
    comprobante = _facturar(client, headers_auth, pedido["id"]).json()
    fila = db.get(Factura, comprobante["id"])
    fila.total = 1

    with pytest.raises(IntegrityError, match="ck_facturas_total"):
        db.flush()
    db.rollback()

    fila = db.get(Factura, comprobante["id"])
    fila.pagado, fila.estado_pago = fila.total + 1, "parcial"
    with pytest.raises(IntegrityError, match="ck_facturas_pagado"):
        db.flush()


# ---------------------------------------------------------------- lista y detalle


def test_lista_del_mas_reciente_y_filtros(client, headers_auth, headers_cajero, cajero, con_datos, leche, ana):
    _facturar(client, headers_auth, _pedido(client, headers_auth, [(leche["id"], 1)])["id"], [_efectivo(4500)])
    debe = _facturar(client, headers_cajero, _pedido(client, headers_cajero, [(leche["id"], 1)], cliente_id=ana["id"])["id"]).json()

    def numeros(**params):
        return [f["numero"] for f in client.get(FACTURAS, params=params, headers=headers_auth).json()]

    assert numeros() == [2, 1]
    assert numeros(cliente_id=ana["id"]) == [2]
    assert numeros(usuario_id=cajero.id) == [2]
    assert numeros(estado_pago="pagada") == [1]
    assert numeros(con_saldo=True) == [2]
    assert numeros(con_saldo=False) == [1]
    assert numeros(estado="anulada") == []
    assert numeros(limite=1) == [2]
    ahora = datetime.now(UTC)
    assert numeros(desde=(ahora - timedelta(days=1)).isoformat(), hasta=(ahora + timedelta(days=1)).isoformat()) == [2, 1]
    assert numeros(desde=(ahora + timedelta(days=1)).isoformat()) == []
    fila = client.get(FACTURAS, headers=headers_cajero).json()[0]
    assert (fila["id"], fila["cliente_nombre"], fila["saldo"], fila["pedido"]["tipo"]) == (debe["id"], "Ana Gómez", 4500, "mostrador")


@pytest.mark.parametrize("params", [{"limite": 0}, {"estado_pago": "fiado"}, {"cliente_id": 0}, {"desde": "ayer"}])
def test_lista_parametros_invalidos(client, headers_auth, params):
    assert client.get(FACTURAS, params=params, headers=headers_auth).status_code == 422


def test_otra_empresa_no_ve_los_comprobantes(client, headers_auth, headers_otra_empresa, con_datos, leche):
    comprobante = _facturar(client, headers_auth, _pedido(client, headers_auth, [(leche["id"], 1)])["id"], [_efectivo(4500)]).json()

    assert client.get(FACTURAS, headers=headers_otra_empresa).json() == []
    assert client.get(f"{FACTURAS}{comprobante['id']}", headers=headers_otra_empresa).status_code == 404


def test_comprobantes_necesitan_sesion(client):
    assert client.get(FACTURAS).status_code == 401
    assert client.post("/pedidos/1/facturar", json={"pagos": []}).status_code == 401


def test_cambiar_el_iva_no_cambia_los_comprobantes_emitidos(client, headers_auth, empresa_existente, supplier, con_datos):
    """p017: el IVA queda copiado en cada ítem del comprobante."""
    url = f"/empresas/{empresa_existente['id']}"
    client.patch(url, json={"iva_activo": True, "iva_porcentaje": 19}, headers=headers_auth)
    gaseosa = _producto(client, headers_auth, supplier["id"], "Gaseosa", 1000, 5)
    pedido = _pedido(client, headers_auth, [(gaseosa["id"], 1)])
    comprobante = _facturar(client, headers_auth, pedido["id"], [_efectivo(1190)]).json()

    client.patch(url, json={"iva_porcentaje": 5}, headers=headers_auth)
    client.patch(url, json={"iva_activo": False}, headers=headers_auth)

    despues = client.get(f"{FACTURAS}{comprobante['id']}", headers=headers_auth).json()
    assert (despues["iva_total"], despues["total"], despues["items"][0]["iva_porcentaje"]) == (190, 1190, 19)

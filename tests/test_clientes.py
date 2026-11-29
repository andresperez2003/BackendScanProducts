"""p019 · Clientes (f013)."""

import pytest
from sqlalchemy import select

from app.crud import cliente as crud_cliente
from app.models.cliente import Cliente

URL = "/clientes/"


def _datos(**cambios):
    datos = {
        "tipo_documento": "CC",
        "numero_documento": "1020304050",
        "nombre": "Ana Gómez",
        "telefono": "300 123 4567",
        "correo": "ana@correo.com",
        "direccion": "Cra 7 # 12-30",
    }
    return datos | cambios


def _crear(client, headers, **cambios):
    respuesta = client.post(URL, json=_datos(**cambios), headers=headers)
    assert respuesta.status_code == 201, respuesta.text
    return respuesta.json()


def _final(client, headers):
    return next(c for c in client.get(URL, headers=headers).json() if c["es_consumidor_final"])


# --- Consumidor final ---


def test_toda_empresa_nueva_tiene_su_consumidor_final(client, headers_auth):
    clientes = client.get(URL, headers=headers_auth).json()

    assert len(clientes) == 1
    final = clientes[0]
    assert final | {"id": None, "created_at": None} == {
        "id": None,
        "tipo_documento": "CC",
        "numero_documento": "222222222222",
        "nombre": "Consumidor final",
        "telefono": None,
        "correo": None,
        "direccion": None,
        "es_consumidor_final": True,
        "activo": True,
        "created_at": None,
    }


def test_cada_empresa_tiene_el_suyo(client, headers_auth, headers_otra_empresa):
    assert _final(client, headers_auth)["id"] != _final(client, headers_otra_empresa)["id"]


@pytest.mark.parametrize(
    "metodo, cuerpo",
    [
        ("put", _datos(numero_documento="999999")),
        ("patch", {"nombre": "Otro"}),
        ("patch", {"telefono": "3001112233"}),
    ],
)
def test_consumidor_final_no_se_edita(client, headers_auth, metodo, cuerpo):
    final = _final(client, headers_auth)

    respuesta = getattr(client, metodo)(f"{URL}{final['id']}", json=cuerpo, headers=headers_auth)

    assert respuesta.status_code == 409
    assert respuesta.json()["detail"] == 'El cliente "Consumidor final" no se puede editar ni eliminar'
    assert client.get(f"{URL}{final['id']}", headers=headers_auth).json() == final


def test_consumidor_final_no_se_desactiva_ni_se_elimina(client, headers_auth):
    final = _final(client, headers_auth)

    assert client.patch(f"{URL}{final['id']}", json={"activo": False}, headers=headers_auth).status_code == 409
    assert client.delete(f"{URL}{final['id']}", headers=headers_auth).status_code == 409
    assert client.get(f"{URL}{final['id']}", headers=headers_auth).json()["activo"] is True


def test_su_documento_no_se_puede_usar(client, headers_auth):
    """El número es de 12 dígitos: no pasa como cédula, así que ni siquiera llega al 409."""
    respuesta = client.post(URL, json=_datos(numero_documento="222222222222"), headers=headers_auth)

    assert respuesta.status_code == 422


def test_la_base_no_deja_dos_consumidores_finales(db, empresa_existente):
    from app.models.cliente import consumidor_final

    otro = consumidor_final(empresa_existente["id"])
    otro.numero_documento = "111111111111"
    db.add(otro)
    with pytest.raises(Exception, match="uq_clientes_consumidor_final"):
        db.flush()


# --- Crear y validar ---


def test_crear_cliente(client, headers_auth):
    respuesta = client.post(URL, json=_datos(), headers=headers_auth)

    assert respuesta.status_code == 201
    cuerpo = respuesta.json()
    assert cuerpo | {"id": None, "created_at": None} == _datos() | {
        "id": None,
        "created_at": None,
        "es_consumidor_final": False,
        "activo": True,
    }


def test_solo_con_lo_obligatorio(client, headers_auth):
    cuerpo = _crear(client, headers_auth, telefono=None, correo="", direccion="   ")

    assert (cuerpo["telefono"], cuerpo["correo"], cuerpo["direccion"]) == (None, None, None)


def test_normaliza_documento_nombre_y_correo(client, headers_auth):
    cuerpo = _crear(
        client, headers_auth, numero_documento=" 1.020.304 050 ", nombre="  Ana  ", correo=" ANA@Correo.COM "
    )

    assert (cuerpo["numero_documento"], cuerpo["nombre"], cuerpo["correo"]) == ("1020304050", "Ana", "ana@correo.com")


@pytest.mark.parametrize(
    "tipo, numero",
    [("CC", "123"), ("CC", "1234567890"), ("NIT", "900123456"), ("NIT", "900123456-7"), ("CE", "e12345"), ("PAS", "AB1234567")],
)
def test_documentos_validos(client, headers_auth, tipo, numero):
    assert client.post(URL, json=_datos(tipo_documento=tipo, numero_documento=numero), headers=headers_auth).status_code == 201


@pytest.mark.parametrize(
    "cambio",
    [
        {"tipo_documento": "TI"},
        {"numero_documento": "12"},
        {"numero_documento": "12345678901"},
        {"numero_documento": "10A20"},
        {"tipo_documento": "NIT", "numero_documento": "900123456-78"},
        {"tipo_documento": "CE", "numero_documento": "E-123"},
        {"nombre": ""},
        {"nombre": "   "},
        {"nombre": "x" * 101},
        {"correo": "sin-arroba"},
        {"correo": "a@b"},
        {"telefono": "llámame"},
        {"telefono": "123"},
        {"direccion": "x" * 201},
    ],
)
def test_datos_invalidos_dan_422(client, headers_auth, cambio):
    assert client.post(URL, json=_datos(**cambio), headers=headers_auth).status_code == 422


@pytest.mark.parametrize("campo", ["tipo_documento", "numero_documento", "nombre"])
def test_falta_campo_obligatorio(client, headers_auth, campo):
    datos = _datos()
    del datos[campo]

    assert client.post(URL, json=datos, headers=headers_auth).status_code == 422


def test_el_cajero_crea_clientes(client, headers_cajero):
    assert client.post(URL, json=_datos(), headers=headers_cajero).status_code == 201


def test_no_se_puede_crear_inactivo_ni_consumidor_final(client, headers_auth):
    """Esos campos no son del formulario: si llegan, se ignoran."""
    cuerpo = _crear(client, headers_auth, activo=False, es_consumidor_final=True)

    assert (cuerpo["activo"], cuerpo["es_consumidor_final"]) == (True, False)


# --- Documento único por empresa ---


def test_documento_repetido_en_la_empresa_da_409(client, headers_auth):
    _crear(client, headers_auth)

    respuesta = client.post(URL, json=_datos(numero_documento="1.020.304.050", nombre="Otra"), headers=headers_auth)

    assert respuesta.status_code == 409
    assert respuesta.json()["detail"] == "Ya hay un cliente con el documento 1020304050"


def test_mismo_documento_en_otra_empresa(client, headers_auth, headers_otra_empresa):
    """p030: el documento es único por empresa, no en todo el sistema."""
    _crear(client, headers_auth)
    _crear(client, headers_otra_empresa)


def test_documento_repetido_al_editar_da_409(client, headers_auth):
    _crear(client, headers_auth)
    otro = _crear(client, headers_auth, numero_documento="555555")

    respuesta = client.patch(f"{URL}{otro['id']}", json={"numero_documento": "1020304050"}, headers=headers_auth)

    assert respuesta.status_code == 409


def test_documento_repetido_en_carrera_da_409(client, headers_auth, monkeypatch):
    _crear(client, headers_auth)
    monkeypatch.setattr(crud_cliente, "_verificar_documento_libre", lambda *args: None)

    assert client.post(URL, json=_datos(nombre="Otra"), headers=headers_auth).status_code == 409


# --- Listar y buscar ---


@pytest.mark.parametrize("texto", ["gómez", "ANA G", "1020304", "1.020.304", "123 4567"])
def test_buscar_por_nombre_documento_o_telefono(client, headers_auth, texto):
    buscado = _crear(client, headers_auth)
    _crear(client, headers_auth, numero_documento="777777", nombre="Pedro Ruiz", telefono="310 999 8888")

    respuesta = client.get(URL, params={"q": texto}, headers=headers_auth)

    assert [c["id"] for c in respuesta.json()] == [buscado["id"]]


def test_buscar_consumidor_final(client, headers_auth):
    assert client.get(URL, params={"q": "consumidor"}, headers=headers_auth).json()[0]["es_consumidor_final"]


def test_buscar_trata_comodines_como_texto(client, headers_auth):
    _crear(client, headers_auth)

    assert client.get(URL, params={"q": "%"}, headers=headers_auth).json() == []


def test_orden_consumidor_final_primero_y_luego_por_nombre(client, headers_auth):
    _crear(client, headers_auth, numero_documento="111111", nombre="Zoe")
    _crear(client, headers_auth, numero_documento="222222", nombre="Beto")

    nombres = [c["nombre"] for c in client.get(URL, headers=headers_auth).json()]

    assert nombres == ["Consumidor final", "Beto", "Zoe"]


def test_filtrar_activos_e_inactivos(client, headers_auth):
    inactivo = _crear(client, headers_auth)
    client.patch(f"{URL}{inactivo['id']}", json={"activo": False}, headers=headers_auth)

    activos = client.get(URL, params={"activo": "true"}, headers=headers_auth).json()
    inactivos = client.get(URL, params={"activo": "false"}, headers=headers_auth).json()

    assert inactivo["id"] not in [c["id"] for c in activos]
    assert [c["id"] for c in inactivos] == [inactivo["id"]]


def test_el_cajero_lista_y_busca(client, headers_auth, headers_cajero):
    _crear(client, headers_auth)

    assert len(client.get(URL, params={"q": "ana"}, headers=headers_cajero).json()) == 1


# --- Editar ---


def test_put_reemplaza_los_datos(client, headers_auth):
    creado = _crear(client, headers_auth)
    nuevos = {"tipo_documento": "NIT", "numero_documento": "900123456-7", "nombre": "Ana SAS"}

    cuerpo = client.put(f"{URL}{creado['id']}", json=nuevos, headers=headers_auth).json()

    assert (cuerpo["tipo_documento"], cuerpo["numero_documento"], cuerpo["nombre"]) == ("NIT", "900123456-7", "Ana SAS")
    # Lo opcional que no se mandó queda vacío.
    assert (cuerpo["telefono"], cuerpo["correo"], cuerpo["direccion"]) == (None, None, None)


def test_put_no_cambia_activo(client, headers_auth):
    creado = _crear(client, headers_auth)
    client.patch(f"{URL}{creado['id']}", json={"activo": False}, headers=headers_auth)

    cuerpo = client.put(f"{URL}{creado['id']}", json=_datos(activo=True), headers=headers_auth).json()

    assert cuerpo["activo"] is False


def test_patch_solo_cambia_lo_enviado(client, headers_auth):
    creado = _crear(client, headers_auth)

    cuerpo = client.patch(f"{URL}{creado['id']}", json={"direccion": "Calle 1"}, headers=headers_auth).json()

    assert cuerpo == creado | {"direccion": "Calle 1"}


@pytest.mark.parametrize("campo", ["telefono", "correo", "direccion"])
def test_patch_null_borra_los_opcionales(client, headers_auth, campo):
    creado = _crear(client, headers_auth)

    assert client.patch(f"{URL}{creado['id']}", json={campo: None}, headers=headers_auth).json()[campo] is None


@pytest.mark.parametrize("campo", ["tipo_documento", "numero_documento", "nombre", "activo"])
def test_patch_null_en_obligatorios_da_422(client, headers_auth, campo):
    creado = _crear(client, headers_auth)

    assert client.patch(f"{URL}{creado['id']}", json={campo: None}, headers=headers_auth).status_code == 422


def test_patch_revisa_el_tipo_con_el_numero_guardado(client, headers_auth):
    """Cambiar solo el tipo a NIT con una cédula de 10 dígitos sirve; a CE con guion, no."""
    creado = _crear(client, headers_auth)

    assert client.patch(f"{URL}{creado['id']}", json={"tipo_documento": "NIT"}, headers=headers_auth).status_code == 200
    otro = _crear(client, headers_auth, tipo_documento="NIT", numero_documento="900123456-7")
    respuesta = client.patch(f"{URL}{otro['id']}", json={"tipo_documento": "CC"}, headers=headers_auth)
    assert respuesta.status_code == 422
    assert "cédula" in respuesta.json()["detail"]


def test_el_cajero_edita_datos(client, headers_auth, headers_cajero):
    creado = _crear(client, headers_auth)

    assert client.patch(f"{URL}{creado['id']}", json={"telefono": "3001112233"}, headers=headers_cajero).status_code == 200
    assert client.put(f"{URL}{creado['id']}", json=_datos(nombre="Ana María"), headers=headers_cajero).status_code == 200


# --- Activar, desactivar y eliminar (solo administrador) ---


def test_el_admin_desactiva_y_activa(client, headers_auth):
    creado = _crear(client, headers_auth)
    url = f"{URL}{creado['id']}"

    assert client.patch(url, json={"activo": False}, headers=headers_auth).json()["activo"] is False
    assert client.patch(url, json={"activo": True}, headers=headers_auth).json()["activo"] is True


def test_el_cajero_no_desactiva(client, headers_auth, headers_cajero):
    creado = _crear(client, headers_auth)

    respuesta = client.patch(f"{URL}{creado['id']}", json={"activo": False, "nombre": "X"}, headers=headers_cajero)

    assert respuesta.status_code == 403
    assert client.get(f"{URL}{creado['id']}", headers=headers_auth).json() == creado


def test_el_admin_elimina(client, headers_auth, db):
    creado = _crear(client, headers_auth)

    assert client.delete(f"{URL}{creado['id']}", headers=headers_auth).status_code == 204
    assert client.get(f"{URL}{creado['id']}", headers=headers_auth).status_code == 404


def test_el_cajero_no_elimina(client, headers_auth, headers_cajero):
    creado = _crear(client, headers_auth)

    assert client.delete(f"{URL}{creado['id']}", headers=headers_cajero).status_code == 403
    assert client.get(f"{URL}{creado['id']}", headers=headers_auth).status_code == 200


# --- Otra empresa ---


@pytest.mark.parametrize("metodo", ["get", "put", "patch", "delete"])
def test_cliente_de_otra_empresa_da_404(client, headers_auth, headers_otra_empresa, metodo):
    creado = _crear(client, headers_auth)
    kwargs = {"json": _datos(nombre="Hackeado")} if metodo in ("put", "patch") else {}

    respuesta = getattr(client, metodo)(f"{URL}{creado['id']}", headers=headers_otra_empresa, **kwargs)

    assert respuesta.status_code == 404
    assert client.get(f"{URL}{creado['id']}", headers=headers_auth).json() == creado


def test_el_listado_no_trae_clientes_de_otra_empresa(client, headers_auth, headers_otra_empresa):
    _crear(client, headers_auth)

    assert [c["nombre"] for c in client.get(URL, headers=headers_otra_empresa).json()] == ["Consumidor final"]


def test_eliminar_la_empresa_borra_sus_clientes(client, db, empresa_existente, headers_auth):
    _crear(client, headers_auth)

    client.delete(f"/empresas/{empresa_existente['id']}", headers=headers_auth)

    db.expire_all()
    assert db.scalars(select(Cliente).where(Cliente.empresa_id == empresa_existente["id"])).all() == []


@pytest.mark.parametrize("metodo", ["get", "put", "patch", "delete"])
def test_id_fuera_de_rango(client, headers_auth, metodo):
    kwargs = {"json": _datos()} if metodo in ("put", "patch") else {}

    assert getattr(client, metodo)(f"{URL}99999999999", headers=headers_auth, **kwargs).status_code == 422

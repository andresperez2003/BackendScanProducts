"""p013 · Usuarios por empresa (f010)."""

import pytest

from app.models.intento_login import IntentoLogin
from app.security import verificar_contrasena
from tests.conftest import crear_usuario, headers_de, usuario_de

URL = "/usuarios/"
ME = "/auth/me"


def _login(client, usuario, contrasena):
    return client.post("/auth/login", data={"username": usuario, "password": contrasena})


def _nuevo(**cambios):
    return {"nombre": "Ana Pérez", "usuario": "ana", "contrasena": "clave-ana-1", "rol": "cajero"} | cambios


@pytest.fixture
def otro_admin(db, empresa_existente):
    return crear_usuario(db, empresa_existente["id"], "admin_dos", rol="admin")


# --- GET /usuarios ---


def test_listar_usuarios_de_la_empresa(client, admin_uno, cajero, headers_auth, headers_otra_empresa):
    respuesta = client.get(URL, headers=headers_auth)

    assert respuesta.status_code == 200
    assert {u["usuario"] for u in respuesta.json()} == {"empresa_uno", "cajero_uno"}  # sin los de otra empresa
    assert all("contrasena" not in u for u in respuesta.json())


def test_listar_incluye_desactivados(client, db, empresa_existente, headers_auth):
    crear_usuario(db, empresa_existente["id"], "ex_cajero", activo=False)

    usuarios = {u["usuario"]: u for u in client.get(URL, headers=headers_auth).json()}

    assert usuarios["ex_cajero"]["activo"] is False


# --- POST /usuarios ---


def test_crear_cajero(client, db, empresa_existente, headers_auth):
    respuesta = client.post(URL, json=_nuevo(), headers=headers_auth)

    assert respuesta.status_code == 201
    cuerpo = respuesta.json()
    assert cuerpo["nombre"] == "Ana Pérez"
    assert cuerpo["usuario"] == "ana"
    assert cuerpo["rol"] == "cajero"
    assert cuerpo["activo"] is True
    assert "contrasena" not in cuerpo
    guardado = usuario_de(db, "ana")
    assert guardado.empresa_id == empresa_existente["id"]
    assert verificar_contrasena("clave-ana-1", guardado.contrasena)


def test_crear_sin_rol_es_cajero(client, headers_auth):
    datos = _nuevo()
    del datos["rol"]

    assert client.post(URL, json=datos, headers=headers_auth).json()["rol"] == "cajero"


def test_crear_administrador(client, headers_auth):
    datos = _nuevo(rol="admin", correo="ana@empresa.co")
    assert client.post(URL, json=datos, headers=headers_auth).json()["rol"] == "admin"


def test_el_usuario_nuevo_puede_entrar(client, headers_auth):
    client.post(URL, json=_nuevo(), headers=headers_auth)

    token = _login(client, "ana", "clave-ana-1").json()["access_token"]
    me = client.get(ME, headers={"Authorization": f"Bearer {token}"}).json()

    assert me["usuario"]["usuario"] == "ana"
    assert me["usuario"]["rol"] == "cajero"


def test_usuario_unico_en_todo_el_sistema(client, headers_auth, headers_otra_empresa):
    """Aunque "empresa_ajena" sea de otra empresa, nadie más puede usar ese usuario."""
    respuesta = client.post(URL, json=_nuevo(usuario="empresa_ajena"), headers=headers_auth)

    assert respuesta.status_code == 409
    assert respuesta.json()["detail"] == "El usuario 'empresa_ajena' ya está en uso"


def test_el_nombre_de_la_persona_se_puede_repetir(client, headers_auth):
    client.post(URL, json=_nuevo(usuario="ana1"), headers=headers_auth)

    respuesta = client.post(URL, json=_nuevo(usuario="ana2"), headers=headers_auth)

    assert respuesta.status_code == 201


@pytest.mark.parametrize(
    "cambio",
    [
        {"rol": "dueño"},
        {"contrasena": "corta"},
        {"usuario": ""},
        {"usuario": "u" * 51},
        {"nombre": ""},
        {"empresa_id": 999},  # no se puede crear en otra empresa
        {"activo": False},
    ],
)
def test_crear_datos_invalidos(client, headers_auth, cambio):
    assert client.post(URL, json=_nuevo(**cambio), headers=headers_auth).status_code == 422


# --- GET /usuarios/{id} ---


def test_obtener_usuario(client, cajero, headers_auth):
    respuesta = client.get(f"{URL}{cajero.id}", headers=headers_auth)

    assert respuesta.status_code == 200
    assert respuesta.json()["usuario"] == "cajero_uno"


def test_usuario_de_otra_empresa_no_existe(client, db, headers_auth, headers_otra_empresa):
    ajeno = usuario_de(db, "empresa_ajena")

    assert client.get(f"{URL}{ajeno.id}", headers=headers_auth).status_code == 404
    assert client.patch(f"{URL}{ajeno.id}", json={"nombre": "x"}, headers=headers_auth).status_code == 404
    respuesta = client.post(
        f"{URL}{ajeno.id}/restablecer-contrasena", json={"contrasena_nueva": "hackeada1"}, headers=headers_auth
    )
    assert respuesta.status_code == 404
    assert _login(client, "empresa_ajena", "clave1234").status_code == 200


# --- PUT / PATCH /usuarios/{id} ---


def test_actualizar_usuario(client, cajero, headers_auth):
    respuesta = client.put(
        f"{URL}{cajero.id}",
        json={"nombre": "Cajero Mañana", "usuario": "cajero_manana", "rol": "admin", "activo": True, "correo": "Manana@Empresa.co"},
        headers=headers_auth,
    )

    assert respuesta.status_code == 200
    assert respuesta.json() | {"created_at": None} == {
        "id": cajero.id,
        "nombre": "Cajero Mañana",
        "usuario": "cajero_manana",
        "correo": "manana@empresa.co",
        "rol": "admin",
        "activo": True,
        "created_at": None,
    }
    assert _login(client, "cajero_manana", "clave-cajero-1").status_code == 200


def test_actualizar_no_cambia_la_contrasena(client, cajero, headers_auth):
    respuesta = client.put(
        f"{URL}{cajero.id}",
        json={"nombre": "x", "usuario": "cajero_uno", "rol": "cajero", "activo": True, "contrasena": "nueva-1234"},
        headers=headers_auth,
    )

    assert respuesta.status_code == 422


def test_patch_cambia_solo_lo_enviado(client, cajero, headers_auth):
    respuesta = client.patch(f"{URL}{cajero.id}", json={"nombre": "Solo nombre"}, headers=headers_auth)

    assert respuesta.json()["nombre"] == "Solo nombre"
    assert respuesta.json()["usuario"] == "cajero_uno"
    assert respuesta.json()["rol"] == "cajero"


def test_patch_usuario_duplicado(client, cajero, headers_auth):
    respuesta = client.patch(f"{URL}{cajero.id}", json={"usuario": "empresa_uno"}, headers=headers_auth)

    assert respuesta.status_code == 409
    assert _login(client, "cajero_uno", "clave-cajero-1").status_code == 200


def test_desactivar_cierra_las_sesiones_y_no_deja_entrar(client, cajero, headers_auth, headers_cajero):
    assert client.get(ME, headers=headers_cajero).status_code == 200

    client.patch(f"{URL}{cajero.id}", json={"activo": False}, headers=headers_auth)

    assert client.get(ME, headers=headers_cajero).status_code == 401
    respuesta = _login(client, "cajero_uno", "clave-cajero-1")
    assert respuesta.status_code == 403
    assert "desactivado" in respuesta.json()["detail"]


def test_un_desactivado_con_contrasena_incorrecta_recibe_el_401_de_siempre(client, cajero, headers_auth):
    """El aviso de "desactivado" solo sale con la contraseña correcta."""
    client.patch(f"{URL}{cajero.id}", json={"activo": False}, headers=headers_auth)

    assert _login(client, "cajero_uno", "incorrecta").status_code == 401


def test_reactivar_deja_entrar_de_nuevo(client, cajero, headers_auth):
    client.patch(f"{URL}{cajero.id}", json={"activo": False}, headers=headers_auth)
    client.patch(f"{URL}{cajero.id}", json={"activo": True}, headers=headers_auth)

    assert _login(client, "cajero_uno", "clave-cajero-1").status_code == 200


def test_cambiar_el_rol_aplica_de_inmediato(client, cajero, headers_auth, headers_cajero):
    """El rol se lee de la base en cada petición: el token del cajero ya sirve como admin."""
    assert client.get(URL, headers=headers_cajero).status_code == 403

    client.patch(f"{URL}{cajero.id}", json={"rol": "admin", "correo": "cajero@empresa.co"}, headers=headers_auth)

    assert client.get(URL, headers=headers_cajero).status_code == 200


def test_no_hay_delete(client, cajero, headers_auth):
    assert client.delete(f"{URL}{cajero.id}", headers=headers_auth).status_code == 405


# --- Último administrador ---


def test_el_unico_admin_no_puede_bajarse_de_rol(client, admin_uno, headers_auth):
    respuesta = client.patch(f"{URL}{admin_uno.id}", json={"rol": "cajero"}, headers=headers_auth)

    assert respuesta.status_code == 409
    assert "al menos un administrador" in respuesta.json()["detail"]
    assert client.get(URL, headers=headers_auth).status_code == 200  # sigue siendo admin


def test_el_unico_admin_no_puede_desactivarse(client, admin_uno, headers_auth):
    respuesta = client.patch(f"{URL}{admin_uno.id}", json={"activo": False}, headers=headers_auth)

    assert respuesta.status_code == 409
    assert client.get(ME, headers=headers_auth).status_code == 200


def test_con_otro_admin_si_se_puede(client, admin_uno, otro_admin, headers_auth):
    respuesta = client.patch(f"{URL}{admin_uno.id}", json={"rol": "cajero"}, headers=headers_auth)

    assert respuesta.status_code == 200
    # Ya es cajero: este token ya no administra usuarios.
    assert client.get(URL, headers=headers_auth).status_code == 403


def test_un_admin_desactivado_no_cuenta(client, db, admin_uno, empresa_existente, headers_auth):
    crear_usuario(db, empresa_existente["id"], "admin_viejo", rol="admin", activo=False)

    respuesta = client.patch(f"{URL}{admin_uno.id}", json={"rol": "cajero"}, headers=headers_auth)

    assert respuesta.status_code == 409


def test_cambiar_nombre_del_unico_admin_si_se_puede(client, admin_uno, headers_auth):
    respuesta = client.put(
        f"{URL}{admin_uno.id}",
        json={"nombre": "Dueña", "usuario": "duena", "rol": "admin", "activo": True, "correo": "uno@empresa.co"},
        headers=headers_auth,
    )

    assert respuesta.status_code == 200
    assert client.get(ME, headers=headers_auth).json()["usuario"]["usuario"] == "duena"


# --- POST /usuarios/{id}/restablecer-contrasena ---


def _restablecer(client, usuario_id, headers, contrasena="nueva-clave-1"):
    return client.post(f"{URL}{usuario_id}/restablecer-contrasena", json={"contrasena_nueva": contrasena}, headers=headers)


def test_restablecer_contrasena(client, cajero, headers_auth, headers_cajero):
    respuesta = _restablecer(client, cajero.id, headers_auth)

    assert respuesta.status_code == 204
    assert _login(client, "cajero_uno", "clave-cajero-1").status_code == 401
    assert _login(client, "cajero_uno", "nueva-clave-1").status_code == 200
    assert client.get(ME, headers=headers_cajero).status_code == 401  # sesiones cerradas


def test_restablecer_desbloquea(client, db, cajero, headers_auth):
    for _ in range(5):
        _login(client, "cajero_uno", "incorrecta")
    assert _login(client, "cajero_uno", "clave-cajero-1").status_code == 429

    _restablecer(client, cajero.id, headers_auth)

    assert db.get(IntentoLogin, "cajero_uno") is None
    assert _login(client, "cajero_uno", "nueva-clave-1").status_code == 200


def test_restablecer_la_propia_no_se_permite(client, admin_uno, headers_auth):
    respuesta = _restablecer(client, admin_uno.id, headers_auth)

    assert respuesta.status_code == 409
    assert "Cambiar contraseña" in respuesta.json()["detail"]


def test_restablecer_contrasena_corta(client, cajero, headers_auth):
    assert _restablecer(client, cajero.id, headers_auth, "corta").status_code == 422


# --- Login del cajero ---


def test_el_cajero_cambia_su_propia_contrasena(client, cajero, headers_cajero):
    respuesta = client.post(
        "/auth/cambiar-contrasena",
        json={"contrasena_actual": "clave-cajero-1", "contrasena_nueva": "otra-clave-9"},
        headers=headers_cajero,
    )

    assert respuesta.status_code == 200
    assert _login(client, "cajero_uno", "otra-clave-9").status_code == 200


def test_eliminar_la_empresa_borra_sus_usuarios(client, db, cajero, empresa_existente, headers_auth):
    client.delete(f"/empresas/{empresa_existente['id']}", headers=headers_auth)

    db.expire_all()
    assert usuario_de(db, "cajero_uno") is None
    assert usuario_de(db, "empresa_uno") is None


def test_token_de_un_usuario_borrado(client, db, empresa_existente, headers_auth):
    """Un token cuyo usuario ya no existe (ej. borraron la empresa) es inválido."""
    huerfano = headers_de(999_999)

    assert client.get(ME, headers=huerfano).status_code == 401

from sqlalchemy import select

from app.models.empresa import Empresa
from app.security import verificar_contrasena
from tests.conftest import headers_de, usuario_de

URL = "/empresas/"
# Cómo queda una empresa nueva: sin IVA (f011) y sin datos para el comprobante (f016).
SIN_IVA = {"iva_activo": False, "iva_porcentaje": None, "iva_todos": True, "nit": None, "direccion": None, "telefono": None}


def _datos(**cambios):
    datos = {"nombre": "Empresa Dos", "usuario": "empresa_dos", "correo": "dos@empresa.co", "contrasena": "clave1234"}
    return datos | cambios


def _crear_otra(client, db):
    """Crea una segunda empresa y devuelve (datos, headers con el token de su administrador)."""
    otra = client.post(URL, json=_datos()).json()
    return otra, headers_de(usuario_de(db, "empresa_dos").id)


# --- POST /empresas (público) ---


def test_crear_empresa(client, db):
    respuesta = client.post(URL, json=_datos())

    assert respuesta.status_code == 201
    cuerpo = respuesta.json()
    assert cuerpo == {"id": cuerpo["id"], "nombre": "Empresa Dos"} | SIN_IVA


def test_crear_empresa_crea_su_primer_administrador(client, db):
    """f010: el usuario del registro es el primer administrador de la empresa."""
    empresa_id = client.post(URL, json=_datos()).json()["id"]

    admin = usuario_de(db, "empresa_dos")
    assert admin.empresa_id == empresa_id
    assert admin.rol == "admin"
    assert admin.activo is True
    assert admin.nombre == "empresa_dos"


def test_crear_empresa_no_devuelve_contrasena(client):
    respuesta = client.post(URL, json=_datos())

    assert "contrasena" not in respuesta.json()


def test_crear_empresa_guarda_contrasena_hasheada(client, db):
    client.post(URL, json=_datos())

    guardada = usuario_de(db, "empresa_dos").contrasena
    assert guardada != "clave1234"
    assert verificar_contrasena("clave1234", guardada)


def test_crear_empresa_usuario_duplicado(client, db, empresa_existente):
    respuesta = client.post(URL, json=_datos(usuario="empresa_uno"))

    assert respuesta.status_code == 409
    assert respuesta.json()["detail"] == "El usuario 'empresa_uno' ya está en uso"
    # No queda una empresa sin usuarios.
    assert db.scalar(select(Empresa).where(Empresa.nombre == "Empresa Dos")) is None


def test_crear_empresa_usuario_de_un_cajero_duplicado(client, cajero):
    """El usuario es único entre todos los usuarios, no solo entre administradores."""
    respuesta = client.post(URL, json=_datos(usuario="cajero_uno"))

    assert respuesta.status_code == 409


def test_crear_empresa_falta_campo(client):
    datos = _datos()
    del datos["usuario"]

    respuesta = client.post(URL, json=datos)

    assert respuesta.status_code == 422


def test_crear_empresa_contrasena_vacia(client):
    respuesta = client.post(URL, json=_datos(contrasena=""))

    assert respuesta.status_code == 422


def test_crear_empresa_contrasena_corta(client):
    respuesta = client.post(URL, json=_datos(contrasena="a" * 7))

    assert respuesta.status_code == 422


def test_crear_empresa_contrasena_minima(client):
    respuesta = client.post(URL, json=_datos(contrasena="a" * 8))

    assert respuesta.status_code == 201


def test_crear_empresa_contrasena_maxima(client):
    respuesta = client.post(URL, json=_datos(contrasena="a" * 128))

    assert respuesta.status_code == 201


def test_crear_empresa_contrasena_muy_larga(client):
    respuesta = client.post(URL, json=_datos(contrasena="a" * 129))

    assert respuesta.status_code == 422


def test_crear_empresa_usuario_muy_largo(client):
    respuesta = client.post(URL, json=_datos(usuario="u" * 51))

    assert respuesta.status_code == 422


def test_error_validacion_no_devuelve_contrasena(client):
    datos = _datos(contrasena="MiClaveSecreta")
    del datos["nombre"]

    respuesta = client.post(URL, json=datos)

    assert respuesta.status_code == 422
    assert "MiClaveSecreta" not in respuesta.text
    error = respuesta.json()["detail"][0]
    assert error["loc"] == ["body", "nombre"]
    assert "input" not in error


# --- GET /empresas (ya no existe) ---


def test_listar_empresas_no_existe(client, headers_auth):
    """El listado exponía el usuario de login de todas las empresas."""
    respuesta = client.get(URL, headers=headers_auth)

    assert respuesta.status_code == 405


# --- GET /empresas/{id} ---


def test_obtener_empresa(client, empresa_existente, headers_auth):
    respuesta = client.get(f"{URL}{empresa_existente['id']}", headers=headers_auth)

    assert respuesta.status_code == 200
    assert respuesta.json() == empresa_existente


def test_obtener_empresa_sin_token(client, empresa_existente):
    respuesta = client.get(f"{URL}{empresa_existente['id']}")

    assert respuesta.status_code == 401


def test_obtener_otra_empresa(client, db, empresa_existente, headers_auth):
    otra, _ = _crear_otra(client, db)

    respuesta = client.get(f"{URL}{otra['id']}", headers=headers_auth)

    assert respuesta.status_code == 403
    assert "usuario" not in respuesta.json()


def test_obtener_empresa_inexistente(client, headers_auth):
    respuesta = client.get(f"{URL}999999", headers=headers_auth)

    assert respuesta.status_code == 403


def test_obtener_empresa_id_fuera_de_rango(client, headers_auth):
    respuesta = client.get(f"{URL}99999999999", headers=headers_auth)

    assert respuesta.status_code == 422


def test_obtener_empresa_id_cero(client, headers_auth):
    respuesta = client.get(f"{URL}0", headers=headers_auth)

    assert respuesta.status_code == 422


# --- PUT /empresas/{id} ---


def test_actualizar_empresa(client, db, empresa_existente, headers_auth):
    empresa_id = empresa_existente["id"]

    respuesta = client.put(
        f"{URL}{empresa_id}",
        json={"nombre": "Nuevo"},
        headers=headers_auth,
    )

    assert respuesta.status_code == 200
    assert respuesta.json() == {"id": empresa_id, "nombre": "Nuevo"} | SIN_IVA
    assert verificar_contrasena("secreta123", usuario_de(db, "empresa_uno").contrasena)


def test_actualizar_empresa_con_contrasena_rechazada(client, db, empresa_existente, headers_auth):
    empresa_id = empresa_existente["id"]

    respuesta = client.put(
        f"{URL}{empresa_id}",
        json={"nombre": "Nuevo", "contrasena": "nueva12345"},
        headers=headers_auth,
    )

    assert respuesta.status_code == 422
    assert verificar_contrasena("secreta123", usuario_de(db, "empresa_uno").contrasena)


def test_actualizar_empresa_con_usuario_rechazado(client, db, empresa_existente, headers_auth):
    """f010: el usuario es de cada persona (se cambia en /usuarios), no de la empresa."""
    respuesta = client.put(
        f"{URL}{empresa_existente['id']}",
        json={"nombre": "Cambio", "usuario": "otro_usuario"},
        headers=headers_auth,
    )

    assert respuesta.status_code == 422
    assert usuario_de(db, "empresa_uno") is not None


def test_actualizar_empresa_falta_campo(client, empresa_existente, headers_auth):
    respuesta = client.put(
        f"{URL}{empresa_existente['id']}", json={}, headers=headers_auth
    )

    assert respuesta.status_code == 422


def test_actualizar_empresa_sin_token(client, empresa_existente):
    respuesta = client.put(
        f"{URL}{empresa_existente['id']}", json={"nombre": "Nuevo", "usuario": "nuevo"}
    )

    assert respuesta.status_code == 401


def test_actualizar_otra_empresa(client, db, empresa_existente, headers_auth):
    otra, _ = _crear_otra(client, db)

    respuesta = client.put(f"{URL}{otra['id']}", json={"nombre": "Hackeada"}, headers=headers_auth)

    assert respuesta.status_code == 403
    assert respuesta.json()["detail"] == "No tienes permiso sobre esta empresa"


# --- PATCH /empresas/{id} ---


def test_patch_un_campo(client, empresa_existente, headers_auth):
    respuesta = client.patch(
        f"{URL}{empresa_existente['id']}", json={"nombre": "Editada"}, headers=headers_auth
    )

    assert respuesta.status_code == 200
    assert respuesta.json() == empresa_existente | {"nombre": "Editada"}


def test_patch_contrasena_rechazada(client, db, empresa_existente, headers_auth):
    empresa_id = empresa_existente["id"]

    respuesta = client.patch(
        f"{URL}{empresa_id}", json={"contrasena": "otra12345"}, headers=headers_auth
    )

    assert respuesta.status_code == 422
    assert verificar_contrasena("secreta123", usuario_de(db, "empresa_uno").contrasena)


def test_patch_null_se_ignora(client, empresa_existente, headers_auth):
    respuesta = client.patch(
        f"{URL}{empresa_existente['id']}", json={"nombre": None}, headers=headers_auth
    )

    assert respuesta.status_code == 200
    assert respuesta.json() == empresa_existente


def test_patch_body_vacio(client, db, empresa_existente, headers_auth):
    empresa_id = empresa_existente["id"]

    respuesta = client.patch(f"{URL}{empresa_id}", json={}, headers=headers_auth)

    assert respuesta.status_code == 200
    assert respuesta.json() == empresa_existente


def test_patch_usuario_rechazado(client, empresa_existente, headers_auth):
    respuesta = client.patch(
        f"{URL}{empresa_existente['id']}", json={"usuario": "otro"}, headers=headers_auth
    )

    assert respuesta.status_code == 422


def test_patch_sin_token(client, empresa_existente):
    respuesta = client.patch(f"{URL}{empresa_existente['id']}", json={"nombre": "x"})

    assert respuesta.status_code == 401


def test_patch_otra_empresa(client, db, empresa_existente, headers_auth):
    otra, headers_otra = _crear_otra(client, db)

    respuesta = client.patch(f"{URL}{otra['id']}", json={"nombre": "Hackeada"}, headers=headers_auth)

    assert respuesta.status_code == 403
    assert client.get(f"{URL}{otra['id']}", headers=headers_otra).json() == otra


# --- DELETE /empresas/{id} ---


def test_eliminar_empresa(client, db, empresa_existente, headers_auth):
    respuesta = client.delete(f"{URL}{empresa_existente['id']}", headers=headers_auth)

    assert respuesta.status_code == 204
    assert db.scalars(select(Empresa)).all() == []


def test_eliminar_empresa_sin_token(client, empresa_existente):
    respuesta = client.delete(f"{URL}{empresa_existente['id']}")

    assert respuesta.status_code == 401


def test_eliminar_otra_empresa(client, db, empresa_existente, headers_auth):
    otra, _ = _crear_otra(client, db)

    respuesta = client.delete(f"{URL}{otra['id']}", headers=headers_auth)

    assert respuesta.status_code == 403
    assert db.get(Empresa, otra["id"]) is not None

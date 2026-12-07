"""p062 · Recuperar la contraseña por correo y correo obligatorio del administrador (f032)."""

import smtplib
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models.intento_login import IntentoLogin
from app.models.recuperacion import RecuperacionContrasena
from app.routers.auth import MENSAJE_RECUPERAR
from app.services import correo as servicio_correo
from tests.conftest import crear_usuario, usuario_de

RECUPERAR = "/auth/recuperar-contrasena"
VALIDAR = "/auth/restablecer-contrasena/validar"
RESTABLECER = "/auth/restablecer-contrasena"
CAMBIAR_CORREO = "/auth/cambiar-correo"
USUARIOS = "/usuarios/"
ENLACE_INVALIDO = "El enlace para restablecer la contraseña no es válido o ya venció. Pide uno nuevo"
ADMIN_SIN_CORREO = "Un administrador necesita correo: es por donde recupera su contraseña"


@pytest.fixture
def correos(monkeypatch):
    """Los correos que la app "envía": (destinatario, asunto, texto, html)."""
    enviados = []
    monkeypatch.setattr(servicio_correo, "enviar", lambda *args: enviados.append(args))
    return enviados


def _pedir(client, usuario_o_correo):
    return client.post(RECUPERAR, json={"usuario_o_correo": usuario_o_correo})


def _token(correo_enviado) -> str:
    texto = correo_enviado[2]
    return texto.split("#token=")[1].split()[0]


def _login(client, usuario, contrasena):
    return client.post("/auth/login", data={"username": usuario, "password": contrasena})


def _restablecer(client, token, contrasena="clave-nueva-1"):
    return client.post(RESTABLECER, json={"token": token, "contrasena_nueva": contrasena})


# --- Correo obligatorio del administrador ---


def test_registro_sin_correo_da_422(client):
    respuesta = client.post("/empresas/", json={"nombre": "X", "usuario": "sin_correo", "contrasena": "clave1234"})

    assert respuesta.status_code == 422
    assert respuesta.json()["detail"][0]["loc"] == ["body", "correo"]


@pytest.mark.parametrize("correo", ["", "   ", "no-es-correo", "a@b", "con espacio@x.co"])
def test_registro_con_correo_invalido_da_422(client, correo):
    datos = {"nombre": "X", "usuario": "correo_malo", "correo": correo, "contrasena": "clave1234"}

    assert client.post("/empresas/", json=datos).status_code == 422


def test_registro_guarda_el_correo_en_minusculas(client, db):
    datos = {"nombre": "X", "usuario": "mayus", "correo": "  Dueno@Tienda.CO ", "contrasena": "clave1234"}
    client.post("/empresas/", json=datos)

    assert usuario_de(db, "mayus").correo == "dueno@tienda.co"


def test_me_trae_el_correo(client, headers_auth):
    assert client.get("/auth/me", headers=headers_auth).json()["usuario"]["correo"] == "uno@empresa.co"


def test_crear_administrador_sin_correo_da_422(client, headers_auth):
    datos = {"nombre": "Otro", "usuario": "otro_admin", "contrasena": "clave-1234", "rol": "admin"}

    respuesta = client.post(USUARIOS, json=datos, headers=headers_auth)

    assert respuesta.status_code == 422
    assert ADMIN_SIN_CORREO in respuesta.text


def test_crear_cajero_sin_correo_si_se_puede(client, headers_auth):
    datos = {"nombre": "Caja", "usuario": "caja_sin", "contrasena": "clave-1234", "rol": "cajero"}

    respuesta = client.post(USUARIOS, json=datos, headers=headers_auth)

    assert respuesta.status_code == 201
    assert respuesta.json()["correo"] is None


def test_subir_a_administrador_sin_correo_da_422(client, cajero, headers_auth):
    respuesta = client.patch(f"{USUARIOS}{cajero.id}", json={"rol": "admin"}, headers=headers_auth)

    assert respuesta.status_code == 422
    assert respuesta.json()["detail"] == ADMIN_SIN_CORREO


def test_put_que_quita_el_correo_a_un_administrador_da_422(client, admin_uno, headers_auth):
    datos = {"nombre": "Uno", "usuario": "empresa_uno", "rol": "admin", "activo": True}

    respuesta = client.put(f"{USUARIOS}{admin_uno.id}", json=datos, headers=headers_auth)

    assert respuesta.status_code == 422
    assert client.get("/auth/me", headers=headers_auth).json()["usuario"]["correo"] == "uno@empresa.co"


def test_administrador_de_antes_sin_correo_hay_que_ponerselo_al_editarlo(client, db, empresa_existente, headers_auth):
    """Los administradores de antes de f032 no tienen correo: editarlos lo exige."""
    viejo = crear_usuario(db, empresa_existente["id"], "admin_viejo", rol="admin")

    sin = client.patch(f"{USUARIOS}{viejo.id}", json={"nombre": "Viejo"}, headers=headers_auth)
    con = client.patch(f"{USUARIOS}{viejo.id}", json={"nombre": "Viejo", "correo": "viejo@x.co"}, headers=headers_auth)

    assert sin.status_code == 422
    assert con.status_code == 200
    assert con.json()["correo"] == "viejo@x.co"


def test_desactivar_un_administrador_sin_correo_si_se_puede(client, db, empresa_existente, headers_auth):
    viejo = crear_usuario(db, empresa_existente["id"], "admin_viejo", rol="admin")

    respuesta = client.patch(f"{USUARIOS}{viejo.id}", json={"activo": False}, headers=headers_auth)

    assert respuesta.status_code == 200


def test_put_a_un_cajero_sin_correo_lo_deja_sin_correo(client, db, empresa_existente, headers_auth):
    caja = crear_usuario(db, empresa_existente["id"], "caja_con", correo="caja@x.co")
    datos = {"nombre": "Caja", "usuario": "caja_con", "rol": "cajero", "activo": True}

    respuesta = client.put(f"{USUARIOS}{caja.id}", json=datos, headers=headers_auth)

    assert respuesta.status_code == 200
    assert respuesta.json()["correo"] is None


# --- POST /auth/cambiar-correo ---


def test_cambiar_el_propio_correo(client, headers_auth):
    respuesta = client.post(CAMBIAR_CORREO, json={"contrasena": "secreta123", "correo": "Nuevo@Uno.co"}, headers=headers_auth)

    assert respuesta.status_code == 200
    assert respuesta.json()["correo"] == "nuevo@uno.co"


def test_cambiar_correo_sigue_con_la_sesion_abierta(client, headers_auth):
    client.post(CAMBIAR_CORREO, json={"contrasena": "secreta123", "correo": "nuevo@uno.co"}, headers=headers_auth)

    assert client.get("/auth/me", headers=headers_auth).status_code == 200


def test_cambiar_correo_con_contrasena_incorrecta_da_400_y_cuenta_para_el_bloqueo(client, db, admin_uno, headers_auth):
    respuesta = client.post(CAMBIAR_CORREO, json={"contrasena": "incorrecta", "correo": "x@x.co"}, headers=headers_auth)

    assert respuesta.status_code == 400
    assert respuesta.json()["detail"] == "La contraseña actual es incorrecta"
    assert db.get(IntentoLogin, "empresa_uno").fallidos == 1
    db.refresh(admin_uno)
    assert admin_uno.correo == "uno@empresa.co"


def test_cambiar_correo_bloqueado_da_429(client, headers_auth):
    for _ in range(5):
        respuesta = client.post(CAMBIAR_CORREO, json={"contrasena": "incorrecta", "correo": "x@x.co"}, headers=headers_auth)

    assert respuesta.status_code == 429


def test_cambiar_correo_vacio_da_422(client, headers_auth):
    respuesta = client.post(CAMBIAR_CORREO, json={"contrasena": "secreta123", "correo": ""}, headers=headers_auth)

    assert respuesta.status_code == 422


def test_el_cajero_tambien_puede_poner_su_correo(client, headers_cajero):
    respuesta = client.post(CAMBIAR_CORREO, json={"contrasena": "clave-cajero-1", "correo": "caja@uno.co"}, headers=headers_cajero)

    assert respuesta.status_code == 200


def test_cambiar_correo_sin_sesion_da_401(client):
    assert client.post(CAMBIAR_CORREO, json={"contrasena": "x", "correo": "x@x.co"}).status_code == 401


# --- POST /auth/recuperar-contrasena ---


def test_pedir_por_usuario_envia_el_enlace_a_su_correo(client, correos, empresa_existente):
    respuesta = _pedir(client, "empresa_uno")

    assert respuesta.status_code == 202
    assert respuesta.json() == {"detail": MENSAJE_RECUPERAR}
    [(destinatario, asunto, texto, html)] = correos
    assert destinatario == "uno@empresa.co"
    assert asunto == "Restablece tu contraseña de ScanProducts"
    assert '"empresa_uno" de Empresa Uno' in texto
    assert "vence en 30 minutos" in texto
    assert f"{get_settings().url_frontend}/restablecer-contrasena#token=" in texto
    assert _token(correos[0]) in html


def test_pedir_por_correo_sin_importar_mayusculas(client, correos, empresa_existente):
    _pedir(client, "  UNO@Empresa.co ")

    assert [c[0] for c in correos] == ["uno@empresa.co"]


def test_pedir_por_correo_envia_un_enlace_por_cada_cuenta(client, db, correos, empresa_existente):
    """Una persona puede llevar dos empresas con el mismo correo."""
    client.post("/empresas/", json={"nombre": "Segunda", "usuario": "dueno_dos", "correo": "uno@empresa.co", "contrasena": "clave1234"})

    _pedir(client, "uno@empresa.co")

    assert len(correos) == 2
    assert len({_token(c) for c in correos}) == 2
    assert any('"dueno_dos" de Segunda' in c[2] for c in correos)


@pytest.mark.parametrize("dato", ["no_existe", "nadie@ninguna.co", "correo-malo@", "@"])
def test_pedir_para_una_cuenta_que_no_existe_responde_igual_y_no_envia(client, correos, dato):
    respuesta = _pedir(client, dato)

    assert respuesta.status_code == 202
    assert respuesta.json() == {"detail": MENSAJE_RECUPERAR}
    assert correos == []


def test_pedir_para_un_usuario_sin_correo_responde_igual_y_no_envia(client, correos, cajero):
    respuesta = _pedir(client, "cajero_uno")

    assert respuesta.status_code == 202
    assert correos == []


def test_pedir_para_un_usuario_desactivado_no_envia(client, db, correos, empresa_existente):
    crear_usuario(db, empresa_existente["id"], "caja_off", correo="off@x.co", activo=False)

    _pedir(client, "caja_off")

    assert correos == []


def test_pedir_vacio_da_422(client):
    assert _pedir(client, "   ").status_code == 422


def test_el_token_no_se_guarda_en_la_base(client, db, correos, empresa_existente):
    _pedir(client, "empresa_uno")
    token = _token(correos[0])

    [fila] = db.scalars(select(RecuperacionContrasena)).all()
    assert fila.token_hash != token
    assert len(fila.token_hash) == 64
    assert token not in str(vars(fila))


def test_maximo_tres_enlaces_por_hora(client, correos, empresa_existente):
    respuestas = [_pedir(client, "empresa_uno") for _ in range(5)]

    assert {r.status_code for r in respuestas} == {202}
    assert len(correos) == 3


def test_el_limite_es_por_usuario(client, db, correos, empresa_existente):
    crear_usuario(db, empresa_existente["id"], "caja_correo", correo="caja@x.co")
    for _ in range(3):
        _pedir(client, "empresa_uno")

    _pedir(client, "caja_correo")

    assert len(correos) == 4


def test_los_pedidos_de_hace_mas_de_una_hora_no_cuentan(client, db, correos, admin_uno):
    for _ in range(3):
        _pedir(client, "empresa_uno")
    for fila in db.scalars(select(RecuperacionContrasena)):
        fila.created_at = datetime.now(UTC) - timedelta(hours=1, minutes=1)
    db.commit()

    _pedir(client, "empresa_uno")

    assert len(correos) == 4


def test_el_enlace_usa_frontend_url(client, correos, empresa_existente, monkeypatch):
    monkeypatch.setattr(get_settings(), "frontend_url", "https://scan.example.co/")

    _pedir(client, "empresa_uno")

    assert "https://scan.example.co/restablecer-contrasena#token=" in correos[0][2]


def test_sin_frontend_url_usa_el_primer_origen_de_cors(monkeypatch):
    monkeypatch.setattr(get_settings(), "frontend_url", None)
    monkeypatch.setattr(get_settings(), "cors_origins", "https://app.vercel.app/, http://localhost:5173")

    assert get_settings().url_frontend == "https://app.vercel.app"


# --- POST /auth/restablecer-contrasena(/validar) ---


def test_validar_un_enlace_vigente_da_204(client, correos, empresa_existente):
    _pedir(client, "empresa_uno")

    assert client.post(VALIDAR, json={"token": _token(correos[0])}).status_code == 204


def test_validar_un_enlace_inventado_da_400(client):
    respuesta = client.post(VALIDAR, json={"token": "inventado"})

    assert respuesta.status_code == 400
    assert respuesta.json()["detail"] == ENLACE_INVALIDO


def test_restablecer_cambia_la_contrasena(client, correos, empresa_existente):
    _pedir(client, "empresa_uno")

    respuesta = _restablecer(client, _token(correos[0]))

    assert respuesta.status_code == 204
    assert _login(client, "empresa_uno", "secreta123").status_code == 401
    assert _login(client, "empresa_uno", "clave-nueva-1").status_code == 200


def test_restablecer_cierra_las_sesiones_abiertas(client, correos, admin_uno, headers_auth):
    _pedir(client, "empresa_uno")

    _restablecer(client, _token(correos[0]))

    assert client.get("/auth/me", headers=headers_auth).status_code == 401


def test_el_enlace_sirve_una_sola_vez(client, correos, empresa_existente):
    _pedir(client, "empresa_uno")
    token = _token(correos[0])
    _restablecer(client, token)

    segunda = _restablecer(client, token, "otra-clave-2")

    assert segunda.status_code == 400
    assert segunda.json()["detail"] == ENLACE_INVALIDO
    assert client.post(VALIDAR, json={"token": token}).status_code == 400
    assert _login(client, "empresa_uno", "clave-nueva-1").status_code == 200


def test_un_enlace_vencido_no_sirve(client, db, correos, admin_uno):
    _pedir(client, "empresa_uno")
    fila = db.scalar(select(RecuperacionContrasena))
    fila.expira_en = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()

    respuesta = _restablecer(client, _token(correos[0]))

    assert respuesta.status_code == 400
    assert respuesta.json()["detail"] == ENLACE_INVALIDO
    assert _login(client, "empresa_uno", "secreta123").status_code == 200


def test_el_enlace_vence_a_los_30_minutos(client, db, correos, admin_uno):
    antes = datetime.now(UTC)
    _pedir(client, "empresa_uno")

    fila = db.scalar(select(RecuperacionContrasena))
    assert timedelta(minutes=29) < fila.expira_en - antes <= timedelta(minutes=30, seconds=5)


def test_pedir_otro_enlace_hace_vencer_el_anterior(client, correos, empresa_existente):
    _pedir(client, "empresa_uno")
    _pedir(client, "empresa_uno")
    primero, segundo = _token(correos[0]), _token(correos[1])

    assert _restablecer(client, primero).status_code == 400
    assert _restablecer(client, segundo).status_code == 204


def test_un_enlace_inventado_da_400(client):
    respuesta = _restablecer(client, "a" * 43)

    assert respuesta.status_code == 400
    assert respuesta.json()["detail"] == ENLACE_INVALIDO


def test_un_token_muy_largo_da_422(client):
    assert _restablecer(client, "a" * 101).status_code == 422


def test_usuario_desactivado_despues_de_pedir_el_enlace(client, db, correos, admin_uno, cajero, headers_auth):
    cajero.correo = "caja@uno.co"
    db.commit()
    _pedir(client, "cajero_uno")
    client.patch(f"{USUARIOS}{cajero.id}", json={"activo": False}, headers=headers_auth)

    assert _restablecer(client, _token(correos[0])).status_code == 400


def test_contrasena_nueva_invalida_da_422_y_el_enlace_sigue_sirviendo(client, correos, empresa_existente):
    _pedir(client, "empresa_uno")
    token = _token(correos[0])

    assert _restablecer(client, token, "corta").status_code == 422
    assert _restablecer(client, token, "a" * 129).status_code == 422
    assert _restablecer(client, token).status_code == 204


def test_restablecer_quita_el_bloqueo_por_intentos(client, correos, empresa_existente):
    for _ in range(5):
        _login(client, "empresa_uno", "incorrecta")
    assert _login(client, "empresa_uno", "secreta123").status_code == 429
    _pedir(client, "empresa_uno")

    _restablecer(client, _token(correos[0]))

    assert _login(client, "empresa_uno", "clave-nueva-1").status_code == 200


def test_el_cajero_con_correo_tambien_puede_recuperarla(client, db, correos, empresa_existente):
    crear_usuario(db, empresa_existente["id"], "caja_correo", correo="caja@x.co")
    _pedir(client, "caja_correo")

    _restablecer(client, _token(correos[0]))

    assert _login(client, "caja_correo", "clave-nueva-1").status_code == 200


def test_el_enlace_de_un_usuario_no_cambia_la_contrasena_de_otro(client, db, correos, empresa_existente, headers_otra_empresa):
    _pedir(client, "empresa_uno")

    _restablecer(client, _token(correos[0]))

    assert _login(client, "empresa_ajena", "clave1234").status_code == 200


# --- Envío del correo (app/services/correo.py) ---


class _SmtpFalso:
    """Imita smtplib.SMTP: guarda lo que se hizo."""

    instancias: list["_SmtpFalso"] = []
    falla: Exception | None = None

    def __init__(self, host, puerto, timeout):
        self.conexion = (host, puerto, timeout)
        self.pasos = []
        _SmtpFalso.instancias.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def starttls(self):
        self.pasos.append("starttls")

    def login(self, usuario, contrasena):
        if _SmtpFalso.falla:
            raise _SmtpFalso.falla
        self.pasos.append(("login", usuario, contrasena))

    def send_message(self, mensaje):
        self.pasos.append(("send", mensaje["To"], mensaje["Subject"], mensaje["From"]))


@pytest.fixture(autouse=True)
def log_del_correo_activo(monkeypatch):
    """Los tests de migraciones corren Alembic, cuyo fileConfig apaga los loggers que
    ya existían (disable_existing_loggers): sin esto, caplog no vería nada si corren antes."""
    monkeypatch.setattr(servicio_correo.log, "disabled", False)


@pytest.fixture
def smtp(monkeypatch):
    _SmtpFalso.instancias = []
    _SmtpFalso.falla = None
    monkeypatch.setattr(smtplib, "SMTP", _SmtpFalso)
    settings = get_settings()
    monkeypatch.setattr(settings, "smtp_usuario", "app@gmail.com")
    monkeypatch.setattr(settings, "smtp_contrasena", "abcd efgh ijkl mnop")
    monkeypatch.setattr(settings, "smtp_remitente", None)
    return _SmtpFalso


def test_envia_por_gmail_con_starttls(smtp):
    servicio_correo.enviar("ana@x.co", "Asunto", "Texto", "<p>Texto</p>")

    [conexion] = smtp.instancias
    assert conexion.conexion == ("smtp.gmail.com", 587, 15)
    assert conexion.pasos == [
        "starttls",
        ("login", "app@gmail.com", "abcd efgh ijkl mnop"),
        ("send", "ana@x.co", "Asunto", "ScanProducts <app@gmail.com>"),
    ]


def test_un_error_de_gmail_no_se_propaga_ni_deja_el_enlace_en_el_log(smtp, caplog):
    smtp.falla = smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted")

    servicio_correo.enviar("ana@x.co", "Asunto", "enlace#token=secreto")

    assert "No se pudo enviar el correo" in caplog.text
    assert "secreto" not in caplog.text


def test_sin_smtp_en_local_el_correo_va_al_log(monkeypatch, caplog):
    monkeypatch.setattr(get_settings(), "smtp_usuario", None)
    monkeypatch.setattr(get_settings(), "correo_en_consola", True)

    servicio_correo.enviar("ana@x.co", "Asunto", "enlace#token=abc")

    assert "modo consola" in caplog.text
    assert "enlace#token=abc" in caplog.text


def test_sin_smtp_en_produccion_no_envia_ni_escribe_el_enlace(monkeypatch, caplog):
    monkeypatch.setattr(get_settings(), "smtp_usuario", None)
    monkeypatch.setattr(get_settings(), "correo_en_consola", False)

    servicio_correo.enviar("ana@x.co", "Asunto", "enlace#token=abc")

    assert "falta configurar SMTP_USUARIO" in caplog.text
    assert "token=abc" not in caplog.text


def test_el_correo_del_enlace_sale_por_smtp(client, smtp, empresa_existente):
    """De punta a punta: el pedido llega hasta Gmail (falso) después de responder."""
    _pedir(client, "empresa_uno")

    [conexion] = smtp.instancias
    assert conexion.pasos[-1][1] == "uno@empresa.co"

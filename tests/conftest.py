import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import Base
from app.dependency import get_db
from app.main import app
from app.models.plan import Plan
from app.models.usuario import Usuario
from app.security import crear_token, hashear_contrasena

TEST_DB = "scanproducts_test"


def _url(nombre_db: str) -> str:
    settings = get_settings().model_copy(update={"postgres_db": nombre_db})
    return settings.database_url


@pytest.fixture(scope="session")
def engine():
    """Crea la base de testing desde cero y sus tablas, una vez por sesión.

    Se borra la base entera (no solo drop_all): si un cambio de modelos mueve
    una clave foránea (f031), drop_all usa el orden de los modelos nuevos y
    choca con las claves viejas que quedaron en la base.
    """
    admin = create_engine(_url("postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{TEST_DB}" WITH (FORCE)'))
        conn.execute(text(f'CREATE DATABASE "{TEST_DB}"'))
    admin.dispose()

    engine = create_engine(_url(TEST_DB))
    Base.metadata.create_all(engine)
    # Los mismos planes que crea la migración; quedan fijos para todos los tests.
    with Session(engine) as session:
        session.add_all(
            [
                Plan(nombre="Demo", precio=0, lecturas=10, dias=None, es_demo=True),
                Plan(nombre="Básico", precio=15_000, lecturas=500, dias=30),
                Plan(nombre="Pro", precio=28_000, lecturas=1_000, dias=30),
            ]
        )
        session.commit()
    yield engine
    engine.dispose()


@pytest.fixture
def db(engine):
    """Sesión dentro de una transacción que se deshace al terminar cada test.

    Los commit/rollback del CRUD se convierten en savepoints, así que nada
    llega a guardarse de verdad.
    """
    conn = engine.connect()
    transaccion = conn.begin()
    session = Session(bind=conn, join_transaction_mode="create_savepoint")
    yield session
    session.close()
    transaccion.rollback()
    conn.close()


@pytest.fixture
def client(db):
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture
def planes(db) -> dict[str, Plan]:
    """Los planes iniciales por clave: "demo", "basico" y "pro"."""
    por_nombre = {plan.nombre: plan for plan in db.scalars(select(Plan))}
    return {"demo": por_nombre["Demo"], "basico": por_nombre["Básico"], "pro": por_nombre["Pro"]}


def headers_de(usuario_id: int, version_token: int = 0) -> dict[str, str]:
    """Headers con un token válido para el usuario indicado (f010: el token es del usuario).

    Un usuario recién creado tiene version_token 0.
    """
    return {"Authorization": f"Bearer {crear_token(usuario_id, version_token)}"}


def usuario_de(db, usuario: str) -> Usuario:
    """El usuario por su nombre de login (ej. el administrador que creó el registro)."""
    return db.scalar(select(Usuario).where(Usuario.usuario == usuario))


def crear_usuario(db, empresa_id: int, usuario: str, rol: str = "cajero", contrasena: str = "clave-cajero-1", **extra) -> Usuario:
    """Crea un usuario directo en la base (sin pasar por la API)."""
    nuevo = Usuario(
        empresa_id=empresa_id, nombre=extra.pop("nombre", usuario.title()), usuario=usuario,
        contrasena=hashear_contrasena(contrasena), rol=rol, **extra,
    )
    db.add(nuevo)
    db.commit()
    db.refresh(nuevo)
    return nuevo


@pytest.fixture
def empresa_existente(client):
    respuesta = client.post(
        "/empresas/",
        json={"nombre": "Empresa Uno", "usuario": "empresa_uno", "correo": "uno@empresa.co", "contrasena": "secreta123"},
    )
    assert respuesta.status_code == 201
    return respuesta.json()


@pytest.fixture
def admin_uno(db, empresa_existente) -> Usuario:
    """El administrador que se creó al registrar "Empresa Uno"."""
    return usuario_de(db, "empresa_uno")


@pytest.fixture
def headers_auth(admin_uno):
    """Token del administrador de "Empresa Uno"."""
    return headers_de(admin_uno.id)


@pytest.fixture
def cajero(db, empresa_existente) -> Usuario:
    """Un cajero de "Empresa Uno" (contraseña clave-cajero-1)."""
    return crear_usuario(db, empresa_existente["id"], "cajero_uno")


@pytest.fixture
def headers_cajero(cajero):
    return headers_de(cajero.id)


@pytest.fixture
def headers_otra_empresa(client, db):
    """Token del administrador de una segunda empresa, para probar que no ve datos ajenos."""
    respuesta = client.post(
        "/empresas/",
        json={"nombre": "Empresa Ajena", "usuario": "empresa_ajena", "correo": "ajena@empresa.co", "contrasena": "clave1234"},
    )
    assert respuesta.status_code == 201
    return headers_de(usuario_de(db, "empresa_ajena").id)


@pytest.fixture
def supplier(client, headers_auth):
    respuesta = client.post("/suppliers/", json={"name": "Proveedor Uno"}, headers=headers_auth)
    assert respuesta.status_code == 201
    return respuesta.json()


@pytest.fixture
def product(client, headers_auth, supplier):
    respuesta = client.post(
        "/products/",
        json={"name": "Leche", "unit": "l", "supplier_id": supplier["id"], "price": 4500},
        headers=headers_auth,
    )
    assert respuesta.status_code == 201
    return respuesta.json()


@pytest.fixture
def tracking(client, headers_auth, product):
    respuesta = client.post(
        "/trackings/",
        json={"batch": "L-001", "due_date": "2026-12-31", "product_id": product["id"], "quantity": 10},
        headers=headers_auth,
    )
    assert respuesta.status_code == 201
    return respuesta.json()

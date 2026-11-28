from fastapi import APIRouter, Depends
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.crud import plan as crud_plan
from app.crud import usuario as crud_usuario
from app.dependency import get_db, get_empresa_actual, get_empresa_admin, get_usuario_actual
from app.models.empresa import Empresa
from app.models.usuario import Usuario
from app.schemas.auth import Token
from app.schemas.empresa import CambioContrasena
from app.schemas.plan import PlanDisponible, PlanRead
from app.schemas.usuario import Sesion
from app.security import crear_token

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=Token)
def login(
    form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)
):
    """Login de un usuario de una empresa (administrador o cajero).

    401 usuario o contraseña incorrectos · 403 usuario desactivado · 429 bloqueado.
    """
    usuario = crud_usuario.autenticar(db, form.username, form.password)
    return Token(access_token=crear_token(usuario.id, usuario.version_token))


@router.get("/me", response_model=Sesion)
def sesion_actual(usuario: Usuario = Depends(get_usuario_actual)):
    """Quién inició sesión (con su rol) y de qué empresa es."""
    return Sesion(usuario=usuario, empresa=usuario.empresa)


@router.get("/plan", response_model=PlanRead)
def plan_actual(db: Session = Depends(get_db), empresa: Empresa = Depends(get_empresa_actual)):
    """Plan de la empresa y lecturas de fotos usadas y restantes en el periodo actual.

    Lo ven los dos roles: el cajero también lee fotos al crear seguimientos.
    """
    return crud_plan.estado(db, empresa)


@router.get("/planes", response_model=list[PlanDisponible], dependencies=[Depends(get_empresa_admin)])
def planes_disponibles(db: Session = Depends(get_db)):
    """Planes que la empresa puede adquirir (activos, sin la demo), del más barato al más caro.

    Solo administradores. Se adquieren comunicándose con soporte (ver `soporte` en GET /auth/plan).
    """
    return crud_plan.disponibles(db)


@router.post("/cambiar-contrasena", response_model=Token)
def cambiar_contrasena(
    datos: CambioContrasena,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
):
    """Cambia la contraseña del usuario e invalida todos sus tokens anteriores.

    Devuelve un token nuevo para que quien la cambió siga con la sesión abierta.
    """
    crud_usuario.cambiar_contrasena(db, usuario, datos.contrasena_actual, datos.contrasena_nueva)
    return Token(access_token=crear_token(usuario.id, usuario.version_token))

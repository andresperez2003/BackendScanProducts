from fastapi import APIRouter, BackgroundTasks, Depends
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.crud import plan as crud_plan
from app.crud import recuperacion as crud_recuperacion
from app.crud import usuario as crud_usuario
from app.dependency import get_db, get_empresa_actual, get_empresa_admin, get_usuario_actual
from app.models.empresa import Empresa
from app.models.usuario import Usuario
from app.schemas.auth import Token
from app.schemas.empresa import CambioContrasena
from app.schemas.plan import PlanDisponible, PlanRead
from app.schemas.usuario import (
    CambioCorreo,
    EnlaceRecuperacion,
    Mensaje,
    RecuperarContrasena,
    RestablecerConEnlace,
    Sesion,
    UsuarioRead,
)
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


@router.post("/cambiar-correo", response_model=UsuarioRead)
def cambiar_correo(
    datos: CambioCorreo,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
):
    """El propio correo, a donde llega el enlace para recuperar la contraseña (f032).

    Pide la contraseña: 400 si es incorrecta (cuenta para el bloqueo) · 429 bloqueado.
    """
    return crud_usuario.cambiar_correo(db, usuario, datos.contrasena, datos.correo)


# ---------------------------------------------------------------- recuperar la contraseña (f032)

MENSAJE_RECUPERAR = (
    "Si los datos corresponden a una cuenta activa con correo, te enviamos un enlace "
    "para restablecer la contraseña. Revisa tu bandeja de entrada y la de spam"
)


@router.post("/recuperar-contrasena", response_model=Mensaje, status_code=202)
def recuperar_contrasena(datos: RecuperarContrasena, tareas: BackgroundTasks, db: Session = Depends(get_db)):
    """Envía por correo un enlace para restablecer la contraseña.

    Con el nombre de usuario o con el correo. Responde siempre lo mismo, exista
    o no la cuenta: así nadie averigua qué usuarios o correos están registrados.
    El correo sale después de responder.
    """
    enlaces = crud_recuperacion.pedir(db, datos.usuario_o_correo)
    if enlaces:
        tareas.add_task(crud_recuperacion.enviar_enlaces, enlaces)
    return Mensaje(detail=MENSAJE_RECUPERAR)


@router.post("/restablecer-contrasena/validar", status_code=204)
def validar_enlace(datos: EnlaceRecuperacion, db: Session = Depends(get_db)):
    """204 si el enlace todavía sirve; 400 si no existe, ya se usó o venció.

    Para avisar antes de que la persona escriba la contraseña nueva. No dice de quién es.
    """
    crud_recuperacion.validar(db, datos.token)


@router.post("/restablecer-contrasena", status_code=204)
def restablecer_contrasena(datos: RestablecerConEnlace, db: Session = Depends(get_db)):
    """Contraseña nueva con el enlace del correo. Cierra todas las sesiones del usuario.

    400 si el enlace no sirve · 422 si la contraseña no cumple las reglas.
    """
    crud_recuperacion.restablecer(db, datos.token, datos.contrasena_nueva)

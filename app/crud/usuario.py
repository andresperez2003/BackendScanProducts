"""Usuarios de las empresas (f010): login, contraseña y lo que hace el administrador.

Reglas:
- El nombre de usuario es único en todo el sistema.
- Los usuarios no se borran: se desactivan, y eso cierra sus sesiones.
- Toda empresa conserva al menos un administrador activo.
- Un usuario de otra empresa responde 404, como el resto de los recursos.
"""

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.crud import intento_login as crud_intentos
from app.exceptions import (
    AdministradorSinCorreo,
    ContrasenaActualIncorrecta,
    CredencialesInvalidas,
    RestablecerPropiaContrasena,
    UltimoAdministrador,
    UsuarioDesactivado,
    UsuarioNoEncontrado,
    UsuarioYaExiste,
)
from app.models.empresa import Empresa
from app.models.usuario import Usuario
from app.schemas.empresa import CONTRASENA_MAX, USUARIO_MAX
from app.schemas.usuario import UsuarioCreate
from app.security import hashear_contrasena, verificar_contrasena


def nuevo(empresa: Empresa, nombre: str, usuario: str, contrasena: str, rol: str, correo: str | None = None) -> Usuario:
    """Arma un usuario sin guardarlo (el registro lo guarda junto con la empresa)."""
    return Usuario(
        empresa=empresa, nombre=nombre, usuario=usuario, correo=correo,
        contrasena=hashear_contrasena(contrasena), rol=rol,
    )


def obtener(db: Session, usuario_id: int) -> Usuario | None:
    return db.get(Usuario, usuario_id)


def obtener_por_usuario(db: Session, usuario: str) -> Usuario | None:
    return db.scalar(select(Usuario).where(Usuario.usuario == usuario))


def de_empresa(db: Session, empresa_id: int, usuario_id: int) -> Usuario:
    usuario = db.get(Usuario, usuario_id)
    if usuario is None or usuario.empresa_id != empresa_id:
        raise UsuarioNoEncontrado()
    return usuario


def listar(db: Session, empresa_id: int) -> list[Usuario]:
    return list(
        db.scalars(
            select(Usuario).where(Usuario.empresa_id == empresa_id).order_by(func.lower(Usuario.nombre), Usuario.id)
        )
    )


def crear(db: Session, empresa_id: int, datos: UsuarioCreate) -> Usuario:
    empresa = db.get(Empresa, empresa_id)
    usuario = nuevo(empresa, datos.nombre, datos.usuario, datos.contrasena, datos.rol, datos.correo)
    db.add(usuario)
    _guardar(db, datos.usuario)
    db.refresh(usuario)
    return usuario


# ---------------------------------------------------------------- sesión


def autenticar(db: Session, usuario: str, contrasena: str) -> Usuario:
    if len(usuario) > USUARIO_MAX or len(contrasena) > CONTRASENA_MAX:
        # Ningún usuario válido puede ser así de largo: se rechaza sin hashear
        # y sin registrar el intento (no entraría en la columna).
        raise CredencialesInvalidas()

    crud_intentos.verificar_no_bloqueado(db, usuario)
    encontrado = obtener_por_usuario(db, usuario)
    if not verificar_contrasena(contrasena, encontrado.contrasena if encontrado else None):
        crud_intentos.registrar_fallo(db, usuario)
        raise CredencialesInvalidas()
    crud_intentos.limpiar(db, usuario)
    if not encontrado.activo:
        raise UsuarioDesactivado()
    return encontrado


def cambiar_contrasena(db: Session, usuario: Usuario, contrasena_actual: str, contrasena_nueva: str) -> None:
    """Los fallos cuentan para el mismo bloqueo que el login: con un token
    robado no se puede adivinar la contraseña actual sin límite."""
    crud_intentos.verificar_no_bloqueado(db, usuario.usuario)
    if not verificar_contrasena(contrasena_actual, usuario.contrasena):
        crud_intentos.registrar_fallo(db, usuario.usuario)
        raise ContrasenaActualIncorrecta()
    crud_intentos.limpiar(db, usuario.usuario)
    usuario.contrasena = hashear_contrasena(contrasena_nueva)
    # Invalida todos los tokens anteriores, incluido uno que pudiera estar robado.
    usuario.version_token += 1
    db.commit()


def cambiar_correo(db: Session, usuario: Usuario, contrasena: str, correo: str) -> Usuario:
    """El propio correo (f032). Pide la contraseña, con el mismo bloqueo que el
    login: con un token robado no se puede poner otro correo y recuperar la cuenta."""
    crud_intentos.verificar_no_bloqueado(db, usuario.usuario)
    if not verificar_contrasena(contrasena, usuario.contrasena):
        crud_intentos.registrar_fallo(db, usuario.usuario)
        raise ContrasenaActualIncorrecta()
    crud_intentos.limpiar(db, usuario.usuario)
    usuario.correo = correo
    db.commit()
    db.refresh(usuario)
    return usuario


# ---------------------------------------------------------------- administrador de la empresa


def actualizar(db: Session, admin: Usuario, usuario_id: int, cambios: dict) -> Usuario:
    """Cambia nombre, usuario, rol o estado de un usuario de la empresa de `admin`."""
    # Bloquea la empresa: dos administradores que se bajan de rol a la vez no
    # pueden dejarla sin ninguno.
    db.get(Empresa, admin.empresa_id, with_for_update=True)
    usuario = de_empresa(db, admin.empresa_id, usuario_id)

    deja_de_ser_admin_activo = usuario.es_admin and usuario.activo and (
        cambios.get("rol", usuario.rol) != "admin" or not cambios.get("activo", usuario.activo)
    )
    if deja_de_ser_admin_activo and _otros_admins_activos(db, usuario) == 0:
        raise UltimoAdministrador()

    nuevo_usuario = cambios.get("usuario")
    if nuevo_usuario is not None and nuevo_usuario != usuario.usuario:
        # Cambiar de nombre no sirve para saltarse un bloqueo de login.
        crud_intentos.renombrar(db, usuario.usuario, nuevo_usuario)
    if usuario.activo and cambios.get("activo") is False:
        usuario.version_token += 1  # cierra sus sesiones abiertas
    for campo, valor in cambios.items():
        setattr(usuario, campo, valor)
    # f032: un administrador activo recupera su contraseña por correo. Los de
    # antes de f032 no lo tienen: al editarlos hay que ponérselo.
    if usuario.es_admin and usuario.activo and not usuario.correo:
        db.rollback()
        raise AdministradorSinCorreo()
    _guardar(db, usuario.usuario)
    db.refresh(usuario)
    return usuario


def restablecer_contrasena(db: Session, admin: Usuario, usuario_id: int, contrasena_nueva: str) -> None:
    """Contraseña nueva para un usuario que la olvidó; cierra sus sesiones."""
    usuario = de_empresa(db, admin.empresa_id, usuario_id)
    if usuario.id == admin.id:
        raise RestablecerPropiaContrasena()
    usuario.contrasena = hashear_contrasena(contrasena_nueva)
    usuario.version_token += 1
    # Si estaba bloqueado por intentos fallidos, ya puede entrar con la nueva.
    crud_intentos.limpiar(db, usuario.usuario)
    db.commit()


def _otros_admins_activos(db: Session, usuario: Usuario) -> int:
    return db.scalar(
        select(func.count()).where(
            Usuario.empresa_id == usuario.empresa_id,
            Usuario.rol == "admin",
            Usuario.activo.is_(True),
            Usuario.id != usuario.id,
        )
    )


def _guardar(db: Session, usuario: str) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise UsuarioYaExiste(usuario) from None

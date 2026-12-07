"""Recuperar la contraseña con un enlace enviado por correo (f032).

Reglas:
- Pedir el enlace responde siempre lo mismo: no revela qué usuarios o correos existen.
- El token solo viaja en el correo; en la base queda su SHA-256.
- Un enlace sirve una vez y por `minutos_enlace_recuperacion`; pedir otro
  hace vencer los anteriores de ese usuario.
- Máximo `max_recuperaciones_por_hora` enlaces por usuario: los demás pedidos
  se ignoran en silencio (la respuesta es la misma).
- Restablecer cierra todas las sesiones (version_token) y quita el bloqueo
  por intentos fallidos, como cuando el administrador la restablece (f010).
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from html import escape

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.crud import intento_login as crud_intentos
from app.exceptions import EnlaceRecuperacionInvalido
from app.models.recuperacion import RecuperacionContrasena
from app.models.usuario import Usuario
from app.schemas.cliente import normalizar_correo
from app.security import hashear_contrasena
from app.services import correo


@dataclass(frozen=True)
class EnlacePorEnviar:
    """Lo necesario para escribir el correo, ya sin la sesión de la base."""

    correo: str
    nombre: str
    usuario: str
    empresa: str
    enlace: str


def hash_de(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def pedir(db: Session, usuario_o_correo: str) -> list[EnlacePorEnviar]:
    """Crea un enlace para cada cuenta activa con correo que coincida.

    Con un nombre de usuario es una cuenta; con un correo, todas las que lo
    tienen (una persona puede llevar varias empresas). Devuelve los correos
    por enviar; la respuesta HTTP es la misma aunque la lista esté vacía.
    """
    settings = get_settings()
    if "@" in usuario_o_correo:
        try:
            correo = normalizar_correo(usuario_o_correo)
        except ValueError:
            return []
        filtro = Usuario.correo == correo
    else:
        filtro = Usuario.usuario == usuario_o_correo
    candidatos = db.scalars(
        select(Usuario).where(filtro, Usuario.activo.is_(True), Usuario.correo.is_not(None)).order_by(Usuario.id)
    ).all()

    ahora = datetime.now(UTC)
    enlaces = []
    for usuario in candidatos:
        if _pedidos_en_la_ultima_hora(db, usuario.id, ahora) >= settings.max_recuperaciones_por_hora:
            continue
        # Los enlaces anteriores sin usar vencen ya: solo sirve el último correo.
        db.execute(
            update(RecuperacionContrasena)
            .where(
                RecuperacionContrasena.usuario_id == usuario.id,
                RecuperacionContrasena.usado_en.is_(None),
                RecuperacionContrasena.expira_en > ahora,
            )
            .values(expira_en=ahora)
        )
        token = secrets.token_urlsafe(32)
        db.add(
            RecuperacionContrasena(
                usuario_id=usuario.id,
                token_hash=hash_de(token),
                expira_en=ahora + timedelta(minutes=settings.minutos_enlace_recuperacion),
            )
        )
        enlaces.append(
            EnlacePorEnviar(
                correo=usuario.correo,
                nombre=usuario.nombre,
                usuario=usuario.usuario,
                empresa=usuario.empresa.nombre,
                # En el fragmento (#), no en la consulta (?): el navegador no lo
                # manda a ningún servidor, así no queda en logs ni en el Referer.
                enlace=f"{settings.url_frontend}/restablecer-contrasena#token={token}",
            )
        )
    db.commit()
    return enlaces


def enviar_enlaces(enlaces: list[EnlacePorEnviar]) -> None:
    """Un correo por cuenta. Corre en segundo plano, después de responder."""
    minutos = get_settings().minutos_enlace_recuperacion
    for e in enlaces:
        texto = (
            f"Hola, {e.nombre}:\n\n"
            f"Pediste restablecer la contraseña del usuario \"{e.usuario}\" de {e.empresa} en ScanProducts.\n\n"
            f"Abre este enlace para elegir una nueva (sirve una sola vez y vence en {minutos} minutos):\n"
            f"{e.enlace}\n\n"
            "Si no fuiste tú, ignora este correo: tu contraseña sigue igual.\n"
        )
        html = (
            f"<p>Hola, {escape(e.nombre)}:</p>"
            f"<p>Pediste restablecer la contraseña del usuario <strong>{escape(e.usuario)}</strong> "
            f"de {escape(e.empresa)} en ScanProducts.</p>"
            f'<p><a href="{escape(e.enlace)}">Elegir una contraseña nueva</a></p>'
            f"<p>El enlace sirve una sola vez y vence en {minutos} minutos.</p>"
            "<p>Si no fuiste tú, ignora este correo: tu contraseña sigue igual.</p>"
        )
        correo.enviar(e.correo, "Restablece tu contraseña de ScanProducts", texto, html)


def validar(db: Session, token: str) -> RecuperacionContrasena:
    """El enlace si todavía sirve; si no, EnlaceRecuperacionInvalido."""
    return _vigente(db, token, bloquear=False)


def restablecer(db: Session, token: str, contrasena_nueva: str) -> None:
    # Bloquea la fila: el mismo enlace abierto dos veces a la vez se usa una sola.
    recuperacion = _vigente(db, token, bloquear=True)
    usuario = recuperacion.usuario
    ahora = datetime.now(UTC)
    recuperacion.usado_en = ahora
    usuario.contrasena = hashear_contrasena(contrasena_nueva)
    usuario.version_token += 1  # cierra todas sus sesiones
    crud_intentos.limpiar(db, usuario.usuario)  # hace el commit


def _vigente(db: Session, token: str, *, bloquear: bool) -> RecuperacionContrasena:
    consulta = select(RecuperacionContrasena).where(RecuperacionContrasena.token_hash == hash_de(token))
    if bloquear:
        consulta = consulta.with_for_update()
    recuperacion = db.scalar(consulta)
    if (
        recuperacion is None
        or recuperacion.usado_en is not None
        or recuperacion.expira_en <= datetime.now(UTC)
        or not recuperacion.usuario.activo
    ):
        raise EnlaceRecuperacionInvalido()
    return recuperacion


def _pedidos_en_la_ultima_hora(db: Session, usuario_id: int, ahora: datetime) -> int:
    return db.scalar(
        select(func.count()).where(
            RecuperacionContrasena.usuario_id == usuario_id,
            RecuperacionContrasena.created_at > ahora - timedelta(hours=1),
        )
    )

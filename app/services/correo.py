"""Envío de correos de la app por SMTP (f032). Hoy con Gmail.

Con Gmail hace falta una "contraseña de aplicación" (cuenta de Google →
Seguridad → Verificación en dos pasos → Contraseñas de aplicación); la
contraseña normal de la cuenta no sirve. Ver SMTP_* en config.py.

Se llama en segundo plano, después de responder: un fallo de Gmail no le
cambia la respuesta a quien pidió el enlace (que no debe saber si la cuenta
existe), solo queda en el log.
"""

import logging
import smtplib
from email.message import EmailMessage

from app.config import get_settings

log = logging.getLogger(__name__)


def enviar(destinatario: str, asunto: str, texto: str, html: str | None = None) -> None:
    """Envía un correo. Nunca lanza: los errores quedan en el log."""
    settings = get_settings()
    mensaje = EmailMessage()
    mensaje["Subject"] = asunto
    mensaje["To"] = destinatario
    mensaje["From"] = f"ScanProducts <{settings.smtp_remitente or settings.smtp_usuario or 'no-responder@localhost'}>"
    mensaje.set_content(texto)
    if html:
        mensaje.add_alternative(html, subtype="html")

    if not settings.smtp_configurado:
        if settings.correo_en_consola:
            # Solo en local: así se puede abrir el enlace sin configurar Gmail.
            log.warning("Correo (modo consola, no se envió) para %s: %s\n%s", destinatario, asunto, texto)
        else:
            log.error("No se envió un correo a %s: falta configurar SMTP_USUARIO y SMTP_CONTRASENA", destinatario)
        return

    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_puerto, timeout=settings.smtp_timeout_segundos) as smtp:
            smtp.starttls()
            smtp.login(settings.smtp_usuario, settings.smtp_contrasena)
            smtp.send_message(mensaje)
    except (smtplib.SMTPException, OSError):
        # Sin el contenido: lleva el enlace, que da acceso a la cuenta.
        log.exception("No se pudo enviar el correo '%s' a %s", asunto, destinatario)

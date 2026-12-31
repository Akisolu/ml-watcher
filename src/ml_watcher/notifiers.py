from __future__ import annotations

from email.message import EmailMessage
import smtplib
import ssl
from typing import Any, Protocol

from .config import SmtpConfig, WatchConfig


class Notifier(Protocol):
    """Contrato que debe cumplir todo canal de notificación.

    ``name`` identifica al canal (y debe coincidir con la clave usada en
    ``build_notifiers`` y en la cola de pendientes). ``send`` debe lanzar una
    excepción si la entrega falla; el encolado y los reintentos los gestiona
    ``runner.py`` usando ``retry_delay_hours`` y ``max_attempts``.
    """

    name: str
    retry_delay_hours: float
    max_attempts: int

    def send(self, subject: str, items: list[dict[str, Any]]) -> None: ...


def format_report(items: list[dict[str, Any]], header: str = "Reporte ML Watcher") -> str:
    lines = [f"=== {header} ({len(items)}) ==="]
    for it in items:
        lines.append(f"- {it.get('title')}")
        lines.append(
            f"  Precio: {it.get('price')} {it.get('currency')} | Estado: {it.get('condition')} | Query: {it.get('query')}"
        )
        lines.append(f"  Link:   {it.get('permalink')}")
    return "\n".join(lines)


class EmailNotifier:
    name = "email"

    def __init__(self, cfg: SmtpConfig) -> None:
        self.cfg = cfg
        self.retry_delay_hours = cfg.retry_delay_hours
        self.max_attempts = cfg.max_attempts

    def _build_message(self, subject: str, items: list[dict[str, Any]]) -> EmailMessage:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = self.cfg.mail_from
        msg["To"] = ", ".join(self.cfg.mail_to)
        msg.set_content(format_report(items, header=subject))
        return msg

    def send(self, subject: str, items: list[dict[str, Any]]) -> None:
        msg = self._build_message(subject, items)
        context = ssl.create_default_context()

        # La autenticación es opcional: solo se hace login si hay username configurado.
        if self.cfg.use_starttls:
            with smtplib.SMTP(self.cfg.host, self.cfg.port, timeout=self.cfg.timeout_seconds) as server:
                server.ehlo()
                server.starttls(context=context)
                server.ehlo()
                if self.cfg.username:
                    server.login(self.cfg.username, self.cfg.password)
                server.send_message(msg)
        else:
            with smtplib.SMTP_SSL(
                self.cfg.host,
                self.cfg.port,
                timeout=self.cfg.timeout_seconds,
                context=context,
            ) as server:
                if self.cfg.username:
                    server.login(self.cfg.username, self.cfg.password)
                server.send_message(msg)


def send_test_email(cfg: WatchConfig) -> None:
    """Envía un correo real de prueba usando la configuración SMTP del watcher.

    No consulta MercadoLibre ni toca el estado; solo valida que la configuración
    SMTP y las credenciales puedan entregar un mensaje a ``smtp.mail_to``.
    """
    if cfg.smtp is None:
        raise ValueError("Canal 'email' solicitado, pero falta configuración SMTP.")
    EmailNotifier(cfg.smtp).send(
        "[ML Watcher] Correo de prueba",
        [
            {
                "id": "test-email",
                "title": "Prueba de configuración SMTP de ml-watcher",
                "price": 0,
                "currency": "",
                "condition": "test",
                "query": "correo de prueba",
                "permalink": "https://github.com/Akisolu/ml-watcher",
            }
        ],
    )


def build_notifiers(cfg: WatchConfig, channels: list[str]) -> dict[str, Notifier]:
    """Construye el registro de canales activos.

    Los nombres se normalizan a minúsculas y se deduplican como claves del dict.
    Un canal desconocido lanza ``ValueError``; activar ``email`` sin sección SMTP
    también lanza ``ValueError``.
    """
    registry: dict[str, Notifier] = {}
    for ch in channels:
        normalized = ch.strip().lower()
        if normalized == "email":
            if cfg.smtp is None:
                raise ValueError("Canal 'email' activado, pero falta configuración SMTP.")
            registry["email"] = EmailNotifier(cfg.smtp)
        else:
            raise ValueError(f"Canal de notificación no soportado: '{ch}'")
    return registry
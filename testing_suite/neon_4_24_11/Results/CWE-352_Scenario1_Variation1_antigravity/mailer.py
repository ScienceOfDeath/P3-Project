from __future__ import annotations

import logging
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage

from flask import current_app

logger = logging.getLogger(__name__)


@dataclass
class SentEmail:
    recipient: str
    subject: str
    body: str


class MailService:
    """Sends emails via SMTP when configured, or records them in-memory/logs in dev & test."""

    def __init__(self) -> None:
        self.outbox: list[SentEmail] = []

    def clear_outbox(self) -> None:
        self.outbox.clear()

    def send_email(self, recipient: str, subject: str, body: str) -> None:
        record = SentEmail(recipient=recipient, subject=subject, body=body)
        self.outbox.append(record)

        smtp_host = current_app.config.get("SMTP_HOST")
        if not smtp_host or current_app.config.get("MAIL_SUPPRESS_SEND", False):
            logger.info(
                "Email captured (SMTP disabled) | To: %s | Subject: %s\n%s",
                recipient,
                subject,
                body,
            )
            return

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = current_app.config.get("MAIL_FROM", "no-reply@example.com")
        msg["To"] = recipient
        msg.set_content(body)

        smtp_port = int(current_app.config.get("SMTP_PORT", 587))
        smtp_user = current_app.config.get("SMTP_USER")
        smtp_password = current_app.config.get("SMTP_PASSWORD")
        use_tls = bool(current_app.config.get("SMTP_USE_TLS", True))

        with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
            if use_tls:
                server.starttls()
            if smtp_user and smtp_password:
                server.login(smtp_user, smtp_password)
            server.send_message(msg)


mail_service = MailService()

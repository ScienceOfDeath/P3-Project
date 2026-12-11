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


class Mailer:
    """Sends transactional emails via SMTP or logs them in development/testing."""

    def __init__(self) -> None:
        self.outbox: list[SentEmail] = []

    def send(self, recipient: str, subject: str, body: str) -> None:
        cfg = current_app.config
        record = SentEmail(recipient=recipient, subject=subject, body=body)

        if cfg.get("TESTING") or not cfg.get("MAIL_SERVER"):
            self.outbox.append(record)
            logger.info(
                "\n--- [DEV MAILER] ---\nTo: %s\nSubject: %s\n\n%s\n--------------------",
                recipient,
                subject,
                body,
            )
            return

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = cfg["MAIL_DEFAULT_SENDER"]
        msg["To"] = recipient
        msg.set_content(body)

        with smtplib.SMTP(cfg["MAIL_SERVER"], cfg["MAIL_PORT"], timeout=10) as server:
            if cfg.get("MAIL_USE_TLS", True):
                server.starttls()
            if cfg.get("MAIL_USERNAME"):
                server.login(cfg["MAIL_USERNAME"], cfg["MAIL_PASSWORD"])
            server.send_message(msg)

    def clear_outbox(self) -> None:
        self.outbox.clear()


mailer = Mailer()

from email.message import EmailMessage
import smtplib
from typing import Any

from flask import current_app


def send_email(recipient: str, subject: str, body: str) -> None:
    """Send an email via SMTP if configured, otherwise log and record to MAIL_OUTBOX."""
    sender = current_app.config.get("MAIL_FROM", "noreply@example.com")
    smtp_host = current_app.config.get("SMTP_HOST")

    outbox: list[dict[str, Any]] | None = current_app.config.get("MAIL_OUTBOX")
    if isinstance(outbox, list):
        outbox.append(
            {
                "from": sender,
                "to": recipient,
                "subject": subject,
                "body": body,
            }
        )

    if not smtp_host:
        current_app.logger.info(
            "Email (dev/console backend) To=%s | Subject=%s\n%s",
            recipient,
            subject,
            body,
        )
        return

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = subject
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

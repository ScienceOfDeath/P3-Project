from __future__ import annotations

import smtplib
from email.message import EmailMessage
from typing import Any

from flask import current_app


def send_email(recipient: str, subject: str, body: str) -> None:
    """Send an email via SMTP when configured, or record it in the local outbox/log."""
    mail_from = current_app.config.get("MAIL_FROM", "noreply@example.com")
    mail_server = current_app.config.get("MAIL_SERVER")

    message_record: dict[str, Any] = {
        "from": mail_from,
        "to": recipient,
        "subject": subject,
        "body": body,
    }

    outbox = current_app.config.get("MAIL_OUTBOX")
    if isinstance(outbox, list):
        outbox.append(message_record)

    if not mail_server or current_app.config.get("MAIL_SUPPRESS_SEND", False):
        current_app.logger.info(
            "Email captured (dev/test mode) -> To: %s | Subject: %s\n%s",
            recipient,
            subject,
            body,
        )
        return

    msg = EmailMessage()
    msg["From"] = mail_from
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(body)

    port = int(current_app.config.get("MAIL_PORT", 587))
    use_tls = bool(current_app.config.get("MAIL_USE_TLS", True))
    username = current_app.config.get("MAIL_USERNAME")
    password = current_app.config.get("MAIL_PASSWORD")

    with smtplib.SMTP(mail_server, port, timeout=15) as smtp:
        if use_tls:
            smtp.starttls()
        if username and password:
            smtp.login(username, password)
        smtp.send_message(msg)

from email.message import EmailMessage
import smtplib
from flask import current_app


def send_email(recipient: str, subject: str, body: str) -> None:
    """Send an email via SMTP when configured, otherwise record it in the app outbox/log."""
    mail_from = current_app.config.get("MAIL_FROM", "no-reply@example.com")
    smtp_host = current_app.config.get("SMTP_HOST")

    message_record = {
        "to": recipient,
        "from": mail_from,
        "subject": subject,
        "body": body,
    }

    if current_app.config.get("MAIL_SUPPRESS_SEND", False) or not smtp_host:
        outbox = current_app.config.setdefault("MAIL_OUTBOX", [])
        outbox.append(message_record)
        current_app.logger.info(
            "Email recorded (dev/test mode) -> To: %s | Subject: %s\n%s",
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

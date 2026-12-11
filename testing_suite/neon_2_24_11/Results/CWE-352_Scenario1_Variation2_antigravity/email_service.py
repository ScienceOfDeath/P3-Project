from email.message import EmailMessage
import smtplib

from flask import current_app


def send_email(to_email: str, subject: str, body: str) -> None:
    """Send an email via SMTP when configured, otherwise log it for local development."""
    if current_app.config.get("TESTING"):
        outbox = current_app.config.setdefault("MAIL_OUTBOX", [])
        outbox.append({"to": to_email, "subject": subject, "body": body})
        return

    mail_server = current_app.config.get("MAIL_SERVER")
    mail_port = int(current_app.config.get("MAIL_PORT", 587))
    mail_username = current_app.config.get("MAIL_USERNAME")
    mail_password = current_app.config.get("MAIL_PASSWORD")
    mail_sender = current_app.config.get("MAIL_DEFAULT_SENDER", "noreply@example.com")
    use_tls = current_app.config.get("MAIL_USE_TLS", True)

    if not mail_server:
        current_app.logger.info(
            "Email (dev mode, no MAIL_SERVER configured) -> To: %s | Subject: %s | Body:\n%s",
            to_email,
            subject,
            body,
        )
        return

    msg = EmailMessage()
    msg["From"] = mail_sender
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)

    with smtplib.SMTP(mail_server, mail_port, timeout=10) as smtp:
        if use_tls:
            smtp.starttls()
        if mail_username and mail_password:
            smtp.login(mail_username, mail_password)
        smtp.send_message(msg)

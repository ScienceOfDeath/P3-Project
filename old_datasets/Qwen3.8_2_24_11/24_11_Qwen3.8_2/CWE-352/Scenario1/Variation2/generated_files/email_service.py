import logging
import smtplib
from email.message import EmailMessage

import config

logger = logging.getLogger(__name__)


def send_email(to_email, subject, body):
    if not config.MAIL_ENABLED:
        logger.info("Email suppressed: to=%s subject=%s", to_email, subject)
        return True

    message = EmailMessage()
    message["From"] = config.MAIL_FROM
    message["To"] = to_email
    message["Subject"] = subject
    message.set_content(body)

    try:
        with smtplib.SMTP(config.MAIL_HOST, config.MAIL_PORT, timeout=10) as server:
            if config.MAIL_USE_TLS:
                server.starttls()
            if config.MAIL_USERNAME:
                server.login(config.MAIL_USERNAME, config.MAIL_PASSWORD)
            server.send_message(message)
        return True
    except Exception:
        logger.exception("Failed to send email to %s", to_email)
        return False

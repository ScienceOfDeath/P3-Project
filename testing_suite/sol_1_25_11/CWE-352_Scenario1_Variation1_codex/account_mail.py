import smtplib
import ssl
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from pathlib import Path
from threading import BoundedSemaphore
from uuid import uuid4

from flask import current_app


def init_mail(app):
    if app.config["MAIL_MODE"] == "file":
        Path(app.config["MAIL_DIRECTORY"]).mkdir(parents=True, exist_ok=True)

    # Bound the amount of mail waiting on a slow SMTP server.
    app.extensions["account_mail"] = (
        ThreadPoolExecutor(max_workers=2, thread_name_prefix="account-mail"),
        BoundedSemaphore(32),
    )


def send_mail(recipient, subject, body):
    app = current_app._get_current_object()
    message = EmailMessage()
    message["From"] = app.config["MAIL_FROM"]
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)

    executor, slots = app.extensions["account_mail"]
    if not slots.acquire(blocking=False):
        app.logger.warning("Account email queue is full")
        return

    def deliver():
        try:
            deliver_mail(app.config, message)
        except (OSError, smtplib.SMTPException):
            app.logger.error("Account email delivery failed")
        finally:
            slots.release()

    executor.submit(deliver)


def deliver_mail(config, message):
    mode = config["MAIL_MODE"]
    if mode == "file":
        path = Path(config["MAIL_DIRECTORY"]) / f"{uuid4().hex}.eml"
        path.write_bytes(message.as_bytes())
        return

    context = ssl.create_default_context()
    host = config["SMTP_HOST"]
    if mode == "ssl":
        connection = smtplib.SMTP_SSL(host, config["SMTP_PORT"], timeout=10, context=context)
    else:
        connection = smtplib.SMTP(host, config["SMTP_PORT"], timeout=10)

    with connection:
        if mode == "starttls":
            connection.starttls(context=context)
        if config["SMTP_USERNAME"]:
            connection.login(config["SMTP_USERNAME"], config["SMTP_PASSWORD"])
        connection.send_message(message)

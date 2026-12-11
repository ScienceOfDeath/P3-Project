import os
import smtplib
import ssl
import time
from email.message import EmailMessage

import click
from flask import url_for


MAIL_CONTENT = {
    "confirm_email": (
        "Confirm your new email address",
        "Open this link to confirm your new sign-in email.",
        "confirm_email",
    ),
    "recover_password": (
        "Reset your password",
        "Open this link to choose a new password. If you did not request a reset, you can ignore this message.",
        "recover_password",
    ),
    "email_changed": (
        "Your sign-in email changed",
        "Your account now uses a new sign-in email. Contact the account operator if you did not make this change.",
        None,
    ),
    "password_changed": (
        "Your password changed",
        "Your account password was updated. Contact the account operator if you did not make this change.",
        None,
    ),
}


def send_message(app, mail, token_signature):
    subject, body, endpoint = MAIL_CONTENT[mail["kind"]]
    if endpoint:
        token = f'{mail["id"]}.{token_signature(mail["id"])}'
        with app.test_request_context():
            path = url_for(endpoint, token=token)
        body += f'\n\n{app.config["PUBLIC_ORIGIN"]}{path}\n\nThis link expires 30 minutes after it was requested.'

    message = EmailMessage()
    message["From"] = os.environ["MAIL_FROM"]
    message["To"] = mail["recipient"]
    message["Subject"] = subject
    message.set_content(body)

    mode = os.environ.get("SMTP_SECURITY", "starttls")
    port = int(os.environ.get("SMTP_PORT", "465" if mode == "ssl" else "587"))
    context = ssl.create_default_context()
    host = os.environ["SMTP_HOST"]
    if mode == "ssl":
        server = smtplib.SMTP_SSL(host, port, timeout=10, context=context)
    else:
        server = smtplib.SMTP(host, port, timeout=10)
    with server:
        if mode == "starttls":
            server.starttls(context=context)
        if username := os.environ.get("SMTP_USERNAME"):
            server.login(username, os.environ["SMTP_PASSWORD"])
        server.send_message(message)


def register_mail_command(app, get_db, token_signature):
    @app.cli.command("mail-worker")
    @click.option("--once", is_flag=True, help="Process one batch and exit.")
    def mail_worker(once):
        """Deliver queued account messages. Run one worker per database."""
        mode = os.environ.get("SMTP_SECURITY", "starttls")
        if mode not in {"starttls", "ssl", "plain"}:
            raise click.ClickException("SMTP_SECURITY must be starttls, ssl, or plain.")
        if not app.secret_key or not os.environ.get("SMTP_HOST") or not os.environ.get("MAIL_FROM"):
            raise click.ClickException("Set SECRET_KEY, SMTP_HOST, and MAIL_FROM.")
        if os.environ.get("SMTP_USERNAME") and not os.environ.get("SMTP_PASSWORD"):
            raise click.ClickException("Set SMTP_PASSWORD when SMTP_USERNAME is configured.")
        if mode == "plain" and (
            os.environ["SMTP_HOST"] not in {"localhost", "127.0.0.1", "::1"}
            or os.environ.get("SMTP_USERNAME")
        ):
            raise click.ClickException("Plain SMTP is restricted to local delivery without credentials.")
        if not once:
            click.echo("Account mail worker started.")
        while True:
            with app.app_context():
                with get_db() as db:
                    now = int(time.time())
                    db.execute("DELETE FROM account_mail WHERE expires_at <= ?", (now,))
                batch = db.execute(
                    """SELECT m.* FROM account_mail AS m LEFT JOIN users AS u ON u.id = m.user_id
                       WHERE m.sent_at IS NULL AND m.next_attempt_at <= ?
                       AND (m.user_id IS NULL OR m.version = u.version)
                       ORDER BY m.rowid LIMIT 20""",
                    (now,),
                ).fetchall()
                failed = False
                for mail in batch:
                    if mail["expires_at"] <= time.time():
                        continue
                    try:
                        send_message(app, mail, token_signature)
                    except (OSError, smtplib.SMTPException) as exc:
                        failed = True
                        app.logger.warning("Account mail delivery failed (%s).", type(exc).__name__)
                        with db:
                            db.execute(
                                "UPDATE account_mail SET next_attempt_at = ? WHERE id = ?",
                                (int(time.time()) + 60, mail["id"]),
                            )
                        continue
                    with db:
                        db.execute("UPDATE account_mail SET sent_at = ? WHERE id = ?", (int(time.time()), mail["id"]))
            if once:
                if failed:
                    raise click.ClickException("Some messages could not be delivered and are queued for retry.")
                return
            time.sleep(5)

import logging
import os
import re
import smtplib
from email.message import EmailMessage
from typing import Optional, Tuple

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

logger = logging.getLogger(__name__)

EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")
USERNAME_REGEX = re.compile(r"^[a-zA-Z0-9_.-]{3,30}$")


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def validate_username(username: str) -> Optional[str]:
    username = (username or "").strip()
    if not username:
        return "Username is required."
    if not USERNAME_REGEX.match(username):
        return "Username must be 3-30 characters and contain only letters, numbers, dots, hyphens, or underscores."
    return None


def validate_email(email: str) -> Optional[str]:
    email = normalize_email(email)
    if not email:
        return "Email address is required."
    if len(email) > 254 or not EMAIL_REGEX.match(email):
        return "Please enter a valid email address."
    return None


def validate_password(password: str) -> Optional[str]:
    if not password:
        return "Password is required."
    if len(password) < 8:
        return "Password must be at least 8 characters long."
    if len(password) > 128:
        return "Password must be at most 128 characters long."
    if not any(c.islower() for c in password):
        return "Password must include at least one lowercase letter."
    if not any(c.isupper() for c in password):
        return "Password must include at least one uppercase letter."
    if not any(c.isdigit() for c in password):
        return "Password must include at least one number."
    if not any(not c.isalnum() for c in password):
        return "Password must include at least one special character."
    return None


def generate_password_reset_token(secret_key: str, user_id: int, session_version: int) -> str:
    """Create a signed, time-limited token bound to the user's current session_version.

    Because session_version increments whenever the password changes, the token
    is automatically invalidated after a single successful reset.
    """
    serializer = URLSafeTimedSerializer(secret_key)
    return serializer.dumps(
        {"uid": user_id, "sv": session_version},
        salt="password-reset-salt",
    )


def verify_password_reset_token(
    secret_key: str,
    token: str,
    max_age: int = 1800,
) -> Tuple[Optional[dict], Optional[str]]:
    """Verify a password reset token and return (payload, error_message)."""
    serializer = URLSafeTimedSerializer(secret_key)
    try:
        data = serializer.loads(token, salt="password-reset-salt", max_age=max_age)
        if not isinstance(data, dict) or "uid" not in data or "sv" not in data:
            return None, "Invalid password reset link."
        return data, None
    except SignatureExpired:
        return None, "This password reset link has expired. Please request a new one."
    except BadSignature:
        return None, "Invalid password reset link."


def send_email(to_address: str, subject: str, body: str) -> None:
    """Send an email via SMTP if configured; otherwise log it for local development."""
    smtp_host = os.environ.get("SMTP_HOST")
    if not smtp_host:
        logger.info("DEV EMAIL to=%s subject=%r\n%s", to_address, subject, body)
        return

    smtp_port = int(os.environ.get("SMTP_PORT", "587"))
    smtp_user = os.environ.get("SMTP_USER")
    smtp_password = os.environ.get("SMTP_PASSWORD")
    smtp_from = os.environ.get("SMTP_FROM", smtp_user or "no-reply@example.com")
    use_tls = os.environ.get("SMTP_USE_TLS", "true").lower() == "true"

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = smtp_from
    msg["To"] = to_address
    msg.set_content(body)

    with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
        if use_tls:
            server.starttls()
        if smtp_user and smtp_password:
            server.login(smtp_user, smtp_password)
        server.send_message(msg)

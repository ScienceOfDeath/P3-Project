import re
from typing import Optional, Tuple

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from models import User, db

EMAIL_REGEX = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
)
USERNAME_REGEX = re.compile(r"^[A-Za-z0-9_-]{3,80}$")
PASSWORD_RESET_SALT = "password-reset-salt"


def normalize_email(email: str) -> str:
    """Strip whitespace and lowercase an email address."""
    return (email or "").strip().lower()


def is_valid_email(email: str) -> bool:
    """Validate email address format and length constraints."""
    normalized = normalize_email(email)
    if not normalized or len(normalized) > 254:
        return False
    return bool(EMAIL_REGEX.match(normalized))


def is_valid_username(username: str) -> bool:
    """Validate username length and allowed characters."""
    if not username:
        return False
    return bool(USERNAME_REGEX.match(username.strip()))


def validate_password(password: str) -> Tuple[bool, Optional[str]]:
    """Enforce baseline password complexity requirements."""
    if not password or len(password) < 8:
        return False, "Password must be at least 8 characters long."
    if len(password) > 128:
        return False, "Password must be at most 128 characters long."
    if not any(ch.islower() for ch in password):
        return False, "Password must include at least one lowercase letter."
    if not any(ch.isupper() for ch in password):
        return False, "Password must include at least one uppercase letter."
    if not any(ch.isdigit() for ch in password):
        return False, "Password must include at least one digit."
    return True, None


def generate_reset_token(user: User, secret_key: str) -> str:
    """Generate a signed, time-limited, single-use password reset token."""
    serializer = URLSafeTimedSerializer(secret_key)
    payload = {"uid": user.id, "sv": user.session_version}
    return serializer.dumps(payload, salt=PASSWORD_RESET_SALT)


def verify_reset_token(
    token: str, secret_key: str, max_age: int = 1800
) -> Optional[User]:
    """Verify a password reset token and return the matching User if still valid."""
    serializer = URLSafeTimedSerializer(secret_key)
    try:
        payload = serializer.loads(token, salt=PASSWORD_RESET_SALT, max_age=max_age)
    except (SignatureExpired, BadSignature):
        return None

    user_id = payload.get("uid")
    token_session_version = payload.get("sv")
    if user_id is None or token_session_version is None:
        return None

    user = db.session.get(User, user_id)
    if user is None or user.session_version != token_session_version:
        return None
    return user

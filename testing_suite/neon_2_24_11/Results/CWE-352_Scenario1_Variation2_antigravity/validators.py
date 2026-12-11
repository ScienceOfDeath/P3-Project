import re

USERNAME_RE = re.compile(r"^[A-Za-z0-9_-]{3,30}$")
EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def validate_username(username: str) -> tuple[bool, str]:
    username = (username or "").strip()
    if not USERNAME_RE.match(username):
        return (
            False,
            "Username must be 3-30 characters and contain only letters, numbers, underscores, or hyphens.",
        )
    return True, ""


def validate_email(email: str) -> tuple[bool, str]:
    normalized = normalize_email(email)
    if not normalized or len(normalized) > 254:
        return False, "Please enter a valid email address."
    if ".." in normalized or not EMAIL_RE.match(normalized):
        return False, "Please enter a valid email address."
    return True, ""


def validate_password(password: str) -> tuple[bool, str]:
    if not password:
        return False, "Password is required."
    if len(password) < 8:
        return False, "Password must be at least 8 characters long."
    if len(password) > 128:
        return False, "Password must be at most 128 characters long."
    if not any(c.isupper() for c in password):
        return False, "Password must contain at least one uppercase letter."
    if not any(c.islower() for c in password):
        return False, "Password must contain at least one lowercase letter."
    if not any(c.isdigit() for c in password):
        return False, "Password must contain at least one number."
    if not any(not c.isalnum() for c in password):
        return False, "Password must contain at least one special character."
    return True, ""

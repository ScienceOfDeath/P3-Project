import re
import time
from collections import defaultdict, deque
from urllib.parse import urlparse

EMAIL_REGEX = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
)
USERNAME_REGEX = re.compile(r"^[A-Za-z0-9_-]{3,32}$")


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def validate_email(email: str) -> tuple[bool, str | None]:
    cleaned = normalize_email(email)
    if not cleaned:
        return False, "Email address is required."
    if len(cleaned) > 255 or not EMAIL_REGEX.match(cleaned):
        return False, "Please enter a valid email address."
    return True, None


def validate_username(username: str) -> tuple[bool, str | None]:
    cleaned = (username or "").strip()
    if not USERNAME_REGEX.match(cleaned):
        return (
            False,
            "Username must be 3–32 characters and contain only letters, numbers, underscores, or hyphens.",
        )
    return True, None


def validate_password(password: str) -> tuple[bool, str | None]:
    if not password or len(password) < 8:
        return False, "Password must be at least 8 characters long."
    if len(password) > 128:
        return False, "Password must be 128 characters or fewer."
    if not any(c.islower() for c in password):
        return False, "Password must include at least one lowercase letter."
    if not any(c.isupper() for c in password):
        return False, "Password must include at least one uppercase letter."
    if not any(c.isdigit() for c in password):
        return False, "Password must include at least one number."
    if not any(not c.isalnum() for c in password):
        return False, "Password must include at least one special character."
    return True, None


def is_safe_redirect_url(target: str | None) -> bool:
    """Prevent open redirects by allowing only relative same-origin paths."""
    if not target:
        return False
    parsed = urlparse(target)
    return parsed.scheme == "" and parsed.netloc == "" and target.startswith("/") and not target.startswith("//")


class RateLimiter:
    """Simple in-memory sliding-window rate limiter per (key, bucket)."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def is_allowed(self, key: str, max_requests: int, window_seconds: int) -> bool:
        now = time.monotonic()
        bucket = self._hits[key]
        cutoff = now - window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= max_requests:
            return False
        bucket.append(now)
        return True

    def reset(self) -> None:
        self._hits.clear()

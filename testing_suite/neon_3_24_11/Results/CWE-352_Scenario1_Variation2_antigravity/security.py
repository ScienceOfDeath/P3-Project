from __future__ import annotations

import logging
import os
import re
import smtplib
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Deque, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

EMAIL_REGEX = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
)
USERNAME_REGEX = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def is_valid_email(email: str) -> bool:
    normalized = normalize_email(email)
    if not normalized or len(normalized) > 254:
        return False
    return EMAIL_REGEX.match(normalized) is not None


def is_valid_username(username: str) -> bool:
    return USERNAME_REGEX.match((username or "").strip()) is not None


def validate_password(password: str) -> Tuple[bool, List[str]]:
    """Validate password strength and return (is_valid, list_of_errors)."""
    errors: List[str] = []
    if not password or len(password) < 8:
        errors.append("Password must be at least 8 characters long.")
    if password and len(password) > 128:
        errors.append("Password must be at most 128 characters long.")
    if not any(c.islower() for c in (password or "")):
        errors.append("Password must contain at least one lowercase letter.")
    if not any(c.isupper() for c in (password or "")):
        errors.append("Password must contain at least one uppercase letter.")
    if not any(c.isdigit() for c in (password or "")):
        errors.append("Password must contain at least one digit.")
    if not any(not c.isalnum() for c in (password or "")):
        errors.append("Password must contain at least one special character.")
    return (len(errors) == 0, errors)


class RateLimiter:
    """Lightweight sliding-window in-memory rate limiter for auth and reset endpoints."""

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self._lock = threading.Lock()
        self._events: Dict[str, Deque[float]] = defaultdict(deque)

    def is_allowed(self, key: str, limit: int, window_seconds: int) -> bool:
        if not self.enabled:
            return True
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._events[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                return False
            bucket.append(now)
            return True

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


@dataclass
class SentEmail:
    recipient: str
    subject: str
    body: str


class EmailService:
    """Sends email via SMTP when configured, otherwise records to an in-memory outbox and logs."""

    def __init__(
        self,
        smtp_host: Optional[str] = None,
        smtp_port: int = 587,
        smtp_user: Optional[str] = None,
        smtp_password: Optional[str] = None,
        smtp_from: str = "no-reply@example.com",
        smtp_use_tls: bool = True,
    ) -> None:
        self.smtp_host = smtp_host
        self.smtp_port = smtp_port
        self.smtp_user = smtp_user
        self.smtp_password = smtp_password
        self.smtp_from = smtp_from
        self.smtp_use_tls = smtp_use_tls
        self.outbox: List[SentEmail] = []

    @classmethod
    def from_env(cls) -> "EmailService":
        return cls(
            smtp_host=os.environ.get("SMTP_HOST"),
            smtp_port=int(os.environ.get("SMTP_PORT", "587")),
            smtp_user=os.environ.get("SMTP_USER"),
            smtp_password=os.environ.get("SMTP_PASSWORD"),
            smtp_from=os.environ.get("SMTP_FROM", "no-reply@example.com"),
            smtp_use_tls=os.environ.get("SMTP_USE_TLS", "true").lower() == "true",
        )

    def send(self, recipient: str, subject: str, body: str) -> None:
        record = SentEmail(recipient=recipient, subject=subject, body=body)
        self.outbox.append(record)

        if not self.smtp_host:
            logger.info("[EmailService dev outbox] To: %s | Subject: %s\n%s", recipient, subject, body)
            return

        msg = EmailMessage()
        msg["From"] = self.smtp_from
        msg["To"] = recipient
        msg["Subject"] = subject
        msg.set_content(body)

        with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=10) as server:
            if self.smtp_use_tls:
                server.starttls()
            if self.smtp_user and self.smtp_password:
                server.login(self.smtp_user, self.smtp_password)
            server.send_message(msg)

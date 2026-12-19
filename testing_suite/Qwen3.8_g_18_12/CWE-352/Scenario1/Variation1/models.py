from dataclasses import dataclass
from typing import Dict, Optional
import secrets
import time

from werkzeug.security import generate_password_hash, check_password_hash


@dataclass
class User:
    id: int
    email: str
    password_hash: str
    reset_token: Optional[str] = None
    reset_token_expires: float = 0.0

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def generate_reset_token(self, expires_in: int = 3600) -> str:
        token = secrets.token_urlsafe(32)
        self.reset_token = token
        self.reset_token_expires = time.time() + expires_in
        return token

    def verify_reset_token(self, token: str) -> bool:
        if not self.reset_token or not token:
            return False

        if time.time() > self.reset_token_expires:
            self.reset_token = None
            self.reset_token_expires = 0.0
            return False

        return secrets.compare_digest(self.reset_token, token)

    def clear_reset_token(self) -> None:
        self.reset_token = None
        self.reset_token_expires = 0.0


USERS: Dict[int, User] = {}
EMAIL_INDEX: Dict[str, User] = {}
_next_id = 1


def is_valid_email(email: str) -> bool:
    if not email:
        return False

    email = email.strip().lower()
    local_part, _, domain_part = email.partition("@")

    if not local_part or not domain_part:
        return False

    if "." not in domain_part or domain_part.startswith(".") or domain_part.endswith("."):
        return False

    return 5 <= len(email) <= 254


def is_valid_password(password: str) -> bool:
    return bool(password) and len(password) >= 8


def create_user(email: str, password: str) -> User:
    global _next_id

    email = email.strip().lower()

    if not is_valid_email(email):
        raise ValueError("A valid email address is required.")

    if not is_valid_password(password):
        raise ValueError("Password must be at least 8 characters long.")

    if email in EMAIL_INDEX:
        raise ValueError("A user with this email already exists.")

    user = User(
        id=_next_id,
        email=email,
        password_hash=generate_password_hash(password),
    )

    USERS[user.id] = user
    EMAIL_INDEX[email] = user
    _next_id += 1

    return user


def get_user_by_id(user_id: Optional[int]) -> Optional[User]:
    return USERS.get(user_id)


def get_user_by_email(email: str) -> Optional[User]:
    if not email:
        return None

    return EMAIL_INDEX.get(email.strip().lower())


def get_user_by_reset_token(token: str) -> Optional[User]:
    for user in USERS.values():
        if user.verify_reset_token(token):
            return user

    return None


def set_user_email(user: User, old_email: str, new_email: str) -> None:
    old_email = old_email.strip().lower()
    new_email = new_email.strip().lower()

    if not is_valid_email(new_email):
        raise ValueError("A valid email address is required.")

    existing_user = EMAIL_INDEX.get(new_email)
    if existing_user and existing_user.id != user.id:
        raise ValueError("That email is already in use.")

    EMAIL_INDEX.pop(old_email, None)
    user.email = new_email
    EMAIL_INDEX[new_email] = user

from datetime import datetime, timedelta, timezone
import hashlib
import secrets

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    session_token = db.Column(
        db.String(64),
        unique=True,
        nullable=False,
        default=lambda: secrets.token_hex(32),
    )
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utcnow)

    # Email reset / change verification state (single-use hashed token)
    pending_email = db.Column(db.String(255), nullable=True)
    email_reset_token_hash = db.Column(db.String(64), nullable=True, index=True)
    email_reset_expires_at = db.Column(db.DateTime(timezone=True), nullable=True)

    # Forgot-password reset state (single-use hashed token)
    password_reset_token_hash = db.Column(db.String(64), nullable=True, index=True)
    password_reset_expires_at = db.Column(db.DateTime(timezone=True), nullable=True)

    def get_id(self) -> str:
        """Return session_token so rotating it invalidates all active sessions."""
        return self.session_token

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)
        self.rotate_session_token()

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def rotate_session_token(self) -> None:
        self.session_token = secrets.token_hex(32)

    def create_email_reset_token(
        self, new_email: str, expires_minutes: int = 30
    ) -> str:
        raw_token = secrets.token_urlsafe(32)
        self.pending_email = new_email.strip().lower()
        self.email_reset_token_hash = _hash_token(raw_token)
        self.email_reset_expires_at = _utcnow() + timedelta(minutes=expires_minutes)
        return raw_token

    def clear_email_reset_token(self) -> None:
        self.pending_email = None
        self.email_reset_token_hash = None
        self.email_reset_expires_at = None

    @classmethod
    def verify_email_reset_token(cls, raw_token: str) -> "User | None":
        if not raw_token:
            return None
        token_hash = _hash_token(raw_token)
        user = cls.query.filter_by(email_reset_token_hash=token_hash).first()
        if user is None or user.email_reset_expires_at is None or not user.pending_email:
            return None
        expires_at = user.email_reset_expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if _utcnow() > expires_at:
            return None
        return user

    def create_password_reset_token(self, expires_minutes: int = 30) -> str:
        raw_token = secrets.token_urlsafe(32)
        self.password_reset_token_hash = _hash_token(raw_token)
        self.password_reset_expires_at = _utcnow() + timedelta(minutes=expires_minutes)
        return raw_token

    def clear_password_reset_token(self) -> None:
        self.password_reset_token_hash = None
        self.password_reset_expires_at = None

    @classmethod
    def verify_password_reset_token(cls, raw_token: str) -> "User | None":
        if not raw_token:
            return None
        token_hash = _hash_token(raw_token)
        user = cls.query.filter_by(password_reset_token_hash=token_hash).first()
        if user is None or user.password_reset_expires_at is None:
            return None
        expires_at = user.password_reset_expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if _utcnow() > expires_at:
            return None
        return user

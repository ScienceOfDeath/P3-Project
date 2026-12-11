import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()


def utcnow() -> datetime:
    """Return current naive UTC datetime for consistent SQLite/SQLAlchemy storage."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    pending_email = db.Column(db.String(255), nullable=True)
    password_hash = db.Column(db.String(255), nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    session_token = db.Column(
        db.String(64), nullable=False, default=lambda: secrets.token_hex(32)
    )
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(
        db.DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )

    tokens = db.relationship(
        "ActionToken", back_populates="user", cascade="all, delete-orphan"
    )

    def get_id(self) -> str:
        """Include session_token so rotating it invalidates all existing sessions."""
        return f"{self.id}:{self.session_token}"

    def set_password(self, raw_password: str) -> None:
        self.password_hash = generate_password_hash(raw_password)

    def verify_password(self, raw_password: str) -> bool:
        return check_password_hash(self.password_hash, raw_password)

    def rotate_session_token(self) -> None:
        self.session_token = secrets.token_hex(32)


class ActionToken(db.Model):
    """Single-use, expiring, SHA-256 hashed tokens for email and password resets."""

    __tablename__ = "action_tokens"

    PURPOSE_PASSWORD_RESET = "password_reset"
    PURPOSE_EMAIL_CHANGE = "email_change"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    purpose = db.Column(db.String(32), nullable=False, index=True)
    token_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    target_email = db.Column(db.String(255), nullable=True)
    expires_at = db.Column(db.DateTime, nullable=False)
    used_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User", back_populates="tokens")

    @staticmethod
    def hash_token(raw_token: str) -> str:
        return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    @classmethod
    def create_token(
        cls,
        user: User,
        purpose: str,
        ttl_seconds: int,
        target_email: str | None = None,
    ) -> str:
        """Invalidate any prior unused tokens for this user+purpose and issue a new raw token."""
        now = utcnow()
        (
            cls.query.filter_by(user_id=user.id, purpose=purpose, used_at=None)
            .update({"used_at": now})
        )

        raw_token = secrets.token_urlsafe(32)
        record = cls(
            user_id=user.id,
            purpose=purpose,
            token_hash=cls.hash_token(raw_token),
            target_email=target_email,
            expires_at=now + timedelta(seconds=ttl_seconds),
        )
        db.session.add(record)
        return raw_token

    @classmethod
    def get_valid(cls, raw_token: str, purpose: str) -> "ActionToken | None":
        """Look up a token by raw value and ensure it is unused and unexpired."""
        if not raw_token:
            return None
        record = cls.query.filter_by(
            token_hash=cls.hash_token(raw_token),
            purpose=purpose,
        ).first()
        if record is None or record.used_at is not None:
            return None
        if record.expires_at < utcnow():
            return None
        return record

    def mark_used(self) -> None:
        self.used_at = utcnow()

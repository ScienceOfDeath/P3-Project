from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()


def utcnow() -> datetime:
    """Return a timezone-naive UTC datetime for consistent SQLite comparisons."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def hash_token(raw_token: str) -> str:
    """Hash a raw verification token with SHA-256 before storing or looking up."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    pending_email = db.Column(db.String(255), nullable=True)
    password_hash = db.Column(db.String(255), nullable=False)
    session_version = db.Column(db.Integer, nullable=False, default=1)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    tokens = db.relationship(
        "VerificationToken",
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )

    def set_password(self, raw_password: str) -> None:
        self.password_hash = generate_password_hash(raw_password)
        self.updated_at = utcnow()

    def check_password(self, raw_password: str) -> bool:
        return check_password_hash(self.password_hash, raw_password)

    def invalidate_sessions(self) -> None:
        """Increment session_version to invalidate all existing sessions."""
        self.session_version = (self.session_version or 1) + 1
        self.updated_at = utcnow()


class VerificationToken(db.Model):
    __tablename__ = "verification_tokens"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    token_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    purpose = db.Column(db.String(32), nullable=False, index=True)  # "email_change" | "password_reset"
    payload = db.Column(db.String(255), nullable=True)  # e.g., pending new email
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    expires_at = db.Column(db.DateTime, nullable=False)
    used_at = db.Column(db.DateTime, nullable=True)

    user = db.relationship("User", back_populates="tokens")

    @property
    def is_expired(self) -> bool:
        return utcnow() >= self.expires_at

    @property
    def is_used(self) -> bool:
        return self.used_at is not None

    @property
    def is_valid(self) -> bool:
        return not self.is_used and not self.is_expired

    def consume(self) -> None:
        self.used_at = utcnow()

    @classmethod
    def invalidate_active(cls, user_id: int, purpose: str) -> None:
        """Mark any unused tokens for the same user and purpose as consumed."""
        now = utcnow()
        active_tokens = cls.query.filter_by(
            user_id=user_id,
            purpose=purpose,
            used_at=None,
        ).all()
        for token in active_tokens:
            token.used_at = now

    @classmethod
    def create(
        cls,
        user: User,
        purpose: str,
        expires_in_seconds: int = 1800,
        payload: Optional[str] = None,
    ) -> tuple["VerificationToken", str]:
        """Invalidate prior active tokens for this purpose and issue a new single-use token."""
        cls.invalidate_active(user.id, purpose)
        raw_token = secrets.token_urlsafe(32)
        record = cls(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            purpose=purpose,
            payload=payload,
            expires_at=utcnow() + timedelta(seconds=expires_in_seconds),
        )
        db.session.add(record)
        return record, raw_token

    @classmethod
    def lookup_valid(cls, raw_token: str, purpose: str) -> Optional["VerificationToken"]:
        if not raw_token:
            return None
        record = cls.query.filter_by(
            token_hash=hash_token(raw_token),
            purpose=purpose,
        ).first()
        if record is None or not record.is_valid:
            return None
        return record

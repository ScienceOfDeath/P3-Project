from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()


def utcnow() -> datetime:
    """Return a timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def hash_token(raw_token: str) -> str:
    """Return a SHA-256 hex digest of a raw token for safe database storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    pending_email = db.Column(db.String(255), nullable=True)
    password_hash = db.Column(db.String(255), nullable=False)
    token_version = db.Column(db.Integer, nullable=False, default=1)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    tokens = db.relationship(
        "VerificationToken",
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )

    def get_id(self) -> str:
        """Include token_version so password changes invalidate other sessions."""
        return f"{self.id}:{self.token_version}"

    def set_password(self, password: str, rotate_session: bool = True) -> None:
        self.password_hash = generate_password_hash(password)
        if rotate_session:
            self.token_version = (self.token_version or 1) + 1

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @staticmethod
    def normalize_email(email: str) -> str:
        return email.strip().lower()


class VerificationToken(db.Model):
    __tablename__ = "verification_tokens"

    PURPOSE_EMAIL_RESET = "email_reset"
    PURPOSE_PASSWORD_RESET = "password_reset"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    token_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    purpose = db.Column(db.String(32), nullable=False, index=True)
    new_email = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    used_at = db.Column(db.DateTime(timezone=True), nullable=True)

    user = db.relationship("User", back_populates="tokens")

    @property
    def is_expired(self) -> bool:
        expires = self.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        return utcnow() >= expires

    @property
    def is_valid(self) -> bool:
        return self.used_at is None and not self.is_expired

    def mark_used(self) -> None:
        self.used_at = utcnow()

    @classmethod
    def create_token(
        cls,
        user: User,
        purpose: str,
        expires_in_minutes: int = 30,
        new_email: str | None = None,
    ) -> tuple[VerificationToken, str]:
        """Invalidate prior unused tokens of the same purpose and create a new one."""
        now = utcnow()
        cls.query.filter_by(
            user_id=user.id,
            purpose=purpose,
            used_at=None,
        ).update({"used_at": now})

        raw_token = secrets.token_urlsafe(32)
        record = cls(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            purpose=purpose,
            new_email=new_email,
            created_at=now,
            expires_at=now + timedelta(minutes=expires_in_minutes),
        )
        db.session.add(record)
        return record, raw_token

    @classmethod
    def find_valid(cls, raw_token: str, purpose: str) -> VerificationToken | None:
        if not raw_token:
            return None
        record = cls.query.filter_by(
            token_hash=hash_token(raw_token),
            purpose=purpose,
        ).first()
        if record is None or not record.is_valid:
            return None
        return record

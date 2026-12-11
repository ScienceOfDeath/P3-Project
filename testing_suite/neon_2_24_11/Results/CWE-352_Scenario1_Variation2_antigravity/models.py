from datetime import datetime, timedelta, timezone
import hashlib
import secrets

from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()


def utcnow_naive() -> datetime:
    """Return current UTC time as a naive datetime for SQLite compatibility."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(30), unique=True, nullable=False, index=True)
    email = db.Column(db.String(254), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow_naive, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=utcnow_naive, onupdate=utcnow_naive, nullable=False
    )

    reset_tokens = db.relationship(
        "PasswordResetToken",
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def verify_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


class PasswordResetToken(db.Model):
    __tablename__ = "password_reset_tokens"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    expires_at = db.Column(db.DateTime, nullable=False)
    used = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow_naive, nullable=False)

    user = db.relationship("User", back_populates="reset_tokens")

    @staticmethod
    def hash_token(raw_token: str) -> str:
        return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    @classmethod
    def create_for_user(cls, user: User, ttl_minutes: int = 30) -> tuple["PasswordResetToken", str]:
        """Invalidate existing unused tokens for the user and issue a new single-use token."""
        cls.query.filter_by(user_id=user.id, used=False).update({"used": True})

        raw_token = secrets.token_urlsafe(32)
        token_record = cls(
            user_id=user.id,
            token_hash=cls.hash_token(raw_token),
            expires_at=utcnow_naive() + timedelta(minutes=ttl_minutes),
            used=False,
        )
        db.session.add(token_record)
        return token_record, raw_token

    @classmethod
    def verify_token(cls, raw_token: str) -> "PasswordResetToken | None":
        if not raw_token:
            return None
        token_hash = cls.hash_token(raw_token)
        record = cls.query.filter_by(token_hash=token_hash, used=False).first()
        if record is None:
            return None
        if record.expires_at < utcnow_naive():
            return None
        return record

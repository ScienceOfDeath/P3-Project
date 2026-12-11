from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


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
        index=True,
    )
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    tokens = db.relationship(
        "ActionToken",
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def rotate_session_token(self) -> None:
        """Rotate session token to invalidate all existing sessions for this user."""
        self.session_token = secrets.token_hex(32)

    def get_id(self) -> str:
        """Return session_token instead of primary key so sessions can be revoked."""
        return self.session_token


class ActionToken(db.Model):
    __tablename__ = "action_tokens"

    PURPOSE_EMAIL_RESET = "email_reset"
    PURPOSE_PASSWORD_RESET = "password_reset"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    token_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    purpose = db.Column(db.String(32), nullable=False, index=True)
    new_email = db.Column(db.String(255), nullable=True)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    used = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)

    user = db.relationship("User", back_populates="tokens")

    @staticmethod
    def hash_token(raw_token: str) -> str:
        return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    @classmethod
    def create_token(
        cls,
        user: User,
        purpose: str,
        expires_minutes: int = 30,
        new_email: str | None = None,
    ) -> tuple["ActionToken", str]:
        """Invalidate previous unused tokens of the same purpose and create a new one."""
        cls.query.filter_by(user_id=user.id, purpose=purpose, used=False).update(
            {"used": True}
        )

        raw_token = secrets.token_urlsafe(32)
        token_record = cls(
            user_id=user.id,
            token_hash=cls.hash_token(raw_token),
            purpose=purpose,
            new_email=new_email,
            expires_at=utc_now() + timedelta(minutes=expires_minutes),
            used=False,
        )
        db.session.add(token_record)
        return token_record, raw_token

    @classmethod
    def get_valid_token(cls, raw_token: str, purpose: str) -> "ActionToken | None":
        if not raw_token:
            return None
        token_hash = cls.hash_token(raw_token)
        record = cls.query.filter_by(
            token_hash=token_hash,
            purpose=purpose,
            used=False,
        ).first()
        if record is None:
            return None
        if ensure_utc(record.expires_at) <= utc_now():
            return None
        return record

    def consume(self) -> None:
        self.used = True

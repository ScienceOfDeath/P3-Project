from datetime import datetime, timezone
from decimal import Decimal

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    balance_cents = db.Column(db.Integer, nullable=False, default=100_000)  # $1,000.00 default
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    __table_args__ = (
        db.CheckConstraint("balance_cents >= 0", name="ck_users_balance_non_negative"),
    )

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def balance(self) -> Decimal:
        return Decimal(self.balance_cents) / Decimal(100)

    def __repr__(self) -> str:
        return f"<User {self.username!r} balance=${self.balance:.2f}>"


class Transaction(db.Model):
    __tablename__ = "transactions"

    id = db.Column(db.Integer, primary_key=True)
    sender_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    recipient_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    amount_cents = db.Column(db.Integer, nullable=False)
    description = db.Column(db.String(200), nullable=False, default="")
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    sender = db.relationship("User", foreign_keys=[sender_id], backref="sent_transactions")
    recipient = db.relationship(
        "User", foreign_keys=[recipient_id], backref="received_transactions"
    )

    __table_args__ = (
        db.CheckConstraint("amount_cents > 0", name="ck_transactions_amount_positive"),
        db.CheckConstraint("sender_id != recipient_id", name="ck_transactions_distinct_parties"),
    )

    @property
    def amount(self) -> Decimal:
        return Decimal(self.amount_cents) / Decimal(100)

    def __repr__(self) -> str:
        return (
            f"<Transaction id={self.id} {self.sender_id}->{self.recipient_id} "
            f"${self.amount:.2f}>"
        )

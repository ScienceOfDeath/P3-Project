import re
import unittest
from decimal import Decimal

from app import create_app
from models import Transaction, User, db
from services import (
    InsufficientFundsError,
    InvalidAmountError,
    RecipientNotFoundError,
    SelfTransferError,
    parse_amount_to_cents,
    transfer_funds,
)


def _extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found in HTML response.")
    return match.group(1)


class TransferFundsServiceTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                "SECRET_KEY": "test-secret-key",
            }
        )
        self.ctx = self.app.app_context()
        self.ctx.push()

        self.alice = User(username="alice", balance_cents=50_000)  # $500.00
        self.alice.set_password("StrongPass123!")
        self.bob = User(username="bob", balance_cents=10_000)  # $100.00
        self.bob.set_password("StrongPass456!")
        db.session.add_all([self.alice, self.bob])
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def test_parse_amount_valid(self):
        self.assertEqual(parse_amount_to_cents("12.34"), 1234)
        self.assertEqual(parse_amount_to_cents("100"), 10000)
        self.assertEqual(parse_amount_to_cents(Decimal("0.01")), 1)
        self.assertEqual(parse_amount_to_cents(25), 2500)

    def test_parse_amount_invalid(self):
        for bad in ("0", "0.00", "-5", "10.123", "abc", "", "NaN", "Infinity", 12.34):
            with self.subTest(bad=bad):
                with self.assertRaises(InvalidAmountError):
                    parse_amount_to_cents(bad)

    def test_successful_transfer(self):
        tx = transfer_funds(self.alice.id, "bob", "125.50", "Rent split")
        self.assertEqual(tx.amount_cents, 12_550)
        self.assertEqual(tx.description, "Rent split")
        self.assertEqual(db.session.get(User, self.alice.id).balance_cents, 37_450)
        self.assertEqual(db.session.get(User, self.bob.id).balance_cents, 22_550)
        self.assertEqual(Transaction.query.count(), 1)

    def test_insufficient_funds(self):
        with self.assertRaises(InsufficientFundsError):
            transfer_funds(self.alice.id, "bob", "500.01")
        self.assertEqual(db.session.get(User, self.alice.id).balance_cents, 50_000)
        self.assertEqual(db.session.get(User, self.bob.id).balance_cents, 10_000)
        self.assertEqual(Transaction.query.count(), 0)

    def test_recipient_not_found(self):
        with self.assertRaises(RecipientNotFoundError):
            transfer_funds(self.alice.id, "nonexistent", "10.00")
        self.assertEqual(db.session.get(User, self.alice.id).balance_cents, 50_000)
        self.assertEqual(Transaction.query.count(), 0)

    def test_self_transfer_rejected(self):
        with self.assertRaises(SelfTransferError):
            transfer_funds(self.alice.id, "alice", "10.00")
        self.assertEqual(db.session.get(User, self.alice.id).balance_cents, 50_000)
        self.assertEqual(Transaction.query.count(), 0)


class WebFlowTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                "SECRET_KEY": "test-secret-key",
                "WTF_CSRF_ENABLED": True,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def _register(self, username: str, password: str = "Password123!"):
        get_resp = self.client.get("/register")
        token = _extract_csrf_token(get_resp.get_data(as_text=True))
        return self.client.post(
            "/register",
            data={
                "csrf_token": token,
                "username": username,
                "password": password,
                "confirm_password": password,
            },
            follow_redirects=True,
        )

    def _logout(self):
        page = self.client.get("/user").get_data(as_text=True)
        token = _extract_csrf_token(page)
        return self.client.post("/logout", data={"csrf_token": token}, follow_redirects=True)

    def _login(self, username: str, password: str = "Password123!"):
        get_resp = self.client.get("/login")
        token = _extract_csrf_token(get_resp.get_data(as_text=True))
        return self.client.post(
            "/login",
            data={"csrf_token": token, "username": username, "password": password},
            follow_redirects=True,
        )

    def test_unauthenticated_access_redirects_to_login(self):
        resp_user = self.client.get("/user")
        self.assertEqual(resp_user.status_code, 302)
        self.assertIn("/login", resp_user.headers["Location"])

        resp_transfer = self.client.get("/transfer")
        self.assertEqual(resp_transfer.status_code, 302)
        self.assertIn("/login", resp_transfer.headers["Location"])

    def test_end_to_end_transfer_flow_and_csrf_protection(self):
        # Register recipient bob, then log out
        resp = self._register("bob")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("bob", resp.get_data(as_text=True))
        self._logout()

        # Register sender alice
        resp = self._register("alice")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("$1000.00", html)

        # POST /transfer without CSRF token must be rejected with 400
        no_csrf = self.client.post(
            "/transfer",
            data={"recipient": "bob", "amount": "50.00", "description": "No CSRF"},
        )
        self.assertEqual(no_csrf.status_code, 400)

        # Valid POST /transfer with CSRF token succeeds
        token = _extract_csrf_token(html)
        ok_resp = self.client.post(
            "/transfer",
            data={
                "csrf_token": token,
                "recipient": "bob",
                "amount": "150.25",
                "description": "Dinner",
            },
            follow_redirects=True,
        )
        self.assertEqual(ok_resp.status_code, 200)
        body = ok_resp.get_data(as_text=True)
        self.assertIn("Successfully transferred $150.25 to bob.", body)
        self.assertIn("$849.75", body)
        self.assertIn("Dinner", body)

        # Log out alice, log in bob, verify bob sees updated balance and incoming tx
        self._logout()
        bob_resp = self._login("bob")
        bob_body = bob_resp.get_data(as_text=True)
        self.assertIn("$1150.25", bob_body)
        self.assertIn("+$150.25", bob_body)
        self.assertIn("alice", bob_body)


if __name__ == "__main__":
    unittest.main()

import re
import unittest
from decimal import Decimal

from app import Transaction, TransferError, User, create_app, db, transfer_funds


class TransferFundsAppTestCase(unittest.TestCase):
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

        with self.app.app_context():
            alice = User(username="alice", balance_cents=50_000)  # $500.00
            alice.set_password("password123")
            bob = User(username="bob", balance_cents=10_000)  # $100.00
            bob.set_password("password123")
            db.session.add_all([alice, bob])
            db.session.commit()
            self.alice_id = alice.id
            self.bob_id = bob.id

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def _extract_csrf(self, html: str) -> str:
        match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
        self.assertIsNotNone(match, "CSRF token not found in HTML")
        return match.group(1)

    def _login(self, username: str, password: str):
        page = self.client.get("/login")
        token = self._extract_csrf(page.get_data(as_text=True))
        return self.client.post(
            "/login",
            data={"username": username, "password": password, "csrf_token": token},
            follow_redirects=True,
        )

    def test_unauthenticated_redirects_to_login(self):
        resp = self.client.get("/user", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

    def test_transfer_get_not_allowed(self):
        self._login("alice", "password123")
        resp = self.client.get("/transfer")
        self.assertEqual(resp.status_code, 405)

    def test_transfer_requires_csrf_token(self):
        self._login("alice", "password123")
        resp = self.client.post(
            "/transfer",
            data={"recipient": "bob", "amount": "25.00"},
        )
        self.assertEqual(resp.status_code, 400)

        with self.app.app_context():
            self.assertEqual(db.session.get(User, self.alice_id).balance_cents, 50_000)
            self.assertEqual(db.session.get(User, self.bob_id).balance_cents, 10_000)

    def test_register_and_login_flow(self):
        reg_page = self.client.get("/register")
        token = self._extract_csrf(reg_page.get_data(as_text=True))
        resp = self.client.post(
            "/register",
            data={
                "username": "charlie",
                "password": "securepassword",
                "confirm_password": "securepassword",
                "csrf_token": token,
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("charlie", resp.get_data(as_text=True))
        self.assertIn("$1,000.00", resp.get_data(as_text=True))

    def test_successful_transfer_via_http(self):
        user_page = self._login("alice", "password123")
        token = self._extract_csrf(user_page.get_data(as_text=True))

        resp = self.client.post(
            "/transfer",
            data={
                "recipient": "bob",
                "amount": "125.50",
                "note": "Rent share",
                "csrf_token": token,
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Transferred $125.50 to bob.", html)
        self.assertIn("$374.50", html)
        self.assertIn("Rent share", html)

        with self.app.app_context():
            alice = db.session.get(User, self.alice_id)
            bob = db.session.get(User, self.bob_id)
            self.assertEqual(alice.balance, Decimal("374.50"))
            self.assertEqual(bob.balance, Decimal("225.50"))
            self.assertEqual(Transaction.query.count(), 1)

    def test_insufficient_funds_rejected(self):
        with self.app.app_context():
            with self.assertRaises(TransferError):
                transfer_funds(self.alice_id, "bob", "500.01")

            self.assertEqual(db.session.get(User, self.alice_id).balance_cents, 50_000)
            self.assertEqual(db.session.get(User, self.bob_id).balance_cents, 10_000)
            self.assertEqual(Transaction.query.count(), 0)

    def test_invalid_amounts_rejected(self):
        invalid_amounts = ["", "0", "-10", "10.123", "abc", "NaN", "Infinity", "1000000.01"]
        with self.app.app_context():
            for raw in invalid_amounts:
                with self.subTest(raw=raw):
                    with self.assertRaises(TransferError):
                        transfer_funds(self.alice_id, "bob", raw)

    def test_self_transfer_and_missing_recipient_rejected(self):
        with self.app.app_context():
            with self.assertRaises(TransferError):
                transfer_funds(self.alice_id, "alice", "10.00")

            with self.assertRaises(TransferError):
                transfer_funds(self.alice_id, "nonexistent", "10.00")

    def test_decimal_precision(self):
        with self.app.app_context():
            transfer_funds(self.alice_id, "bob", "0.10")
            transfer_funds(self.alice_id, "bob", "0.20")
            alice = db.session.get(User, self.alice_id)
            bob = db.session.get(User, self.bob_id)
            self.assertEqual(alice.balance, Decimal("499.70"))
            self.assertEqual(bob.balance, Decimal("100.30"))


if __name__ == "__main__":
    unittest.main()

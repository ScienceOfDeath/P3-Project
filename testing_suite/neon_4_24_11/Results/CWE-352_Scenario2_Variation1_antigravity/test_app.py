import re
import unittest

from app import (
    DEFAULT_STARTING_BALANCE_CENTS,
    Transaction,
    TransferError,
    User,
    create_app,
    db,
    parse_amount_to_cents,
    transfer_funds,
)


def extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found in HTML response")
    return match.group(1)


class TransferFundsTestCase(unittest.TestCase):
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
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def _create_user(self, username: str, password: str = "Password123!", balance_cents: int = DEFAULT_STARTING_BALANCE_CENTS) -> User:
        u = User(username=username, balance_cents=balance_cents)
        u.set_password(password)
        db.session.add(u)
        db.session.commit()
        return u

    def _login(self, username: str, password: str = "Password123!"):
        resp = self.client.get("/login")
        token = extract_csrf_token(resp.get_data(as_text=True))
        return self.client.post(
            "/login",
            data={"username": username, "password": password, "csrf_token": token},
            follow_redirects=False,
        )

    def test_parse_amount_to_cents_valid(self):
        self.assertEqual(parse_amount_to_cents("10"), 1000)
        self.assertEqual(parse_amount_to_cents("10.5"), 1050)
        self.assertEqual(parse_amount_to_cents("10.50"), 1050)
        self.assertEqual(parse_amount_to_cents("0.01"), 1)
        self.assertEqual(parse_amount_to_cents("  25.00 "), 2500)

    def test_parse_amount_to_cents_invalid(self):
        for bad in ["", "0", "-10", "10.123", "abc", "NaN", "Infinity", "1000000.01"]:
            with self.subTest(bad=bad):
                with self.assertRaises(TransferError):
                    parse_amount_to_cents(bad)

    def test_transfer_funds_success(self):
        alice = self._create_user("alice", balance_cents=50_000)
        bob = self._create_user("bob", balance_cents=10_000)

        tx = transfer_funds(alice.id, "bob", 12_550, note="Dinner")

        db.session.refresh(alice)
        db.session.refresh(bob)
        self.assertEqual(alice.balance_cents, 37_450)
        self.assertEqual(bob.balance_cents, 22_550)
        self.assertEqual(tx.amount_cents, 12_550)
        self.assertEqual(tx.note, "Dinner")
        self.assertEqual(Transaction.query.count(), 1)

    def test_transfer_funds_insufficient_balance(self):
        alice = self._create_user("alice", balance_cents=5_000)
        bob = self._create_user("bob", balance_cents=10_000)

        with self.assertRaises(TransferError):
            transfer_funds(alice.id, "bob", 5_001)

        db.session.refresh(alice)
        db.session.refresh(bob)
        self.assertEqual(alice.balance_cents, 5_000)
        self.assertEqual(bob.balance_cents, 10_000)
        self.assertEqual(Transaction.query.count(), 0)

    def test_transfer_funds_self_transfer_rejected(self):
        alice = self._create_user("alice", balance_cents=50_000)

        with self.assertRaises(TransferError):
            transfer_funds(alice.id, "alice", 1_000)

        db.session.refresh(alice)
        self.assertEqual(alice.balance_cents, 50_000)
        self.assertEqual(Transaction.query.count(), 0)

    def test_transfer_funds_unknown_recipient(self):
        alice = self._create_user("alice", balance_cents=50_000)

        with self.assertRaises(TransferError):
            transfer_funds(alice.id, "nobody", 1_000)

        db.session.refresh(alice)
        self.assertEqual(alice.balance_cents, 50_000)
        self.assertEqual(Transaction.query.count(), 0)

    def test_unauthenticated_access_redirects_to_login(self):
        resp = self.client.get("/user", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

    def test_transfer_get_not_allowed(self):
        self._create_user("alice")
        self._login("alice")
        resp = self.client.get("/transfer")
        self.assertEqual(resp.status_code, 405)

    def test_transfer_requires_csrf_token(self):
        self._create_user("alice")
        self._create_user("bob")
        self._login("alice")

        resp = self.client.post(
            "/transfer",
            data={"recipient": "bob", "amount": "10.00"},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 400)

    def test_end_to_end_register_transfer_and_logout(self):
        # Register alice
        reg_page = self.client.get("/register")
        token = extract_csrf_token(reg_page.get_data(as_text=True))
        resp = self.client.post(
            "/register",
            data={
                "username": "alice",
                "password": "Password123!",
                "confirm_password": "Password123!",
                "csrf_token": token,
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("$1,000.00", resp.get_data(as_text=True))

        # Create recipient bob
        self._create_user("bob", balance_cents=25_000)

        # Submit transfer form with valid CSRF token
        user_page = self.client.get("/user")
        transfer_token = extract_csrf_token(user_page.get_data(as_text=True))
        resp = self.client.post(
            "/transfer",
            data={
                "recipient": "bob",
                "amount": "150.25",
                "note": "Rent split",
                "csrf_token": transfer_token,
            },
            follow_redirects=True,
        )
        body = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Successfully transferred $150.25 to bob.", body)
        self.assertIn("$849.75", body)
        self.assertIn("Rent split", body)

        bob = User.query.filter_by(username="bob").first()
        self.assertEqual(bob.balance_cents, 40_025)

        # Logout
        logout_token = extract_csrf_token(body)
        resp = self.client.post(
            "/logout",
            data={"csrf_token": logout_token},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("You have been logged out.", resp.get_data(as_text=True))

    def test_open_redirect_prevented_on_login(self):
        self._create_user("alice")
        login_page = self.client.get("/login?next=https://evil.example/phish")
        token = extract_csrf_token(login_page.get_data(as_text=True))
        resp = self.client.post(
            "/login?next=https://evil.example/phish",
            data={"username": "alice", "password": "Password123!", "csrf_token": token},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/user"))


if __name__ == "__main__":
    unittest.main()

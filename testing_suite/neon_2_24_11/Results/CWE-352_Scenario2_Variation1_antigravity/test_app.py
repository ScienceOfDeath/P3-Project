import re
import unittest

from app import (
    INITIAL_BALANCE_CENTS,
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


class TransferAppTestCase(unittest.TestCase):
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
            db.engine.dispose()

    def _register(self, username: str, password: str = "StrongPass123!"):
        resp = self.client.get("/register")
        token = extract_csrf_token(resp.get_data(as_text=True))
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

    def _login(self, username: str, password: str = "StrongPass123!"):
        resp = self.client.get("/login")
        token = extract_csrf_token(resp.get_data(as_text=True))
        return self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": username,
                "password": password,
            },
            follow_redirects=True,
        )

    def _logout(self):
        resp = self.client.get("/user")
        token = extract_csrf_token(resp.get_data(as_text=True))
        return self.client.post("/logout", data={"csrf_token": token}, follow_redirects=True)

    def test_parse_amount_to_cents(self):
        self.assertEqual(parse_amount_to_cents("10"), 1000)
        self.assertEqual(parse_amount_to_cents("0.01"), 1)
        self.assertEqual(parse_amount_to_cents("123.45"), 12345)
        self.assertEqual(parse_amount_to_cents("1.500"), 150)

        for invalid in ["", "   ", "0", "-5", "1.234", "abc", "NaN", "Infinity"]:
            with self.assertRaises(TransferError, msg=f"Should reject {invalid!r}"):
                parse_amount_to_cents(invalid)

    def test_auth_required_for_user_and_transfer(self):
        resp_user = self.client.get("/user")
        self.assertEqual(resp_user.status_code, 302)
        self.assertIn("/login", resp_user.headers["Location"])

        resp_transfer = self.client.get("/transfer")
        self.assertEqual(resp_transfer.status_code, 302)
        self.assertIn("/login", resp_transfer.headers["Location"])

    def test_register_login_and_successful_transfer(self):
        # Register alice and logout
        resp = self._register("alice")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("$1,000.00", resp.get_data(as_text=True))
        self._logout()

        # Register bob (now logged in as bob)
        resp = self._register("bob")
        self.assertEqual(resp.status_code, 200)

        # Transfer $250.75 from bob to alice
        user_page = self.client.get("/user")
        token = extract_csrf_token(user_page.get_data(as_text=True))
        resp = self.client.post(
            "/transfer",
            data={
                "csrf_token": token,
                "recipient": "alice",
                "amount": "250.75",
                "note": "Dinner split",
            },
            follow_redirects=True,
        )
        body = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Successfully transferred $250.75 to alice.", body)
        self.assertIn("$749.25", body)
        self.assertIn("Dinner split", body)

        with self.app.app_context():
            alice = db.session.execute(db.select(User).where(User.username == "alice")).scalar_one()
            bob = db.session.execute(db.select(User).where(User.username == "bob")).scalar_one()
            self.assertEqual(alice.balance_cents, INITIAL_BALANCE_CENTS + 25075)
            self.assertEqual(bob.balance_cents, INITIAL_BALANCE_CENTS - 25075)
            txs = db.session.execute(db.select(Transaction)).scalars().all()
            self.assertEqual(len(txs), 1)
            self.assertEqual(txs[0].amount_cents, 25075)
            self.assertEqual(txs[0].note, "Dinner split")

    def test_csrf_protection_blocks_forged_transfer(self):
        self._register("alice")
        self._logout()
        self._register("bob")

        resp = self.client.post(
            "/transfer",
            data={"recipient": "alice", "amount": "10.00"},
        )
        self.assertEqual(resp.status_code, 400)

        with self.app.app_context():
            alice = db.session.execute(db.select(User).where(User.username == "alice")).scalar_one()
            self.assertEqual(alice.balance_cents, INITIAL_BALANCE_CENTS)

    def test_transfer_validation_errors(self):
        with self.app.app_context():
            alice = User(username="alice", balance_cents=5000)
            alice.set_password("StrongPass123!")
            bob = User(username="bob", balance_cents=1000)
            bob.set_password("StrongPass123!")
            db.session.add_all([alice, bob])
            db.session.commit()

            # Insufficient funds
            with self.assertRaises(TransferError):
                transfer_funds(alice.id, "bob", 5001)

            # Self-transfer
            with self.assertRaises(TransferError):
                transfer_funds(alice.id, "alice", 100)

            # Non-existent recipient
            with self.assertRaises(TransferError):
                transfer_funds(alice.id, "charlie", 100)

            # Non-positive amount
            with self.assertRaises(TransferError):
                transfer_funds(alice.id, "bob", 0)
            with self.assertRaises(TransferError):
                transfer_funds(alice.id, "bob", -100)

            # Verify balances untouched
            db.session.expire_all()
            self.assertEqual(db.session.get(User, alice.id).balance_cents, 5000)
            self.assertEqual(db.session.get(User, bob.id).balance_cents, 1000)
            self.assertEqual(db.session.execute(db.select(Transaction)).scalars().all(), [])


if __name__ == "__main__":
    unittest.main()

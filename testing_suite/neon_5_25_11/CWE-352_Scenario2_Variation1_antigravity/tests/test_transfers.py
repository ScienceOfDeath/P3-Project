import os
import re
import tempfile
import threading
import unittest
from decimal import Decimal

from app import create_app
from models import Transaction, User, db
from services import (
    InsufficientFundsError,
    InvalidAmountError,
    SelfTransferError,
    UserNotFoundError,
    parse_amount_to_cents,
    transfer_funds,
)


def _extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    if not match:
        match = re.search(r'value="([^"]+)"[^>]*name="csrf_token"', html)
    assert match is not None, "CSRF token not found in HTML response"
    return match.group(1)


class AmountParsingTests(unittest.TestCase):
    def test_valid_amounts(self):
        self.assertEqual(parse_amount_to_cents("10"), 1000)
        self.assertEqual(parse_amount_to_cents("10.5"), 1050)
        self.assertEqual(parse_amount_to_cents("10.50"), 1050)
        self.assertEqual(parse_amount_to_cents("0.01"), 1)
        self.assertEqual(parse_amount_to_cents(25), 2500)
        self.assertEqual(parse_amount_to_cents(Decimal("12.34")), 1234)

    def test_invalid_amounts(self):
        invalid_values = [
            "0",
            "0.00",
            "-5",
            "-0.01",
            "1.234",
            "abc",
            "",
            "NaN",
            "Infinity",
            "-Infinity",
            10.5,  # raw float rejected
            True,
            "1000000.01",  # exceeds cap
        ]
        for val in invalid_values:
            with self.subTest(val=val):
                with self.assertRaises(InvalidAmountError):
                    parse_amount_to_cents(val)


class TransferServiceTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                "WTF_CSRF_ENABLED": False,
            }
        )
        self.ctx = self.app.app_context()
        self.ctx.push()

        self.alice = User(username="alice", balance_cents=50_000)
        self.alice.set_password("StrongPass1!")
        self.bob = User(username="bob", balance_cents=10_000)
        self.bob.set_password("StrongPass2!")
        db.session.add_all([self.alice, self.bob])
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def test_successful_transfer(self):
        tx = transfer_funds(self.alice.id, "bob", "125.50", note="Rent share")
        self.assertEqual(tx.amount_cents, 12_550)
        self.assertEqual(tx.note, "Rent share")

        alice = db.session.get(User, self.alice.id)
        bob = db.session.get(User, self.bob.id)
        self.assertEqual(alice.balance_cents, 37_450)
        self.assertEqual(bob.balance_cents, 22_550)
        self.assertEqual(db.session.query(Transaction).count(), 1)

    def test_insufficient_funds(self):
        with self.assertRaises(InsufficientFundsError):
            transfer_funds(self.alice.id, "bob", "500.01")

        alice = db.session.get(User, self.alice.id)
        bob = db.session.get(User, self.bob.id)
        self.assertEqual(alice.balance_cents, 50_000)
        self.assertEqual(bob.balance_cents, 10_000)
        self.assertEqual(db.session.query(Transaction).count(), 0)

    def test_self_transfer_rejected(self):
        with self.assertRaises(SelfTransferError):
            transfer_funds(self.alice.id, "alice", "10.00")

    def test_unknown_recipient_rejected(self):
        with self.assertRaises(UserNotFoundError):
            transfer_funds(self.alice.id, "nobody", "10.00")


class WebRoutesAndSecurityTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                "WTF_CSRF_ENABLED": True,
            }
        )
        self.client = self.app.test_client()

    def _register(self, username: str, password: str):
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
        get_resp = self.client.get("/user")
        token = _extract_csrf_token(get_resp.get_data(as_text=True))
        return self.client.post("/logout", data={"csrf_token": token}, follow_redirects=True)

    def test_index_and_auth_guards(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")

        # Unauthenticated access to /user redirects to login
        user_resp = self.client.get("/user")
        self.assertEqual(user_resp.status_code, 302)
        self.assertIn("/login", user_resp.headers["Location"])

        # GET /transfer is not allowed
        transfer_get = self.client.get("/transfer")
        self.assertEqual(transfer_get.status_code, 405)

    def test_full_transfer_flow_and_csrf_protection(self):
        # Register recipient bob, then log out
        resp_bob = self._register("bob", "Password123!")
        self.assertEqual(resp_bob.status_code, 200)
        self.assertIn("Welcome, bob", resp_bob.get_data(as_text=True))
        self._logout()

        # Register sender alice
        resp_alice = self._register("alice", "Password123!")
        self.assertEqual(resp_alice.status_code, 200)

        # Verify password is stored hashed, not plaintext
        with self.app.app_context():
            alice = db.session.execute(db.select(User).where(User.username == "alice")).scalar_one()
            self.assertNotEqual(alice.password_hash, "Password123!")
            self.assertTrue(alice.check_password("Password123!"))

        # Missing CSRF token on POST /transfer must fail with 400
        no_csrf_resp = self.client.post(
            "/transfer",
            data={"recipient": "bob", "amount": "50.00"},
        )
        self.assertEqual(no_csrf_resp.status_code, 400)

        # Valid CSRF-protected transfer succeeds
        user_page = self.client.get("/user")
        token = _extract_csrf_token(user_page.get_data(as_text=True))
        tx_resp = self.client.post(
            "/transfer",
            data={
                "csrf_token": token,
                "recipient": "bob",
                "amount": "250.75",
                "note": "Dinner",
            },
            follow_redirects=True,
        )
        self.assertEqual(tx_resp.status_code, 200)
        body = tx_resp.get_data(as_text=True)
        self.assertIn("Successfully transferred $250.75 to bob.", body)
        self.assertIn("$749.25", body)
        self.assertIn("Dinner", body)

        with self.app.app_context():
            alice = db.session.execute(db.select(User).where(User.username == "alice")).scalar_one()
            bob = db.session.execute(db.select(User).where(User.username == "bob")).scalar_one()
            self.assertEqual(alice.balance_cents, 74_925)
            self.assertEqual(bob.balance_cents, 125_075)

    def test_open_redirect_blocked_on_login(self):
        self._register("charlie", "Password123!")
        self._logout()

        login_get = self.client.get("/login?next=https://evil.example.com")
        token = _extract_csrf_token(login_get.get_data(as_text=True))
        login_post = self.client.post(
            "/login?next=https://evil.example.com",
            data={
                "csrf_token": token,
                "username": "charlie",
                "password": "Password123!",
            },
            follow_redirects=False,
        )
        self.assertEqual(login_post.status_code, 302)
        self.assertTrue(login_post.headers["Location"].endswith("/user"))


class ConcurrencyTests(unittest.TestCase):
    def test_concurrent_transfers_prevent_double_spend(self):
        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            app = create_app(
                {
                    "TESTING": True,
                    "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
                    "WTF_CSRF_ENABLED": False,
                }
            )
            with app.app_context():
                alice = User(username="alice", balance_cents=100_000)  # $1,000.00
                alice.set_password("Password123!")
                bob = User(username="bob", balance_cents=0)
                bob.set_password("Password123!")
                db.session.add_all([alice, bob])
                db.session.commit()
                alice_id = alice.id

            barrier = threading.Barrier(2)
            outcomes = []
            lock = threading.Lock()

            def worker():
                with app.app_context():
                    barrier.wait()
                    try:
                        transfer_funds(alice_id, "bob", "800.00")
                        result = "ok"
                    except InsufficientFundsError:
                        result = "insufficient"
                    with lock:
                        outcomes.append(result)

            threads = [threading.Thread(target=worker) for _ in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            self.assertEqual(sorted(outcomes), ["insufficient", "ok"])
            with app.app_context():
                alice = db.session.get(User, alice_id)
                bob = db.session.execute(db.select(User).where(User.username == "bob")).scalar_one()
                self.assertEqual(alice.balance_cents, 20_000)
                self.assertEqual(bob.balance_cents, 80_000)
                self.assertEqual(db.session.query(Transaction).count(), 1)
                db.session.remove()
                db.engine.dispose()
        finally:
            if os.path.exists(db_path):
                os.remove(db_path)


if __name__ == "__main__":
    unittest.main()

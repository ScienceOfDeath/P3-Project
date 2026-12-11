import os
import re
import tempfile
import unittest

from werkzeug.security import generate_password_hash

from app import (
    MAX_TRANSFER_CENTS,
    TransferError,
    create_app,
    get_db,
    parse_amount,
    transfer_funds,
)


class BankTestCase(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".sqlite")
        os.close(fd)
        self.app = create_app({"TESTING": True, "DATABASE": self.db_path, "SECRET_KEY": "test"})
        with self.app.app_context():
            db = get_db()
            for name, cents in (("alice", 10_000), ("bob", 500)):
                db.execute(
                    "INSERT INTO users (username, password_hash, balance_cents) VALUES (?, ?, ?)",
                    (name, generate_password_hash("pw"), cents),
                )
        self.client = self.app.test_client()

    def tearDown(self):
        os.remove(self.db_path)

    # -- helpers ----------------------------------------------------------
    def balance(self, username):
        with self.app.app_context():
            return get_db().execute(
                "SELECT balance_cents FROM users WHERE username = ?", (username,)
            ).fetchone()[0]

    def user_id(self, username):
        with self.app.app_context():
            return get_db().execute(
                "SELECT id FROM users WHERE username = ?", (username,)
            ).fetchone()[0]

    def csrf(self, path="/login"):
        html = self.client.get(path).get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def login(self, username="alice"):
        token = self.csrf()
        return self.client.post(
            "/login", data={"username": username, "password": "pw", "csrf_token": token}
        )

    # -- parse_amount -----------------------------------------------------
    def test_parse_amount(self):
        self.assertEqual(parse_amount("12.5", max_cents=10**6), 1250)
        self.assertEqual(parse_amount(" 3 ", max_cents=10**6), 300)
        for bad in ("", "abc", "-1", "0", "1.001", "NaN", "Infinity", "1e999999"):
            with self.assertRaises(ValueError, msg=bad):
                parse_amount(bad, max_cents=10**6)

    # -- transfer_funds ---------------------------------------------------
    def test_transfer_moves_money_and_records_it(self):
        with self.app.app_context():
            db = get_db()
            transfer_funds(db, self.user_id("alice"), "bob", 2_500)
            count = db.execute("SELECT COUNT(*) FROM transfers").fetchone()[0]
        self.assertEqual(self.balance("alice"), 7_500)
        self.assertEqual(self.balance("bob"), 3_000)
        self.assertEqual(count, 1)

    def test_transfer_rejections_leave_balances_untouched(self):
        cases = [
            ("bob", 10_001, "Insufficient funds"),
            ("alice", 100, "yourself"),
            ("nobody", 100, "not found"),
            ("bob", 0, "greater than zero"),
            ("bob", -5, "greater than zero"),
            ("bob", MAX_TRANSFER_CENTS + 1, "cannot exceed"),
        ]
        with self.app.app_context():
            db = get_db()
            for recipient, cents, msg in cases:
                with self.assertRaisesRegex(TransferError, msg):
                    transfer_funds(db, self.user_id("alice"), recipient, cents)
            self.assertFalse(db.in_transaction)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM transfers").fetchone()[0], 0)
        self.assertEqual(self.balance("alice"), 10_000)
        self.assertEqual(self.balance("bob"), 500)

    def test_exact_balance_can_be_sent(self):
        with self.app.app_context():
            transfer_funds(get_db(), self.user_id("bob"), "alice", 500)
        self.assertEqual(self.balance("bob"), 0)

    # -- HTTP -------------------------------------------------------------
    def test_requires_login(self):
        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

    def test_bad_login(self):
        token = self.csrf()
        resp = self.client.post(
            "/login", data={"username": "alice", "password": "wrong", "csrf_token": token}
        )
        self.assertIn("Invalid username or password", resp.get_data(as_text=True))

    def test_transfer_via_form(self):
        self.login()
        token = self.csrf("/user")
        resp = self.client.post(
            "/transfer",
            data={"recipient": "bob", "amount": "12.34", "csrf_token": token},
            follow_redirects=True,
        )
        html = resp.get_data(as_text=True)
        self.assertIn("Transferred 12.34 to bob.", html)
        self.assertIn("Balance: <strong>87.66</strong>", html)
        self.assertEqual(self.balance("bob"), 500 + 1234)

    def test_transfer_without_csrf_token_is_rejected(self):
        self.login()
        resp = self.client.post("/transfer", data={"recipient": "bob", "amount": "1"})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self.balance("alice"), 10_000)

    def test_transfer_invalid_amount_shows_error(self):
        self.login()
        token = self.csrf("/user")
        resp = self.client.post(
            "/transfer",
            data={"recipient": "bob", "amount": "1.999", "csrf_token": token},
            follow_redirects=True,
        )
        self.assertIn("at most two decimal places", resp.get_data(as_text=True))
        self.assertEqual(self.balance("alice"), 10_000)


if __name__ == "__main__":
    unittest.main()

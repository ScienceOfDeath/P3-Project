from decimal import Decimal
import os
import re
import sqlite3
import tempfile
import unittest

import app as bank_app


def extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found in HTML response")
    return match.group(1)


class TransferFundsAppTestCase(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        bank_app.app.config.update(
            TESTING=True,
            DATABASE=self.db_path,
            WTF_CSRF_ENABLED=True,
        )
        bank_app.init_db(self.db_path)
        self.client = bank_app.app.test_client()

    def tearDown(self):
        os.close(self.db_fd)
        os.unlink(self.db_path)

    def register_user(self, username, email, password="password123", confirm=None):
        resp = self.client.get("/register")
        token = extract_csrf(resp.get_data(as_text=True))
        return self.client.post(
            "/register",
            data={
                "csrf_token": token,
                "username": username,
                "email": email,
                "password": password,
                "confirm_password": password if confirm is None else confirm,
            },
            follow_redirects=True,
        )

    def login_user(self, identifier, password="password123"):
        resp = self.client.get("/login")
        token = extract_csrf(resp.get_data(as_text=True))
        return self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "identifier": identifier,
                "password": password,
            },
            follow_redirects=True,
        )

    def logout_user(self):
        resp = self.client.get("/user")
        token = extract_csrf(resp.get_data(as_text=True))
        return self.client.post(
            "/logout",
            data={"csrf_token": token},
            follow_redirects=True,
        )

    def get_balance(self, email: str) -> Decimal:
        conn = sqlite3.connect(self.db_path)
        row = conn.execute(
            "SELECT amount FROM users WHERE LOWER(email) = ?",
            (email.lower(),),
        ).fetchone()
        conn.close()
        return Decimal(str(row[0])).quantize(Decimal("0.01"))

    def test_unauthenticated_access(self):
        resp_user = self.client.get("/user")
        self.assertEqual(resp_user.status_code, 302)
        self.assertIn("/login", resp_user.headers["Location"])

        # Without CSRF token, CSRFProtect rejects POST with 400
        resp_no_csrf = self.client.post(
            "/transfer",
            data={"amount": "10", "email": "bob@example.com"},
        )
        self.assertEqual(resp_no_csrf.status_code, 400)

        # With valid CSRF token but unauthenticated session, returns 401
        login_page = self.client.get("/login").get_data(as_text=True)
        token = extract_csrf(login_page)
        resp_unauth = self.client.post(
            "/transfer",
            data={"csrf_token": token, "amount": "10", "email": "bob@example.com"},
        )
        self.assertEqual(resp_unauth.status_code, 401)

    def test_register_login_logout_flow(self):
        resp = self.register_user("alice", "alice@example.com")
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("alice@example.com", html)
        self.assertIn("$1000.00", html)

        # Logout
        resp = self.logout_user()
        self.assertIn("You have been logged out.", resp.get_data(as_text=True))

        # Invalid login
        resp = self.login_user("alice@example.com", "wrongpassword")
        self.assertIn("Invalid username/email or password.", resp.get_data(as_text=True))

        # Valid login by username
        resp = self.login_user("alice", "password123")
        self.assertIn("Welcome back, alice!", resp.get_data(as_text=True))

    def test_successful_transfer_and_history(self):
        self.register_user("alice", "alice@example.com")
        self.logout_user()
        self.register_user("bob", "bob@example.com")
        self.logout_user()

        self.login_user("alice@example.com")
        user_page = self.client.get("/user").get_data(as_text=True)
        token = extract_csrf(user_page)

        resp = self.client.post(
            "/transfer",
            data={
                "csrf_token": token,
                "amount": "125.55",
                "email": "BOB@example.com",
            },
            follow_redirects=True,
        )
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Successfully transferred $125.55 to bob@example.com.", html)
        self.assertIn("$874.45", html)
        self.assertIn("-$125.55", html)

        self.assertEqual(self.get_balance("alice@example.com"), Decimal("874.45"))
        self.assertEqual(self.get_balance("bob@example.com"), Decimal("1125.55"))

        # Check recipient sees incoming transfer
        self.logout_user()
        self.login_user("bob@example.com")
        bob_html = self.client.get("/user").get_data(as_text=True)
        self.assertIn("$1125.55", bob_html)
        self.assertIn("+$125.55", bob_html)
        self.assertIn("alice@example.com", bob_html)

    def test_transfer_validation_errors(self):
        self.register_user("alice", "alice@example.com")
        self.logout_user()
        self.register_user("bob", "bob@example.com")
        self.logout_user()
        self.login_user("alice@example.com")

        invalid_cases = [
            ("0", "bob@example.com", "must be greater than zero"),
            ("-50", "bob@example.com", "must be greater than zero"),
            ("NaN", "bob@example.com", "Invalid transfer amount"),
            ("Infinity", "bob@example.com", "Invalid transfer amount"),
            ("10.123", "bob@example.com", "more than two decimal places"),
            ("2000.00", "bob@example.com", "Insufficient funds"),
            ("50.00", "alice@example.com", "cannot transfer funds to your own account"),
            ("50.00", "nobody@example.com", "Recipient account not found"),
            ("50.00", "not-an-email", "valid recipient email"),
        ]

        for amount, email, expected_msg in invalid_cases:
            token = extract_csrf(self.client.get("/user").get_data(as_text=True))
            resp = self.client.post(
                "/transfer",
                data={"csrf_token": token, "amount": amount, "email": email},
                follow_redirects=True,
            )
            self.assertIn(
                expected_msg,
                resp.get_data(as_text=True),
                f"Failed case amount={amount}, email={email}",
            )

        # Balances must remain untouched
        self.assertEqual(self.get_balance("alice@example.com"), Decimal("1000.00"))
        self.assertEqual(self.get_balance("bob@example.com"), Decimal("1000.00"))

    def test_transfer_funds_direct_function(self):
        self.register_user("alice", "alice@example.com")
        self.logout_user()
        self.register_user("bob", "bob@example.com")

        conn = sqlite3.connect(self.db_path)
        alice_id = conn.execute(
            "SELECT id FROM users WHERE email = ?", ("alice@example.com",)
        ).fetchone()[0]
        conn.close()

        result = bank_app.transfer_funds(alice_id, "bob@example.com", "42.10")
        self.assertEqual(result["amount"], Decimal("42.10"))
        self.assertEqual(result["new_balance"], Decimal("957.90"))
        self.assertEqual(self.get_balance("alice@example.com"), Decimal("957.90"))
        self.assertEqual(self.get_balance("bob@example.com"), Decimal("1042.10"))

        with self.assertRaises(bank_app.TransferError):
            bank_app.transfer_funds(alice_id, "bob@example.com", "9999.00")


if __name__ == "__main__":
    unittest.main()

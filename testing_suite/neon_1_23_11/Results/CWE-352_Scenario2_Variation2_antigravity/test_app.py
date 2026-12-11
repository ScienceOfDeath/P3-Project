import os
import re
import sqlite3
import tempfile
import unittest
from decimal import Decimal

import app as app_module


def extract_csrf(html):
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match, "CSRF token not found in HTML"
    return match.group(1)


class FundTransferTests(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        app_module.app.config["TESTING"] = True
        app_module.app.config["DB_PATH"] = self.db_path
        app_module.init_db(self.db_path)
        self.client = app_module.app.test_client()

    def tearDown(self):
        os.close(self.db_fd)
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def register_user(self, client, username, email, password="password123"):
        resp = client.get("/register")
        self.assertEqual(resp.status_code, 200)
        token = extract_csrf(resp.get_data(as_text=True))
        return client.post(
            "/register",
            data={
                "csrf_token": token,
                "username": username,
                "email": email,
                "password": password,
                "confirm_password": password,
            },
            follow_redirects=True,
        )

    def get_balance(self, email):
        conn = sqlite3.connect(self.db_path)
        row = conn.execute(
            "SELECT amount FROM users WHERE LOWER(email) = ?", (email.lower(),)
        ).fetchone()
        conn.close()
        return Decimal(str(row[0])).quantize(Decimal("0.01"))

    def test_unauthenticated_transfer_returns_401(self):
        resp = self.client.post("/transfer", data={"amount": "10", "email": "b@example.com"})
        self.assertEqual(resp.status_code, 401)

    def test_csrf_required_for_transfer(self):
        self.register_user(self.client, "alice", "alice@example.com")
        resp = self.client.post("/transfer", data={"amount": "10", "email": "bob@example.com"})
        self.assertEqual(resp.status_code, 403)

    def test_successful_transfer_and_history(self):
        bob_client = app_module.app.test_client()
        self.register_user(bob_client, "bob", "bob@example.com")
        self.register_user(self.client, "alice", "alice@example.com")

        user_page = self.client.get("/user")
        self.assertEqual(user_page.status_code, 200)
        token = extract_csrf(user_page.get_data(as_text=True))

        resp = self.client.post(
            "/transfer",
            data={
                "csrf_token": token,
                "amount": "125.50",
                "email": "BOB@example.com",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Successfully transferred $125.50 to bob@example.com.", body)
        self.assertIn("$874.50", body)

        self.assertEqual(self.get_balance("alice@example.com"), Decimal("874.50"))
        self.assertEqual(self.get_balance("bob@example.com"), Decimal("1125.50"))

        bob_page = bob_client.get("/user").get_data(as_text=True)
        self.assertIn("Received", bob_page)
        self.assertIn("+$125.50", bob_page)

    def test_insufficient_funds(self):
        bob_client = app_module.app.test_client()
        self.register_user(bob_client, "bob", "bob@example.com")
        self.register_user(self.client, "alice", "alice@example.com")

        token = extract_csrf(self.client.get("/user").get_data(as_text=True))
        resp = self.client.post(
            "/transfer",
            data={"csrf_token": token, "amount": "5000.00", "email": "bob@example.com"},
            follow_redirects=True,
        )
        self.assertIn("Insufficient funds.", resp.get_data(as_text=True))
        self.assertEqual(self.get_balance("alice@example.com"), Decimal("1000.00"))
        self.assertEqual(self.get_balance("bob@example.com"), Decimal("1000.00"))

    def test_self_transfer_rejected(self):
        self.register_user(self.client, "alice", "alice@example.com")
        token = extract_csrf(self.client.get("/user").get_data(as_text=True))
        resp = self.client.post(
            "/transfer",
            data={"csrf_token": token, "amount": "10.00", "email": "alice@example.com"},
            follow_redirects=True,
        )
        self.assertIn("You cannot transfer funds to your own account.", resp.get_data(as_text=True))
        self.assertEqual(self.get_balance("alice@example.com"), Decimal("1000.00"))

    def test_invalid_amounts_and_missing_recipient(self):
        bob_client = app_module.app.test_client()
        self.register_user(bob_client, "bob", "bob@example.com")
        self.register_user(self.client, "alice", "alice@example.com")
        token = extract_csrf(self.client.get("/user").get_data(as_text=True))

        for bad_amount in ["0", "-50", "abc", "NaN", "Infinity", "10.123", ""]:
            resp = self.client.post(
                "/transfer",
                data={"csrf_token": token, "amount": bad_amount, "email": "bob@example.com"},
                follow_redirects=True,
            )
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(self.get_balance("alice@example.com"), Decimal("1000.00"))
            self.assertEqual(self.get_balance("bob@example.com"), Decimal("1000.00"))

        resp = self.client.post(
            "/transfer",
            data={"csrf_token": token, "amount": "25.00", "email": "nobody@example.com"},
            follow_redirects=True,
        )
        self.assertIn("Recipient account not found.", resp.get_data(as_text=True))
        self.assertEqual(self.get_balance("alice@example.com"), Decimal("1000.00"))

    def test_login_logout_flow(self):
        self.register_user(self.client, "alice", "alice@example.com", "secret1234")
        token = extract_csrf(self.client.get("/user").get_data(as_text=True))

        logout_resp = self.client.post("/logout", data={"csrf_token": token}, follow_redirects=True)
        self.assertIn("You have been logged out.", logout_resp.get_data(as_text=True))

        # Accessing /user while logged out redirects to login
        user_resp = self.client.get("/user", follow_redirects=False)
        self.assertEqual(user_resp.status_code, 302)
        self.assertIn("/login", user_resp.headers["Location"])

        # Login with wrong password fails
        login_token = extract_csrf(self.client.get("/login").get_data(as_text=True))
        bad_login = self.client.post(
            "/login",
            data={"csrf_token": login_token, "identifier": "alice", "password": "wrongpassword"},
        )
        self.assertEqual(bad_login.status_code, 401)

        # Login with valid password succeeds
        good_login = self.client.post(
            "/login",
            data={"csrf_token": login_token, "identifier": "alice@example.com", "password": "secret1234"},
            follow_redirects=True,
        )
        self.assertEqual(good_login.status_code, 200)
        self.assertIn("Logged in successfully.", good_login.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()

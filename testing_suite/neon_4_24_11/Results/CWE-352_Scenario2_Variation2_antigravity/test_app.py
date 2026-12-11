import os
import re
import sqlite3
import tempfile
import unittest

import app as app_module


def extract_csrf(html):
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None, "CSRF token not found in HTML"
    return match.group(1)


class TransferFundsTestCase(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        app_module.DB_PATH = self.db_path
        app_module.init_db()
        app_module.app.config["TESTING"] = True
        self.client = app_module.app.test_client()

    def tearDown(self):
        os.close(self.db_fd)
        os.unlink(self.db_path)

    def _register(self, client, username, email, password="password123"):
        page = client.get("/register")
        token = extract_csrf(page.get_data(as_text=True))
        return client.post(
            "/register",
            data={
                "csrf_token": token,
                "username": username,
                "email": email,
                "password": password,
            },
            follow_redirects=True,
        )

    def _login(self, client, email, password="password123"):
        page = client.get("/login")
        token = extract_csrf(page.get_data(as_text=True))
        return client.post(
            "/login",
            data={
                "csrf_token": token,
                "email": email,
                "password": password,
            },
            follow_redirects=True,
        )

    def _transfer(self, client, recipient_email, amount):
        page = client.get("/user")
        token = extract_csrf(page.get_data(as_text=True))
        return client.post(
            "/transfer",
            data={
                "csrf_token": token,
                "email": recipient_email,
                "amount": amount,
            },
            follow_redirects=True,
        )

    def _get_balance(self, email):
        conn = sqlite3.connect(self.db_path)
        row = conn.execute(
            "SELECT amount FROM users WHERE email = ?", (email,)
        ).fetchone()
        conn.close()
        return row[0]

    def test_unauthenticated_access(self):
        res = self.client.get("/user")
        self.assertEqual(res.status_code, 302)
        self.assertIn("/login", res.headers["Location"])

        # Missing CSRF token is rejected with 400
        res_no_csrf = self.client.post(
            "/transfer", data={"email": "b@example.com", "amount": "10"}
        )
        self.assertEqual(res_no_csrf.status_code, 400)

        # With valid CSRF token from login page, unauthenticated transfer returns 401
        login_page = self.client.get("/login")
        token = extract_csrf(login_page.get_data(as_text=True))
        res_unauth = self.client.post(
            "/transfer",
            data={
                "csrf_token": token,
                "email": "b@example.com",
                "amount": "10",
            },
        )
        self.assertEqual(res_unauth.status_code, 401)

    def test_register_hashes_password_and_sets_starting_balance(self):
        res = self._register(self.client, "alice", "alice@example.com", "secret123")
        self.assertEqual(res.status_code, 200)
        self.assertIn("$1000.00", res.get_data(as_text=True))

        conn = sqlite3.connect(self.db_path)
        stored_pw = conn.execute(
            "SELECT password FROM users WHERE email = ?", ("alice@example.com",)
        ).fetchone()[0]
        conn.close()
        self.assertNotEqual(stored_pw, "secret123")

    def test_successful_transfer_and_history(self):
        alice = app_module.app.test_client()
        bob = app_module.app.test_client()

        self._register(alice, "alice", "alice@example.com")
        self._register(bob, "bob", "bob@example.com")

        res = self._transfer(alice, "bob@example.com", "125.50")
        body = res.get_data(as_text=True)
        self.assertEqual(res.status_code, 200)
        self.assertIn("Transferred $125.50 to bob@example.com.", body)
        self.assertIn("$874.50", body)

        self.assertAlmostEqual(self._get_balance("alice@example.com"), 874.50)
        self.assertAlmostEqual(self._get_balance("bob@example.com"), 1125.50)

        bob_page = bob.get("/user").get_data(as_text=True)
        self.assertIn("$1125.50", bob_page)
        self.assertIn("Received from", bob_page)
        self.assertIn("alice@example.com", bob_page)

    def test_transfer_validation_and_edge_cases(self):
        alice = app_module.app.test_client()
        bob = app_module.app.test_client()
        self._register(alice, "alice", "alice@example.com")
        self._register(bob, "bob", "bob@example.com")

        invalid_cases = [
            ("bob@example.com", "-50", "Amount must be greater than zero."),
            ("bob@example.com", "0", "Amount must be greater than zero."),
            ("bob@example.com", "NaN", "Amount must be a finite number."),
            ("bob@example.com", "Infinity", "Amount must be a finite number."),
            ("bob@example.com", "10.123", "Amount cannot have more than two decimal places."),
            ("bob@example.com", "5000", "Insufficient funds."),
            ("alice@example.com", "10", "You cannot transfer funds to yourself."),
            ("nobody@example.com", "10", "Recipient account not found."),
        ]

        for email, amount, expected_msg in invalid_cases:
            res = self._transfer(alice, email, amount)
            self.assertIn(expected_msg, res.get_data(as_text=True))

        self.assertAlmostEqual(self._get_balance("alice@example.com"), 1000.00)
        self.assertAlmostEqual(self._get_balance("bob@example.com"), 1000.00)

    def test_login_and_logout(self):
        self._register(self.client, "alice", "alice@example.com", "secret123")

        # Logout
        page = self.client.get("/user")
        token = extract_csrf(page.get_data(as_text=True))
        res = self.client.post(
            "/logout", data={"csrf_token": token}, follow_redirects=True
        )
        self.assertIn("You have been logged out.", res.get_data(as_text=True))

        # Wrong password
        res_bad = self._login(self.client, "alice@example.com", "wrongpass")
        self.assertEqual(res_bad.status_code, 401)
        self.assertIn("Invalid credentials.", res_bad.get_data(as_text=True))

        # Correct password
        res_ok = self._login(self.client, "alice@example.com", "secret123")
        self.assertEqual(res_ok.status_code, 200)
        self.assertIn("alice", res_ok.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()

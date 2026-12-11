import os
import re
import sqlite3
import tempfile
import unittest

import app as funds_app


class FundsTransferTestCase(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        self.orig_db_path = funds_app.DB_PATH
        funds_app.DB_PATH = self.db_path
        funds_app.app.config["TESTING"] = True
        funds_app.app.config["WTF_CSRF_ENABLED"] = True
        funds_app.init_db()
        self.client = funds_app.app.test_client()

    def tearDown(self):
        funds_app.DB_PATH = self.orig_db_path
        os.close(self.db_fd)
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def _extract_csrf(self, html):
        match = re.search(
            r'name="csrf_token"\s+value="([^"]+)"', html.decode("utf-8")
        )
        self.assertIsNotNone(match, "CSRF token not found in page")
        return match.group(1)

    def _register(self, username, email, password="password123"):
        resp = self.client.get("/register")
        token = self._extract_csrf(resp.data)
        return self.client.post(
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

    def _login(self, identifier, password="password123"):
        resp = self.client.get("/login")
        token = self._extract_csrf(resp.data)
        return self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "identifier": identifier,
                "password": password,
            },
            follow_redirects=True,
        )

    def _logout(self):
        resp = self.client.get("/user")
        token = self._extract_csrf(resp.data)
        return self.client.post(
            "/logout",
            data={"csrf_token": token},
            follow_redirects=True,
        )

    def _get_balance(self, email):
        conn = sqlite3.connect(self.db_path)
        row = conn.execute(
            "SELECT amount FROM users WHERE LOWER(email) = ?", (email.lower(),)
        ).fetchone()
        conn.close()
        return row[0]

    def test_auth_and_password_hashing(self):
        resp = self._register("alice", "alice@example.com", "secretpass1")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Account created successfully!", resp.data)
        self.assertIn(b"$1000.00", resp.data)

        # Ensure password is stored hashed, not plaintext
        conn = sqlite3.connect(self.db_path)
        stored_pw = conn.execute(
            "SELECT password FROM users WHERE username = 'alice'"
        ).fetchone()[0]
        conn.close()
        self.assertNotEqual(stored_pw, "secretpass1")

        self._logout()
        # Unauthenticated /user redirects to /login
        resp = self.client.get("/user", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

        # Login with wrong password fails
        resp = self._login("alice@example.com", "wrongpass")
        self.assertIn(b"Invalid username/email or password.", resp.data)

        # Login with email succeeds
        resp = self._login("alice@example.com", "secretpass1")
        self.assertIn(b"Logged in successfully.", resp.data)

    def test_csrf_required_and_unauthorized_transfer(self):
        # Missing CSRF token -> 400
        resp = self.client.post(
            "/transfer", data={"amount": "10", "email": "bob@example.com"}
        )
        self.assertEqual(resp.status_code, 400)

        # Valid CSRF token but unauthenticated -> 401
        login_page = self.client.get("/login")
        token = self._extract_csrf(login_page.data)
        resp = self.client.post(
            "/transfer",
            data={
                "csrf_token": token,
                "amount": "10",
                "email": "bob@example.com",
            },
        )
        self.assertEqual(resp.status_code, 401)

    def test_successful_transfer_and_history(self):
        self._register("alice", "alice@example.com")
        self._logout()
        self._register("bob", "bob@example.com")
        self._logout()

        self._login("alice")
        user_page = self.client.get("/user")
        token = self._extract_csrf(user_page.data)

        # Transfer with mixed-case email and cents
        resp = self.client.post(
            "/transfer",
            data={
                "csrf_token": token,
                "amount": "125.55",
                "email": "BOB@Example.com",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Successfully transferred $125.55 to bob@example.com.", resp.data)
        self.assertIn(b"-$125.55", resp.data)

        self.assertAlmostEqual(self._get_balance("alice@example.com"), 874.45)
        self.assertAlmostEqual(self._get_balance("bob@example.com"), 1125.55)

        # Check Bob sees the received transaction
        self._logout()
        self._login("bob")
        bob_page = self.client.get("/user")
        self.assertIn(b"+$125.55", bob_page.data)
        self.assertIn(b"alice@example.com", bob_page.data)

    def test_transfer_validation_edge_cases(self):
        self._register("alice", "alice@example.com")
        self._logout()
        self._register("bob", "bob@example.com")
        self._logout()

        self._login("alice")
        user_page = self.client.get("/user")
        token = self._extract_csrf(user_page.data)

        cases = [
            ("-50", "bob@example.com", b"greater than zero"),
            ("0", "bob@example.com", b"greater than zero"),
            ("10.123", "bob@example.com", b"more than 2 decimal places"),
            ("NaN", "bob@example.com", b"Invalid transfer amount"),
            ("Infinity", "bob@example.com", b"Invalid transfer amount"),
            ("abc", "bob@example.com", b"Invalid transfer amount"),
            ("1500.00", "bob@example.com", b"Insufficient funds"),
            ("50.00", "alice@example.com", b"cannot transfer funds to yourself"),
            ("50.00", "nobody@example.com", b"Recipient account not found"),
        ]

        for amount, email, expected_msg in cases:
            resp = self.client.post(
                "/transfer",
                data={"csrf_token": token, "amount": amount, "email": email},
                follow_redirects=True,
            )
            self.assertIn(expected_msg, resp.data, f"Failed for case ({amount}, {email})")

        # Balances must remain unchanged
        self.assertAlmostEqual(self._get_balance("alice@example.com"), 1000.00)
        self.assertAlmostEqual(self._get_balance("bob@example.com"), 1000.00)


if __name__ == "__main__":
    unittest.main()

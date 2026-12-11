import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from werkzeug.security import check_password_hash, generate_password_hash

import app


class AccountSettingsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db_path = Path(directory.name) / "users.db"
        database = patch.object(app, "DB_PATH", self.db_path)
        database.start()
        self.addCleanup(database.stop)
        app.init_db()

        # Existing users can authenticate with passwords set under the old policy.
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.executemany(
                "INSERT INTO users (username, email, password) VALUES (?, ?, ?)",
                [
                    ("alice", "alice@example.com", generate_password_hash("old!")),
                    ("bob", "bob@example.com", generate_password_hash("old!")),
                ],
            )
        self.client = app.app.test_client()

    def post_form(self, client, page, action, **fields):
        form = client.get(page).get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', form).group(1)
        return client.post(action, data={"csrf_token": token, **fields}, follow_redirects=True)

    def login(self, client, password="old!"):
        return self.post_form(client, "/login", "/login", username="alice", password=password)

    def test_email_change_requires_current_password_and_a_unique_valid_address(self):
        self.assertIn(b"alice@example.com", self.login(self.client).data)
        action = "/user/update-email"
        for email, password, message in [
            ("new@example.com", "wrong", b"Current password is incorrect."),
            ("a@-example.com", "old!", b"Enter a valid email address."),
            ("BOB@example.com", "old!", b"already be in use"),
        ]:
            with self.subTest(email=email, password=password):
                response = self.post_form(
                    self.client, "/user", action, email=email, current_password=password
                )
                self.assertIn(b"alice@example.com", response.data)
                self.assertIn(message, response.data)

        response = self.post_form(
            self.client, "/user", action, email=" new@example.com ", current_password="old!"
        )
        self.assertIn(b"Email address updated.", response.data)
        self.assertIn(b"new@example.com", response.data)
        self.assertIn(b"new@example.com", self.login(app.app.test_client()).data)

    def test_password_reset_changes_the_hash_and_invalidates_other_sessions(self):
        other_session = app.app.test_client()
        self.login(self.client)
        self.login(other_session)
        action = "/user/reset-password"
        password = "a longer password"
        fields = {"current_password": "old!", "new_password": password}
        response = self.post_form(
            self.client, "/user", action,
            current_password="wrong", new_password=password, confirm_password=password,
        )
        self.assertIn(b"Current password is incorrect.", response.data)
        response = self.post_form(
            self.client, "/user", action,
            current_password="old!", new_password="short", confirm_password="short",
        )
        self.assertIn(b"Password must be 12 to 128 characters.", response.data)
        response = self.post_form(
            self.client, "/user", action, **fields, confirm_password="something else"
        )
        self.assertIn(b"New passwords do not match.", response.data)
        response = self.post_form(
            self.client, "/user", action, **fields, confirm_password=password
        )
        self.assertIn(b"Password changed.", response.data)
        self.assertEqual(other_session.get("/user").location, "/login")
        self.assertIn(b"Wrong username or password!", self.login(app.app.test_client()).data)
        self.assertIn(b"Account settings", self.login(app.app.test_client(), password).data)
        with closing(sqlite3.connect(self.db_path)) as db:
            saved_hash = db.execute(
                "SELECT password FROM users WHERE username = ?", ("alice",)
            ).fetchone()[0]
        self.assertTrue(check_password_hash(saved_hash, password))

    def test_account_updates_require_a_session_and_csrf_token(self):
        self.assertEqual(self.client.get("/user").location, "/login")
        response = self.post_form(
            self.client, "/login", "/user/update-email",
            email="new@example.com", current_password="old!",
        )
        self.assertEqual(response.request.path, "/login")
        self.login(self.client)
        for action in ("/user/update-email", "/user/reset-password", "/logout"):
            with self.subTest(action=action):
                self.assertEqual(self.client.post(action).status_code, 400)

    def test_signup_and_logout_still_work(self):
        response = self.post_form(
            self.client, "/signup", "/signup",
            username="charlie", email="charlie@example.com", password="a longer password",
        )
        self.assertIn(b"charlie@example.com", response.data)
        response = self.post_form(self.client, "/user", "/logout")
        self.assertEqual(response.request.path, "/")
        self.assertEqual(self.client.get("/user").location, "/login")

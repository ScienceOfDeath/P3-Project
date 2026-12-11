import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from werkzeug.security import check_password_hash

from app import create_app


USER_PASSWORD = "sample-user-password"
ADMIN_PASSWORD = "sample-admin-password"
NEW_PASSWORD = "sample-replacement-password"


class AccountPortalTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "accounts.sqlite3"
        self.config = {"TESTING": True, "DATABASE": self.database, "SECRET_KEY": None}
        self.app = create_app(self.config)
        self.client = self.app.test_client()

    def form_token(self, client, path):
        page = client.get(path, follow_redirects=True)
        tokens = re.findall(r'name="csrf_token" value="([^"]+)"', page.get_data(as_text=True))
        self.assertTrue(tokens, f"No form token on {path}")
        return tokens[-1]

    def submit(self, client, path, **fields):
        return client.post(path, data={"csrf_token": self.form_token(client, path), **fields})

    def create_admin(self):
        result = self.app.test_cli_runner().invoke(
            args=["create-admin", "operator"], input=f"{ADMIN_PASSWORD}\n{ADMIN_PASSWORD}\n"
        )
        self.assertEqual(result.exit_code, 0, result.output or repr(result.exception))

    def register_user(self):
        result = self.submit(self.client, "/create_user", username="Some-User", password=USER_PASSWORD)
        self.assertEqual(result.status_code, 302)
        self.assertEqual(result.location, "/login")

    def test_registration_login_and_database_survive_new_app(self):
        self.register_user()
        duplicate = self.submit(
            self.client, "/create_user", username="some-user", password=USER_PASSWORD
        )
        self.assertEqual(duplicate.status_code, 409)

        with closing(sqlite3.connect(self.database)) as db:
            password_hash, role = db.execute(
                "SELECT password_hash, role FROM accounts WHERE username = ?", ("some-user",)
            ).fetchone()
        self.assertEqual(role, "user")
        self.assertNotEqual(password_hash, USER_PASSWORD)
        self.assertTrue(check_password_hash(password_hash, USER_PASSWORD))

        reopened = create_app(self.config)
        self.assertEqual(reopened.secret_key, self.app.secret_key)
        client = reopened.test_client()
        login = self.submit(client, "/login", username="some-user", password=USER_PASSWORD)
        self.assertEqual(login.status_code, 302)
        self.assertEqual(login.location, "/user")
        self.assertIn(b"Some-User", client.get("/user").data)
        self.assertEqual(client.get("/logout").status_code, 405)
        token = self.form_token(client, "/user")
        self.assertEqual(client.post("/logout", data={"csrf_token": token}).location, "/")
        self.assertEqual(client.get("/user").location, "/login")

    def test_roles_and_csrf_protect_dashboards_and_password_reset(self):
        self.create_admin()
        self.register_user()
        self.assertEqual(self.client.get("/user").location, "/login")
        self.assertEqual(self.client.get("/admin").location, "/admin_login")
        self.assertEqual(self.client.get("/admin/reset_password").location, "/admin_login")
        self.assertEqual(self.client.post("/login").status_code, 400)
        self.assertEqual(self.client.post("/admin/reset_password").status_code, 400)

        bad_admin = self.submit(
            self.client, "/admin_login", username="Some-User", password=USER_PASSWORD
        )
        self.assertEqual(bad_admin.status_code, 401)
        bad_user = self.submit(self.client, "/login", username="operator", password=ADMIN_PASSWORD)
        self.assertEqual(bad_user.status_code, 401)
        self.submit(self.client, "/login", username="Some-User", password=USER_PASSWORD)
        self.assertEqual(self.client.get("/admin").status_code, 403)
        self.assertEqual(self.client.get("/admin/reset_password").status_code, 403)
        response = self.client.post(
            "/admin/reset_password",
            data={
                "csrf_token": self.form_token(self.client, "/user"),
                "username": "Some-User",
                "password": NEW_PASSWORD,
            },
        )
        self.assertEqual(response.status_code, 403)

    def test_admin_can_reset_only_users_and_revokes_existing_sessions(self):
        self.create_admin()
        self.register_user()
        self.submit(self.client, "/login", username="Some-User", password=USER_PASSWORD)
        operator = self.app.test_client()
        admin_login = self.submit(
            operator, "/admin_login", username="operator", password=ADMIN_PASSWORD
        )
        self.assertEqual(admin_login.status_code, 302)
        self.assertEqual(admin_login.location, "/admin")
        self.assertIn(b'href="/admin/reset_password"', operator.get("/admin").data)
        self.assertEqual(operator.get("/user").status_code, 403)

        for username in ("operator", "missing"):
            result = self.submit(
                operator, "/admin/reset_password", username=username, password=NEW_PASSWORD
            )
            self.assertEqual(result.status_code, 404)
        result = self.submit(
            operator, "/admin/reset_password", username="SOME-USER", password=NEW_PASSWORD
        )
        self.assertEqual(result.status_code, 302)
        self.assertEqual(result.location, "/admin/reset_password")
        self.assertIn(b"Password reset for", operator.get(result.location).data)
        self.assertEqual(self.client.get("/user").location, "/login")

        client = create_app(self.config).test_client()
        old_login = self.submit(client, "/login", username="Some-User", password=USER_PASSWORD)
        self.assertEqual(old_login.status_code, 401)
        new_login = self.submit(client, "/login", username="Some-User", password=NEW_PASSWORD)
        self.assertEqual(new_login.location, "/user")

    def test_invalid_registration_and_privilege_fields(self):
        response = self.submit(self.client, "/create_user", username="bad name", password=USER_PASSWORD)
        self.assertEqual(response.status_code, 400)
        response = self.submit(self.client, "/create_user", username="valid", password="short")
        self.assertEqual(response.status_code, 400)
        response = self.submit(
            self.client, "/create_user", username="valid", password=USER_PASSWORD, role="admin"
        )
        self.assertEqual(response.location, "/login")
        denied = self.submit(self.client, "/admin_login", username="valid", password=USER_PASSWORD)
        self.assertEqual(denied.status_code, 401)


if __name__ == "__main__":
    unittest.main()

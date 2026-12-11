import os
import re
import tempfile
import unittest

from app import User, create_app, db


def extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match, "CSRF token not found in form HTML"
    return match.group(1)


class AccountPortalTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_persistent.db")
        self.db_uri = f"sqlite:///{self.db_path.replace(os.sep, '/')}"
        self.app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": self.db_uri,
                "SECRET_KEY": "test-secret-key",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()
        self.tmp_dir.cleanup()

    def test_persistent_database_file_created_and_admin_seeded(self):
        self.assertTrue(os.path.exists(self.db_path))
        with self.app.app_context():
            admin = User.query.filter_by(username="admin", role="admin").first()
            self.assertIsNotNone(admin)
            self.assertNotEqual(admin.password_hash, "Admin123!")
            self.assertTrue(admin.check_password("Admin123!"))

    def test_full_user_lifecycle_and_persistence_across_restarts(self):
        # 1. Visit create_user and register a new user
        res = self.client.get("/create_user")
        self.assertEqual(res.status_code, 200)
        token = extract_csrf(res.get_data(as_text=True))

        res = self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "alice_1",
                "password": "Password123!",
            },
            follow_redirects=False,
        )
        self.assertEqual(res.status_code, 302)
        self.assertIn("/login", res.headers["Location"])

        # Duplicate username rejected (case-insensitive)
        res = self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "Alice_1",
                "password": "Password123!",
            },
        )
        self.assertEqual(res.status_code, 409)

        # 2. User login -> redirected to /user
        res = self.client.get("/login")
        login_token = extract_csrf(res.get_data(as_text=True))
        res = self.client.post(
            "/login",
            data={
                "csrf_token": login_token,
                "username": "alice_1",
                "password": "Password123!",
            },
            follow_redirects=False,
        )
        self.assertEqual(res.status_code, 302)
        self.assertIn("/user", res.headers["Location"])

        res = self.client.get("/user")
        self.assertEqual(res.status_code, 200)
        self.assertIn("Welcome alice_1", res.get_data(as_text=True))

        # 3. Regular user cannot access /admin or /admin/reset_password
        self.assertEqual(self.client.get("/admin").status_code, 403)
        self.assertEqual(self.client.get("/admin/reset_password").status_code, 403)

        # 4. Simulate application restart against the same SQLite file
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()

        restarted_app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": self.db_uri,
                "SECRET_KEY": "test-secret-key",
            }
        )
        client2 = restarted_app.test_client()
        res = client2.get("/login")
        token2 = extract_csrf(res.get_data(as_text=True))
        res = client2.post(
            "/login",
            data={
                "csrf_token": token2,
                "username": "alice_1",
                "password": "Password123!",
            },
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn("Welcome alice_1", res.get_data(as_text=True))

        with restarted_app.app_context():
            db.session.remove()
            db.engine.dispose()

    def test_admin_login_and_password_reset_flow(self):
        # Create user bob
        res = self.client.get("/create_user")
        token = extract_csrf(res.get_data(as_text=True))
        self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "bob", "password": "OldPassword1!"},
        )

        # Unauthenticated access to /admin and /admin/reset_password redirects to /admin_login
        res = self.client.get("/admin", follow_redirects=False)
        self.assertEqual(res.status_code, 302)
        self.assertIn("/admin_login", res.headers["Location"])

        res = self.client.get("/admin/reset_password", follow_redirects=False)
        self.assertEqual(res.status_code, 302)
        self.assertIn("/admin_login", res.headers["Location"])

        # Regular user cannot log in at /admin_login
        res = self.client.get("/admin_login")
        admin_token = extract_csrf(res.get_data(as_text=True))
        res = self.client.post(
            "/admin_login",
            data={"csrf_token": admin_token, "username": "bob", "password": "OldPassword1!"},
        )
        self.assertEqual(res.status_code, 401)

        # Admin logs in at /admin_login -> redirected to /admin
        res = self.client.post(
            "/admin_login",
            data={"csrf_token": admin_token, "username": "admin", "password": "Admin123!"},
            follow_redirects=False,
        )
        self.assertEqual(res.status_code, 302)
        self.assertIn("/admin", res.headers["Location"])

        res = self.client.get("/admin")
        self.assertEqual(res.status_code, 200)
        body = res.get_data(as_text=True)
        self.assertIn("/admin/reset_password", body)
        self.assertIn("bob", body)

        # Admin resets bob's password
        res = self.client.get("/admin/reset_password")
        self.assertEqual(res.status_code, 200)
        reset_token = extract_csrf(res.get_data(as_text=True))

        res = self.client.post(
            "/admin/reset_password",
            data={
                "csrf_token": reset_token,
                "username": "bob",
                "password": "NewPassword99!",
            },
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn("has been reset successfully", res.get_data(as_text=True))

        # Logout admin
        res = self.client.post("/logout", data={"csrf_token": reset_token}, follow_redirects=False)
        self.assertEqual(res.status_code, 302)

        # Bob cannot log in with old password, CAN log in with new password
        res = self.client.get("/login")
        login_token = extract_csrf(res.get_data(as_text=True))
        res = self.client.post(
            "/login",
            data={"csrf_token": login_token, "username": "bob", "password": "OldPassword1!"},
        )
        self.assertEqual(res.status_code, 401)

        res = self.client.post(
            "/login",
            data={"csrf_token": login_token, "username": "bob", "password": "NewPassword99!"},
            follow_redirects=False,
        )
        self.assertEqual(res.status_code, 302)
        self.assertIn("/user", res.headers["Location"])

    def test_csrf_protection_enforced(self):
        res = self.client.post(
            "/create_user",
            data={"username": "nocsrf", "password": "Password123!"},
        )
        self.assertEqual(res.status_code, 400)


if __name__ == "__main__":
    unittest.main()

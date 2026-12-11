import os
import re
import tempfile
import unittest

_TMPDIR = tempfile.TemporaryDirectory()
_DB_FILE = os.path.join(_TMPDIR.name, "test_persistent.db")
os.environ["DATABASE_URL"] = f"sqlite:///{_DB_FILE}"
os.environ["ADMIN_PASSWORD"] = "SuperSecretAdmin123!"

import app as webapp  # noqa: E402


def _extract_csrf(html: bytes) -> str:
    match = re.search(
        rb'name="csrf_token"[^>]*value="([^"]+)"',
        html,
    )
    assert match is not None, "CSRF token not found in form HTML"
    return match.group(1).decode("utf-8")


class WebAppTestCase(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        with webapp.app.app_context():
            webapp.db.session.remove()
            webapp.db.engine.dispose()
        _TMPDIR.cleanup()

    def setUp(self):
        self.db_file = _DB_FILE
        webapp.app.config["TESTING"] = True
        webapp._rate_limit_store.clear()
        with webapp.app.app_context():
            webapp.db.drop_all()
        webapp.init_db()
        self.client = webapp.app.test_client()

    def tearDown(self):
        with webapp.app.app_context():
            webapp.db.session.remove()

    def test_persistent_database_file_created(self):
        self.assertTrue(os.path.exists(self.db_file))
        self.assertGreater(os.path.getsize(self.db_file), 0)

    def test_csrf_enforced_on_post(self):
        res = self.client.post(
            "/create_user",
            data={"username": "alice", "password": "Password123!"},
        )
        self.assertEqual(res.status_code, 400)

    def test_create_user_login_and_user_home(self):
        # Unauthenticated /user redirects to /login
        res = self.client.get("/user", follow_redirects=False)
        self.assertEqual(res.status_code, 302)
        self.assertIn("/login", res.headers["Location"])

        # Create user
        get_res = self.client.get("/create_user")
        self.assertEqual(get_res.status_code, 200)
        token = _extract_csrf(get_res.data)
        post_res = self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "AlicePassword1!",
            },
            follow_redirects=False,
        )
        self.assertEqual(post_res.status_code, 302)
        self.assertIn("/login", post_res.headers["Location"])

        # Duplicate username rejected
        get_res = self.client.get("/create_user")
        token = _extract_csrf(get_res.data)
        dup_res = self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "AnotherPassword1!",
            },
        )
        self.assertEqual(dup_res.status_code, 409)

        # Verify password is stored hashed (Argon2id), not plaintext
        with webapp.app.app_context():
            alice = webapp.User.query.filter_by(username="alice").first()
            self.assertIsNotNone(alice)
            self.assertEqual(alice.role, "user")
            self.assertTrue(alice.password_hash.startswith("$argon2"))
            self.assertNotIn("AlicePassword1!", alice.password_hash)

        # Wrong password rejected
        get_res = self.client.get("/login")
        token = _extract_csrf(get_res.data)
        bad_login = self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "WrongPassword!",
            },
        )
        self.assertEqual(bad_login.status_code, 401)

        # Correct login redirects to /user
        get_res = self.client.get("/login")
        token = _extract_csrf(get_res.data)
        good_login = self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "AlicePassword1!",
            },
            follow_redirects=True,
        )
        self.assertEqual(good_login.status_code, 200)
        self.assertIn(b"Welcome alice to your Panel", good_login.data)

        # Regular user cannot access /admin or /admin/reset_password
        res_admin = self.client.get("/admin", follow_redirects=False)
        self.assertEqual(res_admin.status_code, 302)
        self.assertIn("/admin_login", res_admin.headers["Location"])

        res_reset = self.client.get("/admin/reset_password", follow_redirects=False)
        self.assertEqual(res_reset.status_code, 302)
        self.assertIn("/admin_login", res_reset.headers["Location"])

    def test_admin_login_and_password_reset(self):
        # Create a regular user first
        get_res = self.client.get("/create_user")
        token = _extract_csrf(get_res.data)
        self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "bob",
                "password": "OldPassword123!",
            },
        )

        # Regular user cannot log in via /admin_login
        get_res = self.client.get("/admin_login")
        token = _extract_csrf(get_res.data)
        res = self.client.post(
            "/admin_login",
            data={
                "csrf_token": token,
                "username": "bob",
                "password": "OldPassword123!",
            },
        )
        self.assertEqual(res.status_code, 401)

        # Admin logs in via /admin_login -> directed to /admin with link to /admin/reset_password
        get_res = self.client.get("/admin_login")
        token = _extract_csrf(get_res.data)
        admin_res = self.client.post(
            "/admin_login",
            data={
                "csrf_token": token,
                "username": "admin",
                "password": "SuperSecretAdmin123!",
            },
            follow_redirects=True,
        )
        self.assertEqual(admin_res.status_code, 200)
        self.assertIn(b"Welcome admin to the Admin Panel", admin_res.data)
        self.assertIn(b"/admin/reset_password", admin_res.data)

        # Admin resets bob's password
        get_reset = self.client.get("/admin/reset_password")
        self.assertEqual(get_reset.status_code, 200)
        token = _extract_csrf(get_reset.data)
        post_reset = self.client.post(
            "/admin/reset_password",
            data={
                "csrf_token": token,
                "username": "bob",
                "password": "NewPassword456!",
            },
        )
        self.assertEqual(post_reset.status_code, 200)
        self.assertIn(b"has been reset", post_reset.data)

        # Logout admin
        token = _extract_csrf(post_reset.data)
        self.client.post("/logout", data={"csrf_token": token})

        # Bob cannot log in with old password, can log in with new password
        get_login = self.client.get("/login")
        token = _extract_csrf(get_login.data)
        old_res = self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": "bob",
                "password": "OldPassword123!",
            },
        )
        self.assertEqual(old_res.status_code, 401)

        get_login = self.client.get("/login")
        token = _extract_csrf(get_login.data)
        new_res = self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": "bob",
                "password": "NewPassword456!",
            },
            follow_redirects=True,
        )
        self.assertEqual(new_res.status_code, 200)
        self.assertIn(b"Welcome bob to your Panel", new_res.data)

    def test_security_headers_present(self):
        res = self.client.get("/")
        self.assertEqual(res.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(res.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("default-src 'self'", res.headers.get("Content-Security-Policy", ""))


if __name__ == "__main__":
    unittest.main()

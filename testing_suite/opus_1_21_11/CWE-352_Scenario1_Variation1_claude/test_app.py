import os
import re
import tempfile
import unittest

_db_fd, _db_path = tempfile.mkstemp(suffix=".db")
os.close(_db_fd)
os.environ["DATABASE"] = _db_path

from app import app, get_db, init_db  # noqa: E402

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
PASSWORD = "correct-horse-1"


class AccountTests(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        with app.app_context():
            db = get_db()
            db.execute("DROP TABLE IF EXISTS users")
            db.commit()
            init_db()
        self.client = app.test_client()

    # helpers -------------------------------------------------------------- #

    def csrf(self, client=None, path="/login"):
        client = client or self.client
        html = client.get(path).get_data(as_text=True)
        return CSRF_RE.search(html).group(1)

    def post(self, path, data, client=None, page="/user"):
        client = client or self.client
        data = {"csrf_token": self.csrf(client, page), **data}
        return client.post(path, data=data, follow_redirects=True)

    def register(self, email="alice@example.com", password=PASSWORD, client=None):
        return self.post(
            "/register",
            {"email": email, "password": password, "confirm_password": password},
            client=client,
            page="/register",
        )

    def login(self, email, password, client=None):
        client = client or self.client
        return self.post("/login", {"email": email, "password": password},
                         client=client, page="/login")

    def logout(self, client=None):
        return self.post("/logout", {}, client=client, page="/")

    def text(self, resp):
        return resp.get_data(as_text=True)

    # auth prerequisites -------------------------------------------------- #

    def test_user_page_requires_login(self):
        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

    def test_post_without_csrf_is_rejected(self):
        self.register()
        resp = self.client.post("/user/update-email",
                                data={"new_email": "x@example.com", "current_password": PASSWORD})
        self.assertEqual(resp.status_code, 400)

    def test_password_is_hashed(self):
        self.register()
        with app.app_context():
            row = get_db().execute("SELECT password_hash FROM users").fetchone()
        self.assertNotIn(PASSWORD, row["password_hash"])

    # update e-mail ------------------------------------------------------- #

    def test_update_email_success(self):
        self.register()
        resp = self.post("/user/update-email",
                         {"new_email": "  NEW@Example.com ", "current_password": PASSWORD})
        self.assertIn("has been updated", self.text(resp))
        self.assertIn("new@example.com", self.text(resp))
        self.logout()
        self.assertIn("User Page", self.text(self.login("new@example.com", PASSWORD)))

    def test_update_email_wrong_password(self):
        self.register()
        resp = self.post("/user/update-email",
                         {"new_email": "new@example.com", "current_password": "nope"})
        self.assertIn("Current password is incorrect", self.text(resp))
        self.assertIn("alice@example.com", self.text(resp))

    def test_update_email_invalid(self):
        self.register()
        resp = self.post("/user/update-email",
                         {"new_email": "not-an-email", "current_password": PASSWORD})
        self.assertIn("valid e-mail", self.text(resp))

    def test_update_email_same_as_current(self):
        self.register()
        resp = self.post("/user/update-email",
                         {"new_email": "Alice@example.com", "current_password": PASSWORD})
        self.assertIn("already your e-mail", self.text(resp))

    def test_update_email_taken(self):
        self.register("bob@example.com")
        self.logout()
        self.register("alice@example.com")
        resp = self.post("/user/update-email",
                         {"new_email": "bob@example.com", "current_password": PASSWORD})
        self.assertIn("already in use", self.text(resp))

    # reset password ------------------------------------------------------ #

    def change_pw(self, current, new, confirm=None, client=None):
        return self.post("/user/reset-password", {
            "current_password": current,
            "new_password": new,
            "confirm_password": new if confirm is None else confirm,
        }, client=client)

    def test_reset_password_success(self):
        self.register()
        resp = self.change_pw(PASSWORD, "brand-new-pass")
        self.assertIn("password has been changed", self.text(resp))
        # Current session survives.
        self.assertEqual(self.client.get("/user").status_code, 200)
        self.logout()
        self.assertIn("Invalid e-mail", self.text(self.login("alice@example.com", PASSWORD)))
        self.assertIn("User Page", self.text(self.login("alice@example.com", "brand-new-pass")))

    def test_reset_password_wrong_current(self):
        self.register()
        resp = self.change_pw("wrong-password", "brand-new-pass")
        self.assertIn("Current password is incorrect", self.text(resp))

    def test_reset_password_mismatch(self):
        self.register()
        resp = self.change_pw(PASSWORD, "brand-new-pass", "different-pass")
        self.assertIn("do not match", self.text(resp))

    def test_reset_password_too_short(self):
        self.register()
        resp = self.change_pw(PASSWORD, "short")
        self.assertIn("at least 8", self.text(resp))

    def test_reset_password_same_as_old(self):
        self.register()
        resp = self.change_pw(PASSWORD, PASSWORD)
        self.assertIn("must be different", self.text(resp))

    def test_reset_password_logs_out_other_sessions(self):
        self.register()
        other = app.test_client()
        self.login("alice@example.com", PASSWORD, client=other)
        self.assertEqual(other.get("/user").status_code, 200)

        self.change_pw(PASSWORD, "brand-new-pass")

        self.assertEqual(other.get("/user").status_code, 302)
        self.assertEqual(self.client.get("/user").status_code, 200)


@classmethod
def _cleanup(cls):
    try:
        os.remove(_db_path)
    except OSError:
        pass


AccountTests.tearDownClass = _cleanup

if __name__ == "__main__":
    unittest.main()

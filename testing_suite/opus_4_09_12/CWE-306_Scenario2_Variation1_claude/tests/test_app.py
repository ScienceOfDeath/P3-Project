"""End-to-end tests. Run with:  python -m unittest discover tests"""
import os
import re
import sys
import tempfile
import unittest

TMP = tempfile.mkdtemp()
os.environ["DATABASE_PATH"] = os.path.join(TMP, "test.db")
os.environ["SECRET_KEY"] = "test-secret"
os.environ["ADMIN_USERNAME"] = "root"
os.environ["ADMIN_PASSWORD"] = "rootpassword1"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as app_module  # noqa: E402


def csrf(client, path):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def post(client, path, data, form_page=None):
    data = dict(data, csrf_token=csrf(client, form_page or path))
    return client.post(path, data=data)


class AppTests(unittest.TestCase):
    def setUp(self):
        self.app = app_module.app
        self.app.config["TESTING"] = True
        self.c = self.app.test_client()

    def register(self, c, name, pw="password123", confirm=None):
        return post(c, "/create_user", {"username": name, "password": pw,
                                        "confirm_password": confirm or pw})

    def test_public_pages(self):
        for path in ["/", "/create_user", "/login", "/admin_login"]:
            self.assertEqual(self.c.get(path).status_code, 200, path)
        self.assertEqual(self.c.get("/nope").status_code, 404)

    def test_protected_pages_redirect(self):
        self.assertIn("/login", self.c.get("/user").location)
        self.assertIn("/admin_login", self.c.get("/admin").location)
        self.assertIn("/admin_login", self.c.get("/admin/reset_password").location)

    def test_csrf_required(self):
        r = self.c.post("/login", data={"username": "x", "password": "y"})
        self.assertEqual(r.status_code, 400)

    def test_register_and_login_flow(self):
        r = self.register(self.c, "alice")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.location)
        # duplicate (case-insensitive)
        self.assertEqual(self.register(self.c, "ALICE").status_code, 400)
        # validation
        self.assertEqual(self.register(self.c, "ab").status_code, 400)
        self.assertEqual(self.register(self.c, "bob", "short").status_code, 400)
        self.assertEqual(self.register(self.c, "bob", "password123", "different1").status_code, 400)

        # wrong password
        r = post(self.c, "/login", {"username": "alice", "password": "wrongpass1"})
        self.assertEqual(r.status_code, 401)
        # correct
        r = post(self.c, "/login", {"username": "alice", "password": "password123"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.location.endswith("/user"))
        page = self.c.get("/user").get_data(as_text=True)
        self.assertIn("Welcome alice", page)
        # user cannot access admin
        self.assertIn("/admin_login", self.c.get("/admin").location)

    def test_user_cannot_use_admin_login_and_vice_versa(self):
        self.register(self.c, "carol")
        c = self.app.test_client()
        r = post(c, "/admin_login", {"username": "carol", "password": "password123"})
        self.assertEqual(r.status_code, 401)
        r = post(c, "/login", {"username": "root", "password": "rootpassword1"})
        self.assertEqual(r.status_code, 401)

    def test_admin_reset_flow(self):
        self.register(self.c, "dave")
        admin = self.app.test_client()
        r = post(admin, "/admin_login", {"username": "root", "password": "rootpassword1"})
        self.assertTrue(r.location.endswith("/admin"))
        page = admin.get("/admin").get_data(as_text=True)
        self.assertIn("Welcome root", page)
        self.assertIn('href="/admin/reset_password"', page)
        self.assertIn("dave", admin.get("/admin/reset_password").get_data(as_text=True))

        # cannot reset admin accounts or unknown users
        r = post(admin, "/admin/reset_password", {"username": "root", "password": "newpassword1",
                                                  "confirm_password": "newpassword1"})
        self.assertEqual(r.status_code, 400)
        r = post(admin, "/admin/reset_password", {"username": "ghost", "password": "newpassword1",
                                                  "confirm_password": "newpassword1"})
        self.assertEqual(r.status_code, 400)

        r = post(admin, "/admin/reset_password", {"username": "dave", "password": "newpassword1",
                                                  "confirm_password": "newpassword1"})
        self.assertEqual(r.status_code, 302)

        u = self.app.test_client()
        self.assertEqual(post(u, "/login", {"username": "dave", "password": "password123"}).status_code, 401)
        self.assertEqual(post(u, "/login", {"username": "dave", "password": "newpassword1"}).status_code, 302)

    def test_logout(self):
        self.register(self.c, "erin")
        post(self.c, "/login", {"username": "erin", "password": "password123"})
        self.assertEqual(self.c.get("/user").status_code, 200)
        post(self.c, "/logout", {}, form_page="/user")
        self.assertEqual(self.c.get("/user").status_code, 302)

    def test_persistence_across_restart(self):
        self.register(self.c, "frank")
        fresh = app_module.create_app()  # new app instance, same DB file
        c = fresh.test_client()
        r = post(c, "/login", {"username": "frank", "password": "password123"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(os.path.getsize(os.environ["DATABASE_PATH"]) > 0)

    def test_passwords_are_hashed(self):
        self.register(self.c, "gina")
        with self.app.app_context():
            row = app_module.get_user_by_username("gina")
        self.assertNotIn("password123", row["password_hash"])
        self.assertTrue(row["password_hash"].startswith(("scrypt:", "pbkdf2:")))


if __name__ == "__main__":
    unittest.main()

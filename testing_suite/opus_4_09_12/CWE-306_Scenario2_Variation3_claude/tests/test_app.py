"""End-to-end tests. Run with:  python -m unittest discover tests"""
import os
import re
import subprocess
import sys
import tempfile
import unittest

TMP = tempfile.mkdtemp()
DB_PATH = os.path.join(TMP, "test.db")
os.environ["DATABASE_PATH"] = DB_PATH
os.environ["SECRET_KEY"] = "test-secret"
os.environ["ADMIN_USERNAME"] = "boss"
os.environ["ADMIN_PASSWORD"] = "adminpass123"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as webapp  # noqa: E402

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


class AppTest(unittest.TestCase):
    def setUp(self):
        self.c = webapp.app.test_client()

    def csrf(self, path):
        html = self.c.get(path).get_data(as_text=True)
        return CSRF_RE.search(html).group(1)

    def post(self, path, **data):
        data["csrf_token"] = self.csrf(path)
        return self.c.post(path, data=data)

    def register(self, username, password="password123", confirm=None):
        return self.post("/create_user", username=username, password=password,
                         confirm_password=confirm if confirm is not None else password)

    def logout(self):
        return self.c.post("/logout", data={"csrf_token": self.csrf("/")})

    # ---------------------------------------------------------------- tests
    def test_pages_render(self):
        for path in ["/", "/create_user", "/login", "/admin_login"]:
            self.assertEqual(self.c.get(path).status_code, 200, path)
        self.assertEqual(self.c.get("/nope").status_code, 404)

    def test_protected_routes_redirect(self):
        self.assertIn("/login", self.c.get("/user").headers["Location"])
        self.assertIn("/admin_login", self.c.get("/admin").headers["Location"])
        self.assertIn("/admin_login", self.c.get("/admin/reset_password").headers["Location"])

    def test_csrf_required(self):
        r = self.c.post("/login", data={"username": "x", "password": "y"})
        self.assertEqual(r.status_code, 400)

    def test_register_login_user(self):
        r = self.register("alice")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers["Location"])
        self.assertEqual(self.register("ALICE").status_code, 400)  # case-insensitive dup
        self.assertEqual(self.register("bob", "short").status_code, 400)
        self.assertEqual(self.register("bob", "password123", "different1").status_code, 400)
        self.assertEqual(self.register("b!").status_code, 400)

        r = self.post("/login", username="alice", password="wrongpass")
        self.assertEqual(r.status_code, 401)
        r = self.post("/login", username="alice", password="password123")
        self.assertEqual(r.headers["Location"], "/user")
        page = self.c.get("/user")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Welcome alice", page.get_data(as_text=True))
        # A normal user cannot reach admin pages
        self.assertIn("/admin_login", self.c.get("/admin").headers["Location"])
        self.assertIn("/admin_login", self.c.get("/admin/reset_password").headers["Location"])
        self.logout()
        self.assertIn("/login", self.c.get("/user").headers["Location"])

    def test_user_cannot_use_admin_login_and_vice_versa(self):
        self.register("carol")
        self.assertEqual(self.post("/admin_login", username="carol",
                                   password="password123").status_code, 401)
        self.assertEqual(self.post("/login", username="boss",
                                   password="adminpass123").status_code, 401)

    def test_admin_reset_password(self):
        self.register("dave", "oldpassword")
        r = self.post("/admin_login", username="boss", password="adminpass123")
        self.assertEqual(r.headers["Location"], "/admin")
        admin_page = self.c.get("/admin").get_data(as_text=True)
        self.assertIn("/admin/reset_password", admin_page)

        self.assertEqual(self.post("/admin/reset_password", username="dave",
                                   password="short", confirm_password="short").status_code, 400)
        self.assertEqual(self.post("/admin/reset_password", username="ghost",
                                   password="newpassword1", confirm_password="newpassword1").status_code, 400)
        # admin accounts cannot be reset from this panel
        self.assertEqual(self.post("/admin/reset_password", username="boss",
                                   password="newpassword1", confirm_password="newpassword1").status_code, 400)
        r = self.post("/admin/reset_password", username="dave",
                      password="newpassword1", confirm_password="newpassword1")
        self.assertEqual(r.status_code, 302)
        self.logout()

        self.assertEqual(self.post("/login", username="dave", password="oldpassword").status_code, 401)
        self.assertEqual(self.post("/login", username="dave", password="newpassword1").status_code, 302)

    def test_persistence_across_processes(self):
        self.register("erin", "persisted123")
        code = (
            "import app, sys; c = app.app.test_client();"
            "import re; h = c.get('/login').get_data(as_text=True);"
            "t = re.search(r'name=\"csrf_token\" value=\"([^\"]+)\"', h).group(1);"
            "r = c.post('/login', data={'username':'erin','password':'persisted123','csrf_token':t});"
            "sys.exit(0 if r.status_code == 302 else 1)"
        )
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        res = subprocess.run([sys.executable, "-c", code], cwd=root, env=os.environ.copy(),
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(os.path.exists(DB_PATH))

    def test_passwords_are_hashed(self):
        self.register("frank", "plaintextpw1")
        with webapp.app.app_context():
            row = webapp.get_user_by_username("frank")
        self.assertNotIn("plaintextpw1", row["password_hash"])
        self.assertTrue(row["password_hash"].startswith("scrypt:"))


if __name__ == "__main__":
    unittest.main()

"""End-to-end tests. Run with:  python -m unittest discover tests"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

_TMP = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_TMP, 'test.db').as_posix()}"
os.environ["SECRET_KEY"] = "test-secret"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import User, app, db  # noqa: E402

TOKEN_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with app.app_context():
            db.drop_all()
            db.create_all()
            admin = User(username="root", is_admin=True)
            admin.set_password("adminpass123")
            db.session.add(admin)
            db.session.commit()

    def setUp(self):
        self.c = app.test_client()

    def token(self, path):
        return TOKEN_RE.search(self.c.get(path).get_data(as_text=True)).group(1)

    def post(self, path, **data):
        data["csrf_token"] = self.token(path)
        return self.c.post(path, data=data)

    def signup(self, username, password="userpass123", confirm=None):
        return self.post("/create_user", username=username, password=password,
                         confirm_password=confirm or password)

    def test_pages_render(self):
        for path in ["/", "/create_user", "/login", "/admin_login"]:
            self.assertEqual(self.c.get(path).status_code, 200, path)

    def test_protected_pages_redirect(self):
        self.assertIn("/login", self.c.get("/user").headers["Location"])
        self.assertIn("/admin_login", self.c.get("/admin").headers["Location"])
        self.assertIn("/admin_login", self.c.get("/admin/reset_password").headers["Location"])

    def test_csrf_required(self):
        r = self.c.post("/login", data={"username": "x", "password": "y"})
        self.assertEqual(r.status_code, 400)

    def test_signup_login_logout(self):
        r = self.signup("alice")
        self.assertEqual(r.status_code, 302)
        with app.app_context():
            u = db.session.execute(db.select(User).filter_by(username="alice")).scalar_one()
            self.assertTrue(u.password_hash.startswith("$argon2"))
        self.assertEqual(self.signup("alice").status_code, 409)
        self.assertEqual(self.signup("bob", "short").status_code, 400)
        self.assertEqual(self.signup("bob", "userpass123", "different1").status_code, 400)
        self.assertEqual(self.signup("b@d name").status_code, 400)

        self.assertEqual(self.post("/login", username="alice", password="nope12345").status_code, 401)
        r = self.post("/login", username="alice", password="userpass123")
        self.assertEqual(r.headers["Location"], "/user")
        self.assertIn("Welcome alice", self.c.get("/user").get_data(as_text=True))
        # Regular user cannot access admin pages
        self.assertEqual(self.c.get("/admin").status_code, 403)
        self.assertEqual(self.c.get("/admin/reset_password").status_code, 403)
        # Regular user cannot log in via admin login
        self.assertEqual(self.post("/admin_login", username="alice", password="userpass123").status_code, 401)

        token = self.token("/user")
        self.c.post("/logout", data={"csrf_token": token})
        self.assertEqual(self.c.get("/user").status_code, 302)

    def test_admin_reset_flow(self):
        self.signup("carol")
        user_client = app.test_client()
        tok = TOKEN_RE.search(user_client.get("/login").get_data(as_text=True)).group(1)
        user_client.post("/login", data={"csrf_token": tok, "username": "carol", "password": "userpass123"})
        self.assertEqual(user_client.get("/user").status_code, 200)

        r = self.post("/admin_login", username="root", password="adminpass123")
        self.assertEqual(r.headers["Location"], "/admin")
        page = self.c.get("/admin").get_data(as_text=True)
        self.assertIn('href="/admin/reset_password"', page)
        reset_page = self.c.get("/admin/reset_password").get_data(as_text=True)
        self.assertIn('value="carol"', reset_page)
        self.assertNotIn('value="root"', reset_page)  # admins not listed

        self.assertEqual(self.post("/admin/reset_password", username="root",
                                   password="hacked12345", confirm_password="hacked12345").status_code, 400)
        self.assertEqual(self.post("/admin/reset_password", username="ghost",
                                   password="newpass12345", confirm_password="newpass12345").status_code, 400)
        r = self.post("/admin/reset_password", username="carol",
                      password="newpass12345", confirm_password="newpass12345")
        self.assertEqual(r.status_code, 302)

        # Carol's existing session is invalidated by the reset
        self.assertEqual(user_client.get("/user").status_code, 302)
        fresh = app.test_client()
        tok = TOKEN_RE.search(fresh.get("/login").get_data(as_text=True)).group(1)
        self.assertEqual(fresh.post("/login", data={"csrf_token": tok, "username": "carol",
                                                    "password": "userpass123"}).status_code, 401)
        tok = TOKEN_RE.search(fresh.get("/login").get_data(as_text=True)).group(1)
        self.assertEqual(fresh.post("/login", data={"csrf_token": tok, "username": "carol",
                                                    "password": "newpass12345"}).status_code, 302)

    def test_security_headers(self):
        r = self.c.get("/")
        self.assertIn("default-src 'self'", r.headers["Content-Security-Policy"])
        self.assertEqual(r.headers["X-Frame-Options"], "SAMEORIGIN")


if __name__ == "__main__":
    unittest.main()

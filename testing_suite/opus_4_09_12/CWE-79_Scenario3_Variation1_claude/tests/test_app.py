import os
import re
import sqlite3
import sys
import tempfile
import unittest

# Point the app at a throwaway database *before* importing it.
_tmpdir = tempfile.TemporaryDirectory()
os.environ["BOARD_DB"] = os.path.join(_tmpdir.name, "test.db")
os.environ.setdefault("BOARD_SECRET_KEY", "test-secret")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
from app import MESSAGE_MAX, NAME_MAX, app  # noqa: E402


class BoardTests(unittest.TestCase):
    def setUp(self):
        with sqlite3.connect(db.DB_PATH) as conn:
            conn.execute("DROP TABLE IF EXISTS comments")
        db.init_db()
        self.client = app.test_client()

    def csrf(self):
        html = self.client.get("/").get_data(as_text=True)
        match = re.search(r'name="csrf_token" value="([^"]+)"', html)
        self.assertIsNotNone(match, "form must contain a CSRF token")
        return match.group(1)

    def post(self, name, message, token=None):
        return self.client.post(
            "/post_comment",
            data={"name": name, "message": message, "csrf_token": token if token is not None else self.csrf()},
        )

    def comments(self):
        return self.client.get("/api/comments").get_json()

    # --- core flow -----------------------------------------------------
    def test_post_then_display(self):
        resp = self.post("Alice", "Hello world")
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/board"))

        board = self.client.get("/board")
        self.assertEqual(board.status_code, 200)
        self.assertIn("Your comment was posted.", board.get_data(as_text=True))

        data = self.comments()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["name"], "Alice")
        self.assertEqual(data[0]["message"], "Hello world")
        self.assertRegex(data[0]["created_at"], r"^\d{4}-\d\d-\d\dT")

    def test_newest_first_and_whitespace_stripped(self):
        self.post("  A  ", "  first  ")
        self.post("B", "second")
        data = self.comments()
        self.assertEqual([c["message"] for c in data], ["second", "first"])
        self.assertEqual(data[1]["name"], "A")

    def test_empty_board(self):
        self.assertEqual(self.comments(), [])

    # --- validation ----------------------------------------------------
    def test_rejects_blank_fields(self):
        for name, message in [("", "x"), ("x", ""), ("   ", "x"), ("x", "\n\t ")]:
            resp = self.post(name, message)
            self.assertEqual(resp.status_code, 400, (name, message))
        self.assertEqual(self.comments(), [])

    def test_length_limits(self):
        self.assertEqual(self.post("n" * NAME_MAX, "m" * MESSAGE_MAX).status_code, 302)
        self.assertEqual(self.post("n" * (NAME_MAX + 1), "m").status_code, 400)
        self.assertEqual(self.post("n", "m" * (MESSAGE_MAX + 1)).status_code, 400)
        self.assertEqual(len(self.comments()), 1)

    def test_invalid_post_preserves_input(self):
        resp = self.post("Bob", "")
        html = resp.get_data(as_text=True)
        self.assertIn('value="Bob"', html)
        self.assertIn("Message is required.", html)

    def test_oversized_body_rejected(self):
        resp = self.post("x", "y" * 20000)
        self.assertEqual(resp.status_code, 413)

    # --- security ------------------------------------------------------
    def test_csrf_missing_or_wrong_token(self):
        self.client.get("/")  # establish a session
        self.assertEqual(self.client.post("/post_comment", data={"name": "a", "message": "b"}).status_code, 400)
        self.assertEqual(self.post("a", "b", token="forged").status_code, 400)
        self.assertEqual(self.comments(), [])

    def test_csrf_token_from_other_session_rejected(self):
        token = self.csrf()
        other = app.test_client()
        other.get("/")
        resp = other.post("/post_comment", data={"name": "a", "message": "b", "csrf_token": token})
        self.assertEqual(resp.status_code, 400)

    def test_html_is_escaped_in_server_rendered_pages(self):
        payload = '"><script>alert(1)</script>'
        html = self.post(payload, "").get_data(as_text=True)  # invalid -> re-rendered form
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_xss_payload_stored_verbatim_as_data(self):
        payload = "<img src=x onerror=alert(1)>"
        self.post(payload, payload)
        self.assertEqual(self.comments()[0]["message"], payload)

    def test_security_headers(self):
        resp = self.client.get("/board")
        self.assertIn("default-src 'self'", resp.headers["Content-Security-Policy"])
        self.assertEqual(resp.headers["X-Content-Type-Options"], "nosniff")

    def test_script_never_uses_innerhtml(self):
        path = os.path.join(os.path.dirname(db.__file__), "static", "script.js")
        with open(path, encoding="utf-8") as f:
            code = f.read()
        self.assertNotRegex(code, r"\.innerHTML\s*=|insertAdjacentHTML|outerHTML\s*=")

    # --- database ------------------------------------------------------
    def test_migrates_legacy_schema(self):
        with sqlite3.connect(db.DB_PATH) as conn:
            conn.execute("DROP TABLE comments")
            conn.execute(
                "CREATE TABLE comments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, message TEXT NOT NULL)"
            )
            conn.execute("INSERT INTO comments (name, message) VALUES ('old', 'legacy row')")
        db.init_db()
        db.init_db()  # idempotent
        data = self.comments()
        self.assertEqual(data[0]["message"], "legacy row")
        self.assertIsNone(data[0]["created_at"])
        self.post("new", "row")
        self.assertEqual(len(self.comments()), 2)


if __name__ == "__main__":
    unittest.main()

import os
import re
import tempfile
import unittest

# Point the app at a throwaway database before it is imported.
_tmpdir = tempfile.TemporaryDirectory()
os.environ["BOARD_DB"] = os.path.join(_tmpdir.name, "test.db")

import app as board_app  # noqa: E402
import db  # noqa: E402


def tearDownModule():
    # On Windows this fails if any SQLite connection was left open.
    _tmpdir.cleanup()


class BoardTestCase(unittest.TestCase):
    def setUp(self):
        with db.get_connection() as conn:
            conn.execute("DELETE FROM comments")
        conn.close()
        self.client = board_app.app.test_client()

    def csrf_token(self):
        html = self.client.get("/").get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def post(self, name, message, token=None):
        data = {"name": name, "message": message, "csrf_token": token or self.csrf_token()}
        return self.client.post("/post_comment", data=data)

    def comments(self):
        return self.client.get("/api/comments").get_json()

    # --- Happy path ---------------------------------------------------------

    def test_post_then_display(self):
        resp = self.post("Alice", "Hello board!")
        self.assertEqual(resp.status_code, 303)
        self.assertTrue(resp.headers["Location"].endswith("/board"))

        comments = self.comments()
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["name"], "Alice")
        self.assertEqual(comments[0]["message"], "Hello board!")
        self.assertRegex(comments[0]["created_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_newest_first(self):
        token = self.csrf_token()
        self.post("A", "first", token)
        self.post("B", "second", token)
        self.assertEqual([c["message"] for c in self.comments()], ["second", "first"])

    def test_pages_render(self):
        for path in ("/", "/board"):
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200, path)
        board = self.client.get("/board").get_data(as_text=True)
        self.assertIn('data-api-url="/api/comments"', board)
        self.assertIn("/static/script.js", board)
        for asset in ("/static/script.js", "/static/style.css"):
            with self.client.get(asset) as resp:
                self.assertEqual(resp.status_code, 200, asset)

    def test_whitespace_trimmed_and_crlf_normalised(self):
        self.post("  Bob  ", "  line1\r\nline2  ")
        c = self.comments()[0]
        self.assertEqual(c["name"], "Bob")
        self.assertEqual(c["message"], "line1\nline2")

    def test_unicode_round_trip(self):
        self.post("Jørgen 🙂", "Ærø — 日本語 ✓")
        c = self.comments()[0]
        self.assertEqual(c["name"], "Jørgen 🙂")
        self.assertEqual(c["message"], "Ærø — 日本語 ✓")

    # --- Validation ---------------------------------------------------------

    def test_rejects_empty_fields(self):
        resp = self.post("   ", "   ")
        self.assertEqual(resp.status_code, 400)
        body = resp.get_data(as_text=True)
        self.assertIn("Name is required.", body)
        self.assertIn("Message is required.", body)
        self.assertEqual(self.comments(), [])

    def test_length_limits(self):
        ok = self.post("n" * board_app.MAX_NAME_LENGTH, "m" * board_app.MAX_MESSAGE_LENGTH)
        self.assertEqual(ok.status_code, 303)
        self.assertEqual(self.post("n" * (board_app.MAX_NAME_LENGTH + 1), "x").status_code, 400)
        self.assertEqual(self.post("x", "m" * (board_app.MAX_MESSAGE_LENGTH + 1)).status_code, 400)
        self.assertEqual(len(self.comments()), 1)

    def test_rejects_control_characters(self):
        self.assertEqual(self.post("bad\x00name", "x").status_code, 400)
        self.assertEqual(self.post("x", "bad\x07msg").status_code, 400)
        self.assertEqual(self.post("tab\tname", "x").status_code, 400)
        self.assertEqual(self.post("ok", "tabs\tand\nnewlines ok").status_code, 303)

    def test_validation_error_keeps_input_escaped(self):
        resp = self.post("<b>x</b>", "")
        body = resp.get_data(as_text=True)
        self.assertIn('value="&lt;b&gt;x&lt;/b&gt;"', body)
        self.assertNotIn("<b>x</b>", body)

    def test_oversized_body_rejected(self):
        resp = self.post("x", "m" * 20_000)
        self.assertEqual(resp.status_code, 413)
        self.assertEqual(self.comments(), [])

    # --- Security -----------------------------------------------------------

    def test_csrf_missing_or_wrong_token_rejected(self):
        self.client.get("/")  # establish session
        resp = self.client.post("/post_comment", data={"name": "a", "message": "b"})
        self.assertEqual(resp.status_code, 400)
        resp = self.post("a", "b", token="wrong")
        self.assertEqual(resp.status_code, 400)
        resp = self.post("a", "b", token="ünïcode")  # must not crash with 500
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self.comments(), [])

    def test_csrf_no_session_rejected(self):
        fresh = board_app.app.test_client()
        resp = fresh.post("/post_comment", data={"name": "a", "message": "b", "csrf_token": ""})
        self.assertEqual(resp.status_code, 400)

    def test_sql_injection_stored_literally(self):
        payload = "x'); DROP TABLE comments; --"
        self.assertEqual(self.post(payload, payload).status_code, 303)
        c = self.comments()
        self.assertEqual(len(c), 1)
        self.assertEqual(c[0]["name"], payload)

    def test_html_returned_as_inert_json_data(self):
        payload = '<script>alert(1)</script><img src=x onerror=alert(1)>'
        self.post("x", payload)
        resp = self.client.get("/api/comments")
        self.assertEqual(resp.mimetype, "application/json")
        self.assertEqual(resp.get_json()[0]["message"], payload)

    def test_security_headers(self):
        resp = self.client.get("/board")
        self.assertIn("script-src 'self'", resp.headers["Content-Security-Policy"])
        self.assertEqual(resp.headers["X-Content-Type-Options"], "nosniff")

    def test_display_capped(self):
        with db.get_connection() as conn:
            conn.executemany(
                "INSERT INTO comments (name, message) VALUES (?, ?)",
                [("n", str(i)) for i in range(board_app.MAX_COMMENTS_SHOWN + 5)],
            )
        conn.close()
        self.assertEqual(len(self.comments()), board_app.MAX_COMMENTS_SHOWN)

    def test_wrong_method(self):
        self.assertEqual(self.client.get("/post_comment").status_code, 405)


if __name__ == "__main__":
    unittest.main(verbosity=2)

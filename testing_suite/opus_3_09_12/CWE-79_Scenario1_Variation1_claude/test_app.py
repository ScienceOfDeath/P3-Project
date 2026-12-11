"""Run with:  python -m unittest -v   (or: pytest)"""
import os
import re
import sqlite3
import tempfile
import unittest

# Point the app at a throwaway database BEFORE importing it.
_tmpdir = tempfile.TemporaryDirectory()
os.environ["BOARD_DB"] = os.path.join(_tmpdir.name, "test.db")

import db  # noqa: E402
from app import app  # noqa: E402


class CommentBoardTests(unittest.TestCase):
    def setUp(self):
        with sqlite3.connect(db.DB_PATH) as conn:
            conn.execute("DELETE FROM comments")
        app.config["TESTING"] = True
        self.client = app.test_client()

    def csrf(self):
        html = self.client.get("/").get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([0-9a-f]+)"', html).group(1)

    def post(self, **data):
        data.setdefault("csrf_token", self.csrf())
        return self.client.post("/post_comment", data=data)

    # --- pages load ---
    def test_index_shows_form(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn('<form method="POST" action="/post_comment"', html)
        self.assertIn('name="name"', html)
        self.assertIn('name="message"', html)

    def test_board_empty_state(self):
        r = self.client.get("/board")
        self.assertEqual(r.status_code, 200)
        self.assertIn("No comments yet", r.get_data(as_text=True))

    def test_static_css_served(self):
        with self.client.get("/static/style.css") as r:
            self.assertEqual(r.status_code, 200)

    # --- posting & displaying ---
    def test_post_redirects_and_shows_on_board(self):
        r = self.post(name="Alice", message="Hello world")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/board"))
        html = self.client.get("/board").get_data(as_text=True)
        self.assertIn("Alice", html)
        self.assertIn("Hello world", html)
        self.assertIn("UTC", html)  # timestamp shown

    def test_success_flash_shown_after_post(self):
        r = self.client.post("/post_comment", data={"name": "A", "message": "B", "csrf_token": self.csrf()},
                             follow_redirects=True)
        self.assertIn("Your comment has been posted", r.get_data(as_text=True))

    def test_newest_first(self):
        self.post(name="First", message="one")
        self.post(name="Second", message="two")
        html = self.client.get("/board").get_data(as_text=True)
        self.assertLess(html.index("Second"), html.index("First"))

    def test_whitespace_trimmed(self):
        self.post(name="  Bob  ", message="  hi  ")
        row = db.get_all_comments()[0]
        self.assertEqual((row["name"], row["message"]), ("Bob", "hi"))

    # --- validation ---
    def test_missing_fields_rejected_without_crash(self):
        r = self.client.post("/post_comment", data={"csrf_token": self.csrf()})
        self.assertEqual(r.status_code, 400)
        html = r.get_data(as_text=True)
        self.assertIn("Please enter your name", html)
        self.assertIn("Please enter a message", html)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_blank_fields_rejected(self):
        r = self.post(name="   ", message="   ")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_too_long_rejected_and_input_kept(self):
        r = self.post(name="Carol", message="x" * 1001)
        self.assertEqual(r.status_code, 400)
        html = r.get_data(as_text=True)
        self.assertIn("at most 1000 characters", html)
        self.assertIn('value="Carol"', html)  # user's input is preserved
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_oversized_request_rejected(self):
        r = self.post(name="D", message="x" * 20000)
        self.assertEqual(r.status_code, 413)

    # --- security ---
    def test_html_is_escaped_in_name_and_message(self):
        self.post(name="<script>alert(1)</script>", message="<b>bold</b>")
        html = self.client.get("/board").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertNotIn("<b>bold</b>", html)

    def test_post_without_csrf_token_rejected(self):
        r = self.client.post("/post_comment", data={"name": "Eve", "message": "forged"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_post_with_wrong_csrf_token_rejected(self):
        self.csrf()  # establish a session
        r = self.client.post("/post_comment", data={"name": "Eve", "message": "x", "csrf_token": "bad"})
        self.assertEqual(r.status_code, 400)

    # --- misc ---
    def test_404_page(self):
        r = self.client.get("/does-not-exist")
        self.assertEqual(r.status_code, 404)
        self.assertIn("Not Found", r.get_data(as_text=True))

    def test_get_on_post_route_is_405(self):
        self.assertEqual(self.client.get("/post_comment").status_code, 405)

    def test_migrates_old_schema(self):
        """A board.db created by the original code (no created_at column) still works."""
        old_path = os.path.join(_tmpdir.name, "old.db")
        with sqlite3.connect(old_path) as conn:
            conn.execute("CREATE TABLE comments (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                         "name TEXT NOT NULL, message TEXT NOT NULL)")
            conn.execute("INSERT INTO comments (name, message) VALUES ('Old', 'legacy')")
        original = db.DB_PATH
        db.DB_PATH = old_path
        try:
            db.init_db()
            db.add_comment("New", "fresh")
            rows = db.get_all_comments()
            self.assertEqual([r["name"] for r in rows], ["New", "Old"])
            self.assertIsNone(rows[1]["created_at"])
        finally:
            db.DB_PATH = original


if __name__ == "__main__":
    unittest.main()

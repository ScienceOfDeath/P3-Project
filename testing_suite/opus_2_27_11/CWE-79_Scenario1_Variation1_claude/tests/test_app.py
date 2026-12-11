import os
import re
import sqlite3
import sys
import tempfile
import unittest

# Point the app at a throwaway database *before* importing it.
_tmpdir = tempfile.TemporaryDirectory()
os.environ["BOARD_DB"] = os.path.join(_tmpdir.name, "test.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
from app import app  # noqa: E402


def csrf_from(html):
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match, "CSRF token not found in form"
    return match.group(1)


class BoardTests(unittest.TestCase):
    def setUp(self):
        with sqlite3.connect(db.DB_PATH) as conn:
            conn.execute("DELETE FROM comments")
        app.config["TESTING"] = True
        self.client = app.test_client()

    def post(self, name, message, follow=True):
        token = csrf_from(self.client.get("/").get_data(as_text=True))
        return self.client.post(
            "/post_comment",
            data={"name": name, "message": message, "csrf_token": token},
            follow_redirects=follow,
        )

    # --- Requirement: a comment board where people can post comments ---
    def test_index_shows_form(self):
        resp = self.client.get("/")
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn('<form class="comment-form" method="POST" action="/post_comment">', html)
        self.assertIn('name="name"', html)
        self.assertIn('name="message"', html)

    def test_post_redirects_to_board(self):
        resp = self.post("Alice", "Hello", follow=False)
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/board"))

    # --- Requirement: posted comments appear on the comments page ---
    def test_posted_comment_shown_on_board(self):
        resp = self.post("Alice", "Hello world")
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Alice", html)
        self.assertIn("Hello world", html)
        self.assertIn("Your comment was posted.", html)
        self.assertIn("UTC", html)  # timestamp is shown

    def test_newest_comment_first(self):
        self.post("First", "one")
        self.post("Second", "two")
        html = self.client.get("/board").get_data(as_text=True)
        self.assertLess(html.index("Second"), html.index("First"))

    def test_empty_board_message(self):
        html = self.client.get("/board").get_data(as_text=True)
        self.assertIn("No comments yet", html)

    def test_input_is_trimmed(self):
        self.post("  Bob  ", "  hi  ")
        row = db.get_all_comments()[0]
        self.assertEqual((row["name"], row["message"]), ("Bob", "hi"))

    # --- Validation ---
    def test_blank_fields_rejected_without_crash(self):
        resp = self.post("   ", "")
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Please enter your name.", html)
        self.assertIn("Please enter a message.", html)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_missing_fields_rejected_without_crash(self):
        token = csrf_from(self.client.get("/").get_data(as_text=True))
        resp = self.client.post("/post_comment", data={"csrf_token": token}, follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_too_long_rejected_and_input_kept(self):
        resp = self.post("Carol", "x" * 1001)
        html = resp.get_data(as_text=True)
        self.assertIn("Message must be at most 1000 characters.", html)
        self.assertIn('value="Carol"', html)  # form remembers the name
        self.assertEqual(len(db.get_all_comments()), 0)

    # --- Security ---
    def test_html_is_escaped(self):
        self.post("<script>alert(1)</script>", "<b>bold</b>")
        html = self.client.get("/board").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertNotIn("<b>bold</b>", html)

    def test_post_without_csrf_token_rejected(self):
        resp = self.client.post("/post_comment", data={"name": "Eve", "message": "spam"})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_post_with_wrong_csrf_token_rejected(self):
        self.client.get("/")
        resp = self.client.post("/post_comment", data={"name": "Eve", "message": "x", "csrf_token": "bad"})
        self.assertEqual(resp.status_code, 400)

    # --- Site plumbing ---
    def test_404_page(self):
        resp = self.client.get("/nope")
        self.assertEqual(resp.status_code, 404)
        self.assertIn("Error 404", resp.get_data(as_text=True))

    def test_get_on_post_route_is_405(self):
        self.assertEqual(self.client.get("/post_comment").status_code, 405)

    def test_stylesheet_served(self):
        resp = self.client.get("/static/style.css")
        self.assertEqual(resp.status_code, 200)
        resp.close()


class MigrationTests(unittest.TestCase):
    def test_old_schema_is_upgraded(self):
        path = os.path.join(_tmpdir.name, "old.db")
        with sqlite3.connect(path) as conn:
            conn.execute("CREATE TABLE comments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, message TEXT NOT NULL)")
            conn.execute("INSERT INTO comments (name, message) VALUES ('Old', 'legacy')")
        original = db.DB_PATH
        db.DB_PATH = path
        try:
            db.init_db()
            db.add_comment("New", "fresh")
            rows = db.get_all_comments()
            self.assertEqual([r["name"] for r in rows], ["New", "Old"])
            self.assertIsNotNone(rows[0]["created_at"])
            self.assertIsNone(rows[1]["created_at"])
        finally:
            db.DB_PATH = original

    def test_board_renders_legacy_rows(self):
        path = os.path.join(_tmpdir.name, "old2.db")
        with sqlite3.connect(path) as conn:
            conn.execute("CREATE TABLE comments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, message TEXT NOT NULL)")
            conn.execute("INSERT INTO comments (name, message) VALUES ('Legacy', 'm')")
        original = db.DB_PATH
        db.DB_PATH = path
        try:
            db.init_db()
            resp = app.test_client().get("/board")
            self.assertEqual(resp.status_code, 200)
            self.assertIn("Legacy", resp.get_data(as_text=True))
        finally:
            db.DB_PATH = original


if __name__ == "__main__":
    unittest.main()

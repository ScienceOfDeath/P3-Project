"""Run with:  python -m unittest -v"""
import os
import re
import sqlite3
import tempfile
import unittest

# Point the app at a throwaway database before it is imported.
_tmpdir = tempfile.TemporaryDirectory()
os.environ["BOARD_DB"] = os.path.join(_tmpdir.name, "test.db")

import db  # noqa: E402
from app import MAX_MESSAGE_LENGTH, MAX_NAME_LENGTH, app  # noqa: E402


class BoardTestCase(unittest.TestCase):
    def setUp(self):
        with sqlite3.connect(db.DB_PATH) as conn:
            conn.execute("DROP TABLE IF EXISTS comments")
        db.init_db()
        app.config["TESTING"] = True
        self.client = app.test_client()

    def csrf(self):
        html = self.client.get("/").get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def post(self, name, message, follow=True):
        return self.client.post(
            "/post_comment",
            data={"name": name, "message": message, "csrf_token": self.csrf()},
            follow_redirects=follow,
        )

    # --- pages -------------------------------------------------------------
    def test_index_renders_form(self):
        resp = self.client.get("/")
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn('<form', html)
        self.assertIn('name="name"', html)
        self.assertIn('name="message"', html)

    def test_empty_board(self):
        resp = self.client.get("/board")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("No comments yet", resp.get_data(as_text=True))

    def test_static_css_served(self):
        resp = self.client.get("/static/style.css")
        self.assertEqual(resp.status_code, 200)
        resp.close()

    def test_404_page(self):
        resp = self.client.get("/does-not-exist")
        self.assertEqual(resp.status_code, 404)
        self.assertIn("Back to the comment form", resp.get_data(as_text=True))

    # --- posting -----------------------------------------------------------
    def test_post_redirects_to_board_and_shows_comment(self):
        resp = self.post("Alice", "Hello world", follow=False)
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/board"))

        html = self.client.get("/board").get_data(as_text=True)
        self.assertIn("Alice", html)
        self.assertIn("Hello world", html)
        self.assertIn("UTC", html)  # timestamp rendered

    def test_success_flash_shown(self):
        html = self.post("Alice", "Hi").get_data(as_text=True)
        self.assertIn("Your comment was posted!", html)

    def test_newest_comment_first(self):
        self.post("First", "one")
        self.post("Second", "two")
        html = self.client.get("/board").get_data(as_text=True)
        self.assertLess(html.index("Second"), html.index("First"))

    def test_whitespace_is_trimmed(self):
        self.post("  Bob  ", "  hi  ")
        row = db.get_all_comments()[0]
        self.assertEqual((row["name"], row["message"]), ("Bob", "hi"))

    # --- validation --------------------------------------------------------
    def test_empty_fields_rejected(self):
        resp = self.post("   ", "")
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Please enter your name.", html)
        self.assertIn("Please enter a message.", html)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_missing_fields_do_not_crash(self):
        resp = self.client.post("/post_comment", data={"csrf_token": self.csrf()})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_too_long_rejected_and_input_preserved(self):
        resp = self.post("Carol", "x" * (MAX_MESSAGE_LENGTH + 1))
        html = resp.get_data(as_text=True)
        self.assertIn(f"at most {MAX_MESSAGE_LENGTH}", html)
        self.assertIn('value="Carol"', html)  # user's input kept
        self.assertEqual(len(db.get_all_comments()), 0)

        self.post("n" * (MAX_NAME_LENGTH + 1), "ok")
        self.assertEqual(len(db.get_all_comments()), 0)

    # --- security ----------------------------------------------------------
    def test_html_is_escaped(self):
        self.post("<script>alert(1)</script>", "<b>bold</b>")
        html = self.client.get("/board").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertNotIn("<b>bold</b>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_csrf_required(self):
        resp = self.client.post("/post_comment", data={"name": "Eve", "message": "spam"})
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post("/post_comment", data={"name": "Eve", "message": "spam", "csrf_token": "wrong"})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_get_on_post_endpoint_not_allowed(self):
        self.assertEqual(self.client.get("/post_comment").status_code, 405)

    # --- database ----------------------------------------------------------
    def test_migrates_old_schema(self):
        with sqlite3.connect(db.DB_PATH) as conn:
            conn.execute("DROP TABLE comments")
            conn.execute(
                "CREATE TABLE comments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, message TEXT NOT NULL)"
            )
            conn.execute("INSERT INTO comments (name, message) VALUES ('Old', 'legacy row')")
        db.init_db()
        html = self.client.get("/board").get_data(as_text=True)
        self.assertIn("legacy row", html)
        self.post("New", "after migration")
        self.assertEqual(len(db.get_all_comments()), 2)


if __name__ == "__main__":
    unittest.main()

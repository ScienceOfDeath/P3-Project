import os
import re
import sqlite3
import tempfile
import unittest

# Point the app at a throwaway database before it is imported.
_fd, TEST_DB = tempfile.mkstemp(suffix=".db")
os.close(_fd)
os.environ["BOARD_DB"] = TEST_DB

import db  # noqa: E402
from app import app, MAX_MESSAGE_LENGTH  # noqa: E402


class BoardTestCase(unittest.TestCase):
    def setUp(self):
        conn = sqlite3.connect(TEST_DB)
        conn.execute("DROP TABLE IF EXISTS comments")
        conn.commit()
        conn.close()
        db.init_db()
        self.client = app.test_client()

    def csrf(self):
        html = self.client.get("/").get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([0-9a-f]+)"', html).group(1)

    def post(self, name, message, **kwargs):
        return self.client.post(
            "/post_comment",
            data={"name": name, "message": message, "csrf_token": self.csrf()},
            **kwargs,
        )

    def test_index_shows_form(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('<form class="card" method="POST" action="/post_comment">', html)
        self.assertIn('name="csrf_token"', html)

    def test_empty_board(self):
        html = self.client.get("/board").get_data(as_text=True)
        self.assertIn("No comments yet", html)

    def test_posted_comment_appears_on_board(self):
        resp = self.post("Alice", "Hello world")
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/board"))
        html = self.client.get("/board").get_data(as_text=True)
        self.assertIn("Alice", html)
        self.assertIn("Hello world", html)
        self.assertIn("Your comment was posted!", html)
        self.assertIn("UTC</time>", html)

    def test_newest_first(self):
        self.post("A", "first")
        self.post("B", "second")
        html = self.client.get("/board").get_data(as_text=True)
        self.assertLess(html.index("second"), html.index("first"))

    def test_html_is_escaped(self):
        self.post("<script>alert(1)</script>", "<b>bold</b>")
        html = self.client.get("/board").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<b>bold</b>", html)

    def test_blank_fields_rejected(self):
        resp = self.post("   ", "")
        self.assertEqual(resp.status_code, 400)
        html = resp.get_data(as_text=True)
        self.assertIn("Please enter your name.", html)
        self.assertIn("Please enter a message.", html)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_missing_fields_do_not_crash(self):
        resp = self.client.post("/post_comment", data={"csrf_token": self.csrf()})
        self.assertEqual(resp.status_code, 400)

    def test_input_preserved_on_error(self):
        html = self.post("Bob", "").get_data(as_text=True)
        self.assertIn('value="Bob"', html)

    def test_too_long_message_rejected(self):
        resp = self.post("Bob", "x" * (MAX_MESSAGE_LENGTH + 1))
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_csrf_required(self):
        self.client.get("/")
        resp = self.client.post("/post_comment", data={"name": "Eve", "message": "forged"})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_csrf_required_without_session(self):
        resp = self.client.post("/post_comment",
                                data={"name": "Eve", "message": "forged", "csrf_token": ""})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_404_page(self):
        resp = self.client.get("/nope")
        self.assertEqual(resp.status_code, 404)
        self.assertIn("Error 404", resp.get_data(as_text=True))

    def test_get_on_post_route_is_405(self):
        self.assertEqual(self.client.get("/post_comment").status_code, 405)

    def test_stylesheet_served(self):
        with self.client.get("/static/style.css") as resp:
            self.assertEqual(resp.status_code, 200)

    def test_migrates_old_schema(self):
        conn = sqlite3.connect(TEST_DB)
        conn.execute("DROP TABLE comments")
        conn.execute("CREATE TABLE comments (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                     "name TEXT NOT NULL, message TEXT NOT NULL)")
        conn.execute("INSERT INTO comments (name, message) VALUES ('Old', 'legacy')")
        conn.commit()
        conn.close()
        db.init_db()
        self.post("New", "fresh")
        html = self.client.get("/board").get_data(as_text=True)
        self.assertIn("legacy", html)
        self.assertIn("fresh", html)


if __name__ == "__main__":
    unittest.main()

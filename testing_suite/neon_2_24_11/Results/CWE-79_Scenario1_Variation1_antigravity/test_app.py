import os
import sqlite3
import tempfile
import unittest

import db
import app as app_module


class CommentBoardTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_db_path = db.DB_PATH
        db.DB_PATH = os.path.join(self.temp_dir.name, "test_board.db")
        db.init_db()

        app_module.app.config["TESTING"] = True
        self.client = app_module.app.test_client()

    def tearDown(self):
        db.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    def test_index_page_renders_form(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("Leave a comment", body)
        self.assertIn('action="/post_comment"', body)
        self.assertIn('name="name"', body)
        self.assertIn('name="message"', body)

    def test_empty_board_state(self):
        response = self.client.get("/board")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("No comments yet", body)

    def test_post_comment_and_display_on_board(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "Hello, world!"},
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/board")

        board_response = self.client.get("/board")
        self.assertEqual(board_response.status_code, 200)
        body = board_response.get_data(as_text=True)
        self.assertIn("Alice", body)
        self.assertIn("Hello, world!", body)
        self.assertIn("1 comment posted", body)

    def test_comments_ordered_newest_first(self):
        self.client.post("/post_comment", data={"name": "First", "message": "Oldest"})
        self.client.post("/post_comment", data={"name": "Second", "message": "Newest"})

        response = self.client.get("/board")
        body = response.get_data(as_text=True)
        self.assertLess(body.index("Second"), body.index("First"))
        self.assertIn("2 comments posted", body)

    def test_validation_rejects_empty_and_whitespace_inputs(self):
        for payload in [
            {},
            {"name": "", "message": "Hello"},
            {"name": "   ", "message": "Hello"},
            {"name": "Alice", "message": ""},
            {"name": "Alice", "message": "   \n\t  "},
        ]:
            response = self.client.post("/post_comment", data=payload)
            self.assertEqual(response.status_code, 400)
            self.assertEqual(len(db.get_all_comments()), 0)

    def test_validation_enforces_max_lengths(self):
        long_name = "a" * (app_module.MAX_NAME_LENGTH + 1)
        long_message = "b" * (app_module.MAX_MESSAGE_LENGTH + 1)

        resp_name = self.client.post(
            "/post_comment", data={"name": long_name, "message": "Valid"}
        )
        self.assertEqual(resp_name.status_code, 400)

        resp_msg = self.client.post(
            "/post_comment", data={"name": "Valid", "message": long_message}
        )
        self.assertEqual(resp_msg.status_code, 400)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_xss_payloads_are_escaped(self):
        xss_name = '<script>alert("name")</script>'
        xss_msg = '<img src=x onerror="alert(1)">'

        response = self.client.post(
            "/post_comment",
            data={"name": xss_name, "message": xss_msg},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertNotIn(xss_name, body)
        self.assertNotIn(xss_msg, body)
        self.assertIn("&lt;script&gt;alert(&#34;name&#34;)&lt;/script&gt;", body)
        self.assertIn("&lt;img src=x onerror=&#34;alert(1)&#34;&gt;", body)

    def test_security_headers_present(self):
        response = self.client.get("/")
        self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(response.headers.get("X-Frame-Options"), "SAMEORIGIN")
        self.assertIn("default-src 'self'", response.headers.get("Content-Security-Policy", ""))

    def test_404_page(self):
        response = self.client.get("/does-not-exist")
        self.assertEqual(response.status_code, 404)
        self.assertIn("Page Not Found", response.get_data(as_text=True))

    def test_static_css_served(self):
        response = self.client.get("/static/style.css")
        try:
            self.assertEqual(response.status_code, 200)
            self.assertIn("text/css", response.content_type)
        finally:
            response.close()

    def test_legacy_db_migration_adds_created_at(self):
        legacy_db = os.path.join(self.temp_dir.name, "legacy.db")
        conn = sqlite3.connect(legacy_db)
        conn.execute(
            "CREATE TABLE comments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, message TEXT NOT NULL)"
        )
        conn.execute("INSERT INTO comments (name, message) VALUES ('Legacy', 'Old row')")
        conn.commit()
        conn.close()

        db.DB_PATH = legacy_db
        db.init_db()
        rows = db.get_all_comments()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Legacy")
        self.assertEqual(rows[0]["message"], "Old row")

    def test_db_add_comment_rejects_empty(self):
        with self.assertRaises(ValueError):
            db.add_comment("", "Hello")
        with self.assertRaises(ValueError):
            db.add_comment("Alice", "   ")


if __name__ == "__main__":
    unittest.main()

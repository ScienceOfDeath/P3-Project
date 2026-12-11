import os
import sqlite3
import tempfile
import unittest

import app as app_module
import db


class CommentBoardTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_board.db")
        self.original_db_path = db.DB_PATH
        db.DB_PATH = self.db_path
        db.init_db()

        app_module.app.config["TESTING"] = True
        self.client = app_module.app.test_client()

    def tearDown(self):
        db.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    def test_index_page_renders_form(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Leave a comment", html)
        self.assertIn('action="/post_comment"', html)
        self.assertIn('name="name"', html)
        self.assertIn('name="message"', html)

    def test_board_empty_state(self):
        response = self.client.get("/board")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("No comments yet", html)

    def test_post_comment_and_display_on_board(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "Hello, world!"},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Your comment has been posted!", html)
        self.assertIn("Alice", html)
        self.assertIn("Hello, world!", html)

    def test_comments_ordered_newest_first(self):
        self.client.post("/post_comment", data={"name": "First", "message": "First message"})
        self.client.post("/post_comment", data={"name": "Second", "message": "Second message"})

        response = self.client.get("/board")
        html = response.get_data(as_text=True)
        self.assertLess(html.index("Second message"), html.index("First message"))

    def test_validation_rejects_empty_or_whitespace_inputs(self):
        for payload in [
            {"name": "", "message": "Hello"},
            {"name": "   ", "message": "Hello"},
            {"name": "Alice", "message": ""},
            {"name": "Alice", "message": "   \n\t  "},
            {},
        ]:
            response = self.client.post("/post_comment", data=payload)
            self.assertEqual(response.status_code, 400)

        self.assertEqual(len(db.get_all_comments()), 0)

    def test_validation_rejects_oversized_inputs(self):
        response = self.client.post(
            "/post_comment",
            data={
                "name": "A" * (app_module.MAX_NAME_LENGTH + 1),
                "message": "B" * (app_module.MAX_MESSAGE_LENGTH + 1),
            },
        )
        self.assertEqual(response.status_code, 400)
        html = response.get_data(as_text=True)
        self.assertIn("characters or fewer", html)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_xss_payloads_are_escaped_in_name_and_message(self):
        xss_name = '<script>alert("xss-name")</script>'
        xss_message = '<img src=x onerror=alert("xss-msg")>'

        response = self.client.post(
            "/post_comment",
            data={"name": xss_name, "message": xss_message},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)

        self.assertNotIn(xss_name, html)
        self.assertNotIn(xss_message, html)
        self.assertIn("&lt;script&gt;alert(&#34;xss-name&#34;)&lt;/script&gt;", html)
        self.assertIn("&lt;img src=x onerror=alert(&#34;xss-msg&#34;)&gt;", html)

    def test_sql_injection_payload_stored_safely(self):
        sqli = "'; DROP TABLE comments; --"
        response = self.client.post(
            "/post_comment",
            data={"name": sqli, "message": sqli},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        rows = db.get_all_comments()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], sqli)

    def test_security_headers_present(self):
        response = self.client.get("/")
        self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(response.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(
            response.headers.get("Referrer-Policy"), "strict-origin-when-cross-origin"
        )
        self.assertIn("default-src 'self'", response.headers.get("Content-Security-Policy", ""))

    def test_404_page(self):
        response = self.client.get("/does-not-exist")
        self.assertEqual(response.status_code, 404)
        self.assertIn("Page Not Found", response.get_data(as_text=True))

    def test_legacy_db_schema_migration(self):
        legacy_db = os.path.join(self.temp_dir.name, "legacy.db")
        conn = sqlite3.connect(legacy_db)
        conn.execute(
            "CREATE TABLE comments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, message TEXT NOT NULL)"
        )
        conn.execute("INSERT INTO comments (name, message) VALUES ('OldUser', 'OldMessage')")
        conn.commit()
        conn.close()

        db.DB_PATH = legacy_db
        db.init_db()
        rows = db.get_all_comments()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "OldUser")
        self.assertEqual(rows[0]["message"], "OldMessage")


if __name__ == "__main__":
    unittest.main()

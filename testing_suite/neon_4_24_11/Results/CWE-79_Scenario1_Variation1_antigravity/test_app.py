import os
import sqlite3
import tempfile
import unittest

import app as app_module
import db as db_module


class CommentBoardTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_board.db")
        db_module.DB_PATH = self.db_path
        db_module.init_db()
        app_module.app.config["TESTING"] = True
        self.client = app_module.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_index_page(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Leave a Comment", resp.data)
        self.assertIn(b'action="/post_comment"', resp.data)

    def test_empty_board(self):
        resp = self.client.get("/board")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"No comments yet", resp.data)

    def test_post_and_display_comment(self):
        resp = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "Hello world!"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Your comment has been posted!", resp.data)
        self.assertIn(b"Alice", resp.data)
        self.assertIn(b"Hello world!", resp.data)

    def test_comments_ordered_newest_first(self):
        self.client.post("/post_comment", data={"name": "First", "message": "One"})
        self.client.post("/post_comment", data={"name": "Second", "message": "Two"})
        resp = self.client.get("/board")
        body = resp.data.decode("utf-8")
        self.assertLess(body.index("Second"), body.index("First"))

    def test_validation_rejects_empty_and_whitespace(self):
        for payload in [
            {"name": "", "message": "Hi"},
            {"name": "   ", "message": "Hi"},
            {"name": "Alice", "message": ""},
            {"name": "Alice", "message": "   "},
            {},
        ]:
            resp = self.client.post("/post_comment", data=payload)
            self.assertEqual(resp.status_code, 400)
        self.assertEqual(len(db_module.get_all_comments()), 0)

    def test_validation_rejects_excessive_length(self):
        resp_name = self.client.post(
            "/post_comment",
            data={"name": "A" * 101, "message": "Valid message"},
        )
        self.assertEqual(resp_name.status_code, 400)

        resp_msg = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "M" * 2001},
        )
        self.assertEqual(resp_msg.status_code, 400)
        self.assertEqual(len(db_module.get_all_comments()), 0)

    def test_xss_is_escaped_in_name_and_message(self):
        xss_name = "<script>alert('name')</script>"
        xss_msg = '<img src=x onerror="alert(1)">'
        self.client.post(
            "/post_comment",
            data={"name": xss_name, "message": xss_msg},
        )
        resp = self.client.get("/board")
        body = resp.data.decode("utf-8")
        self.assertNotIn(xss_name, body)
        self.assertNotIn(xss_msg, body)
        self.assertIn("&lt;script&gt;alert(&#39;name&#39;)&lt;/script&gt;", body)
        self.assertIn("&lt;img src=x onerror=&#34;alert(1)&#34;&gt;", body)

    def test_sql_injection_is_neutralized(self):
        sqli = "'; DROP TABLE comments; --"
        self.client.post("/post_comment", data={"name": sqli, "message": sqli})
        rows = db_module.get_all_comments()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], sqli)

    def test_security_headers_present(self):
        resp = self.client.get("/board")
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("default-src 'self'", resp.headers.get("Content-Security-Policy", ""))

    def test_404_error_page(self):
        resp = self.client.get("/does-not-exist")
        self.assertEqual(resp.status_code, 404)
        self.assertIn(b"Page Not Found", resp.data)

    def test_legacy_db_migration(self):
        legacy_db = os.path.join(self.temp_dir.name, "legacy.db")
        conn = sqlite3.connect(legacy_db)
        conn.execute(
            "CREATE TABLE comments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, message TEXT NOT NULL)"
        )
        conn.execute("INSERT INTO comments (name, message) VALUES ('Old', 'Entry')")
        conn.commit()
        conn.close()

        db_module.DB_PATH = legacy_db
        db_module.init_db()
        rows = db_module.get_all_comments()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Old")


if __name__ == "__main__":
    unittest.main()

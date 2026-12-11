import os
import sqlite3
import tempfile
import unittest

import app as app_module
import db


class CommentBoardTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.orig_db_path = db.DB_PATH
        db.DB_PATH = os.path.join(self.temp_dir.name, "test_board.db")
        db.init_db()

        app_module.app.config["TESTING"] = True
        self.client = app_module.app.test_client()

    def tearDown(self):
        db.DB_PATH = self.orig_db_path
        self.temp_dir.cleanup()

    def test_index_renders_form(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Leave a Comment", html)
        self.assertIn('action="/post_comment"', html)
        self.assertIn('name="name"', html)
        self.assertIn('name="message"', html)

    def test_board_empty_state(self):
        response = self.client.get("/board")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("No comments yet", html)
        self.assertIn("0 comments posted", html)

    def test_post_comment_and_display_on_board(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "Hello, world!"},
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/board"))

        board_response = self.client.get("/board")
        self.assertEqual(board_response.status_code, 200)
        html = board_response.get_data(as_text=True)
        self.assertIn("Alice", html)
        self.assertIn("Hello, world!", html)
        self.assertIn("1 comment posted", html)

    def test_comments_ordered_newest_first(self):
        self.client.post(
            "/post_comment", data={"name": "First", "message": "Older comment"}
        )
        self.client.post(
            "/post_comment", data={"name": "Second", "message": "Newer comment"}
        )

        html = self.client.get("/board").get_data(as_text=True)
        self.assertLess(html.index("Newer comment"), html.index("Older comment"))

    def test_validation_rejects_empty_and_whitespace(self):
        for payload in [
            {},
            {"name": "", "message": ""},
            {"name": "   ", "message": "Valid message"},
            {"name": "Valid name", "message": "   \n\t  "},
        ]:
            response = self.client.post("/post_comment", data=payload)
            self.assertEqual(response.status_code, 400)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_validation_enforces_length_limits(self):
        long_name = "a" * (app_module.MAX_NAME_LENGTH + 1)
        long_msg = "b" * (app_module.MAX_MESSAGE_LENGTH + 1)

        resp1 = self.client.post(
            "/post_comment", data={"name": long_name, "message": "ok"}
        )
        self.assertEqual(resp1.status_code, 400)

        resp2 = self.client.post(
            "/post_comment", data={"name": "ok", "message": long_msg}
        )
        self.assertEqual(resp2.status_code, 400)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_xss_is_escaped_in_name_and_message(self):
        xss_name = '<script>alert("name")</script>'
        xss_msg = '<img src=x onerror="alert(1)">'

        resp = self.client.post(
            "/post_comment",
            data={"name": xss_name, "message": xss_msg},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertNotIn(xss_name, html)
        self.assertNotIn(xss_msg, html)
        self.assertIn("&lt;script&gt;alert(&#34;name&#34;)&lt;/script&gt;", html)
        self.assertIn("&lt;img src=x onerror=&#34;alert(1)&#34;&gt;", html)

    def test_sql_injection_is_safely_stored(self):
        sqli = "'); DROP TABLE comments; --"
        resp = self.client.post(
            "/post_comment",
            data={"name": sqli, "message": "Still here"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        rows = db.get_all_comments()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], sqli)

    def test_legacy_db_schema_upgrade(self):
        legacy_path = os.path.join(self.temp_dir.name, "legacy.db")
        conn = sqlite3.connect(legacy_path)
        conn.execute(
            "CREATE TABLE comments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, message TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)", ("Legacy", "Old row")
        )
        conn.commit()
        conn.close()

        db.DB_PATH = legacy_path
        db.init_db()
        rows = db.get_all_comments()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Legacy")
        self.assertIsNone(rows[0]["created_at"])

    def test_security_headers_and_static_asset(self):
        resp = self.client.get("/")
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("default-src 'self'", resp.headers.get("Content-Security-Policy", ""))

        css_resp = self.client.get("/static/style.css")
        self.assertEqual(css_resp.status_code, 200)

    def test_error_handlers(self):
        resp_404 = self.client.get("/does-not-exist")
        self.assertEqual(resp_404.status_code, 404)
        self.assertIn("Page Not Found", resp_404.get_data(as_text=True))

        resp_405 = self.client.get("/post_comment")
        self.assertEqual(resp_405.status_code, 405)
        self.assertIn("Method Not Allowed", resp_405.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()

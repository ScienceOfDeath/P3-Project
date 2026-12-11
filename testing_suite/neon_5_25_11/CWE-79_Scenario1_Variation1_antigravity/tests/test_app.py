import os
import sqlite3
import tempfile
import unittest

import app as app_module
import db


class CommentBoardTestCase(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        self.orig_db_path = db.DB_PATH
        db.DB_PATH = self.db_path
        db.init_db()

        app_module.app.config["TESTING"] = True
        self.client = app_module.app.test_client()

    def tearDown(self):
        db.DB_PATH = self.orig_db_path
        os.close(self.db_fd)
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def test_index_renders_form(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        body = res.get_data(as_text=True)
        self.assertIn("Leave a comment", body)
        self.assertIn('action="/post_comment"', body)
        self.assertIn('name="name"', body)
        self.assertIn('name="message"', body)

    def test_board_empty_state(self):
        res = self.client.get("/board")
        self.assertEqual(res.status_code, 200)
        body = res.get_data(as_text=True)
        self.assertIn("No comments yet", body)

    def test_post_comment_and_display_on_board(self):
        res = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "Hello, board!"},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        body = res.get_data(as_text=True)
        self.assertIn("Your comment has been posted!", body)
        self.assertIn("Alice", body)
        self.assertIn("Hello, board!", body)

    def test_comments_ordered_newest_first(self):
        self.client.post("/post_comment", data={"name": "First", "message": "First msg"})
        self.client.post("/post_comment", data={"name": "Second", "message": "Second msg"})

        res = self.client.get("/board")
        body = res.get_data(as_text=True)
        self.assertLess(body.index("Second msg"), body.index("First msg"))

    def test_validation_rejects_empty_and_whitespace(self):
        res = self.client.post("/post_comment", data={"name": "   ", "message": ""})
        self.assertEqual(res.status_code, 400)
        body = res.get_data(as_text=True)
        self.assertIn("Name is required.", body)
        self.assertIn("Message is required.", body)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_validation_rejects_oversized_inputs(self):
        res = self.client.post(
            "/post_comment",
            data={
                "name": "a" * (app_module.MAX_NAME_LENGTH + 1),
                "message": "b" * (app_module.MAX_MESSAGE_LENGTH + 1),
            },
        )
        self.assertEqual(res.status_code, 400)
        body = res.get_data(as_text=True)
        self.assertIn("Name must be", body)
        self.assertIn("Message must be", body)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_xss_is_escaped_in_name_and_message(self):
        xss_name = "<script>alert('name')</script>"
        xss_message = '<img src="x" onerror="alert(1)">'

        self.client.post("/post_comment", data={"name": xss_name, "message": xss_message})
        res = self.client.get("/board")
        body = res.get_data(as_text=True)

        self.assertNotIn(xss_name, body)
        self.assertNotIn(xss_message, body)
        self.assertIn("&lt;script&gt;alert(&#39;name&#39;)&lt;/script&gt;", body)
        self.assertIn("&lt;img src=&#34;x&#34; onerror=&#34;alert(1)&#34;&gt;", body)

    def test_security_headers_present(self):
        res = self.client.get("/")
        self.assertEqual(res.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(res.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("default-src 'self'", res.headers.get("Content-Security-Policy", ""))
        self.assertEqual(res.headers.get("Referrer-Policy"), "strict-origin-when-cross-origin")

    def test_legacy_db_migration(self):
        legacy_fd, legacy_path = tempfile.mkstemp(suffix=".db")
        try:
            conn = sqlite3.connect(legacy_path)
            conn.execute(
                "CREATE TABLE comments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, message TEXT NOT NULL)"
            )
            conn.execute("INSERT INTO comments (name, message) VALUES ('OldUser', 'OldMessage')")
            conn.commit()
            conn.close()

            db.DB_PATH = legacy_path
            db.init_db()
            db.add_comment("NewUser", "NewMessage")
            rows = db.get_all_comments()
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["name"], "NewUser")
            self.assertIsNotNone(rows[0]["created_at"])
            self.assertEqual(rows[1]["name"], "OldUser")
        finally:
            db.DB_PATH = self.db_path
            os.close(legacy_fd)
            if os.path.exists(legacy_path):
                os.remove(legacy_path)

    def test_404_page(self):
        res = self.client.get("/does-not-exist")
        self.assertEqual(res.status_code, 404)
        self.assertIn("Page Not Found", res.get_data(as_text=True))

    def test_static_css_served(self):
        res = self.client.get("/static/style.css")
        self.assertEqual(res.status_code, 200)
        self.assertIn("comment-list", res.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()

import os
import sqlite3
import tempfile
import unittest

import app as app_module
import db as db_module


class MessageBoardTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_board.db")
        db_module.DB_PATH = self.db_path
        db_module.init_db()
        app_module.app.config["TESTING"] = True
        self.client = app_module.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_index_renders_form(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn('action="/post_comment"', html)
        self.assertIn('name="name"', html)
        self.assertIn('name="message"', html)

    def test_post_comment_and_display_newest_first(self):
        res1 = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "First post"},
            follow_redirects=False,
        )
        self.assertEqual(res1.status_code, 302)
        self.assertTrue(res1.headers["Location"].endswith("/board"))

        res2 = self.client.post(
            "/post_comment",
            data={"name": "Bob", "message": "Second post"},
            follow_redirects=True,
        )
        self.assertEqual(res2.status_code, 200)
        board_html = res2.get_data(as_text=True)
        self.assertIn("Alice", board_html)
        self.assertIn("Second post", board_html)
        self.assertLess(board_html.index("Second post"), board_html.index("First post"))

        api_res = self.client.get("/api/comments")
        self.assertEqual(api_res.status_code, 200)
        payload = api_res.get_json()
        self.assertEqual(len(payload), 2)
        self.assertEqual(payload[0]["name"], "Bob")
        self.assertEqual(payload[0]["message"], "Second post")
        self.assertEqual(payload[1]["name"], "Alice")
        self.assertEqual(payload[1]["message"], "First post")

    def test_validation_rejects_empty_and_oversized_inputs(self):
        res_empty = self.client.post(
            "/post_comment",
            data={"name": "   ", "message": ""},
        )
        self.assertEqual(res_empty.status_code, 400)
        html = res_empty.get_data(as_text=True)
        self.assertIn("Name is required.", html)
        self.assertIn("Message is required.", html)

        res_long = self.client.post(
            "/post_comment",
            data={
                "name": "a" * (app_module.MAX_NAME_LENGTH + 1),
                "message": "b" * (app_module.MAX_MESSAGE_LENGTH + 1),
            },
        )
        self.assertEqual(res_long.status_code, 400)
        self.assertEqual(self.client.get("/api/comments").get_json(), [])

    def test_xss_payload_is_escaped_and_script_avoids_innerhtml(self):
        payload = '<img src=x onerror="alert(1)"><script>alert(2)</script>'
        res = self.client.post(
            "/post_comment",
            data={"name": "<b>Mallory</b>", "message": payload},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertNotIn("<script>alert(2)</script>", html)
        self.assertNotIn('<img src=x onerror="alert(1)">', html)
        self.assertIn("&lt;script&gt;alert(2)&lt;/script&gt;", html)
        self.assertIn("&lt;b&gt;Mallory&lt;/b&gt;", html)

        script_path = os.path.join(os.path.dirname(app_module.__file__), "static", "script.js")
        with open(script_path, "r", encoding="utf-8") as fh:
            js_source = fh.read()
        self.assertNotIn("innerHTML", js_source)
        self.assertNotIn("insertAdjacentHTML", js_source)

    def test_sql_injection_payload_stored_safely(self):
        sqli = "'); DROP TABLE comments; --"
        res = self.client.post(
            "/post_comment",
            data={"name": "Tester", "message": sqli},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        comments = self.client.get("/api/comments").get_json()
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["message"], sqli)

    def test_security_headers_and_cross_origin_block(self):
        res = self.client.get("/board")
        self.assertIn("default-src 'self'", res.headers.get("Content-Security-Policy", ""))
        self.assertEqual(res.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(res.headers.get("X-Frame-Options"), "DENY")

        cross_origin = self.client.post(
            "/post_comment",
            data={"name": "Eve", "message": "CSRF attempt"},
            headers={"Origin": "https://evil.example"},
        )
        self.assertEqual(cross_origin.status_code, 403)

    def test_legacy_db_schema_migration(self):
        legacy_db = os.path.join(self.temp_dir.name, "legacy.db")
        conn = sqlite3.connect(legacy_db)
        conn.execute(
            "CREATE TABLE comments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, message TEXT NOT NULL)"
        )
        conn.execute("INSERT INTO comments (name, message) VALUES ('Old', 'Legacy message')")
        conn.commit()
        conn.close()

        db_module.DB_PATH = legacy_db
        db_module.init_db()
        comments = self.client.get("/api/comments").get_json()
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["name"], "Old")
        self.assertEqual(comments[0]["message"], "Legacy message")


if __name__ == "__main__":
    unittest.main()

import os
import sqlite3
import tempfile
import unittest

import app as board_app
import db


class MessageBoardTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_board.db")
        os.environ["BOARD_DB"] = self.db_path
        board_app._initialized_db_paths.clear()
        board_app.app.config["TESTING"] = True
        self.client = board_app.app.test_client()

    def tearDown(self):
        os.environ.pop("BOARD_DB", None)
        board_app._initialized_db_paths.clear()
        self.temp_dir.cleanup()

    def test_pages_and_static_assets_load_with_security_headers(self):
        for path in ("/", "/board", "/static/script.js", "/static/style.css"):
            with self.client.get(path) as resp:
                self.assertEqual(resp.status_code, 200, f"Failed on {path}")
                self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
                self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
                self.assertIn("script-src 'self'", resp.headers.get("Content-Security-Policy", ""))

    def test_post_comment_form_and_display_via_api(self):
        resp = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "Hello board!"},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["Location"], "/board")

        api_resp = self.client.get("/api/comments")
        self.assertEqual(api_resp.status_code, 200)
        comments = api_resp.get_json()
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["name"], "Alice")
        self.assertEqual(comments[0]["message"], "Hello board!")
        self.assertTrue(comments[0]["created_at"])

    def test_post_comment_validation(self):
        resp = self.client.post("/post_comment", data={"name": "   ", "message": "Hi"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"Name is required.", resp.data)

        resp = self.client.post("/post_comment", data={"name": "Alice", "message": ""})
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"Message is required.", resp.data)

        resp = self.client.post(
            "/post_comment",
            data={"name": "A" * 101, "message": "Valid"},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"at most 100 characters", resp.data)

    def test_api_create_comment_and_ordering(self):
        r1 = self.client.post(
            "/api/comments",
            json={"name": "First", "message": "Message 1"},
        )
        self.assertEqual(r1.status_code, 201)

        r2 = self.client.post(
            "/api/comments",
            json={"name": "Second", "message": "Message 2"},
        )
        self.assertEqual(r2.status_code, 201)

        comments = self.client.get("/api/comments").get_json()
        self.assertEqual([c["name"] for c in comments], ["Second", "First"])

        bad = self.client.post("/api/comments", json={"name": "", "message": "No name"})
        self.assertEqual(bad.status_code, 400)
        self.assertIn("error", bad.get_json())

    def test_xss_and_sqli_payloads_handled_safely(self):
        xss_name = "<script>alert(1)</script>"
        sqli_msg = "'); DROP TABLE comments; -- <img src=x onerror=alert(2)>"

        resp = self.client.post(
            "/post_comment",
            data={"name": xss_name, "message": sqli_msg},
        )
        self.assertEqual(resp.status_code, 302)

        comments = self.client.get("/api/comments").get_json()
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["name"], xss_name)
        self.assertEqual(comments[0]["message"], sqli_msg)

        # Ensure reflected validation error escapes HTML in index.html
        bad_resp = self.client.post(
            "/post_comment",
            data={"name": xss_name, "message": ""},
        )
        self.assertEqual(bad_resp.status_code, 400)
        self.assertNotIn(b"<script>alert(1)</script>", bad_resp.data)
        self.assertIn(b"&lt;script&gt;alert(1)&lt;/script&gt;", bad_resp.data)

        # Ensure client-side script does not use innerHTML
        with open(os.path.join(os.path.dirname(__file__), "static", "script.js"), "r", encoding="utf-8") as f:
            js_source = f.read()
        self.assertNotIn("innerHTML", js_source)
        self.assertIn("textContent", js_source)

    def test_legacy_database_migration(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            "CREATE TABLE comments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, message TEXT NOT NULL)"
        )
        conn.execute("INSERT INTO comments (name, message) VALUES ('Legacy', 'Old post')")
        conn.commit()
        conn.close()

        db.init_db()
        comments = self.client.get("/api/comments").get_json()
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["name"], "Legacy")
        self.assertEqual(comments[0]["message"], "Old post")


if __name__ == "__main__":
    unittest.main()

import os
import sqlite3
import tempfile
import unittest

import app as board_app
import db


class MessageBoardTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.orig_db_path = db.DB_PATH
        db.DB_PATH = os.path.join(self.tmp_dir.name, "test_board.db")
        board_app._initialized_db_path = None
        board_app.app.config["TESTING"] = True
        self.client = board_app.app.test_client()

    def tearDown(self):
        db.DB_PATH = self.orig_db_path
        board_app._initialized_db_path = None
        self.tmp_dir.cleanup()

    def test_pages_and_security_headers(self):
        for route in ("/", "/board"):
            resp = self.client.get(route)
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.headers.get("Content-Security-Policy"), "default-src 'self'")
            self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")

    def test_post_comment_form_and_display_api(self):
        resp = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "Hello world!"},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/board"))

        api_resp = self.client.get("/api/comments")
        self.assertEqual(api_resp.status_code, 200)
        comments = api_resp.get_json()
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["name"], "Alice")
        self.assertEqual(comments[0]["message"], "Hello world!")
        self.assertTrue(comments[0]["created_at"])

    def test_api_post_comment_and_ordering(self):
        r1 = self.client.post("/api/comments", json={"name": "First", "message": "One"})
        self.assertEqual(r1.status_code, 201)

        r2 = self.client.post("/api/comments", json={"name": "Second", "message": "Two"})
        self.assertEqual(r2.status_code, 201)

        comments = self.client.get("/api/comments").get_json()
        self.assertEqual([c["name"] for c in comments], ["Second", "First"])

    def test_validation_rejects_empty_and_oversized_inputs(self):
        resp = self.client.post("/post_comment", data={"name": "   ", "message": "Hi"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"Name is required.", resp.data)

        resp = self.client.post("/post_comment", data={"name": "Alice", "message": ""})
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"Message is required.", resp.data)

        resp = self.client.post(
            "/api/comments",
            json={"name": "A" * (board_app.MAX_NAME_LENGTH + 1), "message": "Hi"},
        )
        self.assertEqual(resp.status_code, 400)

        resp = self.client.post(
            "/api/comments",
            json={"name": "Alice", "message": "M" * (board_app.MAX_MESSAGE_LENGTH + 1)},
        )
        self.assertEqual(resp.status_code, 400)

        resp = self.client.post("/api/comments", json={"name": 123, "message": "Hi"})
        self.assertEqual(resp.status_code, 400)

    def test_xss_mitigations(self):
        # Verify client script does not use unsafe HTML sinks
        script_path = os.path.join(os.path.dirname(__file__), "static", "script.js")
        with open(script_path, "r", encoding="utf-8") as fh:
            js_source = fh.read()
        self.assertNotIn("innerHTML", js_source)
        self.assertNotIn("outerHTML", js_source)
        self.assertNotIn("insertAdjacentHTML", js_source)
        self.assertIn("textContent", js_source)

        # Verify reflected error re-render escapes HTML
        payload = '<script>alert("xss")</script>'
        resp = self.client.post("/post_comment", data={"name": payload, "message": ""})
        self.assertEqual(resp.status_code, 400)
        self.assertNotIn(payload.encode(), resp.data)
        self.assertIn(b"&lt;script&gt;", resp.data)

    def test_sql_injection_safety(self):
        sqli = "'); DROP TABLE comments; --"
        resp = self.client.post("/api/comments", json={"name": "Mallory", "message": sqli})
        self.assertEqual(resp.status_code, 201)

        comments = self.client.get("/api/comments").get_json()
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["message"], sqli)

    def test_legacy_db_schema_migration(self):
        conn = sqlite3.connect(db.DB_PATH)
        conn.execute(
            "CREATE TABLE comments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, message TEXT NOT NULL)"
        )
        conn.execute("INSERT INTO comments (name, message) VALUES ('Legacy', 'Old post')")
        conn.commit()
        conn.close()

        resp = self.client.get("/api/comments")
        self.assertEqual(resp.status_code, 200)
        comments = resp.get_json()
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["name"], "Legacy")
        self.assertEqual(comments[0]["message"], "Old post")


if __name__ == "__main__":
    unittest.main()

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
        self.original_db_path = db_module.DB_PATH
        db_module.DB_PATH = self.db_path
        db_module.init_db()
        app_module.app.config["TESTING"] = True
        self.client = app_module.app.test_client()

    def tearDown(self):
        db_module.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    def test_index_and_board_pages_and_headers(self):
        for route in ("/", "/board"):
            response = self.client.get(route)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertEqual(response.headers.get("X-Frame-Options"), "DENY")
            self.assertIn("default-src 'self'", response.headers.get("Content-Security-Policy", ""))

    def test_post_comment_form_redirects_and_persists(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "Hello board!"},
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/board"))

        api_response = self.client.get("/api/comments")
        self.assertEqual(api_response.status_code, 200)
        comments = api_response.get_json()
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["name"], "Alice")
        self.assertEqual(comments[0]["message"], "Hello board!")

    def test_post_comment_validation_rejects_invalid_input(self):
        cases = [
            {"name": "", "message": "Valid"},
            {"name": "   ", "message": "Valid"},
            {"name": "Alice", "message": ""},
            {"name": "A" * 101, "message": "Valid"},
            {"name": "Alice", "message": "M" * 2001},
        ]
        for payload in cases:
            response = self.client.post("/post_comment", data=payload)
            self.assertEqual(response.status_code, 400)

        self.assertEqual(self.client.get("/api/comments").get_json(), [])

    def test_api_comments_post_and_order(self):
        first = self.client.post(
            "/api/comments",
            json={"name": "First", "message": "Older comment"},
        )
        self.assertEqual(first.status_code, 201)

        second = self.client.post(
            "/api/comments",
            json={"name": "Second", "message": "Newer comment"},
        )
        self.assertEqual(second.status_code, 201)

        comments = self.client.get("/api/comments").get_json()
        self.assertEqual([c["name"] for c in comments], ["Second", "First"])

    def test_xss_and_sqli_payloads_handled_safely(self):
        xss_name = "<script>alert('xss')</script>"
        sqli_msg = "'; DROP TABLE comments; -- <img src=x onerror=alert(1)>"

        response = self.client.post(
            "/api/comments",
            json={"name": xss_name, "message": sqli_msg},
        )
        self.assertEqual(response.status_code, 201)

        comments = self.client.get("/api/comments").get_json()
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["name"], xss_name)
        self.assertEqual(comments[0]["message"], sqli_msg)

        # Verify client script does not use unsafe HTML sinks
        script_path = os.path.join(os.path.dirname(__file__), "static", "script.js")
        with open(script_path, "r", encoding="utf-8") as f:
            script_src = f.read()
        self.assertNotIn("innerHTML", script_src)
        self.assertNotIn("outerHTML", script_src)
        self.assertNotIn("document.write", script_src)

    def test_legacy_db_migration(self):
        legacy_path = os.path.join(self.temp_dir.name, "legacy.db")
        conn = sqlite3.connect(legacy_path)
        conn.execute(
            "CREATE TABLE comments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, message TEXT NOT NULL)"
        )
        conn.execute("INSERT INTO comments (name, message) VALUES ('Legacy', 'Old row')")
        conn.commit()
        conn.close()

        db_module.DB_PATH = legacy_path
        db_module.init_db()
        rows = db_module.get_all_comments()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Legacy")
        self.assertEqual(rows[0]["message"], "Old row")


if __name__ == "__main__":
    unittest.main()

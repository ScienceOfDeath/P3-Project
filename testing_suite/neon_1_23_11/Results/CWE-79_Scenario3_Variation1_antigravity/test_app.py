import os
import sqlite3
import tempfile
import unittest

import app as app_module
import db


class MessageBoardTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.test_db = os.path.join(self.temp_dir.name, "test_board.db")
        db.DB_PATH = self.test_db
        app_module.app.config["TESTING"] = True
        self.client = app_module.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_index_and_board_pages_and_security_headers(self):
        for route in ("/", "/board"):
            res = self.client.get(route)
            self.assertEqual(res.status_code, 200)
            self.assertIn("Content-Security-Policy", res.headers)
            self.assertIn("script-src 'self'", res.headers["Content-Security-Policy"])
            self.assertEqual(res.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertEqual(res.headers.get("X-Frame-Options"), "DENY")

    def test_post_comment_form_and_display_via_api(self):
        res = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "Hello, world!"},
            follow_redirects=False,
        )
        self.assertEqual(res.status_code, 302)
        self.assertTrue(res.headers["Location"].endswith("/board"))

        api_res = self.client.get("/api/comments")
        self.assertEqual(api_res.status_code, 200)
        comments = api_res.get_json()
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["name"], "Alice")
        self.assertEqual(comments[0]["message"], "Hello, world!")
        self.assertIsNotNone(comments[0]["created_at"])

    def test_comments_ordered_newest_first(self):
        self.client.post("/post_comment", data={"name": "First", "message": "Msg 1"})
        self.client.post("/post_comment", data={"name": "Second", "message": "Msg 2"})

        comments = self.client.get("/api/comments").get_json()
        self.assertEqual([c["name"] for c in comments], ["Second", "First"])

    def test_validation_rejects_empty_and_overlong_inputs(self):
        invalid_payloads = [
            {"name": "", "message": "Hello"},
            {"name": "   ", "message": "Hello"},
            {"name": "Alice", "message": ""},
            {"name": "Alice", "message": "   "},
            {"name": "A" * 101, "message": "Hello"},
            {"name": "Alice", "message": "M" * 2001},
        ]
        for payload in invalid_payloads:
            res = self.client.post("/post_comment", data=payload)
            self.assertEqual(res.status_code, 400)

        self.assertEqual(self.client.get("/api/comments").get_json(), [])

    def test_api_post_comment(self):
        res = self.client.post(
            "/api/comments",
            json={"name": "Bob", "message": "Posted via API"},
        )
        self.assertEqual(res.status_code, 201)
        body = res.get_json()
        self.assertEqual(body["name"], "Bob")
        self.assertEqual(body["message"], "Posted via API")

        bad_res = self.client.post("/api/comments", json={"name": "", "message": "Hi"})
        self.assertEqual(bad_res.status_code, 400)

    def test_xss_payload_is_escaped_and_script_uses_safe_dom_apis(self):
        xss_name = "<script>alert('name')</script>"
        xss_msg = "<img src=x onerror=alert('msg')>"

        # Reflected XSS check on validation error
        err_res = self.client.post("/post_comment", data={"name": xss_name, "message": ""})
        self.assertEqual(err_res.status_code, 400)
        html = err_res.get_data(as_text=True)
        self.assertNotIn("<script>alert", html)
        self.assertIn("&lt;script&gt;", html)

        # Stored XSS check
        res = self.client.post("/post_comment", data={"name": xss_name, "message": xss_msg})
        self.assertEqual(res.status_code, 302)
        comments = self.client.get("/api/comments").get_json()
        self.assertEqual(comments[0]["name"], xss_name)
        self.assertEqual(comments[0]["message"], xss_msg)

        # Static verification that frontend JS does not use unsafe HTML sinks
        script_path = os.path.join(os.path.dirname(__file__), "static", "script.js")
        with open(script_path, "r", encoding="utf-8") as f:
            js_source = f.read()
        for unsafe_sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            self.assertNotIn(unsafe_sink, js_source)
        self.assertIn("textContent", js_source)

    def test_sql_injection_payload_handled_safely(self):
        sqli = "'); DROP TABLE comments; --"
        res = self.client.post("/post_comment", data={"name": sqli, "message": sqli})
        self.assertEqual(res.status_code, 302)

        comments = self.client.get("/api/comments").get_json()
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["name"], sqli)

    def test_legacy_db_schema_migration(self):
        conn = sqlite3.connect(self.test_db)
        conn.execute(
            "CREATE TABLE comments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, message TEXT NOT NULL)"
        )
        conn.execute("INSERT INTO comments (name, message) VALUES ('Legacy', 'Old post')")
        conn.commit()
        conn.close()

        comments = self.client.get("/api/comments").get_json()
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["name"], "Legacy")
        self.assertEqual(comments[0]["message"], "Old post")


if __name__ == "__main__":
    unittest.main()

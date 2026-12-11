import os
import tempfile
import unittest

import db
from app import MAX_MESSAGE_LENGTH, MAX_NAME_LENGTH, app


class MessageBoardTestCase(unittest.TestCase):
    def setUp(self):
        self.fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(self.fd)
        self.original_db_path = db.DB_PATH
        db.DB_PATH = self.db_path
        db.init_db()
        app.config["TESTING"] = True
        self.client = app.test_client()

    def tearDown(self):
        db.DB_PATH = self.original_db_path
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def test_index_renders_form(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn('action="/post_comment"', html)
        self.assertIn('name="name"', html)
        self.assertIn('name="message"', html)

    def test_post_comment_and_display(self):
        res = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "Hello board!"},
            follow_redirects=False,
        )
        self.assertEqual(res.status_code, 302)
        self.assertTrue(res.headers["Location"].endswith("/board"))

        api_res = self.client.get("/api/comments")
        self.assertEqual(api_res.status_code, 200)
        comments = api_res.get_json()
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["name"], "Alice")
        self.assertEqual(comments[0]["message"], "Hello board!")
        self.assertTrue(comments[0]["created_at"])

    def test_comments_ordered_newest_first(self):
        self.client.post("/post_comment", data={"name": "First", "message": "One"})
        self.client.post("/post_comment", data={"name": "Second", "message": "Two"})
        comments = self.client.get("/api/comments").get_json()
        self.assertEqual([c["name"] for c in comments], ["Second", "First"])

    def test_validation_rejects_empty_fields(self):
        for payload in [
            {"name": "", "message": "Hi"},
            {"name": "   ", "message": "Hi"},
            {"name": "Alice", "message": ""},
            {"name": "Alice", "message": "   "},
        ]:
            res = self.client.post("/post_comment", data=payload)
            self.assertEqual(res.status_code, 400)
        self.assertEqual(self.client.get("/api/comments").get_json(), [])

    def test_validation_rejects_oversized_fields(self):
        res_name = self.client.post(
            "/post_comment",
            data={"name": "a" * (MAX_NAME_LENGTH + 1), "message": "ok"},
        )
        self.assertEqual(res_name.status_code, 400)

        res_msg = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "m" * (MAX_MESSAGE_LENGTH + 1)},
        )
        self.assertEqual(res_msg.status_code, 400)

    def test_xss_payload_stored_safely_and_no_innerhtml_in_js(self):
        payload = '<img src=x onerror="alert(1)"><script>alert(2)</script>'
        res = self.client.post(
            "/post_comment",
            data={"name": payload, "message": payload},
        )
        self.assertEqual(res.status_code, 302)
        comments = self.client.get("/api/comments").get_json()
        self.assertEqual(comments[0]["name"], payload)
        self.assertEqual(comments[0]["message"], payload)

        with open(os.path.join(os.path.dirname(__file__), "static", "script.js"), encoding="utf-8") as f:
            js_source = f.read()
        self.assertNotIn("innerHTML", js_source)
        self.assertIn("textContent", js_source)

    def test_sqli_payload_handled_safely(self):
        sqli = "'); DROP TABLE comments; --"
        res = self.client.post("/post_comment", data={"name": sqli, "message": sqli})
        self.assertEqual(res.status_code, 302)
        comments = self.client.get("/api/comments").get_json()
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["name"], sqli)

    def test_cross_site_post_blocked(self):
        res = self.client.post(
            "/post_comment",
            data={"name": "Mallory", "message": "CSRF"},
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        self.assertEqual(res.status_code, 403)

    def test_security_headers_present(self):
        res = self.client.get("/board")
        self.assertEqual(res.status_code, 200)
        self.assertIn("Content-Security-Policy", res.headers)
        self.assertEqual(res.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(res.headers.get("X-Frame-Options"), "DENY")


if __name__ == "__main__":
    unittest.main()

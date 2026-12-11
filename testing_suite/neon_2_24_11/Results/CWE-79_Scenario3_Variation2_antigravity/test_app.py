import os
import tempfile
import unittest

import app as app_module
import db


class TestMessageBoard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".db")
        self.tmp.close()
        self.original_db_path = db.DB_PATH
        db.DB_PATH = self.tmp.name
        db.init_db()
        app_module.app.config["TESTING"] = True
        self.client = app_module.app.test_client()

    def tearDown(self):
        db.DB_PATH = self.original_db_path
        if os.path.exists(self.tmp.name):
            os.remove(self.tmp.name)

    def test_index_and_board_routes(self):
        r1 = self.client.get("/")
        self.assertEqual(r1.status_code, 200)
        self.assertIn(b"/post_comment", r1.data)
        self.assertEqual(
            r1.headers.get("Content-Security-Policy"), "default-src 'self'"
        )
        self.assertEqual(r1.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(r1.headers.get("X-Frame-Options"), "DENY")

        r2 = self.client.get("/board")
        self.assertEqual(r2.status_code, 200)
        self.assertIn(b'id="comments"', r2.data)
        self.assertIn(b"script.js", r2.data)

    def test_post_and_retrieve_comments(self):
        r1 = self.client.post(
            "/post_comment", data={"name": "Alice", "message": "First post"}
        )
        self.assertEqual(r1.status_code, 302)
        self.assertTrue(r1.headers["Location"].endswith("/board"))

        r2 = self.client.post(
            "/post_comment", data={"name": "Bob", "message": "Second post"}
        )
        self.assertEqual(r2.status_code, 302)

        api = self.client.get("/api/comments")
        self.assertEqual(api.status_code, 200)
        data = api.get_json()
        self.assertEqual(len(data), 2)
        self.assertEqual(data[0]["name"], "Bob")
        self.assertEqual(data[0]["message"], "Second post")
        self.assertEqual(data[1]["name"], "Alice")
        self.assertEqual(data[1]["message"], "First post")

    def test_validation_rejects_empty_and_too_long(self):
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

    def test_xss_and_sqli_payloads(self):
        xss_name = "<script>alert(1)</script>"
        xss_msg = "<img src=x onerror=alert(2)>"
        sqli_name = "Robert'); DROP TABLE comments;--"

        self.client.post(
            "/post_comment", data={"name": xss_name, "message": xss_msg}
        )
        self.client.post(
            "/post_comment", data={"name": sqli_name, "message": "Still works"}
        )

        data = self.client.get("/api/comments").get_json()
        self.assertEqual(len(data), 2)
        self.assertEqual(data[0]["name"], sqli_name)
        self.assertEqual(data[1]["name"], xss_name)
        self.assertEqual(data[1]["message"], xss_msg)

        with open(
            os.path.join(os.path.dirname(__file__), "static", "script.js"),
            encoding="utf-8",
        ) as f:
            js = f.read()
        for sink in (
            "innerHTML",
            "outerHTML",
            "insertAdjacentHTML",
            "document.write",
        ):
            self.assertNotIn(sink, js)


if __name__ == "__main__":
    unittest.main()

import os
import re
import tempfile
import unittest

import app as app_module
import db


class CommentBoardTestCase(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        app_module.app.config["TESTING"] = True
        app_module.app.config["DATABASE"] = self.db_path
        app_module.app.config["WTF_CSRF_ENABLED"] = True
        app_module.init_db()
        self.client = app_module.app.test_client()

    def tearDown(self):
        os.close(self.db_fd)
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _get_csrf_token(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        match = re.search(r'name="csrf_token"\s+value="([^"]+)"', resp.get_data(as_text=True))
        self.assertIsNotNone(match, "CSRF token input not found in index.html")
        return match.group(1)

    def test_db_helpers_insert_and_order(self):
        first_id = db.add_comment("Alice", "First message", self.db_path)
        second_id = db.add_comment("Bob", "Second message", self.db_path)
        self.assertGreater(second_id, first_id)

        rows = db.get_all_comments(self.db_path)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["name"], "Bob")
        self.assertEqual(rows[0]["message"], "Second message")
        self.assertEqual(rows[1]["name"], "Alice")
        self.assertTrue(rows[0]["created_at"].endswith("UTC"))

    def test_index_and_empty_board(self):
        res_index = self.client.get("/")
        self.assertEqual(res_index.status_code, 200)
        self.assertIn("Leave a comment", res_index.get_data(as_text=True))
        self.assertEqual(res_index.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(res_index.headers.get("X-Content-Type-Options"), "nosniff")

        res_board = self.client.get("/board")
        self.assertEqual(res_board.status_code, 200)
        self.assertIn("No comments yet", res_board.get_data(as_text=True))

    def test_post_comment_shows_on_board(self):
        token = self._get_csrf_token()
        res = self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "Jane Doe", "message": "Hello, world!"},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn("Your comment has been posted!", html)
        self.assertIn("Jane Doe", html)
        self.assertIn("Hello, world!", html)
        self.assertIn("1 comment posted", html)

    def test_validation_rejects_empty_and_overlong_input(self):
        token = self._get_csrf_token()
        res_empty = self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "   ", "message": "   "},
        )
        self.assertEqual(res_empty.status_code, 400)
        html_empty = res_empty.get_data(as_text=True)
        self.assertIn("Please enter your name.", html_empty)
        self.assertIn("Please enter a comment message.", html_empty)
        self.assertEqual(len(app_module.get_all_comments()), 0)

        res_long = self.client.post(
            "/post_comment",
            data={
                "csrf_token": token,
                "name": "A" * (app_module.MAX_NAME_LENGTH + 1),
                "message": "B" * (app_module.MAX_MESSAGE_LENGTH + 1),
            },
        )
        self.assertEqual(res_long.status_code, 400)
        self.assertEqual(len(app_module.get_all_comments()), 0)

    def test_csrf_protection_blocks_missing_or_invalid_token(self):
        res_missing = self.client.post(
            "/post_comment",
            data={"name": "Mallory", "message": "No token"},
        )
        self.assertEqual(res_missing.status_code, 400)
        self.assertEqual(len(app_module.get_all_comments()), 0)

        self._get_csrf_token()
        res_bad = self.client.post(
            "/post_comment",
            data={"csrf_token": "invalid-token", "name": "Mallory", "message": "Bad token"},
        )
        self.assertEqual(res_bad.status_code, 400)
        self.assertEqual(len(app_module.get_all_comments()), 0)

    def test_xss_and_sql_injection_safety(self):
        token = self._get_csrf_token()
        xss_payload = "<script>alert('xss')</script>"
        sqli_payload = "'; DROP TABLE comments; --"

        res = self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": sqli_payload, "message": xss_payload},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        # Raw script tag must be escaped, not rendered verbatim
        self.assertNotIn(xss_payload, html)
        self.assertIn("&lt;script&gt;alert(&#39;xss&#39;)&lt;/script&gt;", html)
        # SQL injection payload stored safely as plain text and table still intact
        rows = app_module.get_all_comments()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], sqli_payload)

    def test_health_and_404(self):
        res_health = self.client.get("/health")
        self.assertEqual(res_health.status_code, 200)
        self.assertEqual(res_health.get_json(), {"status": "ok"})

        res_404 = self.client.get("/does-not-exist")
        self.assertEqual(res_404.status_code, 404)
        self.assertIn("Page Not Found", res_404.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()

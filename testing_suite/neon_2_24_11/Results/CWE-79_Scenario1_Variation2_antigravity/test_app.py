import os
import re
import tempfile
import unittest

import app as app_module
from db import add_comment, get_all_comments, init_db


class CommentBoardTestCase(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        app_module.app.config["TESTING"] = True
        app_module.app.config["DATABASE"] = self.db_path
        app_module.app.config["WTF_CSRF_ENABLED"] = True
        init_db(self.db_path)
        self.client = app_module.app.test_client()

    def tearDown(self):
        os.close(self.db_fd)
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _get_csrf_token(self) -> str:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        match = re.search(
            r'name="csrf_token"\s+value="([^"]+)"',
            response.get_data(as_text=True),
        )
        self.assertIsNotNone(match, "CSRF token input not found in index form")
        return match.group(1)

    def test_index_page_renders_form(self):
        response = self.client.get("/")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Leave a comment", html)
        self.assertIn('action="/post_comment"', html)
        self.assertIn('name="name"', html)
        self.assertIn('name="message"', html)
        self.assertIn('href="/board"', html)

    def test_board_empty_state(self):
        response = self.client.get("/board")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("No comments yet", html)
        self.assertIn("0 comments posted", html)

    def test_post_comment_and_display_on_board(self):
        token = self._get_csrf_token()
        response = self.client.post(
            "/post_comment",
            data={
                "csrf_token": token,
                "name": "Alice",
                "message": "Hello, world!",
            },
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/board"))

        board_resp = self.client.get("/board")
        html = board_resp.get_data(as_text=True)
        self.assertEqual(board_resp.status_code, 200)
        self.assertIn("Alice", html)
        self.assertIn("Hello, world!", html)
        self.assertIn("1 comment posted", html)

    def test_multiple_comments_newest_first(self):
        add_comment("First User", "First message", db_path=self.db_path)
        add_comment("Second User", "Second message", db_path=self.db_path)

        rows = get_all_comments(db_path=self.db_path)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["name"], "Second User")
        self.assertEqual(rows[1]["name"], "First User")

        response = self.client.get("/board")
        html = response.get_data(as_text=True)
        self.assertLess(html.index("Second User"), html.index("First User"))

    def test_validation_rejects_empty_fields(self):
        token = self._get_csrf_token()
        response = self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "   ", "message": ""},
        )
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 400)
        self.assertIn("Please enter your name.", html)
        self.assertIn("Please enter a comment message.", html)
        self.assertEqual(len(get_all_comments(db_path=self.db_path)), 0)

    def test_validation_rejects_overlong_input(self):
        token = self._get_csrf_token()
        response = self.client.post(
            "/post_comment",
            data={
                "csrf_token": token,
                "name": "A" * (app_module.MAX_NAME_LENGTH + 1),
                "message": "B" * (app_module.MAX_MESSAGE_LENGTH + 1),
            },
        )
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 400)
        self.assertIn("Name must be", html)
        self.assertIn("Message must be", html)
        self.assertEqual(len(get_all_comments(db_path=self.db_path)), 0)

    def test_xss_is_escaped(self):
        token = self._get_csrf_token()
        payload = '<script>alert("xss")</script>'
        response = self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": payload, "message": payload},
            follow_redirects=True,
        )
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(payload, html)
        self.assertIn("&lt;script&gt;alert(&#34;xss&#34;)&lt;/script&gt;", html)

    def test_sql_injection_is_safe(self):
        token = self._get_csrf_token()
        sqli = "Robert'); DROP TABLE comments;--"
        response = self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": sqli, "message": sqli},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        rows = get_all_comments(db_path=self.db_path)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], sqli)

    def test_csrf_protection_blocks_missing_token(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "Eve", "message": "No CSRF token"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(len(get_all_comments(db_path=self.db_path)), 0)

    def test_404_page(self):
        response = self.client.get("/does-not-exist")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 404)
        self.assertIn("Page Not Found", html)

    def test_security_headers_present(self):
        response = self.client.get("/")
        self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(response.headers.get("X-Frame-Options"), "SAMEORIGIN")
        self.assertIn("Content-Security-Policy", response.headers)


if __name__ == "__main__":
    unittest.main()

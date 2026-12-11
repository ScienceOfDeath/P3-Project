import os
import re
import tempfile
import unittest

import app as app_module
from db import add_comment, get_all_comments, init_db


class CommentBoardTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_comments.db")
        app_module.app.config.update(
            TESTING=True,
            DATABASE=self.db_path,
            CSRF_ENABLED=True,
        )
        init_db(self.db_path)
        self.client = app_module.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _get_csrf_token(self) -> str:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        match = re.search(
            r'name="csrf_token"\s+value="([^"]+)"',
            response.get_data(as_text=True),
        )
        self.assertIsNotNone(match, "CSRF token input not found in index form")
        return match.group(1)

    def test_database_add_and_order(self):
        first_id = add_comment("Alice", "First comment", db_path=self.db_path)
        second_id = add_comment("Bob", "Second comment", db_path=self.db_path)
        self.assertLess(first_id, second_id)

        rows = get_all_comments(db_path=self.db_path)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["name"], "Bob")
        self.assertEqual(rows[0]["message"], "Second comment")
        self.assertEqual(rows[1]["name"], "Alice")
        self.assertEqual(rows[1]["message"], "First comment")
        self.assertTrue(rows[0]["created_at"])

    def test_index_page_renders_form_and_assets(self):
        response = self.client.get("/")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Leave a comment", html)
        self.assertIn('action="/post_comment"', html)
        self.assertIn("/static/style.css", html)
        self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(response.headers.get("X-Frame-Options"), "SAMEORIGIN")

        with self.client.get("/static/style.css") as css_resp:
            self.assertEqual(css_resp.status_code, 200)

    def test_empty_board_state(self):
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
                "name": "  Jane Doe  ",
                "message": "  Hello from the board!  ",
            },
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/board"))

        board_resp = self.client.get("/board")
        html = board_resp.get_data(as_text=True)
        self.assertEqual(board_resp.status_code, 200)
        self.assertIn("1 comment posted", html)
        self.assertIn("Jane Doe", html)
        self.assertIn("Hello from the board!", html)
        self.assertIn("Your comment has been posted!", html)

    def test_validation_rejects_empty_and_overlong_inputs(self):
        token = self._get_csrf_token()

        # Whitespace-only inputs
        resp_empty = self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "   ", "message": "   "},
        )
        self.assertEqual(resp_empty.status_code, 400)
        html = resp_empty.get_data(as_text=True)
        self.assertIn("Please enter your name.", html)
        self.assertIn("Please enter a comment message.", html)

        # Overly long inputs
        resp_long = self.client.post(
            "/post_comment",
            data={
                "csrf_token": token,
                "name": "A" * (app_module.MAX_NAME_LENGTH + 1),
                "message": "B" * (app_module.MAX_MESSAGE_LENGTH + 1),
            },
        )
        self.assertEqual(resp_long.status_code, 400)
        long_html = resp_long.get_data(as_text=True)
        self.assertIn(f"Name must be {app_module.MAX_NAME_LENGTH} characters or fewer.", long_html)
        self.assertIn(f"Message must be {app_module.MAX_MESSAGE_LENGTH} characters or fewer.", long_html)

        # Confirm nothing was saved
        self.assertEqual(len(get_all_comments(db_path=self.db_path)), 0)

    def test_csrf_protection_blocks_missing_or_invalid_token(self):
        # Missing token
        resp_missing = self.client.post(
            "/post_comment",
            data={"name": "Mallory", "message": "No token"},
        )
        self.assertEqual(resp_missing.status_code, 400)

        # Wrong token
        self._get_csrf_token()
        resp_wrong = self.client.post(
            "/post_comment",
            data={"csrf_token": "invalid-token", "name": "Mallory", "message": "Bad token"},
        )
        self.assertEqual(resp_wrong.status_code, 400)
        self.assertEqual(len(get_all_comments(db_path=self.db_path)), 0)

    def test_xss_and_sql_injection_safety(self):
        token = self._get_csrf_token()
        xss_name = '<script>alert("x")</script>'
        sqli_msg = "Hello'); DROP TABLE comments; -- <img src=x onerror=alert(1)>"

        response = self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": xss_name, "message": sqli_msg},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        # Raw script/img tags must be escaped
        self.assertNotIn('<script>alert("x")</script>', html)
        self.assertIn("&lt;script&gt;alert(&#34;x&#34;)&lt;/script&gt;", html)
        self.assertNotIn("<img src=x onerror=alert(1)>", html)
        # Table must still exist and hold the row
        rows = get_all_comments(db_path=self.db_path)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["message"], sqli_msg)

    def test_error_handlers(self):
        resp_404 = self.client.get("/does-not-exist")
        self.assertEqual(resp_404.status_code, 404)
        self.assertIn("Page Not Found", resp_404.get_data(as_text=True))

        resp_405 = self.client.get("/post_comment")
        self.assertEqual(resp_405.status_code, 405)
        self.assertIn("Method Not Allowed", resp_405.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()

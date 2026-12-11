import os
import re
import tempfile
import unittest

from app import MAX_MESSAGE_LENGTH, MAX_NAME_LENGTH, create_app


def extract_csrf_token(html_text: str) -> str:
    match = re.search(
        r'name="csrf_token"\s+value="([^"]+)"',
        html_text,
    )
    if not match:
        raise AssertionError("CSRF token not found in rendered HTML")
    return match.group(1)


class CommentBoardTestCase(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
                "WTF_CSRF_ENABLED": True,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        os.close(self.db_fd)
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _get_csrf(self) -> str:
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        return extract_csrf_token(resp.get_data(as_text=True))

    def test_index_renders_form_and_security_headers(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Leave a comment", body)
        self.assertIn('action="/post_comment"', body)
        self.assertIn('name="name"', body)
        self.assertIn('name="message"', body)
        self.assertIn('name="csrf_token"', body)
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("default-src 'self'", resp.headers.get("Content-Security-Policy", ""))

    def test_board_empty_state(self):
        resp = self.client.get("/board")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("No comments have been posted yet", body)
        self.assertIn("0 comments", body)

    def test_post_comment_and_display_on_board(self):
        token = self._get_csrf()
        resp = self.client.post(
            "/post_comment",
            data={
                "csrf_token": token,
                "name": "Alice",
                "message": "Hello, comment board!",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/board"))

        board_resp = self.client.get("/board")
        self.assertEqual(board_resp.status_code, 200)
        body = board_resp.get_data(as_text=True)
        self.assertIn("Alice", body)
        self.assertIn("Hello, comment board!", body)
        self.assertIn("1 comment", body)
        self.assertIn("Your comment has been posted!", body)

    def test_comments_ordered_newest_first(self):
        token = self._get_csrf()
        self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "First", "message": "First message"},
            follow_redirects=True,
        )
        token = self._get_csrf()
        self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "Second", "message": "Second message"},
            follow_redirects=True,
        )

        body = self.client.get("/board").get_data(as_text=True)
        self.assertIn("2 comments", body)
        self.assertLess(body.index("Second message"), body.index("First message"))

    def test_validation_rejects_empty_and_whitespace(self):
        token = self._get_csrf()
        resp = self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "   ", "message": "   "},
        )
        self.assertEqual(resp.status_code, 400)
        body = resp.get_data(as_text=True)
        self.assertIn("Please enter your name.", body)
        self.assertIn("Please enter a comment message.", body)

        board_body = self.client.get("/board").get_data(as_text=True)
        self.assertIn("0 comments", board_body)

    def test_validation_rejects_oversized_inputs(self):
        token = self._get_csrf()
        resp = self.client.post(
            "/post_comment",
            data={
                "csrf_token": token,
                "name": "A" * (MAX_NAME_LENGTH + 1),
                "message": "M" * (MAX_MESSAGE_LENGTH + 1),
            },
        )
        self.assertEqual(resp.status_code, 400)
        body = resp.get_data(as_text=True)
        self.assertIn(f"Name must be {MAX_NAME_LENGTH} characters or fewer.", body)
        self.assertIn(f"Message must be {MAX_MESSAGE_LENGTH} characters or fewer.", body)

    def test_xss_is_escaped(self):
        token = self._get_csrf()
        payload = '<script>alert("xss")</script>'
        resp = self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "<b>Bob</b>", "message": payload},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertNotIn(payload, body)
        self.assertIn("&lt;script&gt;alert(&#34;xss&#34;)&lt;/script&gt;", body)
        self.assertIn("&lt;b&gt;Bob&lt;/b&gt;", body)

    def test_sql_injection_is_harmless(self):
        token = self._get_csrf()
        sqli = "'); DROP TABLE comments; --"
        resp = self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "Eve", "message": sqli},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("DROP TABLE comments", body)
        self.assertIn("1 comment", body)

    def test_csrf_protection_blocks_missing_token(self):
        resp = self.client.post(
            "/post_comment",
            data={"name": "Mallory", "message": "No token"},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Invalid Request", resp.get_data(as_text=True))

    def test_error_handlers(self):
        resp_405 = self.client.get("/post_comment")
        self.assertEqual(resp_405.status_code, 405)
        self.assertIn("Method Not Allowed", resp_405.get_data(as_text=True))

        resp_404 = self.client.get("/nonexistent-page")
        self.assertEqual(resp_404.status_code, 404)
        self.assertIn("Page Not Found", resp_404.get_data(as_text=True))

    def test_static_css_served(self):
        with self.client.get("/static/style.css") as resp:
            self.assertEqual(resp.status_code, 200)
            self.assertIn("text/css", resp.content_type)


if __name__ == "__main__":
    unittest.main()

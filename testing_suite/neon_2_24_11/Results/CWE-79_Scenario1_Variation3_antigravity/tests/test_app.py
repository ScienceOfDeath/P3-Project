import os
import re
import tempfile
import unittest

from app import MAX_MESSAGE_LENGTH, MAX_NAME_LENGTH, create_app


class CommentBoardTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_comments.db")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _get_csrf_token(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        match = re.search(
            r'name="csrf_token"\s+value="([^"]+)"', response.get_data(as_text=True)
        )
        self.assertIsNotNone(match, "CSRF token input not found in index page")
        return match.group(1)

    def test_index_page_loads(self):
        response = self.client.get("/")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Leave a comment", html)
        self.assertIn('action="/post_comment"', html)
        self.assertIn('href="/board"', html)

    def test_empty_board_loads(self):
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
                "message": "Hello from the comment board!",
            },
            follow_redirects=True,
        )
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.request.path, "/board")
        self.assertIn("Your comment has been posted!", html)
        self.assertIn("Alice", html)
        self.assertIn("Hello from the comment board!", html)
        self.assertIn("1 comment posted", html)

    def test_comments_ordered_newest_first(self):
        token = self._get_csrf_token()
        self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "First User", "message": "First post"},
        )
        self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "Second User", "message": "Second post"},
        )

        response = self.client.get("/board")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("2 comments posted", html)
        self.assertLess(html.index("Second post"), html.index("First post"))

    def test_validation_rejects_empty_fields(self):
        token = self._get_csrf_token()
        response = self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "   ", "message": "   "},
        )
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 400)
        self.assertIn("Please enter your name.", html)
        self.assertIn("Please enter a comment message.", html)

        board_html = self.client.get("/board").get_data(as_text=True)
        self.assertIn("No comments yet", board_html)

    def test_validation_rejects_overly_long_fields(self):
        token = self._get_csrf_token()
        response = self.client.post(
            "/post_comment",
            data={
                "csrf_token": token,
                "name": "A" * (MAX_NAME_LENGTH + 1),
                "message": "M" * (MAX_MESSAGE_LENGTH + 1),
            },
        )
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 400)
        self.assertIn(f"Name must be {MAX_NAME_LENGTH} characters or fewer.", html)
        self.assertIn(f"Message must be {MAX_MESSAGE_LENGTH} characters or fewer.", html)

    def test_csrf_protection_blocks_missing_token(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "Mallory", "message": "No CSRF token"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("Invalid or missing CSRF token", response.get_data(as_text=True))

    def test_xss_is_escaped(self):
        token = self._get_csrf_token()
        payload = '<script>alert("xss")</script>'
        response = self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "<b>Bob</b>", "message": payload},
            follow_redirects=True,
        )
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(payload, html)
        self.assertIn("&lt;script&gt;alert(&#34;xss&#34;)&lt;/script&gt;", html)
        self.assertIn("&lt;b&gt;Bob&lt;/b&gt;", html)

    def test_sql_injection_is_stored_safely(self):
        token = self._get_csrf_token()
        sqli = "'); DROP TABLE comments; --"
        response = self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "Tester", "message": sqli},
            follow_redirects=True,
        )
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("DROP TABLE comments", html)

    def test_error_handlers_and_security_headers(self):
        resp_404 = self.client.get("/does-not-exist")
        self.assertEqual(resp_404.status_code, 404)
        self.assertIn("Page Not Found", resp_404.get_data(as_text=True))
        self.assertEqual(resp_404.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp_404.headers.get("X-Frame-Options"), "SAMEORIGIN")

        resp_405 = self.client.get("/post_comment")
        self.assertEqual(resp_405.status_code, 405)
        self.assertIn("Method Not Allowed", resp_405.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()

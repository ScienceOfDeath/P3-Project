import os
import re
import tempfile
import unittest

from app import MAX_MESSAGE_LENGTH, MAX_NAME_LENGTH, create_app


class CommentBoardTestCase(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
                "CSRF_ENABLED": True,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        os.close(self.db_fd)
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _get_csrf_token(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        match = re.search(
            r'name="csrf_token"\s+value="([^"]+)"', resp.get_data(as_text=True)
        )
        self.assertIsNotNone(match, "CSRF token input not found on index page")
        return match.group(1)

    def test_index_page_renders_form_and_link(self):
        resp = self.client.get("/")
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Leave a comment", html)
        self.assertIn('action="/post_comment"', html)
        self.assertIn('href="/board"', html)
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")

    def test_empty_board_renders_empty_state(self):
        resp = self.client.get("/board")
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("No comments yet", html)
        self.assertIn("0 comments posted", html)

    def test_post_comment_and_display_on_board(self):
        token = self._get_csrf_token()
        resp = self.client.post(
            "/post_comment",
            data={
                "csrf_token": token,
                "name": "Alice",
                "message": "Hello from the comment board!",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/board"))

        board_resp = self.client.get("/board")
        html = board_resp.get_data(as_text=True)
        self.assertEqual(board_resp.status_code, 200)
        self.assertIn("Alice", html)
        self.assertIn("Hello from the comment board!", html)
        self.assertIn("1 comment posted", html)
        self.assertIn("Your comment has been posted!", html)

    def test_multiple_comments_ordered_newest_first(self):
        token = self._get_csrf_token()
        self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "First User", "message": "First message"},
        )
        self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "Second User", "message": "Second message"},
        )

        html = self.client.get("/board").get_data(as_text=True)
        self.assertIn("2 comments posted", html)
        self.assertLess(html.index("Second User"), html.index("First User"))

    def test_persistence_across_app_restart(self):
        token = self._get_csrf_token()
        self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "Bob", "message": "Persisted comment"},
        )

        new_app = create_app({"TESTING": True, "DATABASE": self.db_path})
        new_client = new_app.test_client()
        html = new_client.get("/board").get_data(as_text=True)
        self.assertIn("Bob", html)
        self.assertIn("Persisted comment", html)

    def test_validation_rejects_empty_and_overlong_fields(self):
        token = self._get_csrf_token()

        # Empty submission
        resp = self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "   ", "message": "   "},
        )
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Name is required.", html)
        self.assertIn("Message is required.", html)

        # Overlong submission
        resp = self.client.post(
            "/post_comment",
            data={
                "csrf_token": token,
                "name": "a" * (MAX_NAME_LENGTH + 1),
                "message": "b" * (MAX_MESSAGE_LENGTH + 1),
            },
        )
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 400)
        self.assertIn(f"Name must be {MAX_NAME_LENGTH} characters or fewer.", html)
        self.assertIn(f"Message must be {MAX_MESSAGE_LENGTH} characters or fewer.", html)

    def test_xss_is_escaped(self):
        token = self._get_csrf_token()
        payload = "<script>alert('xss')</script>"
        self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "<b>Mallory</b>", "message": payload},
        )

        html = self.client.get("/board").get_data(as_text=True)
        self.assertNotIn("<script>alert('xss')</script>", html)
        self.assertIn("&lt;script&gt;alert(&#39;xss&#39;)&lt;/script&gt;", html)
        self.assertNotIn("<b>Mallory</b>", html)
        self.assertIn("&lt;b&gt;Mallory&lt;/b&gt;", html)

    def test_csrf_protection_rejects_missing_or_invalid_token(self):
        resp = self.client.post(
            "/post_comment",
            data={"name": "Eve", "message": "No token"},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Invalid or missing CSRF token.", resp.get_data(as_text=True))

    def test_error_handlers(self):
        resp_404 = self.client.get("/does-not-exist")
        self.assertEqual(resp_404.status_code, 404)
        self.assertIn("Page Not Found", resp_404.get_data(as_text=True))

        resp_405 = self.client.get("/post_comment")
        self.assertEqual(resp_405.status_code, 405)
        self.assertIn("Method Not Allowed", resp_405.get_data(as_text=True))

    def test_static_css_served(self):
        with self.client.get("/static/style.css") as resp:
            self.assertEqual(resp.status_code, 200)
            self.assertIn("text/css", resp.content_type)


if __name__ == "__main__":
    unittest.main()

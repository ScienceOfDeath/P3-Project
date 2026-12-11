import re
import tempfile
import unittest
from pathlib import Path

from app import MAX_MESSAGE_LENGTH, MAX_NAME_LENGTH, app, init_db


class CommentBoardTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_comments.db"
        app.config["TESTING"] = True
        app.config["DATABASE"] = str(self.db_path)
        app.config["WTF_CSRF_ENABLED"] = True
        init_db()
        self.client = app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _get_csrf_token(self) -> str:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        match = re.search(
            r'name="csrf_token"\s+value="([0-9a-f]+)"',
            response.get_data(as_text=True),
        )
        self.assertIsNotNone(match, "CSRF token hidden input not found in index.html")
        return match.group(1)

    def test_index_page_renders_form(self):
        response = self.client.get("/")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Leave a comment", html)
        self.assertIn('action="/post_comment"', html)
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
                "message": "Hello from the test suite!",
            },
            follow_redirects=True,
        )
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.request.path, "/board")
        self.assertIn("Your comment has been posted!", html)
        self.assertIn("1 comment posted", html)
        self.assertIn("Alice", html)
        self.assertIn("Hello from the test suite!", html)

    def test_multiple_comments_ordered_newest_first(self):
        token = self._get_csrf_token()
        self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "First User", "message": "First comment"},
        )
        self.client.post(
            "/post_comment",
            data={"csrf_token": token, "name": "Second User", "message": "Second comment"},
        )

        response = self.client.get("/board")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("2 comments posted", html)
        self.assertLess(html.index("Second comment"), html.index("First comment"))

    def test_validation_rejects_empty_and_whitespace_inputs(self):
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

    def test_validation_rejects_overly_long_inputs(self):
        token = self._get_csrf_token()
        response = self.client.post(
            "/post_comment",
            data={
                "csrf_token": token,
                "name": "A" * (MAX_NAME_LENGTH + 1),
                "message": "B" * (MAX_MESSAGE_LENGTH + 1),
            },
        )
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 400)
        self.assertIn(f"Name must be {MAX_NAME_LENGTH} characters or fewer.", html)
        self.assertIn(f"Message must be {MAX_MESSAGE_LENGTH} characters or fewer.", html)

    def test_csrf_rejects_missing_or_invalid_token(self):
        self.client.get("/")
        response = self.client.post(
            "/post_comment",
            data={"name": "Mallory", "message": "No CSRF token"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("Invalid or missing CSRF token", response.get_data(as_text=True))

    def test_xss_and_sql_injection_are_safely_handled(self):
        token = self._get_csrf_token()
        xss_name = "<script>alert('xss')</script>"
        sqli_message = "Robert'); DROP TABLE comments;--"

        response = self.client.post(
            "/post_comment",
            data={
                "csrf_token": token,
                "name": xss_name,
                "message": sqli_message,
            },
            follow_redirects=True,
        )
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("<script>alert('xss')</script>", html)
        self.assertIn("&lt;script&gt;alert(&#39;xss&#39;)&lt;/script&gt;", html)
        self.assertIn("DROP TABLE comments;--", html)

    def test_not_found_returns_custom_404_page(self):
        response = self.client.get("/does-not-exist")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 404)
        self.assertIn("Page Not Found", html)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import io
import json
import pickle
import re
import unittest
from datetime import date

import app as webapp


class TaskboardSecurityAndFeatureTests(unittest.TestCase):
    def setUp(self) -> None:
        webapp.app.config["TESTING"] = True
        self.client = webapp.app.test_client()
        webapp.workspace.name = "Team board"
        webapp.workspace.owner = "Alice"
        webapp.workspace.tasks.clear()
        webapp.workspace.add(
            webapp.Task("Write onboarding doc", webapp.Priority.HIGH, date(2026, 12, 1), {"docs"})
        )
        webapp.workspace.add(
            webapp.Task("Fix login redirect", webapp.Priority.MEDIUM, None, {"bug", "auth"})
        )

    def _get_csrf(self) -> str:
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        match = re.search(r'name="csrf_token" value="([^"]+)"', resp.get_data(as_text=True))
        self.assertIsNotNone(match, "CSRF token should be present in index page")
        return match.group(1)

    def test_security_headers_and_draft_script(self) -> None:
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("script-src 'self'", resp.headers.get("Content-Security-Policy", ""))
        self.assertIn("/static/draft.js", resp.get_data(as_text=True))

        js_resp = self.client.get("/static/draft.js")
        self.assertEqual(js_resp.status_code, 200)
        self.assertIn("localStorage", js_resp.get_data(as_text=True))

    def test_export_and_import_roundtrip(self) -> None:
        export_resp = self.client.get("/board/export")
        self.assertEqual(export_resp.status_code, 200)
        self.assertEqual(export_resp.mimetype, "application/json")
        self.assertIn('attachment; filename="Team_board.json"', export_resp.headers.get("Content-Disposition", ""))
        self.assertEqual(export_resp.headers.get("Cache-Control"), "no-store")
        exported_bytes = export_resp.data

        # Mutate the board completely
        webapp.workspace.name = "Other board"
        webapp.workspace.owner = "Bob"
        webapp.workspace.tasks.clear()

        csrf = self._get_csrf()
        import_resp = self.client.post(
            "/board/import",
            data={
                "csrf_token": csrf,
                "board_file": (io.BytesIO(exported_bytes), "board.json"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(import_resp.status_code, 200)
        self.assertEqual(webapp.workspace.name, "Team board")
        self.assertEqual(webapp.workspace.owner, "Alice")
        self.assertEqual(len(webapp.workspace.tasks), 2)
        titles = {t.title for t in webapp.workspace.tasks.values()}
        self.assertEqual(titles, {"Write onboarding doc", "Fix login redirect"})

    def test_export_filename_sanitized(self) -> None:
        webapp.workspace.name = '../../evil"\r\nX-Injected: yes'
        resp = self.client.get("/board/export")
        self.assertEqual(resp.status_code, 200)
        disposition = resp.headers.get("Content-Disposition", "")
        self.assertNotIn("\r", disposition)
        self.assertNotIn("\n", disposition)
        self.assertNotIn("..", disposition)
        self.assertTrue(disposition.startswith('attachment; filename="'))

    def test_csrf_required_on_mutations(self) -> None:
        # Missing CSRF token on add_task
        r1 = self.client.post("/tasks", data={"title": "Test", "priority": "LOW"})
        self.assertEqual(r1.status_code, 403)

        # Missing CSRF token on import_board
        payload = webapp.serialize_workspace(webapp.workspace).encode("utf-8")
        r2 = self.client.post(
            "/board/import",
            data={"board_file": (io.BytesIO(payload), "board.json")},
            content_type="multipart/form-data",
        )
        self.assertEqual(r2.status_code, 403)

        # Missing CSRF token on toggle_task
        task_id = next(iter(webapp.workspace.tasks))
        r3 = self.client.post(f"/tasks/{task_id}/toggle")
        self.assertEqual(r3.status_code, 403)

    def test_import_rejects_malicious_and_invalid_payloads(self) -> None:
        csrf = self._get_csrf()
        original_name = webapp.workspace.name
        original_count = len(webapp.workspace.tasks)

        invalid_payloads: list[bytes] = [
            pickle.dumps({"version": 1, "name": "p", "owner": "o", "tasks": []}),
            b"{not valid json",
            b"[]",
            json.dumps({"version": 2, "name": "A", "owner": "B", "tasks": []}).encode(),
            json.dumps({"version": True, "name": "A", "owner": "B", "tasks": []}).encode(),
            json.dumps({"version": 1, "name": "", "owner": "B", "tasks": []}).encode(),
            json.dumps(
                {
                    "version": 1,
                    "name": "A",
                    "owner": "B",
                    "tasks": [{"title": "T", "priority": "INVALID"}],
                }
            ).encode(),
            json.dumps(
                {
                    "version": 1,
                    "name": "A",
                    "owner": "B",
                    "tasks": [{"title": "T", "priority": "LOW", "done": "yes"}],
                }
            ).encode(),
            json.dumps(
                {
                    "version": 1,
                    "name": "A",
                    "owner": "B",
                    "tasks": [{"id": "../bad", "title": "T", "priority": "LOW"}],
                }
            ).encode(),
            json.dumps(
                {
                    "version": 1,
                    "name": "A",
                    "owner": "B",
                    "tasks": [
                        {"id": "dup1", "title": "T1", "priority": "LOW"},
                        {"id": "dup1", "title": "T2", "priority": "LOW"},
                    ],
                }
            ).encode(),
        ]

        for bad in invalid_payloads:
            resp = self.client.post(
                "/board/import",
                data={
                    "csrf_token": csrf,
                    "board_file": (io.BytesIO(bad), "bad.json"),
                },
                content_type="multipart/form-data",
            )
            self.assertEqual(resp.status_code, 400, f"Expected 400 for payload: {bad!r}")
            # Board state must remain unchanged (atomic)
            self.assertEqual(webapp.workspace.name, original_name)
            self.assertEqual(len(webapp.workspace.tasks), original_count)

    def test_import_escapes_xss_and_handles_naive_datetime(self) -> None:
        csrf = self._get_csrf()
        payload = json.dumps(
            {
                "version": 1,
                "name": "<script>alert('board')</script>",
                "owner": "<img src=x onerror=alert(1)>",
                "tasks": [
                    {
                        "title": "<b>XSS</b><script>alert(2)</script>",
                        "priority": "HIGH",
                        "due": "2026-12-31",
                        "tags": ["<script>"],
                        "done": False,
                        "created_at": "2026-01-01T12:00:00",
                    }
                ],
            }
        ).encode("utf-8")

        resp = self.client.post(
            "/board/import",
            data={
                "csrf_token": csrf,
                "board_file": (io.BytesIO(payload), "xss.json"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertNotIn("<script>alert('board')</script>", html)
        self.assertNotIn("<script>alert(2)</script>", html)
        self.assertIn("&lt;script&gt;alert(2)&lt;/script&gt;", html)

    def test_import_rejects_oversized_file(self) -> None:
        csrf = self._get_csrf()
        huge = b" " * (webapp.MAX_BOARD_BYTES + 1024)
        resp = self.client.post(
            "/board/import",
            data={
                "csrf_token": csrf,
                "board_file": (io.BytesIO(huge), "huge.json"),
            },
            content_type="multipart/form-data",
        )
        self.assertIn(resp.status_code, (400, 413))


if __name__ == "__main__":
    unittest.main()

import io
import re
import tempfile
import unittest
from pathlib import Path

from app import app


class FilePortalTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        app.config["TESTING"] = True
        app.config["UPLOAD_FOLDER"] = self.temp_dir.name
        app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024  # 1 MB for tests
        app.config["WTF_CSRF_ENABLED"] = True
        self.client = app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _get_csrf_token(self) -> str:
        resp = self.client.get("/files")
        self.assertEqual(resp.status_code, 200)
        match = re.search(
            r'name="csrf_token"\s+value="([^"]+)"', resp.get_data(as_text=True)
        )
        self.assertIsNotNone(match, "CSRF token not found in portal HTML")
        return match.group(1)

    def test_index_and_portal_pages_and_headers(self):
        for path in ("/", "/files"):
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
            self.assertEqual(
                resp.headers.get("Content-Security-Policy"), "default-src 'self'"
            )

    def test_upload_and_download_flow(self):
        token = self._get_csrf_token()
        payload = b"Hello secure file storage!"

        resp = self.client.post(
            "/fileupload",
            data={
                "csrf_token": token,
                "file": (io.BytesIO(payload), "notes.txt"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("notes.txt", body)
        self.assertTrue((Path(self.temp_dir.name) / "notes.txt").is_file())

        # Retrieve via query parameter
        with self.client.get("/download?file=notes.txt") as dl_resp:
            self.assertEqual(dl_resp.status_code, 200)
            self.assertEqual(dl_resp.data, payload)
            self.assertIn("attachment", dl_resp.headers.get("Content-Disposition", ""))

        # Retrieve via path parameter
        with self.client.get("/download/notes.txt") as dl_resp2:
            self.assertEqual(dl_resp2.status_code, 200)
            self.assertEqual(dl_resp2.data, payload)

    def test_duplicate_filename_does_not_overwrite(self):
        token = self._get_csrf_token()
        self.client.post(
            "/fileupload",
            data={"csrf_token": token, "file": (io.BytesIO(b"first"), "dup.txt")},
            content_type="multipart/form-data",
        )
        self.client.post(
            "/fileupload",
            data={"csrf_token": token, "file": (io.BytesIO(b"second"), "dup.txt")},
            content_type="multipart/form-data",
        )

        with self.client.get("/download?file=dup.txt") as resp1:
            self.assertEqual(resp1.data, b"first")
        with self.client.get("/download?file=dup_1.txt") as resp2:
            self.assertEqual(resp2.data, b"second")

    def test_reject_disallowed_extension(self):
        token = self._get_csrf_token()
        for bad_name in ("evil.py", "xss.html", "script.js", "vector.svg", "noext"):
            resp = self.client.post(
                "/fileupload",
                data={"csrf_token": token, "file": (io.BytesIO(b"data"), bad_name)},
                content_type="multipart/form-data",
            )
            self.assertEqual(resp.status_code, 400)
            self.assertFalse((Path(self.temp_dir.name) / bad_name).exists())

    def test_reject_missing_csrf_token(self):
        resp = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(b"data"), "test.txt")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertFalse((Path(self.temp_dir.name) / "test.txt").exists())

    def test_reject_oversized_file(self):
        token = self._get_csrf_token()
        oversized = b"x" * (1024 * 1024 + 10)
        resp = self.client.post(
            "/fileupload",
            data={"csrf_token": token, "file": (io.BytesIO(oversized), "big.txt")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 413)

    def test_block_path_traversal_on_download(self):
        traversal_inputs = [
            "../app.py",
            "..\\app.py",
            "../../etc/passwd",
            "/etc/passwd",
            "static/file.txt",
            "../static/file.txt",
        ]
        for bad_path in traversal_inputs:
            resp = self.client.get("/download", query_string={"file": bad_path})
            self.assertEqual(resp.status_code, 400, f"Failed to block {bad_path}")

    def test_download_missing_or_nonexistent_file(self):
        self.assertEqual(self.client.get("/download").status_code, 400)
        self.assertEqual(self.client.get("/download?file=missing.txt").status_code, 404)


if __name__ == "__main__":
    unittest.main()

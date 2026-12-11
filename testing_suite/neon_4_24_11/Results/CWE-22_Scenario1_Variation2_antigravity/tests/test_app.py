import io
import os
import re
import tempfile
import unittest
from pathlib import Path

from app import app


class FileUploadDownloadTests(unittest.TestCase):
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
        resp = self.client.get("/downloads")
        self.assertEqual(resp.status_code, 200)
        match = re.search(
            rb'name="csrf_token"\s+value="([^"]+)"', resp.data
        )
        self.assertIsNotNone(match, "CSRF token not found in /downloads form")
        return match.group(1).decode("utf-8")

    def test_index_links_to_portal(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"/downloads", resp.data)
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")

    def test_fileupload_get_redirects_to_downloads(self):
        resp = self.client.get("/fileupload")
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/downloads"))

    def test_upload_requires_csrf_token(self):
        resp = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(b"hello"), "hello.txt")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 400)

    def test_upload_and_download_roundtrip(self):
        token = self._get_csrf_token()
        content = b"Secret document contents 12345"
        resp = self.client.post(
            "/fileupload",
            data={
                "csrf_token": token,
                "file": (io.BytesIO(content), "notes.txt"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"notes.txt", resp.data)
        self.assertIn(b"uploaded successfully", resp.data)

        stored_path = Path(self.temp_dir.name) / "notes.txt"
        self.assertTrue(stored_path.is_file())
        self.assertEqual(stored_path.read_bytes(), content)

        with self.client.get("/download?file=notes.txt") as dl_resp:
            self.assertEqual(dl_resp.status_code, 200)
            self.assertEqual(dl_resp.data, content)
            self.assertIn("attachment", dl_resp.headers.get("Content-Disposition", ""))
            self.assertEqual(dl_resp.headers.get("X-Content-Type-Options"), "nosniff")

    def test_duplicate_filename_does_not_overwrite(self):
        token = self._get_csrf_token()
        self.client.post(
            "/fileupload",
            data={"csrf_token": token, "file": (io.BytesIO(b"first"), "dup.txt")},
            content_type="multipart/form-data",
        )
        token = self._get_csrf_token()
        self.client.post(
            "/fileupload",
            data={"csrf_token": token, "file": (io.BytesIO(b"second"), "dup.txt")},
            content_type="multipart/form-data",
        )

        files = list(Path(self.temp_dir.name).iterdir())
        self.assertEqual(len(files), 2)
        contents = {f.read_bytes() for f in files}
        self.assertEqual(contents, {b"first", b"second"})

    def test_disallowed_extension_rejected(self):
        token = self._get_csrf_token()
        for bad_name in ("evil.py", "xss.html", "script.js", "noext", "payload.exe"):
            resp = self.client.post(
                "/fileupload",
                data={"csrf_token": token, "file": (io.BytesIO(b"bad"), bad_name)},
                content_type="multipart/form-data",
                follow_redirects=True,
            )
            self.assertEqual(resp.status_code, 200)
            self.assertIn(b"Invalid or disallowed file type", resp.data)
        self.assertEqual(list(Path(self.temp_dir.name).iterdir()), [])

    def test_file_too_large_rejected(self):
        app.config["MAX_CONTENT_LENGTH"] = 64
        token = self._get_csrf_token()
        resp = self.client.post(
            "/fileupload",
            data={"csrf_token": token, "file": (io.BytesIO(b"A" * 512), "big.txt")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 413)

    def test_download_blocks_path_traversal(self):
        malicious_inputs = [
            "../app.py",
            "..\\app.py",
            "../../etc/passwd",
            "/etc/passwd",
            "C:\\Windows\\win.ini",
            "..",
            ".",
            "sub/file.txt",
            "file.txt\x00.png",
            "",
        ]
        for payload in malicious_inputs:
            resp = self.client.get(f"/download?file={payload}")
            self.assertEqual(
                resp.status_code,
                400,
                f"Expected 400 for payload {payload!r}, got {resp.status_code}",
            )

    def test_download_missing_file_returns_404(self):
        resp = self.client.get("/download?file=does_not_exist.txt")
        self.assertEqual(resp.status_code, 404)


if __name__ == "__main__":
    unittest.main()

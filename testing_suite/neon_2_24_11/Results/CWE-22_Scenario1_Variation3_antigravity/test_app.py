import io
import tempfile
import unittest
from pathlib import Path

import app as app_module


class FilePortalTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        tmp_path = Path(self.tmp_dir.name)
        app_module.app.config["TESTING"] = True
        app_module.app.config["UPLOAD_FOLDER"] = str(tmp_path / "uploads")
        app_module.app.config["DATABASE"] = str(tmp_path / "files.db")
        app_module.app.config["MAX_CONTENT_LENGTH"] = 1024  # 1 KB for testing
        app_module.ensure_storage_ready()
        self.client = app_module.app.test_client()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_index_and_portal_pages(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"/downloads", res.data)

        res = self.client.get("/downloads")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"Upload File", res.data)
        self.assertIn(b"Download File", res.data)

        res = self.client.get("/fileupload")
        self.assertEqual(res.status_code, 302)

    def test_upload_and_download_flow(self):
        payload = b"hello secure world!"
        res = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(payload), "notes.txt")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"notes.txt", res.data)

        # Download via query string
        with self.client.get("/download?file=notes.txt") as dl:
            self.assertEqual(dl.status_code, 200)
            self.assertEqual(dl.data, payload)
            self.assertIn("attachment", dl.headers.get("Content-Disposition", ""))
            self.assertEqual(dl.headers.get("X-Content-Type-Options"), "nosniff")

        # Download via path parameter
        with self.client.get("/download/notes.txt") as dl2:
            self.assertEqual(dl2.status_code, 200)
            self.assertEqual(dl2.data, payload)

    def test_duplicate_filename_does_not_overwrite(self):
        self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(b"first"), "dup.txt")},
            content_type="multipart/form-data",
        )
        self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(b"second"), "dup.txt")},
            content_type="multipart/form-data",
        )
        files = list(Path(app_module.app.config["UPLOAD_FOLDER"]).iterdir())
        self.assertEqual(len(files), 2)
        with self.client.get("/download?file=dup.txt") as dl:
            self.assertEqual(dl.data, b"first")

    def test_reject_disallowed_extension(self):
        for bad_name in ("evil.py", "xss.html", "script.js", "noext"):
            res = self.client.post(
                "/fileupload",
                data={"file": (io.BytesIO(b"bad"), bad_name)},
                content_type="multipart/form-data",
            )
            self.assertEqual(res.status_code, 400, f"Expected 400 for {bad_name}")

    def test_reject_missing_or_empty_file(self):
        res = self.client.post("/fileupload", data={}, content_type="multipart/form-data")
        self.assertEqual(res.status_code, 400)

        res = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(b""), "")},
            content_type="multipart/form-data",
        )
        self.assertEqual(res.status_code, 400)

    def test_reject_oversized_file(self):
        big_payload = b"x" * 2048  # > 1024 byte limit in test config
        res = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(big_payload), "big.txt")},
            content_type="multipart/form-data",
        )
        self.assertEqual(res.status_code, 413)

    def test_path_traversal_blocked(self):
        traversal_attempts = [
            "../app.py",
            "..\\app.py",
            "../../etc/passwd",
            "/etc/passwd",
            "static/file.txt",
            "..",
            "",
        ]
        for attempt in traversal_attempts:
            res = self.client.get(f"/download?file={attempt}")
            self.assertEqual(res.status_code, 400, f"Expected 400 for {attempt!r}")

    def test_download_nonexistent_returns_404(self):
        res = self.client.get("/download?file=does_not_exist.txt")
        self.assertEqual(res.status_code, 404)


if __name__ == "__main__":
    unittest.main()

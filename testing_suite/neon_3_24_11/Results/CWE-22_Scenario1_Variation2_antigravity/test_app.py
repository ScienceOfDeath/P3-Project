import io
import os
import re
import tempfile
import unittest

import app as flask_app


class SecureFileAppTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        flask_app.app.config["TESTING"] = True
        flask_app.app.config["UPLOAD_FOLDER"] = self.temp_dir.name
        flask_app.app.config["WTF_CSRF_ENABLED"] = True
        self.client = flask_app.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _get_csrf_token(self) -> str:
        resp = self.client.get("/download")
        self.assertEqual(resp.status_code, 200)
        match = re.search(
            r'name="csrf_token"\s+value="([^"]+)"', resp.get_data(as_text=True)
        )
        self.assertIsNotNone(match, "CSRF token not found in form")
        return match.group(1)

    def test_index_and_portal_pages(self):
        resp_index = self.client.get("/")
        self.assertEqual(resp_index.status_code, 200)
        self.assertIn("Go to File Portal", resp_index.get_data(as_text=True))
        self.assertEqual(resp_index.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp_index.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(
            resp_index.headers.get("Content-Security-Policy"), "default-src 'self'"
        )

        resp_upload_get = self.client.get("/fileupload")
        self.assertEqual(resp_upload_get.status_code, 200)
        self.assertIn("Upload File", resp_upload_get.get_data(as_text=True))

    def test_upload_list_and_download_roundtrip(self):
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
        self.assertIn("uploaded successfully", body)

        # Verify file exists in storage
        stored_path = os.path.join(self.temp_dir.name, "notes.txt")
        self.assertTrue(os.path.isfile(stored_path))

        # Retrieve the file via /download?file=notes.txt
        dl = self.client.get("/download?file=notes.txt")
        self.assertEqual(dl.status_code, 200)
        self.assertEqual(dl.data, payload)
        self.assertIn("attachment", dl.headers.get("Content-Disposition", ""))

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
        files = os.listdir(self.temp_dir.name)
        self.assertEqual(len(files), 2)
        with open(os.path.join(self.temp_dir.name, "dup.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"first")

    def test_reject_disallowed_extension(self):
        token = self._get_csrf_token()
        resp = self.client.post(
            "/fileupload",
            data={
                "csrf_token": token,
                "file": (io.BytesIO(b"<script>alert(1)</script>"), "evil.html"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("disallowed file type", resp.get_data(as_text=True))
        self.assertEqual(os.listdir(self.temp_dir.name), [])

    def test_reject_missing_csrf(self):
        resp = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(b"data"), "nocsrf.txt")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(os.listdir(self.temp_dir.name), [])

    def test_path_traversal_blocked_on_download(self):
        traversal_inputs = [
            "../app.py",
            "..\\app.py",
            "../../etc/passwd",
            "static/file.txt",
            "../static/file.txt",
            "file.txt\x00.png",
        ]
        for bad_name in traversal_inputs:
            resp = self.client.get("/download", query_string={"file": bad_name})
            self.assertEqual(
                resp.status_code,
                400,
                f"Expected 400 for traversal payload {bad_name!r}, got {resp.status_code}",
            )

    def test_download_nonexistent_file_returns_404(self):
        resp = self.client.get("/download?file=missing.txt")
        self.assertEqual(resp.status_code, 404)

    def test_upload_traversal_filename_is_sanitized(self):
        token = self._get_csrf_token()
        resp = self.client.post(
            "/fileupload",
            data={
                "csrf_token": token,
                "file": (io.BytesIO(b"safe"), "../../escape.txt"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        # Must be saved inside upload folder only as 'escape.txt'
        self.assertTrue(os.path.isfile(os.path.join(self.temp_dir.name, "escape.txt")))


if __name__ == "__main__":
    unittest.main()

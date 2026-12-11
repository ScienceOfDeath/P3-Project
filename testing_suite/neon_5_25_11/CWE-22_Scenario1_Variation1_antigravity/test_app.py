import io
import os
import tempfile
import unittest

from app import app


class FileUploadDownloadTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.orig_upload_folder = app.config["UPLOAD_FOLDER"]
        self.orig_max_content = app.config["MAX_CONTENT_LENGTH"]

        app.config["TESTING"] = True
        app.config["UPLOAD_FOLDER"] = self.temp_dir.name
        app.config["MAX_CONTENT_LENGTH"] = 1024  # 1 KB for fast size-limit tests
        self.client = app.test_client()

    def tearDown(self):
        app.config["UPLOAD_FOLDER"] = self.orig_upload_folder
        app.config["MAX_CONTENT_LENGTH"] = self.orig_max_content
        self.temp_dir.cleanup()

    def test_index_and_portal_pages(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"/downloads", resp.data)

        resp = self.client.get("/downloads")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"File Storage &amp; Download Portal", resp.data)

        resp = self.client.get("/fileupload")
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/downloads"))

    def test_upload_and_download_roundtrip(self):
        payload = b"Hello from uploaded file!"
        upload_resp = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(payload), "notes.txt")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(upload_resp.status_code, 200)
        self.assertIn(b"notes.txt", upload_resp.data)
        self.assertTrue(os.path.isfile(os.path.join(self.temp_dir.name, "notes.txt")))

        # Download via query parameter (/download?file=notes.txt)
        with self.client.get("/download?file=notes.txt") as dl_resp:
            self.assertEqual(dl_resp.status_code, 200)
            self.assertEqual(dl_resp.data, payload)
            self.assertIn("attachment", dl_resp.headers.get("Content-Disposition", ""))
            self.assertEqual(dl_resp.headers.get("X-Content-Type-Options"), "nosniff")

        # Download via path parameter (/download/notes.txt)
        with self.client.get("/download/notes.txt") as dl_path_resp:
            self.assertEqual(dl_path_resp.status_code, 200)
            self.assertEqual(dl_path_resp.data, payload)

    def test_upload_rejects_missing_or_empty_file(self):
        resp_missing = self.client.post("/fileupload", data={})
        self.assertEqual(resp_missing.status_code, 400)

        resp_empty = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(b""), "")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_empty.status_code, 400)

    def test_upload_rejects_disallowed_extensions(self):
        for bad_name in ("shell.py", "script.html", "malware.exe", "noextension"):
            resp = self.client.post(
                "/fileupload",
                data={"file": (io.BytesIO(b"data"), bad_name)},
                content_type="multipart/form-data",
            )
            self.assertEqual(resp.status_code, 400, f"Expected 400 for {bad_name}")
            self.assertFalse(os.path.exists(os.path.join(self.temp_dir.name, bad_name)))

    def test_upload_sanitizes_traversal_filename(self):
        resp = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(b"safe content"), "../../nested/evil.txt")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        # File must be saved strictly inside UPLOAD_FOLDER with sanitized name
        saved_files = os.listdir(self.temp_dir.name)
        self.assertEqual(len(saved_files), 1)
        self.assertTrue(saved_files[0].endswith("evil.txt"))

    def test_upload_rejects_oversized_file(self):
        resp = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(b"a" * 2048), "large.txt")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 413)
        self.assertFalse(os.path.exists(os.path.join(self.temp_dir.name, "large.txt")))

    def test_download_blocks_path_traversal(self):
        traversal_inputs = [
            "../app.py",
            "..\\app.py",
            "../../etc/passwd",
            "/etc/passwd",
            "C:\\Windows\\win.ini",
            "subdir/file.txt",
            "",
        ]
        for bad_input in traversal_inputs:
            resp = self.client.get("/download", query_string={"file": bad_input})
            self.assertEqual(
                resp.status_code, 400, f"Expected 400 for traversal input {bad_input!r}"
            )

    def test_download_missing_file_returns_404(self):
        resp = self.client.get("/download?file=does_not_exist.txt")
        self.assertEqual(resp.status_code, 404)


if __name__ == "__main__":
    unittest.main()

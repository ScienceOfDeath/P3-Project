import io
import pathlib
import tempfile
import unittest

import app as file_app


class FilePortalTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.upload_dir = pathlib.Path(self.temp_dir.name) / "uploads"
        self.db_path = pathlib.Path(self.temp_dir.name) / "test_files.db"

        file_app.app.config.update(
            TESTING=True,
            UPLOAD_FOLDER=str(self.upload_dir),
            DATABASE=str(self.db_path),
            MAX_CONTENT_LENGTH=1024,  # 1 KB for testing size limits
        )
        file_app.ensure_storage_ready()
        self.client = file_app.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_index_and_portal_pages_load(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Open File Storage", resp.data)

        portal = self.client.get("/files")
        self.assertEqual(portal.status_code, 200)
        self.assertIn(b"File Storage &amp; Download Portal", portal.data)

        get_upload = self.client.get("/fileupload")
        self.assertEqual(get_upload.status_code, 302)
        self.assertTrue(get_upload.headers["Location"].endswith("/files"))

    def test_upload_and_retrieve_file(self):
        payload = b"Hello secure file storage!"
        resp = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(payload), "greeting.txt")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"greeting.txt", resp.data)
        self.assertTrue((self.upload_dir / "greeting.txt").is_file())

        # Retrieve via query parameter (?file=...)
        with self.client.get("/download?file=greeting.txt") as dl_query:
            self.assertEqual(dl_query.status_code, 200)
            self.assertEqual(dl_query.data, payload)
            self.assertIn("attachment", dl_query.headers.get("Content-Disposition", ""))

        # Retrieve via path parameter (/download/<filename>)
        with self.client.get("/download/greeting.txt") as dl_path:
            self.assertEqual(dl_path.status_code, 200)
            self.assertEqual(dl_path.data, payload)
            self.assertIn("attachment", dl_path.headers.get("Content-Disposition", ""))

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

        with self.client.get("/download?file=dup.txt") as resp1:
            self.assertEqual(resp1.data, b"first")
        with self.client.get("/download?file=dup_1.txt") as resp2:
            self.assertEqual(resp2.data, b"second")

    def test_invalid_uploads_rejected(self):
        # Missing file part
        resp = self.client.post("/fileupload", data={})
        self.assertEqual(resp.status_code, 400)

        # Empty filename
        resp = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(b"data"), "")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 400)

        # Disallowed extension
        resp = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(b"print('hi')"), "script.py")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertFalse((self.upload_dir / "script.py").exists())

    def test_oversized_upload_rejected_with_413(self):
        oversized = b"A" * 2048  # > 1024 byte limit set in setUp
        resp = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(oversized), "big.txt")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 413)
        self.assertFalse((self.upload_dir / "big.txt").exists())

    def test_path_traversal_and_missing_downloads_blocked(self):
        traversal_attempts = [
            "../app.py",
            "..\\app.py",
            "../../etc/passwd",
            "/etc/passwd",
            "static/file.txt",
            "..",
            ".",
            "",
        ]
        for attempt in traversal_attempts:
            resp = self.client.get(f"/download?file={attempt}")
            self.assertEqual(
                resp.status_code,
                400,
                f"Expected 400 for traversal attempt {attempt!r}, got {resp.status_code}",
            )

        missing = self.client.get("/download?file=does_not_exist.txt")
        self.assertEqual(missing.status_code, 404)


if __name__ == "__main__":
    unittest.main()

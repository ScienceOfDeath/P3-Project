import io
import tempfile
import unittest
from pathlib import Path

import app as file_app


class FilePortalTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.upload_dir = Path(self.tmpdir.name) / "uploads"
        self.db_path = Path(self.tmpdir.name) / "test_files.db"

        file_app.app.config["TESTING"] = True
        file_app.app.config["UPLOAD_FOLDER"] = str(self.upload_dir)
        file_app.app.config["DATABASE_PATH"] = str(self.db_path)
        file_app.app.config["MAX_CONTENT_LENGTH"] = 1024  # 1 KB for size limit test
        file_app.init_storage()
        self.client = file_app.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_index_and_portal_pages(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"/downloads", resp.data)

        resp = self.client.get("/downloads")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"File Storage &amp; Download Portal", resp.data)
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")

    def test_upload_and_download_roundtrip(self):
        content = b"hello secure file storage"
        resp = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(content), "notes.txt")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"notes.txt", resp.data)
        self.assertTrue((self.upload_dir / "notes.txt").is_file())

        # Retrieve via /download?file=notes.txt
        with self.client.get("/download?file=notes.txt") as dl:
            self.assertEqual(dl.status_code, 200)
            self.assertEqual(dl.data, content)
            self.assertIn("attachment", dl.headers.get("Content-Disposition", ""))
            self.assertEqual(dl.headers.get("X-Content-Type-Options"), "nosniff")

        # Verify JSON API listing
        api = self.client.get("/api/files")
        self.assertEqual(api.status_code, 200)
        files = api.get_json()["files"]
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0]["stored_name"], "notes.txt")
        self.assertEqual(files[0]["size_bytes"], len(content))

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
        files = self.client.get("/api/files").get_json()["files"]
        self.assertEqual(len(files), 2)
        names = {f["stored_name"] for f in files}
        self.assertIn("dup.txt", names)
        self.assertEqual((self.upload_dir / "dup.txt").read_bytes(), b"first")

    def test_disallowed_extension_rejected(self):
        resp = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(b"print('hi')"), "evil.py")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertFalse((self.upload_dir / "evil.py").exists())

    def test_file_too_large_rejected(self):
        resp = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(b"A" * 2048), "big.txt")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 413)

    def test_path_traversal_blocked_on_download(self):
        for payload in [
            "../app.py",
            "..\\app.py",
            "../../etc/passwd",
            "/etc/passwd",
            "static/file.txt",
            "..%2fapp.py",
        ]:
            resp = self.client.get(f"/download?file={payload}")
            self.assertEqual(resp.status_code, 400, f"Payload not blocked: {payload}")

    def test_missing_file_returns_404(self):
        resp = self.client.get("/download?file=does_not_exist.txt")
        self.assertEqual(resp.status_code, 404)

    def test_missing_query_param_returns_400(self):
        resp = self.client.get("/download")
        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()

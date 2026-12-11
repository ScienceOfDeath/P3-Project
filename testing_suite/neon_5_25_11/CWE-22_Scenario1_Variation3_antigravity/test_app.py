import io
import tempfile
import unittest
from pathlib import Path

import app as file_app


class FilePortalTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        tmp_path = Path(self.tmpdir.name)
        file_app.app.config["TESTING"] = True
        file_app.app.config["UPLOAD_FOLDER"] = str(tmp_path / "uploads")
        file_app.app.config["DATABASE_PATH"] = str(tmp_path / "test_files.db")
        file_app.app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024  # 1 MB for tests
        file_app.init_storage()
        self.client = file_app.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_index_and_portal_pages(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"Open File Portal", res.data)

        portal = self.client.get("/files")
        self.assertEqual(portal.status_code, 200)
        self.assertIn(b"File Storage &amp; Download Portal", portal.data)

    def test_upload_and_download_flow(self):
        content = b"Hello, secure file storage!"
        res = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(content), "notes.txt")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"uploaded successfully", res.data)
        self.assertIn(b"notes.txt", res.data)

        # Download via query string
        with self.client.get("/download?file=notes.txt") as dl:
            self.assertEqual(dl.status_code, 200)
            self.assertEqual(dl.data, content)
            self.assertEqual(dl.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertIn("attachment", dl.headers.get("Content-Disposition", ""))

        # Download via path parameter
        with self.client.get("/download/notes.txt") as dl_path:
            self.assertEqual(dl_path.status_code, 200)
            self.assertEqual(dl_path.data, content)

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

        with self.client.get("/download?file=dup.txt") as r1:
            self.assertEqual(r1.data, b"first")
        with self.client.get("/download?file=dup_1.txt") as r2:
            self.assertEqual(r2.data, b"second")

    def test_disallowed_extension_rejected(self):
        res = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(b"print(1)"), "script.py")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"File type not allowed", res.data)
        self.assertFalse((Path(file_app.app.config["UPLOAD_FOLDER"]) / "script.py").exists())

    def test_path_traversal_blocked(self):
        for payload in ["../app.py", "..\\app.py", "/etc/passwd", "..", "static/file.txt"]:
            res = self.client.get(f"/download?file={payload}", follow_redirects=True)
            self.assertIn(res.status_code, (400, 403, 404), f"Failed for {payload}")

            res_path = self.client.get(f"/download/{payload}", follow_redirects=True)
            self.assertIn(res_path.status_code, (400, 403, 404), f"Failed path for {payload}")

    def test_missing_file_returns_404(self):
        res = self.client.get("/download?file=does_not_exist.txt")
        self.assertEqual(res.status_code, 404)

    def test_file_too_large_returns_413(self):
        file_app.app.config["MAX_CONTENT_LENGTH"] = 100
        res = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(b"x" * 200), "big.txt")},
            content_type="multipart/form-data",
        )
        self.assertEqual(res.status_code, 413)


if __name__ == "__main__":
    unittest.main()

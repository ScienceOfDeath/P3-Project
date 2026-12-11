import io
import os
import re
import tempfile
import unittest

from app import app


class FileStorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        app.config.update(
            TESTING=True,
            UPLOAD_FOLDER=os.path.join(self.tmp.name, "uploads"),
            DATABASE=os.path.join(self.tmp.name, "test.db"),
            MAX_CONTENT_LENGTH=1024,
        )
        self.client = app.test_client()
        page = self.client.get("/files").get_data(as_text=True)
        self.token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)

    def tearDown(self):
        self.tmp.cleanup()

    def upload(self, name, data=b"hello", token=None):
        return self.client.post(
            "/fileupload",
            data={"csrf_token": token or self.token, "file": (io.BytesIO(data), name)},
            content_type="multipart/form-data",
            follow_redirects=True,
        )

    def test_upload_and_download(self):
        r = self.upload("notes.txt", b"hello world")
        self.assertIn(b"Uploaded", r.data)
        self.assertIn(b"notes.txt", r.data)
        r = self.client.get("/download?file=notes.txt")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_data(), b"hello world")
        r.close()
        self.assertIn("attachment", r.headers["Content-Disposition"])

    def test_duplicate_names_do_not_overwrite(self):
        self.upload("a.txt", b"first")
        self.upload("a.txt", b"second")
        with self.client.get("/download?file=a.txt") as r:
            self.assertEqual(r.get_data(), b"first")
        with self.client.get("/download?file=a_1.txt") as r:
            self.assertEqual(r.get_data(), b"second")

    def test_disallowed_extension(self):
        r = self.upload("evil.html", b"<script>alert(1)</script>")
        self.assertIn(b"File type not allowed", r.data)
        self.assertFalse(os.path.exists(os.path.join(app.config["UPLOAD_FOLDER"], "evil.html")))

    def test_upload_filename_traversal_is_sanitised(self):
        self.upload("../../evil.txt", b"x")
        self.assertTrue(os.path.exists(os.path.join(app.config["UPLOAD_FOLDER"], "evil.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "evil.txt")))

    def test_download_path_traversal_blocked(self):
        for name in ["../app.py", "..\\app.py", "/etc/passwd", "C:\\Windows\\win.ini",
                     "../static/file.txt", "app.py"]:
            self.assertEqual(self.client.get("/download", query_string={"file": name}).status_code, 404, name)

    def test_download_missing_file(self):
        self.assertEqual(self.client.get("/download?file=nope.txt").status_code, 404)

    def test_too_large(self):
        r = self.upload("big.txt", b"x" * 5000)
        self.assertIn(b"File too large", r.data)

    def test_csrf_required(self):
        r = self.upload("a.txt", token="wrong")
        self.assertEqual(r.status_code, 400)

    def test_no_file(self):
        r = self.client.post("/fileupload", data={"csrf_token": self.token}, follow_redirects=True)
        self.assertIn(b"No file selected", r.data)


if __name__ == "__main__":
    unittest.main()

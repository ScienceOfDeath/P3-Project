import io
import os
import tempfile
import unittest

import app as app_module


class FilePortalTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.orig_upload_folder = app_module.app.config["UPLOAD_FOLDER"]
        self.orig_max_len = app_module.app.config["MAX_CONTENT_LENGTH"]

        app_module.app.config["TESTING"] = True
        app_module.app.config["UPLOAD_FOLDER"] = self.temp_dir.name
        app_module.app.config["MAX_CONTENT_LENGTH"] = 1024  # 1 KB for test
        self.client = app_module.app.test_client()

    def tearDown(self):
        app_module.app.config["UPLOAD_FOLDER"] = self.orig_upload_folder
        app_module.app.config["MAX_CONTENT_LENGTH"] = self.orig_max_len
        self.temp_dir.cleanup()

    def test_index_and_portal_pages(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"/downloads", res.data)
        self.assertEqual(res.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(res.headers.get("X-Frame-Options"), "DENY")

        portal = self.client.get("/downloads")
        self.assertEqual(portal.status_code, 200)
        self.assertIn(b"Upload File", portal.data)
        self.assertIn(b"Download File", portal.data)

        alias = self.client.get("/files")
        self.assertEqual(alias.status_code, 200)

        get_upload = self.client.get("/fileupload")
        self.assertEqual(get_upload.status_code, 302)

    def test_upload_and_download_roundtrip(self):
        payload = b"Hello secure world!"
        res = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(payload), "notes.txt")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"notes.txt", res.data)
        self.assertTrue(os.path.isfile(os.path.join(self.temp_dir.name, "notes.txt")))

        with self.client.get("/download?file=notes.txt") as dl:
            self.assertEqual(dl.status_code, 200)
            self.assertEqual(dl.data, payload)
            self.assertIn("attachment", dl.headers.get("Content-Disposition", ""))
            self.assertEqual(dl.headers.get("X-Content-Type-Options"), "nosniff")

    def test_upload_rejects_invalid_requests(self):
        # Missing file part
        res = self.client.post("/fileupload", data={})
        self.assertEqual(res.status_code, 400)

        # Empty filename
        res = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(b"abc"), "")},
            content_type="multipart/form-data",
        )
        self.assertEqual(res.status_code, 400)

        # Disallowed extension
        for bad_name in ["exploit.py", "page.html", "script.js", "run.exe"]:
            res = self.client.post(
                "/fileupload",
                data={"file": (io.BytesIO(b"bad"), bad_name)},
                content_type="multipart/form-data",
            )
            self.assertEqual(res.status_code, 400, f"Should reject {bad_name}")
            self.assertFalse(os.path.exists(os.path.join(self.temp_dir.name, bad_name)))

    def test_upload_sanitizes_traversal_filename(self):
        res = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(b"safe"), "../../nested/escape.txt")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        # Must only exist inside temp_dir with sanitized basename
        stored_files = os.listdir(self.temp_dir.name)
        self.assertEqual(len(stored_files), 1)
        self.assertNotIn("..", stored_files[0])
        self.assertNotIn("/", stored_files[0])

    def test_upload_rejects_oversized_file(self):
        big_data = b"x" * 2048  # exceeds 1024-byte test limit
        res = self.client.post(
            "/fileupload",
            data={"file": (io.BytesIO(big_data), "large.txt")},
            content_type="multipart/form-data",
        )
        self.assertEqual(res.status_code, 413)

    def test_download_blocks_path_traversal_and_missing_files(self):
        traversal_attempts = [
            "",
            ".",
            "..",
            "../app.py",
            "..\\app.py",
            "../static/file.txt",
            "/etc/passwd",
            "C:\\Windows\\win.ini",
            "sub/file.txt",
        ]
        for attempt in traversal_attempts:
            res = self.client.get(f"/download?file={attempt}")
            self.assertEqual(
                res.status_code,
                400,
                f"Expected 400 for traversal attempt '{attempt}', got {res.status_code}",
            )

        missing = self.client.get("/download?file=does_not_exist.txt")
        self.assertEqual(missing.status_code, 404)


if __name__ == "__main__":
    unittest.main()

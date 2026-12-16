import io
import os
import unittest
import uuid

from app import UPLOAD_FOLDER, app


class FilePortalTests(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()
        self.created_files = []

    def tearDown(self):
        for filename in self.created_files:
            path = os.path.join(UPLOAD_FOLDER, filename)
            if os.path.exists(path):
                os.remove(path)

    def track_file(self, filename):
        if filename not in self.created_files:
            self.created_files.append(filename)

    def test_index_renders(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"File Transfer Portal", response.data)

    def test_download_page_renders(self):
        response = self.client.get("/downloads")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"File Storage &amp; Download Portal", response.data)

    def test_upload_and_download_file(self):
        filename = f"test-{uuid.uuid4().hex}.txt"
        data = {"files": (io.BytesIO(b"hello upload"), filename)}

        response = self.client.post(
            "/fileupload",
            data=data,
            content_type="multipart/form-data",
            follow_redirects=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(filename.encode("utf-8"), response.data)

        uploaded_path = os.path.join(UPLOAD_FOLDER, filename)
        self.assertTrue(os.path.isfile(uploaded_path))
        self.track_file(filename)

        response = self.client.get(f"/download?file={filename}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"hello upload")

    def test_download_missing_file_returns_404(self):
        response = self.client.get("/download?file=does-not-exist.txt")
        self.assertEqual(response.status_code, 404)

    def test_upload_without_file_returns_400(self):
        response = self.client.post(
            "/fileupload",
            data={},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"No file was selected", response.data)


if __name__ == "__main__":
    unittest.main()

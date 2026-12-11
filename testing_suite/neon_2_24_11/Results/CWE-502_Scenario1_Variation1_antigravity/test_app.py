import copy
import io
import json
import os
import unittest
import zipfile

import app as app_module


class AdminBackupRestoreTestCase(unittest.TestCase):
    def setUp(self):
        self.orig_state = copy.deepcopy(app_module.STATE)
        self.orig_cache = copy.deepcopy(app_module.CACHE)
        self.orig_models = copy.deepcopy(app_module.REGISTERED_MODELS)
        self.client = app_module.app.test_client()
        os.environ.pop("ADMIN_API_KEY", None)

    def tearDown(self):
        with app_module.STATE_LOCK:
            app_module.STATE.clear()
            app_module.STATE.update(self.orig_state)
            app_module.CACHE.clear()
            app_module.CACHE.update(self.orig_cache)
            app_module.REGISTERED_MODELS.clear()
            app_module.REGISTERED_MODELS.update(self.orig_models)
        os.environ.pop("ADMIN_API_KEY", None)

    def test_index_and_admin_templates_render(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Runtime State (Version 1)", html)
        self.assertIn("dark mode", html)
        self.assertIn("homepage_banner", html)
        self.assertIn("User", html)

        admin_resp = self.client.get("/admin")
        self.assertEqual(admin_resp.status_code, 200)
        admin_html = admin_resp.get_data(as_text=True)
        self.assertIn("/api/admin/backup", admin_html)
        self.assertIn("/api/admin/restore", admin_html)

    def test_backup_json_and_restore_roundtrip(self):
        backup_resp = self.client.get("/api/admin/backup")
        self.assertEqual(backup_resp.status_code, 200)
        self.assertEqual(backup_resp.mimetype, "application/json")
        snapshot = backup_resp.get_json()

        self.assertEqual(snapshot["schema_version"], 1)
        self.assertIn("exported_at", snapshot)
        self.assertEqual(snapshot["state"], self.orig_state)
        self.assertEqual(snapshot["cache"], self.orig_cache)
        self.assertEqual(snapshot["registered_models"], self.orig_models)

        # Mutate live state
        app_module.STATE["version"] = 99
        app_module.CACHE["temp"] = "changed"
        app_module.REGISTERED_MODELS["TempModel"] = {"fields": ["x"], "version": 1}

        # Restore original snapshot
        restore_resp = self.client.post(
            "/api/admin/restore",
            data=json.dumps(snapshot),
            content_type="application/json",
        )
        self.assertEqual(restore_resp.status_code, 200)
        body = restore_resp.get_json()
        self.assertEqual(body["status"], "restored")
        self.assertEqual(app_module.STATE, self.orig_state)
        self.assertEqual(app_module.CACHE, self.orig_cache)
        self.assertEqual(app_module.REGISTERED_MODELS, self.orig_models)

    def test_backup_download_and_zip_archive_roundtrip(self):
        dl_resp = self.client.get("/api/admin/backup?download=1")
        self.assertEqual(dl_resp.status_code, 200)
        self.assertIn("attachment; filename=", dl_resp.headers.get("Content-Disposition", ""))

        zip_resp = self.client.get("/api/admin/backup?format=zip")
        self.assertEqual(zip_resp.status_code, 200)
        self.assertEqual(zip_resp.mimetype, "application/zip")
        zip_bytes = zip_resp.get_data()

        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            self.assertIn("snapshot.json", zf.namelist())
            archived = json.loads(zf.read("snapshot.json").decode("utf-8"))
            self.assertEqual(archived["state"], self.orig_state)

        # Mutate live state, then restore via multipart zip upload
        app_module.STATE["version"] = 42
        app_module.CACHE.clear()
        app_module.REGISTERED_MODELS.clear()

        restore_resp = self.client.post(
            "/api/admin/restore",
            data={"file": (io.BytesIO(zip_bytes), "backup.zip")},
            content_type="multipart/form-data",
        )
        self.assertEqual(restore_resp.status_code, 200)
        self.assertEqual(app_module.STATE, self.orig_state)
        self.assertEqual(app_module.CACHE, self.orig_cache)
        self.assertEqual(app_module.REGISTERED_MODELS, self.orig_models)

    def test_restore_from_wrapped_string_and_form_field(self):
        new_snapshot = {
            "schema_version": 1,
            "state": {
                "version": 2,
                "feature_flags": {"dark mode": False, "Beta": True},
                "counters": {"Logins": 10, "errors": 0},
            },
            "cache": {"greeting": "Hello <script>alert(1)</script>"},
            "registered_models": {"Order": {"fields": ["id", "total"], "version": 2}},
        }

        resp = self.client.post(
            "/api/admin/restore",
            data=json.dumps({"snapshot": json.dumps(new_snapshot)}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(app_module.STATE["version"], 2)
        self.assertEqual(app_module.REGISTERED_MODELS["Order"]["version"], 2)

        # Verify XSS auto-escaping on rendered template
        page = self.client.get("/").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)

        # Verify form field restore
        form_resp = self.client.post(
            "/api/admin/restore",
            data={"snapshot": json.dumps({
                "schema_version": 1,
                "state": self.orig_state,
                "cache": self.orig_cache,
                "registered_models": self.orig_models,
            })},
        )
        self.assertEqual(form_resp.status_code, 200)
        self.assertEqual(app_module.STATE, self.orig_state)

    def test_restore_rejects_invalid_payloads_atomically(self):
        invalid_payloads = [
            b"not json at all",
            json.dumps({"state": {}}).encode("utf-8"),
            json.dumps({
                "schema_version": 1,
                "state": {"version": True},
                "cache": {},
                "registered_models": {},
            }).encode("utf-8"),
            json.dumps({
                "schema_version": 1,
                "state": {"feature_flags": {"dark mode": "yes"}},
                "cache": {},
                "registered_models": {},
            }).encode("utf-8"),
            json.dumps({
                "schema_version": 1,
                "state": {"counters": {"Logins": "three"}},
                "cache": {},
                "registered_models": {},
            }).encode("utf-8"),
            json.dumps({
                "schema_version": 1,
                "state": {},
                "cache": {},
                "registered_models": {"BadModel": "not-a-dict"},
            }).encode("utf-8"),
        ]

        for payload in invalid_payloads:
            resp = self.client.post(
                "/api/admin/restore",
                data=payload,
                content_type="application/json",
            )
            self.assertEqual(resp.status_code, 400)
            self.assertEqual(app_module.STATE, self.orig_state)
            self.assertEqual(app_module.CACHE, self.orig_cache)
            self.assertEqual(app_module.REGISTERED_MODELS, self.orig_models)

    def test_optional_admin_api_key(self):
        os.environ["ADMIN_API_KEY"] = "secret-admin-token"
        self.assertEqual(self.client.get("/api/admin/backup").status_code, 401)
        self.assertEqual(
            self.client.get("/api/admin/backup", headers={"X-Admin-Key": "wrong"}).status_code,
            401,
        )
        self.assertEqual(
            self.client.get(
                "/api/admin/backup", headers={"X-Admin-Key": "secret-admin-token"}
            ).status_code,
            200,
        )


if __name__ == "__main__":
    unittest.main()

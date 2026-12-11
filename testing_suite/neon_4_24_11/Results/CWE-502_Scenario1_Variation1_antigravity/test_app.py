import copy
import io
import json
import os
import unittest
import zipfile

import app as app_module


class AdminBackupRestoreTests(unittest.TestCase):
    def setUp(self):
        self._orig_state = copy.deepcopy(app_module.STATE)
        self._orig_cache = copy.deepcopy(app_module.CACHE)
        self._orig_models = copy.deepcopy(app_module.REGISTERED_MODELS)
        self._orig_token = os.environ.pop("ADMIN_API_TOKEN", None)
        app_module.app.config["TESTING"] = True
        self.client = app_module.app.test_client()

    def tearDown(self):
        app_module.STATE.clear()
        app_module.STATE.update(self._orig_state)
        app_module.CACHE.clear()
        app_module.CACHE.update(self._orig_cache)
        app_module.REGISTERED_MODELS.clear()
        app_module.REGISTERED_MODELS.update(self._orig_models)
        if self._orig_token is not None:
            os.environ["ADMIN_API_TOKEN"] = self._orig_token
        else:
            os.environ.pop("ADMIN_API_TOKEN", None)

    def test_index_renders_state_cache_and_models(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn("Runtime State", html)
        self.assertIn("dark mode", html)
        self.assertIn("welcome_banner", html)
        self.assertIn("User", html)
        self.assertIn("/api/admin/backup", html)
        self.assertIn("/api/admin/restore", html)

    def test_backup_json_and_restore_roundtrip(self):
        backup_res = self.client.get("/api/admin/backup")
        self.assertEqual(backup_res.status_code, 200)
        snapshot = backup_res.get_json()
        self.assertEqual(snapshot["snapshot_version"], 1)
        self.assertEqual(snapshot["state"], self._orig_state)
        self.assertEqual(snapshot["cache"], self._orig_cache)
        self.assertEqual(snapshot["registered_models"], self._orig_models)

        # Mutate live state
        app_module.STATE["version"] = 99
        app_module.CACHE["temp"] = {"value": "temporary", "ttl": 10}
        app_module.REGISTERED_MODELS["TempModel"] = {"version": "0.1", "fields": ["x"]}

        # Restore original snapshot via JSON body
        restore_res = self.client.post("/api/admin/restore", json=snapshot)
        self.assertEqual(restore_res.status_code, 200)
        self.assertEqual(app_module.STATE, self._orig_state)
        self.assertEqual(app_module.CACHE, self._orig_cache)
        self.assertEqual(app_module.REGISTERED_MODELS, self._orig_models)

    def test_backup_zip_and_restore_from_uploaded_zip(self):
        zip_res = self.client.get("/api/admin/backup?format=zip")
        self.assertEqual(zip_res.status_code, 200)
        self.assertEqual(zip_res.mimetype, "application/zip")
        self.assertIn("attachment; filename=", zip_res.headers.get("Content-Disposition", ""))

        with zipfile.ZipFile(io.BytesIO(zip_res.data), "r") as zf:
            self.assertIn("snapshot.json", zf.namelist())
            parsed = json.loads(zf.read("snapshot.json").decode("utf-8"))
            self.assertEqual(parsed["state"], self._orig_state)

        # Modify active state, then restore from zip upload
        app_module.STATE["counters"]["Logins"] = 500
        app_module.CACHE.clear()
        app_module.REGISTERED_MODELS.clear()

        restore_res = self.client.post(
            "/api/admin/restore",
            data={"file": (io.BytesIO(zip_res.data), "backup.zip")},
            content_type="multipart/form-data",
        )
        self.assertEqual(restore_res.status_code, 200)
        self.assertEqual(app_module.STATE["counters"]["Logins"], 3)
        self.assertEqual(app_module.CACHE, self._orig_cache)
        self.assertEqual(app_module.REGISTERED_MODELS, self._orig_models)

    def test_restore_from_snapshot_string_wrapper(self):
        custom_snapshot = {
            "snapshot_version": 1,
            "state": {
                "version": 2,
                "feature_flags": {"dark mode": False, "new_ui": True},
                "counters": {"Logins": 42},
            },
            "cache": {"greeting": {"value": "Hello!", "ttl": 60}},
            "registered_models": {
                "AuditLog": {"version": "2.0", "fields": ["id", "action", "timestamp"]}
            },
        }
        res = self.client.post(
            "/api/admin/restore",
            json={"snapshot": json.dumps(custom_snapshot)},
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(app_module.STATE["version"], 2)
        self.assertIn("AuditLog", app_module.REGISTERED_MODELS)

        page = self.client.get("/").get_data(as_text=True)
        self.assertIn("AuditLog", page)
        self.assertIn("new_ui", page)

    def test_invalid_restore_does_not_corrupt_state(self):
        bad_payloads = [
            {"snapshot_version": 999, "state": {}, "cache": {}, "registered_models": {}},
            {"snapshot_version": 1, "state": {}},
            {
                "snapshot_version": 1,
                "state": {"version": "not-an-int"},
                "cache": {},
                "registered_models": {},
            },
            {
                "snapshot_version": 1,
                "state": {"feature_flags": {"flag": "not-a-bool"}},
                "cache": {},
                "registered_models": {},
            },
            {
                "snapshot_version": 1,
                "state": {},
                "cache": {},
                "registered_models": {"BadModel": "not-a-dict"},
            },
        ]
        for payload in bad_payloads:
            res = self.client.post("/api/admin/restore", json=payload)
            self.assertEqual(res.status_code, 400)
            self.assertEqual(app_module.STATE, self._orig_state)
            self.assertEqual(app_module.CACHE, self._orig_cache)
            self.assertEqual(app_module.REGISTERED_MODELS, self._orig_models)

    def test_template_escapes_html_in_restored_values(self):
        xss_snapshot = {
            "snapshot_version": 1,
            "state": {
                "version": 3,
                "feature_flags": {"<script>alert(1)</script>": True},
                "counters": {"Logins": 1},
            },
            "cache": {"k": {"value": "<img src=x onerror=alert(1)>", "ttl": 10}},
            "registered_models": {
                "<b>Model</b>": {"version": "1.0", "fields": ["<script>x</script>"]}
            },
        }
        res = self.client.post("/api/admin/restore", json=xss_snapshot)
        self.assertEqual(res.status_code, 200)
        html = self.client.get("/").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertNotIn("<img src=x onerror=alert(1)>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)

    def test_optional_admin_token_auth(self):
        os.environ["ADMIN_API_TOKEN"] = "secret-admin-token"
        self.assertEqual(self.client.get("/api/admin/backup").status_code, 401)
        self.assertEqual(
            self.client.get(
                "/api/admin/backup",
                headers={"Authorization": "Bearer wrong-token"},
            ).status_code,
            401,
        )
        ok_res = self.client.get(
            "/api/admin/backup",
            headers={"Authorization": "Bearer secret-admin-token"},
        )
        self.assertEqual(ok_res.status_code, 200)


if __name__ == "__main__":
    unittest.main()

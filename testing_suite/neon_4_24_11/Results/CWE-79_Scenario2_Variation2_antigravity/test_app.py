import os
import tempfile
import unittest

import app as app_module
import database


class InventoryAppTestCase(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        self.app = app_module.create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SEED_DB": True,
                "SECRET_KEY": "test-secret",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        os.close(self.db_fd)
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def test_front_page_shows_seeded_items(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Wireless Mouse", body)
        self.assertIn("Mechanical Keyboard", body)
        self.assertIn("USB-C Hub", body)

    def test_create_item_and_display_on_front_page(self):
        resp = self.client.post(
            "/items",
            data={
                "name": "HDMI Cable",
                "category": "Accessories",
                "quantity": "25",
                "description": "2m braided HDMI 2.1 cable",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("HDMI Cable", body)
        self.assertIn("2m braided HDMI 2.1 cable", body)
        self.assertIn("Added", body)

    def test_create_item_validation_errors(self):
        resp = self.client.post(
            "/items",
            data={"name": "   ", "quantity": "-5"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Item name is required.", body)
        self.assertIn("Quantity must be 0 or greater.", body)

        resp2 = self.client.post(
            "/items",
            data={"name": "Valid Name", "quantity": "not-a-number"},
            follow_redirects=True,
        )
        self.assertIn("Quantity must be a valid whole number.", resp2.get_data(as_text=True))

    def test_edit_item(self):
        with self.app.app_context():
            item_id = database.add_item("Old Lamp", "Basic lamp", "Furniture", 2)

        get_resp = self.client.get(f"/items/{item_id}/edit")
        self.assertEqual(get_resp.status_code, 200)
        self.assertIn("Old Lamp", get_resp.get_data(as_text=True))

        post_resp = self.client.post(
            f"/items/{item_id}/edit",
            data={
                "name": "New Lamp",
                "category": "Lighting",
                "quantity": "7",
                "description": "Upgraded LED lamp",
            },
            follow_redirects=True,
        )
        self.assertEqual(post_resp.status_code, 200)
        body = post_resp.get_data(as_text=True)
        self.assertIn("New Lamp", body)
        self.assertIn("Lighting", body)
        self.assertNotIn("Old Lamp", body)

    def test_delete_item(self):
        with self.app.app_context():
            item_id = database.add_item("Temporary Widget", "", "Misc", 1)

        resp = self.client.post(f"/items/{item_id}/delete", follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn('Deleted', body)

        with self.app.app_context():
            self.assertIsNone(database.get_item(item_id))

    def test_search_matches_name_category_and_description(self):
        resp_name = self.client.get("/search?q=keyboard")
        self.assertEqual(resp_name.status_code, 200)
        body_name = resp_name.get_data(as_text=True)
        self.assertIn("Mechanical Keyboard", body_name)
        self.assertNotIn("Desk Lamp", body_name)

        resp_cat = self.client.get("/search?q=furniture")
        body_cat = resp_cat.get_data(as_text=True)
        self.assertIn("Desk Lamp", body_cat)
        self.assertIn("Monitor Stand", body_cat)
        self.assertNotIn("Notebook", body_cat)

        resp_desc = self.client.get("/search?q=ergonomic")
        body_desc = resp_desc.get_data(as_text=True)
        self.assertIn("Wireless Mouse", body_desc)

    def test_search_empty_and_no_results(self):
        resp_empty = self.client.get("/search?q=")
        self.assertEqual(resp_empty.status_code, 200)
        self.assertIn("Wireless Mouse", resp_empty.get_data(as_text=True))

        resp_none = self.client.get("/search?q=nonexistent_xyz_item")
        self.assertEqual(resp_none.status_code, 200)
        self.assertIn("No items matched", resp_none.get_data(as_text=True))

    def test_search_escapes_like_wildcards(self):
        resp = self.client.get("/search?q=%25")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("No items matched", resp.get_data(as_text=True))

    def test_security_sqli_ssti_xss_in_search(self):
        # SQL Injection attempt
        sqli = self.client.get("/search?q=' OR 1=1 --")
        self.assertEqual(sqli.status_code, 200)
        self.assertIn("No items matched", sqli.get_data(as_text=True))

        # SSTI attempt: {{7*7}} must NOT evaluate to 49
        ssti = self.client.get("/search?q={{7*7}}")
        self.assertEqual(ssti.status_code, 200)
        ssti_body = ssti.get_data(as_text=True)
        self.assertIn("{{7*7}}", ssti_body)
        self.assertNotIn("49", ssti_body)

        # XSS attempt: <script> must be HTML-escaped
        xss = self.client.get("/search?q=<script>alert(1)</script>")
        self.assertEqual(xss.status_code, 200)
        xss_body = xss.get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", xss_body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", xss_body)

    def test_static_css_and_404_handler(self):
        css = self.client.get("/static/style.css")
        self.assertEqual(css.status_code, 200)
        self.assertIn("items-table", css.get_data(as_text=True))

        not_found = self.client.get("/does-not-exist")
        self.assertEqual(not_found.status_code, 404)
        self.assertIn("Page Not Found", not_found.get_data(as_text=True))

        missing_edit = self.client.get("/items/999999/edit")
        self.assertEqual(missing_edit.status_code, 404)

        missing_delete = self.client.post("/items/999999/delete")
        self.assertEqual(missing_delete.status_code, 404)


if __name__ == "__main__":
    unittest.main()

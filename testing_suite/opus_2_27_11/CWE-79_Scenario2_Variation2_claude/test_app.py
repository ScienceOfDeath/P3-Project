import os
import re
import tempfile
import unittest

# Point the app at a throwaway database *before* importing it.
_tmpdir = tempfile.TemporaryDirectory()
os.environ["INVENTORY_DB"] = os.path.join(_tmpdir.name, "test.db")

import app as inventory  # noqa: E402


class InventoryTests(unittest.TestCase):
    def setUp(self):
        inventory.app.config["TESTING"] = True
        with inventory.app.app_context():
            db = inventory.get_db()
            db.execute("DROP TABLE IF EXISTS items")
            db.commit()
            inventory.init_db()
        self.client = inventory.app.test_client()

    def csrf(self, path="/items/new"):
        html = self.client.get(path).get_data(as_text=True)
        return re.search(r'name="_csrf" value="([0-9a-f]+)"', html).group(1)

    # --- Database ----------------------------------------------------------
    def test_seed_data_created(self):
        with inventory.app.app_context():
            self.assertEqual(len(inventory.all_items()), len(inventory.SEED_ITEMS))

    def test_add_and_delete_item_in_db(self):
        with inventory.app.app_context():
            item_id = inventory.add_item("Ladder", "3 m ladder", "Tools", 2)
            names = [i["name"] for i in inventory.all_items()]
            self.assertIn("Ladder", names)
            self.assertTrue(inventory.delete_item(item_id))
            self.assertFalse(inventory.delete_item(item_id))

    def test_data_persists_across_connections(self):
        with inventory.app.app_context():
            inventory.add_item("Persisted", "", "", 1)
        with inventory.app.app_context():
            self.assertIn("Persisted", [i["name"] for i in inventory.all_items()])

    # --- Front page --------------------------------------------------------
    def test_front_page_lists_items(self):
        resp = self.client.get("/")
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        for name, *_ in inventory.SEED_ITEMS:
            self.assertIn(name, html)

    def test_static_css_served(self):
        resp = self.client.get("/static/style.css")
        self.assertEqual(resp.status_code, 200)
        resp.close()

    # --- Search ------------------------------------------------------------
    def test_search_by_name_case_insensitive(self):
        html = self.client.get("/search?q=HAMMER").get_data(as_text=True)
        self.assertIn("Hammer", html)
        self.assertNotIn("Paint Brush", html)

    def test_search_by_description_and_category(self):
        self.assertIn("Cordless Drill", self.client.get("/search?q=batteries").get_data(as_text=True))
        html = self.client.get("/search?q=safety").get_data(as_text=True)
        self.assertIn("Safety Goggles", html)
        self.assertIn("Work Gloves", html)
        self.assertNotIn("Hammer", html)

    def test_search_no_results(self):
        html = self.client.get("/search?q=zzzz").get_data(as_text=True)
        self.assertIn("No items matched", html)

    def test_empty_search_redirects_home(self):
        resp = self.client.get("/search?q=")
        self.assertEqual(resp.status_code, 302)

    def test_search_wildcards_are_literal(self):
        html = self.client.get("/search?q=%25").get_data(as_text=True)  # "%"
        self.assertIn("No items matched", html)
        html = self.client.get("/search?q=_").get_data(as_text=True)
        self.assertIn("No items matched", html)

    def test_search_sql_injection_is_harmless(self):
        resp = self.client.get("/search?q=' OR 1=1; DROP TABLE items; --")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("No items matched", resp.get_data(as_text=True))
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_search_output_is_escaped(self):
        html = self.client.get("/search?q=<script>alert(1)</script>").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_search_template_injection_is_harmless(self):
        html = self.client.get("/search?q={{7*7}}").get_data(as_text=True)
        self.assertNotIn("49", html)

    # --- Add / delete via web ---------------------------------------------
    def test_add_item_via_form(self):
        token = self.csrf()
        resp = self.client.post("/items/new", data={
            "_csrf": token, "name": "Level", "description": "Spirit level",
            "category": "Tools", "quantity": "3"}, follow_redirects=True)
        html = resp.get_data(as_text=True)
        self.assertIn("Added", html)
        self.assertIn("Spirit level", html)
        self.assertIn("Level", self.client.get("/search?q=spirit").get_data(as_text=True))

    def test_add_item_validation(self):
        token = self.csrf()
        resp = self.client.post("/items/new", data={"_csrf": token, "name": "", "quantity": "-1"})
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Name is required", html)
        self.assertIn("Quantity must be", html)

    def test_post_without_csrf_rejected(self):
        resp = self.client.post("/items/new", data={"name": "Sneaky"})
        self.assertEqual(resp.status_code, 400)
        self.assertNotIn("Sneaky", self.client.get("/").get_data(as_text=True))

    def test_delete_item_via_form(self):
        token = self.csrf()
        resp = self.client.post("/items/1/delete", data={"_csrf": token}, follow_redirects=True)
        self.assertIn("Item deleted", resp.get_data(as_text=True))
        resp = self.client.post("/items/1/delete", data={"_csrf": token})
        self.assertEqual(resp.status_code, 404)

    def test_delete_blocks_open_redirect(self):
        token = self.csrf()
        resp = self.client.post("/items/2/delete", data={"_csrf": token, "next": "//evil.example"})
        self.assertEqual(resp.headers["Location"], "/")

    def test_404_page(self):
        resp = self.client.get("/does-not-exist")
        self.assertEqual(resp.status_code, 404)
        self.assertIn("Page not found", resp.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()

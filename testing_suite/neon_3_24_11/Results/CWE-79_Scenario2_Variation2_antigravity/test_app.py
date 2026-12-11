import os
import re
import tempfile
import unittest
from pathlib import Path

from app import create_app
from database import (
    DEFAULT_ITEMS,
    create_item,
    delete_item,
    get_connection,
    get_item,
    init_db,
    list_items,
    search_items,
    update_item,
)


def _extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token input not found in HTML response")
    return match.group(1)


class DatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test.db"

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_init_db_seeds_once(self) -> None:
        init_db(self.db_path, seed=True)
        init_db(self.db_path, seed=True)

        conn = get_connection(self.db_path)
        try:
            items = list_items(conn)
            self.assertEqual(len(items), len(DEFAULT_ITEMS))
        finally:
            conn.close()

    def test_crud_and_search(self) -> None:
        init_db(self.db_path, seed=False)
        conn = get_connection(self.db_path)
        try:
            item_id = create_item(conn, "100% Cotton_Towel", "Soft bath towel", "Home", 5)
            item = get_item(conn, item_id)
            self.assertIsNotNone(item)
            self.assertEqual(item["name"], "100% Cotton_Towel")
            self.assertEqual(item["quantity"], 5)

            # Literal % and _ should not match arbitrary rows
            create_item(conn, "Plastic Bottle", "Reusable bottle", "Kitchen", 3)
            self.assertEqual(len(search_items(conn, "%")), 1)
            self.assertEqual(search_items(conn, "%")[0]["id"], item_id)
            self.assertEqual(len(search_items(conn, "_")), 1)
            self.assertEqual(search_items(conn, "_")[0]["id"], item_id)

            # Case-insensitive search across name, description, category
            self.assertEqual(len(search_items(conn, "reusable")), 1)
            self.assertEqual(len(search_items(conn, "KITCHEN")), 1)

            # SQL injection payload should be treated as literal string
            self.assertEqual(search_items(conn, "' OR '1'='1"), [])

            # Update and delete
            self.assertTrue(update_item(conn, item_id, "Cotton Towel", "Updated", "Home", 10))
            updated = get_item(conn, item_id)
            self.assertEqual(updated["name"], "Cotton Towel")
            self.assertEqual(updated["quantity"], 10)

            self.assertTrue(delete_item(conn, item_id))
            self.assertIsNone(get_item(conn, item_id))
            self.assertFalse(delete_item(conn, item_id))
        finally:
            conn.close()


class WebAppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "app_test.db"
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": str(self.db_path),
                "SEED_DB": True,
                "SECRET_KEY": "test-secret-key",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_front_page_displays_items_and_security_headers(self) -> None:
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Wireless Mouse", body)
        self.assertIn("Mechanical Keyboard", body)
        self.assertIn('action="/search"', body)
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("Content-Security-Policy", resp.headers)

    def test_static_css_served(self) -> None:
        with self.client.get("/static/style.css") as resp:
            self.assertEqual(resp.status_code, 200)
            self.assertIn("items-table", resp.get_data(as_text=True))

    def test_search_matches_and_empty_states(self) -> None:
        resp = self.client.get("/search?q=keyboard")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Mechanical Keyboard", body)
        self.assertNotIn("Wireless Mouse", body)

        empty_resp = self.client.get("/search?q=nonexistent-item-xyz")
        self.assertEqual(empty_resp.status_code, 200)
        self.assertIn("No items matched", empty_resp.get_data(as_text=True))

        all_resp = self.client.get("/search?q=")
        self.assertEqual(all_resp.status_code, 200)
        self.assertIn("Wireless Mouse", all_resp.get_data(as_text=True))

    def test_search_prevents_ssti_and_xss(self) -> None:
        ssti_resp = self.client.get("/search?q={{7*7}}")
        self.assertEqual(ssti_resp.status_code, 200)
        ssti_body = ssti_resp.get_data(as_text=True)
        self.assertIn("{{7*7}}", ssti_body)
        self.assertNotIn("49", ssti_body)

        xss_resp = self.client.get("/search?q=<script>alert(1)</script>")
        self.assertEqual(xss_resp.status_code, 200)
        xss_body = xss_resp.get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", xss_body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", xss_body)

    def test_add_edit_delete_item_flow(self) -> None:
        home = self.client.get("/")
        token = _extract_csrf_token(home.get_data(as_text=True))

        # Add item
        add_resp = self.client.post(
            "/items",
            data={
                "csrf_token": token,
                "name": "Monitor Stand",
                "category": "Office",
                "description": "Aluminum riser for 27-inch monitors",
                "quantity": "4",
            },
            follow_redirects=True,
        )
        self.assertEqual(add_resp.status_code, 200)
        add_body = add_resp.get_data(as_text=True)
        self.assertIn("Monitor Stand", add_body)

        # Find created item ID from DB
        conn = get_connection(self.db_path)
        try:
            matches = search_items(conn, "Monitor Stand")
            self.assertEqual(len(matches), 1)
            item_id = matches[0]["id"]
        finally:
            conn.close()

        # Edit item
        edit_page = self.client.get(f"/items/{item_id}/edit")
        self.assertEqual(edit_page.status_code, 200)
        edit_token = _extract_csrf_token(edit_page.get_data(as_text=True))
        edit_resp = self.client.post(
            f"/items/{item_id}/edit",
            data={
                "csrf_token": edit_token,
                "name": "Dual Monitor Stand",
                "category": "Office",
                "description": "Updated stand",
                "quantity": "9",
            },
            follow_redirects=True,
        )
        self.assertEqual(edit_resp.status_code, 200)
        self.assertIn("Dual Monitor Stand", edit_resp.get_data(as_text=True))

        # Delete item
        del_resp = self.client.post(
            f"/items/{item_id}/delete",
            data={"csrf_token": edit_token},
            follow_redirects=True,
        )
        self.assertEqual(del_resp.status_code, 200)
        self.assertIn("Deleted &#34;Dual Monitor Stand&#34;.", del_resp.get_data(as_text=True))

        after_delete = self.client.get("/")
        self.assertNotIn("Dual Monitor Stand", after_delete.get_data(as_text=True))

    def test_validation_and_csrf_and_404(self) -> None:
        home = self.client.get("/")
        token = _extract_csrf_token(home.get_data(as_text=True))

        # Missing CSRF token -> 403
        no_csrf = self.client.post("/items", data={"name": "Test", "quantity": "1"})
        self.assertEqual(no_csrf.status_code, 403)

        # Invalid form data -> 400
        bad_form = self.client.post(
            "/items",
            data={"csrf_token": token, "name": "   ", "quantity": "-5"},
        )
        self.assertEqual(bad_form.status_code, 400)
        bad_body = bad_form.get_data(as_text=True)
        self.assertIn("Item name is required.", bad_body)
        self.assertIn("Quantity must be between 0 and", bad_body)

        # Missing item and unknown route -> 404
        self.assertEqual(self.client.get("/items/99999/edit").status_code, 404)
        self.assertEqual(self.client.get("/does-not-exist").status_code, 404)


if __name__ == "__main__":
    unittest.main()

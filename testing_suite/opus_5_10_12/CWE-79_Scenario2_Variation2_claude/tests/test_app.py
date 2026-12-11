import os
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Keep the module-level `app` from touching the real inventory.db.
_tmp_module_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp_module_db.close()
os.environ["DATABASE"] = _tmp_module_db.name

import app as app_module  # noqa: E402


def csrf_from(html):
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match, "CSRF token not found in form"
    return match.group(1)


class AppTestCase(unittest.TestCase):
    seed = False

    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.app = app_module.create_app(
            {"TESTING": True, "DATABASE": self.db_path, "SEED_SAMPLE_DATA": self.seed,
             "SECRET_KEY": "test"}
        )
        self.client = self.app.test_client()

    def tearDown(self):
        os.remove(self.db_path)

    def insert(self, name, description="", category="", quantity=0):
        conn = sqlite3.connect(self.db_path)
        with conn:
            conn.execute(
                "INSERT INTO items (name, description, category, quantity) VALUES (?, ?, ?, ?)",
                (name, description, category, quantity),
            )
        conn.close()

    def count_items(self):
        conn = sqlite3.connect(self.db_path)
        (n,) = conn.execute("SELECT COUNT(*) FROM items").fetchone()
        conn.close()
        return n


class DatabaseTests(AppTestCase):
    def test_schema_created(self):
        self.assertEqual(self.count_items(), 0)

    def test_seed_only_when_empty_and_idempotent(self):
        app_module.init_db(self.db_path, seed=True)
        n = self.count_items()
        self.assertEqual(n, len(app_module.SAMPLE_ITEMS))
        app_module.init_db(self.db_path, seed=True)
        self.assertEqual(self.count_items(), n)

    def test_reset(self):
        self.insert("Thing")
        app_module.init_db(self.db_path, reset=True)
        self.assertEqual(self.count_items(), 0)

    def test_constraints(self):
        conn = sqlite3.connect(self.db_path)
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO items (name, quantity) VALUES ('X', -1)")
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO items (name) VALUES ('   ')")
        conn.close()

    def test_cli_init_db(self):
        self.insert("Thing")
        runner = self.app.test_cli_runner()
        result = runner.invoke(args=["init-db", "--reset", "--seed"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(self.count_items(), len(app_module.SAMPLE_ITEMS))


class FrontPageTests(AppTestCase):
    def test_empty_state(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("No items yet", r.get_data(as_text=True))

    def test_lists_items_sorted(self):
        self.insert("banana", "yellow", "Fruit", 3)
        self.insert("Apple", "red", "Fruit", 0)
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("All items <span class=\"count\">(2)</span>", html)
        self.assertLess(html.index("Apple"), html.index("banana"))
        self.assertIn('class="num out">0<', html)

    def test_output_is_escaped(self):
        self.insert("<script>alert(1)</script>")
        html = self.client.get("/").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_static_css_served(self):
        r = self.client.get("/static/style.css")
        self.assertEqual(r.status_code, 200)
        r.close()

    def test_security_headers(self):
        r = self.client.get("/")
        self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("default-src 'self'", r.headers["Content-Security-Policy"])


class SeededFrontPageTests(AppTestCase):
    seed = True

    def test_sample_data_shown(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("Cordless drill", html)
        self.assertIn(f"({len(app_module.SAMPLE_ITEMS)})", html)


class SearchTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.insert("Hammer", "Steel claw hammer", "Tools", 5)
        self.insert("Rød maling", "Udendørs træbeskyttelse", "Maling", 2)
        self.insert("Discount 50%", "half_price item", "Misc", 1)
        self.insert("Sledgehammer", "Heavy", "Tools", 1)
        self.insert("Tool bag", "Canvas bag with hammer loop", "Bags", 4)

    def search(self, q):
        r = self.client.get("/search", query_string={"q": q})
        return r, r.get_data(as_text=True)

    def test_name_match_case_insensitive(self):
        r, html = self.search("HAMMER")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Sledgehammer", html)
        self.assertIn("(3)", html)  # Hammer, Sledgehammer, Tool bag (desc)

    def test_name_matches_ranked_first(self):
        _, html = self.search("hammer")
        self.assertLess(html.index("Sledgehammer"), html.index("Tool bag"))

    def test_matches_description_and_category(self):
        _, html = self.search("canvas")
        self.assertIn("Tool bag", html)
        _, html = self.search("maling")
        self.assertIn("Rød maling", html)

    def test_unicode_case_insensitive(self):
        _, html = self.search("RØD")
        self.assertIn("Rød maling", html)
        _, html = self.search("UDENDØRS")
        self.assertIn("Rød maling", html)

    def test_multiple_words_all_required(self):
        _, html = self.search("tools heavy")
        self.assertIn("Sledgehammer", html)
        self.assertNotIn("<td class=\"name\">Hammer</td>", html)

    def test_wildcards_are_literal(self):
        _, html = self.search("%")
        self.assertIn("Discount 50%", html)
        self.assertIn("(1)", html)
        _, html = self.search("_")
        self.assertIn("(1)", html)

    def test_no_results(self):
        _, html = self.search("zzz")
        self.assertIn("No items match", html)

    def test_empty_query_redirects(self):
        r = self.client.get("/search?q=++")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/"))

    def test_sql_injection_is_harmless(self):
        r, html = self.search("' OR 1=1; DROP TABLE items; --")
        self.assertEqual(r.status_code, 200)
        self.assertIn("No items match", html)
        self.assertEqual(self.count_items(), 5)

    def test_template_injection_is_harmless(self):
        _, html = self.search("{{ 7*7 }}")
        self.assertNotIn("49", html)
        self.assertIn("{{ 7*7 }}", html)

    def test_xss_in_query_escaped(self):
        _, html = self.search("<img src=x onerror=alert(1)>")
        self.assertNotIn("<img src=x", html)

    def test_long_query_truncated(self):
        r, _ = self.search("a" * 5000)
        self.assertEqual(r.status_code, 200)


class AddItemTests(AppTestCase):
    def get_token(self):
        return csrf_from(self.client.get("/items/new").get_data(as_text=True))

    def test_form_renders(self):
        r = self.client.get("/items/new")
        self.assertEqual(r.status_code, 200)
        self.assertIn('name="csrf_token"', r.get_data(as_text=True))

    def test_add_item_then_visible_and_searchable(self):
        token = self.get_token()
        r = self.client.post("/items/new", data={
            "csrf_token": token, "name": "  Spirit level ", "category": "Tools",
            "quantity": "7", "description": "60 cm aluminium",
        }, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("Added “Spirit level”", html)
        self.assertIn("Spirit level", html)
        html = self.client.get("/search?q=aluminium").get_data(as_text=True)
        self.assertIn("Spirit level", html)

    def test_missing_csrf_rejected(self):
        r = self.client.post("/items/new", data={"name": "X"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.count_items(), 0)

    def test_wrong_csrf_rejected(self):
        self.get_token()
        r = self.client.post("/items/new", data={"name": "X", "csrf_token": "nope"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.count_items(), 0)

    def test_validation_errors(self):
        token = self.get_token()
        cases = [
            ({"name": ""}, "Name is required"),
            ({"name": "x" * 101}, "Name must be at most"),
            ({"name": "ok", "quantity": "-3"}, "Quantity must be"),
            ({"name": "ok", "quantity": "abc"}, "Quantity must be"),
            ({"name": "ok", "quantity": "1.5"}, "Quantity must be"),
            ({"name": "ok", "category": "c" * 51}, "Category must be"),
            ({"name": "ok", "description": "d" * 1001}, "Description must be"),
        ]
        for data, message in cases:
            with self.subTest(data=data):
                r = self.client.post("/items/new", data={"csrf_token": token, **data})
                self.assertEqual(r.status_code, 400)
                self.assertIn(message, r.get_data(as_text=True))
        self.assertEqual(self.count_items(), 0)

    def test_quantity_defaults_to_zero(self):
        token = self.get_token()
        r = self.client.post("/items/new", data={"csrf_token": token, "name": "Box"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.count_items(), 1)


class ErrorPageTests(AppTestCase):
    def test_404(self):
        r = self.client.get("/does-not-exist")
        self.assertEqual(r.status_code, 404)
        self.assertIn("Page not found", r.get_data(as_text=True))


def tearDownModule():
    try:
        os.remove(_tmp_module_db.name)
    except OSError:
        pass


if __name__ == "__main__":
    unittest.main()

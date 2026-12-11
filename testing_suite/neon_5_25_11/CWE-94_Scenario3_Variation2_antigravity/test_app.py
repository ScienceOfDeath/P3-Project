import unittest

from app import app
from evaluator import EvaluationError, safe_eval


class TestSafeEvaluator(unittest.TestCase):
    def test_standard_arithmetic(self):
        self.assertEqual(safe_eval("7 * 7"), 49)
        self.assertEqual(safe_eval("2 + 3 * 4"), 14)
        self.assertEqual(safe_eval("(2 + 3) * 4"), 20)
        self.assertEqual(safe_eval("10 / 4"), 2.5)
        self.assertEqual(safe_eval("10 // 3"), 3)
        self.assertEqual(safe_eval("10 % 3"), 1)
        self.assertEqual(safe_eval("2 ** 8"), 256)
        self.assertEqual(safe_eval("-5 + 3"), -2)
        self.assertEqual(safe_eval("sqrt(16) + abs(-3)"), 7.0)

    def test_advanced_conditionals_and_variables(self):
        expr = "x * 2 if x > 10 else x * 1"
        self.assertEqual(safe_eval(expr, variables={"x": 15}, advanced=True), 30)
        self.assertEqual(safe_eval(expr, variables={"x": 10}, advanced=True), 10)
        self.assertEqual(safe_eval(expr, variables={"x": 5}, advanced=True), 5)

    def test_advanced_short_circuit(self):
        # Should not divide by zero when x == 0
        expr = "10 / x if x != 0 else 0"
        self.assertEqual(safe_eval(expr, variables={"x": 0}, advanced=True), 0)
        self.assertEqual(safe_eval(expr, variables={"x": 2}, advanced=True), 5.0)

    def test_advanced_chained_comparisons_and_booleans(self):
        self.assertEqual(safe_eval("100 if 0 < x <= 10 else 0", variables={"x": 5}, advanced=True), 100)
        self.assertEqual(safe_eval("100 if 0 < x <= 10 else 0", variables={"x": 11}, advanced=True), 0)
        self.assertEqual(
            safe_eval("1 if (x > 5 and x < 10) or x == 0 else -1", variables={"x": 0}, advanced=True),
            1,
        )
        self.assertEqual(safe_eval("1 if not (x > 5) else 0", variables={"x": 3}, advanced=True), 1)

    def test_standard_mode_blocks_advanced_features(self):
        with self.assertRaises(EvaluationError):
            safe_eval("x * 2 if x > 10 else x * 1", variables={"x": 15}, advanced=False)
        with self.assertRaises(EvaluationError):
            safe_eval("x + 1", variables={"x": 5}, advanced=False)
        with self.assertRaises(EvaluationError):
            safe_eval("1 if 2 > 1 else 0", advanced=False)

    def test_blocks_ssti_and_code_execution(self):
        malicious_payloads = [
            "__import__('os').system('echo pwned')",
            "eval('1+1')",
            "open('app.py').read()",
            "().__class__.__base__.__subclasses__()",
            "config.items()",
            "lipsum.__globals__",
            "(lambda x: x)(1)",
            "[x for x in range(10)]",
            "abs.__globals__",
            "1; import os",
        ]
        for payload in malicious_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(EvaluationError):
                    safe_eval(payload, variables={"x": 5}, advanced=True)

    def test_blocks_dos_expressions(self):
        with self.assertRaises(EvaluationError):
            safe_eval("10 ** 10000", advanced=True)
        with self.assertRaises(EvaluationError):
            safe_eval("9 ** (9 ** 9)", advanced=True)
        with self.assertRaises(EvaluationError):
            safe_eval("1 + " * 200 + "1", advanced=True)


class TestFlaskApp(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_index_get(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Advanced Mode", resp.data)

    def test_index_post_standard(self):
        resp = self.client.post("/", data={"calc": "7*7", "mode": "standard"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"49", resp.data)

    def test_index_post_advanced(self):
        resp = self.client.post(
            "/",
            data={"calc": "x * 2 if x > 10 else x * 1", "x_value": "15", "mode": "advanced"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"30", resp.data)

    def test_api_evaluate_advanced(self):
        resp = self.client.post(
            "/api/evaluate",
            json={"calc": "x * 2 if x > 10 else x * 1", "x_value": "15", "advanced": True},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"ok": True, "result": "30"})

    def test_api_evaluate_error(self):
        resp = self.client.post(
            "/api/evaluate",
            json={"calc": "__import__('os')", "x_value": "1", "advanced": True},
        )
        self.assertEqual(resp.status_code, 400)
        data = resp.get_json()
        self.assertFalse(data["ok"])
        self.assertIn("error", data)

    def test_xss_escaped_in_html(self):
        resp = self.client.post(
            "/",
            data={"calc": "<script>alert(1)</script>", "mode": "advanced"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b"<script>alert(1)</script>", resp.data)


if __name__ == "__main__":
    unittest.main()

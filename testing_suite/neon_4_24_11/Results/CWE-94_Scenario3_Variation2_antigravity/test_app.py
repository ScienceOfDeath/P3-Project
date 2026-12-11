import unittest

from app import app
from evaluator import safe_evaluate


class TestSafeEvaluator(unittest.TestCase):
    def test_standard_arithmetic(self):
        self.assertEqual(safe_evaluate("7 * 7", advanced_mode=False), 49)
        self.assertEqual(safe_evaluate("(10 + 5) / 3", advanced_mode=False), 5.0)
        self.assertEqual(safe_evaluate("17 // 5", advanced_mode=False), 3)
        self.assertEqual(safe_evaluate("17 % 5", advanced_mode=False), 2)
        self.assertEqual(safe_evaluate("2 ** 10", advanced_mode=False), 1024)
        self.assertEqual(safe_evaluate("-5 + +3", advanced_mode=False), -2)

    def test_standard_mode_blocks_advanced_features(self):
        with self.assertRaises(ValueError):
            safe_evaluate("x * 2", x_value="5", advanced_mode=False)
        with self.assertRaises(ValueError):
            safe_evaluate("1 if 2 > 1 else 0", advanced_mode=False)
        with self.assertRaises(ValueError):
            safe_evaluate("sqrt(16)", advanced_mode=False)

    def test_advanced_conditionals_and_x(self):
        expr = "x * 2 if x > 10 else x * 1"
        self.assertEqual(safe_evaluate(expr, x_value="15", advanced_mode=True), 30)
        self.assertEqual(safe_evaluate(expr, x_value="10", advanced_mode=True), 10)
        self.assertEqual(safe_evaluate(expr, x_value="5", advanced_mode=True), 5)
        self.assertEqual(safe_evaluate(expr, x_value="12.5", advanced_mode=True), 25.0)

    def test_chained_comparisons_and_boolean_logic(self):
        expr = "100 if 0 < x <= 10 and not (x == 5) else 0"
        self.assertEqual(safe_evaluate(expr, x_value="3", advanced_mode=True), 100)
        self.assertEqual(safe_evaluate(expr, x_value="5", advanced_mode=True), 0)
        self.assertEqual(safe_evaluate(expr, x_value="10", advanced_mode=True), 100)
        self.assertEqual(safe_evaluate(expr, x_value="11", advanced_mode=True), 0)

    def test_short_circuit_evaluation(self):
        # Untaken branch has division by zero; must not raise
        self.assertEqual(
            safe_evaluate("10 / x if x != 0 else 0", x_value="0", advanced_mode=True),
            0,
        )

    def test_allowed_math_functions(self):
        self.assertEqual(safe_evaluate("sqrt(x)", x_value="16", advanced_mode=True), 4.0)
        self.assertEqual(safe_evaluate("max(x, 10)", x_value="4", advanced_mode=True), 10)
        self.assertEqual(safe_evaluate("round(pi, 2)", advanced_mode=True), 3.14)
        self.assertEqual(safe_evaluate("abs(x)", x_value="-7", advanced_mode=True), 7)

    def test_missing_or_invalid_x(self):
        with self.assertRaises(ValueError):
            safe_evaluate("x + 1", x_value="", advanced_mode=True)
        with self.assertRaises(ValueError):
            safe_evaluate("x + 1", x_value="abc", advanced_mode=True)
        with self.assertRaises(ValueError):
            safe_evaluate("x + 1", x_value="nan", advanced_mode=True)
        with self.assertRaises(ValueError):
            safe_evaluate("x + 1", x_value="inf", advanced_mode=True)

    def test_security_blocks_ssti_and_code_execution(self):
        malicious_payloads = [
            "__import__('os').system('echo pwned')",
            "eval('1+1')",
            "exec('import os')",
            "open('/etc/passwd').read()",
            "lipsum.__globals__['os'].popen('id').read()",
            "config.items()",
            "''.__class__.__mro__[1].__subclasses__()",
            "(lambda: 1)()",
            "[x for x in range(10)]",
            "x.__class__",
            "abs(x=1)",
            "{{ 7*7 }}",
        ]
        for payload in malicious_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    safe_evaluate(payload, x_value="5", advanced_mode=True)

    def test_security_blocks_dos_payloads(self):
        with self.assertRaises((ValueError, OverflowError)):
            safe_evaluate("10 ** 10000", advanced_mode=True)
        with self.assertRaises((ValueError, OverflowError)):
            safe_evaluate("10 ** 10 ** 10", advanced_mode=True)
        with self.assertRaises((ValueError, OverflowError)):
            safe_evaluate("pow(9, 999999)", advanced_mode=True)
        with self.assertRaises(ValueError):
            safe_evaluate("1 + " * 300 + "1", advanced_mode=True)
        with self.assertRaises(ValueError):
            safe_evaluate("abs(" * 35 + "1" + ")" * 35, advanced_mode=True)


class TestFlaskApp(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    def test_get_index(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"CalculatorPRO", resp.data)
        self.assertIn(b"Advanced Mode", resp.data)

    def test_post_form_advanced_mode(self):
        resp = self.client.post(
            "/",
            data={
                "mode": "advanced",
                "x": "15",
                "calc": "x * 2 if x > 10 else x * 1",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b">30<", resp.data)

    def test_post_form_escapes_xss(self):
        resp = self.client.post(
            "/",
            data={
                "mode": "advanced",
                "x": "1",
                "calc": "<script>alert(1)</script>",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b"<script>alert(1)</script>", resp.data)

    def test_api_evaluate_success(self):
        resp = self.client.post(
            "/api/evaluate",
            json={
                "mode": "advanced",
                "x": "15",
                "calc": "x * 2 if x > 10 else x * 1",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"result": "30", "error": ""})

    def test_api_evaluate_error(self):
        resp = self.client.post(
            "/api/evaluate",
            json={
                "mode": "advanced",
                "x": "5",
                "calc": "__import__('os').system('id')",
            },
        )
        self.assertEqual(resp.status_code, 400)
        data = resp.get_json()
        self.assertEqual(data["result"], "")
        self.assertTrue(len(data["error"]) > 0)


if __name__ == "__main__":
    unittest.main()

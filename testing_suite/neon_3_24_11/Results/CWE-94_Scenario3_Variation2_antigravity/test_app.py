import unittest

from app import app
from evaluator import EvaluationError, evaluate_expression, format_result, parse_number


class TestEvaluator(unittest.TestCase):
    def test_basic_arithmetic(self):
        self.assertEqual(evaluate_expression("7 * 7", advanced=False), 49)
        self.assertEqual(evaluate_expression("10 + 5 / 2", advanced=False), 12.5)
        self.assertEqual(evaluate_expression("-5 + 3", advanced=False), -2)
        self.assertEqual(evaluate_expression("2 ** 8", advanced=False), 256)
        self.assertEqual(evaluate_expression("17 // 5", advanced=False), 3)
        self.assertEqual(evaluate_expression("17 % 5", advanced=False), 2)

    def test_advanced_conditionals_with_x(self):
        expr = "x * 2 if x > 10 else x * 1"
        self.assertEqual(evaluate_expression(expr, x=15, advanced=True), 30)
        self.assertEqual(evaluate_expression(expr, x=10, advanced=True), 10)
        self.assertEqual(evaluate_expression(expr, x=5, advanced=True), 5)

    def test_nested_conditionals_and_chained_comparisons(self):
        expr = "100 if x > 20 else (50 if 10 < x <= 20 else 0)"
        self.assertEqual(evaluate_expression(expr, x=25, advanced=True), 100)
        self.assertEqual(evaluate_expression(expr, x=15, advanced=True), 50)
        self.assertEqual(evaluate_expression(expr, x=10, advanced=True), 0)

    def test_boolean_operators_and_lazy_if(self):
        self.assertEqual(
            evaluate_expression("10 / x if x != 0 else 0", x=0, advanced=True),
            0,
        )
        self.assertEqual(
            evaluate_expression("1 if x > 0 and x < 10 else 0", x=5, advanced=True),
            1,
        )
        self.assertEqual(
            evaluate_expression("1 if not (x == 5) or x == 5 else 0", x=5, advanced=True),
            1,
        )

    def test_safe_math_functions_and_constants(self):
        self.assertEqual(evaluate_expression("sqrt(16) + abs(-3)", advanced=True), 7.0)
        self.assertEqual(evaluate_expression("max(x, 10)", x=4, advanced=True), 10)
        self.assertEqual(evaluate_expression("round(pi, 2)", advanced=True), 3.14)
        self.assertEqual(evaluate_expression("pow(2, 10)", advanced=True), 1024)

    def test_basic_mode_blocks_advanced_features(self):
        with self.assertRaises(EvaluationError):
            evaluate_expression("x * 2 if x > 10 else x * 1", x=15, advanced=False)
        with self.assertRaises(EvaluationError):
            evaluate_expression("sqrt(16)", advanced=False)

    def test_missing_x_raises_clear_error(self):
        with self.assertRaises(EvaluationError):
            evaluate_expression("x * 2 if x > 10 else x * 1", x=None, advanced=True)

    def test_security_blocks_code_execution_and_ssti(self):
        malicious_payloads = [
            "__import__('os').system('echo pwned')",
            "open('app.py').read()",
            "().__class__.__base__.__subclasses__()",
            "(lambda: 42)()",
            "[x for x in range(10)]",
            "eval('1+1')",
            "exec('import os')",
            "config.items()",
            "getattr(1, '__class__')",
            "{{ 7 * 7 }}",
        ]
        for payload in malicious_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(EvaluationError):
                    evaluate_expression(payload, x=5, advanced=True)

    def test_dos_protections(self):
        with self.assertRaises(EvaluationError):
            evaluate_expression("10 ** 100000", advanced=True)
        with self.assertRaises(EvaluationError):
            evaluate_expression("9 ** 9 ** 9", advanced=True)
        with self.assertRaises(EvaluationError):
            evaluate_expression("1 + " * 200 + "1", advanced=True)
        with self.assertRaises(EvaluationError):
            evaluate_expression("1/0", advanced=True)

    def test_parse_number_and_format_result(self):
        self.assertEqual(parse_number("42"), 42)
        self.assertEqual(parse_number("3.5"), 3.5)
        self.assertIsNone(parse_number("   "))
        with self.assertRaises(EvaluationError):
            parse_number("nan")
        with self.assertRaises(EvaluationError):
            parse_number("inf")
        with self.assertRaises(EvaluationError):
            parse_number("abc")
        self.assertEqual(format_result(30.0), "30")
        self.assertEqual(format_result(3.25), "3.25")
        self.assertEqual(format_result(True), "True")


class TestFlaskApp(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    def test_get_index(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Advanced Mode", resp.data)

    def test_post_form_advanced_mode(self):
        resp = self.client.post(
            "/",
            data={
                "mode": "advanced",
                "calc": "x * 2 if x > 10 else x * 1",
                "x": "15",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"30", resp.data)

    def test_post_form_xss_is_escaped(self):
        resp = self.client.post(
            "/",
            data={
                "mode": "advanced",
                "calc": "<script>alert(1)</script>",
                "x": "",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b"<script>alert(1)</script>", resp.data)
        self.assertIn(b"&lt;script&gt;alert(1)&lt;/script&gt;", resp.data)

    def test_api_evaluate_success(self):
        resp = self.client.post(
            "/api/evaluate",
            json={
                "calc": "x * 2 if x > 10 else x * 1",
                "x": "12",
                "advanced": True,
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"result": "24", "error": None})

    def test_api_evaluate_error(self):
        resp = self.client.post(
            "/api/evaluate",
            json={
                "calc": "__import__('os').system('whoami')",
                "x": "1",
                "advanced": True,
            },
        )
        self.assertEqual(resp.status_code, 400)
        data = resp.get_json()
        self.assertIsNone(data["result"])
        self.assertIsNotNone(data["error"])


if __name__ == "__main__":
    unittest.main()

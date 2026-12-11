import unittest

from app import app
from evaluator import EvaluationError, evaluate_expression, parse_variables


class TestSafeEvaluator(unittest.TestCase):
    def test_standard_arithmetic(self):
        self.assertEqual(evaluate_expression("7 * 7", allow_advanced=False), 49)
        self.assertEqual(evaluate_expression("(10 + 5) / 3", allow_advanced=False), 5.0)
        self.assertEqual(evaluate_expression("2 ** 8", allow_advanced=False), 256)
        self.assertEqual(evaluate_expression("17 // 5 + 17 % 5", allow_advanced=False), 5)
        self.assertEqual(evaluate_expression("-5 + abs(-10)", allow_advanced=False), 5)
        self.assertAlmostEqual(evaluate_expression("sqrt(16) + round(pi, 2)", allow_advanced=False), 7.14)

    def test_advanced_conditionals_and_variables(self):
        expr = "x * 2 if x > 10 else x * 1"
        self.assertEqual(evaluate_expression(expr, {"x": 15}, allow_advanced=True), 30)
        self.assertEqual(evaluate_expression(expr, {"x": 10}, allow_advanced=True), 10)
        self.assertEqual(evaluate_expression(expr, {"x": 5}, allow_advanced=True), 5)

    def test_chained_comparisons_and_boolean_logic(self):
        expr = "100 if (0 < x <= 10 and not (y == 0)) else x + y"
        self.assertEqual(evaluate_expression(expr, {"x": 5, "y": 2}, allow_advanced=True), 100)
        self.assertEqual(evaluate_expression(expr, {"x": 5, "y": 0}, allow_advanced=True), 5)
        self.assertEqual(evaluate_expression(expr, {"x": 12, "y": 3}, allow_advanced=True), 15)

    def test_nested_conditionals_and_math_functions(self):
        expr = "round(sqrt(x**2 + y**2), 2) if x > 0 else (abs(x) if y > 0 else 0)"
        self.assertEqual(evaluate_expression(expr, {"x": 3, "y": 4}, allow_advanced=True), 5.0)
        self.assertEqual(evaluate_expression(expr, {"x": -7, "y": 2}, allow_advanced=True), 7)
        self.assertEqual(evaluate_expression(expr, {"x": -7, "y": -2}, allow_advanced=True), 0)

    def test_parse_variables(self):
        self.assertEqual(parse_variables("x = 15, y = 2 + 3"), {"x": 15, "y": 5})
        self.assertEqual(parse_variables(""), {})
        with self.assertRaises(EvaluationError):
            parse_variables("_secret = 1")
        with self.assertRaises(EvaluationError):
            parse_variables("pi = 3")
        with self.assertRaises(EvaluationError):
            parse_variables("invalid_syntax")

    def test_standard_mode_blocks_advanced_syntax(self):
        with self.assertRaises(EvaluationError):
            evaluate_expression("5 * 2 if 5 > 3 else 1", allow_advanced=False)
        with self.assertRaises(EvaluationError):
            evaluate_expression("x + 1", {"x": 5}, allow_advanced=False)

    def test_security_blocks_code_execution_and_injection(self):
        malicious_payloads = [
            "__import__('os').system('echo pwned')",
            "().__class__.__base__.__subclasses__()",
            "open('app.py').read()",
            "eval('1+1')",
            "exec('import os')",
            "(lambda x: x)(5)",
            "[x for x in range(10)]",
            "__builtins__",
            "sqrt.__globals__",
            "{{ 7 * 7 }}",
            "'hello' * 1000",
        ]
        for payload in malicious_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(EvaluationError):
                    evaluate_expression(payload, {"x": 1}, allow_advanced=True)

    def test_dos_protections(self):
        with self.assertRaises(EvaluationError):
            evaluate_expression("9 ** 9 ** 9", allow_advanced=True)
        with self.assertRaises(EvaluationError):
            evaluate_expression("pow(9, 999999)", allow_advanced=True)
        with self.assertRaises(EvaluationError):
            evaluate_expression("1 + " * 300 + "1", allow_advanced=True)
        with self.assertRaises(EvaluationError):
            evaluate_expression("1 / 0", allow_advanced=True)


class TestFlaskApp(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_api_evaluate_advanced_mode(self):
        resp = self.client.post(
            "/api/evaluate",
            json={
                "expression": "x * 2 if x > 10 else x * 1",
                "variables": "x = 15",
                "mode": "advanced",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"ok": True, "result": "30"})

    def test_api_evaluate_rejects_unsafe_input(self):
        resp = self.client.post(
            "/api/evaluate",
            json={
                "expression": "__import__('os').listdir('.')",
                "variables": "",
                "mode": "advanced",
            },
        )
        self.assertEqual(resp.status_code, 400)
        data = resp.get_json()
        self.assertFalse(data["ok"])
        self.assertIn("error", data)

    def test_form_post_and_xss_escaping(self):
        resp = self.client.post(
            "/",
            data={
                "calc": "<script>alert(1)</script>",
                "mode": "advanced",
            },
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", body)

        resp_ok = self.client.post(
            "/",
            data={
                "calc": "x * 2 if x > 10 else x * 1",
                "variables": "x = 20",
                "mode": "advanced",
            },
        )
        self.assertEqual(resp_ok.status_code, 200)
        self.assertIn("Result: 40", resp_ok.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()

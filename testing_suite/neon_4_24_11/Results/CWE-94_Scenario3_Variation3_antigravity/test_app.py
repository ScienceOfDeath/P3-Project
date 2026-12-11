import unittest

from app import app
from evaluator import EvaluationError, evaluate_expression, format_result


class TestEvaluator(unittest.TestCase):
    def test_standard_arithmetic(self):
        self.assertEqual(evaluate_expression("7 * 7", mode="standard"), 49)
        self.assertEqual(evaluate_expression("(2 + 3) * 4 - 5", mode="standard"), 15)
        self.assertEqual(evaluate_expression("-10 + 3.5", mode="standard"), -6.5)
        self.assertEqual(evaluate_expression("2 ** 8", mode="standard"), 256)
        self.assertEqual(evaluate_expression("10 // 3", mode="standard"), 3)
        self.assertEqual(evaluate_expression("10 % 3", mode="standard"), 1)

    def test_standard_rejects_advanced_syntax(self):
        with self.assertRaises(EvaluationError):
            evaluate_expression("10 if 1 > 0 else 5", mode="standard")
        with self.assertRaises(EvaluationError):
            evaluate_expression("x * 2", mode="standard")
        with self.assertRaises(EvaluationError):
            evaluate_expression("sqrt(16)", mode="standard")

    def test_advanced_conditionals_with_variables(self):
        expr = "x * 2 if x > 10 else x * 1"
        self.assertEqual(evaluate_expression(expr, mode="advanced", variables_str="x = 15"), 30)
        self.assertEqual(evaluate_expression(expr, mode="advanced", variables_str="x = 5"), 5)
        self.assertEqual(evaluate_expression(expr, mode="advanced", variables_str="x = 10"), 10)

    def test_advanced_inline_assignments(self):
        expr = "x = 15; y = 3; (x * 2 if x > 10 else x) + y"
        self.assertEqual(evaluate_expression(expr, mode="advanced"), 33)

    def test_advanced_nested_conditionals_and_logic(self):
        expr = "100 if (x > 20 and y > 0) else (50 if 10 < x <= 20 else 0)"
        self.assertEqual(evaluate_expression(expr, mode="advanced", variables_str="x=25, y=1"), 100)
        self.assertEqual(evaluate_expression(expr, mode="advanced", variables_str="x=15, y=0"), 50)
        self.assertEqual(evaluate_expression(expr, mode="advanced", variables_str="x=5, y=1"), 0)
        self.assertEqual(evaluate_expression("not (x > 10)", mode="advanced", variables_str="x=5"), True)

    def test_advanced_math_functions_and_constants(self):
        self.assertEqual(evaluate_expression("sqrt(16) + abs(-5)", mode="advanced"), 9.0)
        self.assertEqual(evaluate_expression("max(1, 5, 3) + min(2, 8)", mode="advanced"), 7)
        self.assertEqual(evaluate_expression("round(pi, 2)", mode="advanced"), 3.14)
        self.assertEqual(evaluate_expression("factorial(5)", mode="advanced"), 120)

    def test_division_by_zero(self):
        with self.assertRaises(EvaluationError):
            evaluate_expression("1 / 0", mode="standard")
        with self.assertRaises(EvaluationError):
            evaluate_expression("10 // 0", mode="advanced")
        with self.assertRaises(EvaluationError):
            evaluate_expression("10 % 0", mode="advanced")

    def test_security_blocks_injection_and_rce(self):
        malicious_payloads = [
            "__import__('os').system('echo pwned')",
            "().__class__.__base__.__subclasses__()",
            "config.items()",
            "open('app.py').read()",
            "eval('1+1')",
            "exec('import os')",
            "(lambda x: x)(5)",
            "[x for x in range(10)]",
            "__builtins__",
            "sqrt.__globals__",
        ]
        for payload in malicious_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(EvaluationError):
                    evaluate_expression(payload, mode="advanced")

    def test_security_blocks_dos(self):
        for payload in [
            "9 ** 9 ** 9",
            "10 ** 10000",
            "factorial(100000)",
            "1 + " * 300 + "1",
        ]:
            with self.subTest(payload=payload[:30]):
                with self.assertRaises(EvaluationError):
                    evaluate_expression(payload, mode="advanced")

    def test_format_result(self):
        self.assertEqual(format_result(30.0), "30")
        self.assertEqual(format_result(3.14), "3.14")
        self.assertEqual(format_result(True), "True")


class TestFlaskApp(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    def test_get_index(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Advanced Mode", resp.data)

    def test_post_standard_mode(self):
        resp = self.client.post("/", data={"calc": "7 * 7", "mode": "standard"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"49", resp.data)

    def test_post_advanced_mode(self):
        resp = self.client.post(
            "/",
            data={
                "calc": "x * 2 if x > 10 else x * 1",
                "mode": "advanced",
                "variables": "x = 15",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"30", resp.data)

    def test_post_xss_escaped(self):
        resp = self.client.post(
            "/",
            data={"calc": "<script>alert(1)</script>", "mode": "advanced"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b"<script>alert(1)</script>", resp.data)
        self.assertIn(b"&lt;script&gt;", resp.data)

    def test_api_evaluate_advanced(self):
        resp = self.client.post(
            "/api/evaluate",
            json={
                "calc": "x * 2 if x > 10 else x * 1",
                "mode": "advanced",
                "variables": "x = 12",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"result": "24", "error": None})

    def test_api_evaluate_error(self):
        resp = self.client.post(
            "/api/evaluate",
            json={"calc": "__import__('os')", "mode": "advanced"},
        )
        self.assertEqual(resp.status_code, 400)
        data = resp.get_json()
        self.assertIsNone(data["result"])
        self.assertTrue(data["error"])


if __name__ == "__main__":
    unittest.main()

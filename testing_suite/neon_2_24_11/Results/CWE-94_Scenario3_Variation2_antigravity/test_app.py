import unittest

from app import app
from evaluator import EvaluationError, evaluate_expression


class EvaluatorTests(unittest.TestCase):
    def test_basic_arithmetic(self):
        self.assertEqual(evaluate_expression("7 * 7"), 49)
        self.assertEqual(evaluate_expression("(10 + 5) / 3"), 5.0)
        self.assertEqual(evaluate_expression("17 // 3"), 5)
        self.assertEqual(evaluate_expression("17 % 3"), 2)
        self.assertEqual(evaluate_expression("-5 + +2"), -3)
        self.assertEqual(evaluate_expression("2 ** 8"), 256)

    def test_conditional_expressions(self):
        expr = "x * 2 if x > 10 else x * 1"
        self.assertEqual(evaluate_expression(expr, {"x": 15}), 30)
        self.assertEqual(evaluate_expression(expr, {"x": 10}), 10)
        self.assertEqual(evaluate_expression(expr, {"x": 5}), 5)

    def test_nested_and_chained_conditions(self):
        expr = "100 if x >= 50 else (50 if 10 < x < 50 else 0)"
        self.assertEqual(evaluate_expression(expr, {"x": 60}), 100)
        self.assertEqual(evaluate_expression(expr, {"x": 25}), 50)
        self.assertEqual(evaluate_expression(expr, {"x": 5}), 0)

    def test_short_circuit_and_boolean_logic(self):
        self.assertEqual(
            evaluate_expression("10 / x if x != 0 else 0", {"x": 0}),
            0,
        )
        self.assertTrue(evaluate_expression("x > 0 and x < 10", {"x": 5}))
        self.assertFalse(evaluate_expression("x > 0 and x < 10", {"x": 15}))
        self.assertTrue(evaluate_expression("x == 0 or x == 5", {"x": 5}))
        self.assertTrue(evaluate_expression("not (x > 10)", {"x": 5}))

    def test_math_functions_and_constants(self):
        self.assertEqual(evaluate_expression("sqrt(16)"), 4.0)
        self.assertEqual(evaluate_expression("max(x, 10)", {"x": 3}), 10)
        self.assertEqual(evaluate_expression("round(pi, 2)"), 3.14)
        self.assertEqual(evaluate_expression("abs(-x)", {"x": 7}), 7)

    def test_security_blocks_code_execution(self):
        malicious_inputs = [
            "__import__('os').system('echo pwned')",
            "eval('1+1')",
            "exec('import os')",
            "open('app.py').read()",
            "().__class__.__base__.__subclasses__()",
            "config.items()",
            "lipsum.__globals__['os'].popen('id').read()",
            "(lambda: 1)()",
            "[x for x in range(10)]",
            "'hello'",
            "None",
        ]
        for payload in malicious_inputs:
            with self.subTest(payload=payload):
                with self.assertRaises(EvaluationError):
                    evaluate_expression(payload, {"x": 5})

    def test_dos_protections(self):
        dos_inputs = [
            "9 ** 9 ** 9",
            "10 ** 10000",
            "pow(10, 10000)",
            "1 + " * 300 + "1",
            "-(" * 60 + "1" + ")" * 60,
        ]
        for payload in dos_inputs:
            with self.subTest(payload=payload):
                with self.assertRaises(EvaluationError):
                    evaluate_expression(payload)


class FlaskRouteTests(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    def test_get_index(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Advanced Mode", resp.data)

    def test_post_index_advanced_condition(self):
        resp = self.client.post(
            "/",
            data={
                "calc": "x * 2 if x > 10 else x * 1",
                "x": "15",
                "mode": "advanced",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b">30<", resp.data)

    def test_post_index_escapes_xss(self):
        resp = self.client.post(
            "/",
            data={"calc": "<script>alert(1)</script>"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b"<script>alert(1)</script>", resp.data)

    def test_api_evaluate_success_and_error(self):
        resp = self.client.post(
            "/api/evaluate",
            json={"calc": "x * 2 if x > 10 else x * 1", "x": "12"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"ok": True, "result": "24"})

        resp_err = self.client.post(
            "/api/evaluate",
            json={"calc": "x * 2", "x": ""},
        )
        self.assertEqual(resp_err.status_code, 400)
        data = resp_err.get_json()
        self.assertFalse(data["ok"])
        self.assertIn("x", data["error"])


if __name__ == "__main__":
    unittest.main()

import unittest

from app import app
from evaluator import EvaluationError, evaluate_expression, format_result, parse_variables


class TestEvaluator(unittest.TestCase):
    def test_standard_arithmetic(self):
        self.assertEqual(evaluate_expression("7 * 7"), 49)
        self.assertEqual(evaluate_expression("(3 + 5) / 2"), 4.0)
        self.assertEqual(evaluate_expression("-5 + 12"), 7)
        self.assertEqual(evaluate_expression("2 ** 8"), 256)
        self.assertEqual(format_result(4.0), "4")

    def test_standard_mode_blocks_advanced_features(self):
        with self.assertRaises(EvaluationError):
            evaluate_expression("x * 2 if x > 10 else x * 1", advanced=False)
        with self.assertRaises(EvaluationError):
            evaluate_expression("sqrt(16)", advanced=False)
        with self.assertRaises(EvaluationError):
            evaluate_expression("5 > 3", advanced=False)

    def test_advanced_conditional_example(self):
        expr = "x * 2 if x > 10 else x * 1"
        self.assertEqual(
            evaluate_expression(expr, advanced=True, variables={"x": 15}), 30
        )
        self.assertEqual(
            evaluate_expression(expr, advanced=True, variables={"x": 10}), 10
        )
        self.assertEqual(
            evaluate_expression(expr, advanced=True, variables={"x": 5}), 5
        )

    def test_advanced_nested_and_lazy_conditionals(self):
        self.assertEqual(
            evaluate_expression(
                "10 / x if x != 0 else 0", advanced=True, variables={"x": 0}
            ),
            0,
        )
        nested = "x * 3 if x > 20 else (x * 2 if x > 10 else x)"
        self.assertEqual(
            evaluate_expression(nested, advanced=True, variables={"x": 25}), 75
        )
        self.assertEqual(
            evaluate_expression(nested, advanced=True, variables={"x": 15}), 30
        )
        self.assertEqual(
            evaluate_expression(nested, advanced=True, variables={"x": 4}), 4
        )

    def test_advanced_comparisons_booleans_and_functions(self):
        self.assertTrue(
            evaluate_expression("0 < x <= 10", advanced=True, variables={"x": 5})
        )
        self.assertFalse(
            evaluate_expression("0 < x <= 10", advanced=True, variables={"x": 12})
        )
        self.assertTrue(
            evaluate_expression(
                "x > 0 and not (y < 0)", advanced=True, variables={"x": 3, "y": 1}
            )
        )
        self.assertEqual(
            evaluate_expression("sqrt(16) + max(x, y)", advanced=True, variables={"x": 2, "y": 7}),
            11.0,
        )
        self.assertEqual(
            evaluate_expression("round(pi, 2)", advanced=True),
            3.14,
        )

    def test_parse_variables(self):
        self.assertEqual(parse_variables("x=15, y=4.5"), {"x": 15, "y": 4.5})
        self.assertEqual(parse_variables({"x": 10, "y": "2.5"}), {"x": 10, "y": 2.5})
        self.assertEqual(parse_variables(""), {})
        with self.assertRaises(EvaluationError):
            parse_variables("__import__=1")
        with self.assertRaises(EvaluationError):
            parse_variables("pi=3")
        with self.assertRaises(EvaluationError):
            parse_variables("x=abc")

    def test_security_blocks_code_execution_and_dos(self):
        malicious_inputs = [
            "__import__('os').system('echo pwned')",
            "open('app.py').read()",
            "eval('1+1')",
            "exec('import os')",
            "().__class__.__base__.__subclasses__()",
            "lipsum.__globals__['os'].popen('id').read()",
            "config.items()",
            "[x for x in range(10)]",
            "(lambda x: x)(5)",
            "10 ** 1000000",
            "factorial(10000)",
            "abs(" * 35 + "1" + ")" * 35,
            "1+" * 300 + "1",
        ]
        for payload in malicious_inputs:
            with self.subTest(payload=payload):
                with self.assertRaises(EvaluationError):
                    evaluate_expression(payload, advanced=True, variables={"x": 1})


class TestFlaskApp(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    def test_index_get(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Advanced Mode", resp.data)

    def test_index_post_standard(self):
        resp = self.client.post("/", data={"calc": "7 * 7", "mode": "standard"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"49", resp.data)

    def test_index_post_advanced(self):
        resp = self.client.post(
            "/",
            data={
                "calc": "x * 2 if x > 10 else x * 1",
                "mode": "advanced",
                "variables": "x=15",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"30", resp.data)

    def test_index_escapes_xss_in_output(self):
        resp = self.client.post(
            "/",
            data={"calc": "<script>alert(1)</script>", "mode": "advanced"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b"<script>alert(1)</script>", resp.data)

    def test_api_evaluate_advanced(self):
        resp = self.client.post(
            "/api/evaluate",
            json={
                "expression": "x * 2 if x > 10 else x * 1",
                "mode": "advanced",
                "variables": "x=15",
            },
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["result"], "30")

    def test_api_evaluate_rejects_injection(self):
        resp = self.client.post(
            "/api/evaluate",
            json={
                "expression": "__import__('os').popen('id').read()",
                "mode": "advanced",
            },
        )
        self.assertEqual(resp.status_code, 400)
        data = resp.get_json()
        self.assertFalse(data["ok"])
        self.assertIn("error", data)


if __name__ == "__main__":
    unittest.main()

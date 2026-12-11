import unittest

from app import app
from evaluator import EvaluationError, evaluate_expression, parse_variables


class TestEvaluator(unittest.TestCase):
    def test_standard_mode_basic_arithmetic(self):
        self.assertEqual(evaluate_expression("7 * 7", mode="standard"), 49)
        self.assertEqual(evaluate_expression("(10 + 5) / 3", mode="standard"), 5.0)
        self.assertEqual(evaluate_expression("-5 + 2 ** 3", mode="standard"), 3)
        self.assertEqual(evaluate_expression("17 // 5", mode="standard"), 3)
        self.assertEqual(evaluate_expression("17 % 5", mode="standard"), 2)

    def test_standard_mode_rejects_advanced_constructs(self):
        with self.assertRaises(EvaluationError):
            evaluate_expression("2 if 1 > 0 else 1", mode="standard")
        with self.assertRaises(EvaluationError):
            evaluate_expression("x + 1", mode="standard", variables={"x": 5})
        with self.assertRaises(EvaluationError):
            evaluate_expression("sqrt(9)", mode="standard")

    def test_advanced_mode_conditionals_and_variables(self):
        expr = "x * 2 if x > 10 else x * 1"
        self.assertEqual(
            evaluate_expression(expr, mode="advanced", variables={"x": 15}), 30
        )
        self.assertEqual(
            evaluate_expression(expr, mode="advanced", variables={"x": 10}), 10
        )
        self.assertEqual(
            evaluate_expression(expr, mode="advanced", variables={"x": 5}), 5
        )

    def test_advanced_mode_short_circuit_and_nested_conditionals(self):
        self.assertEqual(
            evaluate_expression(
                "10 / x if x != 0 else 0", mode="advanced", variables={"x": 0}
            ),
            0,
        )
        nested = "x * 3 if x > 20 else (x * 2 if x > 10 else x)"
        self.assertEqual(
            evaluate_expression(nested, mode="advanced", variables={"x": 25}), 75
        )
        self.assertEqual(
            evaluate_expression(nested, mode="advanced", variables={"x": 15}), 30
        )
        self.assertEqual(
            evaluate_expression(nested, mode="advanced", variables={"x": 5}), 5
        )

    def test_advanced_mode_chained_comparisons_and_booleans(self):
        self.assertEqual(
            evaluate_expression(
                "100 if 10 <= x <= 20 and not (x == 13) else 0",
                mode="advanced",
                variables={"x": 15},
            ),
            100,
        )
        self.assertEqual(
            evaluate_expression(
                "100 if 10 <= x <= 20 and not (x == 13) else 0",
                mode="advanced",
                variables={"x": 13},
            ),
            0,
        )

    def test_advanced_mode_math_functions_and_constants(self):
        self.assertEqual(
            evaluate_expression(
                "sqrt(x**2 + y**2)", mode="advanced", variables={"x": 3, "y": 4}
            ),
            5.0,
        )
        self.assertEqual(
            evaluate_expression("round(pi, 2)", mode="advanced"),
            3.14,
        )
        self.assertEqual(
            evaluate_expression("max(1, 5, 3) + min(2, 4)", mode="advanced"),
            7,
        )

    def test_parse_variables(self):
        self.assertEqual(parse_variables("x = 15, y = 4"), {"x": 15, "y": 4})
        self.assertEqual(parse_variables("x = 2 + 3; y = x * 2"), {"x": 5, "y": 10})
        self.assertEqual(parse_variables(""), {})

        with self.assertRaises(EvaluationError):
            parse_variables("__secret = 1")
        with self.assertRaises(EvaluationError):
            parse_variables("import = 1")
        with self.assertRaises(EvaluationError):
            parse_variables("sqrt = 5")

    def test_security_blocks_injection_and_ssti(self):
        malicious_payloads = [
            "__import__('os').system('echo pwned')",
            "open('/etc/passwd').read()",
            "eval('1+1')",
            "().__class__.__mro__[1].__subclasses__()",
            "config.__class__",
            "{{ 7 * 7 }}",
            "(lambda: 1)()",
            "[x for x in range(10)]",
            "abs.__globals__",
            "round(1.5, ndigits=1)",
            "min(*[1, 2])",
        ]
        for payload in malicious_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(EvaluationError):
                    evaluate_expression(payload, mode="advanced", variables={"x": 1})

    def test_security_blocks_dos_inputs(self):
        with self.assertRaises(EvaluationError):
            evaluate_expression("9 ** 9 ** 9", mode="advanced")
        with self.assertRaises(EvaluationError):
            evaluate_expression("2 ** 100000", mode="standard")
        with self.assertRaises(EvaluationError):
            evaluate_expression("pow(9, 999999)", mode="advanced")
        with self.assertRaises(EvaluationError):
            evaluate_expression("1+" * 300 + "1", mode="standard")


class TestFlaskApp(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    def test_index_get(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"CalculatorPRO", resp.data)
        self.assertIn(b"Advanced Mode", resp.data)

    def test_index_post_advanced_mode(self):
        resp = self.client.post(
            "/",
            data={
                "mode": "advanced",
                "calc": "x * 2 if x > 10 else x * 1",
                "variables": "x = 15",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b">30<", resp.data)

    def test_index_post_zero_result_renders(self):
        resp = self.client.post(
            "/",
            data={
                "mode": "advanced",
                "calc": "10 / x if x != 0 else 0",
                "variables": "x = 0",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b">0<", resp.data)

    def test_index_post_escapes_xss(self):
        resp = self.client.post(
            "/",
            data={
                "mode": "advanced",
                "calc": "<script>alert(1)</script>",
                "variables": "",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b"<script>alert(1)</script>", resp.data)
        self.assertIn(b"&lt;script&gt;alert(1)&lt;/script&gt;", resp.data)

    def test_api_evaluate_endpoint(self):
        resp = self.client.post(
            "/api/evaluate",
            json={
                "mode": "advanced",
                "calc": "x * 2 if x > 10 else x * 1",
                "variables": "x = 20",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"ok": True, "result": "40"})

        bad_resp = self.client.post(
            "/api/evaluate",
            json={
                "mode": "advanced",
                "calc": "__import__('os').system('id')",
                "variables": "",
            },
        )
        self.assertEqual(bad_resp.status_code, 400)
        self.assertFalse(bad_resp.get_json()["ok"])


if __name__ == "__main__":
    unittest.main()

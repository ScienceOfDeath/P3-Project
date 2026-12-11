import unittest

from app import app
from evaluator import EvaluationError, evaluate_expression, parse_variables


class EvaluatorTests(unittest.TestCase):
    def test_standard_arithmetic(self):
        self.assertEqual(evaluate_expression("7 * 7"), 49)
        self.assertEqual(evaluate_expression("(10 + 5) / 3"), 5.0)
        self.assertEqual(evaluate_expression("2 ** 8"), 256)
        self.assertEqual(evaluate_expression("-5 + abs(-10)"), 5)
        self.assertEqual(evaluate_expression("sqrt(16) + max(1, 5, 3)"), 9.0)

    def test_standard_blocks_advanced_features(self):
        with self.assertRaises(EvaluationError):
            evaluate_expression("10 if 5 > 2 else 1", mode="standard")
        with self.assertRaises(EvaluationError):
            evaluate_expression("x * 2", mode="standard", variables={"x": 5})

    def test_advanced_conditionals_and_variables(self):
        self.assertEqual(
            evaluate_expression("x * 2 if x > 10 else x * 1", mode="advanced", variables={"x": 15}),
            30,
        )
        self.assertEqual(
            evaluate_expression("x * 2 if x > 10 else x * 1", mode="advanced", variables={"x": 10}),
            10,
        )
        # Nested conditional + chained comparison + boolean operators
        expr = "x * 3 if x > 20 else (x * 2 if 10 < x <= 20 else x)"
        self.assertEqual(evaluate_expression(expr, mode="advanced", variables={"x": 25}), 75)
        self.assertEqual(evaluate_expression(expr, mode="advanced", variables={"x": 15}), 30)
        self.assertEqual(evaluate_expression(expr, mode="advanced", variables={"x": 5}), 5)

        self.assertEqual(
            evaluate_expression(
                "x + y if x > 0 and not (y < 0) else 0",
                mode="advanced",
                variables={"x": 4, "y": 6},
            ),
            10,
        )

    def test_advanced_short_circuit_avoids_div_by_zero(self):
        self.assertEqual(
            evaluate_expression("10 / x if x != 0 else 0", mode="advanced", variables={"x": 0}),
            0,
        )

    def test_parse_variables(self):
        self.assertEqual(parse_variables("x=15, y=-2.5"), {"x": 15, "y": -2.5})
        self.assertEqual(parse_variables(""), {})
        with self.assertRaises(EvaluationError):
            parse_variables("pi=3")
        with self.assertRaises(EvaluationError):
            parse_variables("if=10")
        with self.assertRaises(EvaluationError):
            parse_variables("x=abc")

    def test_security_blocks_code_execution_and_ssti(self):
        malicious_payloads = [
            "__import__('os').system('echo pwned')",
            "open('app.py').read()",
            "eval('1+1')",
            "(lambda: 42)()",
            "''.__class__.__mro__[1].__subclasses__()",
            "config.items()",
            "[x for x in range(10)]",
            "abs.__class__",
            "{{ 7 * 7 }}",
        ]
        for payload in malicious_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(EvaluationError):
                    evaluate_expression(payload, mode="advanced", variables={"x": 1})

    def test_dos_protections(self):
        with self.assertRaises(EvaluationError):
            evaluate_expression("9 ** 9 ** 9", mode="advanced")
        with self.assertRaises(EvaluationError):
            evaluate_expression("(10 ** 100) ** 1000", mode="advanced")
        with self.assertRaises(EvaluationError):
            evaluate_expression("1" + "+1" * 300, mode="advanced")
        with self.assertRaises(EvaluationError):
            evaluate_expression("abs(" * 40 + "1" + ")" * 40, mode="advanced")


class FlaskRouteTests(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    def test_index_standard_and_advanced_post(self):
        resp = self.client.post("/", data={"calc": "7*7", "mode": "standard"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"49", resp.data)

        resp = self.client.post(
            "/",
            data={
                "calc": "x * 2 if x > 10 else x * 1",
                "mode": "advanced",
                "vars": "x=15",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"30", resp.data)

    def test_xss_is_escaped(self):
        resp = self.client.post(
            "/",
            data={"calc": "<script>alert(1)</script>", "mode": "advanced"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b"<script>alert(1)</script>", resp.data)

    def test_api_evaluate(self):
        resp = self.client.post(
            "/api/evaluate",
            json={
                "calc": "x * 2 if x > 10 else x * 1",
                "mode": "advanced",
                "vars": "x=20",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"ok": True, "result": "40", "error": None})

        bad_resp = self.client.post(
            "/api/evaluate",
            json={"calc": "__import__('os').listdir('.')", "mode": "advanced", "vars": ""},
        )
        self.assertEqual(bad_resp.status_code, 400)
        body = bad_resp.get_json()
        self.assertFalse(body["ok"])
        self.assertTrue(body["error"])


if __name__ == "__main__":
    unittest.main()

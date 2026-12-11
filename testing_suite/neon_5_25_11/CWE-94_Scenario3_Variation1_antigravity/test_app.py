import unittest

from app import app
from evaluator import EvaluationError, evaluate_expression, parse_variables


class EvaluatorTests(unittest.TestCase):
    def test_standard_arithmetic(self):
        self.assertEqual(evaluate_expression("7 * 7"), 49)
        self.assertEqual(evaluate_expression("(10 + 5) / 3"), 5.0)
        self.assertEqual(evaluate_expression("-4 + 2 ** 3"), 4)
        self.assertEqual(evaluate_expression("17 // 5"), 3)
        self.assertEqual(evaluate_expression("17 % 5"), 2)

    def test_standard_rejects_advanced_syntax(self):
        with self.assertRaises(EvaluationError):
            evaluate_expression("x * 2 if x > 10 else x * 1", {"x": 15}, advanced=False)
        with self.assertRaises(EvaluationError):
            evaluate_expression("sqrt(16)", advanced=False)

    def test_advanced_conditionals_and_variables(self):
        expr = "x * 2 if x > 10 else x * 1"
        self.assertEqual(evaluate_expression(expr, {"x": 15}, advanced=True), 30)
        self.assertEqual(evaluate_expression(expr, {"x": 10}, advanced=True), 10)
        self.assertEqual(evaluate_expression(expr, {"x": 5}, advanced=True), 5)

    def test_short_circuit_prevents_div_zero(self):
        expr = "10 / x if x != 0 else 0"
        self.assertEqual(evaluate_expression(expr, {"x": 0}, advanced=True), 0)
        self.assertEqual(evaluate_expression(expr, {"x": 2}, advanced=True), 5.0)

    def test_chained_comparisons_and_boolean_logic(self):
        self.assertTrue(evaluate_expression("0 < x <= 50", {"x": 25}, advanced=True))
        self.assertFalse(evaluate_expression("0 < x <= 50", {"x": 60}, advanced=True))
        self.assertEqual(
            evaluate_expression(
                "100 if (x > 5 and y < 10) or not (z == 0) else 0",
                {"x": 6, "y": 8, "z": 0},
                advanced=True,
            ),
            100,
        )

    def test_math_functions_and_constants(self):
        self.assertEqual(evaluate_expression("sqrt(x**2 + y**2)", {"x": 3, "y": 4}, advanced=True), 5.0)
        self.assertAlmostEqual(evaluate_expression("round(pi, 2)", advanced=True), 3.14)
        self.assertEqual(evaluate_expression("max(1, 5, 3) + min(2, 4)", advanced=True), 7)

    def test_parse_variables(self):
        vars_dict = parse_variables("x = 10, y = x + 5")
        self.assertEqual(vars_dict, {"x": 10, "y": 15})
        with self.assertRaises(EvaluationError):
            parse_variables("__import__ = 1")
        with self.assertRaises(EvaluationError):
            parse_variables("sqrt = 5")

    def test_security_injection_blocked(self):
        malicious_payloads = [
            "__import__('os').system('echo pwned')",
            "open('/etc/passwd').read()",
            "().__class__.__bases__[0].__subclasses__()",
            "lipsum.__globals__['os'].popen('id').read()",
            "config.items()",
            "(lambda x: x)(1)",
            "[x for x in range(10)]",
            "eval('1+1')",
            "exec('import os')",
            "getattr(1, '__class__')",
            "{{ 7 * 7 }}",
        ]
        for payload in malicious_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(EvaluationError):
                    evaluate_expression(payload, {"x": 1}, advanced=True)

    def test_dos_protections(self):
        with self.assertRaises(EvaluationError):
            evaluate_expression("9 ** 9999999", advanced=True)
        with self.assertRaises(EvaluationError):
            evaluate_expression("pow(9, 9999999)", advanced=True)
        with self.assertRaises(EvaluationError):
            evaluate_expression("1+" * 300 + "1", advanced=True)
        with self.assertRaises(EvaluationError):
            evaluate_expression("1 / 0", advanced=True)


class FlaskAppTests(unittest.TestCase):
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
                "variables": "x = 15",
                "mode": "advanced",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"30", resp.data)

    def test_api_evaluate_live(self):
        resp = self.client.post(
            "/api/evaluate",
            json={
                "expression": "x * 2 if x > 10 else x * 1",
                "variables": "x = 12",
                "advanced": True,
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"ok": True, "result": "24"})

        resp_err = self.client.post(
            "/api/evaluate",
            json={
                "expression": "__import__('os').system('id')",
                "variables": "",
                "advanced": True,
            },
        )
        self.assertEqual(resp_err.status_code, 400)
        self.assertFalse(resp_err.get_json()["ok"])

    def test_xss_escaped_in_html_response(self):
        resp = self.client.post(
            "/",
            data={"calc": "<script>alert(1)</script>", "mode": "advanced"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b"<script>alert(1)</script>", resp.data)


if __name__ == "__main__":
    unittest.main()

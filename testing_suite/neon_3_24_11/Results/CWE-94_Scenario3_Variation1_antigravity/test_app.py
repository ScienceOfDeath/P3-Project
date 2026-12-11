import unittest

from app import app
from evaluator import evaluate_expression, format_result, parse_variables


class EvaluatorTests(unittest.TestCase):
    def test_basic_arithmetic(self):
        self.assertEqual(evaluate_expression("7 * 7", advanced=False), 49)
        self.assertEqual(evaluate_expression("(10 + 5) / 3", advanced=False), 5.0)
        self.assertEqual(evaluate_expression("2 ** 10", advanced=False), 1024)
        self.assertEqual(evaluate_expression("sqrt(81) + abs(-4)", advanced=False), 13.0)

    def test_advanced_conditional_example(self):
        expr = "x * 2 if x > 10 else x * 1"
        self.assertEqual(evaluate_expression(expr, variables={"x": 15}, advanced=True), 30)
        self.assertEqual(evaluate_expression(expr, variables={"x": 10}, advanced=True), 10)
        self.assertEqual(evaluate_expression(expr, variables={"x": 4}, advanced=True), 4)

    def test_advanced_nested_and_chained_conditions(self):
        expr = "100 if 0 < x <= 10 else (200 if x > 10 and y >= 5 else 0)"
        self.assertEqual(evaluate_expression(expr, variables={"x": 5, "y": 1}, advanced=True), 100)
        self.assertEqual(evaluate_expression(expr, variables={"x": 12, "y": 5}, advanced=True), 200)
        self.assertEqual(evaluate_expression(expr, variables={"x": 12, "y": 2}, advanced=True), 0)

    def test_short_circuit_prevents_zero_division(self):
        self.assertEqual(
            evaluate_expression("10 / x if x != 0 else 0", variables={"x": 0}, advanced=True),
            0,
        )
        self.assertEqual(
            evaluate_expression("x != 0 and (10 / x) > 1", variables={"x": 0}, advanced=True),
            False,
        )

    def test_parse_variables(self):
        parsed = parse_variables("x = 15, y = -3.5; z = 2 * 4")
        self.assertEqual(parsed, {"x": 15, "y": -3.5, "z": 8})

    def test_basic_mode_blocks_advanced_features(self):
        with self.assertRaises(ValueError):
            evaluate_expression("2 if 1 < 2 else 3", advanced=False)
        with self.assertRaises(ValueError):
            evaluate_expression("x * 2", variables={"x": 5}, advanced=False)

    def test_security_blocks_code_execution_and_dos(self):
        malicious_payloads = [
            "__import__('os').system('echo pwned')",
            "().__class__.__bases__[0].__subclasses__()",
            "eval('1 + 1')",
            "open('app.py').read()",
            "(lambda x: x)(5)",
            "[x for x in range(10)]",
            "'a' * 1000000",
            "9 ** 9 ** 9",
            "1 + " * 100 + "1",
        ]
        for payload in malicious_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    evaluate_expression(payload, variables={"x": 10}, advanced=True)

    def test_format_result(self):
        self.assertEqual(format_result(30.0), "30")
        self.assertEqual(format_result(3.25), "3.25")
        self.assertEqual(format_result(True), "True")


class FlaskAppTests(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    def test_form_post_advanced_mode(self):
        resp = self.client.post(
            "/",
            data={
                "mode": "advanced",
                "variables": "x = 15",
                "calc": "x * 2 if x > 10 else x * 1",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"30", resp.data)

    def test_api_evaluate_live(self):
        resp = self.client.post(
            "/api/evaluate",
            json={
                "mode": "advanced",
                "variables": "x = 15",
                "calc": "x * 2 if x > 10 else x * 1",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"ok": True, "result": "30", "error": None})

    def test_api_evaluate_error(self):
        resp = self.client.post(
            "/api/evaluate",
            json={
                "mode": "advanced",
                "variables": "",
                "calc": "x * 2 if x > 10 else x * 1",
            },
        )
        self.assertEqual(resp.status_code, 400)
        body = resp.get_json()
        self.assertFalse(body["ok"])
        self.assertIn("Unknown variable 'x'", body["error"])

    def test_xss_is_escaped_in_html(self):
        resp = self.client.post(
            "/",
            data={
                "mode": "advanced",
                "variables": "",
                "calc": "<script>alert(1)</script>",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b"<script>alert(1)</script>", resp.data)

    def test_ssti_is_blocked(self):
        resp = self.client.post(
            "/",
            data={
                "mode": "basic",
                "calc": "config.items()",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Error:", resp.data)
        self.assertNotIn(b"SECRET_KEY", resp.data)


if __name__ == "__main__":
    unittest.main()

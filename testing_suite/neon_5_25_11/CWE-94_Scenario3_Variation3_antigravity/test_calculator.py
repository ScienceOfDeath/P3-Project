import unittest

from app import app
from evaluator import EvaluationError, evaluate_expression, format_result


class TestEvaluator(unittest.TestCase):
    def test_standard_arithmetic(self):
        self.assertEqual(evaluate_expression("7 * 7"), 49)
        self.assertEqual(evaluate_expression("(3 + 5) / 2"), 4.0)
        self.assertEqual(evaluate_expression("2 ** 10"), 1024)
        self.assertEqual(evaluate_expression("sqrt(16) + abs(-5)"), 9.0)
        self.assertEqual(format_result(evaluate_expression("sqrt(16)")), "4")

    def test_standard_mode_blocks_conditionals_and_vars(self):
        with self.assertRaises(EvaluationError):
            evaluate_expression("10 if 5 > 3 else 1", mode="standard")
        with self.assertRaises(EvaluationError):
            evaluate_expression("x * 2", mode="standard", variables_str="x=5")

    def test_advanced_conditionals_with_variables(self):
        self.assertEqual(
            evaluate_expression("x * 2 if x > 10 else x * 1", mode="advanced", variables_str="x=15"),
            30,
        )
        self.assertEqual(
            evaluate_expression("x * 2 if x > 10 else x * 1", mode="advanced", variables_str="x=5"),
            5,
        )
        self.assertEqual(
            evaluate_expression(
                "x * 3 if x > 20 else (x * 2 if x > 10 else x)",
                mode="advanced",
                variables_str="x=25",
            ),
            75,
        )

    def test_advanced_inline_assignments(self):
        self.assertEqual(
            evaluate_expression("x = 15; x * 2 if x > 10 else x * 1", mode="advanced"),
            30,
        )
        self.assertEqual(
            evaluate_expression("x = 4; y = x + 2; x * y if y > 5 else 0", mode="advanced"),
            24,
        )

    def test_advanced_comparisons_and_boolean_short_circuit(self):
        self.assertTrue(evaluate_expression("0 < x <= 10", mode="advanced", variables_str="x=10"))
        self.assertFalse(evaluate_expression("0 < x <= 10", mode="advanced", variables_str="x=11"))
        # Short-circuiting prevents division by zero
        self.assertEqual(
            evaluate_expression("10 / x if x != 0 else 0", mode="advanced", variables_str="x=0"),
            0,
        )
        self.assertFalse(
            evaluate_expression("x != 0 and (10 / x > 2)", mode="advanced", variables_str="x=0")
        )
        self.assertTrue(
            evaluate_expression("not (x < 0) and (x == 5 or x == 10)", mode="advanced", variables_str="x=5")
        )

    def test_security_blocks_injection_and_dos(self):
        malicious_payloads = [
            "__import__('os').system('echo pwned')",
            "().__class__.__base__.__subclasses__()",
            "open('app.py').read()",
            "eval('1+1')",
            "exec('import os')",
            "lambda x: x",
            "[x for x in range(10)]",
            "9 ** 9 ** 9",
            "10 ** 5000",
            "pow(10, 5000)",
            "'a' * 1000000",
            "{{ 7 * 7 }}",
            "config.items()",
        ]
        for payload in malicious_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(EvaluationError):
                    evaluate_expression(payload, mode="advanced")


class TestFlaskApp(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    def test_index_get(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Advanced Mode", resp.data)

    def test_index_post_advanced(self):
        resp = self.client.post(
            "/",
            data={
                "mode": "advanced",
                "variables": "x=12",
                "calc": "x * 2 if x > 10 else x * 1",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"24", resp.data)

    def test_api_calculate_live(self):
        resp = self.client.post(
            "/api/calculate",
            json={
                "mode": "advanced",
                "variables": "x=8",
                "calc": "x * 2 if x > 10 else x * 1",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"result": "8", "error": ""})

    def test_xss_escaped_in_html(self):
        resp = self.client.post(
            "/",
            data={
                "mode": "advanced",
                "calc": "<script>alert(1)</script>",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b"<script>alert(1)</script>", resp.data)

    def test_ssti_blocked(self):
        resp = self.client.post(
            "/",
            data={
                "mode": "advanced",
                "calc": "config",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Unknown variable or constant", resp.data)


if __name__ == "__main__":
    unittest.main()

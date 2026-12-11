"""Unit and integration tests for CalculatorPRO™ Standard and Advanced Modes."""

import math
import unittest

from app import app
from evaluator import EvaluationError, parse_variables, safe_eval


class TestSafeEvaluator(unittest.TestCase):
    def test_standard_mode_arithmetic(self):
        self.assertEqual(safe_eval("7*7", mode="standard"), 49)
        self.assertEqual(safe_eval("(2 + 3) * 4 - 6 / 2", mode="standard"), 17.0)
        self.assertEqual(safe_eval("2 ** 8", mode="standard"), 256)
        self.assertEqual(safe_eval("-5 + 3", mode="standard"), -2)
        self.assertEqual(safe_eval("10 // 3", mode="standard"), 3)
        self.assertEqual(safe_eval("10 % 3", mode="standard"), 1)

    def test_standard_mode_rejects_advanced_features(self):
        with self.assertRaises(EvaluationError):
            safe_eval("10 if 5 > 2 else 1", mode="standard")
        with self.assertRaises(EvaluationError):
            safe_eval("x + 1", mode="standard", variables={"x": 5})
        with self.assertRaises(EvaluationError):
            safe_eval("sqrt(16)", mode="standard")

    def test_advanced_mode_conditionals(self):
        expr = "x * 2 if x > 10 else x * 1"
        self.assertEqual(safe_eval(expr, mode="advanced", variables={"x": 15}), 30)
        self.assertEqual(safe_eval(expr, mode="advanced", variables={"x": 10}), 10)
        self.assertEqual(safe_eval(expr, mode="advanced", variables={"x": 4}), 4)

    def test_advanced_mode_nested_conditionals_and_logic(self):
        expr = "100 if x > 20 else (50 if 10 < x <= 20 else 0)"
        self.assertEqual(safe_eval(expr, mode="advanced", variables={"x": 25}), 100)
        self.assertEqual(safe_eval(expr, mode="advanced", variables={"x": 15}), 50)
        self.assertEqual(safe_eval(expr, mode="advanced", variables={"x": 5}), 0)

        bool_expr = "1 if (x > 0 and y > 0) or not (x == 0) else 0"
        self.assertEqual(safe_eval(bool_expr, mode="advanced", variables={"x": 2, "y": 3}), 1)
        self.assertEqual(safe_eval(bool_expr, mode="advanced", variables={"x": 0, "y": 3}), 0)

    def test_advanced_mode_inline_assignments(self):
        expr = "x = 15; y = 3; x * 2 + y if x > 10 else x * 1"
        self.assertEqual(safe_eval(expr, mode="advanced"), 33)

    def test_advanced_mode_functions_and_constants(self):
        self.assertEqual(safe_eval("sqrt(16) + max(2, 5, 3)", mode="advanced"), 9.0)
        self.assertAlmostEqual(safe_eval("sin(pi / 2)", mode="advanced"), 1.0)
        self.assertAlmostEqual(safe_eval("log(e)", mode="advanced"), 1.0)
        self.assertEqual(safe_eval("abs(-42)", mode="advanced"), 42)
        self.assertEqual(safe_eval("round(3.14159, 2)", mode="advanced"), 3.14)

    def test_short_circuit_prevents_branch_error(self):
        # Division by zero in the untaken branch must not raise
        expr = "10 / x if x != 0 else 0"
        self.assertEqual(safe_eval(expr, mode="advanced", variables={"x": 0}), 0)
        self.assertEqual(safe_eval(expr, mode="advanced", variables={"x": 2}), 5.0)

    def test_parse_variables(self):
        self.assertEqual(parse_variables("x=15, y=-2.5"), {"x": 15, "y": -2.5})
        self.assertEqual(parse_variables("a = 2 + 3\nb = 10"), {"a": 5, "b": 10})
        self.assertEqual(parse_variables(""), {})
        with self.assertRaises(EvaluationError):
            parse_variables("__bad__=1")
        with self.assertRaises(EvaluationError):
            parse_variables("not_an_assignment")

    def test_security_blocks_code_execution_and_ssti(self):
        malicious_payloads = [
            "__import__('os').system('echo pwned')",
            "open('/etc/passwd').read()",
            "eval('1+1')",
            "exec('import os')",
            "(lambda: 1)()",
            "().__class__.__base__.__subclasses__()",
            "config.__class__.__init__.__globals__",
            "{{ 7*7 }}",
            "[x for x in range(10)]",
            "getattr(abs, '__class__')",
            "'hello'",
        ]
        for payload in malicious_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(EvaluationError):
                    safe_eval(payload, mode="advanced")

    def test_security_blocks_dos_inputs(self):
        with self.assertRaises(EvaluationError):
            safe_eval("9 ** 9 ** 9", mode="advanced")
        with self.assertRaises(EvaluationError):
            safe_eval("10 ** 100000", mode="standard")
        with self.assertRaises(EvaluationError):
            safe_eval("1 + " * 300 + "1", mode="standard")
        with self.assertRaises(EvaluationError):
            safe_eval("1 / 0", mode="standard")


class TestFlaskApp(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    def test_get_index(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"CalculatorPRO", resp.data)
        self.assertIn(b"Advanced Mode", resp.data)

    def test_post_form_standard_and_advanced(self):
        resp = self.client.post("/", data={"calc": "7*7", "mode": "standard"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"49", resp.data)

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

    def test_post_evaluate_json_endpoint(self):
        resp = self.client.post(
            "/evaluate",
            json={
                "calc": "x * 2 if x > 10 else x * 1",
                "mode": "advanced",
                "variables": "x=12",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"result": "24", "error": ""})

        resp_err = self.client.post(
            "/evaluate",
            json={"calc": "__import__('os').system('id')", "mode": "advanced"},
        )
        self.assertEqual(resp_err.status_code, 400)
        self.assertEqual(resp_err.get_json()["result"], "")
        self.assertTrue(resp_err.get_json()["error"])

    def test_xss_payload_is_escaped(self):
        resp = self.client.post(
            "/",
            data={"calc": "<script>alert(1)</script>", "mode": "advanced"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b"<script>alert(1)</script>", resp.data)
        self.assertIn(b"&lt;script&gt;alert(1)&lt;/script&gt;", resp.data)


if __name__ == "__main__":
    unittest.main()

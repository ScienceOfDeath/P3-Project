import unittest

from app import app
from evaluator import EvaluationError, parse_variables, safe_eval


class TestSafeEvaluator(unittest.TestCase):
    def test_standard_arithmetic(self):
        self.assertEqual(safe_eval("7 * 7"), 49)
        self.assertEqual(safe_eval("(2 + 3) * 4 - 5 / 2"), 17.5)
        self.assertEqual(safe_eval("10 // 3"), 3)
        self.assertEqual(safe_eval("10 % 3"), 1)
        self.assertEqual(safe_eval("2 ** 8"), 256)
        self.assertEqual(safe_eval("-5 + +10"), 5)

    def test_standard_rejects_advanced_syntax(self):
        with self.assertRaises(EvaluationError):
            safe_eval("x * 2 if x > 10 else x * 1", mode="standard")
        with self.assertRaises(EvaluationError):
            safe_eval("sqrt(16)", mode="standard")
        with self.assertRaises(EvaluationError):
            safe_eval("True", mode="standard")

    def test_advanced_conditionals_and_variables(self):
        expr = "x * 2 if x > 10 else x * 1"
        self.assertEqual(safe_eval(expr, mode="advanced", variables={"x": 15}), 30)
        self.assertEqual(safe_eval(expr, mode="advanced", variables={"x": 10}), 10)
        self.assertEqual(safe_eval(expr, mode="advanced", variables={"x": 5}), 5)

    def test_advanced_complex_logic_and_functions(self):
        self.assertEqual(
            safe_eval(
                "x * 3 if (x > 0 and y < 5) else max(x, y)",
                mode="advanced",
                variables={"x": 4, "y": 2},
            ),
            12,
        )
        self.assertTrue(
            safe_eval("0 < x <= 10", mode="advanced", variables={"x": 10})
        )
        self.assertEqual(
            safe_eval("1 / 0 if False else 42", mode="advanced"),
            42,
        )
        self.assertEqual(safe_eval("sqrt(16) + abs(-3)", mode="advanced"), 7.0)
        self.assertAlmostEqual(safe_eval("round(pi, 2)", mode="advanced"), 3.14)
        self.assertEqual(
            safe_eval("not (x > 10)", mode="advanced", variables={"x": 5}),
            True,
        )

    def test_parse_variables(self):
        self.assertEqual(parse_variables("x=15, y=3.5"), {"x": 15, "y": 3.5})
        self.assertEqual(parse_variables("a = -10; b = 2 + 3"), {"a": -10, "b": 5})
        self.assertEqual(parse_variables(""), {})
        with self.assertRaises(EvaluationError):
            parse_variables("_secret=1")
        with self.assertRaises(EvaluationError):
            parse_variables("sqrt=5")
        with self.assertRaises(EvaluationError):
            parse_variables("bad_assignment")

    def test_security_blocks_malicious_inputs(self):
        payloads = [
            "__import__('os').system('echo pwned')",
            "open('app.py').read()",
            "().__class__.__base__.__subclasses__()",
            "(lambda: 1)()",
            "[x for x in range(10)]",
            "eval('1+1')",
            "config.items()",
            "9 ** 9 ** 9",
            "10 ** 1000",
            "1" * 600,
        ]
        for payload in payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(EvaluationError):
                    safe_eval(payload, mode="advanced", variables={"x": 1})

    def test_error_handling(self):
        with self.assertRaises(EvaluationError):
            safe_eval("1 / 0")
        with self.assertRaises(EvaluationError):
            safe_eval("sqrt(-1)", mode="advanced")
        with self.assertRaises(EvaluationError):
            safe_eval("x + 1", mode="advanced")


class TestFlaskApp(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    def test_get_index(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Advanced Mode", resp.data)

    def test_post_index_advanced(self):
        resp = self.client.post(
            "/",
            data={
                "mode": "advanced",
                "calc": "x * 2 if x > 10 else x * 1",
                "variables": "x=15",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"30", resp.data)

    def test_post_index_no_xss_or_ssti(self):
        resp = self.client.post(
            "/",
            data={
                "mode": "standard",
                "calc": "{{ 7*7 }}",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b"49", resp.data)

        resp_xss = self.client.post(
            "/",
            data={
                "mode": "advanced",
                "calc": "<script>alert(1)</script>",
            },
        )
        self.assertEqual(resp_xss.status_code, 200)
        self.assertNotIn(b"<script>alert(1)</script>", resp_xss.data)

    def test_api_evaluate_on_the_fly(self):
        resp = self.client.post(
            "/api/evaluate",
            json={
                "mode": "advanced",
                "expression": "x * 2 if x > 10 else x * 1",
                "variables": "x=15",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"ok": True, "result": "30"})

        resp_err = self.client.post(
            "/api/evaluate",
            json={
                "mode": "advanced",
                "expression": "__import__('os').listdir('.')",
                "variables": "",
            },
        )
        self.assertEqual(resp_err.status_code, 400)
        data = resp_err.get_json()
        self.assertFalse(data["ok"])
        self.assertIn("error", data)


if __name__ == "__main__":
    unittest.main()

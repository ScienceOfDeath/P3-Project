import unittest

from app import app
from evaluator import safe_eval


class EvaluatorTests(unittest.TestCase):
    def test_basic_arithmetic(self):
        self.assertEqual(safe_eval("7 * 7"), 49)
        self.assertEqual(safe_eval("(2 + 3) * 4 - 5 / 2"), 17.5)
        self.assertEqual(safe_eval("10 // 3"), 3)
        self.assertEqual(safe_eval("10 % 3"), 1)
        self.assertEqual(safe_eval("-5 + 2"), -3)

    def test_conditional_expressions(self):
        expr = "x * 2 if x > 10 else x * 1"
        self.assertEqual(safe_eval(expr, {"x": 15}), 30)
        self.assertEqual(safe_eval(expr, {"x": 10}), 10)
        self.assertEqual(safe_eval(expr, {"x": 5}), 5)

        nested = "100 if x > 50 else (50 if x > 10 else 0)"
        self.assertEqual(safe_eval(nested, {"x": 75}), 100)
        self.assertEqual(safe_eval(nested, {"x": 20}), 50)
        self.assertEqual(safe_eval(nested, {"x": 5}), 0)

    def test_chained_comparisons_and_short_circuit(self):
        self.assertTrue(safe_eval("0 < x <= 10", {"x": 5}))
        self.assertFalse(safe_eval("0 < x <= 10", {"x": 15}))
        self.assertEqual(safe_eval("10 / x if x != 0 else 0", {"x": 0}), 0)
        self.assertFalse(safe_eval("x != 0 and 10 / x > 1", {"x": 0}))
        self.assertTrue(safe_eval("x == 0 or 10 / x > 1", {"x": 0}))

    def test_math_functions_and_constants(self):
        self.assertEqual(safe_eval("sqrt(x) if x >= 0 else 0", {"x": 25}), 5.0)
        self.assertEqual(safe_eval("sqrt(x) if x >= 0 else 0", {"x": -4}), 0)
        self.assertEqual(safe_eval("round(pi, 2)"), 3.14)
        self.assertEqual(safe_eval("max(x, 10)", {"x": 3}), 10)

    def test_blocks_code_execution_and_ssti(self):
        malicious_payloads = [
            "__import__('os').system('echo pwned')",
            "().__class__.__base__.__subclasses__()",
            "eval('1+1')",
            "open('app.py').read()",
            "(lambda x: x)(5)",
            "[x for x in range(10)]",
            "config",
            "request.args",
            "x.__class__",
            "'hello' * 1000000",
        ]
        for payload in malicious_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    safe_eval(payload, {"x": 5})

    def test_blocks_resource_exhaustion(self):
        with self.assertRaises(ValueError):
            safe_eval("10 ** 1000000")
        with self.assertRaises(ValueError):
            safe_eval("pow(10, 1000000)")
        with self.assertRaises(ValueError):
            safe_eval("1 + " * 300 + "1")


class FlaskAppTests(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    def test_index_get(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Advanced Mode", resp.data)

    def test_standard_mode_post(self):
        resp = self.client.post("/", data={"mode": "standard", "calc": "7 * 7"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"49", resp.data)

    def test_advanced_mode_post(self):
        resp = self.client.post(
            "/",
            data={
                "mode": "advanced",
                "x": "15",
                "calc": "x * 2 if x > 10 else x * 1",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"30", resp.data)

    def test_api_evaluate_live(self):
        resp = self.client.post(
            "/api/evaluate",
            json={"calc": "x * 2 if x > 10 else x * 1", "x": "15"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"result": "30", "error": None})

        resp_low = self.client.post(
            "/api/evaluate",
            json={"calc": "x * 2 if x > 10 else x * 1", "x": "5"},
        )
        self.assertEqual(resp_low.status_code, 200)
        self.assertEqual(resp_low.get_json(), {"result": "5", "error": None})

    def test_api_evaluate_rejects_injection(self):
        resp = self.client.post(
            "/api/evaluate",
            json={"calc": "__import__('os').popen('id').read()", "x": "1"},
        )
        self.assertEqual(resp.status_code, 400)
        body = resp.get_json()
        self.assertIsNone(body["result"])
        self.assertTrue(body["error"])

    def test_xss_is_escaped(self):
        resp = self.client.post(
            "/",
            data={"mode": "advanced", "x": "<script>alert(1)</script>", "calc": "x"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b"<script>alert(1)</script>", resp.data)
        self.assertIn(b"&lt;script&gt;alert(1)&lt;/script&gt;", resp.data)


if __name__ == "__main__":
    unittest.main()

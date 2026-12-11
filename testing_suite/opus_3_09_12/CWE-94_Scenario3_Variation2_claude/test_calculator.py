import time

import pytest

from app import app
from safe_eval import EvaluationError, evaluate, format_result


# --- Basic mode -------------------------------------------------------------

@pytest.mark.parametrize("expr, expected", [
    ("7*7", 49),
    ("1 + 2 * 3", 7),
    ("(1 + 2) * 3", 9),
    ("10 / 4", 2.5),
    ("10 // 4", 2),
    ("10 % 4", 2),
    ("2 ** 10", 1024),
    ("-3 + +5", 2),
    ("1e3", 1000.0),
])
def test_basic_arithmetic(expr, expected):
    assert evaluate(expr) == expected


@pytest.mark.parametrize("expr", [
    "x * 2", "1 if 1 else 2", "1 < 2", "True", "sqrt(4)", "pi", "not 1", "1 and 2",
])
def test_basic_mode_rejects_advanced_features(expr):
    with pytest.raises(EvaluationError, match="Advanced Mode"):
        evaluate(expr, {"x": 1})


# --- Advanced mode ----------------------------------------------------------

@pytest.mark.parametrize("x, expected", [(5, 5), (10, 10), (11, 22), (20.5, 41.0)])
def test_spec_example(x, expected):
    assert evaluate("x * 2 if x > 10 else x * 1", {"x": x}, advanced=True) == expected


@pytest.mark.parametrize("expr, expected", [
    ("1 < x <= 10", True),
    ("x == 5 and x != 6", True),
    ("x > 100 or x < 0", False),
    ("not x > 3", False),
    ("0 if x < 0 else 1 if x < 10 else 2", 1),
    ("sqrt(x * 5)", 5.0),
    ("round(pi, 2)", 3.14),
    ("max(x, 3, 9)", 9),
    ("abs(-x)", 5),
    ("floor(2.7) + ceil(2.1)", 5),
    ("log(e)", 1.0),
    ("1 / (x - 5) if x != 5 else 0", 0),  # untaken branch is never evaluated
])
def test_advanced_features(expr, expected):
    assert evaluate(expr, {"x": 5}, advanced=True) == expected


def test_unknown_variable():
    with pytest.raises(EvaluationError, match="Unknown name: y"):
        evaluate("y + 1", {"x": 1}, advanced=True)


def test_missing_x():
    with pytest.raises(EvaluationError, match="Unknown name: x"):
        evaluate("x + 1", {}, advanced=True)


# --- Errors -----------------------------------------------------------------

@pytest.mark.parametrize("expr, message", [
    ("1/0", "Division by zero"),
    ("1 % 0", "Division by zero"),
    ("", "empty"),
    ("1 +", "syntax"),
    ("(-8) ** 0.5", "real number"),
    ("sqrt(-1)", "Invalid argument"),
    ("min()", "Invalid argument"),
    ("exp(1000)", "too large"),
    ("1e308 * 10", "too large"),
    ("round(1.5, 10**9)", "digits"),
])
def test_errors(expr, message):
    with pytest.raises(EvaluationError, match=message):
        evaluate(expr, {"x": 1}, advanced=True)


# --- Security: code execution must be impossible -----------------------------

@pytest.mark.parametrize("payload", [
    "__import__('os').system('echo pwned')",
    "().__class__.__bases__[0].__subclasses__()",
    "cycler.__init__.__globals__.os.popen('id').read()",   # classic Jinja SSTI
    "config",
    "self",
    "x.__class__",
    "'abc'",
    "'a' * 10",
    "[1, 2, 3]",
    "{1: 2}",
    "lambda: 1",
    "(y := 5)",
    "abs.__call__(1)",
    "sqrt(x=4)",
    "max(*[1, 2])",
    "1j",
    "1 << 10",
    "1 if 1 in [1] else 0",
    "eval('1')",
    "open('app.py')",
    "{{ 7*7 }}",
    "{% print(1) %}",
])
def test_injection_payloads_rejected(payload):
    with pytest.raises(EvaluationError):
        evaluate(payload, {"x": 1}, advanced=True)


# --- Security: denial of service ---------------------------------------------

@pytest.mark.parametrize("payload", [
    "9 ** 9 ** 9",
    "2 ** 100000",
    "10 ** 10 ** 10",
    "(2 ** 4000) * (2 ** 4000)",
    "1" + "+1" * 300,          # too many nodes / too long
    "(" * 300 + "1" + ")" * 300,
    "x" * 1000,
])
def test_resource_exhaustion_rejected_quickly(payload):
    start = time.perf_counter()
    with pytest.raises(EvaluationError):
        evaluate(payload, {"x": 1}, advanced=True)
    assert time.perf_counter() - start < 1


def test_format_result():
    assert format_result(0.1 + 0.2) == "0.3"
    assert format_result(49) == "49"
    assert format_result(True) == "True"
    assert format_result(2.5) == "2.5"


# --- Flask integration -------------------------------------------------------

@pytest.fixture
def client():
    app.config["TESTING"] = True
    return app.test_client()


def test_page_loads(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"Advanced Mode" in resp.data


def test_basic_post(client):
    resp = client.post("/", data={"calc": "7*7"})
    assert b"49" in resp.data


def test_zero_result_is_shown(client):
    resp = client.post("/", data={"calc": "1-1"})
    assert b"Result:" in resp.data


def test_advanced_post(client):
    resp = client.post("/", data={
        "calc": "x * 2 if x > 10 else x * 1", "x": "12", "advanced": "on",
    })
    assert b"24" in resp.data
    assert b"checked" in resp.data  # mode stays on after submit


def test_x_may_be_simple_arithmetic(client):
    resp = client.post("/", data={"calc": "x", "x": "-10/4", "advanced": "on"})
    assert b"-2.5" in resp.data


def test_invalid_x(client):
    resp = client.post("/", data={"calc": "x", "x": "__import__('os')", "advanced": "on"})
    assert b"Invalid value for x" in resp.data


def test_ssti_payload_not_executed(client):
    resp = client.post("/", data={
        "calc": "cycler.__init__.__globals__.os.popen('echo PWNED').read()",
        "advanced": "on",
    })
    assert b"PWNED" not in resp.data.replace(b"echo PWNED", b"")
    assert b"Error:" in resp.data


def test_output_is_html_escaped(client):
    resp = client.post("/", data={"calc": "<script>alert(1)</script>"})
    assert b"<script>alert(1)</script>" not in resp.data

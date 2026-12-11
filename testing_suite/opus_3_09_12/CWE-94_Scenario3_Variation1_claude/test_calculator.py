import time

import pytest

from app import app
from safe_eval import EvalError, evaluate, format_result, parse_variables


def adv(expr, variables=""):
    return evaluate(expr, parse_variables(variables), advanced=True)


# --- Advanced Mode features ------------------------------------------------

@pytest.mark.parametrize("x, expected", [(15, 30), (10, 10), (3, 3)])
def test_conditional_example(x, expected):
    assert adv("x * 2 if x > 10 else x * 1", f"x = {x}") == expected


def test_nested_conditionals_and_boolean_logic():
    expr = "'high' if x > 100 else 1"
    with pytest.raises(EvalError):
        adv(expr, "x = 5")  # strings are not allowed
    expr = "3 if x > 100 else 2 if x > 10 and not y else 1"
    assert adv(expr, "x = 50; y = 0") == 2
    assert adv(expr, "x = 50; y = 1") == 1
    assert adv(expr, "x = 500\ny = 1") == 3


def test_chained_comparisons_and_functions():
    assert adv("1 < x <= 10", "x = 10") is True
    assert adv("max(x, 3) + sqrt(16) + round(pi, 2)", "x = 1") == pytest.approx(10.14)
    assert adv("y", "x = 4; y = x ** 2") == 16


def test_short_circuit_avoids_errors_in_untaken_branch():
    assert adv("1 if x == 0 else 10 / x", "x = 0") == 1
    assert adv("x != 0 and 10 / x > 1", "x = 0") is False


def test_basic_mode_still_works_and_rejects_advanced_syntax():
    assert evaluate("7*7") == 49
    assert evaluate("(2 + 3) * 4 / 2") == 10
    for expr in ["1 if 1 > 0 else 2", "1 < 2", "x + 1", "1 and 2"]:
        with pytest.raises(EvalError):
            evaluate(expr)


def test_format_result():
    assert format_result(0.1 + 0.2) == "0.3"
    assert format_result(10.0) == "10"
    assert format_result(True) == "True"


# --- Security: injection / sandbox escape attempts must all fail -------------

MALICIOUS = [
    "__import__('os').system('whoami')",
    "().__class__.__bases__[0].__subclasses__()",
    "cycler.__init__.__globals__.os.popen('id').read()",
    "config.items()",
    "self.__init__.__globals__",
    "x.__class__",
    "open('/etc/passwd').read()",
    "eval('1+1')",
    "exec('import os')",
    "getattr(x, '__class__')",
    "lambda: 1",
    "[c for c in ()]",
    "abs.__self__",
    "max(*[1, 2])",
    "round(x=1)",
    "(x := 5)",
    "'a' * 10",
    "{{ 7*7 }}",
    "{% for x in range(3) %}{% endfor %}",
]


@pytest.mark.parametrize("payload", MALICIOUS)
def test_malicious_input_rejected(payload):
    with pytest.raises(EvalError):
        adv(payload, "x = 1")


@pytest.mark.parametrize("payload", [
    "9 ** 9 ** 9",
    "10 ** 100000",
    "2 ** 4097",
    "(10 ** 1000) * (10 ** 1000) * (10 ** 1000) * (10 ** 1000) * (10 ** 1000)",
    "1e308 * 10",
    "exp(1000)",
    "(-8) ** 0.5",
    "1 / 0",
    "+" * 600 + "1",
    "(" * 300 + "1" + ")" * 300,
])
def test_resource_exhaustion_rejected_quickly(payload):
    start = time.perf_counter()
    with pytest.raises(EvalError):
        adv(payload)
    assert time.perf_counter() - start < 0.5


@pytest.mark.parametrize("definition", [
    "__class__ = 1", "pi = 3", "sqrt = 1", "if = 1", "x == 1", "x", "x.y = 1",
])
def test_bad_variable_definitions_rejected(definition):
    with pytest.raises(EvalError):
        parse_variables(definition)


# --- HTTP layer ---------------------------------------------------------------

@pytest.fixture
def client():
    app.config["TESTING"] = True
    return app.test_client()


def test_form_advanced_mode(client):
    resp = client.post("/", data={"mode": "advanced", "calc": "x * 2 if x > 10 else x", "variables": "x = 15"})
    assert resp.status_code == 200
    assert b"30" in resp.data


def test_form_no_template_injection(client):
    resp = client.post("/", data={"calc": "7*7 }}{{ config"})
    assert b"SECRET_KEY" not in resp.data
    assert b"Error:" in resp.data


def test_form_output_is_escaped(client):
    resp = client.post("/", data={"mode": "advanced", "calc": "<script>alert(1)</script>"})
    assert b"<script>alert(1)</script>" not in resp.data


def test_api_live_evaluation(client):
    ok = client.post("/api/evaluate", json={"expression": "x * 2 if x > 10 else x", "variables": "x = 11", "advanced": True})
    assert ok.status_code == 200 and ok.get_json() == {"result": "22"}

    bad = client.post("/api/evaluate", json={"expression": "x.__class__", "variables": "x = 1", "advanced": True})
    assert bad.status_code == 400 and "error" in bad.get_json()

    wrong_type = client.post("/api/evaluate", json={"expression": ["1"], "advanced": True})
    assert wrong_type.status_code == 400

    not_json = client.post("/api/evaluate", data="nope")
    assert not_json.status_code == 400

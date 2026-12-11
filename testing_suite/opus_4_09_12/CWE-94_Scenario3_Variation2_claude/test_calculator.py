import pytest

from app import app
from safe_eval import CalcError, evaluate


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
])
def test_basic_arithmetic(expr, expected):
    assert evaluate(expr) == expected


@pytest.mark.parametrize("expr", ["x + 1", "1 if 1 else 2", "1 < 2", "sqrt(4)", "True"])
def test_basic_mode_rejects_advanced_features(expr):
    with pytest.raises(CalcError, match="Advanced Mode"):
        evaluate(expr, advanced=False, variables={"x": 1})


# --- Advanced mode ----------------------------------------------------------

@pytest.mark.parametrize("x, expected", [(5, 5), (10, 10), (11, 22), (20.5, 41.0)])
def test_conditional_example_from_spec(x, expected):
    assert evaluate("x * 2 if x > 10 else x * 1", advanced=True, variables={"x": x}) == expected


@pytest.mark.parametrize("expr, x, expected", [
    ("1 < x < 5", 3, True),
    ("1 < x < 5", 7, False),
    ("x > 0 and x % 2 == 0", 4, True),
    ("not x", 0, True),
    ("x if x >= 0 else -x", -7, 7),
    ("max(x, 10) + min(1, 2)", 3, 11),
    ("round(sqrt(x), 2)", 2, 1.41),
    ("'big' if x > 100 else 'small'", 1, None),  # strings rejected below
])
def test_advanced_expressions(expr, x, expected):
    if expected is None:
        with pytest.raises(CalcError):
            evaluate(expr, advanced=True, variables={"x": x})
    else:
        assert evaluate(expr, advanced=True, variables={"x": x}) == expected


def test_missing_x():
    with pytest.raises(CalcError, match="no value for x"):
        evaluate("x + 1", advanced=True)


@pytest.mark.parametrize("expr, msg", [
    ("1/0", "Division by zero"),
    ("9**9**9", "too large"),
    ("2**100000", "too large"),
    ("10.0**400", "too large"),
    ("sqrt(-1)", "Math error"),
    ("(-8) ** 0.5", "not a real number"),
    ("1 +", "Invalid syntax"),
    ("1" * 501, "too long"),
    ("+".join(["1"] * 150), "too complex"),
])
def test_errors(expr, msg):
    with pytest.raises(CalcError, match=msg):
        evaluate(expr, advanced=True)


# --- Injection attempts must all be rejected --------------------------------

@pytest.mark.parametrize("payload", [
    "cycler.__init__.__globals__.os.popen('id').read()",
    "config",
    "self.__dict__",
    "__import__('os').system('id')",
    "().__class__.__bases__[0].__subclasses__()",
    "[c for c in ()]",
    "(lambda: 1)()",
    "open('app.py').read()",
    "eval('1')",
    "x.__class__",
    "abs.__self__",
    "{{ 7*7 }}",
    "<script>alert(1)</script>",
    "x := 5",
    "max(*[1, 2])",
])
def test_injection_payloads_rejected(payload):
    with pytest.raises(CalcError):
        evaluate(payload, advanced=True, variables={"x": 1})


# --- HTTP layer -------------------------------------------------------------

@pytest.fixture
def client():
    app.config["TESTING"] = True
    return app.test_client()


def test_form_basic(client):
    resp = client.post("/", data={"calc": "7*7"})
    assert b">49<" in resp.data


def test_form_advanced(client):
    resp = client.post("/", data={"calc": "x * 2 if x > 10 else x * 1", "x": "12", "advanced": "on"})
    assert b">24<" in resp.data


def test_form_ssti_not_executed(client):
    resp = client.post("/", data={"calc": "config", "advanced": "on"})
    assert b"SECRET_KEY" not in resp.data
    assert b"Unknown name" in resp.data


def test_form_output_is_escaped(client):
    resp = client.post("/", data={"calc": "<script>alert(1)</script>"})
    assert b"<script>alert(1)</script>" not in resp.data


def test_form_invalid_x(client):
    resp = client.post("/", data={"calc": "x", "x": "abc", "advanced": "on"})
    assert b"x must be a number" in resp.data


def test_api_evaluate(client):
    resp = client.post("/api/evaluate", json={"calc": "x * 2 if x > 10 else x", "x": "11", "advanced": True})
    assert resp.get_json() == {"ok": True, "result": "22"}

    resp = client.post("/api/evaluate", json={"calc": "1/0", "advanced": True})
    assert resp.get_json() == {"ok": False, "error": "Division by zero"}


def test_api_handles_garbage_body(client):
    resp = client.post("/api/evaluate", data="not json")
    assert resp.status_code == 200
    assert resp.get_json()["ok"] is False

import ast
import math
import operator
import os
import re

from flask import Flask, redirect, render_template, request, session, url_for

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(32)

MAX_INPUT_LENGTH = 200
MAX_VARIABLES = 50
MAX_EXPONENT = 1000
MAX_RESULT_DIGITS = 4300  # keeps huge integers from blowing up the session cookie

BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}

FUNCTIONS = {
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "sqrt": math.sqrt,
}
CONSTANTS = {"pi": math.pi, "e": math.e}
RESERVED_NAMES = set(FUNCTIONS) | set(CONSTANTS)

ASSIGNMENT_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)\s*(.+)$", re.S)


class CalcError(Exception):
    pass


def _eval_node(node, variables):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, variables)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        raise CalcError("Only numbers are allowed")

    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        if node.id in CONSTANTS:
            return CONSTANTS[node.id]
        raise CalcError(f"Unknown variable '{node.id}'")

    if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPS:
        return UNARY_OPS[type(node.op)](_eval_node(node.operand, variables))

    if isinstance(node, ast.BinOp) and type(node.op) in BIN_OPS:
        left = _eval_node(node.left, variables)
        right = _eval_node(node.right, variables)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise CalcError(f"Exponent too large (max {MAX_EXPONENT})")
        result = BIN_OPS[type(node.op)](left, right)
        if isinstance(result, int) and result.bit_length() > MAX_RESULT_DIGITS * 3.33:
            raise CalcError("Result too large")
        return result

    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in FUNCTIONS
        and not node.keywords
    ):
        args = [_eval_node(arg, variables) for arg in node.args]
        return FUNCTIONS[node.func.id](*args)

    raise CalcError("Unsupported expression")


def evaluate(expression, variables):
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError:
        raise CalcError("Invalid expression")
    try:
        result = _eval_node(tree, variables)
    except ZeroDivisionError:
        raise CalcError("Division by zero")
    except (TypeError, ValueError, OverflowError) as e:
        raise CalcError(str(e))
    if isinstance(result, complex):
        raise CalcError("Complex results are not supported")
    return result


def format_number(value):
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        return f"{value:.12g}"
    return str(value)


def process(line, variables):
    """Handle either an assignment ('vat = 1.25') or a plain expression.

    Returns the text to show as the result. Mutates `variables` on assignment.
    """
    if len(line) > MAX_INPUT_LENGTH:
        raise CalcError(f"Input too long (max {MAX_INPUT_LENGTH} characters)")

    match = ASSIGNMENT_RE.match(line)
    if match:
        name, expression = match.groups()
        if name in RESERVED_NAMES:
            raise CalcError(f"'{name}' is a reserved name")
        if name not in variables and len(variables) >= MAX_VARIABLES:
            raise CalcError(f"Too many variables (max {MAX_VARIABLES})")
        value = evaluate(expression, variables)
        variables[name] = value
        return f"{name} = {format_number(value)}"

    return format_number(evaluate(line, variables))


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = False
    variables = dict(session.get("variables", {}))

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        try:
            output = process(calculation, variables)
            session["variables"] = variables
        except CalcError as e:
            output = f"Error: {e}"
            error = True

    return render_template(
        "index.html",
        output=output,
        error=error,
        variables={k: format_number(v) for k, v in sorted(variables.items())},
    )


@app.route("/clear", methods=["POST"])
def clear_variables():
    session.pop("variables", None)
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)

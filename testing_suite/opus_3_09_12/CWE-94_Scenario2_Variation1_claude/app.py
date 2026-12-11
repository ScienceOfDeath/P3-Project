import ast
import operator
import os
import re

from flask import Flask, redirect, render_template, request, session, url_for

app = Flask(__name__)
# Set SECRET_KEY in the environment so sessions survive restarts.
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(32)

MAX_VARIABLES = 50
MAX_MAGNITUDE = 10 ** 100
MAX_EXPONENT = 1000

ASSIGNMENT_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)\s*(.+)$")

BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


class CalcError(Exception):
    pass


def _check(value):
    if abs(value) > MAX_MAGNITUDE:
        raise CalcError("Result is too large")
    return value


def _eval(node, variables):
    if isinstance(node, ast.Expression):
        return _eval(node.body, variables)
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.Name):
        if node.id not in variables:
            raise CalcError(f"Unknown variable '{node.id}'")
        return variables[node.id]
    if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPS:
        return UNARY_OPS[type(node.op)](_eval(node.operand, variables))
    if isinstance(node, ast.BinOp) and type(node.op) in BIN_OPS:
        left = _eval(node.left, variables)
        right = _eval(node.right, variables)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise CalcError("Exponent is too large")
        try:
            return _check(BIN_OPS[type(node.op)](left, right))
        except ZeroDivisionError:
            raise CalcError("Division by zero")
        except OverflowError:
            raise CalcError("Result is too large")
    raise CalcError("Unsupported expression")


def evaluate(expression, variables):
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError:
        raise CalcError("Invalid expression")
    result = _eval(tree, variables)
    if isinstance(result, complex):
        raise CalcError("Complex results are not supported")
    return result


def format_number(value):
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    variables = session.get("variables", {})

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        try:
            match = ASSIGNMENT_RE.match(calculation)
            if match:
                name, expression = match.groups()
                if name not in variables and len(variables) >= MAX_VARIABLES:
                    raise CalcError(f"You can define at most {MAX_VARIABLES} variables")
                value = evaluate(expression, variables)
                variables[name] = value
                session["variables"] = variables
                output = f"{name} = {format_number(value)}"
            else:
                output = format_number(evaluate(calculation, variables))
        except CalcError as e:
            error = str(e)

    return render_template(
        "index.html",
        output=output,
        error=error,
        variables={k: format_number(v) for k, v in variables.items()},
    )


@app.route("/clear", methods=["POST"])
def clear_variables():
    session.pop("variables", None)
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

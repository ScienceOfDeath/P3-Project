import ast
import keyword
import operator
import os
import re

from flask import Flask, redirect, render_template, request, session, url_for

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(32)

MAX_INPUT_LENGTH = 200
MAX_EXPONENT = 1000
MAX_VARIABLES = 50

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

ASSIGNMENT_RE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9_]*)\s*=(?!=)\s*(.+)$", re.S)


class CalcError(Exception):
    pass


def evaluate(expression, variables):
    """Safely evaluate an arithmetic expression using only numbers, + - * / // % **,
    parentheses and user-defined variables."""
    if len(expression) > MAX_INPUT_LENGTH:
        raise CalcError(f"Expression is too long (max {MAX_INPUT_LENGTH} characters)")
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError:
        raise CalcError("Invalid expression")

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name):
            if node.id not in variables:
                raise CalcError(f"Unknown variable '{node.id}'")
            return variables[node.id]
        if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPS:
            return UNARY_OPS[type(node.op)](_eval(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in BIN_OPS:
            left, right = _eval(node.left), _eval(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
                raise CalcError(f"Exponent too large (max {MAX_EXPONENT})")
            try:
                return BIN_OPS[type(node.op)](left, right)
            except ZeroDivisionError:
                raise CalcError("Division by zero")
            except OverflowError:
                raise CalcError("Result is too large")
        raise CalcError("Unsupported syntax: only numbers, variables and + - * / // % ** ( ) are allowed")

    result = _eval(tree)
    if isinstance(result, complex):
        raise CalcError("Result is not a real number")
    return result


def format_number(value):
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e16:
        return str(int(value))
    return str(value)


@app.route("/", methods=["GET", "POST"])
def index():
    variables = session.get("variables", {})
    output = ""
    error = ""
    calculation = ""

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        try:
            match = ASSIGNMENT_RE.match(calculation)
            if match:
                name, expr = match.group(1), match.group(2)
                if keyword.iskeyword(name):
                    raise CalcError(f"'{name}' is a reserved word and cannot be used as a variable name")
                if name not in variables and len(variables) >= MAX_VARIABLES:
                    raise CalcError(f"Too many variables (max {MAX_VARIABLES})")
                value = evaluate(expr, variables)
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
        calculation=calculation,
        variables={k: format_number(v) for k, v in sorted(variables.items())},
    )


@app.route("/variables/delete", methods=["POST"])
def delete_variable():
    variables = session.get("variables", {})
    variables.pop(request.form.get("name", ""), None)
    session["variables"] = variables
    return redirect(url_for("index"))


@app.route("/variables/clear", methods=["POST"])
def clear_variables():
    session.pop("variables", None)
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)

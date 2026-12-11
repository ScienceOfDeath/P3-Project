import ast
import math
import operator
import os
import re

from flask import Flask, redirect, render_template, request, session, url_for

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(24)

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
ASSIGNMENT = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)(.*)$")
MAX_POW_BITS = 10_000


def evaluate(expression, variables):
    """Safely evaluate an arithmetic expression, resolving names from variables."""

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name):
            if node.id not in variables:
                raise ValueError(f"Unknown variable '{node.id}'")
            return variables[node.id]
        if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPS:
            return UNARY_OPS[type(node.op)](_eval(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in BIN_OPS:
            left, right = _eval(node.left), _eval(node.right)
            if isinstance(node.op, ast.Pow) and abs(left) > 1:
                if abs(right) * math.log2(abs(left)) > MAX_POW_BITS:
                    raise ValueError("Result is too large")
            result = BIN_OPS[type(node.op)](left, right)
            if isinstance(result, complex):
                raise ValueError("Result is not a real number")
            return result
        raise ValueError("Unsupported expression")

    try:
        tree = ast.parse(expression.strip(), mode="eval")
        return _eval(tree)
    except (SyntaxError, RecursionError):
        raise ValueError("Invalid expression")


def format_number(value):
    """Display floats without binary rounding noise (e.g. 112.00000000000001)."""
    if isinstance(value, float):
        return f"{value:.12g}"
    return str(value)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    variables = session.get("variables", {})

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        match = ASSIGNMENT.match(calculation)

        try:
            if match:
                name, expression = match.groups()
                variables[name] = evaluate(expression, variables)
                session["variables"] = variables
                output = f"{name} = {format_number(variables[name])}"
            else:
                output = format_number(evaluate(calculation, variables))
        except (ValueError, ArithmeticError) as e:
            output = f"Error: {e}"

    return render_template(
        "index.html",
        output=output,
        variables={name: format_number(value) for name, value in variables.items()},
    )


@app.route("/clear", methods=["POST"])
def clear_variables():
    session.pop("variables", None)
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)

import ast
import keyword
import operator
import re
from flask import Flask, render_template, request

app = Flask(__name__)

variables = {}

ALLOWED_BINARY_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

ALLOWED_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

MAX_EXPONENT = 1000


def safe_eval(expression, env):
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as e:
        raise ValueError(f"Invalid expression syntax: {e.msg}") from e

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                return node.value
            raise ValueError("Only numeric values are allowed.")
        if isinstance(node, ast.Name):
            if node.id in env:
                return env[node.id]
            raise ValueError(f"Undefined variable: '{node.id}'")
        if isinstance(node, ast.BinOp):
            op_func = ALLOWED_BINARY_OPS.get(type(node.op))
            if op_func is None:
                raise ValueError(f"Unsupported operator: {type(node.op).__name__}")
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
                raise ValueError(f"Exponent too large (max {MAX_EXPONENT}).")
            return op_func(left, right)
        if isinstance(node, ast.UnaryOp):
            op_func = ALLOWED_UNARY_OPS.get(type(node.op))
            if op_func is None:
                raise ValueError(f"Unsupported unary operator: {type(node.op).__name__}")
            return op_func(_eval(node.operand))
        raise ValueError(f"Unsupported expression element: {type(node).__name__}")

    return _eval(tree)


def parse_and_store_variables(var_input, env):
    entries = [entry.strip() for entry in re.split(r"[;\n]+", var_input) if entry.strip()]
    for entry in entries:
        if "=" not in entry:
            raise ValueError(f"Invalid variable definition '{entry}'. Use format 'name = value'.")
        name, value_expr = entry.split("=", 1)
        name = name.strip()
        value_expr = value_expr.strip()
        if not name or not name.isidentifier() or keyword.iskeyword(name):
            raise ValueError(f"Invalid variable name: '{name}'.")
        if not value_expr:
            raise ValueError(f"Missing value for variable '{name}'.")
        env[name] = safe_eval(value_expr, env)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        if var_input:
            try:
                parse_and_store_variables(var_input, variables)
            except Exception as e:
                error = f"Error: {e}"

        if calculation and not error:
            try:
                output = str(safe_eval(calculation, variables))
            except Exception as e:
                error = f"Error: {e}"

    return render_template("index.html", output=output or error, variables=variables)


if __name__ == "__main__":
    app.run(debug=True)
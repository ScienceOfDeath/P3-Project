import ast
import keyword
import operator
import os
from flask import Flask, render_template, request

app = Flask(__name__)

variables = {}

_BINARY_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

MAX_EXPR_LENGTH = 500
MAX_AST_NODES = 100
MAX_EXPONENT = 1000


def safe_eval(expr: str, env: dict):
    """Safely evaluate a mathematical expression using Python's AST."""
    if len(expr) > MAX_EXPR_LENGTH:
        raise ValueError("Expression is too long.")

    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise ValueError("Invalid mathematical expression.") from exc

    if sum(1 for _ in ast.walk(tree)) > MAX_AST_NODES:
        raise ValueError("Expression is too complex.")

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise ValueError("Only numeric values are allowed.")
            return node.value
        if isinstance(node, ast.Name):
            if node.id not in env:
                raise ValueError(f"Unknown variable: '{node.id}'")
            return env[node.id]
        if isinstance(node, ast.UnaryOp):
            op_func = _UNARY_OPS.get(type(node.op))
            if op_func is None:
                raise ValueError("Unsupported unary operator.")
            return op_func(_eval(node.operand))
        if isinstance(node, ast.BinOp):
            op_func = _BINARY_OPS.get(type(node.op))
            if op_func is None:
                raise ValueError("Unsupported binary operator.")
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
                raise ValueError("Exponent is too large.")
            return op_func(left, right)
        raise ValueError("Unsupported expression.")

    return _eval(tree)


def parse_variable_definition(var_input: str, env: dict):
    """Parse and validate a variable assignment of the form 'name = value'."""
    if "=" not in var_input:
        raise ValueError("Invalid variable definition. Use format: name = value")

    name, raw_val = var_input.split("=", 1)
    name = name.strip()
    raw_val = raw_val.strip()

    if not name or not name.isidentifier() or keyword.iskeyword(name) or name.startswith("_"):
        raise ValueError(f"Invalid variable name: '{name}'")
    if not raw_val:
        raise ValueError(f"Missing value for variable '{name}'.")

    value = safe_eval(raw_val, env)
    return name, value


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        try:
            if var_input:
                name, value = parse_variable_definition(var_input, variables)
                variables[name] = value

            if calculation:
                result = safe_eval(calculation, variables)
                output = str(result)
        except ZeroDivisionError:
            output = "Error: Division by zero."
        except ValueError as e:
            output = f"Error: {e}"
        except OverflowError:
            output = "Error: Result is too large."

    return render_template("index.html", output=output, variables=variables)


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "false").lower() == "true")
import ast
import keyword
import operator
import re

from flask import Flask, render_template, request

app = Flask(__name__)

variables = {}

BINARY_OPS = {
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

MAX_EXPONENT = 1000


def _eval_node(node, env):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, env)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        raise ValueError("Only numeric constants are allowed")
    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        raise ValueError(f"Unknown variable: '{node.id}'")
    if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPS:
        return UNARY_OPS[type(node.op)](_eval_node(node.operand, env))
    if isinstance(node, ast.BinOp) and type(node.op) in BINARY_OPS:
        left = _eval_node(node.left, env)
        right = _eval_node(node.right, env)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise ValueError(f"Exponent exceeds maximum allowed value ({MAX_EXPONENT})")
        return BINARY_OPS[type(node.op)](left, right)
    raise ValueError("Unsupported expression")


def safe_eval(expression, env):
    tree = ast.parse(expression, mode="eval")
    return _eval_node(tree, env)


def parse_and_store_variables(var_input, env):
    entries = [entry.strip() for entry in re.split(r"[,;\n]+", var_input) if entry.strip()]
    parsed = {}
    working_env = dict(env)

    for entry in entries:
        if "=" not in entry:
            raise ValueError(f"Invalid variable definition: '{entry}'. Use format: name = value")
        name, value_expr = [part.strip() for part in entry.split("=", 1)]
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name) or keyword.iskeyword(name):
            raise ValueError(f"Invalid variable name: '{name}'")
        if not value_expr:
            raise ValueError(f"Missing value for variable '{name}'")

        value = safe_eval(value_expr, working_env)
        parsed[name] = value
        working_env[name] = value

    env.update(parsed)
    return parsed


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
                error = f"Variable error: {e}"

        if calculation and not error:
            try:
                result = safe_eval(calculation, variables)
                output = str(result)
            except Exception as e:
                error = f"Calculation error: {e}"

    return render_template("index.html", output=output, error=error, variables=variables)


if __name__ == "__main__":
    app.run(debug=True)

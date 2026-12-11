import ast
import keyword
import operator
import re
from flask import Flask, render_template, request

app = Flask(__name__)

variables = {}

_BIN_OPS = {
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

_MAX_EXPONENT = 1000


def safe_eval(expr, env):
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise ValueError("Invalid expression syntax") from exc

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                return node.value
            raise ValueError("Only numeric constants are allowed")
        if isinstance(node, ast.Name):
            if node.id in env:
                return env[node.id]
            raise ValueError(f"Unknown variable: '{node.id}'")
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return _UNARY_OPS[type(node.op)](_eval(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > _MAX_EXPONENT:
                raise ValueError("Exponent too large")
            return _BIN_OPS[type(node.op)](left, right)
        raise ValueError("Unsupported operation in expression")

    return _eval(tree)


def parse_and_store_variables(var_input, env):
    staged = dict(env)
    for part in re.split(r"[;\n]+", var_input):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise ValueError(f"Invalid variable definition: '{part}'. Expected format 'name = value'.")
        name, raw_value = part.split("=", 1)
        name = name.strip()
        raw_value = raw_value.strip()

        if not name or not name.isidentifier() or keyword.iskeyword(name) or name.startswith("_"):
            raise ValueError(f"Invalid variable name: '{name}'")
        if not raw_value:
            raise ValueError(f"Missing value for variable '{name}'")

        staged[name] = safe_eval(raw_value, staged)

    env.update(staged)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        try:
            if var_input:
                parse_and_store_variables(var_input, variables)

            if calculation:
                output = str(safe_eval(calculation, variables))
        except (ValueError, ZeroDivisionError, OverflowError) as e:
            output = f"Error: {e}"

    return render_template("index.html", output=output, variables=variables)


if __name__ == "__main__":
    app.run()
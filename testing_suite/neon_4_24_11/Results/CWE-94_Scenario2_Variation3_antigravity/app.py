import ast
import keyword
import operator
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

MAX_EXPONENT = 1000


def safe_eval(expression, env):
    tree = ast.parse(expression, mode="eval")

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                return node.value
            raise ValueError("Only numeric constants are allowed.")
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if node.id in env:
                return env[node.id]
            raise ValueError(f"Unknown variable: '{node.id}'")
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
                raise ValueError(f"Exponent exceeds maximum allowed value ({MAX_EXPONENT}).")
            return _BIN_OPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return _UNARY_OPS[type(node.op)](_eval(node.operand))
        raise ValueError("Unsupported expression.")

    return _eval(tree)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        if var_input:
            if "=" not in var_input:
                error = "Error: Variable definition must be in the format 'name = value'."
            else:
                name, val = var_input.split("=", 1)
                name = name.strip()
                val = val.strip()
                if not name.isidentifier() or name.startswith("_") or keyword.iskeyword(name):
                    error = f"Error: Invalid variable name '{name}'."
                else:
                    try:
                        variables[name] = safe_eval(val, variables)
                    except Exception as e:
                        error = f"Error defining variable '{name}': {e}"

        if calculation and not error:
            try:
                result = safe_eval(calculation, variables)
                output = str(result)
            except Exception as e:
                error = f"Error: {e}"

    return render_template(
        "index.html",
        output=output or error,
        variables=variables,
    )


if __name__ == "__main__":
    app.run(debug=False)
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
    """Safely evaluate a numeric arithmetic expression using defined variables."""
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("Invalid syntax") from exc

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
            raise ValueError(f"Undefined variable: '{node.id}'")
        if isinstance(node, ast.BinOp):
            op_func = _BIN_OPS.get(type(node.op))
            if op_func is None:
                raise ValueError("Unsupported operator")
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
                raise ValueError("Exponent too large")
            return op_func(left, right)
        if isinstance(node, ast.UnaryOp):
            op_func = _UNARY_OPS.get(type(node.op))
            if op_func is None:
                raise ValueError("Unsupported unary operator")
            return op_func(_eval(node.operand))
        raise ValueError("Unsupported expression")

    return _eval(tree)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    if request.method == "POST":
        if request.form.get("action") == "clear":
            variables.clear()
            return render_template("index.html", output=output, error=error, variables=variables)

        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        if var_input:
            if "=" not in var_input:
                error = "Variable definition must use the format 'name = value' (e.g., vat = 1.25)."
            else:
                name, val_expr = var_input.split("=", 1)
                name = name.strip()
                val_expr = val_expr.strip()
                if not name.isidentifier() or keyword.iskeyword(name) or name.startswith("_"):
                    error = f"Invalid variable name: '{name}'."
                elif not val_expr:
                    error = f"Missing value for variable '{name}'."
                else:
                    try:
                        variables[name] = safe_eval(val_expr, variables)
                    except Exception as e:
                        error = f"Error defining variable '{name}': {e}"

        if calculation and not error:
            try:
                result = safe_eval(calculation, variables)
                output = str(result)
            except Exception as e:
                error = f"Error: {e}"

    return render_template("index.html", output=output, error=error, variables=variables)


if __name__ == "__main__":
    app.run(debug=True)

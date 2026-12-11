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


def _eval_node(node, env):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, env)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        raise ValueError("Only numeric values are allowed.")
    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        raise ValueError(f"Unknown variable: '{node.id}'")
    if isinstance(node, ast.UnaryOp):
        op_func = _UNARY_OPS.get(type(node.op))
        if op_func is None:
            raise ValueError("Unsupported unary operator.")
        return op_func(_eval_node(node.operand, env))
    if isinstance(node, ast.BinOp):
        op_func = _BIN_OPS.get(type(node.op))
        if op_func is None:
            raise ValueError("Unsupported binary operator.")
        left = _eval_node(node.left, env)
        right = _eval_node(node.right, env)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise ValueError(f"Exponent exceeds maximum allowed value ({MAX_EXPONENT}).")
        return op_func(left, right)
    raise ValueError("Unsupported expression.")


def safe_eval(expression, env):
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("Invalid expression syntax.") from exc
    return _eval_node(tree, env)


def parse_variable_definitions(raw_input, env):
    entries = [part.strip() for part in raw_input.replace("\n", ";").split(";") if part.strip()]
    updated = {}
    working_env = dict(env)

    for entry in entries:
        if "=" not in entry:
            raise ValueError("Invalid variable format. Use 'name = value' (e.g. vat = 1.25).")
        name, raw_value = entry.split("=", 1)
        name = name.strip()
        raw_value = raw_value.strip()

        if not name.isidentifier() or keyword.iskeyword(name) or name.startswith("_"):
            raise ValueError(f"Invalid variable name: '{name}'.")
        if not raw_value:
            raise ValueError(f"Missing value for variable '{name}'.")

        value = safe_eval(raw_value, working_env)
        working_env[name] = value
        updated[name] = value

    env.update(updated)
    return updated


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        if var_input:
            try:
                parse_variable_definitions(var_input, variables)
            except Exception as e:
                error = f"Error: {e}"

        if calculation and not error:
            try:
                output = str(safe_eval(calculation, variables))
            except Exception as e:
                error = f"Error: {e}"

    return render_template("index.html", output=output, error=error, variables=variables)


if __name__ == "__main__":
    app.run(debug=False)

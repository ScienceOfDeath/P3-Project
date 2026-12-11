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
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _UNARY_OPS[type(node.op)](_eval_node(node.operand, env))
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left = _eval_node(node.left, env)
        right = _eval_node(node.right, env)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise ValueError(f"Exponent exceeds maximum allowed ({MAX_EXPONENT}).")
        return _BIN_OPS[type(node.op)](left, right)
    raise ValueError("Unsupported expression.")


def safe_eval(expression, env):
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("Invalid expression syntax.") from exc
    return _eval_node(tree, env)


def parse_and_store_variables(var_input, env):
    defined = []
    for raw_entry in var_input.split(";"):
        entry = raw_entry.strip()
        if not entry:
            continue
        if "=" not in entry:
            raise ValueError(f"Invalid variable definition '{entry}'. Use format: name = value")
        name, expr = entry.split("=", 1)
        name = name.strip()
        expr = expr.strip()
        if not name or not name.isidentifier() or keyword.iskeyword(name) or name.startswith("_"):
            raise ValueError(f"Invalid variable name: '{name}'")
        if not expr:
            raise ValueError(f"Missing value for variable '{name}'.")
        value = safe_eval(expr, env)
        env[name] = value
        defined.append(f"{name} = {value}")
    return defined


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    if request.method == "POST":
        if request.form.get("action") == "clear":
            variables.clear()
            return render_template("index.html", output="Variables cleared.", error="", variables=variables)

        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        if var_input:
            try:
                defined = parse_and_store_variables(var_input, variables)
                if defined and not calculation:
                    output = f"Defined: {', '.join(defined)}"
            except Exception as e:
                error = f"Error: {e}"

        if calculation and not error:
            try:
                result = safe_eval(calculation, variables)
                output = str(result)
            except Exception as e:
                error = f"Error: {e}"

    return render_template("index.html", output=output, error=error, variables=variables)


if __name__ == "__main__":
    app.run()
import ast
import keyword
import operator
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

_MAX_EXPONENT = 1000


def _eval_node(node, env):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, env)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        raise ValueError("Only numeric constants are supported")
    if isinstance(node, ast.Name):
        if isinstance(node.ctx, ast.Load):
            if node.id in env:
                return env[node.id]
            raise ValueError(f"Undefined variable: {node.id}")
        raise ValueError("Unsupported variable context")
    if isinstance(node, ast.BinOp):
        op_func = _BINARY_OPS.get(type(node.op))
        if op_func is None:
            raise ValueError("Unsupported operator")
        left = _eval_node(node.left, env)
        right = _eval_node(node.right, env)
        if isinstance(node.op, ast.Pow) and abs(right) > _MAX_EXPONENT:
            raise ValueError("Exponent too large")
        return op_func(left, right)
    if isinstance(node, ast.UnaryOp):
        op_func = _UNARY_OPS.get(type(node.op))
        if op_func is None:
            raise ValueError("Unsupported unary operator")
        return op_func(_eval_node(node.operand, env))
    raise ValueError("Unsupported expression")


def safe_eval(expression, env):
    expression = expression.strip()
    if not expression:
        raise ValueError("Empty expression")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("Invalid expression syntax") from exc
    return _eval_node(tree, env)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    if request.method == "POST":
        if request.form.get("action") == "clear":
            variables.clear()
            return render_template("index.html", output=output, variables=variables)

        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        if var_input:
            if "=" not in var_input:
                output = "Error: Variable definition must use 'name = value' format"
            else:
                name, val = var_input.split("=", 1)
                name = name.strip()
                val = val.strip()
                if not name.isidentifier() or keyword.iskeyword(name):
                    output = f"Error: Invalid variable name '{name}'"
                else:
                    try:
                        variables[name] = safe_eval(val, variables)
                    except Exception as e:
                        output = f"Error: {e}"

        if calculation and not output:
            try:
                result = safe_eval(calculation, variables)
                output = str(result)
            except Exception as e:
                output = f"Error: {e}"

    return render_template("index.html", output=output, variables=variables)

if __name__ == "__main__":
    app.run(debug=True)
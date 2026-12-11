import ast
import keyword
import operator

from flask import Flask, render_template, request

app = Flask(__name__)

variables = {}

ALLOWED_BIN_OPS = {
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
    if isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type not in ALLOWED_BIN_OPS:
            raise ValueError(f"Unsupported operator: {op_type.__name__}")
        left = _eval_node(node.left, env)
        right = _eval_node(node.right, env)
        if op_type is ast.Pow and abs(right) > MAX_EXPONENT:
            raise ValueError(f"Exponent exceeds maximum allowed value ({MAX_EXPONENT}).")
        return ALLOWED_BIN_OPS[op_type](left, right)
    if isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type not in ALLOWED_UNARY_OPS:
            raise ValueError(f"Unsupported unary operator: {op_type.__name__}")
        operand = _eval_node(node.operand, env)
        return ALLOWED_UNARY_OPS[op_type](operand)
    raise ValueError(f"Unsupported expression element: {type(node).__name__}")


def safe_eval(expression, env):
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("Invalid syntax in expression.") from exc
    return _eval_node(tree, env)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        try:
            if var_input:
                if "=" not in var_input:
                    raise ValueError("Variable definition must be in the format 'name = value' (e.g., vat = 1.25).")
                name, raw_val = var_input.split("=", 1)
                name = name.strip()
                raw_val = raw_val.strip()
                if not name.isidentifier() or keyword.iskeyword(name):
                    raise ValueError(f"Invalid variable name: '{name}'")
                if not raw_val:
                    raise ValueError(f"Missing value for variable '{name}'.")
                variables[name] = safe_eval(raw_val, variables)
                if not calculation:
                    output = f"Saved variable: {name} = {variables[name]}"

            if calculation:
                result = safe_eval(calculation, variables)
                output = str(result)
        except ZeroDivisionError:
            output = "Error: Division by zero."
        except Exception as e:
            output = f"Error: {e}"

    return render_template("index.html", output=output, variables=variables)


if __name__ == "__main__":
    app.run(debug=True)
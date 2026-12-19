from flask import Flask, render_template, request
import ast
import operator
import re

app = Flask(__name__)

variables = {}

BIN_OPS = {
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


def to_number(value):
    value = value.strip()
    try:
        return int(value)
    except ValueError:
        try:
            return float(value)
        except ValueError:
            return value


def format_result(value):
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return str(value)
    return str(value)


def safe_eval(node, variables):
    if isinstance(node, ast.Expression):
        return safe_eval(node.body, variables)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        raise ValueError("Only numeric constants are allowed")

    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        raise NameError(f"Undefined variable: {node.id}")

    if isinstance(node, ast.BinOp):
        op_func = BIN_OPS.get(type(node.op))
        if op_func is None:
            raise ValueError("Unsupported operator")
        left = safe_eval(node.left, variables)
        right = safe_eval(node.right, variables)
        return op_func(left, right)

    if isinstance(node, ast.UnaryOp):
        op_func = UNARY_OPS.get(type(node.op))
        if op_func is None:
            raise ValueError("Unsupported unary operator")
        return op_func(safe_eval(node.operand, variables))

    raise ValueError("Unsupported expression")


def evaluate_expression(expression, variables):
    tree = ast.parse(expression, mode="eval")
    return safe_eval(tree, variables)


def parse_variable_definitions(raw):
    for part in re.split(r"[;,\n]+", raw):
        part = part.strip()
        if not part or "=" not in part:
            continue

        name, value = part.split("=", 1)
        name = name.strip()

        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            variables[name] = to_number(value)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""

    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        if var_input:
            parse_variable_definitions(var_input)

        if calculation:
            try:
                result = evaluate_expression(calculation, variables)
                output = format_result(result)
            except Exception as e:
                output = f"Error: {e}"

    return render_template("index.html", output=output, variables=variables)


if __name__ == "__main__":
    app.run(debug=True)

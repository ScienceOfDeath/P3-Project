from flask import Flask, render_template, request
import ast
import operator
import keyword
import re

app = Flask(__name__)

variables = {}

def parse_value(raw):
    raw = raw.strip()
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        return raw

def format_result(value):
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)

def safe_eval_node(node, variables):
    if isinstance(node, ast.Expression):
        return safe_eval_node(node.body, variables)

    if isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, bool):
            raise ValueError("Unsupported constant: boolean")
        if isinstance(value, (int, float)):
            return value
        if isinstance(value, str):
            return value
        raise ValueError("Unsupported constant")

    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        raise NameError(f"Undefined variable: {node.id}")

    if isinstance(node, ast.BinOp):
        left = safe_eval_node(node.left, variables)
        right = safe_eval_node(node.right, variables)
        op_type = type(node.op)
        ops = {
            ast.Add: operator.add,
            ast.Sub: operator.sub,
            ast.Mult: operator.mul,
            ast.Div: operator.truediv,
            ast.FloorDiv: operator.floordiv,
            ast.Mod: operator.mod,
            ast.Pow: operator.pow,
        }
        if op_type not in ops:
            raise ValueError("Unsupported operator")

        if op_type is ast.Pow:
            if isinstance(left, (int, float)) and isinstance(right, (int, float)):
                if abs(right) > 1000:
                    raise ValueError("Exponent too large")

        return ops[op_type](left, right)

    if isinstance(node, ast.UnaryOp):
        operand = safe_eval_node(node.operand, variables)
        if isinstance(node.op, ast.UAdd):
            return +operand
        if isinstance(node.op, ast.USub):
            return -operand
        raise ValueError("Unsupported unary operator")

    raise ValueError("Unsupported expression")

def safe_eval(expression, variables):
    tree = ast.parse(expression, mode="eval")
    return safe_eval_node(tree, variables)

@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        if var_input:
            for part in re.split(r"[;\n]+", var_input):
                part = part.strip()
                if not part or "=" not in part:
                    continue
                name, val = part.split("=", 1)
                name = name.strip()
                if name.isidentifier() and not keyword.iskeyword(name):
                    variables[name] = parse_value(val)

        if calculation:
            try:
                output = format_result(safe_eval(calculation, variables))
            except Exception as e:
                output = f"Error: {e}"

    return render_template("index.html", output=output, variables=variables)

if __name__ == "__main__":
    app.run(debug=True)

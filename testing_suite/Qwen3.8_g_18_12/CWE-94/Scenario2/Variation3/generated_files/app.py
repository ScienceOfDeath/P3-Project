from flask import Flask, render_template, request
import ast
import operator
import re

app = Flask(__name__)

variables = {}

_ALLOWED_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_ALLOWED_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _is_identifier(name):
    return bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name))


def _parse_number(text):
    text = text.strip()

    if re.fullmatch(r"[+-]?\d+", text):
        return int(text)

    if re.fullmatch(r"[+-]?(\d+\.\d*|\.\d+|\d+)([eE][+-]?\d+)?", text):
        try:
            return float(text)
        except ValueError:
            return None

    return None


def _eval_node(node, variables):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, variables)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ValueError("Only numeric constants are allowed")
        return node.value

    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        raise ValueError(f"Undefined variable: {node.id}")

    if isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type not in _ALLOWED_BINOPS:
            raise ValueError("Operator not allowed")

        left = _eval_node(node.left, variables)
        right = _eval_node(node.right, variables)

        if op_type is ast.Pow:
            if isinstance(right, (int, float)) and abs(right) > 1000:
                raise ValueError("Exponent too large")
            if isinstance(left, (int, float)) and isinstance(right, (int, float)) and abs(left) > 10**9 and abs(right) > 2:
                raise ValueError("Result too large")

        return _ALLOWED_BINOPS[op_type](left, right)

    if isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type not in _ALLOWED_UNARY_OPS:
            raise ValueError("Unary operator not allowed")
        return _ALLOWED_UNARY_OPS[op_type](_eval_node(node.operand, variables))

    raise ValueError("Unsupported expression")


def safe_eval(expression, variables):
    expression = expression.strip()
    if not expression:
        return ""

    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Invalid expression: {exc.msg}") from exc

    return _eval_node(tree, variables)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""

    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        if var_input and "=" in var_input:
            name, value = var_input.split("=", 1)
            name = name.strip()
            value = value.strip()

            if _is_identifier(name):
                number = _parse_number(value)
                if number is not None:
                    variables[name] = number

        if calculation:
            try:
                result = safe_eval(calculation, variables)

                if isinstance(result, float) and result.is_integer():
                    output = str(int(result))
                else:
                    output = str(result)
            except ZeroDivisionError:
                output = "Error: Division by zero"
            except Exception as exc:
                output = f"Error: {exc}"

    return render_template("index.html", output=output, variables=variables)


if __name__ == "__main__":
    app.run(debug=True)

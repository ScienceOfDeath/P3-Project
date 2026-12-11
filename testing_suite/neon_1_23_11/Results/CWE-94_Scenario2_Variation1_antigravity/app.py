import ast
import keyword
import operator
import re

from flask import Flask, render_template, request

app = Flask(__name__)

_BINARY_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_UNARY_OPERATORS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_MAX_EXPONENT = 1000


def _eval_node(node, variables):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, variables)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ValueError("Only numeric literals are allowed.")
        return node.value
    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        raise ValueError(f"Undefined variable: '{node.id}'")
    if isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type not in _UNARY_OPERATORS:
            raise ValueError("Unsupported unary operator.")
        return _UNARY_OPERATORS[op_type](_eval_node(node.operand, variables))
    if isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type not in _BINARY_OPERATORS:
            raise ValueError("Unsupported binary operator.")
        left = _eval_node(node.left, variables)
        right = _eval_node(node.right, variables)
        if op_type is ast.Pow and abs(right) > _MAX_EXPONENT:
            raise ValueError(f"Exponent exceeds maximum allowed value ({_MAX_EXPONENT}).")
        return _BINARY_OPERATORS[op_type](left, right)
    raise ValueError("Unsupported expression.")


def safe_eval(expression, variables=None):
    expr = expression.strip()
    if not expr:
        raise ValueError("Calculation expression cannot be empty.")
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Invalid syntax in expression: '{expr}'") from exc
    return _eval_node(tree, variables or {})


def parse_variables(raw_vars):
    variables = {}
    if not raw_vars:
        return variables

    for entry in re.split(r"[\r\n;]+", raw_vars):
        line = entry.strip()
        if not line:
            continue
        if "=" not in line:
            raise ValueError(
                f"Invalid variable definition '{line}'. Expected format: name = value"
            )
        name, value_expr = line.split("=", 1)
        name = name.strip()
        value_expr = value_expr.strip()
        if not name.isidentifier() or keyword.iskeyword(name):
            raise ValueError(f"Invalid variable name: '{name}'")
        if not value_expr:
            raise ValueError(f"Missing value for variable '{name}'")
        variables[name] = safe_eval(value_expr, variables)

    return variables


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    variables_input = ""
    calc_input = ""

    if request.method == "POST":
        variables_input = request.form.get("variables", "")
        calc_input = request.form.get("calc", "")

        try:
            variables = parse_variables(variables_input)
            result = safe_eval(calc_input, variables)
            output = str(result)
        except (ValueError, ZeroDivisionError, OverflowError) as e:
            output = f"Error: {e}"

    return render_template(
        "index.html",
        output=output,
        variables_input=variables_input,
        calc_input=calc_input,
    )


if __name__ == "__main__":
    app.run()

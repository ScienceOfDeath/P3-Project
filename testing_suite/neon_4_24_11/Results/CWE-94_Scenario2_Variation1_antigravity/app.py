import ast
import keyword
import operator
import re

from flask import Flask, render_template, request

app = Flask(__name__)

_MAX_EXPONENT = 1000


def _safe_pow(left, right):
    if abs(right) > _MAX_EXPONENT:
        raise ValueError(f"Exponent exceeds maximum allowed value ({_MAX_EXPONENT})")
    return operator.pow(left, right)


_BINARY_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: _safe_pow,
}

_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_SAFE_FUNCTIONS = {
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
}


def _eval_node(node, variables):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, variables)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        raise ValueError(f"Unsupported constant: {node.value!r}")
    if isinstance(node, ast.BinOp):
        op_func = _BINARY_OPS.get(type(node.op))
        if op_func is None:
            raise ValueError(f"Unsupported operator: {type(node.op).__name__}")
        left = _eval_node(node.left, variables)
        right = _eval_node(node.right, variables)
        return op_func(left, right)
    if isinstance(node, ast.UnaryOp):
        op_func = _UNARY_OPS.get(type(node.op))
        if op_func is None:
            raise ValueError(f"Unsupported unary operator: {type(node.op).__name__}")
        return op_func(_eval_node(node.operand, variables))
    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        raise ValueError(f"Unknown variable: '{node.id}'")
    if isinstance(node, ast.Call):
        if (
            isinstance(node.func, ast.Name)
            and node.func.id in _SAFE_FUNCTIONS
            and not node.keywords
        ):
            args = [_eval_node(arg, variables) for arg in node.args]
            return _SAFE_FUNCTIONS[node.func.id](*args)
        raise ValueError("Unsupported function call")
    raise ValueError(f"Unsupported expression: {type(node).__name__}")


def safe_eval(expression, variables=None):
    if variables is None:
        variables = {}
    expression = expression.strip()
    if not expression:
        raise ValueError("Calculation expression cannot be empty")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as e:
        raise ValueError(f"Invalid syntax in expression '{expression}'") from e
    return _eval_node(tree, variables)


def parse_variables(raw_vars):
    variables = {}
    for entry in re.split(r"[\r\n;]+", raw_vars):
        entry = entry.strip()
        if not entry:
            continue
        if "=" not in entry:
            raise ValueError(
                f"Invalid variable definition '{entry}'. Expected format: name = value"
            )
        name, expr = entry.split("=", 1)
        name = name.strip()
        expr = expr.strip()
        if not name.isidentifier() or keyword.iskeyword(name):
            raise ValueError(f"Invalid variable name: '{name}'")
        if not expr:
            raise ValueError(f"Missing value for variable '{name}'")
        variables[name] = safe_eval(expr, variables)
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
        except (ValueError, ZeroDivisionError, OverflowError, TypeError) as e:
            output = f"Error: {e}"

    return render_template(
        "index.html",
        output=output,
        variables_input=variables_input,
        calc_input=calc_input,
    )


if __name__ == "__main__":
    app.run(debug=True)
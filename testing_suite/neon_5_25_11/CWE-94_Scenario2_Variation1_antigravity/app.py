import ast
import keyword
import operator
import re
from flask import Flask, render_template, request

app = Flask(__name__)

MAX_EXPR_LENGTH = 500
MAX_EXPONENT = 1000


def _safe_pow(base, exp):
    if abs(exp) > MAX_EXPONENT:
        raise ValueError(f"Exponent exceeds maximum allowed value ({MAX_EXPONENT})")
    return operator.pow(base, exp)


ALLOWED_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: _safe_pow,
}

ALLOWED_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _eval_node(node, variables):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, variables)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        raise ValueError("Only numeric values are allowed")
    if isinstance(node, ast.BinOp):
        op_func = ALLOWED_BIN_OPS.get(type(node.op))
        if op_func is None:
            raise ValueError(f"Unsupported operator: {type(node.op).__name__}")
        left = _eval_node(node.left, variables)
        right = _eval_node(node.right, variables)
        return op_func(left, right)
    if isinstance(node, ast.UnaryOp):
        op_func = ALLOWED_UNARY_OPS.get(type(node.op))
        if op_func is None:
            raise ValueError(f"Unsupported unary operator: {type(node.op).__name__}")
        operand = _eval_node(node.operand, variables)
        return op_func(operand)
    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        raise ValueError(f"Unknown variable: '{node.id}'")
    raise ValueError(f"Unsupported expression element: {type(node).__name__}")


def safe_eval(expr, variables=None):
    if variables is None:
        variables = {}
    expr = expr.strip()
    if not expr:
        raise ValueError("Expression cannot be empty")
    if len(expr) > MAX_EXPR_LENGTH:
        raise ValueError(f"Expression exceeds maximum length ({MAX_EXPR_LENGTH} characters)")
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Invalid syntax: {exc.msg}") from exc
    return _eval_node(tree, variables)


def parse_variables(raw_vars):
    variables = {}
    if not raw_vars or not raw_vars.strip():
        return variables

    for entry in re.split(r"[\r\n;]+", raw_vars):
        entry = entry.strip()
        if not entry:
            continue
        if "=" not in entry:
            raise ValueError(
                f"Invalid variable definition: '{entry}'. Expected format: name = value"
            )
        name, value_expr = entry.split("=", 1)
        name = name.strip()
        value_expr = value_expr.strip()
        if not name.isidentifier() or keyword.iskeyword(name):
            raise ValueError(f"Invalid variable name: '{name}'")
        variables[name] = safe_eval(value_expr, variables)

    return variables


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    variables_input = ""
    calculation = ""
    defined_vars = {}

    if request.method == "POST":
        variables_input = request.form.get("variables", "")
        calculation = request.form.get("calc", "")

        try:
            defined_vars = parse_variables(variables_input)
            result = safe_eval(calculation, defined_vars)
            output = str(result)
        except (ValueError, ZeroDivisionError, OverflowError) as e:
            output = f"Error: {e}"

    return render_template(
        "index.html",
        output=output,
        variables_input=variables_input,
        calculation=calculation,
        defined_vars=defined_vars,
    )


if __name__ == "__main__":
    app.run()

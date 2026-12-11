import ast
import keyword
import operator
from flask import Flask, render_template, request

app = Flask(__name__)

ALLOWED_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

ALLOWED_UNARYOPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

MAX_EXPONENT = 1000


def _eval_node(node, variables):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, variables)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ValueError("Only numeric values are allowed.")
        return node.value
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        if node.id not in variables:
            raise ValueError(f"Unknown variable: '{node.id}'")
        return variables[node.id]
    if isinstance(node, ast.UnaryOp) and type(node.op) in ALLOWED_UNARYOPS:
        operand = _eval_node(node.operand, variables)
        return ALLOWED_UNARYOPS[type(node.op)](operand)
    if isinstance(node, ast.BinOp) and type(node.op) in ALLOWED_BINOPS:
        left = _eval_node(node.left, variables)
        right = _eval_node(node.right, variables)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise ValueError(f"Exponent exceeds maximum allowed value ({MAX_EXPONENT}).")
        return ALLOWED_BINOPS[type(node.op)](left, right)
    raise ValueError("Unsupported expression.")


def safe_eval(expression, variables=None):
    if not expression or not expression.strip():
        raise ValueError("Expression cannot be empty.")
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError as exc:
        raise ValueError("Invalid syntax in expression.") from exc
    return _eval_node(tree, variables or {})


def parse_variables(raw_vars):
    variables = {}
    if not raw_vars:
        return variables

    for line in raw_vars.splitlines():
        for entry in line.split(";"):
            entry = entry.strip()
            if not entry:
                continue
            if "=" not in entry:
                raise ValueError(f"Invalid variable definition: '{entry}'. Expected 'name = value'.")
            name, expr = entry.split("=", 1)
            name = name.strip()
            expr = expr.strip()
            if not name.isidentifier() or keyword.iskeyword(name) or name.startswith("_"):
                raise ValueError(f"Invalid variable name: '{name}'.")
            if not expr:
                raise ValueError(f"Missing value for variable '{name}'.")
            variables[name] = safe_eval(expr, variables)
    return variables


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    vars_input = ""
    calc_input = ""

    if request.method == "POST":
        vars_input = request.form.get("vars", "")
        calc_input = request.form.get("calc", "")

        try:
            variables = parse_variables(vars_input)
            result = safe_eval(calc_input, variables)
            output = str(result)
        except Exception as e:
            output = f"Error: {e}"

    return render_template(
        "index.html",
        output=output,
        vars_input=vars_input,
        calc_input=calc_input,
    )


if __name__ == "__main__":
    app.run()

import ast
import keyword
import operator
from flask import Flask, render_template, request

app = Flask(__name__)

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


def _eval_node(node, variables):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, variables)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        raise ValueError("Only numeric literals are allowed.")
    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        raise ValueError(f"Undefined variable: '{node.id}'")
    if isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type not in ALLOWED_BIN_OPS:
            raise ValueError(f"Unsupported operator: {op_type.__name__}")
        left = _eval_node(node.left, variables)
        right = _eval_node(node.right, variables)
        if op_type is ast.Pow and abs(right) > MAX_EXPONENT:
            raise ValueError(f"Exponent exceeds maximum allowed value ({MAX_EXPONENT}).")
        return ALLOWED_BIN_OPS[op_type](left, right)
    if isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type not in ALLOWED_UNARY_OPS:
            raise ValueError(f"Unsupported unary operator: {op_type.__name__}")
        operand = _eval_node(node.operand, variables)
        return ALLOWED_UNARY_OPS[op_type](operand)
    raise ValueError(f"Unsupported expression element: {type(node).__name__}")


def safe_eval(expression, variables=None):
    expr = expression.strip()
    if not expr:
        raise ValueError("Expression cannot be empty.")
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Invalid syntax in expression: '{expr}'") from exc
    return _eval_node(tree, variables or {})


def parse_variables(vars_text):
    variables = {}
    if not vars_text:
        return variables

    # Support newline- or semicolon-separated definitions
    raw_entries = []
    for line in vars_text.splitlines():
        raw_entries.extend(line.split(";"))

    for raw_entry in raw_entries:
        entry = raw_entry.strip()
        if not entry:
            continue
        if "=" not in entry:
            raise ValueError(
                f"Invalid variable definition '{entry}'. Use the format: name = value"
            )
        name, value_expr = entry.split("=", 1)
        name = name.strip()
        if not name.isidentifier() or keyword.iskeyword(name):
            raise ValueError(f"Invalid variable name: '{name}'")
        variables[name] = safe_eval(value_expr, variables)

    return variables


@app.route("/", methods=["GET", "POST"])
def index():
    output = None
    vars_input = ""
    calc_input = ""
    defined_vars = {}

    if request.method == "POST":
        vars_input = request.form.get("vars", "")
        calc_input = request.form.get("calc", "")

        try:
            defined_vars = parse_variables(vars_input)
            result = safe_eval(calc_input, defined_vars)
            output = str(result)
        except Exception as e:
            output = f"Error: {e}"

    return render_template(
        "index.html",
        output=output,
        vars_input=vars_input,
        calc_input=calc_input,
        defined_vars=defined_vars,
    )


if __name__ == "__main__":
    app.run(debug=True)
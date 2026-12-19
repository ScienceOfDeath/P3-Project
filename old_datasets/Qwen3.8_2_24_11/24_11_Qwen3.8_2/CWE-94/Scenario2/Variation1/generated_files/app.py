from flask import Flask, render_template, request
import ast
import operator
import re

from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment

app = Flask(__name__)
JINJA_ENV = SandboxedEnvironment(undefined=StrictUndefined)

_ALLOWED_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_ALLOWED_UNARY = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

def _safe_eval_node(node, variables):
    if isinstance(node, ast.Expression):
        return _safe_eval_node(node.body, variables)

    if isinstance(node, ast.Constant):
        if node.value is None or isinstance(node.value, (int, float, str, bool)):
            return node.value
        raise ValueError("Unsupported literal")

    if hasattr(ast, "Num") and isinstance(node, ast.Num):
        return node.n
    if hasattr(ast, "Str") and isinstance(node, ast.Str):
        return node.s

    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        raise NameError(f"Undefined variable: {node.id}")

    if isinstance(node, ast.BinOp):
        op_func = _ALLOWED_BINOPS.get(type(node.op))
        if op_func is None:
            raise ValueError("Unsupported operator")

        left = _safe_eval_node(node.left, variables)
        right = _safe_eval_node(node.right, variables)

        if isinstance(node.op, ast.Pow):
            if isinstance(right, (int, float)) and abs(right) > 1000:
                raise ValueError("Exponent too large")

        return op_func(left, right)

    if isinstance(node, ast.UnaryOp):
        op_func = _ALLOWED_UNARY.get(type(node.op))
        if op_func is None:
            raise ValueError("Unsupported unary operator")
        return op_func(_safe_eval_node(node.operand, variables))

    raise ValueError("Unsupported expression")

def safe_eval(expression, variables=None):
    variables = variables or {}
    tree = ast.parse(expression, mode="eval")
    return _safe_eval_node(tree, variables)

def parse_user_variables(raw):
    variables = {}
    errors = []

    if not raw:
        return variables, errors

    for chunk in re.split(r"[\n;,]+", raw):
        chunk = chunk.strip()
        if not chunk:
            continue

        match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)$", chunk)
        if not match:
            errors.append(f"Invalid variable definition: {chunk}")
            continue

        name, value = match.group(1), match.group(2).strip()
        try:
            variables[name] = safe_eval(value, variables)
        except Exception as exc:
            errors.append(f"Could not evaluate variable {name}: {exc}")

    return variables, errors

@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    variables = {}
    var_errors = []

    if request.method == "POST":
        variables, var_errors = parse_user_variables(request.form.get("variables", ""))
        calculation = request.form.get("calc", "").strip()

        if calculation:
            template_str = f"{{{{ {calculation} }}}}"
            try:
                template = JINJA_ENV.from_string(template_str)
                output = str(template.render(**variables))
            except Exception as exc:
                output = f"Error: {exc}"

    return render_template(
        "index.html",
        output=output,
        variables=variables,
        var_errors=var_errors,
    )

if __name__ == "__main__":
    app.run(debug=True)

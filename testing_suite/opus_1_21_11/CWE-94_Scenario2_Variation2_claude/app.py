import ast
import keyword
import operator

from flask import Flask, render_template, request

app = Flask(__name__)

variables = {}

BINARY_OPS = {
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

MAX_EXPONENT = 1000


def evaluate(expression):
    """Safely evaluate an arithmetic expression using numbers and stored variables."""
    tree = ast.parse(expression, mode="eval")
    return _eval_node(tree.body)


def _eval_node(node):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.Name):
        if node.id not in variables:
            raise ValueError(f"Unknown variable '{node.id}'")
        return variables[node.id]
    if isinstance(node, ast.BinOp) and type(node.op) in BINARY_OPS:
        left = _eval_node(node.left)
        right = _eval_node(node.right)
        # Guard against huge powers like 9**9**9 hanging the server
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise ValueError(f"Exponent too large (max {MAX_EXPONENT})")
        return BINARY_OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPS:
        return UNARY_OPS[type(node.op)](_eval_node(node.operand))
    raise ValueError("Only numbers, variables and + - * / // % ** ( ) are allowed")


def define_variable(definition):
    """Parse a definition like 'vat = 1.25' and store it. The value may be an expression."""
    name, sep, value = definition.partition("=")
    name = name.strip()
    if not sep or not value.strip():
        raise ValueError("Use the form: name = value")
    if not name.isidentifier() or keyword.iskeyword(name):
        raise ValueError(f"'{name}' is not a valid variable name")
    variables[name] = evaluate(value.strip())
    return name


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        if var_input:
            try:
                name = define_variable(var_input)
                output = f"Defined {name} = {variables[name]}"
            except Exception as e:
                output = f"Error: {e}"

        if calculation and not output.startswith("Error"):
            try:
                output = str(evaluate(calculation))
            except Exception as e:
                output = f"Error: {e}"

    return render_template("index.html", output=output, variables=variables)

if __name__ == "__main__":
    app.run(debug=True)

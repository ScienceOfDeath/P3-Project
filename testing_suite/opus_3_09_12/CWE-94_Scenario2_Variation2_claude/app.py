import ast
import keyword
import operator
import re

from flask import Flask, render_template, request

app = Flask(__name__)

variables = {}

MAX_EXPR_LENGTH = 200
MAX_EXPONENT = 1000
VAR_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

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


class CalcError(Exception):
    pass


def evaluate(expression, names):
    """Safely evaluate an arithmetic expression using only numbers, + - * / // % **,
    parentheses and the user-defined variables in `names`."""
    if len(expression) > MAX_EXPR_LENGTH:
        raise CalcError(f"Expression too long (max {MAX_EXPR_LENGTH} characters)")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError:
        raise CalcError("Invalid expression")

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name):
            if node.id not in names:
                raise CalcError(f"Unknown variable '{node.id}'")
            return names[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in BIN_OPS:
            left, right = _eval(node.left), _eval(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
                raise CalcError(f"Exponent too large (max {MAX_EXPONENT})")
            try:
                return BIN_OPS[type(node.op)](left, right)
            except ZeroDivisionError:
                raise CalcError("Division by zero")
            except OverflowError:
                raise CalcError("Result too large")
        if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPS:
            return UNARY_OPS[type(node.op)](_eval(node.operand))
        raise CalcError("Only numbers, variables and + - * / // % ** ( ) are allowed")

    return _eval(tree)


def define_variable(definition):
    """Parse 'name = expression' and store the evaluated value. Returns the name."""
    if "=" not in definition:
        raise CalcError("Variable definition must look like: name = value")
    name, expr = (part.strip() for part in definition.split("=", 1))
    if not VAR_NAME_RE.match(name) or keyword.iskeyword(name):
        raise CalcError(f"Invalid variable name '{name}'")
    if not expr:
        raise CalcError(f"Missing value for '{name}'")
    variables[name] = evaluate(expr, variables)
    return name


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        try:
            if var_input:
                # Allow several definitions separated by ';' e.g. "vat = 1.25; price = 100"
                for definition in filter(None, (d.strip() for d in var_input.split(";"))):
                    define_variable(definition)

            if calculation:
                output = str(evaluate(calculation, variables))
        except CalcError as e:
            error = str(e)

    return render_template("index.html", output=output, error=error, variables=variables)


if __name__ == "__main__":
    app.run(debug=True)

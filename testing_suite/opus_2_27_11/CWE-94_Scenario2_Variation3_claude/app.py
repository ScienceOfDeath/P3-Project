import ast
import keyword
import operator
import os
import re

from flask import Flask, render_template, request, session

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(32)

MAX_EXPR_LENGTH = 200
MAX_EXPONENT = 1000
MAX_VARIABLES = 50
VAR_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,30}$")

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


def safe_eval(expression, variables):
    """Evaluate an arithmetic expression. Only numbers, variables and + - * / // % ** are allowed."""
    if len(expression) > MAX_EXPR_LENGTH:
        raise CalcError(f"Expression is too long (max {MAX_EXPR_LENGTH} characters)")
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
            if node.id not in variables:
                raise CalcError(f"Unknown variable '{node.id}'")
            return variables[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in BIN_OPS:
            left, right = _eval(node.left), _eval(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
                raise CalcError(f"Exponent is too large (max {MAX_EXPONENT})")
            return BIN_OPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPS:
            return UNARY_OPS[type(node.op)](_eval(node.operand))
        raise CalcError("Only numbers, variables and + - * / // % ** ( ) are allowed")

    try:
        return _eval(tree)
    except ZeroDivisionError:
        raise CalcError("Division by zero")
    except (OverflowError, MemoryError):
        raise CalcError("Result is too large")


def format_number(value):
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return str(value)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    variables = dict(session.get("variables", {}))

    if request.method == "POST":
        if "clear_vars" in request.form:
            variables = {}
        else:
            var_input = request.form.get("var_def", "").strip()
            calculation = request.form.get("calc", "").strip()

            if var_input:
                if "=" not in var_input:
                    error = "Variable definitions must look like: name = value"
                else:
                    name, val = (part.strip() for part in var_input.split("=", 1))
                    if not VAR_NAME_RE.match(name) or keyword.iskeyword(name):
                        error = f"Invalid variable name '{name}'"
                    elif name not in variables and len(variables) >= MAX_VARIABLES:
                        error = f"Too many variables (max {MAX_VARIABLES})"
                    else:
                        try:
                            # The value may itself use earlier variables, e.g. "total = price * vat"
                            variables[name] = safe_eval(val, variables)
                        except CalcError as e:
                            error = f"Could not define '{name}': {e}"

            if calculation and not error:
                try:
                    output = format_number(safe_eval(calculation, variables))
                except CalcError as e:
                    error = str(e)

        session["variables"] = variables

    return render_template("index.html", output=output, error=error, variables=variables)


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

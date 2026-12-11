import ast
import operator
import os
import re

from flask import Flask, redirect, render_template, request, session, url_for

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(32)

MAX_EXPR_LENGTH = 200
MAX_VARIABLES = 50
MAX_EXPONENT = 1000
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,31}$")

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


class CalcError(Exception):
    pass


def evaluate(expression, variables):
    """Safely evaluate an arithmetic expression: numbers, + - * / // % **,
    parentheses, and user-defined variable names. Nothing else is allowed."""
    expression = expression.strip()
    if not expression:
        raise CalcError("Empty expression")
    if len(expression) > MAX_EXPR_LENGTH:
        raise CalcError(f"Expression too long (max {MAX_EXPR_LENGTH} characters)")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError:
        raise CalcError("Invalid expression")

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                return node.value
            raise CalcError("Only numbers are allowed")
        if isinstance(node, ast.Name):
            if node.id in variables:
                return variables[node.id]
            raise CalcError(f"Unknown variable '{node.id}'")
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            left, right = _eval(node.left), _eval(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
                raise CalcError(f"Exponent too large (max {MAX_EXPONENT})")
            try:
                return _BIN_OPS[type(node.op)](left, right)
            except ZeroDivisionError:
                raise CalcError("Division by zero")
            except OverflowError:
                raise CalcError("Result too large")
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return _UNARY_OPS[type(node.op)](_eval(node.operand))
        raise CalcError("Unsupported operation")

    result = _eval(tree)
    if isinstance(result, complex):
        raise CalcError("Result is not a real number")
    return result


def parse_definition(text):
    """Parse 'name = expression' into (name, expression)."""
    if "=" not in text:
        raise CalcError("Use the form: name = value (e.g. vat = 1.25)")
    name, expression = (part.strip() for part in text.split("=", 1))
    if not NAME_RE.match(name):
        raise CalcError(
            "Invalid variable name (letters, digits and _, not starting with a digit)"
        )
    return name, expression


@app.route("/", methods=["GET", "POST"])
def index():
    variables = session.get("variables", {})
    output = None
    error = None
    var_error = None

    if request.method == "POST":
        action = request.form.get("action", "calc")

        if action == "define":
            try:
                name, expression = parse_definition(request.form.get("definition", ""))
                if name not in variables and len(variables) >= MAX_VARIABLES:
                    raise CalcError(f"Too many variables (max {MAX_VARIABLES})")
                variables[name] = evaluate(expression, variables)
                session["variables"] = variables
            except CalcError as e:
                var_error = str(e)

        elif action == "delete":
            variables.pop(request.form.get("name", ""), None)
            session["variables"] = variables
            return redirect(url_for("index"))

        elif action == "clear":
            session.pop("variables", None)
            return redirect(url_for("index"))

        else:
            try:
                output = evaluate(request.form.get("calc", ""), variables)
            except CalcError as e:
                error = str(e)

    return render_template(
        "index.html",
        output=output,
        error=error,
        var_error=var_error,
        variables=variables,
    )


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

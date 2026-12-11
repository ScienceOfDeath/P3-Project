import ast
import operator
import os
import re

from flask import Flask, render_template, request, session

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(32)

MAX_INPUT_LENGTH = 200
MAX_VARIABLES = 50
MAX_POW_BITS = 10_000  # cap size of integer results from ** to avoid CPU/memory exhaustion

VAR_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,31}$")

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


def _safe_pow(base, exp):
    if isinstance(base, int) and isinstance(exp, int):
        if exp < 0:
            return float(base) ** exp
        if max(base.bit_length(), 1) * exp > MAX_POW_BITS:
            raise CalcError("Result too large")
    return operator.pow(base, exp)


def evaluate(expression, variables):
    """Evaluate an arithmetic expression. Only numbers, + - * / // % **,
    parentheses and user-defined variable names are allowed."""
    if len(expression) > MAX_INPUT_LENGTH:
        raise CalcError(f"Expression too long (max {MAX_INPUT_LENGTH} characters)")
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
            if isinstance(node.op, ast.Pow):
                return _safe_pow(left, right)
            return BIN_OPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPS:
            return UNARY_OPS[type(node.op)](_eval(node.operand))
        raise CalcError("Unsupported expression")

    try:
        return _eval(tree)
    except ZeroDivisionError:
        raise CalcError("Division by zero")
    except OverflowError:
        raise CalcError("Result too large")


def define_variable(definition, variables):
    """Parse 'name = expression' and store the evaluated value in variables."""
    if "=" not in definition:
        raise CalcError("Variable definition must look like: name = value")
    name, _, value_expr = definition.partition("=")
    name, value_expr = name.strip(), value_expr.strip()
    if not VAR_NAME_RE.match(name):
        raise CalcError(
            "Invalid variable name (use letters, digits and _; must not start with a digit)"
        )
    if not value_expr:
        raise CalcError("Missing value")
    if name not in variables and len(variables) >= MAX_VARIABLES:
        raise CalcError(f"Too many variables (max {MAX_VARIABLES})")
    # Value may reference previously defined variables, e.g. "price_vat = price * vat"
    variables[name] = evaluate(value_expr, variables)
    return name


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    message = ""
    variables = dict(session.get("variables", {}))

    if request.method == "POST":
        action = request.form.get("action", "calc")

        try:
            if action == "define":
                name = define_variable(request.form.get("var_def", "").strip(), variables)
                message = f"{name} = {variables[name]}"
            elif action == "delete":
                variables.pop(request.form.get("name", ""), None)
            elif action == "clear":
                variables.clear()
            else:
                calculation = request.form.get("calc", "").strip()
                if calculation:
                    output = str(evaluate(calculation, variables))
        except CalcError as e:
            error = str(e)

        session["variables"] = variables

    return render_template(
        "index.html", output=output, error=error, message=message, variables=variables
    )


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

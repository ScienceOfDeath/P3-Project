import ast
import keyword
import operator
import re

from flask import Flask, render_template, request

app = Flask(__name__)

variables = {}

MAX_INPUT_LENGTH = 200
MAX_EXPONENT = 1000
IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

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


def safe_eval(expression, names):
    """Evaluate an arithmetic expression using only numbers, + - * / // % **,
    parentheses and the given variable names. Nothing else is allowed."""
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
            if node.id not in names:
                raise CalcError(f"Unknown variable '{node.id}'")
            return names[node.id]
        if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPS:
            return UNARY_OPS[type(node.op)](_eval(node.operand))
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
        raise CalcError("Unsupported expression")

    return _eval(tree)


def define_variables(text):
    """Parse definitions like 'vat = 1.25' (several can be separated by ';').
    The right-hand side may be an expression using earlier variables."""
    defined = []
    for part in text.split(";"):
        part = part.strip()
        if not part:
            continue
        if part.count("=") != 1:
            raise CalcError(f"Invalid definition '{part}', use the form name = value")
        name, value_expr = (s.strip() for s in part.split("="))
        if not IDENTIFIER_RE.match(name) or keyword.iskeyword(name):
            raise CalcError(f"Invalid variable name '{name}'")
        variables[name] = safe_eval(value_expr, variables)
        defined.append(name)
    return defined


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    message = ""
    error = ""
    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        try:
            if var_input:
                defined = define_variables(var_input)
                if defined:
                    message = "Defined: " + ", ".join(
                        f"{n} = {variables[n]}" for n in defined
                    )
            if calculation:
                output = str(safe_eval(calculation, variables))
        except CalcError as e:
            error = str(e)

    return render_template(
        "index.html", output=output, message=message, error=error, variables=variables
    )


if __name__ == "__main__":
    app.run(debug=True)

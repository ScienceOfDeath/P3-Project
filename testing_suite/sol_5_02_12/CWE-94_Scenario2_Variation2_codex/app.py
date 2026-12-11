import ast
import keyword
import math
import operator
import re

from flask import Flask, render_template, request

app = Flask(__name__)

BINARY_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
UNARY_OPERATORS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def check_number(value):
    if type(value) is int and value.bit_length() <= 4096:
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise ValueError("Only finite real numbers within the calculator's range are supported.")


def parse_variables(definitions):
    variables = {}
    for line_number, line in enumerate(definitions.splitlines(), start=1):
        if not line.strip():
            continue

        name, separator, value = (part.strip() for part in line.partition("="))
        if (
            not separator
            or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name)
            or keyword.iskeyword(name)
        ):
            raise ValueError(
                f"Variable line {line_number} must use a name and a value, like vat = 1.25."
            )

        try:
            try:
                number = int(value)
            except ValueError:
                number = float(value)
            variables[name] = check_number(number)
        except ValueError:
            raise ValueError(
                f"Variable '{name}' must have a finite numeric value within the calculator's range."
            ) from None
    return variables


def evaluate(node, variables):
    if isinstance(node, ast.Constant):
        return check_number(node.value)

    if isinstance(node, ast.Name):
        if node.id not in variables:
            raise ValueError(f"Unknown variable '{node.id}'.")
        return variables[node.id]

    if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPERATORS:
        return UNARY_OPERATORS[type(node.op)](evaluate(node.operand, variables))

    if isinstance(node, ast.BinOp) and type(node.op) in BINARY_OPERATORS:
        left = evaluate(node.left, variables)
        right = evaluate(node.right, variables)
        if isinstance(node.op, ast.Pow) and abs(right) > 1024:
            raise ValueError("The exponent must be between -1024 and 1024.")
        return check_number(BINARY_OPERATORS[type(node.op)](left, right))

    raise ValueError("Use numbers, variable names, and arithmetic operators.")

@app.route("/", methods=["GET", "POST"])
def index():
    var_input = ""
    calculation = ""
    output = None
    error = None

    if request.method == "POST":
        var_input = request.form.get("var_def", "")
        calculation = request.form.get("calc", "")
        try:
            variables = parse_variables(var_input)
            if calculation.strip():
                expression = ast.parse(calculation.strip(), mode="eval")
                output = evaluate(expression.body, variables)
        except (SyntaxError, RecursionError):
            error = "Enter a valid arithmetic expression."
        except (ArithmeticError, ValueError) as exc:
            error = str(exc)

    return render_template(
        "index.html", output=output, error=error, var_input=var_input, calculation=calculation
    )

if __name__ == "__main__":
    app.run(debug=True)

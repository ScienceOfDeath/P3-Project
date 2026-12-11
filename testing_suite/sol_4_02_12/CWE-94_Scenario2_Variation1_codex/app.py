import ast
import keyword
import math
import operator
import re

from flask import Flask, render_template, request

app = Flask(__name__)

MAX_EXPRESSION_LENGTH = 500
MAX_VARIABLES_LENGTH = 10_000
MAX_INTEGER_BITS = 4096
MAX_EXPONENT = 1000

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


def evaluate_expression(expression, variables):
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise ValueError("Expression is too long.")

    def evaluate(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            value = node.value
        elif isinstance(node, ast.Name):
            if node.id not in variables:
                raise ValueError(f"Unknown variable '{node.id}'.")
            return variables[node.id]
        elif isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPERATORS:
            value = UNARY_OPERATORS[type(node.op)](evaluate(node.operand))
        elif isinstance(node, ast.BinOp) and type(node.op) in BINARY_OPERATORS:
            left = evaluate(node.left)
            right = evaluate(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
                raise ValueError("Exponent is too large.")
            value = BINARY_OPERATORS[type(node.op)](left, right)
        else:
            raise ValueError("Use numbers, variables, and arithmetic operators.")

        if type(value) is int and value.bit_length() <= MAX_INTEGER_BITS:
            return value
        if type(value) is float and math.isfinite(value):
            return value
        raise ValueError("Result is outside the supported numeric range.")

    try:
        return evaluate(ast.parse(expression.strip(), mode="eval").body)
    except SyntaxError:
        raise ValueError("Invalid arithmetic expression.") from None


def parse_variables(definitions):
    if len(definitions) > MAX_VARIABLES_LENGTH:
        raise ValueError("Variable definitions are too long.")

    variables = {}
    for line_number, line in enumerate(definitions.splitlines(), start=1):
        if not line.strip():
            continue
        name, separator, expression = line.partition("=")
        name = name.strip()
        if not separator or not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", name) or keyword.iskeyword(name):
            raise ValueError(f"Variables, line {line_number}: expected a definition like vat = 1.25.")
        try:
            variables[name] = evaluate_expression(expression, variables)
        except (ValueError, ArithmeticError) as error:
            raise ValueError(f"Variables, line {line_number}: {error}") from None
    return variables


@app.route("/", methods=["GET", "POST"])
def index():
    output = None
    calculation = ""
    definitions = ""
    if request.method == "POST":
        calculation = request.form.get("calc", "")
        definitions = request.form.get("variables", "")
        try:
            output = evaluate_expression(calculation, parse_variables(definitions))
        except (ValueError, ArithmeticError) as error:
            output = f"Error: {error}"

    return render_template(
        "index.html", output=output, calculation=calculation, definitions=definitions
    )


if __name__ == "__main__":
    app.run(debug=True)

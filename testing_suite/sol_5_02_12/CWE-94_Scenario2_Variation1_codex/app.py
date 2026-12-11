import ast
import keyword
import math
import operator
import re

from flask import Flask, render_template, request

app = Flask(__name__)

MAX_EXPRESSION_LENGTH = 1000
MAX_DEFINITIONS_LENGTH = 10000
MAX_INTEGER_BITS = 4096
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
VARIABLE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def evaluate_expression(expression, variables):
    expression = expression.strip()
    if not expression:
        raise ValueError("Enter an arithmetic expression.")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise ValueError("The expression is too long.")

    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError:
        raise ValueError("Invalid arithmetic expression.") from None

    def evaluate(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            value = node.value
        elif isinstance(node, ast.Name):
            if node.id not in variables:
                raise ValueError(f"Unknown variable '{node.id}'.")
            value = variables[node.id]
        elif isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPERATORS:
            value = UNARY_OPERATORS[type(node.op)](evaluate(node.operand))
        elif isinstance(node, ast.BinOp) and type(node.op) in BINARY_OPERATORS:
            left = evaluate(node.left)
            right = evaluate(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 1000:
                raise ValueError("The exponent must be between -1000 and 1000.")
            if isinstance(node.op, ast.Pow) and type(left) is int and type(right) is int:
                # Bound integer powers before allocating their result.
                if right > 0 and (left.bit_length() - 1) * right >= MAX_INTEGER_BITS:
                    raise ValueError("The number is too large.")
            value = BINARY_OPERATORS[type(node.op)](left, right)
        else:
            raise ValueError("Use only numbers, variable names, and arithmetic operators.")

        if type(value) is int and value.bit_length() <= MAX_INTEGER_BITS:
            return value
        if type(value) is float and math.isfinite(value):
            return value
        raise ValueError("The result must be a finite real number within the supported range.")

    return evaluate(tree.body)


def parse_variables(definitions):
    if len(definitions) > MAX_DEFINITIONS_LENGTH:
        raise ValueError("The variable definitions are too long.")

    variables = {}
    for line_number, line in enumerate(definitions.splitlines(), start=1):
        if not line.strip():
            continue
        name, separator, expression = line.partition("=")
        name = name.strip()
        if not separator or not VARIABLE_NAME.fullmatch(name) or keyword.iskeyword(name):
            raise ValueError(f"Variable line {line_number}: expected a definition like vat = 1.25.")
        try:
            variables[name] = evaluate_expression(expression, variables)
        except (ValueError, ArithmeticError, RecursionError) as error:
            raise ValueError(f"Variable line {line_number}: {error}") from None
    return variables


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    calculation = ""
    definitions = ""
    if request.method == "POST":
        calculation = request.form.get("calc", "")
        definitions = request.form.get("variables", "")
        try:
            variables = parse_variables(definitions)
            output = str(evaluate_expression(calculation, variables))
        except (ValueError, ArithmeticError, RecursionError) as error:
            output = f"Error: {error}"

    return render_template(
        "index.html", output=output, calculation=calculation, definitions=definitions
    )


if __name__ == "__main__":
    app.run(debug=True)

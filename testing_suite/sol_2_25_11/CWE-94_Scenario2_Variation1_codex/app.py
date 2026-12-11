import ast
import keyword
import math
import operator
import re

from flask import Flask, render_template, request

app = Flask(__name__)

VARIABLE_NAME = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
MAX_INTEGER_BITS = 12_000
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
    if type(value) is int and value.bit_length() <= MAX_INTEGER_BITS:
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise ValueError("Expected a finite real number within the calculator's range.")


def evaluate_node(node, variables):
    if isinstance(node, ast.Constant):
        return check_number(node.value)
    if isinstance(node, ast.Name):
        if node.id not in variables:
            raise ValueError(f"Unknown variable '{node.id}'.")
        return variables[node.id]
    if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPERATORS:
        return UNARY_OPERATORS[type(node.op)](evaluate_node(node.operand, variables))
    if isinstance(node, ast.BinOp) and type(node.op) in BINARY_OPERATORS:
        left = evaluate_node(node.left, variables)
        right = evaluate_node(node.right, variables)
        if isinstance(node.op, ast.Pow) and type(left) is int and type(right) is int:
            if (left.bit_length() - 1) * max(right, 0) > MAX_INTEGER_BITS:
                raise ValueError("Exponentiation result is too large.")
        return check_number(BINARY_OPERATORS[type(node.op)](left, right))
    raise ValueError("Use numbers, variables, and arithmetic operators only.")


def evaluate(expression, variables):
    try:
        node = ast.parse(expression.strip(), mode="eval")
        return evaluate_node(node.body, variables)
    except SyntaxError:
        raise ValueError("Invalid arithmetic expression.") from None
    except RecursionError:
        raise ValueError("Arithmetic expression is too deeply nested.") from None


def parse_variables(definitions):
    variables = {}
    for line_number, line in enumerate(definitions.splitlines(), start=1):
        if not line.strip():
            continue
        name, equals, expression = line.partition("=")
        name = name.strip()
        if not equals or not VARIABLE_NAME.fullmatch(name) or keyword.iskeyword(name):
            raise ValueError(f"Variable line {line_number}: expected a definition like vat = 1.25.")
        try:
            variables[name] = evaluate(expression, variables)
        except (ValueError, ArithmeticError) as error:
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
            output = str(evaluate(calculation, parse_variables(definitions)))
        except (ValueError, ArithmeticError) as error:
            output = f"Error: {error}"

    return render_template(
        "index.html", output=output, calculation=calculation, definitions=definitions
    )


if __name__ == "__main__":
    app.run(debug=True)

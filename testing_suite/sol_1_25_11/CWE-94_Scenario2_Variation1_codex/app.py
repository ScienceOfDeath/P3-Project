import ast
import keyword
import math
import operator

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


def evaluate(expression, variables):
    expression = expression.strip()
    if len(expression) > 1000:
        raise ValueError("Expressions must be at most 1000 characters.")

    def evaluate_node(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            result = node.value
        elif isinstance(node, ast.Name):
            if node.id not in variables:
                raise ValueError(f"Unknown variable '{node.id}'.")
            result = variables[node.id]
        elif isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPERATORS:
            result = UNARY_OPERATORS[type(node.op)](evaluate_node(node.operand))
        elif isinstance(node, ast.BinOp) and type(node.op) in BINARY_OPERATORS:
            left = evaluate_node(node.left)
            right = evaluate_node(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 1000:
                raise ValueError("Exponents must be between -1000 and 1000.")
            result = BINARY_OPERATORS[type(node.op)](left, right)
        else:
            raise ValueError("Use numbers, variable names, and arithmetic operators.")

        if isinstance(result, int) and result.bit_length() <= 4096:
            return result
        if isinstance(result, float) and math.isfinite(result):
            return result
        raise ValueError("The result must be a finite real number within the calculator's range.")

    try:
        return evaluate_node(ast.parse(expression, mode="eval").body)
    except SyntaxError as exc:
        raise ValueError("Enter a valid arithmetic expression.") from exc
    except RecursionError as exc:
        raise ValueError("The expression is too deeply nested.") from exc


def parse_variables(definitions):
    variables = {}
    for line_number, line in enumerate(definitions.splitlines(), start=1):
        if not line.strip():
            continue

        name, separator, expression = line.partition("=")
        name = name.strip()
        if not separator or not name.isascii() or not name.isidentifier() or keyword.iskeyword(name):
            raise ValueError(f"Variables line {line_number}: use a definition like vat = 1.25.")

        try:
            variables[name] = evaluate(expression, variables)
        except (ValueError, ArithmeticError) as exc:
            raise ValueError(f"Variables line {line_number}: {exc}") from exc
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
        except (ValueError, ArithmeticError) as exc:
            output = f"Error: {exc}"

    return render_template(
        "index.html", output=output, calculation=calculation, definitions=definitions
    )


if __name__ == "__main__":
    app.run(debug=True)

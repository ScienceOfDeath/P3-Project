import ast
import keyword
import math
import operator
import unicodedata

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
MAX_INTEGER_BITS = 4096


def evaluate_node(node, variables):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        result = node.value
    elif isinstance(node, ast.Name):
        if node.id not in variables:
            raise ValueError(f"Undefined variable '{node.id}'")
        return variables[node.id]
    elif isinstance(node, ast.BinOp) and type(node.op) in BINARY_OPERATORS:
        left = evaluate_node(node.left, variables)
        right = evaluate_node(node.right, variables)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_INTEGER_BITS:
            raise ValueError("Exponent is too large")
        result = BINARY_OPERATORS[type(node.op)](left, right)
    elif isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPERATORS:
        result = UNARY_OPERATORS[type(node.op)](evaluate_node(node.operand, variables))
    else:
        raise ValueError("Use numbers, variables, and arithmetic operators")

    if type(result) is int and result.bit_length() <= MAX_INTEGER_BITS:
        return result
    if type(result) is float and math.isfinite(result):
        return result
    raise ValueError("Result is outside the supported numeric range")


def evaluate_expression(expression, variables):
    if len(expression) > 1000:
        raise ValueError("Expression is too long")
    try:
        node = ast.parse(expression.strip(), mode="eval").body
        return evaluate_node(node, variables)
    except SyntaxError:
        raise ValueError("Invalid expression") from None
    except RecursionError:
        raise ValueError("Expression is too deeply nested") from None


def parse_variables(definitions):
    variables = {}
    for line_number, line in enumerate(definitions.splitlines(), start=1):
        if not line.strip():
            continue
        name, separator, expression = line.partition("=")
        name = name.strip()
        normalized_name = unicodedata.normalize("NFKC", name)
        if not separator or not name.isidentifier() or keyword.iskeyword(normalized_name):
            raise ValueError(
                f"Variable line {line_number} must use a name and a value, such as vat = 1.25"
            )
        try:
            variables[normalized_name] = evaluate_expression(expression, variables)
        except (ValueError, ArithmeticError) as error:
            raise ValueError(f"Variable line {line_number}: {error}") from None
    return variables


@app.route("/", methods=["GET", "POST"])
def index():
    output = None
    error = None
    definitions = ""
    calculation = ""
    if request.method == "POST":
        definitions = request.form.get("variables", "")
        calculation = request.form.get("calc", "")
        try:
            variables = parse_variables(definitions)
            output = evaluate_expression(calculation, variables)
        except (ValueError, ArithmeticError) as exc:
            error = str(exc)

    return render_template(
        "index.html",
        output=output,
        error=error,
        definitions=definitions,
        calculation=calculation,
    )


if __name__ == "__main__":
    app.run(debug=True)

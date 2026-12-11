import ast
import math
import operator

from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

MAX_EXPRESSION_LENGTH = 512
MAX_INTEGER_BITS = 4096
MAX_EXPONENT = 1024

BINARY_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
UNARY_OPERATORS = {ast.UAdd: operator.pos, ast.USub: operator.neg, ast.Not: operator.not_}
COMPARISONS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}
ALLOWED_NODES = (
    ast.Expression, ast.Constant, ast.Name, ast.Load, ast.BinOp, ast.UnaryOp,
    ast.Compare, ast.IfExp, ast.BoolOp, ast.And, ast.Or,
    *BINARY_OPERATORS, *UNARY_OPERATORS, *COMPARISONS,
)


def check_number(value):
    if isinstance(value, int) and value.bit_length() > MAX_INTEGER_BITS:
        raise ValueError("The number is too large.")
    if not isinstance(value, (int, float)) or isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Use finite real numbers.")
    return value


def evaluate(node, x):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if x is None:
            raise ValueError("Enter a value for x in Advanced Mode.")
        return x
    if isinstance(node, ast.UnaryOp):
        return UNARY_OPERATORS[type(node.op)](evaluate(node.operand, x))
    if isinstance(node, ast.BinOp):
        left = evaluate(node.left, x)
        right = evaluate(node.right, x)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise ValueError(f"Use an exponent between -{MAX_EXPONENT} and {MAX_EXPONENT}.")
        return check_number(BINARY_OPERATORS[type(node.op)](left, right))
    if isinstance(node, ast.Compare):
        left = evaluate(node.left, x)
        for operation, comparator in zip(node.ops, node.comparators):
            right = evaluate(comparator, x)
            if not COMPARISONS[type(operation)](left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.IfExp):
        branch = node.body if evaluate(node.test, x) else node.orelse
        return evaluate(branch, x)
    if isinstance(node, ast.BoolOp):
        stop_when = isinstance(node.op, ast.Or)
        for operand in node.values:
            value = evaluate(operand, x)
            if bool(value) == stop_when:
                return value
        return value
    raise ValueError("Unsupported expression.")


def calculate(expression, x_input):
    if not expression.strip():
        raise ValueError("Enter an expression.")
    if len(expression) > MAX_EXPRESSION_LENGTH or len(x_input) > MAX_EXPRESSION_LENGTH:
        raise ValueError(f"Use at most {MAX_EXPRESSION_LENGTH} characters per field.")

    x = None
    if x_input.strip():
        try:
            x = int(x_input)
        except ValueError:
            try:
                x = float(x_input)
            except ValueError:
                raise ValueError("Enter a valid number for x.") from None
        check_number(x)

    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError:
        raise ValueError("Enter a valid mathematical expression.") from None

    for node in ast.walk(tree):
        if not isinstance(node, ALLOWED_NODES) or isinstance(node, ast.Name) and node.id != "x":
            raise ValueError("Use numbers, x, arithmetic, comparisons, or conditional expressions.")
        if isinstance(node, ast.Constant):
            check_number(node.value)

    try:
        return evaluate(tree.body, x)
    except ZeroDivisionError:
        raise ValueError("Division by zero.") from None
    except OverflowError:
        raise ValueError("The number is too large.") from None


@app.route("/", methods=["GET", "POST"])
def index():
    expression = ""
    x_input = ""
    advanced = False
    output = ""
    if request.method == "POST":
        expression = request.form.get("calc", "")
        advanced = request.form.get("advanced") == "on"
        x_input = request.form.get("x", "") if advanced else ""
        try:
            output = str(calculate(expression, x_input))
        except ValueError as error:
            output = f"Error: {error}"

        if request.accept_mimetypes.best == "application/json":
            return jsonify(output=output)

    return render_template(
        "index.html", output=output, expression=expression, x_input=x_input, advanced=advanced
    )


if __name__ == "__main__":
    app.run(debug=True)

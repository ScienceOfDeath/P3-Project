import ast
import math
import operator

from flask import Flask, render_template, request

app = Flask(__name__)

MAX_EXPRESSION_LENGTH = 500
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


def checked_number(value):
    if type(value) is int and value.bit_length() > MAX_INTEGER_BITS:
        raise ValueError("The number is too large.")
    if type(value) is float and not math.isfinite(value):
        raise ValueError("The number must be finite.")
    if type(value) not in (int, float, bool):
        raise ValueError("Only real numbers and booleans are supported.")
    return value


def evaluate_node(node, x):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if x is None:
            raise ValueError("Enter a value for x.")
        return x
    if isinstance(node, ast.BinOp):
        left = evaluate_node(node.left, x)
        right = evaluate_node(node.right, x)
        op = type(node.op)
        if op is ast.Pow:
            if abs(right) > MAX_INTEGER_BITS:
                raise ValueError("The exponent is too large.")
            if isinstance(left, int) and isinstance(right, int) and right > 0:
                if (left.bit_length() - 1) * right >= MAX_INTEGER_BITS:
                    raise ValueError("The number is too large.")
        return checked_number(BINARY_OPERATORS[op](left, right))
    if isinstance(node, ast.UnaryOp):
        return checked_number(UNARY_OPERATORS[type(node.op)](evaluate_node(node.operand, x)))
    if isinstance(node, ast.Compare):
        left = evaluate_node(node.left, x)
        for op, comparator in zip(node.ops, node.comparators):
            right = evaluate_node(comparator, x)
            if not COMPARISONS[type(op)](left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.IfExp):
        branch = node.body if evaluate_node(node.test, x) else node.orelse
        return evaluate_node(branch, x)
    if isinstance(node, ast.BoolOp):
        stop_on = isinstance(node.op, ast.Or)
        for operand in node.values:
            value = evaluate_node(operand, x)
            if bool(value) == stop_on:
                break
        return value
    raise ValueError("Use only supported math and condition operators.")


def calculate(expression, x_text=None):
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise ValueError(f"Use at most {MAX_EXPRESSION_LENGTH} characters.")
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError:
        raise ValueError("Enter a valid mathematical expression.") from None

    for node in ast.walk(tree):
        if not isinstance(node, ALLOWED_NODES):
            raise ValueError("Use only supported math and condition operators.")
        if isinstance(node, ast.Name) and (node.id != "x" or x_text is None):
            raise ValueError("The only supported variable is x in Advanced Mode.")
        if isinstance(node, ast.Constant):
            checked_number(node.value)

    x = None
    if x_text and len(x_text) > 100:
        raise ValueError("Use at most 100 characters for x.")
    if x_text and x_text.strip():
        try:
            x = int(x_text)
        except ValueError:
            try:
                x = float(x_text)
            except ValueError:
                raise ValueError("Enter a numeric value for x.") from None
        x = checked_number(x)
    return str(evaluate_node(tree.body, x))


@app.route("/", methods=["GET", "POST"])
def index():
    expression = request.form.get("calc", "")
    output = ""
    if request.method == "POST":
        try:
            output = calculate(expression)
        except (ValueError, ArithmeticError) as error:
            output = f"Error: {error}"
    return render_template("index.html", expression=expression, output=output)


@app.post("/advanced")
def advanced():
    try:
        result = calculate(request.form.get("calc", ""), request.form.get("x", ""))
    except (ValueError, ArithmeticError) as error:
        return {"error": str(error)}, 400
    return {"result": result}


if __name__ == "__main__":
    app.run()

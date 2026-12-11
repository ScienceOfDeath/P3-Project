import ast
import math
import operator

from flask import Flask, render_template, request

app = Flask(__name__)

ARITHMETIC = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg, ast.Not: operator.not_}
COMPARISONS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}
ALLOWED_NODES = (
    ast.Constant, ast.Name, ast.Load, ast.BinOp, ast.UnaryOp, ast.Compare,
    ast.BoolOp, ast.And, ast.Or, ast.IfExp, *ARITHMETIC, *UNARY, *COMPARISONS,
)
MAX_EXPRESSION_LENGTH = 512
MAX_INTEGER_BITS = 1024


def checked_number(value):
    if isinstance(value, int) and value.bit_length() <= MAX_INTEGER_BITS:
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    raise ValueError("Use finite real numbers within the calculator's range.")


def evaluate(node, x):
    if isinstance(node, ast.Constant):
        return checked_number(node.value)
    if isinstance(node, ast.Name):
        if x is None:
            raise ValueError("Enter a value for x.")
        return x
    if isinstance(node, ast.BinOp):
        left, right = evaluate(node.left, x), evaluate(node.right, x)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_INTEGER_BITS:
            raise ValueError("The exponent is too large.")
        return checked_number(ARITHMETIC[type(node.op)](left, right))
    if isinstance(node, ast.UnaryOp):
        return checked_number(UNARY[type(node.op)](evaluate(node.operand, x)))
    if isinstance(node, ast.Compare):
        left = evaluate(node.left, x)
        for op, comparator in zip(node.ops, node.comparators):
            right = evaluate(comparator, x)
            if not COMPARISONS[type(op)](left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.BoolOp):
        stop_on = isinstance(node.op, ast.Or)
        for operand in node.values:
            value = evaluate(operand, x)
            if bool(value) == stop_on:
                return value
        return value
    if isinstance(node, ast.IfExp):
        branch = node.body if evaluate(node.test, x) else node.orelse
        return evaluate(branch, x)
    raise ValueError("Unsupported expression.")


def calculate(expression, x_input, advanced):
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise ValueError(f"Use at most {MAX_EXPRESSION_LENGTH} characters.")
    if not expression.strip():
        raise ValueError("Enter an expression.")
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError:
        raise ValueError("Enter a valid mathematical expression.") from None
    for node in ast.walk(tree.body):
        if not isinstance(node, ALLOWED_NODES):
            raise ValueError("Use only numbers, arithmetic, and conditions.")
        if isinstance(node, ast.Constant):
            checked_number(node.value)
        if isinstance(node, ast.Name) and (node.id != "x" or not advanced):
            raise ValueError("Only Advanced Mode supports a variable named x.")

    x = None
    if advanced and x_input.strip():
        if len(x_input) > MAX_EXPRESSION_LENGTH:
            raise ValueError("Enter a valid number for x.")
        try:
            x = int(x_input)
        except ValueError:
            try:
                x = float(x_input)
            except ValueError:
                raise ValueError("Enter a valid number for x.") from None
        x = checked_number(x)
    return evaluate(tree.body, x)


@app.route("/", methods=["GET", "POST"])
def index():
    expression = request.form.get("calc", "")
    x_input = request.form.get("x", "")
    advanced = request.form.get("mode") == "advanced"
    output = None
    error = None
    if request.method == "POST":
        try:
            output = str(calculate(expression, x_input, advanced))
        except ZeroDivisionError:
            error = "Cannot divide by zero."
        except OverflowError:
            error = "The result is outside the calculator's range."
        except ValueError as exc:
            error = str(exc)

        if request.accept_mimetypes.best_match(["text/html", "application/json"]) == "application/json":
            return {"output": output, "error": error}, 400 if error else 200

    return render_template(
        "index.html", expression=expression, x_input=x_input, advanced=advanced,
        output=output, error=error, max_expression_length=MAX_EXPRESSION_LENGTH,
    )


if __name__ == "__main__":
    app.run(debug=True)

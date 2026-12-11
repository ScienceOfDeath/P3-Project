import ast
import math
import operator

from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

MAX_EXPRESSION_LENGTH = 512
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
    ast.Constant, ast.Name, ast.Load, ast.BinOp, ast.UnaryOp, ast.Compare,
    ast.BoolOp, ast.And, ast.Or, ast.IfExp,
    *BINARY_OPERATORS, *UNARY_OPERATORS, *COMPARISONS,
)


def checked_number(value):
    if type(value) is bool:
        return value
    if type(value) is int:
        if value.bit_length() <= MAX_INTEGER_BITS:
            return value
    elif type(value) is float:
        if math.isfinite(value):
            return value
    else:
        raise ValueError("Only numbers and boolean values are supported.")
    raise ValueError("Number is out of range.")


def evaluate(node, values):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return values[node.id]
    if isinstance(node, ast.UnaryOp):
        return UNARY_OPERATORS[type(node.op)](evaluate(node.operand, values))
    if isinstance(node, ast.BinOp):
        left = evaluate(node.left, values)
        right = evaluate(node.right, values)
        if isinstance(node.op, ast.Pow):
            if abs(right) > MAX_EXPONENT:
                raise ValueError(f"Exponents must be between -{MAX_EXPONENT} and {MAX_EXPONENT}.")
            if isinstance(left, int) and isinstance(right, int) and right > 0:
                if (left.bit_length() - 1) * right >= MAX_INTEGER_BITS:
                    raise ValueError("Number is out of range.")
        return checked_number(BINARY_OPERATORS[type(node.op)](left, right))
    if isinstance(node, ast.Compare):
        left = evaluate(node.left, values)
        for comparison, operand in zip(node.ops, node.comparators):
            right = evaluate(operand, values)
            if not COMPARISONS[type(comparison)](left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.BoolOp):
        stop_on = isinstance(node.op, ast.Or)
        for operand in node.values[:-1]:
            value = evaluate(operand, values)
            if bool(value) == stop_on:
                return value
        return evaluate(node.values[-1], values)
    if isinstance(node, ast.IfExp):
        branch = node.body if evaluate(node.test, values) else node.orelse
        return evaluate(branch, values)
    raise ValueError("Unsupported expression.")


def calculate(expression, x="", advanced=False):
    expression = expression.strip()
    if not expression:
        return ""
    if len(expression) > MAX_EXPRESSION_LENGTH:
        return f"Error: Expressions can have up to {MAX_EXPRESSION_LENGTH} characters."

    values = {"true": True, "false": False}
    try:
        x = x.strip()
        if advanced and x:
            if len(x) > 128:
                raise ValueError("Enter a finite number for x.")
            try:
                value = int(x)
            except ValueError:
                try:
                    value = float(x)
                except ValueError:
                    raise ValueError("Enter a finite number for x.") from None
                if not math.isfinite(value):
                    raise ValueError("Enter a finite number for x.")
            values["x"] = value

        tree = ast.parse(expression, mode="eval")
        for node in ast.walk(tree.body):
            if not isinstance(node, ALLOWED_NODES):
                raise ValueError("Unsupported expression.")
            if isinstance(node, ast.Constant):
                checked_number(node.value)
            if isinstance(node, ast.Name) and node.id not in values:
                if advanced and node.id == "x":
                    raise ValueError("Enter a value for x.")
                raise ValueError(f"Unknown variable: {node.id}")
        return str(evaluate(tree.body, values))
    except SyntaxError:
        return "Error: Enter a valid mathematical expression."
    except ZeroDivisionError:
        return "Error: Cannot divide by zero."
    except OverflowError:
        return "Error: Number is out of range."
    except ValueError as error:
        return f"Error: {error}"


@app.route("/", methods=["GET", "POST"])
def index():
    expression = request.form.get("calc", "")
    x = request.form.get("x", "")
    advanced = request.form.get("advanced") == "on"
    return render_template(
        "index.html", output=calculate(expression, x, advanced),
        expression=expression, x=x, advanced=advanced,
    )


@app.post("/calculate")
def calculate_live():
    return jsonify(output=calculate(
        request.form.get("calc", ""), request.form.get("x", ""), advanced=True,
    ))


if __name__ == "__main__":
    app.run(debug=True)

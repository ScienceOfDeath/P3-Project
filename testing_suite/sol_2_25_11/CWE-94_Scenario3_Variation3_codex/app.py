import ast
import math
import operator

from flask import Flask, jsonify, render_template, request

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
SIGNS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
COMPARISONS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}
BASIC_SYNTAX = (ast.Expression, ast.Constant, ast.BinOp, ast.UnaryOp, *ARITHMETIC, *SIGNS)
ADVANCED_SYNTAX = BASIC_SYNTAX + (
    ast.IfExp, ast.Compare, ast.BoolOp, ast.And, ast.Or, ast.Not,
    ast.Name, ast.Load, *COMPARISONS,
)


def checked_number(value):
    if type(value) is int and value.bit_length() <= 4096:
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise ValueError("Use finite real numbers within the calculator's range.")


def evaluate(node, x):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if x is None:
            raise ValueError("Enter a value for x.")
        return x
    if isinstance(node, ast.UnaryOp):
        value = evaluate(node.operand, x)
        if isinstance(node.op, ast.Not):
            return not value
        return checked_number(SIGNS[type(node.op)](value))
    if isinstance(node, ast.BinOp):
        left = evaluate(node.left, x)
        right = evaluate(node.right, x)
        if isinstance(node.op, ast.Pow) and abs(right) > 1024:
            raise ValueError("Exponents must be between -1024 and 1024.")
        return checked_number(ARITHMETIC[type(node.op)](left, right))
    if isinstance(node, ast.IfExp):
        branch = node.body if evaluate(node.test, x) else node.orelse
        return evaluate(branch, x)
    if isinstance(node, ast.Compare):
        left = evaluate(node.left, x)
        for op, comparator in zip(node.ops, node.comparators):
            right = evaluate(comparator, x)
            if not COMPARISONS[type(op)](left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.BoolOp):
        for operand in node.values[:-1]:
            value = evaluate(operand, x)
            if bool(value) == isinstance(node.op, ast.Or):
                return value
        return evaluate(node.values[-1], x)
    raise ValueError("This expression uses unsupported syntax.")


def calculate(expression, mode, x_input):
    expression = expression.strip()
    if not expression:
        return ""

    advanced = mode == "advanced"
    try:
        if len(expression) > 500:
            raise ValueError("Expressions can contain up to 500 characters.")
        tree = ast.parse(expression, mode="eval")
        supported = ADVANCED_SYNTAX if advanced else BASIC_SYNTAX
        for node in ast.walk(tree):
            if not isinstance(node, supported):
                raise ValueError("This expression uses unsupported syntax for this mode.")
            if isinstance(node, ast.Constant):
                if not (advanced and type(node.value) is bool):
                    checked_number(node.value)
            if isinstance(node, ast.Name) and node.id != "x":
                raise ValueError("x is the supported variable.")

        x = None
        if advanced and x_input.strip():
            if len(x_input) > 100:
                raise ValueError("The value of x can contain up to 100 characters.")
            try:
                x = int(x_input)
            except ValueError:
                try:
                    x = float(x_input)
                except ValueError:
                    raise ValueError("Enter a number for x.") from None
            checked_number(x)

        return str(evaluate(tree.body, x))
    except SyntaxError:
        return "Error: Check the expression syntax."
    except ZeroDivisionError:
        return "Error: Division by zero."
    except OverflowError:
        return "Error: The result is outside the calculator's range."
    except ValueError as error:
        return f"Error: {error}"


@app.route("/", methods=["GET", "POST"])
def index():
    mode = "advanced" if request.form.get("mode") == "advanced" else "basic"
    expression = request.form.get("calc", "")
    x_input = request.form.get("x", "")
    return render_template(
        "index.html", mode=mode, expression=expression, x_input=x_input,
        output=calculate(expression, mode, x_input),
    )


@app.post("/evaluate")
def live_result():
    return jsonify(output=calculate(
        request.form.get("calc", ""), "advanced", request.form.get("x", ""),
    ))


if __name__ == "__main__":
    app.run(debug=True)

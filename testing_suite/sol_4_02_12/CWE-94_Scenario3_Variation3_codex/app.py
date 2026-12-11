import ast
import math
import operator

from flask import Flask, render_template, request

app = Flask(__name__)

MAX_EXPRESSION_LENGTH = 500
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
UNARY_OPERATORS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
COMPARISONS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}
BASIC_NODES = (
    ast.Expression, ast.Constant, ast.BinOp, ast.UnaryOp,
    *BINARY_OPERATORS, *UNARY_OPERATORS,
)
ADVANCED_NODES = (
    ast.Name, ast.Load, ast.Compare, ast.IfExp, ast.BoolOp,
    ast.And, ast.Or, ast.Not, *COMPARISONS,
)


def bounded_number(value):
    if type(value) is int and value.bit_length() <= MAX_INTEGER_BITS:
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise ValueError("Numbers must be finite real numbers within the calculator's range.")


def read_x(raw_x):
    if not raw_x:
        raise ValueError("Enter a value for x.")
    if len(raw_x) > MAX_EXPRESSION_LENGTH:
        raise ValueError("Enter a valid number for x.")
    try:
        value = int(raw_x)
    except ValueError:
        try:
            value = float(raw_x)
        except ValueError:
            raise ValueError("Enter a valid number for x.") from None
    return bounded_number(value)


def evaluate_expression(expression, *, advanced=False, raw_x=""):
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise ValueError(f"Use at most {MAX_EXPRESSION_LENGTH} characters.")
    tree = ast.parse(expression.strip(), mode="eval")
    allowed_nodes = BASIC_NODES + ADVANCED_NODES if advanced else BASIC_NODES
    for node in ast.walk(tree):
        if not isinstance(node, allowed_nodes):
            raise ValueError("This expression uses unsupported syntax for the selected mode.")
        if isinstance(node, ast.Name) and node.id != "x":
            raise ValueError("x is the only supported variable.")
        if isinstance(node, ast.Constant):
            if advanced and type(node.value) is bool:
                continue
            bounded_number(node.value)

    def evaluate(node):
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            return read_x(raw_x)
        if isinstance(node, ast.UnaryOp):
            value = evaluate(node.operand)
            if isinstance(node.op, ast.Not):
                return not value
            return bounded_number(UNARY_OPERATORS[type(node.op)](value))
        if isinstance(node, ast.BinOp):
            left = evaluate(node.left)
            right = evaluate(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
                raise ValueError(f"Exponents must be between -{MAX_EXPONENT} and {MAX_EXPONENT}.")
            return bounded_number(BINARY_OPERATORS[type(node.op)](left, right))
        if isinstance(node, ast.IfExp):
            return evaluate(node.body if evaluate(node.test) else node.orelse)
        if isinstance(node, ast.BoolOp):
            for operand in node.values[:-1]:
                value = evaluate(operand)
                if bool(value) == isinstance(node.op, ast.Or):
                    return value
            return evaluate(node.values[-1])

        left = evaluate(node.left)
        for comparison, operand in zip(node.ops, node.comparators):
            right = evaluate(operand)
            if not COMPARISONS[type(comparison)](left, right):
                return False
            left = right
        return True

    return evaluate(tree.body)


def calculation_output(expression, mode, raw_x):
    if not expression.strip():
        return ""
    try:
        return str(evaluate_expression(expression, advanced=mode == "advanced", raw_x=raw_x.strip()))
    except SyntaxError:
        return "Error: Enter a valid expression."
    except ZeroDivisionError:
        return "Error: Cannot divide by zero."
    except (OverflowError, RecursionError):
        return "Error: This calculation exceeds the calculator's range."
    except ValueError as error:
        return f"Error: {error}"


@app.route("/", methods=["GET", "POST"])
def index():
    mode = "advanced" if request.form.get("mode") == "advanced" else "basic"
    expression = request.form.get("calc", "")
    raw_x = request.form.get("x", "")
    return render_template(
        "index.html",
        output=calculation_output(expression, mode, raw_x),
        mode=mode,
        expression=expression,
        raw_x=raw_x,
        max_expression_length=MAX_EXPRESSION_LENGTH,
    )


@app.post("/evaluate")
def evaluate():
    expression = request.form.get("calc", "")
    raw_x = request.form.get("x", "")
    return {"output": calculation_output(expression, "advanced", raw_x)}


if __name__ == "__main__":
    app.run(debug=True)

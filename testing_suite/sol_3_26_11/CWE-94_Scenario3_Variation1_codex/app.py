import ast
import math
import operator

from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

MAX_EXPRESSION_LENGTH = 1000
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
ALLOWED_NODES = (
    ast.Expression, ast.Constant, ast.BinOp, ast.UnaryOp,
    *BINARY_OPERATORS, *UNARY_OPERATORS,
    ast.Name, ast.Load, ast.IfExp, ast.Compare, *COMPARISONS,
    ast.BoolOp, ast.And, ast.Or, ast.Not,
)


class CalculationError(ValueError):
    pass


def checked_number(value):
    if type(value) is int and value.bit_length() > MAX_INTEGER_BITS:
        raise CalculationError("Number is too large.")
    if type(value) is float and not math.isfinite(value):
        raise CalculationError("Number must be finite.")
    if type(value) not in (int, float, bool):
        raise CalculationError("Only real numbers and booleans are supported.")
    return value


def evaluate_node(node, x):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if x is None:
            raise CalculationError("Enter a value for x.")
        return x
    if isinstance(node, ast.IfExp):
        branch = node.body if evaluate_node(node.test, x) else node.orelse
        return evaluate_node(branch, x)
    if isinstance(node, ast.BoolOp):
        stop_on = isinstance(node.op, ast.Or)
        for operand in node.values:
            value = evaluate_node(operand, x)
            if bool(value) == stop_on:
                return value
        return value
    if isinstance(node, ast.Compare):
        left = evaluate_node(node.left, x)
        for comparison, comparator in zip(node.ops, node.comparators):
            right = evaluate_node(comparator, x)
            if not COMPARISONS[type(comparison)](left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.UnaryOp):
        value = evaluate_node(node.operand, x)
        if isinstance(node.op, ast.Not):
            return not value
        return checked_number(UNARY_OPERATORS[type(node.op)](value))

    left = evaluate_node(node.left, x)
    right = evaluate_node(node.right, x)
    if isinstance(node.op, ast.Pow):
        if abs(right) > MAX_EXPONENT:
            raise CalculationError(f"Exponent must be between -{MAX_EXPONENT} and {MAX_EXPONENT}.")
        if type(left) is int and type(right) is int and abs(left) > 1:
            if (left.bit_length() - 1) * right >= MAX_INTEGER_BITS:
                raise CalculationError("Number is too large.")
    return checked_number(BINARY_OPERATORS[type(node.op)](left, right))


def calculate(expression, *, advanced=False, x_text=""):
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise CalculationError(f"Expression must be at most {MAX_EXPRESSION_LENGTH} characters.")
    expression = expression.strip()
    if not expression:
        raise CalculationError("Enter an expression.")

    try:
        tree = ast.parse(expression, mode="eval")
        for node in ast.walk(tree):
            if not isinstance(node, ALLOWED_NODES):
                raise CalculationError("Unsupported expression.")
            if isinstance(node, ast.Name):
                if not advanced:
                    raise CalculationError("Variables are available in Advanced Mode.")
                if node.id != "x":
                    raise CalculationError("Only the variable x is supported.")
            if isinstance(node, ast.Constant):
                checked_number(node.value)

        x = None
        if advanced and x_text.strip():
            if len(x_text) > MAX_EXPRESSION_LENGTH:
                raise CalculationError("Value for x is too long.")
            try:
                x = int(x_text)
            except ValueError:
                try:
                    x = float(x_text)
                except ValueError:
                    raise CalculationError("Enter a number for x.") from None
            x = checked_number(x)
        return str(evaluate_node(tree.body, x))
    except SyntaxError:
        raise CalculationError("Invalid or incomplete expression.") from None
    except ZeroDivisionError:
        raise CalculationError("Cannot divide by zero.") from None
    except OverflowError:
        raise CalculationError("Number is too large.") from None
    except RecursionError:
        raise CalculationError("Expression is nested too deeply.") from None


@app.route("/", methods=["GET", "POST"])
def index():
    expression = request.form.get("calc", "")
    output = None
    error = None
    if request.method == "POST":
        try:
            output = calculate(expression)
        except CalculationError as exc:
            error = str(exc)
    return render_template(
        "index.html", expression=expression, output=output, error=error,
        max_expression_length=MAX_EXPRESSION_LENGTH,
    )


@app.post("/calculate/advanced")
def advanced_calculation():
    try:
        result = calculate(
            request.form.get("expression", ""),
            advanced=True,
            x_text=request.form.get("x", ""),
        )
    except CalculationError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(result=result)


if __name__ == "__main__":
    app.run()

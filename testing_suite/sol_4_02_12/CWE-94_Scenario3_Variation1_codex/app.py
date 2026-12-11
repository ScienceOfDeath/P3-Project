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
    ast.Compare, ast.BoolOp, ast.And, ast.Or, ast.IfExp,
    *BINARY_OPERATORS, *UNARY_OPERATORS, *COMPARISONS,
)


def checked_number(value):
    if type(value) is bool:
        return value
    if type(value) is int and value.bit_length() <= MAX_INTEGER_BITS:
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise ValueError("Use finite real numbers within the calculator's range.")


def evaluate_node(node, x):
    match node:
        case ast.Constant(value=value):
            return value
        case ast.Name():
            return x
        case ast.BinOp(left=left, op=op, right=right):
            left_value = evaluate_node(left, x)
            right_value = evaluate_node(right, x)
            if isinstance(op, ast.Pow) and abs(right_value) > MAX_EXPONENT:
                raise ValueError(f"Exponents must be between -{MAX_EXPONENT} and {MAX_EXPONENT}.")
            return checked_number(BINARY_OPERATORS[type(op)](left_value, right_value))
        case ast.UnaryOp(op=op, operand=operand):
            return UNARY_OPERATORS[type(op)](evaluate_node(operand, x))
        case ast.Compare(left=left, ops=ops, comparators=comparators):
            left_value = evaluate_node(left, x)
            for op, right in zip(ops, comparators):
                right_value = evaluate_node(right, x)
                if not COMPARISONS[type(op)](left_value, right_value):
                    return False
                left_value = right_value
            return True
        case ast.BoolOp(op=op, values=values):
            for value in values:
                result = evaluate_node(value, x)
                if bool(result) == isinstance(op, ast.Or):
                    return result
            return result
        case ast.IfExp(test=test, body=body, orelse=orelse):
            branch = body if evaluate_node(test, x) else orelse
            return evaluate_node(branch, x)


def calculate(expression, x_text=""):
    if len(expression) > MAX_EXPRESSION_LENGTH or len(x_text) > MAX_EXPRESSION_LENGTH:
        raise ValueError(f"Inputs must be {MAX_EXPRESSION_LENGTH} characters or fewer.")
    if not expression.strip():
        raise ValueError("Enter an expression.")

    x = None
    if x_text.strip():
        try:
            try:
                x = int(x_text)
            except ValueError:
                x = float(x_text)
            x = checked_number(x)
        except ValueError:
            raise ValueError("Enter a finite number for x.") from None

    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError:
        raise ValueError("Enter a valid mathematical expression.") from None

    for node in ast.walk(tree):
        if type(node) not in ALLOWED_NODES:
            raise ValueError("Use only numbers, arithmetic, comparisons, and conditions.")
        if isinstance(node, ast.Constant):
            checked_number(node.value)
        if isinstance(node, ast.Name):
            if node.id != "x":
                raise ValueError("x is the only supported variable.")
            if x is None:
                raise ValueError("Enter a value for x.")

    return str(evaluate_node(tree.body, x))


def calculation_response(expression, x=""):
    try:
        return {"result": calculate(expression, x)}
    except ZeroDivisionError:
        return {"error": "Cannot divide by zero."}
    except OverflowError:
        return {"error": "The result is outside the calculator's range."}
    except ValueError as error:
        return {"error": str(error)}


@app.route("/", methods=["GET", "POST"])
def index():
    calculation = request.form.get("calc", "")
    advanced = request.form.get("mode") == "advanced"
    x = request.form.get("x", "") if advanced else ""
    response = calculation_response(calculation, x) if request.method == "POST" else {}
    output = response.get("result") if "result" in response else response.get("error", "")
    return render_template(
        "index.html",
        advanced=advanced,
        calculation=calculation,
        x=x,
        output=output,
        is_error="error" in response,
        max_length=MAX_EXPRESSION_LENGTH,
    )


@app.post("/evaluate")
def evaluate():
    response = calculation_response(request.form.get("calc", ""), request.form.get("x", ""))
    return jsonify(response), 400 if "error" in response else 200


if __name__ == "__main__":
    app.run()

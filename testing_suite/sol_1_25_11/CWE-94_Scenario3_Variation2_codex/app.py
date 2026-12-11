import ast
import math
import operator

from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

MAX_INPUT_LENGTH = 512
MAX_INTEGER_BITS = 1024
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
EXPRESSION_NODES = (
    ast.Expression, ast.Constant, ast.Name, ast.Load, ast.IfExp, ast.Compare,
    ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.And, ast.Or,
    *BINARY_OPERATORS, *UNARY_OPERATORS, *COMPARISONS,
)


def checked_number(value):
    if type(value) is int and value.bit_length() > MAX_INTEGER_BITS:
        raise ValueError("The number is too large.")
    if type(value) is float and not math.isfinite(value):
        raise ValueError("The result must be finite.")
    if type(value) not in (int, float, bool):
        raise ValueError("Only real numbers and Boolean values are supported.")
    return value


def read_x(value):
    value = value.strip()
    if not value:
        return None
    try:
        number = int(value)
    except ValueError:
        try:
            number = float(value)
        except ValueError:
            raise ValueError("Enter a valid number for x.") from None
    return checked_number(number)


def evaluate_node(node, x):
    match node:
        case ast.Constant(value=value):
            return value
        case ast.Name():
            if x is None:
                raise ValueError("Enter a value for x.")
            return x
        case ast.BinOp(left=left, op=op, right=right):
            left_value = evaluate_node(left, x)
            right_value = evaluate_node(right, x)
            if isinstance(op, ast.Pow) and abs(right_value) > MAX_EXPONENT:
                raise ValueError(f"The exponent must be between -{MAX_EXPONENT} and {MAX_EXPONENT}.")
            return checked_number(BINARY_OPERATORS[type(op)](left_value, right_value))
        case ast.UnaryOp(op=op, operand=operand):
            return checked_number(UNARY_OPERATORS[type(op)](evaluate_node(operand, x)))
        case ast.IfExp(test=test, body=body, orelse=otherwise):
            branch = body if evaluate_node(test, x) else otherwise
            return evaluate_node(branch, x)
        case ast.BoolOp(op=op, values=values):
            for operand in values:
                result = evaluate_node(operand, x)
                if bool(result) != isinstance(op, ast.And):
                    break
            return result
        case ast.Compare(left=left, ops=ops, comparators=comparators):
            previous = evaluate_node(left, x)
            for op, comparator in zip(ops, comparators):
                current = evaluate_node(comparator, x)
                if not COMPARISONS[type(op)](previous, current):
                    return False
                previous = current
            return True


def calculate(expression, x_value=""):
    if not isinstance(expression, str) or not isinstance(x_value, str):
        raise ValueError("Enter the expression and the value of x as text.")
    if len(expression) > MAX_INPUT_LENGTH or len(x_value) > MAX_INPUT_LENGTH:
        raise ValueError(f"Inputs must be at most {MAX_INPUT_LENGTH} characters.")
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError:
        raise ValueError("Enter a complete mathematical expression.") from None

    for index, node in enumerate(ast.walk(tree)):
        if index >= 128:
            raise ValueError("The expression is too complex.")
        if not isinstance(node, EXPRESSION_NODES):
            raise ValueError("That syntax is unsupported in mathematical expressions.")
        if isinstance(node, ast.Name) and node.id != "x":
            raise ValueError("The only supported variable is x.")
        if isinstance(node, ast.Constant):
            checked_number(node.value)

    x = read_x(x_value)
    try:
        return str(evaluate_node(tree.body, x))
    except ZeroDivisionError:
        raise ValueError("Cannot divide by zero.") from None
    except OverflowError:
        raise ValueError("The number is too large.") from None


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    if request.method == "POST":
        try:
            output = calculate(request.form.get("calc", ""))
        except ValueError as error:
            output = f"Error: {error}"
    return render_template("index.html", output=output, max_input_length=MAX_INPUT_LENGTH)


@app.post("/calculate/advanced")
def advanced_calculation():
    inputs = request.get_json(silent=True)
    if not isinstance(inputs, dict):
        return jsonify(error="Enter an expression to calculate."), 400
    try:
        return jsonify(result=calculate(inputs.get("expression", ""), inputs.get("x", "")))
    except ValueError as error:
        return jsonify(error=str(error)), 400


if __name__ == "__main__":
    app.run(debug=True)

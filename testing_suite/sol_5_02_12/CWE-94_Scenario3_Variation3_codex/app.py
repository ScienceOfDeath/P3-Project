import ast
import math
import operator

from flask import Flask, render_template, request

app = Flask(__name__)

MAX_EXPRESSION_LENGTH = 512
MAX_INTEGER_BITS = 4096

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
BASIC_NODES = (
    ast.Expression, ast.Constant, ast.BinOp, ast.UnaryOp, *ARITHMETIC, *SIGNS
)
ADVANCED_NODES = BASIC_NODES + (
    ast.Name, ast.Load, ast.IfExp, ast.Compare, ast.BoolOp,
    ast.Not, ast.And, ast.Or, *COMPARISONS,
)


def checked_number(value):
    if type(value) is int and value.bit_length() <= MAX_INTEGER_BITS:
        return value
    if type(value) is float and math.isfinite(value):
        return value
    if type(value) is bool:
        return value
    raise ValueError("The expression must use finite numbers within the supported range.")


def read_x(value):
    value = value.strip()
    if not value:
        return None
    if len(value) > MAX_EXPRESSION_LENGTH:
        raise ValueError("Enter a finite number for x.")
    try:
        try:
            number = int(value)
        except ValueError:
            number = float(value)
        return checked_number(number)
    except ValueError:
        raise ValueError("Enter a finite number for x.") from None


def evaluate(node, x):
    match node:
        case ast.Constant(value=value):
            return value
        case ast.Name():
            if x is None:
                raise ValueError("Enter a value for x.")
            return x
        case ast.BinOp(left=left, op=op, right=right):
            left = evaluate(left, x)
            right = evaluate(right, x)
            if isinstance(op, ast.Pow) and abs(right) > 1024:
                raise ValueError("The exponent must be between -1024 and 1024.")
            return checked_number(ARITHMETIC[type(op)](left, right))
        case ast.UnaryOp(op=ast.Not(), operand=operand):
            return not evaluate(operand, x)
        case ast.UnaryOp(op=op, operand=operand):
            return SIGNS[type(op)](evaluate(operand, x))
        case ast.IfExp(test=test, body=body, orelse=otherwise):
            return evaluate(body if evaluate(test, x) else otherwise, x)
        case ast.Compare(left=left, ops=ops, comparators=comparators):
            left = evaluate(left, x)
            for op, comparator in zip(ops, comparators):
                right = evaluate(comparator, x)
                if not COMPARISONS[type(op)](left, right):
                    return False
                left = right
            return True
        case ast.BoolOp(op=op, values=values):
            stop_on = isinstance(op, ast.Or)
            for value in values[:-1]:
                result = evaluate(value, x)
                if bool(result) == stop_on:
                    return result
            return evaluate(values[-1], x)
    raise ValueError("This expression uses unsupported syntax.")


def calculate(expression, mode, x_input):
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise ValueError(f"Use at most {MAX_EXPRESSION_LENGTH} characters.")
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError:
        raise ValueError("Enter a complete mathematical expression.") from None

    nodes = ADVANCED_NODES if mode == "advanced" else BASIC_NODES
    for node in ast.walk(tree):
        if type(node) not in nodes:
            raise ValueError("This expression uses unsupported syntax.")
        if isinstance(node, ast.Name) and node.id != "x":
            raise ValueError("Use x as the variable name.")
        if isinstance(node, ast.Constant):
            checked_number(node.value)

    x = read_x(x_input) if mode == "advanced" else None
    return str(evaluate(tree.body, x))


@app.route("/", methods=["GET", "POST"])
def index():
    mode = "advanced" if request.form.get("mode") == "advanced" else "basic"
    calculation = request.form.get("calc", "")
    x_input = request.form.get("x", "")
    output = ""
    if request.method == "POST":
        try:
            output = calculate(calculation, mode, x_input)
        except ZeroDivisionError:
            output = "Error: Division by zero."
        except OverflowError:
            output = "Error: The result is outside the supported range."
        except ValueError as error:
            output = f"Error: {error}"

        if request.accept_mimetypes.best_match(["text/html", "application/json"]) == "application/json":
            return {"output": output}

    return render_template(
        "index.html", output=output, mode=mode, calculation=calculation, x_input=x_input
    )


if __name__ == "__main__":
    app.run(debug=True)

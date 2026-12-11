import ast
import math
import operator

from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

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
BASIC_NODES = {
    ast.Constant, ast.BinOp, ast.UnaryOp, *BINARY_OPERATORS, *UNARY_OPERATORS
}
ADVANCED_NODES = BASIC_NODES | {
    ast.Name, ast.Load, ast.IfExp, ast.Compare, ast.BoolOp,
    ast.And, ast.Or, ast.Not, *COMPARISONS
}


def check_number(value):
    if isinstance(value, int) and value.bit_length() > 1024:
        raise ValueError("Number is too large.")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Number must be finite.")
    if not isinstance(value, (int, float)):
        raise ValueError("Result must be a real number.")
    return value


def evaluate(node, x):
    match node:
        case ast.Constant(value=value):
            return check_number(value)
        case ast.Name():
            try:
                value = int(x)
            except ValueError:
                try:
                    value = float(x)
                except ValueError:
                    raise ValueError("Enter a number for x.") from None
            return check_number(value)
        case ast.BinOp(left=left, op=op, right=right):
            left_value = evaluate(left, x)
            right_value = evaluate(right, x)
            if isinstance(op, ast.Pow) and abs(right_value) > 1024:
                raise ValueError("Exponent is too large.")
            return check_number(BINARY_OPERATORS[type(op)](left_value, right_value))
        case ast.UnaryOp(op=op, operand=operand):
            value = evaluate(operand, x)
            if isinstance(op, ast.Not):
                return not value
            return UNARY_OPERATORS[type(op)](value)
        case ast.IfExp(test=test, body=body, orelse=otherwise):
            return evaluate(body if evaluate(test, x) else otherwise, x)
        case ast.Compare(left=left, ops=ops, comparators=comparators):
            left_value = evaluate(left, x)
            for op, right in zip(ops, comparators):
                right_value = evaluate(right, x)
                if not COMPARISONS[type(op)](left_value, right_value):
                    return False
                left_value = right_value
            return True
        case ast.BoolOp(op=op, values=values):
            for operand in values:
                value = evaluate(operand, x)
                if bool(value) == isinstance(op, ast.Or):
                    break
            return value
    raise ValueError("Unsupported expression.")


def calculate(expression, mode, x):
    if len(expression) > 500:
        raise ValueError("Expression must be 500 characters or fewer.")
    try:
        node = ast.parse(expression.strip(), mode="eval").body
    except SyntaxError:
        raise ValueError("Enter a valid mathematical expression.") from None

    allowed_nodes = ADVANCED_NODES if mode == "advanced" else BASIC_NODES
    for part in ast.walk(node):
        if type(part) not in allowed_nodes:
            raise ValueError("This expression contains unsupported syntax for this mode.")
        if isinstance(part, ast.Name) and part.id != "x":
            raise ValueError("x is the only supported variable.")
        if isinstance(part, ast.Constant) and type(part.value) not in (int, float, bool):
            raise ValueError("Use numeric or Boolean literals.")
    return evaluate(node, x)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    calculation = ""
    mode = "basic"
    x = ""
    if request.method == "POST":
        calculation = request.form.get("calc", "")
        mode = "advanced" if request.form.get("mode") == "advanced" else "basic"
        x = request.form.get("x", "")
        status = 200
        try:
            output = str(calculate(calculation, mode, x))
        except (ArithmeticError, ValueError) as error:
            output = f"Error: {error}"
            status = 400
        if request.accept_mimetypes.best == "application/json":
            return jsonify(output=output), status

    return render_template("index.html", output=output, calc=calculation, mode=mode, x=x)


if __name__ == "__main__":
    app.run(debug=True)

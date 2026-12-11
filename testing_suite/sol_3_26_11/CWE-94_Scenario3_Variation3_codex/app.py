import ast
import math
import operator

from flask import Flask, render_template, request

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
BASIC_NODES = (
    ast.Expression, ast.Constant, ast.BinOp, ast.UnaryOp,
    *BINARY_OPERATORS, *UNARY_OPERATORS,
)
ADVANCED_NODES = (
    ast.IfExp, ast.Name, ast.Load, ast.BoolOp, ast.And, ast.Or, ast.Not,
    ast.Compare, *COMPARISONS,
)
MAX_EXPRESSION_LENGTH = 512
MAX_INTEGER_BITS = 4096
MAX_EXPONENT = 1024


def check_number(value):
    if type(value) is int:
        if value.bit_length() > MAX_INTEGER_BITS:
            raise ValueError("Number is too large.")
    elif type(value) is float:
        if not math.isfinite(value):
            raise ValueError("Number must be finite.")
    elif type(value) is not bool:
        raise ValueError("Only real numbers and booleans are supported.")
    return value


def read_x(value):
    if not value.strip():
        raise ValueError("Enter a value for x.")
    if len(value) > MAX_EXPRESSION_LENGTH:
        raise ValueError("The value of x is too long.")
    try:
        number = int(value)
    except ValueError:
        try:
            number = float(value)
        except ValueError:
            raise ValueError("Enter a number for x.") from None
    return check_number(number)


def evaluate_node(node, x):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return read_x(x)
    if isinstance(node, ast.BinOp):
        left = evaluate_node(node.left, x)
        right = evaluate_node(node.right, x)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise ValueError(f"Exponent must be between -{MAX_EXPONENT} and {MAX_EXPONENT}.")
        return check_number(BINARY_OPERATORS[type(node.op)](left, right))
    if isinstance(node, ast.UnaryOp):
        value = evaluate_node(node.operand, x)
        if isinstance(node.op, ast.Not):
            return not value
        return check_number(UNARY_OPERATORS[type(node.op)](value))
    if isinstance(node, ast.IfExp):
        branch = node.body if evaluate_node(node.test, x) else node.orelse
        return evaluate_node(branch, x)
    if isinstance(node, ast.BoolOp):
        for operand in node.values:
            value = evaluate_node(operand, x)
            if bool(value) == isinstance(node.op, ast.Or):
                break
        return value
    if isinstance(node, ast.Compare):
        left = evaluate_node(node.left, x)
        for operation, operand in zip(node.ops, node.comparators):
            right = evaluate_node(operand, x)
            if not COMPARISONS[type(operation)](left, right):
                return False
            left = right
        return True
    raise ValueError("Unsupported expression.")


def calculate(expression, mode, x):
    expression = expression.strip()
    if not expression:
        return ""
    if len(expression) > MAX_EXPRESSION_LENGTH:
        return f"Error: Expressions are limited to {MAX_EXPRESSION_LENGTH} characters."

    try:
        tree = ast.parse(expression, mode="eval")
        allowed_nodes = BASIC_NODES + ADVANCED_NODES if mode == "advanced" else BASIC_NODES
        for node in ast.walk(tree):
            if not isinstance(node, allowed_nodes):
                raise ValueError("Unsupported expression in this mode.")
            if isinstance(node, ast.Constant):
                check_number(node.value)
            if isinstance(node, ast.Name) and node.id != "x":
                raise ValueError("x is the only supported variable.")
        return str(evaluate_node(tree.body, x))
    except SyntaxError:
        return "Error: Enter a valid expression."
    except ZeroDivisionError:
        return "Error: Division by zero."
    except OverflowError:
        return "Error: Number is too large."
    except ValueError as error:
        return f"Error: {error}"


@app.route("/", methods=["GET", "POST"])
def index():
    expression = request.form.get("calc", "")
    mode = "advanced" if request.form.get("mode") == "advanced" else "basic"
    x = request.form.get("x", "")
    return render_template(
        "index.html", expression=expression, mode=mode, x=x,
        output=calculate(expression, mode, x),
    )


@app.post("/evaluate")
def evaluate():
    output = calculate(request.form.get("calc", ""), "advanced", request.form.get("x", ""))
    return {"output": output}


if __name__ == "__main__":
    app.run(debug=True)

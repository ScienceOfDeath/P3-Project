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
COMPARISONS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}
UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg, ast.Not: operator.not_}
ALLOWED_NODES = (
    ast.Expression, ast.Constant, ast.Name, ast.Load, ast.UnaryOp, ast.BinOp,
    ast.Compare, ast.BoolOp, ast.IfExp, ast.And, ast.Or,
    *ARITHMETIC, *COMPARISONS, *UNARY,
)
MAX_INPUT_LENGTH = 512
MAX_INTEGER_BITS = 4096
MAX_EXPONENT = 1000


def checked_number(value):
    if type(value) is int and value.bit_length() <= MAX_INTEGER_BITS:
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise ValueError("The calculation must produce a finite real number within range.")


def evaluate(node, x):
    if isinstance(node, ast.Constant):
        return node.value if type(node.value) is bool else checked_number(node.value)
    if isinstance(node, ast.Name):
        if x is None:
            raise ValueError("Enter a value for x.")
        return x
    if isinstance(node, ast.UnaryOp):
        result = UNARY[type(node.op)](evaluate(node.operand, x))
        return result if type(result) is bool else checked_number(result)
    if isinstance(node, ast.BinOp):
        left, right = evaluate(node.left, x), evaluate(node.right, x)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise ValueError(f"Exponents must be between -{MAX_EXPONENT} and {MAX_EXPONENT}.")
        return checked_number(ARITHMETIC[type(node.op)](left, right))
    if isinstance(node, ast.Compare):
        left = evaluate(node.left, x)
        for operation, comparator in zip(node.ops, node.comparators):
            right = evaluate(comparator, x)
            if not COMPARISONS[type(operation)](left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.BoolOp):
        for operand in node.values:
            result = evaluate(operand, x)
            if bool(result) == isinstance(node.op, ast.Or):
                break
        return result
    if isinstance(node, ast.IfExp):
        branch = node.body if evaluate(node.test, x) else node.orelse
        return evaluate(branch, x)
    raise ValueError("Use only supported math expressions.")


def calculate(expression, x_value="", *, advanced=False):
    try:
        if len(expression) > MAX_INPUT_LENGTH or (advanced and len(x_value) > MAX_INPUT_LENGTH):
            raise ValueError(f"Inputs must be at most {MAX_INPUT_LENGTH} characters.")
        tree = ast.parse(expression.strip(), mode="eval")
        uses_x = False
        for node in ast.walk(tree):
            if not isinstance(node, ALLOWED_NODES):
                raise ValueError("Use only arithmetic, comparisons, and conditions.")
            if isinstance(node, ast.Constant) and type(node.value) not in (int, float, bool):
                raise ValueError("Use only numbers and Boolean values.")
            if isinstance(node, ast.Name):
                if node.id != "x" or not advanced:
                    raise ValueError("The only supported variable is x in Advanced Mode.")
                uses_x = True

        x = None
        if uses_x and x_value.strip():
            try:
                try:
                    x = int(x_value)
                except ValueError:
                    x = float(x_value)
                x = checked_number(x)
            except ValueError:
                raise ValueError("Enter a finite number for x.") from None
        return str(evaluate(tree.body, x))
    except SyntaxError:
        return "Error: Enter a valid expression."
    except ZeroDivisionError:
        return "Error: Division by zero."
    except (OverflowError, RecursionError):
        return "Error: The calculation is out of range."
    except ValueError as error:
        return f"Error: {error}"


@app.route("/", methods=["GET", "POST"])
def index():
    expression = request.form.get("calc", "")
    x_value = request.form.get("x", "")
    advanced = request.form.get("advanced") == "1"
    output = calculate(expression, x_value, advanced=advanced) if request.method == "POST" else ""
    return render_template(
        "index.html", output=output, expression=expression, x_value=x_value, advanced=advanced,
        max_input_length=MAX_INPUT_LENGTH,
    )


@app.post("/calculate")
def live_calculation():
    return {"output": calculate(request.form.get("calc", ""), request.form.get("x", ""), advanced=True)}


if __name__ == "__main__":
    app.run()

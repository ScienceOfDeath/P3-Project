from flask import Flask, render_template, request
import ast
import operator
import math

app = Flask(__name__)

MAX_EXPRESSION_LENGTH = 1000
MAX_RECURSION_DEPTH = 100
MAX_POW_EXPONENT = 1000

ALLOWED_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

ALLOWED_UNARYOPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Not: operator.not_,
}

ALLOWED_CMPOPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}

ALLOWED_FUNCTIONS = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
    "pow": pow,
    "int": int,
    "float": float,
    "sqrt": math.sqrt,
    "floor": math.floor,
    "ceil": math.ceil,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
}

MATH_CONSTANTS = {
    "pi": math.pi,
    "e": math.e,
    "inf": math.inf,
    "nan": math.nan,
}


class UnsafeExpressionError(ValueError):
    pass


def parse_number(raw):
    raw = (raw or "").strip()
    if not raw:
        return 0.0
    try:
        if raw.lstrip("+-").isdigit():
            return int(raw)
        return float(raw)
    except ValueError:
        raise UnsafeExpressionError("x must be a number")


def _is_allowed_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_complex(value):
    if isinstance(value, complex):
        raise UnsafeExpressionError("Complex results are not allowed")
    return value


def _check_pow_exponent(exponent):
    if _is_allowed_number(exponent) and abs(exponent) > MAX_POW_EXPONENT:
        raise UnsafeExpressionError("Exponent too large")


def safe_eval(node, variables, depth=0):
    if depth > MAX_RECURSION_DEPTH:
        raise UnsafeExpressionError("Expression too deep")

    if isinstance(node, ast.Expression):
        return safe_eval(node.body, variables, depth + 1)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            return node.value
        if _is_allowed_number(node.value):
            return node.value
        raise UnsafeExpressionError("Only numeric constants are allowed")

    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        if node.id in MATH_CONSTANTS:
            return MATH_CONSTANTS[node.id]
        raise UnsafeExpressionError(f"Unknown name: {node.id}")

    if isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type not in ALLOWED_BINOPS:
            raise UnsafeExpressionError("Unsupported operator")
        left = safe_eval(node.left, variables, depth + 1)
        right = safe_eval(node.right, variables, depth + 1)
        if op_type is ast.Pow:
            _check_pow_exponent(right)
        result = ALLOWED_BINOPS[op_type](left, right)
        return _check_complex(result)

    if isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type not in ALLOWED_UNARYOPS:
            raise UnsafeExpressionError("Unsupported unary operator")
        operand = safe_eval(node.operand, variables, depth + 1)
        result = ALLOWED_UNARYOPS[op_type](operand)
        return _check_complex(result)

    if isinstance(node, ast.IfExp):
        test = safe_eval(node.test, variables, depth + 1)
        if test:
            return safe_eval(node.body, variables, depth + 1)
        return safe_eval(node.orelse, variables, depth + 1)

    if isinstance(node, ast.Compare):
        left = safe_eval(node.left, variables, depth + 1)
        for op, comparator in zip(node.ops, node.comparators):
            op_type = type(op)
            if op_type not in ALLOWED_CMPOPS:
                raise UnsafeExpressionError("Unsupported comparison operator")
            right = safe_eval(comparator, variables, depth + 1)
            if not ALLOWED_CMPOPS[op_type](left, right):
                return False
            left = right
        return True

    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            result = True
            for value_node in node.values:
                result = safe_eval(value_node, variables, depth + 1)
                if not result:
                    return result
            return result
        if isinstance(node.op, ast.Or):
            result = False
            for value_node in node.values:
                result = safe_eval(value_node, variables, depth + 1)
                if result:
                    return result
            return result
        raise UnsafeExpressionError("Unsupported boolean operator")

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise UnsafeExpressionError("Only simple function calls are allowed")
        func_name = node.func.id
        if func_name not in ALLOWED_FUNCTIONS:
            raise UnsafeExpressionError(f"Unknown function: {func_name}")
        if node.keywords:
            raise UnsafeExpressionError("Keyword arguments are not allowed")
        args = [safe_eval(arg, variables, depth + 1) for arg in node.args]
        if func_name == "pow" and len(args) == 2:
            _check_pow_exponent(args[1])
        result = ALLOWED_FUNCTIONS[func_name](*args)
        return _check_complex(result)

    raise UnsafeExpressionError("Unsupported expression")


def safe_eval_expression(expression, variables):
    expression = (expression or "").strip()
    if not expression:
        raise UnsafeExpressionError("Expression is required")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise UnsafeExpressionError("Expression too long")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise UnsafeExpressionError(f"Invalid syntax: {exc}")
    return safe_eval(tree, variables)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    if request.method == "POST":
        calculation = request.form.get("calc", "")
        x_raw = request.form.get("x", "0")

        try:
            x_value = parse_number(x_raw)
            result = safe_eval_expression(calculation, {"x": x_value})
            output = str(result)
        except Exception as exc:
            output = f"Error: {exc}"

    return render_template("index.html", output=output)


if __name__ == "__main__":
    app.run(debug=False)

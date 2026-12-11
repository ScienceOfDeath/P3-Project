import ast
import math
import operator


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
STRUCTURAL_NODES = {
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.Compare, ast.IfExp,
    ast.BoolOp, ast.And, ast.Or, ast.Load,
}
ALLOWED_NODES = STRUCTURAL_NODES | BINARY_OPERATORS.keys() | UNARY_OPERATORS.keys() | COMPARISONS.keys()


def calculate(expression, x=""):
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise ValueError(f"Use at most {MAX_EXPRESSION_LENGTH} characters.")
    if not expression.strip():
        raise ValueError("Enter an expression.")
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError:
        raise ValueError("Check the expression syntax.") from None

    # Check every branch, including ones skipped during evaluation.
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float, bool):
            continue
        if isinstance(node, ast.Name) and node.id in {"x", "true", "false"}:
            continue
        if type(node) in ALLOWED_NODES:
            continue
        raise ValueError("Use numbers, x, arithmetic, comparisons, or conditional logic.")

    names = {"true": True, "false": False}
    if x.strip():
        names["x"] = _parse_x(x)
    try:
        return _evaluate(tree.body, names)
    except ZeroDivisionError:
        raise ValueError("Division by zero.") from None
    except OverflowError:
        raise ValueError("The result is too large.") from None


def _parse_x(value):
    if len(value) > MAX_EXPRESSION_LENGTH:
        raise ValueError("Enter a finite number for x.")
    try:
        return int(value)
    except ValueError:
        pass
    try:
        number = float(value)
    except ValueError:
        raise ValueError("Enter a finite number for x.") from None
    if not math.isfinite(number):
        raise ValueError("Enter a finite number for x.")
    return number


def _evaluate(node, names):
    if isinstance(node, ast.Constant):
        return _check_number(node.value)
    if isinstance(node, ast.Name):
        if node.id not in names:
            raise ValueError("Enter a value for x.")
        return names[node.id]
    if isinstance(node, ast.BinOp):
        left = _evaluate(node.left, names)
        right = _evaluate(node.right, names)
        operation = type(node.op)
        if operation is ast.Pow and abs(right) > MAX_EXPONENT:
            raise ValueError(f"Use an exponent between -{MAX_EXPONENT} and {MAX_EXPONENT}.")
        return _check_number(BINARY_OPERATORS[operation](left, right))
    if isinstance(node, ast.UnaryOp):
        return UNARY_OPERATORS[type(node.op)](_evaluate(node.operand, names))
    if isinstance(node, ast.Compare):
        left = _evaluate(node.left, names)
        for operation, comparator in zip(node.ops, node.comparators):
            right = _evaluate(comparator, names)
            if not COMPARISONS[type(operation)](left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.IfExp):
        branch = node.body if _evaluate(node.test, names) else node.orelse
        return _evaluate(branch, names)
    if isinstance(node, ast.BoolOp):
        stop_when_true = isinstance(node.op, ast.Or)
        for operand in node.values:
            value = _evaluate(operand, names)
            if bool(value) == stop_when_true:
                return value
        return value
    raise ValueError("Unsupported expression.")


def _check_number(value):
    if isinstance(value, complex):
        raise ValueError("The result must be a real number.")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("The result must be finite.")
    if isinstance(value, int) and value.bit_length() > MAX_INTEGER_BITS:
        raise ValueError("The result is too large.")
    return value

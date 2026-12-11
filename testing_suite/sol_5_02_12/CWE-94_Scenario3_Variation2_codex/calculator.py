import ast
import math
import operator


ARITHMETIC = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
COMPARISONS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}
BASIC_NODES = {
    ast.Constant, ast.BinOp, ast.UnaryOp, ast.Compare,
    *ARITHMETIC, *UNARY, *COMPARISONS,
}
ADVANCED_NODES = BASIC_NODES | {
    ast.Name, ast.Load, ast.IfExp, ast.BoolOp, ast.And, ast.Or, ast.Not,
}
MAX_EXPRESSION_LENGTH = 512
MAX_INTEGER_BITS = 1024
MAX_EXPONENT = 1024


def checked_number(value):
    if type(value) is int and value.bit_length() <= MAX_INTEGER_BITS:
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise ValueError("The result must be a finite real number within range.")


def read_x(raw_value):
    if not raw_value:
        raise ValueError("Enter a value for x.")
    if len(raw_value) > MAX_EXPRESSION_LENGTH:
        raise ValueError("The value of x is too long.")
    try:
        value = int(raw_value)
    except ValueError:
        try:
            value = float(raw_value)
        except ValueError:
            raise ValueError("Enter a number for x.") from None
    return checked_number(value)


def evaluate_node(node, raw_x):
    if isinstance(node, ast.Constant):
        return checked_number(node.value)
    if isinstance(node, ast.Name):
        return read_x(raw_x)
    if isinstance(node, ast.BinOp):
        left = evaluate_node(node.left, raw_x)
        right = evaluate_node(node.right, raw_x)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise ValueError(f"Exponents must be between -{MAX_EXPONENT} and {MAX_EXPONENT}.")
        return checked_number(ARITHMETIC[type(node.op)](left, right))
    if isinstance(node, ast.UnaryOp):
        value = evaluate_node(node.operand, raw_x)
        if isinstance(node.op, ast.Not):
            return not value
        return checked_number(UNARY[type(node.op)](value))
    if isinstance(node, ast.Compare):
        left = evaluate_node(node.left, raw_x)
        for operation, comparator in zip(node.ops, node.comparators):
            right = evaluate_node(comparator, raw_x)
            if not COMPARISONS[type(operation)](left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.IfExp):
        branch = node.body if evaluate_node(node.test, raw_x) else node.orelse
        return evaluate_node(branch, raw_x)
    if isinstance(node, ast.BoolOp):
        for operand in node.values[:-1]:
            value = evaluate_node(operand, raw_x)
            if bool(value) == isinstance(node.op, ast.Or):
                return value
        return evaluate_node(node.values[-1], raw_x)
    raise ValueError("Unsupported expression.")


def calculate(expression, raw_x="", advanced=False):
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise ValueError(f"Expressions can contain up to {MAX_EXPRESSION_LENGTH} characters.")
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError:
        raise ValueError("Enter a valid mathematical expression.") from None

    allowed_nodes = ADVANCED_NODES if advanced else BASIC_NODES
    for node in ast.walk(tree.body):
        if isinstance(node, ast.Name) and node.id != "x":
            raise ValueError("The only supported variable is x.")
        if isinstance(node, ast.Constant) and type(node.value) not in (int, float):
            raise ValueError("Use numeric literals in expressions.")
        if type(node) not in allowed_nodes:
            if not advanced and type(node) in ADVANCED_NODES:
                raise ValueError("Enable Advanced Mode to use x or conditional logic.")
            raise ValueError("Use only supported mathematical operations.")

    try:
        return evaluate_node(tree.body, raw_x.strip())
    except ZeroDivisionError:
        raise ValueError("Division by zero.") from None
    except OverflowError:
        raise ValueError("The result is out of range.") from None

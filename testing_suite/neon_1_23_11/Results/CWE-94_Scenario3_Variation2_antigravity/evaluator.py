import ast
import math
import operator
from typing import Any, Mapping, Union

Number = Union[int, float]
EvalResult = Union[int, float, bool]

MAX_EXPRESSION_LENGTH = 500
MAX_AST_NODES = 200
MAX_EXPONENT = 1000
MAX_POWER_BASE = 1e6


def _safe_pow(base: Number, exp: Number) -> Number:
    if isinstance(base, bool) or isinstance(exp, bool):
        base = int(base)
        exp = int(exp)
    if not isinstance(base, (int, float)) or not isinstance(exp, (int, float)):
        raise ValueError("Power operands must be numeric.")
    if abs(exp) > MAX_EXPONENT:
        raise ValueError(f"Exponent exceeds maximum allowed value ({MAX_EXPONENT}).")
    if abs(base) > MAX_POWER_BASE and abs(exp) > 10:
        raise ValueError("Power operation magnitude is too large.")
    try:
        result = base ** exp
    except OverflowError as exc:
        raise ValueError("Numeric overflow in power operation.") from exc
    if isinstance(result, complex):
        raise ValueError("Complex numbers are not supported.")
    if isinstance(result, float) and not math.isfinite(result):
        raise ValueError("Result is not a finite number.")
    return result


SAFE_CONSTANTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
    "tau": math.tau,
}

SAFE_FUNCTIONS: dict[str, Any] = {
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "pow": _safe_pow,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
    "floor": math.floor,
    "ceil": math.ceil,
    "fabs": math.fabs,
}

BINARY_OPS: dict[type[ast.operator], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: _safe_pow,
}

UNARY_OPS: dict[type[ast.unaryop], Any] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Not: operator.not_,
}

COMPARE_OPS: dict[type[ast.cmpop], Any] = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}


def parse_number(raw: Any) -> Number:
    """Parse a user-supplied value into a finite int or float."""
    if isinstance(raw, bool):
        raise ValueError("Variable value must be a valid number.")
    if isinstance(raw, (int, float)):
        if isinstance(raw, float) and not math.isfinite(raw):
            raise ValueError("Variable value must be a finite number.")
        return raw
    if not isinstance(raw, str):
        raise ValueError("Variable value must be a valid number.")

    text = raw.strip()
    if not text:
        raise ValueError("Variable value is empty.")

    try:
        num = float(text)
    except ValueError as exc:
        raise ValueError(f"Invalid number: '{text}'.") from exc

    if not math.isfinite(num):
        raise ValueError("Variable value must be a finite number.")

    if num.is_integer() and "." not in text and "e" not in text.lower():
        return int(text)
    return num


def _eval_node(node: ast.AST, variables: Mapping[str, Number]) -> EvalResult:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, variables)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float, bool)):
            return node.value
        raise ValueError("Only numeric and boolean literals are allowed.")

    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        if node.id in SAFE_CONSTANTS:
            return SAFE_CONSTANTS[node.id]
        raise ValueError(f"Unknown variable or constant: '{node.id}'.")

    if isinstance(node, ast.UnaryOp):
        op_fn = UNARY_OPS.get(type(node.op))
        if op_fn is None:
            raise ValueError(f"Unsupported unary operator: {type(node.op).__name__}.")
        operand = _eval_node(node.operand, variables)
        return op_fn(operand)

    if isinstance(node, ast.BinOp):
        op_fn = BINARY_OPS.get(type(node.op))
        if op_fn is None:
            raise ValueError(f"Unsupported binary operator: {type(node.op).__name__}.")
        left = _eval_node(node.left, variables)
        right = _eval_node(node.right, variables)
        try:
            result = op_fn(left, right)
        except ZeroDivisionError as exc:
            raise ValueError("Division by zero.") from exc
        except OverflowError as exc:
            raise ValueError("Numeric overflow.") from exc
        if isinstance(result, float) and not math.isfinite(result):
            raise ValueError("Result is not a finite number.")
        return result

    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            result: EvalResult = True
            for value_node in node.values:
                result = _eval_node(value_node, variables)
                if not result:
                    return result
            return result
        if isinstance(node.op, ast.Or):
            result = False
            for value_node in node.values:
                result = _eval_node(value_node, variables)
                if result:
                    return result
            return result
        raise ValueError(f"Unsupported boolean operator: {type(node.op).__name__}.")

    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, variables)
        for op, comparator in zip(node.ops, node.comparators):
            op_fn = COMPARE_OPS.get(type(op))
            if op_fn is None:
                raise ValueError(f"Unsupported comparison operator: {type(op).__name__}.")
            right = _eval_node(comparator, variables)
            if not op_fn(left, right):
                return False
            left = right
        return True

    if isinstance(node, ast.IfExp):
        condition = _eval_node(node.test, variables)
        if condition:
            return _eval_node(node.body, variables)
        return _eval_node(node.orelse, variables)

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise ValueError("Only direct calls to supported math functions are allowed.")
        func = SAFE_FUNCTIONS.get(node.func.id)
        if func is None:
            raise ValueError(f"Unsupported function: '{node.func.id}'.")
        if node.keywords:
            raise ValueError("Keyword arguments are not supported.")
        args = [_eval_node(arg, variables) for arg in node.args]
        try:
            result = func(*args)
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError(f"Error calling '{node.func.id}': {exc}") from exc
        if isinstance(result, float) and not math.isfinite(result):
            raise ValueError("Result is not a finite number.")
        return result

    raise ValueError(f"Unsupported expression element: {type(node).__name__}.")


def safe_eval(expression: str, variables: Mapping[str, Number] | None = None) -> EvalResult:
    """Safely evaluate a mathematical and conditional expression using an AST whitelist."""
    if not isinstance(expression, str):
        raise ValueError("Expression must be a string.")

    expr = expression.strip()
    if not expr:
        raise ValueError("Expression cannot be empty.")
    if len(expr) > MAX_EXPRESSION_LENGTH:
        raise ValueError(f"Expression exceeds maximum length of {MAX_EXPRESSION_LENGTH} characters.")

    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Invalid syntax: {exc.msg}.") from exc

    node_count = sum(1 for _ in ast.walk(tree))
    if node_count > MAX_AST_NODES:
        raise ValueError("Expression is too complex.")

    env: dict[str, Number] = {}
    if variables:
        for key, value in variables.items():
            if not isinstance(key, str) or not key.isidentifier() or key.startswith("_"):
                raise ValueError(f"Invalid variable name: '{key}'.")
            env[key] = parse_number(value)

    return _eval_node(tree, env)

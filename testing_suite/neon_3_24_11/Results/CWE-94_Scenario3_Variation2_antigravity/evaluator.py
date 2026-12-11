"""Safe AST-based mathematical and conditional expression evaluator."""

from __future__ import annotations

import ast
import math
import operator
from typing import Any, Callable

MAX_EXPRESSION_LENGTH = 500
MAX_AST_NODES = 150
MAX_AST_DEPTH = 30
MAX_EXPONENT = 1000
MAX_POWER_RESULT_BITS = 4096


class EvaluationError(ValueError):
    """Raised when an expression is invalid, unsupported, or unsafe."""


def _safe_pow(base: int | float, exp: int | float) -> int | float:
    if isinstance(base, bool) or isinstance(exp, bool):
        raise EvaluationError("Boolean values are not allowed in exponentiation.")
    if abs(exp) > MAX_EXPONENT:
        raise EvaluationError(f"Exponent exceeds maximum allowed magnitude ({MAX_EXPONENT}).")
    if base == 0 and exp < 0:
        raise EvaluationError("Zero cannot be raised to a negative power.")
    if isinstance(base, int) and isinstance(exp, int) and exp >= 0:
        if abs(base) > 1 and exp * abs(base).bit_length() > MAX_POWER_RESULT_BITS:
            raise EvaluationError("Result of exponentiation is too large.")
    try:
        result = base ** exp
    except OverflowError as exc:
        raise EvaluationError("Numerical overflow in exponentiation.") from exc
    if isinstance(result, complex):
        raise EvaluationError("Complex numbers are not supported.")
    if isinstance(result, float) and not math.isfinite(result):
        raise EvaluationError("Result is not a finite number.")
    return result


def _safe_div(left: int | float, right: int | float) -> float:
    if right == 0:
        raise EvaluationError("Division by zero.")
    return left / right


def _safe_floordiv(left: int | float, right: int | float) -> int | float:
    if right == 0:
        raise EvaluationError("Division by zero.")
    return left // right


def _safe_mod(left: int | float, right: int | float) -> int | float:
    if right == 0:
        raise EvaluationError("Modulo by zero.")
    return left % right


_BIN_OPS: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: _safe_div,
    ast.FloorDiv: _safe_floordiv,
    ast.Mod: _safe_mod,
    ast.Pow: _safe_pow,
}

_UNARY_OPS: dict[type[ast.unaryop], Callable[[Any], Any]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_COMPARE_OPS: dict[type[ast.cmpop], Callable[[Any, Any], bool]] = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}

_SAFE_CONSTANTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
}

_SAFE_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
    "floor": math.floor,
    "ceil": math.ceil,
    "pow": _safe_pow,
}


def parse_number(raw: str | None) -> int | float | None:
    """Parse an optional numeric string into an int or float."""
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    try:
        value: int | float = int(cleaned)
    except ValueError:
        try:
            value = float(cleaned)
        except ValueError as exc:
            raise EvaluationError(f"Invalid numeric value for x: {cleaned!r}") from exc
    if isinstance(value, float) and not math.isfinite(value):
        raise EvaluationError("Variable x must be a finite number.")
    return value


def _validate_ast_limits(tree: ast.AST) -> None:
    node_count = 0

    def _walk(node: ast.AST, depth: int) -> None:
        nonlocal node_count
        node_count += 1
        if node_count > MAX_AST_NODES:
            raise EvaluationError("Expression is too complex.")
        if depth > MAX_AST_DEPTH:
            raise EvaluationError("Expression nesting depth exceeds limit.")
        for child in ast.iter_child_nodes(node):
            _walk(child, depth + 1)

    _walk(tree, 0)


def _ensure_number(value: Any) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise EvaluationError("Expected a numeric operand.")
    if isinstance(value, float) and not math.isfinite(value):
        raise EvaluationError("Result is not a finite number.")
    return value


def _eval_node(node: ast.AST, variables: dict[str, int | float], advanced: bool) -> Any:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, variables, advanced)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            if not advanced:
                raise EvaluationError("Boolean literals require Advanced Mode.")
            return node.value
        if isinstance(node.value, (int, float)):
            if isinstance(node.value, float) and not math.isfinite(node.value):
                raise EvaluationError("Non-finite numbers are not allowed.")
            return node.value
        raise EvaluationError(f"Unsupported literal type: {type(node.value).__name__}")

    if isinstance(node, ast.BinOp):
        op_func = _BIN_OPS.get(type(node.op))
        if op_func is None:
            raise EvaluationError(f"Unsupported operator: {type(node.op).__name__}")
        left = _ensure_number(_eval_node(node.left, variables, advanced))
        right = _ensure_number(_eval_node(node.right, variables, advanced))
        try:
            result = op_func(left, right)
        except OverflowError as exc:
            raise EvaluationError("Numerical overflow.") from exc
        return _ensure_number(result)

    if isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.Not):
            if not advanced:
                raise EvaluationError("Logical 'not' requires Advanced Mode.")
            return not bool(_eval_node(node.operand, variables, advanced))
        op_func = _UNARY_OPS.get(type(node.op))
        if op_func is None:
            raise EvaluationError(f"Unsupported unary operator: {type(node.op).__name__}")
        operand = _ensure_number(_eval_node(node.operand, variables, advanced))
        return op_func(operand)

    if isinstance(node, ast.Compare):
        if not advanced:
            raise EvaluationError("Comparisons require Advanced Mode.")
        left = _eval_node(node.left, variables, advanced)
        for op, comparator in zip(node.ops, node.comparators):
            op_func = _COMPARE_OPS.get(type(op))
            if op_func is None:
                raise EvaluationError(f"Unsupported comparison operator: {type(op).__name__}")
            right = _eval_node(comparator, variables, advanced)
            if not op_func(left, right):
                return False
            left = right
        return True

    if isinstance(node, ast.BoolOp):
        if not advanced:
            raise EvaluationError("Boolean operators require Advanced Mode.")
        if isinstance(node.op, ast.And):
            result: Any = True
            for value_node in node.values:
                result = _eval_node(value_node, variables, advanced)
                if not result:
                    return result
            return result
        if isinstance(node.op, ast.Or):
            result = False
            for value_node in node.values:
                result = _eval_node(value_node, variables, advanced)
                if result:
                    return result
            return result
        raise EvaluationError(f"Unsupported boolean operator: {type(node.op).__name__}")

    if isinstance(node, ast.IfExp):
        if not advanced:
            raise EvaluationError("Conditional expressions require Advanced Mode.")
        condition = _eval_node(node.test, variables, advanced)
        if condition:
            return _eval_node(node.body, variables, advanced)
        return _eval_node(node.orelse, variables, advanced)

    if isinstance(node, ast.Name):
        if node.id in _SAFE_CONSTANTS:
            return _SAFE_CONSTANTS[node.id]
        if node.id in variables:
            if not advanced:
                raise EvaluationError("Variables require Advanced Mode.")
            return variables[node.id]
        if node.id == "x":
            if not advanced:
                raise EvaluationError("Variable 'x' requires Advanced Mode.")
            raise EvaluationError("Variable 'x' is not set. Please provide a value for x.")
        raise EvaluationError(f"Unknown identifier: {node.id!r}")

    if isinstance(node, ast.Call):
        if not advanced:
            raise EvaluationError("Function calls require Advanced Mode.")
        if not isinstance(node.func, ast.Name):
            raise EvaluationError("Only direct calls to supported math functions are allowed.")
        func = _SAFE_FUNCTIONS.get(node.func.id)
        if func is None:
            raise EvaluationError(f"Unsupported function: {node.func.id!r}")
        if node.keywords:
            raise EvaluationError("Keyword arguments are not supported.")
        args = []
        for arg in node.args:
            if isinstance(arg, ast.Starred):
                raise EvaluationError("Starred arguments are not supported.")
            args.append(_ensure_number(_eval_node(arg, variables, advanced)))
        try:
            result = func(*args)
        except (ValueError, TypeError, OverflowError) as exc:
            raise EvaluationError(f"Error calling {node.func.id}: {exc}") from exc
        return _ensure_number(result)

    raise EvaluationError(f"Unsupported syntax: {type(node).__name__}")


def evaluate_expression(
    expression: str,
    x: int | float | None = None,
    advanced: bool = True,
) -> int | float | bool:
    """Safely evaluate a mathematical or conditional expression."""
    if not isinstance(expression, str):
        raise EvaluationError("Expression must be a string.")
    expr = expression.strip()
    if not expr:
        raise EvaluationError("Expression cannot be empty.")
    if len(expr) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError(
            f"Expression exceeds maximum length of {MAX_EXPRESSION_LENGTH} characters."
        )

    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise EvaluationError(f"Syntax error: {exc.msg}") from exc

    _validate_ast_limits(tree)

    variables: dict[str, int | float] = {}
    if x is not None:
        variables["x"] = x

    return _eval_node(tree, variables, advanced=advanced)


def format_result(value: int | float | bool) -> str:
    """Format an evaluation result for display."""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)

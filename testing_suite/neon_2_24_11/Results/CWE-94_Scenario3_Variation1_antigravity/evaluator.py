"""Safe AST-based mathematical expression evaluator.

Supports standard arithmetic as well as an 'advanced' mode with variables,
comparisons, boolean operators, conditional (if/else) expressions, and
whitelisted math functions—without using eval(), exec(), or template rendering.
"""

from __future__ import annotations

import ast
import math
import operator
from typing import Any, Mapping


class EvaluationError(ValueError):
    """Raised when an expression is invalid, unsupported, or unsafe."""


MAX_EXPRESSION_LENGTH = 500
MAX_AST_NODES = 120
MAX_AST_DEPTH = 30
MAX_EXPONENT = 1000
MAX_BASE_FOR_POWER = 1e6
MAX_FACTORIAL_INPUT = 170

_BINARY_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}

_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_COMPARE_OPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}

_CONSTANTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
    "tau": math.tau,
}


def _safe_pow(base: float | int, exp: float | int) -> float | int:
    if isinstance(base, bool) or isinstance(exp, bool):
        raise EvaluationError("Boolean values are not allowed in exponentiation.")
    if abs(exp) > MAX_EXPONENT:
        raise EvaluationError(f"Exponent exceeds safe limit ({MAX_EXPONENT}).")
    if abs(base) > MAX_BASE_FOR_POWER and exp > 1:
        raise EvaluationError("Base is too large for exponentiation.")
    result = base ** exp
    if isinstance(result, complex):
        raise EvaluationError("Complex results are not supported.")
    return result


def _safe_factorial(n: float | int) -> int:
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise EvaluationError("factorial() requires a non-negative integer.")
    if n > MAX_FACTORIAL_INPUT:
        raise EvaluationError(f"factorial() argument exceeds safe limit ({MAX_FACTORIAL_INPUT}).")
    return math.factorial(n)


_SAFE_FUNCTIONS: dict[str, Any] = {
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
    "log2": math.log2,
    "exp": math.exp,
    "floor": math.floor,
    "ceil": math.ceil,
    "factorial": _safe_factorial,
}


def parse_variables(raw: str | Mapping[str, Any] | None) -> dict[str, float | int]:
    """Parse variable definitions from a dict or a string like 'x=15, y=4'."""
    if raw is None:
        return {}

    parsed: dict[str, float | int] = {}

    if isinstance(raw, Mapping):
        items = raw.items()
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}
        items = []
        # Support comma- or newline-separated assignments like "x=15, y=3.5"
        for part in text.replace("\n", ",").split(","):
            part = part.strip()
            if not part:
                continue
            if "=" not in part:
                raise EvaluationError(f"Invalid variable assignment '{part}'. Use format like x=15.")
            name, value = part.split("=", 1)
            items.append((name.strip(), value.strip()))
    else:
        raise EvaluationError("Variables must be a mapping or assignment string.")

    for name, value in items:
        if not isinstance(name, str) or not name.isidentifier():
            raise EvaluationError(f"Invalid variable name: '{name}'.")
        if name.startswith("_") or name in _SAFE_FUNCTIONS or name in _CONSTANTS:
            raise EvaluationError(f"Reserved variable name: '{name}'.")
        parsed[name] = _coerce_number(value, name)

    return parsed


def _coerce_number(value: Any, name: str) -> float | int:
    if isinstance(value, bool):
        raise EvaluationError(f"Variable '{name}' must be a number.")
    if isinstance(value, (int, float)):
        if math.isnan(value) or math.isinf(value):
            raise EvaluationError(f"Variable '{name}' must be a finite number.")
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise EvaluationError(f"Variable '{name}' has no value.")
        try:
            num: float | int = int(text)
        except ValueError:
            try:
                num = float(text)
            except ValueError as exc:
                raise EvaluationError(f"Variable '{name}' must be a valid number.") from exc
        if math.isnan(num) or math.isinf(num):
            raise EvaluationError(f"Variable '{name}' must be a finite number.")
        return num
    raise EvaluationError(f"Variable '{name}' must be a number.")


def _validate_ast_limits(tree: ast.AST) -> None:
    node_count = 0

    def walk(node: ast.AST, depth: int) -> None:
        nonlocal node_count
        node_count += 1
        if node_count > MAX_AST_NODES:
            raise EvaluationError("Expression is too complex.")
        if depth > MAX_AST_DEPTH:
            raise EvaluationError("Expression nesting depth is too deep.")
        for child in ast.iter_child_nodes(node):
            walk(child, depth + 1)

    walk(tree, 0)


def evaluate_expression(
    expression: str,
    *,
    advanced: bool = False,
    variables: Mapping[str, float | int] | None = None,
) -> float | int | bool:
    """Safely evaluate a mathematical expression using an AST allowlist.

    Args:
        expression: The mathematical expression string.
        advanced: When True, enables variables, comparisons, boolean logic,
            conditional (if/else) expressions, and math functions.
        variables: Optional mapping of variable names to numeric values
            (used in advanced mode).

    Returns:
        The numeric or boolean evaluation result.

    Raises:
        EvaluationError: If the expression is syntactically invalid, uses
            disallowed constructs, or encounters a math error.
    """
    if not isinstance(expression, str):
        raise EvaluationError("Expression must be a string.")

    expr = expression.strip()
    if not expr:
        raise EvaluationError("Expression cannot be empty.")
    if len(expr) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError(f"Expression exceeds maximum length ({MAX_EXPRESSION_LENGTH} chars).")

    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise EvaluationError(f"Syntax error: {exc.msg}") from exc

    _validate_ast_limits(tree)
    env = dict(variables) if variables else {}

    def _eval(node: ast.AST) -> float | int | bool:
        if isinstance(node, ast.Expression):
            return _eval(node.body)

        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                if not advanced:
                    raise EvaluationError("Boolean literals require Advanced Mode.")
                return node.value
            if isinstance(node.value, (int, float)):
                return node.value
            raise EvaluationError("Only numeric and boolean literals are allowed.")

        if isinstance(node, ast.Name):
            if node.id in _CONSTANTS:
                return _CONSTANTS[node.id]
            if not advanced:
                raise EvaluationError(
                    f"Variables like '{node.id}' require Advanced Mode."
                )
            if node.id in env:
                return env[node.id]
            raise EvaluationError(f"Undefined variable: '{node.id}'.")

        if isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.Not):
                if not advanced:
                    raise EvaluationError("Boolean operators require Advanced Mode.")
                return not bool(_eval(node.operand))
            op_func = _UNARY_OPS.get(type(node.op))
            if op_func is None:
                raise EvaluationError("Unsupported unary operator.")
            operand = _eval(node.operand)
            if isinstance(operand, bool):
                raise EvaluationError("Cannot apply numeric unary operator to boolean.")
            return op_func(operand)

        if isinstance(node, ast.BinOp):
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(left, bool) or isinstance(right, bool):
                raise EvaluationError("Arithmetic operators cannot be applied to booleans.")
            if isinstance(node.op, ast.Pow):
                return _safe_pow(left, right)
            op_func = _BINARY_OPS.get(type(node.op))
            if op_func is None:
                raise EvaluationError("Unsupported binary operator.")
            try:
                return op_func(left, right)
            except ZeroDivisionError as exc:
                raise EvaluationError("Division by zero.") from exc
            except OverflowError as exc:
                raise EvaluationError("Numeric overflow.") from exc

        if isinstance(node, ast.Compare):
            if not advanced:
                raise EvaluationError("Comparisons require Advanced Mode.")
            left = _eval(node.left)
            for op, comparator in zip(node.ops, node.comparators):
                op_func = _COMPARE_OPS.get(type(op))
                if op_func is None:
                    raise EvaluationError("Unsupported comparison operator.")
                right = _eval(comparator)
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
                    result = _eval(value_node)
                    if not result:
                        return result
                return result
            if isinstance(node.op, ast.Or):
                result = False
                for value_node in node.values:
                    result = _eval(value_node)
                    if result:
                        return result
                return result
            raise EvaluationError("Unsupported boolean operator.")

        if isinstance(node, ast.IfExp):
            if not advanced:
                raise EvaluationError("Conditional expressions (if/else) require Advanced Mode.")
            if _eval(node.test):
                return _eval(node.body)
            return _eval(node.orelse)

        if isinstance(node, ast.Call):
            if not advanced:
                raise EvaluationError("Function calls require Advanced Mode.")
            if not isinstance(node.func, ast.Name):
                raise EvaluationError("Only direct calls to allowed math functions are permitted.")
            if node.keywords:
                raise EvaluationError("Keyword arguments are not supported.")
            func = _SAFE_FUNCTIONS.get(node.func.id)
            if func is None:
                raise EvaluationError(f"Function '{node.func.id}' is not allowed.")
            args = [_eval(arg) for arg in node.args]
            if not args:
                raise EvaluationError(f"Function '{node.func.id}' requires at least one argument.")
            try:
                return func(*args)
            except EvaluationError:
                raise
            except (TypeError, ValueError, OverflowError) as exc:
                raise EvaluationError(f"Error calling {node.func.id}(): {exc}") from exc

        raise EvaluationError(f"Unsupported expression element: {type(node).__name__}.")

    result = _eval(tree)
    if isinstance(result, float) and (math.isnan(result) or math.isinf(result)):
        raise EvaluationError("Result is not a finite number.")
    return result


def format_result(value: float | int | bool) -> str:
    """Format an evaluation result cleanly for display."""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)

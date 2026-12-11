"""Safe AST-based evaluator for mathematical expressions and conditions."""

from __future__ import annotations

import ast
import math
import operator
from typing import Any, Callable

MAX_EXPRESSION_LENGTH = 500
MAX_AST_NODES = 200
MAX_AST_DEPTH = 50
MAX_EXPONENT_MAGNITUDE = 1000
MAX_RESULT_LOG10 = 300


class EvaluationError(ValueError):
    """Raised when an expression is invalid, disallowed, or fails to evaluate."""


def _safe_pow(base: int | float, exp: int | float) -> int | float:
    if isinstance(base, bool) or isinstance(exp, bool):
        base = int(base)
        exp = int(exp)
    if abs(exp) > MAX_EXPONENT_MAGNITUDE:
        raise EvaluationError("Exponent is too large.")
    if exp > 0 and abs(base) > 1:
        if exp * math.log10(abs(base)) > MAX_RESULT_LOG10:
            raise EvaluationError("Result of exponentiation is too large.")
    return base ** exp


def _safe_div(a: int | float, b: int | float) -> float:
    if b == 0:
        raise EvaluationError("Division by zero.")
    return a / b


def _safe_floordiv(a: int | float, b: int | float) -> int | float:
    if b == 0:
        raise EvaluationError("Division by zero.")
    return a // b


def _safe_mod(a: int | float, b: int | float) -> int | float:
    if b == 0:
        raise EvaluationError("Modulo by zero.")
    return a % b


_BINARY_OPS: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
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
    ast.Not: operator.not_,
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
    "tau": math.tau,
}


def _safe_round(value: int | float, ndigits: int | None = None) -> int | float:
    if ndigits is None:
        return round(value)
    if not isinstance(ndigits, int) or isinstance(ndigits, bool):
        raise EvaluationError("round() second argument must be an integer.")
    return round(value, ndigits)


def _safe_min(*args: int | float) -> int | float:
    if not args:
        raise EvaluationError("min() requires at least one argument.")
    return min(args)


def _safe_max(*args: int | float) -> int | float:
    if not args:
        raise EvaluationError("max() requires at least one argument.")
    return max(args)


_SAFE_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "abs": abs,
    "round": _safe_round,
    "min": _safe_min,
    "max": _safe_max,
    "pow": _safe_pow,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
    "floor": math.floor,
    "ceil": math.ceil,
}


def parse_number(raw: str) -> int | float:
    """Parse a user-supplied numeric string into an int or float."""
    cleaned = raw.strip()
    if not cleaned:
        raise EvaluationError("Numeric value is empty.")
    try:
        value = float(cleaned)
    except ValueError as exc:
        raise EvaluationError(f"Invalid number: '{cleaned}'.") from exc
    if not math.isfinite(value):
        raise EvaluationError("Numeric value must be finite.")
    if value.is_integer() and "." not in cleaned and "e" not in cleaned.lower():
        return int(cleaned)
    return value


def _check_ast_limits(tree: ast.AST) -> None:
    node_count = 0
    stack: list[tuple[ast.AST, int]] = [(tree, 1)]
    while stack:
        node, depth = stack.pop()
        node_count += 1
        if node_count > MAX_AST_NODES:
            raise EvaluationError("Expression is too complex.")
        if depth > MAX_AST_DEPTH:
            raise EvaluationError("Expression nesting is too deep.")
        for child in ast.iter_child_nodes(node):
            stack.append((child, depth + 1))


def _eval_node(node: ast.AST, variables: dict[str, int | float]) -> int | float | bool:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, variables)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float, bool)):
            return node.value
        raise EvaluationError(
            f"Unsupported constant type: {type(node.value).__name__}."
        )

    if isinstance(node, ast.Name):
        if not isinstance(node.ctx, ast.Load):
            raise EvaluationError("Unsupported variable operation.")
        if node.id in variables:
            return variables[node.id]
        if node.id in _SAFE_CONSTANTS:
            return _SAFE_CONSTANTS[node.id]
        if node.id == "x":
            raise EvaluationError(
                "Variable 'x' is not set. Please provide a value for x."
            )
        raise EvaluationError(f"Unknown variable or constant: '{node.id}'.")

    if isinstance(node, ast.UnaryOp):
        op_func = _UNARY_OPS.get(type(node.op))
        if op_func is None:
            raise EvaluationError(
                f"Unsupported unary operator: {type(node.op).__name__}."
            )
        operand = _eval_node(node.operand, variables)
        return op_func(operand)

    if isinstance(node, ast.BinOp):
        op_func = _BINARY_OPS.get(type(node.op))
        if op_func is None:
            raise EvaluationError(
                f"Unsupported binary operator: {type(node.op).__name__}."
            )
        left = _eval_node(node.left, variables)
        right = _eval_node(node.right, variables)
        return op_func(left, right)

    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            result: Any = True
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
        raise EvaluationError(
            f"Unsupported boolean operator: {type(node.op).__name__}."
        )

    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, variables)
        for op, comparator in zip(node.ops, node.comparators):
            op_func = _COMPARE_OPS.get(type(op))
            if op_func is None:
                raise EvaluationError(
                    f"Unsupported comparison operator: {type(op).__name__}."
                )
            right = _eval_node(comparator, variables)
            if not op_func(left, right):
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
            raise EvaluationError("Only direct calls to allowed math functions are permitted.")
        if node.keywords:
            raise EvaluationError("Keyword arguments are not supported.")
        func = _SAFE_FUNCTIONS.get(node.func.id)
        if func is None:
            raise EvaluationError(f"Function '{node.func.id}' is not allowed.")
        args = [_eval_node(arg, variables) for arg in node.args]
        try:
            result = func(*args)
        except EvaluationError:
            raise
        except (ValueError, TypeError, OverflowError) as exc:
            raise EvaluationError(f"Error calling '{node.func.id}': {exc}") from exc
        if isinstance(result, float) and not math.isfinite(result):
            raise EvaluationError("Result is not a finite number.")
        return result

    raise EvaluationError(f"Disallowed expression element: {type(node).__name__}.")


def evaluate_expression(
    expression: str, variables: dict[str, int | float] | None = None
) -> int | float | bool:
    """Safely evaluate a mathematical or conditional expression string."""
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
        raise EvaluationError(f"Syntax error: {exc.msg}.") from exc

    _check_ast_limits(tree)

    safe_vars: dict[str, int | float] = {}
    if variables:
        for name, val in variables.items():
            if not isinstance(val, (int, float)) or isinstance(val, bool):
                raise EvaluationError(f"Variable '{name}' must be a number.")
            if isinstance(val, float) and not math.isfinite(val):
                raise EvaluationError(f"Variable '{name}' must be finite.")
            safe_vars[name] = val

    try:
        result = _eval_node(tree, safe_vars)
    except EvaluationError:
        raise
    except (OverflowError, ZeroDivisionError, ValueError, TypeError) as exc:
        raise EvaluationError(str(exc)) from exc

    if isinstance(result, float) and not math.isfinite(result):
        raise EvaluationError("Result is not a finite number.")
    return result

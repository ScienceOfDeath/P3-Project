"""Safe AST-based mathematical and conditional expression evaluator."""

from __future__ import annotations

import ast
import math
import operator
import re
from typing import Any, Callable, Mapping

MAX_EXPRESSION_LENGTH = 500
MAX_AST_NODES = 120
MAX_AST_DEPTH = 25
MAX_EXPONENT = 1000
MAX_BASE_FOR_LARGE_EXP = 1_000_000
MAX_VARIABLE_COUNT = 20

_VAR_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class EvaluationError(ValueError):
    """Raised when an expression is invalid, unsafe, or cannot be evaluated."""


_BINARY_OPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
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

SAFE_CONSTANTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
    "tau": math.tau,
}

SAFE_FUNCTIONS: dict[str, Callable[..., float]] = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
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
    "pow": None,  # populated after _safe_pow is defined
}


def _safe_pow(base: float, exp: float) -> float:
    if isinstance(exp, bool) or isinstance(base, bool):
        base = float(base)
        exp = float(exp)
    if abs(exp) > MAX_EXPONENT:
        raise EvaluationError(f"Exponent exceeds maximum allowed magnitude ({MAX_EXPONENT}).")
    if abs(base) > MAX_BASE_FOR_LARGE_EXP and abs(exp) > 10:
        raise EvaluationError("Base and exponent combination is too large.")
    try:
        result = operator.pow(base, exp)
    except OverflowError as exc:
        raise EvaluationError("Numeric overflow during exponentiation.") from exc
    if isinstance(result, complex):
        raise EvaluationError("Complex results are not supported.")
    return result


SAFE_FUNCTIONS["pow"] = _safe_pow


def parse_variables(raw: str) -> dict[str, int | float]:
    """Parse variable assignments like 'x=15, y=3.5' or newline-separated pairs."""
    variables: dict[str, int | float] = {}
    if not raw or not raw.strip():
        return variables

    # Split on commas, semicolons, or newlines
    parts = [p.strip() for p in re.split(r"[,;\n]+", raw) if p.strip()]
    if len(parts) > MAX_VARIABLE_COUNT:
        raise EvaluationError(f"Too many variables (maximum {MAX_VARIABLE_COUNT}).")

    for part in parts:
        if "=" not in part:
            raise EvaluationError(f"Invalid variable assignment '{part}'. Use format 'x = 10'.")
        name, val_str = part.split("=", 1)
        name = name.strip()
        val_str = val_str.strip()
        if not _VAR_NAME_RE.match(name) or name.startswith("_"):
            raise EvaluationError(
                f"Invalid variable name '{name}'. Use letters, digits, and non-leading underscores."
            )
        if name in SAFE_CONSTANTS or name in SAFE_FUNCTIONS or name in ("True", "False"):
            raise EvaluationError(f"Cannot override built-in identifier '{name}'.")
        # Evaluate the variable's value as a simple numeric expression (no variables)
        val = evaluate_expression(val_str, variables=None, allow_advanced=False)
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            raise EvaluationError(f"Variable '{name}' must evaluate to a number.")
        variables[name] = val

    return variables


def _validate_ast_limits(tree: ast.AST) -> None:
    node_count = 0
    stack: list[tuple[ast.AST, int]] = [(tree, 0)]
    while stack:
        node, depth = stack.pop()
        node_count += 1
        if node_count > MAX_AST_NODES:
            raise EvaluationError("Expression is too complex.")
        if depth > MAX_AST_DEPTH:
            raise EvaluationError("Expression nesting is too deep.")
        for child in ast.iter_child_nodes(node):
            stack.append((child, depth + 1))


def evaluate_expression(
    expression: str,
    variables: Mapping[str, int | float] | None = None,
    *,
    allow_advanced: bool = True,
) -> int | float | bool:
    """Safely evaluate a mathematical (and optionally conditional) expression."""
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
    env: dict[str, int | float] = dict(SAFE_CONSTANTS)
    if variables:
        for k, v in variables.items():
            if not _VAR_NAME_RE.match(k) or k.startswith("_"):
                raise EvaluationError(f"Invalid variable name '{k}'.")
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise EvaluationError(f"Variable '{k}' must be numeric.")
            env[k] = v

    result = _eval_node(tree.body, env, allow_advanced=allow_advanced)
    if isinstance(result, float) and (math.isnan(result) or math.isinf(result)):
        raise EvaluationError("Result is not a finite number.")
    return result


def _eval_node(
    node: ast.AST,
    env: Mapping[str, int | float],
    *,
    allow_advanced: bool,
) -> int | float | bool:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            if not allow_advanced:
                raise EvaluationError("Boolean literals require Advanced Mode.")
            return node.value
        if isinstance(node.value, (int, float)):
            return node.value
        raise EvaluationError(f"Unsupported literal type: {type(node.value).__name__}.")

    if isinstance(node, ast.Name):
        if node.id.startswith("_"):
            raise EvaluationError(f"Access to '{node.id}' is not allowed.")
        if node.id in env:
            if not allow_advanced and node.id not in SAFE_CONSTANTS:
                raise EvaluationError("Variables require Advanced Mode.")
            return env[node.id]
        raise EvaluationError(f"Unknown variable or constant: '{node.id}'.")

    if isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type is ast.Not and not allow_advanced:
            raise EvaluationError("Boolean operators require Advanced Mode.")
        op_fn = _UNARY_OPS.get(op_type)
        if op_fn is None:
            raise EvaluationError(f"Unsupported unary operator: {op_type.__name__}.")
        operand = _eval_node(node.operand, env, allow_advanced=allow_advanced)
        return op_fn(operand)

    if isinstance(node, ast.BinOp):
        op_type = type(node.op)
        left = _eval_node(node.left, env, allow_advanced=allow_advanced)
        right = _eval_node(node.right, env, allow_advanced=allow_advanced)
        if op_type is ast.Pow:
            return _safe_pow(left, right)
        op_fn = _BINARY_OPS.get(op_type)
        if op_fn is None:
            raise EvaluationError(f"Unsupported operator: {op_type.__name__}.")
        try:
            return op_fn(left, right)
        except ZeroDivisionError as exc:
            raise EvaluationError("Division by zero.") from exc
        except OverflowError as exc:
            raise EvaluationError("Numeric overflow.") from exc

    if isinstance(node, ast.Compare):
        if not allow_advanced:
            raise EvaluationError("Comparisons require Advanced Mode.")
        left = _eval_node(node.left, env, allow_advanced=allow_advanced)
        for op, comparator in zip(node.ops, node.comparators):
            op_fn = _COMPARE_OPS.get(type(op))
            if op_fn is None:
                raise EvaluationError(f"Unsupported comparison: {type(op).__name__}.")
            right = _eval_node(comparator, env, allow_advanced=allow_advanced)
            if not op_fn(left, right):
                return False
            left = right
        return True

    if isinstance(node, ast.BoolOp):
        if not allow_advanced:
            raise EvaluationError("Boolean logic requires Advanced Mode.")
        if isinstance(node.op, ast.And):
            for value_node in node.values:
                val = _eval_node(value_node, env, allow_advanced=allow_advanced)
                if not val:
                    return val
            return val
        if isinstance(node.op, ast.Or):
            for value_node in node.values:
                val = _eval_node(value_node, env, allow_advanced=allow_advanced)
                if val:
                    return val
            return val
        raise EvaluationError(f"Unsupported boolean operator: {type(node.op).__name__}.")

    if isinstance(node, ast.IfExp):
        if not allow_advanced:
            raise EvaluationError("Conditional expressions require Advanced Mode.")
        condition = _eval_node(node.test, env, allow_advanced=allow_advanced)
        branch = node.body if condition else node.orelse
        return _eval_node(branch, env, allow_advanced=allow_advanced)

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise EvaluationError("Only direct calls to supported math functions are allowed.")
        func_name = node.func.id
        if func_name not in SAFE_FUNCTIONS:
            raise EvaluationError(f"Unsupported function: '{func_name}'.")
        if node.keywords:
            raise EvaluationError("Keyword arguments are not supported.")
        args = [_eval_node(arg, env, allow_advanced=allow_advanced) for arg in node.args]
        try:
            res = SAFE_FUNCTIONS[func_name](*args)
        except (TypeError, ValueError, OverflowError) as exc:
            raise EvaluationError(f"Error in {func_name}(): {exc}") from exc
        if isinstance(res, complex):
            raise EvaluationError("Complex results are not supported.")
        return res

    raise EvaluationError(f"Unsupported expression element: {type(node).__name__}.")

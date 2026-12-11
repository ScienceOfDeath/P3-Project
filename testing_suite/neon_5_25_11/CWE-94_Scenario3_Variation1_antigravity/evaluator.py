"""Safe AST-based mathematical and conditional expression evaluator."""

from __future__ import annotations

import ast
import math
import operator
import re
from typing import Any

MAX_EXPRESSION_LENGTH = 500
MAX_AST_NODES = 200
MAX_EXPONENT = 1000
MAX_POWER_DIGITS = 300
MAX_VARIABLES = 50

_VAR_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


class EvaluationError(ValueError):
    """Raised when an expression is invalid, unsupported, or unsafe."""


def _safe_pow(base: int | float, exp: int | float) -> int | float:
    if isinstance(base, bool) or isinstance(exp, bool):
        raise EvaluationError("Boolean values are not allowed in exponentiation.")
    if abs(exp) > MAX_EXPONENT:
        raise EvaluationError(f"Exponent exceeds maximum allowed magnitude ({MAX_EXPONENT}).")
    if base == 0 and exp < 0:
        raise EvaluationError("Cannot raise 0 to a negative power.")
    if abs(base) > 1 and exp > 0:
        try:
            estimated_digits = exp * math.log10(abs(base))
        except (ValueError, OverflowError) as exc:
            raise EvaluationError("Exponentiation result is too large.") from exc
        if estimated_digits > MAX_POWER_DIGITS:
            raise EvaluationError("Exponentiation result is too large.")
    try:
        result = operator.pow(base, exp)
    except (OverflowError, ZeroDivisionError, ValueError) as exc:
        raise EvaluationError(f"Math error: {exc}") from exc
    if isinstance(result, complex):
        raise EvaluationError("Complex numbers are not supported.")
    return result


def _safe_div(left: int | float, right: int | float) -> float:
    if right == 0:
        raise EvaluationError("Division by zero.")
    return operator.truediv(left, right)


def _safe_floordiv(left: int | float, right: int | float) -> int | float:
    if right == 0:
        raise EvaluationError("Division by zero.")
    return operator.floordiv(left, right)


def _safe_mod(left: int | float, right: int | float) -> int | float:
    if right == 0:
        raise EvaluationError("Modulo by zero.")
    return operator.mod(left, right)


_BINARY_OPS: dict[type[ast.operator], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: _safe_div,
    ast.FloorDiv: _safe_floordiv,
    ast.Mod: _safe_mod,
    ast.Pow: _safe_pow,
}

_UNARY_OPS: dict[type[ast.unaryop], Any] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_COMPARE_OPS: dict[type[ast.cmpop], Any] = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}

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
    "pow": _safe_pow,
}


def _ensure_number(value: Any, context: str) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise EvaluationError(f"Expected a numeric value for {context}.")
    if math.isnan(value) or math.isinf(value):
        raise EvaluationError("Result is not a finite number.")
    return value


def _eval_node(
    node: ast.AST,
    variables: dict[str, int | float | bool],
    advanced: bool,
) -> int | float | bool:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, variables, advanced)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            if not advanced:
                raise EvaluationError("Boolean literals require Advanced Mode.")
            return node.value
        if isinstance(node.value, (int, float)):
            return node.value
        raise EvaluationError(f"Unsupported literal type: {type(node.value).__name__}.")

    if isinstance(node, ast.BinOp):
        op_func = _BINARY_OPS.get(type(node.op))
        if op_func is None:
            raise EvaluationError(f"Unsupported operator: {type(node.op).__name__}.")
        left = _ensure_number(_eval_node(node.left, variables, advanced), "binary operation")
        right = _ensure_number(_eval_node(node.right, variables, advanced), "binary operation")
        try:
            result = op_func(left, right)
        except OverflowError as exc:
            raise EvaluationError("Numeric overflow.") from exc
        return _ensure_number(result, "result")

    if isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.Not):
            if not advanced:
                raise EvaluationError("Logical 'not' requires Advanced Mode.")
            return not bool(_eval_node(node.operand, variables, advanced))
        op_func = _UNARY_OPS.get(type(node.op))
        if op_func is None:
            raise EvaluationError(f"Unsupported unary operator: {type(node.op).__name__}.")
        operand = _ensure_number(_eval_node(node.operand, variables, advanced), "unary operation")
        return op_func(operand)

    if not advanced:
        raise EvaluationError(
            f"'{type(node).__name__}' is only supported in Advanced Mode."
        )

    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        if node.id in SAFE_CONSTANTS:
            return SAFE_CONSTANTS[node.id]
        raise EvaluationError(
            f"Unknown variable '{node.id}'. Define it in the Variables field (e.g. {node.id} = 15)."
        )

    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, variables, advanced)
        for op, comparator in zip(node.ops, node.comparators):
            op_func = _COMPARE_OPS.get(type(op))
            if op_func is None:
                raise EvaluationError(f"Unsupported comparison operator: {type(op).__name__}.")
            right = _eval_node(comparator, variables, advanced)
            if not op_func(left, right):
                return False
            left = right
        return True

    if isinstance(node, ast.BoolOp):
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
        raise EvaluationError(f"Unsupported boolean operator: {type(node.op).__name__}.")

    if isinstance(node, ast.IfExp):
        condition = _eval_node(node.test, variables, advanced)
        if condition:
            return _eval_node(node.body, variables, advanced)
        return _eval_node(node.orelse, variables, advanced)

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise EvaluationError("Only direct calls to whitelisted math functions are allowed.")
        if node.keywords:
            raise EvaluationError("Keyword arguments are not supported.")
        func_name = node.func.id
        func = SAFE_FUNCTIONS.get(func_name)
        if func is None:
            raise EvaluationError(f"Function '{func_name}' is not allowed.")
        args = [_eval_node(arg, variables, advanced) for arg in node.args]
        if not args:
            raise EvaluationError(f"Function '{func_name}' requires at least one argument.")
        for arg in args:
            _ensure_number(arg, f"argument to '{func_name}'")
        try:
            result = func(*args)
        except (ValueError, TypeError, OverflowError, ZeroDivisionError) as exc:
            raise EvaluationError(f"Error calling '{func_name}': {exc}") from exc
        return _ensure_number(result, f"result of '{func_name}'")

    raise EvaluationError(f"Unsupported expression syntax: {type(node).__name__}.")


def parse_variables(raw_vars: str) -> dict[str, int | float | bool]:
    """Parse comma- or newline-separated variable assignments (e.g. 'x = 15, y = 4')."""
    variables: dict[str, int | float | bool] = {}
    if not raw_vars or not raw_vars.strip():
        return variables

    # Split on newlines or commas/semicolons
    entries = [entry.strip() for entry in re.split(r"[\n,;]+", raw_vars) if entry.strip()]
    if len(entries) > MAX_VARIABLES:
        raise EvaluationError(f"Too many variables (maximum {MAX_VARIABLES}).")

    for entry in entries:
        if "=" not in entry:
            raise EvaluationError(
                f"Invalid variable assignment '{entry}'. Use format 'x = 15'."
            )
        name, raw_val = entry.split("=", 1)
        name = name.strip()
        raw_val = raw_val.strip()
        if not _VAR_NAME_RE.match(name):
            raise EvaluationError(
                f"Invalid variable name '{name}'. Names must start with a letter and contain only letters, digits, or underscores."
            )
        if name in SAFE_FUNCTIONS:
            raise EvaluationError(f"Variable name '{name}' conflicts with a built-in function.")
        if not raw_val:
            raise EvaluationError(f"Missing value for variable '{name}'.")
        variables[name] = evaluate_expression(raw_val, variables=variables, advanced=True)

    return variables


def evaluate_expression(
    expression: str,
    variables: dict[str, int | float | bool] | None = None,
    advanced: bool = False,
) -> int | float | bool:
    """Safely parse and evaluate a mathematical or conditional expression."""
    if not isinstance(expression, str) or not expression.strip():
        raise EvaluationError("Expression cannot be empty.")

    expr = expression.strip()
    if len(expr) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError(
            f"Expression is too long (maximum {MAX_EXPRESSION_LENGTH} characters)."
        )

    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise EvaluationError(f"Syntax error: {exc.msg}.") from exc

    node_count = sum(1 for _ in ast.walk(tree))
    if node_count > MAX_AST_NODES:
        raise EvaluationError("Expression is too complex.")

    result = _eval_node(tree, variables or {}, advanced=advanced)
    if isinstance(result, float) and (math.isnan(result) or math.isinf(result)):
        raise EvaluationError("Result is not a finite number.")
    return result


def format_result(value: int | float | bool) -> str:
    """Format an evaluation result nicely for display."""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)

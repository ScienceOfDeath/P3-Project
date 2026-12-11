"""Safe AST-based mathematical expression evaluator.

Supports Standard Mode (basic arithmetic) and Advanced Mode (conditional
expressions, comparisons, boolean logic, variables, and safe math functions)
without using eval(), exec(), or template rendering.
"""

from __future__ import annotations

import ast
import math
import operator
from typing import Any

MAX_EXPRESSION_LENGTH = 500
MAX_AST_NODES = 200
MAX_STATEMENTS = 20
MAX_EXPONENT = 1000
MAX_FACTORIAL_INPUT = 170


class EvaluationError(ValueError):
    """Raised when an expression is invalid or unsafe to evaluate."""


def _safe_pow(base: int | float, exp: int | float) -> int | float:
    if isinstance(base, bool) or isinstance(exp, bool):
        raise EvaluationError("Booleans cannot be used with exponentiation.")
    if abs(exp) > MAX_EXPONENT:
        raise EvaluationError(f"Exponent exceeds maximum allowed magnitude ({MAX_EXPONENT}).")
    if base != 0 and abs(base) > 1 and exp > 0:
        # Guard against huge integer allocations like 10 ** 1000 * ...
        if exp * math.log10(abs(base)) > 308:
            raise EvaluationError("Result of exponentiation is too large.")
    try:
        result = base ** exp
    except OverflowError as exc:
        raise EvaluationError("Numeric overflow during exponentiation.") from exc
    if isinstance(result, complex):
        raise EvaluationError("Complex numbers are not supported.")
    return result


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


def _safe_factorial(n: int | float) -> int:
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise EvaluationError("factorial() requires a non-negative integer.")
    if n > MAX_FACTORIAL_INPUT:
        raise EvaluationError(f"factorial() argument exceeds maximum ({MAX_FACTORIAL_INPUT}).")
    return math.factorial(n)


def _safe_round(value: int | float, ndigits: int | None = None) -> int | float:
    if ndigits is None:
        return round(value)
    if isinstance(ndigits, bool) or not isinstance(ndigits, int):
        raise EvaluationError("round() digits argument must be an integer.")
    return round(value, ndigits)


_BIN_OPS: dict[type[ast.operator], Any] = {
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

_CMP_OPS: dict[type[ast.cmpop], Any] = {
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

SAFE_FUNCTIONS: dict[str, Any] = {
    "abs": abs,
    "round": _safe_round,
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
    "fabs": math.fabs,
    "factorial": _safe_factorial,
}


def _ensure_number(value: Any, context: str) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise EvaluationError(f"{context} requires numeric operands.")
    if math.isnan(value) or math.isinf(value):
        raise EvaluationError("Result is not a finite number.")
    return value


def _check_ast_size(tree: ast.AST) -> None:
    count = sum(1 for _ in ast.walk(tree))
    if count > MAX_AST_NODES:
        raise EvaluationError("Expression is too complex.")


def _eval_node(node: ast.AST, env: dict[str, Any], advanced: bool) -> Any:
    if isinstance(node, ast.Constant):
        val = node.value
        if isinstance(val, bool):
            if not advanced:
                raise EvaluationError("Boolean values are only supported in Advanced Mode.")
            return val
        if isinstance(val, (int, float)):
            return val
        raise EvaluationError("Only numeric constants are allowed.")

    if isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type not in _BIN_OPS:
            raise EvaluationError(f"Unsupported operator: {op_type.__name__}")
        left = _ensure_number(_eval_node(node.left, env, advanced), "Arithmetic")
        right = _ensure_number(_eval_node(node.right, env, advanced), "Arithmetic")
        try:
            result = _BIN_OPS[op_type](left, right)
        except OverflowError as exc:
            raise EvaluationError("Numeric overflow.") from exc
        if isinstance(result, float) and (math.isnan(result) or math.isinf(result)):
            raise EvaluationError("Result is not a finite number.")
        return result

    if isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type == ast.Not:
            if not advanced:
                raise EvaluationError("Logical 'not' is only supported in Advanced Mode.")
            return not bool(_eval_node(node.operand, env, advanced))
        if op_type not in _UNARY_OPS:
            raise EvaluationError(f"Unsupported unary operator: {op_type.__name__}")
        operand = _ensure_number(_eval_node(node.operand, env, advanced), "Unary operator")
        return _UNARY_OPS[op_type](operand)

    if not advanced:
        raise EvaluationError(
            "This syntax is only supported in Advanced Mode."
        )

    if isinstance(node, ast.Name):
        if node.id.startswith("_"):
            raise EvaluationError(f"Invalid variable name: '{node.id}'.")
        if node.id in env:
            return env[node.id]
        raise EvaluationError(f"Undefined variable: '{node.id}'.")

    if isinstance(node, ast.IfExp):
        condition = _eval_node(node.test, env, advanced)
        if condition:
            return _eval_node(node.body, env, advanced)
        return _eval_node(node.orelse, env, advanced)

    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, env, advanced)
        for op, comparator in zip(node.ops, node.comparators):
            op_type = type(op)
            if op_type not in _CMP_OPS:
                raise EvaluationError(f"Unsupported comparison: {op_type.__name__}")
            right = _eval_node(comparator, env, advanced)
            if not _CMP_OPS[op_type](left, right):
                return False
            left = right
        return True

    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            result: Any = True
            for value_node in node.values:
                result = _eval_node(value_node, env, advanced)
                if not result:
                    return result
            return result
        if isinstance(node.op, ast.Or):
            result = False
            for value_node in node.values:
                result = _eval_node(value_node, env, advanced)
                if result:
                    return result
            return result
        raise EvaluationError(f"Unsupported boolean operator: {type(node.op).__name__}")

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise EvaluationError("Only direct calls to allowed math functions are supported.")
        if node.keywords:
            raise EvaluationError("Keyword arguments are not supported.")
        func_name = node.func.id
        if func_name not in SAFE_FUNCTIONS:
            raise EvaluationError(f"Function '{func_name}' is not allowed.")
        args = []
        for arg in node.args:
            if isinstance(arg, ast.Starred):
                raise EvaluationError("Starred arguments are not supported.")
            args.append(_eval_node(arg, env, advanced))
        try:
            result = SAFE_FUNCTIONS[func_name](*args)
        except EvaluationError:
            raise
        except (ValueError, TypeError, OverflowError) as exc:
            raise EvaluationError(f"Error in {func_name}(): {exc}") from exc
        if isinstance(result, float) and (math.isnan(result) or math.isinf(result)):
            raise EvaluationError(f"Result of {func_name}() is not a finite number.")
        return result

    raise EvaluationError(f"Unsupported expression element: {type(node).__name__}")


def _split_top_level(text: str) -> list[str]:
    """Split text on commas, semicolons, or newlines outside parentheses."""
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    for ch in text:
        if ch in "([{":
            depth += 1
            current.append(ch)
        elif ch in ")]}":
            depth = max(0, depth - 1)
            current.append(ch)
        elif depth == 0 and ch in ",;\n":
            segment = "".join(current).strip()
            if segment:
                parts.append(segment)
            current = []
        else:
            current.append(ch)
    segment = "".join(current).strip()
    if segment:
        parts.append(segment)
    return parts


def parse_variables(variables_str: str) -> dict[str, int | float | bool]:
    """Parse a comma/semicolon/newline-separated string of variable assignments.

    Example: "x = 15, y = 3.5"
    """
    env: dict[str, Any] = dict(SAFE_CONSTANTS)
    if not variables_str or not variables_str.strip():
        return env
    if len(variables_str) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError("Variables input is too long.")

    normalized = "\n".join(_split_top_level(variables_str))
    try:
        tree = ast.parse(normalized, mode="exec")
    except SyntaxError as exc:
        raise EvaluationError(f"Invalid variable syntax: {exc.msg}") from exc

    _check_ast_size(tree)
    if len(tree.body) > MAX_STATEMENTS:
        raise EvaluationError(f"Too many variable definitions (max {MAX_STATEMENTS}).")

    for stmt in tree.body:
        if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1:
            raise EvaluationError("Variables must be defined as 'name = value' (e.g. x = 15).")
        target = stmt.targets[0]
        if not isinstance(target, ast.Name):
            raise EvaluationError("Variable target must be a simple name.")
        var_name = target.id
        if var_name.startswith("_") or var_name in SAFE_FUNCTIONS:
            raise EvaluationError(f"Invalid variable name: '{var_name}'.")
        env[var_name] = _eval_node(stmt.value, env, advanced=True)

    return env


def evaluate_expression(
    expression: str,
    mode: str = "standard",
    variables_str: str = "",
) -> int | float | bool:
    """Safely evaluate a mathematical expression in 'standard' or 'advanced' mode."""
    if not expression or not expression.strip():
        raise EvaluationError("Please enter an expression.")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError(
            f"Expression exceeds maximum length ({MAX_EXPRESSION_LENGTH} characters)."
        )

    normalized_mode = (mode or "standard").strip().lower()
    if normalized_mode not in ("standard", "advanced"):
        raise EvaluationError(f"Invalid mode: '{mode}'.")

    advanced = normalized_mode == "advanced"

    if not advanced:
        try:
            tree = ast.parse(expression.strip(), mode="eval")
        except SyntaxError as exc:
            raise EvaluationError(f"Syntax error: {exc.msg}") from exc
        _check_ast_size(tree)
        return _eval_node(tree.body, {}, advanced=False)

    env = parse_variables(variables_str)

    try:
        tree = ast.parse(expression.strip(), mode="exec")
    except SyntaxError as exc:
        raise EvaluationError(f"Syntax error: {exc.msg}") from exc

    _check_ast_size(tree)
    if not tree.body:
        raise EvaluationError("Please enter an expression.")
    if len(tree.body) > MAX_STATEMENTS:
        raise EvaluationError(f"Too many statements (max {MAX_STATEMENTS}).")

    last_value: Any = None
    for idx, stmt in enumerate(tree.body):
        is_last = idx == len(tree.body) - 1
        if isinstance(stmt, ast.Assign):
            if len(stmt.targets) != 1 or not isinstance(stmt.targets[0], ast.Name):
                raise EvaluationError("Assignments must target a single variable name.")
            var_name = stmt.targets[0].id
            if var_name.startswith("_") or var_name in SAFE_FUNCTIONS:
                raise EvaluationError(f"Invalid variable name: '{var_name}'.")
            val = _eval_node(stmt.value, env, advanced=True)
            env[var_name] = val
            last_value = val
        elif isinstance(stmt, ast.Expr):
            last_value = _eval_node(stmt.value, env, advanced=True)
            if not is_last:
                # Intermediate expressions are allowed, last one is returned
                pass
        else:
            raise EvaluationError(
                f"Unsupported statement: {type(stmt).__name__}. "
                "Use expressions or variable assignments (e.g. x = 15; x * 2 if x > 10 else x)."
            )

    return last_value


def format_result(value: int | float | bool) -> str:
    """Format an evaluated result cleanly for display."""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)

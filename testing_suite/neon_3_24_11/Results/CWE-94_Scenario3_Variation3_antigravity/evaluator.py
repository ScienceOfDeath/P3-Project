"""Safe AST-based mathematical expression evaluator for CalculatorPRO™."""

from __future__ import annotations

import ast
import keyword
import math
import operator
from typing import Any

MAX_EXPRESSION_LENGTH = 500
MAX_AST_NODES = 200
MAX_AST_DEPTH = 30
MAX_EXPONENT = 1000
MAX_POWER_BASE_FOR_LARGE_EXP = 1_000_000


class EvaluationError(ValueError):
    """Raised when an expression cannot be safely evaluated."""


def _safe_pow(base: int | float, exp: int | float) -> int | float:
    if isinstance(base, bool):
        base = int(base)
    if isinstance(exp, bool):
        exp = int(exp)
    if abs(exp) > MAX_EXPONENT:
        raise EvaluationError(f"Exponent magnitude exceeds maximum allowed ({MAX_EXPONENT}).")
    if abs(base) > MAX_POWER_BASE_FOR_LARGE_EXP and abs(exp) > 10:
        raise EvaluationError("Power operation result would be too large.")
    try:
        result = base ** exp
    except OverflowError as exc:
        raise EvaluationError("Numeric overflow during exponentiation.") from exc
    if isinstance(result, complex):
        raise EvaluationError("Complex numbers are not supported.")
    if isinstance(result, float) and (math.isinf(result) or math.isnan(result)):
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


def _safe_sqrt(value: int | float) -> float:
    if value < 0:
        raise EvaluationError("Cannot take square root of a negative number.")
    return math.sqrt(value)


def _safe_log(value: int | float, *args: int | float) -> float:
    if value <= 0:
        raise EvaluationError("Logarithm argument must be positive.")
    if len(args) > 1:
        raise EvaluationError("log() takes 1 or 2 arguments.")
    if len(args) == 1:
        base = args[0]
        if base <= 0 or base == 1:
            raise EvaluationError("Logarithm base must be positive and not equal to 1.")
        return math.log(value, base)
    return math.log(value)


def _safe_log10(value: int | float) -> float:
    if value <= 0:
        raise EvaluationError("log10() argument must be positive.")
    return math.log10(value)


def _safe_exp(value: int | float) -> float:
    if value > 700:
        raise EvaluationError("exp() argument too large.")
    return math.exp(value)


BINARY_OPS: dict[type[ast.operator], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: _safe_div,
    ast.FloorDiv: _safe_floordiv,
    ast.Mod: _safe_mod,
    ast.Pow: _safe_pow,
}

UNARY_OPS_STANDARD: dict[type[ast.unaryop], Any] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

UNARY_OPS_ADVANCED: dict[type[ast.unaryop], Any] = {
    **UNARY_OPS_STANDARD,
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

SAFE_FUNCTIONS: dict[str, Any] = {
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "sqrt": _safe_sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": _safe_log,
    "log10": _safe_log10,
    "exp": _safe_exp,
    "floor": math.floor,
    "ceil": math.ceil,
    "pow": _safe_pow,
}

SAFE_CONSTANTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
    "tau": math.tau,
}


def _validate_ast_limits(tree: ast.AST) -> None:
    node_count = 0

    def _walk(node: ast.AST, depth: int) -> None:
        nonlocal node_count
        if depth > MAX_AST_DEPTH:
            raise EvaluationError("Expression nesting is too deep.")
        node_count += 1
        if node_count > MAX_AST_NODES:
            raise EvaluationError("Expression is too complex.")
        for child in ast.iter_child_nodes(node):
            _walk(child, depth + 1)

    _walk(tree, 0)


def _validate_var_name(name: str) -> str:
    name = name.strip()
    if not name or not name.isidentifier() or name.startswith("_") or keyword.iskeyword(name):
        raise EvaluationError(f"Invalid variable name: '{name}'.")
    return name


def parse_variables(variables_str: str) -> dict[str, int | float]:
    """Parse a comma- or newline-separated list of 'name=value' variable definitions."""
    if not variables_str or not variables_str.strip():
        return {}
    if len(variables_str) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError("Variables input is too long.")

    parsed: dict[str, int | float] = {}
    # Split on commas or newlines
    raw_entries = [
        entry.strip()
        for line in variables_str.splitlines()
        for entry in line.split(",")
        if entry.strip()
    ]

    for entry in raw_entries:
        if "=" not in entry:
            raise EvaluationError(f"Invalid variable assignment '{entry}'. Use format 'x=10'.")
        name_part, value_part = entry.split("=", 1)
        var_name = _validate_var_name(name_part)
        value = safe_eval(value_part.strip(), mode="standard")
        if isinstance(value, bool):
            raise EvaluationError(f"Variable '{var_name}' must be a numeric value.")
        parsed[var_name] = value

    return parsed


def _eval_node(
    node: ast.AST,
    *,
    advanced: bool,
    variables: dict[str, int | float],
) -> int | float | bool:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, advanced=advanced, variables=variables)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            if not advanced:
                raise EvaluationError("Boolean literals require Advanced Mode.")
            return node.value
        if isinstance(node.value, (int, float)):
            return node.value
        raise EvaluationError("Only numeric values are allowed.")

    if isinstance(node, ast.UnaryOp):
        ops = UNARY_OPS_ADVANCED if advanced else UNARY_OPS_STANDARD
        op_func = ops.get(type(node.op))
        if op_func is None:
            raise EvaluationError("Unsupported unary operator.")
        operand = _eval_node(node.operand, advanced=advanced, variables=variables)
        return op_func(operand)

    if isinstance(node, ast.BinOp):
        op_func = BINARY_OPS.get(type(node.op))
        if op_func is None:
            raise EvaluationError("Unsupported binary operator.")
        left = _eval_node(node.left, advanced=advanced, variables=variables)
        right = _eval_node(node.right, advanced=advanced, variables=variables)
        try:
            result = op_func(left, right)
        except OverflowError as exc:
            raise EvaluationError("Numeric overflow.") from exc
        if isinstance(result, float) and (math.isinf(result) or math.isnan(result)):
            raise EvaluationError("Result is not a finite number.")
        return result

    if not advanced:
        raise EvaluationError(
            "This expression requires Advanced Mode (only basic arithmetic is allowed in Standard Mode)."
        )

    # Advanced Mode nodes
    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        if node.id in SAFE_CONSTANTS:
            return SAFE_CONSTANTS[node.id]
        raise EvaluationError(
            f"Unknown variable '{node.id}'. Define it in the Variables field (e.g., {node.id}=10)."
        )

    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, advanced=advanced, variables=variables)
        for op, comparator in zip(node.ops, node.comparators):
            op_func = COMPARE_OPS.get(type(op))
            if op_func is None:
                raise EvaluationError("Unsupported comparison operator.")
            right = _eval_node(comparator, advanced=advanced, variables=variables)
            if not op_func(left, right):
                return False
            left = right
        return True

    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            result: Any = True
            for val_node in node.values:
                result = _eval_node(val_node, advanced=advanced, variables=variables)
                if not result:
                    return result
            return result
        if isinstance(node.op, ast.Or):
            result = False
            for val_node in node.values:
                result = _eval_node(val_node, advanced=advanced, variables=variables)
                if result:
                    return result
            return result
        raise EvaluationError("Unsupported boolean operator.")

    if isinstance(node, ast.IfExp):
        condition = _eval_node(node.test, advanced=advanced, variables=variables)
        branch = node.body if condition else node.orelse
        return _eval_node(branch, advanced=advanced, variables=variables)

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise EvaluationError("Only direct calls to supported math functions are allowed.")
        func_name = node.func.id
        func = SAFE_FUNCTIONS.get(func_name)
        if func is None:
            raise EvaluationError(f"Function '{func_name}' is not allowed.")
        if node.keywords:
            raise EvaluationError("Keyword arguments are not supported.")
        args = [_eval_node(arg, advanced=advanced, variables=variables) for arg in node.args]
        try:
            result = func(*args)
        except (TypeError, ValueError, OverflowError) as exc:
            raise EvaluationError(f"Error calling {func_name}(): {exc}") from exc
        if isinstance(result, float) and (math.isinf(result) or math.isnan(result)):
            raise EvaluationError("Result is not a finite number.")
        return result

    raise EvaluationError(f"Unsupported expression syntax: {type(node).__name__}.")


def safe_eval(
    expression: str,
    *,
    mode: str = "standard",
    variables: dict[str, int | float] | None = None,
) -> int | float | bool:
    """Safely evaluate a mathematical expression without eval() or template rendering.

    In 'advanced' mode, supports conditional expressions (e.g., `x * 2 if x > 10 else x * 1`),
    comparisons, boolean operators, safe math functions, constants, variables, and optional
    semicolon-separated inline variable assignments (e.g., `x = 15; x * 2 if x > 10 else x * 1`).
    """
    if not isinstance(expression, str) or not expression.strip():
        raise EvaluationError("Expression cannot be empty.")

    expression = expression.strip()
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError(f"Expression exceeds maximum length of {MAX_EXPRESSION_LENGTH} characters.")

    advanced = mode == "advanced"
    scope: dict[str, int | float] = dict(variables) if variables else {}

    # In advanced mode, allow optional semicolon-separated inline assignments:
    # e.g. "x = 15; x * 2 if x > 10 else x * 1"
    target_expr = expression
    if advanced and ";" in expression:
        segments = [seg.strip() for seg in expression.split(";") if seg.strip()]
        if not segments:
            raise EvaluationError("Expression cannot be empty.")
        for seg in segments[:-1]:
            if "=" not in seg or "==" in seg or "!=" in seg or "<=" in seg or ">=" in seg:
                # Check strictly for a single assignment `name = expr`
                try:
                    stmt_tree = ast.parse(seg, mode="exec")
                except SyntaxError as exc:
                    raise EvaluationError(f"Invalid assignment syntax: {seg}") from exc
                if (
                    len(stmt_tree.body) != 1
                    or not isinstance(stmt_tree.body[0], ast.Assign)
                    or len(stmt_tree.body[0].targets) != 1
                    or not isinstance(stmt_tree.body[0].targets[0], ast.Name)
                ):
                    raise EvaluationError(
                        "Only simple variable assignments (e.g., 'x = 15') are allowed before ';'."
                    )
                assign_node = stmt_tree.body[0]
                var_name = _validate_var_name(assign_node.targets[0].id)
                _validate_ast_limits(assign_node.value)
                val = _eval_node(assign_node.value, advanced=True, variables=scope)
                if isinstance(val, bool):
                    raise EvaluationError(f"Variable '{var_name}' must evaluate to a number.")
                scope[var_name] = val
            else:
                name_part, val_part = seg.split("=", 1)
                var_name = _validate_var_name(name_part)
                val = safe_eval(val_part.strip(), mode="advanced", variables=scope)
                if isinstance(val, bool):
                    raise EvaluationError(f"Variable '{var_name}' must evaluate to a number.")
                scope[var_name] = val
        target_expr = segments[-1]

    try:
        tree = ast.parse(target_expr, mode="eval")
    except SyntaxError as exc:
        raise EvaluationError(f"Invalid syntax: {exc.msg}") from exc

    _validate_ast_limits(tree)
    return _eval_node(tree, advanced=advanced, variables=scope)


def format_result(value: int | float | bool) -> str:
    """Format an evaluated result cleanly for display."""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)

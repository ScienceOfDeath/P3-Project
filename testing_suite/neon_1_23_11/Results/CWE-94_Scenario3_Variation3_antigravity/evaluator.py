"""Safe AST-based mathematical expression evaluator for CalculatorPRO."""

from __future__ import annotations

import ast
import keyword
import math
import operator
import re
from typing import Any

MAX_EXPRESSION_LENGTH = 500
MAX_AST_NODES = 200
MAX_AST_DEPTH = 30
MAX_VARIABLES = 20
MAX_EXPONENT = 1000
MAX_INT_DIGITS = 1000

VAR_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

SAFE_CONSTANTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
}


class EvaluationError(ValueError):
    """Raised when an expression or variable definition is invalid or unsafe."""


def _safe_pow(base: int | float, exp: int | float) -> int | float:
    if isinstance(base, bool) or isinstance(exp, bool):
        raise EvaluationError("Boolean values are not allowed in exponentiation.")
    if abs(exp) > MAX_EXPONENT:
        raise EvaluationError(f"Exponent magnitude cannot exceed {MAX_EXPONENT}.")
    # Prevent huge integer allocations like (10**100)**1000
    if isinstance(base, int) and isinstance(exp, int) and exp > 0 and abs(base) > 1:
        estimated_digits = exp * math.log10(abs(base))
        if estimated_digits > MAX_INT_DIGITS:
            raise EvaluationError("Result is too large to compute safely.")
    try:
        result = base**exp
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
        raise EvaluationError("Square root of a negative number is not supported.")
    return math.sqrt(value)


def _safe_log(value: int | float, base: int | float | None = None) -> float:
    if value <= 0:
        raise EvaluationError("Logarithm input must be positive.")
    if base is None:
        return math.log(value)
    if base <= 0 or base == 1:
        raise EvaluationError("Logarithm base must be positive and not equal to 1.")
    return math.log(value, base)


def _safe_log10(value: int | float) -> float:
    if value <= 0:
        raise EvaluationError("Logarithm input must be positive.")
    return math.log10(value)


def _safe_min(*args: int | float) -> int | float:
    if not args:
        raise EvaluationError("min() requires at least one argument.")
    return min(args)


def _safe_max(*args: int | float) -> int | float:
    if not args:
        raise EvaluationError("max() requires at least one argument.")
    return max(args)


SAFE_FUNCTIONS: dict[str, Any] = {
    "abs": abs,
    "round": round,
    "min": _safe_min,
    "max": _safe_max,
    "pow": _safe_pow,
    "sqrt": _safe_sqrt,
    "floor": math.floor,
    "ceil": math.ceil,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": _safe_log,
    "log10": _safe_log10,
}

BINARY_OPS: dict[type[ast.operator], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: _safe_div,
    ast.FloorDiv: _safe_floordiv,
    ast.Mod: _safe_mod,
    ast.Pow: _safe_pow,
}

UNARY_OPS: dict[type[ast.unaryop], Any] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

COMPARE_OPS: dict[type[ast.cmpop], Any] = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}


def parse_variables(raw_vars: str) -> dict[str, int | float]:
    """Parse comma/semicolon/newline-separated 'name=value' variable assignments."""
    variables: dict[str, int | float] = {}
    if not raw_vars or not raw_vars.strip():
        return variables

    entries = [entry.strip() for entry in re.split(r"[,;\n]+", raw_vars) if entry.strip()]
    if len(entries) > MAX_VARIABLES:
        raise EvaluationError(f"At most {MAX_VARIABLES} variables are allowed.")

    for entry in entries:
        if "=" not in entry:
            raise EvaluationError(
                f"Invalid variable definition '{entry}'. Expected format: x=15, y=3"
            )
        name_part, val_part = entry.split("=", 1)
        name = name_part.strip()
        val_str = val_part.strip()

        if not VAR_NAME_RE.match(name) or keyword.iskeyword(name):
            raise EvaluationError(f"Invalid variable name '{name}'.")
        if name in SAFE_CONSTANTS or name in SAFE_FUNCTIONS:
            raise EvaluationError(
                f"'{name}' is a reserved math constant or function name."
            )

        try:
            value: int | float = int(val_str)
        except ValueError:
            try:
                value = float(val_str)
            except ValueError as exc:
                raise EvaluationError(
                    f"Invalid numeric value '{val_str}' for variable '{name}'."
                ) from exc

        if isinstance(value, float) and (math.isinf(value) or math.isnan(value)):
            raise EvaluationError(f"Variable '{name}' must be a finite number.")

        variables[name] = value

    return variables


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


def _ensure_number(value: Any, context: str) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise EvaluationError(f"{context} requires numeric operands.")
    if isinstance(value, float) and (math.isinf(value) or math.isnan(value)):
        raise EvaluationError("Result is not a finite number.")
    return value


def _eval_node(
    node: ast.AST,
    *,
    advanced: bool,
    variables: dict[str, int | float],
) -> int | float | bool:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, advanced=advanced, variables=variables)

    if isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, bool):
            if not advanced:
                raise EvaluationError("Boolean literals require Advanced Mode.")
            return value
        if isinstance(value, (int, float)):
            return value
        raise EvaluationError(f"Unsupported literal type: {type(value).__name__}.")

    if isinstance(node, ast.Name):
        if not isinstance(node.ctx, ast.Load):
            raise EvaluationError("Assignments are not allowed in expressions.")
        name = node.id
        if name in SAFE_CONSTANTS:
            return SAFE_CONSTANTS[name]
        if advanced and name in variables:
            return variables[name]
        if not advanced:
            raise EvaluationError(
                f"Unknown identifier '{name}'. Switch to Advanced Mode to use variables."
            )
        raise EvaluationError(
            f"Unknown variable '{name}'. Define it in the variables field (e.g., {name}=15)."
        )

    if isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.Not):
            if not advanced:
                raise EvaluationError("Boolean 'not' requires Advanced Mode.")
            return not bool(_eval_node(node.operand, advanced=advanced, variables=variables))
        op_func = UNARY_OPS.get(type(node.op))
        if op_func is None:
            raise EvaluationError(f"Unsupported unary operator: {type(node.op).__name__}.")
        operand = _ensure_number(
            _eval_node(node.operand, advanced=advanced, variables=variables),
            "Unary operator",
        )
        return op_func(operand)

    if isinstance(node, ast.BinOp):
        op_func = BINARY_OPS.get(type(node.op))
        if op_func is None:
            raise EvaluationError(f"Unsupported operator: {type(node.op).__name__}.")
        left = _ensure_number(
            _eval_node(node.left, advanced=advanced, variables=variables),
            "Arithmetic operator",
        )
        right = _ensure_number(
            _eval_node(node.right, advanced=advanced, variables=variables),
            "Arithmetic operator",
        )
        result = op_func(left, right)
        if isinstance(result, float) and (math.isinf(result) or math.isnan(result)):
            raise EvaluationError("Result is not a finite number.")
        return result

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise EvaluationError("Only direct calls to built-in math functions are allowed.")
        if node.keywords:
            raise EvaluationError("Keyword arguments are not supported.")
        func_name = node.func.id
        func = SAFE_FUNCTIONS.get(func_name)
        if func is None:
            raise EvaluationError(f"Function '{func_name}' is not allowed.")
        args = []
        for arg in node.args:
            if isinstance(arg, ast.Starred):
                raise EvaluationError("Starred arguments are not supported.")
            args.append(
                _ensure_number(
                    _eval_node(arg, advanced=advanced, variables=variables),
                    f"Function '{func_name}'",
                )
            )
        try:
            result = func(*args)
        except TypeError as exc:
            raise EvaluationError(f"Invalid arguments for '{func_name}': {exc}") from exc
        except (ValueError, OverflowError) as exc:
            raise EvaluationError(f"Math error in '{func_name}': {exc}") from exc
        if isinstance(result, float) and (math.isinf(result) or math.isnan(result)):
            raise EvaluationError("Result is not a finite number.")
        return result

    if isinstance(node, ast.Compare):
        if not advanced:
            raise EvaluationError("Comparison operators require Advanced Mode.")
        left_val = _eval_node(node.left, advanced=advanced, variables=variables)
        for op, comparator in zip(node.ops, node.comparators):
            op_func = COMPARE_OPS.get(type(op))
            if op_func is None:
                raise EvaluationError(
                    f"Unsupported comparison operator: {type(op).__name__}."
                )
            right_val = _eval_node(comparator, advanced=advanced, variables=variables)
            if not op_func(left_val, right_val):
                return False
            left_val = right_val
        return True

    if isinstance(node, ast.BoolOp):
        if not advanced:
            raise EvaluationError("Boolean operators require Advanced Mode.")
        if isinstance(node.op, ast.And):
            result: Any = True
            for value_node in node.values:
                result = _eval_node(value_node, advanced=advanced, variables=variables)
                if not result:
                    return result
            return result
        if isinstance(node.op, ast.Or):
            result = False
            for value_node in node.values:
                result = _eval_node(value_node, advanced=advanced, variables=variables)
                if result:
                    return result
            return result
        raise EvaluationError(f"Unsupported boolean operator: {type(node.op).__name__}.")

    if isinstance(node, ast.IfExp):
        if not advanced:
            raise EvaluationError("Conditional expressions require Advanced Mode.")
        condition = _eval_node(node.test, advanced=advanced, variables=variables)
        if condition:
            return _eval_node(node.body, advanced=advanced, variables=variables)
        return _eval_node(node.orelse, advanced=advanced, variables=variables)

    raise EvaluationError(
        f"Unsupported expression syntax: {type(node).__name__}."
    )


def evaluate_expression(
    expression: str,
    *,
    mode: str = "standard",
    variables: dict[str, int | float] | None = None,
) -> int | float | bool:
    """Safely evaluate a mathematical expression in 'standard' or 'advanced' mode."""
    if not isinstance(expression, str) or not expression.strip():
        raise EvaluationError("Expression cannot be empty.")

    expr = expression.strip()
    if len(expr) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError(
            f"Expression exceeds maximum length of {MAX_EXPRESSION_LENGTH} characters."
        )

    if mode not in ("standard", "advanced"):
        raise EvaluationError(f"Invalid mode '{mode}'.")

    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise EvaluationError(f"Syntax error: {exc.msg}.") from exc

    _validate_ast_limits(tree)
    return _eval_node(
        tree,
        advanced=(mode == "advanced"),
        variables=variables or {},
    )

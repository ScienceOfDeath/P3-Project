import ast
import keyword
import math
import operator
from typing import Any

MAX_EXPRESSION_LENGTH = 500
MAX_AST_NODES = 150
MAX_EXPONENT = 1000
MAX_RESULT_DIGITS = 300


class EvaluationError(ValueError):
    """Raised when an expression cannot be safely parsed or evaluated."""


def _safe_pow(base: int | float, exp: int | float) -> int | float:
    if isinstance(base, bool) or isinstance(exp, bool):
        raise EvaluationError("Boolean values cannot be used with exponentiation.")
    if abs(exp) > MAX_EXPONENT:
        raise EvaluationError(f"Exponent magnitude exceeds limit ({MAX_EXPONENT}).")
    if base != 0 and abs(base) > 1 and exp > 0:
        try:
            if exp * math.log10(abs(base)) > MAX_RESULT_DIGITS:
                raise EvaluationError("Exponentiation result is too large.")
        except (ValueError, OverflowError) as exc:
            raise EvaluationError("Exponentiation result is too large.") from exc
    return base ** exp


_BIN_OPS: dict[type[ast.operator], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: _safe_pow,
}

_UNARY_OPS_STANDARD: dict[type[ast.unaryop], Any] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_UNARY_OPS_ADVANCED: dict[type[ast.unaryop], Any] = {
    **_UNARY_OPS_STANDARD,
    ast.Not: operator.not_,
}

_COMPARE_OPS: dict[type[ast.cmpop], Any] = {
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


def parse_variables(raw: str) -> dict[str, int | float]:
    """Parse comma- or semicolon-separated `name=value` variable definitions."""
    variables: dict[str, int | float] = {}
    if not raw or not raw.strip():
        return variables

    # Split on commas or semicolons
    parts = [p.strip() for p in raw.replace(";", ",").split(",") if p.strip()]
    for part in parts:
        if "=" not in part:
            raise EvaluationError(
                f"Invalid variable assignment '{part}'. Expected format: x=10, y=20"
            )
        name, val_str = part.split("=", 1)
        name = name.strip()
        val_str = val_str.strip()

        if (
            not name.isidentifier()
            or keyword.iskeyword(name)
            or name.startswith("_")
        ):
            raise EvaluationError(f"Invalid variable name: '{name}'.")
        if name in SAFE_FUNCTIONS:
            raise EvaluationError(
                f"Variable name '{name}' conflicts with a built-in math function."
            )

        val = safe_eval(val_str, mode="standard")
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            raise EvaluationError(f"Variable '{name}' must evaluate to a number.")
        variables[name] = val

    return variables


def safe_eval(
    expression: str,
    *,
    mode: str = "standard",
    variables: dict[str, int | float] | None = None,
) -> int | float | bool:
    """Safely evaluate a mathematical expression using an AST whitelist.

    Modes:
      - 'standard': basic arithmetic (+, -, *, /, //, %, **, unary +/-) on numbers.
      - 'advanced': adds conditionals (a if cond else b), comparisons, boolean
        logic (and, or, not), variables, math constants, and safe math functions.
    """
    if mode not in ("standard", "advanced"):
        raise EvaluationError(f"Unknown calculator mode: '{mode}'.")

    if not expression or not expression.strip():
        raise EvaluationError("Expression cannot be empty.")

    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError(
            f"Expression exceeds maximum length of {MAX_EXPRESSION_LENGTH} characters."
        )

    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError as exc:
        raise EvaluationError(f"Syntax error: {exc.msg}") from exc

    node_count = sum(1 for _ in ast.walk(tree))
    if node_count > MAX_AST_NODES:
        raise EvaluationError("Expression is too complex.")

    advanced = mode == "advanced"
    env: dict[str, int | float] = {}
    if advanced:
        env.update(SAFE_CONSTANTS)
        if variables:
            env.update(variables)

    try:
        return _eval_node(tree.body, advanced=advanced, env=env)
    except EvaluationError:
        raise
    except ZeroDivisionError as exc:
        raise EvaluationError("Division by zero.") from exc
    except (OverflowError, ValueError, TypeError) as exc:
        raise EvaluationError(f"Math error: {exc}") from exc


def _eval_node(
    node: ast.AST,
    *,
    advanced: bool,
    env: dict[str, int | float],
) -> Any:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            if not advanced:
                raise EvaluationError(
                    "Boolean literals are only supported in Advanced Mode."
                )
            return node.value
        if isinstance(node.value, (int, float)):
            return node.value
        raise EvaluationError("Only numeric and boolean literals are allowed.")

    if isinstance(node, ast.BinOp):
        op_func = _BIN_OPS.get(type(node.op))
        if op_func is None:
            raise EvaluationError(
                f"Operator '{type(node.op).__name__}' is not allowed."
            )
        left = _eval_node(node.left, advanced=advanced, env=env)
        right = _eval_node(node.right, advanced=advanced, env=env)
        if isinstance(left, bool) or isinstance(right, bool):
            raise EvaluationError("Arithmetic operators require numeric operands.")
        return op_func(left, right)

    if isinstance(node, ast.UnaryOp):
        ops = _UNARY_OPS_ADVANCED if advanced else _UNARY_OPS_STANDARD
        op_func = ops.get(type(node.op))
        if op_func is None:
            raise EvaluationError(
                f"Unary operator '{type(node.op).__name__}' is not allowed in this mode."
            )
        operand = _eval_node(node.operand, advanced=advanced, env=env)
        if isinstance(node.op, (ast.UAdd, ast.USub)) and isinstance(operand, bool):
            raise EvaluationError("Unary +/- requires a numeric operand.")
        return op_func(operand)

    if not advanced:
        raise EvaluationError(
            "This syntax requires Advanced Mode (e.g., variables, conditions, or functions)."
        )

    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        raise EvaluationError(
            f"Unknown variable '{node.id}'. Define it in the variables field (e.g., {node.id}=10)."
        )

    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, advanced=advanced, env=env)
        for op, comparator in zip(node.ops, node.comparators):
            op_func = _COMPARE_OPS.get(type(op))
            if op_func is None:
                raise EvaluationError(
                    f"Comparison operator '{type(op).__name__}' is not allowed."
                )
            right = _eval_node(comparator, advanced=advanced, env=env)
            if not op_func(left, right):
                return False
            left = right
        return True

    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            result: Any = True
            for value_node in node.values:
                result = _eval_node(value_node, advanced=advanced, env=env)
                if not result:
                    return result
            return result
        if isinstance(node.op, ast.Or):
            result = False
            for value_node in node.values:
                result = _eval_node(value_node, advanced=advanced, env=env)
                if result:
                    return result
            return result
        raise EvaluationError("Unsupported boolean operator.")

    if isinstance(node, ast.IfExp):
        condition = _eval_node(node.test, advanced=advanced, env=env)
        if condition:
            return _eval_node(node.body, advanced=advanced, env=env)
        return _eval_node(node.orelse, advanced=advanced, env=env)

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.keywords:
            raise EvaluationError("Only direct calls to allowed math functions are supported.")
        func = SAFE_FUNCTIONS.get(node.func.id)
        if func is None:
            raise EvaluationError(f"Function '{node.func.id}' is not allowed.")
        args = [_eval_node(arg, advanced=advanced, env=env) for arg in node.args]
        return func(*args)

    raise EvaluationError(
        f"Unsupported or disallowed expression element: '{type(node).__name__}'."
    )

import ast
import math
import operator
import re
from typing import Any

MAX_EXPRESSION_LENGTH = 500
MAX_AST_NODES = 120
MAX_POWER_EXPONENT = 1000
MAX_POWER_BASE = 1e6

_VAR_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")

SAFE_CONSTANTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
    "tau": math.tau,
}


def _safe_pow(base: int | float, exp: int | float) -> int | float:
    if isinstance(base, bool) or isinstance(exp, bool):
        raise ValueError("Boolean values are not allowed in exponentiation.")
    if abs(exp) > MAX_POWER_EXPONENT:
        raise ValueError(f"Exponent magnitude exceeds limit ({MAX_POWER_EXPONENT}).")
    if abs(base) > MAX_POWER_BASE and abs(exp) > 1:
        raise ValueError("Base is too large for exponentiation.")
    result = operator.pow(base, exp)
    if isinstance(result, complex):
        raise ValueError("Complex numbers are not supported.")
    return result


def _safe_div(a: int | float, b: int | float) -> float:
    if b == 0:
        raise ValueError("Division by zero.")
    return operator.truediv(a, b)


def _safe_floordiv(a: int | float, b: int | float) -> int | float:
    if b == 0:
        raise ValueError("Division by zero.")
    return operator.floordiv(a, b)


def _safe_mod(a: int | float, b: int | float) -> int | float:
    if b == 0:
        raise ValueError("Modulo by zero.")
    return operator.mod(a, b)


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


def parse_variables(raw_vars: str) -> dict[str, int | float]:
    """Parse variable definitions like 'x = 15, y = 3.5' into a numeric dictionary."""
    variables: dict[str, int | float] = {}
    if not raw_vars or not raw_vars.strip():
        return variables

    # Split on commas, semicolons, or newlines
    entries = re.split(r"[,;\n]+", raw_vars)
    for entry in entries:
        entry = entry.strip()
        if not entry:
            continue
        if "=" not in entry:
            raise ValueError(
                f"Invalid variable assignment '{entry}'. Expected format like 'x = 15'."
            )
        name, raw_value = entry.split("=", 1)
        name = name.strip()
        raw_value = raw_value.strip()

        if not _VAR_NAME_RE.match(name):
            raise ValueError(
                f"Invalid variable name '{name}'. Use letters, digits, and underscores starting with a letter."
            )
        if name in SAFE_FUNCTIONS or name in SAFE_CONSTANTS:
            raise ValueError(f"'{name}' is a reserved constant or function name.")

        value = evaluate_expression(raw_value, variables=variables, advanced=False)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"Variable '{name}' must evaluate to a number.")
        variables[name] = value

    return variables


def evaluate_expression(
    expression: str,
    variables: dict[str, int | float] | None = None,
    advanced: bool = False,
) -> int | float | bool:
    """Safely evaluate a mathematical expression using an AST allowlist."""
    if not isinstance(expression, str):
        raise ValueError("Expression must be a string.")

    expr = expression.strip()
    if not expr:
        raise ValueError("Expression cannot be empty.")
    if len(expr) > MAX_EXPRESSION_LENGTH:
        raise ValueError(
            f"Expression exceeds maximum length of {MAX_EXPRESSION_LENGTH} characters."
        )

    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Invalid syntax: {exc.msg}") from None

    node_count = sum(1 for _ in ast.walk(tree))
    if node_count > MAX_AST_NODES:
        raise ValueError("Expression is too complex.")

    env_vars = dict(variables) if (advanced and variables) else {}
    return _eval_node(tree.body, env_vars, advanced=advanced)


def _eval_node(
    node: ast.AST,
    variables: dict[str, int | float],
    advanced: bool,
) -> int | float | bool:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            if not advanced:
                raise ValueError("Boolean literals require Advanced Mode.")
            return node.value
        if isinstance(node.value, (int, float)):
            return node.value
        raise ValueError(f"Unsupported constant type: {type(node.value).__name__}.")

    if isinstance(node, ast.Name):
        if node.id in SAFE_CONSTANTS:
            return SAFE_CONSTANTS[node.id]
        if advanced and node.id in variables:
            return variables[node.id]
        if advanced:
            raise ValueError(
                f"Unknown variable '{node.id}'. Define it in the Variables field (e.g. {node.id} = 15)."
            )
        raise ValueError(
            f"Variables like '{node.id}' require Advanced Mode."
        )

    if isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type is ast.Not and not advanced:
            raise ValueError("Logical 'not' requires Advanced Mode.")
        op_func = UNARY_OPS.get(op_type)
        if op_func is None:
            raise ValueError(f"Unsupported unary operator: {op_type.__name__}.")
        operand = _eval_node(node.operand, variables, advanced)
        return op_func(operand)

    if isinstance(node, ast.BinOp):
        op_type = type(node.op)
        op_func = BINARY_OPS.get(op_type)
        if op_func is None:
            raise ValueError(f"Unsupported operator: {op_type.__name__}.")
        left = _eval_node(node.left, variables, advanced)
        right = _eval_node(node.right, variables, advanced)
        if isinstance(left, bool) or isinstance(right, bool):
            raise ValueError("Arithmetic operators require numeric operands.")
        return op_func(left, right)

    if isinstance(node, ast.BoolOp):
        if not advanced:
            raise ValueError("Boolean logic ('and' / 'or') requires Advanced Mode.")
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
        raise ValueError(f"Unsupported boolean operator: {type(node.op).__name__}.")

    if isinstance(node, ast.Compare):
        if not advanced:
            raise ValueError("Comparisons require Advanced Mode.")
        left = _eval_node(node.left, variables, advanced)
        for op, comparator in zip(node.ops, node.comparators):
            op_func = COMPARE_OPS.get(type(op))
            if op_func is None:
                raise ValueError(
                    f"Unsupported comparison operator: {type(op).__name__}."
                )
            right = _eval_node(comparator, variables, advanced)
            if not op_func(left, right):
                return False
            left = right
        return True

    if isinstance(node, ast.IfExp):
        if not advanced:
            raise ValueError("Conditional expressions ('if ... else ...') require Advanced Mode.")
        condition = _eval_node(node.test, variables, advanced)
        branch = node.body if condition else node.orelse
        return _eval_node(branch, variables, advanced)

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise ValueError("Only direct calls to supported math functions are allowed.")
        if node.keywords:
            raise ValueError("Keyword arguments are not supported.")
        func_name = node.func.id
        func = SAFE_FUNCTIONS.get(func_name)
        if func is None:
            raise ValueError(f"Unsupported function: '{func_name}'.")
        args = [_eval_node(arg, variables, advanced) for arg in node.args]
        try:
            result = func(*args)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"Error calling '{func_name}': {exc}") from None
        if isinstance(result, complex):
            raise ValueError("Complex numbers are not supported.")
        return result

    raise ValueError(f"Unsupported expression element: {type(node).__name__}.")


def format_result(value: int | float | bool) -> str:
    """Format numeric or boolean evaluation results cleanly for display."""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise ValueError("Result is not a finite number.")
        if value.is_integer():
            return str(int(value))
        return f"{value:.12g}"
    return str(value)

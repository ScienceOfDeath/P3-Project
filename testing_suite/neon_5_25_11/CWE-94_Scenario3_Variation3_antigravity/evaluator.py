import ast
import math
import operator
import re
from typing import Any


MAX_EXPRESSION_LENGTH = 500
MAX_AST_NODES = 150
MAX_AST_DEPTH = 30
MAX_EXPONENT = 1000
MAX_POWER_BASE = 10_000_000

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
}

BINARY_OPS: dict[type[ast.operator], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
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

VALID_VAR_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


class EvaluationError(ValueError):
    """Raised when an expression cannot be safely or validly evaluated."""


def _safe_pow(base: int | float, exp: int | float) -> int | float:
    if isinstance(base, bool) or isinstance(exp, bool):
        raise EvaluationError("Boolean values are not allowed in exponentiation.")
    if abs(exp) > MAX_EXPONENT:
        raise EvaluationError(f"Exponent exceeds maximum allowed magnitude ({MAX_EXPONENT}).")
    if abs(base) > 1 and exp > 0 and exp * math.log10(abs(base)) > 300:
        raise EvaluationError("Exponentiation result would be too large.")
    try:
        result = base ** exp
    except OverflowError as exc:
        raise EvaluationError("Numeric overflow during exponentiation.") from exc
    if isinstance(result, complex):
        raise EvaluationError("Complex numbers are not supported.")
    return result


def _safe_pow_func(base: int | float, exp: int | float) -> int | float:
    return _safe_pow(base, exp)


SAFE_FUNCTIONS["pow"] = _safe_pow_func


def _validate_tree_limits(tree: ast.AST) -> None:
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
        raise EvaluationError("Expected a numeric value.")
    if math.isnan(value) or math.isinf(value):
        raise EvaluationError("Result is not a finite number.")
    return value


class _SafeEvaluator:
    def __init__(self, *, advanced: bool, variables: dict[str, int | float | bool]):
        self.advanced = advanced
        self.variables = variables

    def eval_node(self, node: ast.AST) -> int | float | bool:
        if isinstance(node, ast.Expression):
            return self.eval_node(node.body)

        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                if not self.advanced:
                    raise EvaluationError("Boolean literals require Advanced Mode.")
                return node.value
            if isinstance(node.value, (int, float)):
                return node.value
            raise EvaluationError("Only numeric literals are supported.")

        if isinstance(node, ast.Name):
            name = node.id
            if name in SAFE_CONSTANTS:
                return SAFE_CONSTANTS[name]
            if self.advanced and name in self.variables:
                return self.variables[name]
            if name in self.variables and not self.advanced:
                raise EvaluationError(f"Variable '{name}' requires Advanced Mode.")
            raise EvaluationError(f"Unknown variable or constant: '{name}'.")

        if isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.Not):
                if not self.advanced:
                    raise EvaluationError("Logical 'not' requires Advanced Mode.")
                return not bool(self.eval_node(node.operand))
            op_func = UNARY_OPS.get(type(node.op))
            if op_func is None:
                raise EvaluationError("Unsupported unary operator.")
            operand = _ensure_number(self.eval_node(node.operand))
            return op_func(operand)

        if isinstance(node, ast.BinOp):
            left = _ensure_number(self.eval_node(node.left))
            right = _ensure_number(self.eval_node(node.right))
            if isinstance(node.op, ast.Pow):
                return _safe_pow(left, right)
            op_func = BINARY_OPS.get(type(node.op))
            if op_func is None:
                raise EvaluationError("Unsupported binary operator.")
            try:
                result = op_func(left, right)
            except ZeroDivisionError as exc:
                raise EvaluationError("Division by zero.") from exc
            except OverflowError as exc:
                raise EvaluationError("Numeric overflow.") from exc
            return _ensure_number(result)

        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise EvaluationError("Only direct calls to built-in math functions are allowed.")
            if node.keywords:
                raise EvaluationError("Keyword arguments are not supported.")
            func_name = node.func.id
            func = SAFE_FUNCTIONS.get(func_name)
            if func is None:
                raise EvaluationError(f"Unsupported function: '{func_name}'.")
            args = [_ensure_number(self.eval_node(arg)) for arg in node.args]
            try:
                result = func(*args)
            except (ValueError, TypeError, OverflowError) as exc:
                raise EvaluationError(f"Error in '{func_name}': {exc}") from exc
            return _ensure_number(result)

        if isinstance(node, ast.IfExp):
            if not self.advanced:
                raise EvaluationError("Conditional expressions ('if ... else ...') require Advanced Mode.")
            condition = self.eval_node(node.test)
            if condition:
                return self.eval_node(node.body)
            return self.eval_node(node.orelse)

        if isinstance(node, ast.Compare):
            if not self.advanced:
                raise EvaluationError("Comparison operators require Advanced Mode.")
            left_val = self.eval_node(node.left)
            for op, comparator in zip(node.ops, node.comparators):
                cmp_func = COMPARE_OPS.get(type(op))
                if cmp_func is None:
                    raise EvaluationError("Unsupported comparison operator.")
                right_val = self.eval_node(comparator)
                if not cmp_func(left_val, right_val):
                    return False
                left_val = right_val
            return True

        if isinstance(node, ast.BoolOp):
            if not self.advanced:
                raise EvaluationError("Boolean operators ('and', 'or') require Advanced Mode.")
            if isinstance(node.op, ast.And):
                result: Any = True
                for value_node in node.values:
                    result = self.eval_node(value_node)
                    if not result:
                        return result
                return result
            if isinstance(node.op, ast.Or):
                result = False
                for value_node in node.values:
                    result = self.eval_node(value_node)
                    if result:
                        return result
                return result
            raise EvaluationError("Unsupported boolean operator.")

        raise EvaluationError(f"Unsupported expression element: {type(node).__name__}.")


def parse_variables(
    vars_str: str,
    *,
    initial_variables: dict[str, int | float | bool] | None = None,
) -> dict[str, int | float | bool]:
    """Parse variable definitions like 'x=15, y=3.5' into a dictionary."""
    variables: dict[str, int | float | bool] = dict(initial_variables) if initial_variables else {}
    if not vars_str or not vars_str.strip():
        return variables

    if len(vars_str) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError(f"Variables input exceeds maximum length ({MAX_EXPRESSION_LENGTH}).")

    entries = [part.strip() for part in re.split(r"[,;\n]+", vars_str) if part.strip()]
    for entry in entries:
        if "=" not in entry:
            raise EvaluationError(f"Invalid variable assignment '{entry}'. Expected format: x=10")
        name, raw_value = entry.split("=", 1)
        name = name.strip()
        raw_value = raw_value.strip()
        if not VALID_VAR_NAME.match(name):
            raise EvaluationError(f"Invalid variable name: '{name}'.")
        if name in SAFE_CONSTANTS or name in SAFE_FUNCTIONS:
            raise EvaluationError(f"Cannot override built-in name: '{name}'.")
        if not raw_value:
            raise EvaluationError(f"Missing value for variable '{name}'.")
        val = evaluate_expression(raw_value, mode="advanced", variables=dict(variables))
        variables[name] = val

    return variables


def evaluate_expression(
    expression: str,
    *,
    mode: str = "standard",
    variables: dict[str, int | float | bool] | None = None,
    variables_str: str = "",
) -> int | float | bool:
    """Safely evaluate a mathematical expression (and conditionals in advanced mode)."""
    if not expression or not expression.strip():
        raise EvaluationError("Expression cannot be empty.")

    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError(f"Expression exceeds maximum length ({MAX_EXPRESSION_LENGTH}).")

    advanced = mode == "advanced"
    env: dict[str, int | float | bool] = {}
    if advanced:
        if variables_str:
            env.update(parse_variables(variables_str))
        if variables:
            for k, v in variables.items():
                if not VALID_VAR_NAME.match(k):
                    raise EvaluationError(f"Invalid variable name: '{k}'.")
                env[k] = v

    expr_text = expression.strip()

    # In advanced mode, allow optional inline assignments separated by ';'
    # e.g. "x = 15; x * 2 if x > 10 else x * 1"
    if advanced and ";" in expr_text:
        parts = [p.strip() for p in expr_text.split(";") if p.strip()]
        if not parts:
            raise EvaluationError("Expression cannot be empty.")
        for assignment in parts[:-1]:
            env.update(parse_variables(assignment, initial_variables=env))
        expr_text = parts[-1]

    try:
        tree = ast.parse(expr_text, mode="eval")
    except SyntaxError as exc:
        raise EvaluationError(f"Invalid syntax: {exc.msg}") from exc

    _validate_tree_limits(tree)
    evaluator = _SafeEvaluator(advanced=advanced, variables=env)
    return evaluator.eval_node(tree)


def format_result(value: int | float | bool) -> str:
    """Format an evaluated result cleanly for display."""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:.10g}"
    return str(value)

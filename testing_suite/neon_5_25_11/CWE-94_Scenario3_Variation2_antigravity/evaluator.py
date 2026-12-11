"""Safe AST-based mathematical expression evaluator.

Replaces unsafe template/code evaluation (such as render_template_string or eval)
with a strict AST whitelist supporting arithmetic, comparisons, boolean logic,
conditional expressions (ternary if/else), whitelisted math functions, and variables.
"""

import ast
import math
import operator
from typing import Any, Mapping, Optional

MAX_EXPRESSION_LENGTH = 500
MAX_AST_NODES = 200
MAX_EXPONENT = 1000
MAX_ABS_BASE_FOR_LARGE_EXP = 1e6


class EvaluationError(ValueError):
    """Raised when an expression is invalid, unsupported, or unsafe to evaluate."""


def _safe_pow(base: float, exp: float) -> float:
    if isinstance(base, bool):
        base = int(base)
    if isinstance(exp, bool):
        exp = int(exp)
    if abs(exp) > MAX_EXPONENT:
        raise EvaluationError(f"Exponent {exp} exceeds maximum allowed magnitude ({MAX_EXPONENT}).")
    if abs(base) > MAX_ABS_BASE_FOR_LARGE_EXP and abs(exp) > 100:
        raise EvaluationError("Power operation magnitude is too large.")
    if base < 0 and not float(exp).is_integer():
        raise EvaluationError("Cannot raise a negative number to a non-integer power.")
    try:
        result = operator.pow(base, exp)
    except OverflowError as exc:
        raise EvaluationError("Result overflowed numeric limits.") from exc
    if isinstance(result, complex):
        raise EvaluationError("Complex number results are not supported.")
    return result


_BINARY_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: _safe_pow,
}

_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_ADVANCED_UNARY_OPS = {
    **_UNARY_OPS,
    ast.Not: operator.not_,
}

_COMPARE_OPS = {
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


def parse_number(raw: str) -> int | float:
    """Parse a numeric string into an int or float, rejecting NaN/Infinity."""
    cleaned = raw.strip()
    if not cleaned:
        raise EvaluationError("Numeric value cannot be empty.")
    try:
        value = float(cleaned)
    except ValueError as exc:
        raise EvaluationError(f"Invalid number: '{cleaned}'.") from exc
    if math.isnan(value) or math.isinf(value):
        raise EvaluationError("NaN and Infinity are not allowed.")
    if value.is_integer() and "." not in cleaned and "e" not in cleaned.lower():
        return int(cleaned)
    return value


class _SafeEvaluator(ast.NodeVisitor):
    def __init__(self, variables: Mapping[str, int | float], advanced: bool) -> None:
        self._variables = dict(SAFE_CONSTANTS)
        self._variables.update(variables)
        self._advanced = advanced

    def evaluate(self, tree: ast.Expression) -> int | float | bool:
        return self.visit(tree.body)

    def generic_visit(self, node: ast.AST) -> Any:
        raise EvaluationError(f"Unsupported syntax: {type(node).__name__}.")

    def visit_Constant(self, node: ast.Constant) -> int | float | bool:
        if isinstance(node.value, bool):
            if not self._advanced:
                raise EvaluationError("Boolean literals require Advanced Mode.")
            return node.value
        if isinstance(node.value, (int, float)):
            if isinstance(node.value, float) and (math.isnan(node.value) or math.isinf(node.value)):
                raise EvaluationError("NaN and Infinity are not allowed.")
            return node.value
        raise EvaluationError(f"Unsupported literal type: {type(node.value).__name__}.")

    def visit_Name(self, node: ast.Name) -> int | float:
        if not isinstance(node.ctx, ast.Load):
            raise EvaluationError("Assignment is not allowed.")
        if node.id in self._variables:
            if node.id not in SAFE_CONSTANTS and not self._advanced:
                raise EvaluationError(f"Variable '{node.id}' requires Advanced Mode.")
            return self._variables[node.id]
        raise EvaluationError(f"Unknown variable: '{node.id}'.")

    def visit_BinOp(self, node: ast.BinOp) -> int | float:
        op_func = _BINARY_OPS.get(type(node.op))
        if op_func is None:
            raise EvaluationError(f"Unsupported binary operator: {type(node.op).__name__}.")
        left = self.visit(node.left)
        right = self.visit(node.right)
        try:
            result = op_func(left, right)
        except ZeroDivisionError as exc:
            raise EvaluationError("Division by zero.") from exc
        except OverflowError as exc:
            raise EvaluationError("Result overflowed numeric limits.") from exc
        return result

    def visit_UnaryOp(self, node: ast.UnaryOp) -> int | float | bool:
        ops = _ADVANCED_UNARY_OPS if self._advanced else _UNARY_OPS
        op_func = ops.get(type(node.op))
        if op_func is None:
            raise EvaluationError(f"Unsupported unary operator: {type(node.op).__name__}.")
        operand = self.visit(node.operand)
        return op_func(operand)

    def visit_Compare(self, node: ast.Compare) -> bool:
        if not self._advanced:
            raise EvaluationError("Comparisons require Advanced Mode.")
        left = self.visit(node.left)
        for op, comparator in zip(node.ops, node.comparators):
            op_func = _COMPARE_OPS.get(type(op))
            if op_func is None:
                raise EvaluationError(f"Unsupported comparison operator: {type(op).__name__}.")
            right = self.visit(comparator)
            if not op_func(left, right):
                return False
            left = right
        return True

    def visit_BoolOp(self, node: ast.BoolOp) -> Any:
        if not self._advanced:
            raise EvaluationError("Boolean operators require Advanced Mode.")
        if isinstance(node.op, ast.And):
            result: Any = True
            for value_node in node.values:
                result = self.visit(value_node)
                if not result:
                    return result
            return result
        if isinstance(node.op, ast.Or):
            result = False
            for value_node in node.values:
                result = self.visit(value_node)
                if result:
                    return result
            return result
        raise EvaluationError(f"Unsupported boolean operator: {type(node.op).__name__}.")

    def visit_IfExp(self, node: ast.IfExp) -> Any:
        if not self._advanced:
            raise EvaluationError("Conditional expressions (if/else) require Advanced Mode.")
        condition = self.visit(node.test)
        if condition:
            return self.visit(node.body)
        return self.visit(node.orelse)

    def visit_Call(self, node: ast.Call) -> int | float:
        if not isinstance(node.func, ast.Name) or node.func.id not in SAFE_FUNCTIONS:
            raise EvaluationError("Only whitelisted math functions are allowed.")
        if node.keywords:
            raise EvaluationError("Keyword arguments are not supported.")
        args = []
        for arg in node.args:
            if isinstance(arg, ast.Starred):
                raise EvaluationError("Starred arguments are not supported.")
            args.append(self.visit(arg))
        func = SAFE_FUNCTIONS[node.func.id]
        try:
            result = func(*args)
        except (TypeError, ValueError, OverflowError) as exc:
            raise EvaluationError(f"Error in {node.func.id}(): {exc}") from exc
        if isinstance(result, float) and (math.isnan(result) or math.isinf(result)):
            raise EvaluationError("Result is not a finite number.")
        return result


def safe_eval(
    expression: str,
    variables: Optional[Mapping[str, int | float]] = None,
    advanced: bool = False,
) -> int | float | bool:
    """Safely evaluate a mathematical expression using an AST whitelist.

    Args:
        expression: The mathematical expression string to evaluate.
        variables: Optional mapping of variable names (e.g. {'x': 15}) to numeric values.
        advanced: Whether to allow Advanced Mode features (conditions, comparisons,
            boolean operators, and user variables).

    Returns:
        The evaluated numeric or boolean result.

    Raises:
        EvaluationError: If the expression is empty, too complex, syntactically invalid,
            or contains disallowed constructs.
    """
    if not isinstance(expression, str) or not expression.strip():
        raise EvaluationError("Expression cannot be empty.")

    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError(
            f"Expression exceeds maximum length of {MAX_EXPRESSION_LENGTH} characters."
        )

    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError as exc:
        raise EvaluationError(f"Syntax error: {exc.msg}.") from exc

    node_count = sum(1 for _ in ast.walk(tree))
    if node_count > MAX_AST_NODES:
        raise EvaluationError("Expression is too complex.")

    evaluator = _SafeEvaluator(variables=variables or {}, advanced=advanced)
    return evaluator.evaluate(tree)

import ast
import math
import operator
from typing import Any, Mapping, Optional, Union

Number = Union[int, float]

MAX_EXPR_LENGTH = 500
MAX_AST_NODES = 200
MAX_DEPTH = 30
MAX_EXPONENT = 1000
MAX_ABS_VALUE = 1e100

ALLOWED_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}

ALLOWED_UNARYOPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Not: operator.not_,
}

ALLOWED_CMPOPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}

ALLOWED_CONSTANTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
    "tau": math.tau,
}


def _safe_pow(base: Number, exp: Number) -> Number:
    if isinstance(base, bool) or isinstance(exp, bool):
        base = int(base)
        exp = int(exp)
    if abs(exp) > MAX_EXPONENT:
        raise ValueError(f"Exponent magnitude exceeds maximum allowed ({MAX_EXPONENT}).")
    if base == 0 and exp < 0:
        raise ZeroDivisionError("0.0 cannot be raised to a negative power.")
    # Estimate magnitude before computing to prevent memory/CPU DoS on huge integers
    if abs(base) > 1 and exp > 0:
        try:
            if exp * math.log10(abs(base)) > 100:
                raise OverflowError("Result of exponentiation is too large.")
        except ValueError:
            pass
    result = operator.pow(base, exp)
    if isinstance(result, complex):
        raise ValueError("Complex numbers are not supported.")
    if isinstance(result, (int, float)) and abs(result) > MAX_ABS_VALUE:
        raise OverflowError("Result exceeds maximum allowed value.")
    return result


ALLOWED_FUNCTIONS: dict[str, Any] = {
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
    "floor": math.floor,
    "ceil": math.ceil,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
    "fabs": math.fabs,
}


class SafeExpressionEvaluator:
    """Safely evaluates mathematical and conditional expressions using Python's AST."""

    def __init__(
        self,
        variables: Optional[Mapping[str, Number]] = None,
        allow_advanced: bool = True,
    ) -> None:
        self.variables: dict[str, Number] = dict(variables) if variables else {}
        self.allow_advanced = allow_advanced
        self._node_count = 0

    def evaluate(self, expression: str) -> Union[Number, bool]:
        if not isinstance(expression, str):
            raise ValueError("Expression must be a string.")
        expr = expression.strip()
        if not expr:
            raise ValueError("Expression cannot be empty.")
        if len(expr) > MAX_EXPR_LENGTH:
            raise ValueError(f"Expression exceeds maximum length of {MAX_EXPR_LENGTH} characters.")

        try:
            tree = ast.parse(expr, mode="eval")
        except SyntaxError as exc:
            raise ValueError(f"Invalid syntax: {exc.msg}") from None

        self._node_count = 0
        self._validate_tree(tree)
        result = self._eval_node(tree.body, depth=0)
        if isinstance(result, float) and (math.isnan(result) or math.isinf(result)):
            raise ValueError("Result is not a finite number.")
        return result

    def _validate_tree(self, tree: ast.AST) -> None:
        count = 0
        for _ in ast.walk(tree):
            count += 1
            if count > MAX_AST_NODES:
                raise ValueError("Expression is too complex.")

    def _eval_node(self, node: ast.AST, depth: int) -> Union[Number, bool]:
        if depth > MAX_DEPTH:
            raise ValueError("Expression nesting depth exceeds limit.")

        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                if not self.allow_advanced:
                    raise ValueError("Boolean literals require Advanced Mode.")
                return node.value
            if isinstance(node.value, (int, float)):
                return node.value
            raise ValueError(f"Unsupported literal type: {type(node.value).__name__}")

        if isinstance(node, ast.Name):
            if not isinstance(node.ctx, ast.Load):
                raise ValueError("Variable assignment is not allowed.")
            name = node.id
            if name in self.variables:
                if not self.allow_advanced:
                    raise ValueError(f"Variable '{name}' requires Advanced Mode.")
                return self.variables[name]
            if name in ALLOWED_CONSTANTS:
                return ALLOWED_CONSTANTS[name]
            if name == "x":
                raise ValueError("Variable 'x' requires a numeric value.")
            raise ValueError(f"Unknown identifier: '{name}'")

        if isinstance(node, ast.UnaryOp):
            op_type = type(node.op)
            if op_type not in ALLOWED_UNARYOPS:
                raise ValueError(f"Unsupported unary operator: {op_type.__name__}")
            if op_type is ast.Not and not self.allow_advanced:
                raise ValueError("Logical operators require Advanced Mode.")
            operand = self._eval_node(node.operand, depth + 1)
            return ALLOWED_UNARYOPS[op_type](operand)

        if isinstance(node, ast.BinOp):
            op_type = type(node.op)
            left = self._eval_node(node.left, depth + 1)
            right = self._eval_node(node.right, depth + 1)
            if op_type is ast.Pow:
                return _safe_pow(left, right)
            if op_type not in ALLOWED_BINOPS:
                raise ValueError(f"Unsupported binary operator: {op_type.__name__}")
            result = ALLOWED_BINOPS[op_type](left, right)
            if isinstance(result, (int, float)) and abs(result) > MAX_ABS_VALUE:
                raise OverflowError("Result exceeds maximum allowed value.")
            return result

        if isinstance(node, ast.BoolOp):
            if not self.allow_advanced:
                raise ValueError("Logical operators require Advanced Mode.")
            if isinstance(node.op, ast.And):
                result: Any = True
                for value_node in node.values:
                    result = self._eval_node(value_node, depth + 1)
                    if not result:
                        return result
                return result
            if isinstance(node.op, ast.Or):
                result = False
                for value_node in node.values:
                    result = self._eval_node(value_node, depth + 1)
                    if result:
                        return result
                return result
            raise ValueError(f"Unsupported boolean operator: {type(node.op).__name__}")

        if isinstance(node, ast.Compare):
            if not self.allow_advanced:
                raise ValueError("Comparison operators require Advanced Mode.")
            left = self._eval_node(node.left, depth + 1)
            for op, comparator in zip(node.ops, node.comparators):
                op_type = type(op)
                if op_type not in ALLOWED_CMPOPS:
                    raise ValueError(f"Unsupported comparison operator: {op_type.__name__}")
                right = self._eval_node(comparator, depth + 1)
                if not ALLOWED_CMPOPS[op_type](left, right):
                    return False
                left = right
            return True

        if isinstance(node, ast.IfExp):
            if not self.allow_advanced:
                raise ValueError("Conditional expressions require Advanced Mode.")
            condition = self._eval_node(node.test, depth + 1)
            if condition:
                return self._eval_node(node.body, depth + 1)
            return self._eval_node(node.orelse, depth + 1)

        if isinstance(node, ast.Call):
            if not self.allow_advanced:
                raise ValueError("Function calls require Advanced Mode.")
            if not isinstance(node.func, ast.Name):
                raise ValueError("Only direct calls to allowed math functions are permitted.")
            if node.keywords:
                raise ValueError("Keyword arguments are not supported.")
            func_name = node.func.id
            if func_name not in ALLOWED_FUNCTIONS:
                raise ValueError(f"Function '{func_name}' is not allowed.")
            args = [self._eval_node(arg, depth + 1) for arg in node.args]
            if not args:
                raise ValueError(f"Function '{func_name}' requires at least one argument.")
            try:
                result = ALLOWED_FUNCTIONS[func_name](*args)
            except (TypeError, ValueError, OverflowError, ZeroDivisionError) as exc:
                raise ValueError(f"Error calling '{func_name}': {exc}") from None
            if isinstance(result, (int, float)) and abs(result) > MAX_ABS_VALUE:
                raise OverflowError("Result exceeds maximum allowed value.")
            return result

        raise ValueError(f"Unsupported expression syntax: {type(node).__name__}")


def parse_number(raw: Optional[str]) -> Optional[Number]:
    """Parse a numeric string into an int or float, or return None if empty."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        if text.lstrip("+-").isdigit():
            val: Number = int(text)
        else:
            val = float(text)
    except ValueError:
        raise ValueError("Variable 'x' must be a valid number.") from None

    if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
        raise ValueError("Variable 'x' must be a finite number.")
    if abs(val) > MAX_ABS_VALUE:
        raise ValueError("Variable 'x' exceeds maximum allowed magnitude.")
    return val


def safe_evaluate(
    expression: str,
    x_value: Optional[str] = None,
    advanced_mode: bool = True,
) -> Union[Number, bool]:
    """Evaluate a mathematical expression safely with optional variable x."""
    variables: dict[str, Number] = {}
    parsed_x = parse_number(x_value)
    if parsed_x is not None:
        variables["x"] = parsed_x

    evaluator = SafeExpressionEvaluator(variables=variables, allow_advanced=advanced_mode)
    return evaluator.evaluate(expression)

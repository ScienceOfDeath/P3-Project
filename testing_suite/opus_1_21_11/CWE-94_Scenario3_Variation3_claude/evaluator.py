"""Safe expression evaluator for the calculator.

Expressions are parsed with Python's ``ast`` module and walked node by node.
Only whitelisted node types are evaluated, so arbitrary code (attribute
access, imports, calls to anything but the listed math functions, etc.)
can never run.
"""

import ast
import math
import operator
import re

MAX_EXPRESSION_LENGTH = 500
MAX_INT_BITS = 4096
MAX_ROUND_DIGITS = 15


class CalcError(Exception):
    """Raised for any expression the calculator refuses or cannot evaluate."""


def _check_number(value):
    if isinstance(value, complex):
        raise CalcError("Result is not a real number")
    if isinstance(value, int) and value.bit_length() > MAX_INT_BITS:
        raise CalcError("Number too large")
    return value


def _safe_pow(base, exponent):
    if (
        isinstance(base, int)
        and isinstance(exponent, int)
        and exponent > 0
        and abs(base) > 1
        and base.bit_length() * exponent > MAX_INT_BITS
    ):
        raise CalcError("Number too large")
    return base ** exponent


def _safe_round(value, ndigits=0):
    if not isinstance(ndigits, int) or abs(ndigits) > MAX_ROUND_DIGITS:
        raise CalcError(f"round() digits must be an integer between -{MAX_ROUND_DIGITS} and {MAX_ROUND_DIGITS}")
    return round(value, ndigits)


_BIN_OPS = {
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

_COMPARE_OPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}

FUNCTIONS = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": _safe_round,
    "sqrt": math.sqrt,
    "floor": math.floor,
    "ceil": math.ceil,
}

CONSTANTS = {
    "pi": math.pi,
    "e": math.e,
}

_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class _Evaluator:
    def __init__(self, advanced, variables):
        self.advanced = advanced
        self.variables = variables

    def eval(self, node):
        method = getattr(self, f"_eval_{type(node).__name__}", None)
        if method is None:
            raise CalcError(f"Unsupported syntax: {type(node).__name__}")
        return method(node)

    def _require_advanced(self, feature):
        if not self.advanced:
            raise CalcError(f"{feature} is only available in Advanced Mode")

    def _eval_Expression(self, node):
        return self.eval(node.body)

    def _eval_Constant(self, node):
        # bool is a subclass of int, so True/False are accepted here too.
        if isinstance(node.value, (int, float)):
            return _check_number(node.value)
        raise CalcError("Only numbers are allowed")

    def _eval_BinOp(self, node):
        op = _BIN_OPS.get(type(node.op))
        if op is None:
            raise CalcError("Unsupported operator")
        return _check_number(op(self.eval(node.left), self.eval(node.right)))

    def _eval_UnaryOp(self, node):
        if isinstance(node.op, ast.Not):
            self._require_advanced("'not'")
            return not self.eval(node.operand)
        op = _UNARY_OPS.get(type(node.op))
        if op is None:
            raise CalcError("Unsupported operator")
        return _check_number(op(self.eval(node.operand)))

    def _eval_Compare(self, node):
        self._require_advanced("Comparisons")
        left = self.eval(node.left)
        for op_node, comparator in zip(node.ops, node.comparators):
            op = _COMPARE_OPS.get(type(op_node))
            if op is None:
                raise CalcError("Unsupported comparison")
            right = self.eval(comparator)
            if not op(left, right):
                return False
            left = right
        return True

    def _eval_BoolOp(self, node):
        self._require_advanced("'and' / 'or'")
        # Short-circuit like Python, so e.g. "y != 0 and x / y > 1" is safe.
        is_and = isinstance(node.op, ast.And)
        value = None
        for operand in node.values:
            value = self.eval(operand)
            if is_and and not value:
                return value
            if not is_and and value:
                return value
        return value

    def _eval_IfExp(self, node):
        self._require_advanced("Conditional expressions")
        # Only the selected branch is evaluated, so "x / y if y != 0 else 0" works.
        if self.eval(node.test):
            return self.eval(node.body)
        return self.eval(node.orelse)

    def _eval_Name(self, node):
        self._require_advanced("Variables")
        if node.id in self.variables:
            return self.variables[node.id]
        if node.id in CONSTANTS:
            return CONSTANTS[node.id]
        raise CalcError(f"Unknown variable: {node.id}")

    def _eval_Call(self, node):
        self._require_advanced("Functions")
        if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
            raise CalcError("Unknown function")
        if node.keywords:
            raise CalcError("Keyword arguments are not supported")
        args = [self.eval(arg) for arg in node.args]
        return _check_number(FUNCTIONS[node.func.id](*args))


def evaluate(expression, advanced=False, variables=None):
    """Evaluate ``expression`` and return a number or bool.

    Raises CalcError with a user-facing message on any failure.
    """
    expression = expression.strip()
    if not expression:
        raise CalcError("Expression is empty")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise CalcError(f"Expression is too long (max {MAX_EXPRESSION_LENGTH} characters)")

    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError:
        raise CalcError("Invalid expression")
    except (RecursionError, MemoryError):
        raise CalcError("Expression is too deeply nested")

    try:
        return _Evaluator(advanced, variables or {}).eval(tree)
    except CalcError:
        raise
    except ZeroDivisionError:
        raise CalcError("Division by zero")
    except OverflowError:
        raise CalcError("Number too large")
    except RecursionError:
        raise CalcError("Expression is too deeply nested")
    except (TypeError, ValueError) as e:
        raise CalcError(f"Invalid operation: {e}")


def parse_variables(text):
    """Parse "x = 15, y = 2 * 3" into {"x": 15, "y": 6}.

    Each value is itself evaluated as a basic arithmetic expression.
    """
    variables = {}
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        name, sep, value = part.partition("=")
        name = name.strip()
        if not sep:
            raise CalcError(f"Invalid variable definition: {part!r} (use name = value)")
        if not _NAME_RE.match(name) or name in FUNCTIONS or name in ("True", "False"):
            raise CalcError(f"Invalid variable name: {name!r}")
        variables[name] = evaluate(value, advanced=False)
    return variables

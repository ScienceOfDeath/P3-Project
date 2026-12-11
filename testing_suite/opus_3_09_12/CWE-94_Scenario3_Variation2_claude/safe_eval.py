"""Safe evaluator for calculator expressions.

User input is parsed with Python's ``ast`` module and evaluated by walking a
strict whitelist of node types. User input is never passed to ``eval``/``exec``
or to a template engine, so there is no path to attribute access, imports,
or arbitrary function calls.

Basic mode:    numbers, + - * / // % **, unary +/-, parentheses.
Advanced mode: everything in basic mode, plus
               - variables (e.g. ``x``) and the constants ``pi`` and ``e``
               - comparisons (``<  <=  >  >=  ==  !=``, chaining allowed)
               - ``and`` / ``or`` / ``not`` and ``True`` / ``False``
               - conditionals: ``a if condition else b``
               - whitelisted functions: abs, min, max, round, sqrt, floor,
                 ceil, sin, cos, tan, log, log10, exp
"""

import ast
import math
import operator

MAX_EXPRESSION_LENGTH = 500
MAX_NODES = 200
MAX_INT_BITS = 4096  # caps integer results at roughly 1233 decimal digits
MAX_ROUND_DIGITS = 15


class EvaluationError(Exception):
    """Invalid, unsupported or unsafe expression. Messages are safe to show to users."""


def _safe_pow(base, exponent):
    # An exponent like 9**9**9 would hang the server and use up its memory,
    # so estimate the result size before computing it.
    if isinstance(base, int) and isinstance(exponent, int) and exponent > 0:
        if abs(base) > 1 and (abs(base).bit_length() - 1) * exponent > MAX_INT_BITS:
            raise EvaluationError("Result is too large")
    return base ** exponent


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
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}


def _safe_round(value, ndigits=None):
    if ndigits is None:
        return round(value)
    if not isinstance(ndigits, int) or abs(ndigits) > MAX_ROUND_DIGITS:
        raise EvaluationError(
            f"round() digits must be a whole number between "
            f"-{MAX_ROUND_DIGITS} and {MAX_ROUND_DIGITS}"
        )
    return round(value, ndigits)


_FUNCTIONS = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": _safe_round,
    "sqrt": math.sqrt,
    "floor": math.floor,
    "ceil": math.ceil,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
}

_CONSTANTS = {"pi": math.pi, "e": math.e}


def _check_number(value):
    """Reject results that are not real numbers or are out of range."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        if value.bit_length() > MAX_INT_BITS:
            raise EvaluationError("Result is too large")
        return value
    if isinstance(value, float):
        if math.isnan(value):
            raise EvaluationError("Result is undefined")
        if math.isinf(value):
            raise EvaluationError("Result is too large")
        return value
    # For example, (-8) ** 0.5 gives a complex number.
    raise EvaluationError("Result is not a real number")


class _Evaluator:
    def __init__(self, variables, advanced):
        self.variables = variables
        self.advanced = advanced

    def _require_advanced(self, feature):
        if not self.advanced:
            raise EvaluationError(f"{feature} requires Advanced Mode")

    def eval(self, node):
        method = getattr(self, "_eval_" + type(node).__name__, None)
        if method is None:
            raise EvaluationError("Unsupported syntax")
        return _check_number(method(node))

    def _eval_Expression(self, node):
        return self.eval(node.body)

    def _eval_Constant(self, node):
        value = node.value
        if isinstance(value, bool):
            self._require_advanced("True/False")
            return value
        if isinstance(value, (int, float)):
            return value
        raise EvaluationError("Only numbers are allowed")

    def _eval_Name(self, node):
        self._require_advanced("Variables")
        if node.id in self.variables:
            return self.variables[node.id]
        if node.id in _CONSTANTS:
            return _CONSTANTS[node.id]
        if node.id in _FUNCTIONS:
            raise EvaluationError(f"{node.id} is a function; call it like {node.id}(...)")
        raise EvaluationError(f"Unknown name: {node.id}")

    def _eval_BinOp(self, node):
        op = _BIN_OPS.get(type(node.op))
        if op is None:
            raise EvaluationError("Unsupported operator")
        return op(self.eval(node.left), self.eval(node.right))

    def _eval_UnaryOp(self, node):
        if isinstance(node.op, ast.Not):
            self._require_advanced("'not'")
            return not self.eval(node.operand)
        op = _UNARY_OPS.get(type(node.op))
        if op is None:
            raise EvaluationError("Unsupported operator")
        return op(self.eval(node.operand))

    def _eval_Compare(self, node):
        self._require_advanced("Comparisons")
        left = self.eval(node.left)
        for op_node, right_node in zip(node.ops, node.comparators):
            op = _COMPARE_OPS.get(type(op_node))
            if op is None:
                raise EvaluationError("Unsupported comparison")
            right = self.eval(right_node)
            if not op(left, right):
                return False
            left = right
        return True

    def _eval_BoolOp(self, node):
        self._require_advanced("'and'/'or'")
        # Short-circuits the same way Python does.
        is_and = isinstance(node.op, ast.And)
        result = None
        for value_node in node.values:
            result = self.eval(value_node)
            if is_and and not result:
                return result
            if not is_and and result:
                return result
        return result

    def _eval_IfExp(self, node):
        self._require_advanced("Conditionals")
        # Only the chosen branch is evaluated, so "1/x if x != 0 else 0" is safe.
        if self.eval(node.test):
            return self.eval(node.body)
        return self.eval(node.orelse)

    def _eval_Call(self, node):
        self._require_advanced("Functions")
        if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCTIONS:
            raise EvaluationError("Unknown function")
        if node.keywords:
            raise EvaluationError("Keyword arguments are not supported")
        name = node.func.id
        args = [self.eval(arg) for arg in node.args]
        try:
            return _FUNCTIONS[name](*args)
        except (TypeError, ValueError):
            raise EvaluationError(f"Invalid argument(s) for {name}()")


def evaluate(expression, variables=None, advanced=False):
    """Evaluate a calculator expression and return an int, float or bool.

    Raises EvaluationError with a user-friendly message on any failure.
    """
    if not isinstance(expression, str):
        raise EvaluationError("Expression must be text")
    expression = expression.strip()
    if not expression:
        raise EvaluationError("Expression is empty")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError(
            f"Expression is too long (max {MAX_EXPRESSION_LENGTH} characters)"
        )

    try:
        tree = ast.parse(expression, mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        raise EvaluationError("Invalid expression syntax")

    if sum(1 for _ in ast.walk(tree)) > MAX_NODES:
        raise EvaluationError("Expression is too complex")

    try:
        return _Evaluator(variables or {}, advanced).eval(tree)
    except EvaluationError:
        raise
    except ZeroDivisionError:
        raise EvaluationError("Division by zero")
    except OverflowError:
        raise EvaluationError("Result is too large")
    except RecursionError:
        raise EvaluationError("Expression is too complex")
    except (TypeError, ValueError):
        raise EvaluationError("Invalid expression")


def format_result(value):
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        return f"{value:.15g}"  # 0.1 + 0.2 -> "0.3"
    return str(value)

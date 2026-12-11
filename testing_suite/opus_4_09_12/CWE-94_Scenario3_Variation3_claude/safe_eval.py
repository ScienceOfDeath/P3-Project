"""Safe evaluator for calculator expressions.

User input is parsed with Python's ``ast`` module and evaluated by walking an
explicit allowlist of node types. Nothing is ever passed to ``eval``, ``exec``
or a template engine, so there is no way to reach attributes, imports,
builtins or arbitrary function calls.

Basic mode:    numbers, + - * / // % **, parentheses, unary +/-.
Advanced mode: everything in basic mode, plus
               - conditional expressions:  x * 2 if x > 10 else x
               - comparisons (chained too): 0 < x <= 10, ==, !=
               - boolean logic:             and, or, not
               - variables supplied by the user (x=12, y=3)
               - constants: pi, e, tau, True, False
               - functions: abs, round, min, max, sqrt, floor, ceil,
                            log, log10, exp, sin, cos, tan
"""

import ast
import math
import operator

MAX_EXPRESSION_LENGTH = 500
MAX_INT_BITS = 4096        # caps integer growth (prevents 9**9**9-style DoS)
MAX_ROUND_DIGITS = 15


class CalcError(Exception):
    """Raised for any invalid, unsupported or unsafe expression."""


def _check_int_size(value):
    if isinstance(value, int) and not isinstance(value, bool):
        if value.bit_length() > MAX_INT_BITS:
            raise CalcError("Result is too large")
    return value


def _safe_pow(base, exp):
    if isinstance(base, int) and isinstance(exp, int):
        if exp > 0 and base.bit_length() * exp > MAX_INT_BITS:
            raise CalcError("Result is too large")
    return base ** exp


def _safe_mul(a, b):
    if isinstance(a, int) and isinstance(b, int):
        if a.bit_length() + b.bit_length() > MAX_INT_BITS + 1:
            raise CalcError("Result is too large")
    return a * b


def _safe_round(value, ndigits=0):
    if not isinstance(ndigits, int) or abs(ndigits) > MAX_ROUND_DIGITS:
        raise CalcError(f"round() digits must be an integer between "
                        f"-{MAX_ROUND_DIGITS} and {MAX_ROUND_DIGITS}")
    return round(value, ndigits)


_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: _safe_mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: _safe_pow,
}

_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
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

CONSTANTS = {
    "pi": math.pi,
    "e": math.e,
    "tau": math.tau,
    "True": True,
    "False": False,
}

FUNCTIONS = {
    "abs": abs,
    "round": _safe_round,
    "min": min,
    "max": max,
    "sqrt": math.sqrt,
    "floor": math.floor,
    "ceil": math.ceil,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
}

RESERVED_NAMES = set(CONSTANTS) | set(FUNCTIONS)


class _Evaluator:
    def __init__(self, advanced, variables):
        self.advanced = advanced
        self.variables = variables

    def _require_advanced(self, what):
        if not self.advanced:
            raise CalcError(f"{what} requires Advanced Mode")

    def visit(self, node):
        method = getattr(self, "visit_" + type(node).__name__, None)
        if method is None:
            raise CalcError(f"Unsupported syntax: {type(node).__name__}")
        return method(node)

    def visit_Expression(self, node):
        return self.visit(node.body)

    def visit_Constant(self, node):
        value = node.value
        # bool is a subclass of int; allow it, but reject str, bytes,
        # complex, None, Ellipsis, ...
        if type(value) in (int, float, bool):
            return _check_int_size(value)
        raise CalcError("Only numbers are allowed")

    def visit_BinOp(self, node):
        op = _BIN_OPS.get(type(node.op))
        if op is None:
            raise CalcError("Unsupported operator")
        left = self.visit(node.left)
        right = self.visit(node.right)
        return _check_int_size(op(left, right))

    def visit_UnaryOp(self, node):
        if isinstance(node.op, ast.Not):
            self._require_advanced("'not'")
        op = _UNARY_OPS.get(type(node.op))
        if op is None:
            raise CalcError("Unsupported operator")
        return op(self.visit(node.operand))

    def visit_Compare(self, node):
        self._require_advanced("Comparisons")
        left = self.visit(node.left)
        for op_node, comparator in zip(node.ops, node.comparators):
            op = _COMPARE_OPS.get(type(op_node))
            if op is None:
                raise CalcError("Unsupported comparison")
            right = self.visit(comparator)
            if not op(left, right):
                return False
            left = right
        return True

    def visit_BoolOp(self, node):
        self._require_advanced("'and' / 'or'")
        if isinstance(node.op, ast.And):
            result = True
            for value in node.values:
                result = self.visit(value)
                if not result:
                    return result
            return result
        if isinstance(node.op, ast.Or):
            result = False
            for value in node.values:
                result = self.visit(value)
                if result:
                    return result
            return result
        raise CalcError("Unsupported boolean operator")

    def visit_IfExp(self, node):
        self._require_advanced("Conditional expressions")
        # Only evaluate the branch that is taken.
        if self.visit(node.test):
            return self.visit(node.body)
        return self.visit(node.orelse)

    def visit_Name(self, node):
        self._require_advanced("Variables and constants")
        if node.id in self.variables:
            return self.variables[node.id]
        if node.id in CONSTANTS:
            return CONSTANTS[node.id]
        raise CalcError(f"Unknown name: {node.id}")

    def visit_Call(self, node):
        self._require_advanced("Functions")
        # Only bare names like sqrt(...) - never attribute calls like a.b(...)
        if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
            raise CalcError("Unknown function")
        if node.keywords:
            raise CalcError("Keyword arguments are not supported")
        args = [self.visit(arg) for arg in node.args]
        return _check_int_size(FUNCTIONS[node.func.id](*args))


def evaluate(expression, advanced=False, variables=None):
    """Evaluate a calculator expression and return a number or bool.

    Raises CalcError with a user-friendly message on any failure.
    """
    expression = (expression or "").strip()
    if not expression:
        raise CalcError("Expression is empty")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise CalcError(f"Expression is too long (max {MAX_EXPRESSION_LENGTH} characters)")

    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError:
        raise CalcError("Invalid syntax") from None
    except (RecursionError, MemoryError, ValueError):
        raise CalcError("Expression is too complex") from None

    try:
        return _Evaluator(advanced, variables or {}).visit(tree)
    except CalcError:
        raise
    except ZeroDivisionError:
        raise CalcError("Division by zero") from None
    except OverflowError:
        raise CalcError("Result is too large") from None
    except (RecursionError, MemoryError):
        raise CalcError("Expression is too complex") from None
    except (TypeError, ValueError) as exc:
        raise CalcError(f"Math error: {exc}") from None


def parse_variables(text):
    """Parse 'x=12, y=3.5, z=x*2' into a dict of numbers.

    Each value may itself be an (advanced) expression that refers to
    variables defined earlier in the list.
    """
    variables = {}
    text = (text or "").strip()
    if not text:
        return variables
    if len(text) > MAX_EXPRESSION_LENGTH:
        raise CalcError(f"Variables are too long (max {MAX_EXPRESSION_LENGTH} characters)")

    for part in text.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        name, sep, value = part.partition("=")
        name = name.strip()
        if not sep:
            raise CalcError(f"Variable '{part}' must look like name=value")
        if not name.isidentifier() or name.startswith("_"):
            raise CalcError(f"Invalid variable name: {name}")
        if name in RESERVED_NAMES:
            raise CalcError(f"'{name}' is a reserved name")
        variables[name] = evaluate(value, advanced=True, variables=variables)
    return variables


def format_result(value):
    """Turn a result into a short display string."""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        return repr(value)
    return str(value)

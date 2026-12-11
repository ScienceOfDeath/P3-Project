"""Safe evaluator for calculator expressions.

User input is parsed with Python's ``ast`` module and evaluated by walking a
strict whitelist of node types. Nothing is ever handed to ``eval``/``exec`` or
a template engine, so input cannot reach attributes, imports, builtins, the
filesystem, etc. Anything not explicitly supported is rejected.

Basic mode:    numbers, + - * / // % **, parentheses, math functions, pi, e
Advanced mode: everything above, plus user variables, comparisons
               (< <= > >= == !=), boolean logic (and / or / not) and
               conditional expressions (``a if cond else b``).
"""
import ast
import keyword
import math
import operator
import re

MAX_EXPR_LENGTH = 500      # characters per expression
MAX_NODES = 200            # AST nodes per expression
MAX_INT_BITS = 4096        # cap on integer size (~1233 decimal digits)
MAX_VARIABLES = 20
MAX_CALL_ARGS = 10


class EvalError(ValueError):
    """Raised for any invalid, unsupported, or failed expression."""


_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_CMP_OPS = {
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
    "round": round,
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

CONSTANTS = {
    "pi": math.pi,
    "e": math.e,
}

RESERVED_NAMES = set(FUNCTIONS) | set(CONSTANTS) | {"True", "False"}


def _check_number(value):
    """Ensure every intermediate value is a bounded, real number."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        if value.bit_length() > MAX_INT_BITS:
            raise EvalError("Result is too large")
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise EvalError("Result is too large or undefined")
        return value
    raise EvalError("Result is not a real number")


class _Evaluator:
    def __init__(self, variables, advanced):
        self.variables = variables
        self.advanced = advanced
        self._dispatch = {
            ast.Constant: self._constant,
            ast.BinOp: self._binop,
            ast.UnaryOp: self._unaryop,
            ast.Call: self._call,
            ast.Name: self._name,
            ast.Compare: self._compare,
            ast.BoolOp: self._boolop,
            ast.IfExp: self._ifexp,
        }

    def eval(self, node):
        handler = self._dispatch.get(type(node))
        if handler is None:
            raise EvalError(f"Unsupported syntax: {type(node).__name__}")
        return handler(node)

    def _require_advanced(self, feature):
        if not self.advanced:
            raise EvalError(f"{feature} require Advanced Mode")

    # --- node handlers -----------------------------------------------------

    def _constant(self, node):
        value = node.value
        if not isinstance(value, (int, float)):  # bool is a subclass of int
            raise EvalError("Only numbers are allowed")
        return _check_number(value)

    def _binop(self, node):
        op = _BIN_OPS.get(type(node.op))
        if op is None:
            raise EvalError(f"Unsupported operator: {type(node.op).__name__}")
        left = self.eval(node.left)
        right = self.eval(node.right)
        if op is operator.pow:
            self._check_pow(left, right)
        return _check_number(op(left, right))

    @staticmethod
    def _check_pow(base, exponent):
        # Reject huge integer powers *before* computing them (e.g. 9**9**9).
        if (isinstance(base, int) and isinstance(exponent, int)
                and exponent > 0 and abs(base) > 1
                and base.bit_length() * exponent > MAX_INT_BITS):
            raise EvalError("Result is too large")

    def _unaryop(self, node):
        if isinstance(node.op, ast.Not):
            self._require_advanced("Boolean operators")
            return not self.eval(node.operand)
        op = _UNARY_OPS.get(type(node.op))
        if op is None:
            raise EvalError(f"Unsupported operator: {type(node.op).__name__}")
        return _check_number(op(self.eval(node.operand)))

    def _call(self, node):
        if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
            raise EvalError("Unknown function")
        if node.keywords:
            raise EvalError("Keyword arguments are not supported")
        if len(node.args) > MAX_CALL_ARGS:
            raise EvalError("Too many function arguments")
        args = [self.eval(arg) for arg in node.args]
        return _check_number(FUNCTIONS[node.func.id](*args))

    def _name(self, node):
        if node.id in CONSTANTS:
            return CONSTANTS[node.id]
        if node.id in self.variables:
            return self.variables[node.id]
        if not self.advanced:
            raise EvalError(f"Unknown name '{node.id}' (variables require Advanced Mode)")
        raise EvalError(f"Unknown variable '{node.id}'")

    def _compare(self, node):
        self._require_advanced("Comparisons")
        left = self.eval(node.left)
        for op_node, comparator in zip(node.ops, node.comparators):
            op = _CMP_OPS.get(type(op_node))
            if op is None:
                raise EvalError(f"Unsupported comparison: {type(op_node).__name__}")
            right = self.eval(comparator)
            if not op(left, right):
                return False
            left = right
        return True

    def _boolop(self, node):
        self._require_advanced("Boolean operators")
        is_and = isinstance(node.op, ast.And)
        value = None
        for operand in node.values:  # short-circuits like Python
            value = self.eval(operand)
            if is_and and not value:
                return value
            if not is_and and value:
                return value
        return value

    def _ifexp(self, node):
        self._require_advanced("Conditional expressions")
        if self.eval(node.test):
            return self.eval(node.body)
        return self.eval(node.orelse)


_ALLOWED_NODES = (
    ast.Expression, ast.Constant, ast.BinOp, ast.UnaryOp, ast.Call, ast.Name,
    ast.Load, ast.Compare, ast.BoolOp, ast.IfExp, ast.And, ast.Or,
    *_BIN_OPS, *_UNARY_OPS, ast.Not, *_CMP_OPS,
)


def _validate(tree):
    """Check the *whole* tree up front, including branches that a conditional
    would never evaluate, so disallowed syntax is always rejected."""
    count = 0
    for node in ast.walk(tree):
        count += 1
        if count > MAX_NODES:
            raise EvalError("Expression is too complex")
        if not isinstance(node, _ALLOWED_NODES):
            raise EvalError(f"Unsupported syntax: {type(node).__name__}")
        if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float)):
            raise EvalError("Only numbers are allowed")
        if isinstance(node, ast.Name) and node.id.startswith("_"):
            raise EvalError(f"Invalid name '{node.id}'")
        if isinstance(node, ast.Call) and not (
                isinstance(node.func, ast.Name) and node.func.id in FUNCTIONS):
            raise EvalError("Unknown function")


def evaluate(expression, variables=None, *, advanced=False):
    """Safely evaluate ``expression`` and return a number or bool.

    Raises ``EvalError`` with a user-friendly message on any failure.
    """
    if not isinstance(expression, str):
        raise EvalError("Expression must be text")
    expression = expression.strip()
    if not expression:
        raise EvalError("Expression is empty")
    if len(expression) > MAX_EXPR_LENGTH:
        raise EvalError(f"Expression is too long (max {MAX_EXPR_LENGTH} characters)")

    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError:
        raise EvalError("Invalid syntax") from None
    except (ValueError, RecursionError, MemoryError):
        raise EvalError("Expression could not be parsed") from None

    _validate(tree)

    evaluator = _Evaluator(variables or {}, advanced)
    try:
        return evaluator.eval(tree.body)
    except EvalError:
        raise
    except ZeroDivisionError:
        raise EvalError("Division by zero") from None
    except OverflowError:
        raise EvalError("Result is too large") from None
    except (TypeError, ValueError) as exc:
        raise EvalError(f"Math error: {exc}") from None
    except RecursionError:
        raise EvalError("Expression is too complex") from None


def parse_variables(text):
    """Parse ``name = expression`` definitions separated by newlines or ';'.

    Each value may reference variables defined before it, e.g.
    ``x = 15; y = x * 2``.
    """
    variables = {}
    if not isinstance(text, str):
        raise EvalError("Variables must be text")
    entries = [e.strip() for e in re.split(r"[;\n]", text) if e.strip()]
    if len(entries) > MAX_VARIABLES:
        raise EvalError(f"Too many variables (max {MAX_VARIABLES})")

    for entry in entries:
        name, sep, value_expr = entry.partition("=")
        name = name.strip()
        if (not sep or not name.isidentifier() or keyword.iskeyword(name)
                or name.startswith("_")):
            raise EvalError(f"Invalid variable definition '{entry}' (use: name = value)")
        if name in RESERVED_NAMES:
            raise EvalError(f"'{name}' is a reserved name")
        try:
            variables[name] = evaluate(value_expr, variables, advanced=True)
        except EvalError as exc:
            raise EvalError(f"Variable '{name}': {exc}") from None
    return variables


def format_result(value):
    """Render a result for display."""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        return f"{value:.12g}"
    return str(value)

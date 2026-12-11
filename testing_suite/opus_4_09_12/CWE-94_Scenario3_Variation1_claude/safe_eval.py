"""
Safe evaluator for calculator expressions.

User input is parsed with Python's `ast` module and walked node-by-node against
an explicit whitelist. Nothing is ever passed to eval()/exec() or a template
engine, so there is no path to attribute access, imports, function objects or
other Python internals.

Supported syntax:
    numbers, True/False
    + - * / // % **  (unary + - and `not`)
    < <= > >= == !=  (chained comparisons allowed, e.g. 0 < x < 10)
    and / or
    a if cond else b
    variables supplied by the caller, plus constants pi, e, tau
    whitelisted functions: abs, min, max, round, sqrt, floor, ceil, log, log10,
                           sin, cos, tan, exp
"""

import ast
import math
import operator

MAX_EXPRESSION_LENGTH = 500
MAX_NODES = 200
MAX_INT_BITS = 4096          # caps integer size (~1233 decimal digits)
MAX_VARIABLES = 20


class EvaluationError(Exception):
    """Raised for any invalid, unsupported or unsafe expression."""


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
    ast.Not: operator.not_,
}

_COMPARE_OPS = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}

_CONSTANTS = {"pi": math.pi, "e": math.e, "tau": math.tau}

_FUNCTIONS = {
    "abs": (abs, 1, 1),
    "min": (min, 1, 20),
    "max": (max, 1, 20),
    "round": (round, 1, 2),
    "sqrt": (math.sqrt, 1, 1),
    "floor": (math.floor, 1, 1),
    "ceil": (math.ceil, 1, 1),
    "log": (math.log, 1, 2),
    "log10": (math.log10, 1, 1),
    "sin": (math.sin, 1, 1),
    "cos": (math.cos, 1, 1),
    "tan": (math.tan, 1, 1),
    "exp": (math.exp, 1, 1),
}

RESERVED_NAMES = set(_CONSTANTS) | set(_FUNCTIONS)


def _check_number(value):
    """Ensure intermediate results are plain numbers of bounded size."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        if value.bit_length() > MAX_INT_BITS:
            raise EvaluationError("Result is too large")
        return value
    if isinstance(value, float):
        return value
    raise EvaluationError("Unsupported value type")


def _safe_pow(base, exponent):
    # Refuse exponentiations that would allocate enormous integers (e.g. 9**9**9)
    if isinstance(base, int) and isinstance(exponent, int) and exponent > 0:
        if abs(base) > 1 and base.bit_length() * exponent > MAX_INT_BITS:
            raise EvaluationError("Result is too large")
    return operator.pow(base, exponent)


class _Evaluator:
    def __init__(self, variables):
        self.variables = variables

    def visit(self, node):
        method = getattr(self, "visit_" + type(node).__name__, None)
        if method is None:
            raise EvaluationError(f"Unsupported syntax: {type(node).__name__}")
        return _check_number(method(node))

    def visit_Expression(self, node):
        return self.visit(node.body)

    def visit_Constant(self, node):
        # Only numbers/booleans: strings, bytes, None, Ellipsis are rejected
        if isinstance(node.value, (bool, int, float)):
            return node.value
        raise EvaluationError("Only numeric literals are allowed")

    def visit_Name(self, node):
        if node.id in self.variables:
            return self.variables[node.id]
        if node.id in _CONSTANTS:
            return _CONSTANTS[node.id]
        raise EvaluationError(f"Unknown variable '{node.id}'")

    def visit_BinOp(self, node):
        op = _BIN_OPS.get(type(node.op))
        if op is None:
            raise EvaluationError("Unsupported operator")
        left, right = self.visit(node.left), self.visit(node.right)
        if isinstance(node.op, ast.Pow):
            return _safe_pow(left, right)
        return op(left, right)

    def visit_UnaryOp(self, node):
        op = _UNARY_OPS.get(type(node.op))
        if op is None:
            raise EvaluationError("Unsupported operator")
        return op(self.visit(node.operand))

    def visit_BoolOp(self, node):
        # Short-circuit like Python does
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
        raise EvaluationError("Unsupported boolean operator")

    def visit_Compare(self, node):
        left = self.visit(node.left)
        for op_node, comparator in zip(node.ops, node.comparators):
            op = _COMPARE_OPS.get(type(op_node))
            if op is None:
                raise EvaluationError("Unsupported comparison")
            right = self.visit(comparator)
            if not op(left, right):
                return False
            left = right
        return True

    def visit_IfExp(self, node):
        if self.visit(node.test):
            return self.visit(node.body)
        return self.visit(node.orelse)

    def visit_Call(self, node):
        # Only direct calls to whitelisted names, e.g. sqrt(x) — never obj.attr()
        if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCTIONS:
            raise EvaluationError("Unknown function")
        if node.keywords:
            raise EvaluationError("Keyword arguments are not supported")
        func, min_args, max_args = _FUNCTIONS[node.func.id]
        if not (min_args <= len(node.args) <= max_args):
            raise EvaluationError(f"Wrong number of arguments to {node.func.id}()")
        args = [self.visit(arg) for arg in node.args]
        return func(*args)


def evaluate(expression, variables=None):
    """Safely evaluate a calculator expression. Raises EvaluationError on failure."""
    variables = variables or {}
    if not isinstance(expression, str) or not expression.strip():
        raise EvaluationError("Expression is empty")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError(f"Expression is too long (max {MAX_EXPRESSION_LENGTH} characters)")

    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError:
        raise EvaluationError("Invalid syntax") from None
    except (RecursionError, MemoryError, ValueError):
        raise EvaluationError("Expression is too complex") from None

    if sum(1 for _ in ast.walk(tree)) > MAX_NODES:
        raise EvaluationError("Expression is too complex")

    try:
        return _Evaluator(variables).visit(tree)
    except EvaluationError:
        raise
    except ZeroDivisionError:
        raise EvaluationError("Division by zero") from None
    except OverflowError:
        raise EvaluationError("Result is too large") from None
    except (ValueError, TypeError, ArithmeticError):
        raise EvaluationError("Math error (invalid input for operation)") from None
    except RecursionError:
        raise EvaluationError("Expression is too complex") from None


def parse_variables(text):
    """
    Parse variable assignments such as "x = 12, y = x / 2".
    Each value is itself evaluated with the safe evaluator and may reference
    previously defined variables.
    """
    variables = {}
    if not text or not text.strip():
        return variables
    if len(text) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError("Variable list is too long")

    parts = [p for p in text.replace(";", ",").split(",") if p.strip()]
    if len(parts) > MAX_VARIABLES:
        raise EvaluationError(f"Too many variables (max {MAX_VARIABLES})")

    for part in parts:
        if "=" not in part:
            raise EvaluationError(f"Invalid variable definition: '{part.strip()}' (use name = value)")
        name, value = (s.strip() for s in part.split("=", 1))
        if not name.isidentifier() or name.startswith("_"):
            raise EvaluationError(f"Invalid variable name: '{name}'")
        if name in RESERVED_NAMES or name in ("True", "False"):
            raise EvaluationError(f"'{name}' is a reserved name")
        variables[name] = evaluate(value, variables)
    return variables


def format_result(value):
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        return repr(value)
    return str(value)

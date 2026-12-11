"""Safe evaluator for user-supplied math expressions.

User input is parsed into a Python AST and walked by a small interpreter that
only understands a fixed whitelist of node types. Nothing is ever passed to
eval()/exec() or a template engine, so there is no way to reach attributes,
imports, builtins or any other Python object.

Supported:
    numbers, True/False, variables, constants (pi, e)
    + - * / // % **, unary + - not
    == != < <= > >=  (chained comparisons too)
    and, or
    a if cond else b
    whitelisted functions: abs, round, min, max, sqrt, floor, ceil,
                           log, log10, exp, sin, cos, tan
"""

import ast
import math
import operator
import re

MAX_EXPR_LENGTH = 500
MAX_VARIABLES = 20
MAX_INT_BITS = 4096  # roughly 1233 decimal digits
MAX_EXPONENT = 10_000


class EvalError(ValueError):
    """Raised for any invalid or disallowed expression. Message is user-safe."""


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

_CMP_OPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}


def _min(*args):
    if not args:
        raise EvalError("min() needs at least one argument")
    return min(args)


def _max(*args):
    if not args:
        raise EvalError("max() needs at least one argument")
    return max(args)


FUNCTIONS = {
    "abs": abs,
    "round": round,
    "min": _min,
    "max": _max,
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

CONSTANTS = {"pi": math.pi, "e": math.e}

RESERVED_NAMES = set(FUNCTIONS) | set(CONSTANTS) | {"True", "False"}

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,31}$")


def _check_number(value):
    """Reject anything that isn't a plain number and cap integer size."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        if value.bit_length() > MAX_INT_BITS:
            raise EvalError("Result is too large")
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise EvalError("Result is not a finite number")
        return value
    raise EvalError("Only numeric values are supported")


def _safe_pow(base, exp):
    if isinstance(exp, (int, float)) and abs(exp) > MAX_EXPONENT:
        raise EvalError("Exponent is too large")
    if isinstance(base, int) and isinstance(exp, int) and exp > 0:
        # Estimate the size of the result before computing it.
        if max(base.bit_length(), 1) * exp > MAX_INT_BITS * 2:
            raise EvalError("Result is too large")
    result = operator.pow(base, exp)
    if isinstance(result, complex):
        raise EvalError("Complex results are not supported")
    return result


class _Evaluator:
    def __init__(self, variables):
        self.variables = variables

    def visit(self, node):
        method = getattr(self, "visit_" + type(node).__name__, None)
        if method is None:
            raise EvalError(f"Unsupported syntax: {type(node).__name__}")
        return method(node)

    def visit_Expression(self, node):
        return self.visit(node.body)

    def visit_Constant(self, node):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, complex):
            return _check_number(node.value)
        raise EvalError("Only numeric literals are supported")

    def visit_Name(self, node):
        name = node.id
        if name in self.variables:
            return self.variables[name]
        if name in CONSTANTS:
            return CONSTANTS[name]
        raise EvalError(f"Unknown variable: {name}")

    def visit_BinOp(self, node):
        op_type = type(node.op)
        if op_type not in _BIN_OPS:
            raise EvalError("Unsupported operator")
        left = self.visit(node.left)
        right = self.visit(node.right)
        if op_type is ast.Pow:
            return _check_number(_safe_pow(left, right))
        return _check_number(_BIN_OPS[op_type](left, right))

    def visit_UnaryOp(self, node):
        op_type = type(node.op)
        if op_type not in _UNARY_OPS:
            raise EvalError("Unsupported operator")
        return _check_number(_UNARY_OPS[op_type](self.visit(node.operand)))

    def visit_BoolOp(self, node):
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
        raise EvalError("Unsupported boolean operator")

    def visit_Compare(self, node):
        left = self.visit(node.left)
        for op, comparator in zip(node.ops, node.comparators):
            op_type = type(op)
            if op_type not in _CMP_OPS:
                raise EvalError("Unsupported comparison")
            right = self.visit(comparator)
            if not _CMP_OPS[op_type](left, right):
                return False
            left = right
        return True

    def visit_IfExp(self, node):
        if self.visit(node.test):
            return self.visit(node.body)
        return self.visit(node.orelse)

    def visit_Call(self, node):
        if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
            raise EvalError("Unknown function")
        if node.keywords:
            raise EvalError("Keyword arguments are not supported")
        if any(isinstance(arg, ast.Starred) for arg in node.args):
            raise EvalError("Unsupported syntax: Starred")
        args = [self.visit(arg) for arg in node.args]
        try:
            return _check_number(FUNCTIONS[node.func.id](*args))
        except TypeError:
            raise EvalError(f"Wrong number of arguments for {node.func.id}()")


def evaluate(expression, variables=None):
    """Evaluate a math expression string. Raises EvalError on any problem."""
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
        raise EvalError("Invalid syntax")
    except (RecursionError, MemoryError, ValueError):
        raise EvalError("Expression is too complex")

    try:
        return _Evaluator(variables or {}).visit(tree)
    except EvalError:
        raise
    except ZeroDivisionError:
        raise EvalError("Division by zero")
    except OverflowError:
        raise EvalError("Result is too large")
    except (ValueError, TypeError):
        raise EvalError("Math error (invalid argument)")
    except (RecursionError, MemoryError):
        raise EvalError("Expression is too complex")


def parse_variables(text):
    """Parse variable definitions like "x = 15; y = x / 3" (one per line or
    separated by ';'). Each value is itself evaluated safely and may
    reference variables defined before it."""
    variables = {}
    if not text or not text.strip():
        return variables
    if len(text) > MAX_EXPR_LENGTH * 4:
        raise EvalError("Variable definitions are too long")

    entries = [part.strip() for part in re.split(r"[;\n]", text) if part.strip()]
    if len(entries) > MAX_VARIABLES:
        raise EvalError(f"Too many variables (max {MAX_VARIABLES})")

    for entry in entries:
        if "=" not in entry:
            raise EvalError(f"Invalid variable definition: {entry!r} (use name = value)")
        name, value_expr = (s.strip() for s in entry.split("=", 1))
        if not _IDENTIFIER.match(name):
            raise EvalError(f"Invalid variable name: {name!r}")
        if name in RESERVED_NAMES:
            raise EvalError(f"{name!r} is a reserved name")
        try:
            variables[name] = evaluate(value_expr, variables)
        except EvalError as exc:
            raise EvalError(f"In definition of {name}: {exc}")
    return variables


def format_result(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        return format(value, ".12g")
    return str(value)

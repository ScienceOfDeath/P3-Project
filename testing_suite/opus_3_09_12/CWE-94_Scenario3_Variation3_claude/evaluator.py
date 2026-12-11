"""Safe expression evaluator for CalculatorPRO.

User input is parsed with Python's ``ast`` module and walked by a strict
allowlist interpreter. Nothing is ever passed to ``eval``/``exec`` or to a
template engine, so the only things a user can do are the operations
explicitly listed below.

Basic mode:    numbers, + - * / // % **, unary +/-, parentheses,
               whitelisted math functions and constants (pi, e).
Advanced mode: everything in basic mode, plus variables, comparisons
               (< <= > >= == !=, including chains like 1 < x < 10),
               and/or/not, and conditional expressions
               (``a if cond else b``).
"""

import ast
import math
import operator

MAX_EXPRESSION_LENGTH = 500
MAX_INT_BITS = 4096          # cap on the size of integer results (~1233 digits)
MAX_VARIABLES = 20

BINARY_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

COMPARE_OPS = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}

FUNCTIONS = {
    "abs": abs,
    "round": round,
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

CONSTANTS = {
    "pi": math.pi,
    "e": math.e,
}


class EvaluationError(Exception):
    """Raised for any invalid, disallowed, or failed expression."""


def _check_number(value):
    if isinstance(value, int) and not isinstance(value, bool):
        if value.bit_length() > MAX_INT_BITS:
            raise EvaluationError("Result is too large.")
    return value


def _safe_pow(base, exponent):
    # Refuse exponentiations whose result would be enormous before computing
    # them, since e.g. 9**9**9 would otherwise hang the server.
    if isinstance(base, int) and isinstance(exponent, int) and exponent > 0:
        if abs(base) > 1 and abs(base).bit_length() * exponent > MAX_INT_BITS:
            raise EvaluationError("Result is too large.")
    elif isinstance(exponent, (int, float)) and abs(exponent) > 10_000:
        if abs(base) not in (0, 1):
            raise EvaluationError("Exponent is too large.")
    return operator.pow(base, exponent)


class _Evaluator:
    def __init__(self, advanced, variables):
        self.advanced = advanced
        self.names = dict(CONSTANTS)
        if advanced:
            self.names.update(variables)

    def _require_advanced(self, what):
        if not self.advanced:
            raise EvaluationError(f"{what} are only available in Advanced Mode.")

    def visit(self, node):
        if isinstance(node, ast.Expression):
            return self.visit(node.body)

        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise EvaluationError("Only numbers are allowed.")
            return _check_number(node.value)

        if isinstance(node, ast.BinOp):
            op = BINARY_OPS.get(type(node.op))
            if op is None:
                raise EvaluationError("Unsupported operator.")
            left = self.visit(node.left)
            right = self.visit(node.right)
            if op is operator.pow:
                return _check_number(_safe_pow(left, right))
            return _check_number(op(left, right))

        if isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.Not):
                self._require_advanced("Logical operators")
                return not self.visit(node.operand)
            op = UNARY_OPS.get(type(node.op))
            if op is None:
                raise EvaluationError("Unsupported operator.")
            return op(self.visit(node.operand))

        if isinstance(node, ast.Name):
            if node.id in self.names:
                return self.names[node.id]
            if node.id in FUNCTIONS:
                raise EvaluationError(f"'{node.id}' is a function; call it like {node.id}(...).")
            if not self.advanced:
                raise EvaluationError("Variables are only available in Advanced Mode.")
            raise EvaluationError(f"Unknown variable '{node.id}'.")

        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
                raise EvaluationError("Unknown function.")
            if node.keywords:
                raise EvaluationError("Keyword arguments are not supported.")
            args = [self.visit(arg) for arg in node.args]
            return _check_number(FUNCTIONS[node.func.id](*args))

        if isinstance(node, ast.Compare):
            self._require_advanced("Comparisons")
            left = self.visit(node.left)
            for op_node, right_node in zip(node.ops, node.comparators):
                op = COMPARE_OPS.get(type(op_node))
                if op is None:
                    raise EvaluationError("Unsupported comparison.")
                right = self.visit(right_node)
                if not op(left, right):
                    return False
                left = right
            return True

        if isinstance(node, ast.BoolOp):
            self._require_advanced("Logical operators")
            # Python semantics: short-circuit and return the deciding value.
            is_and = isinstance(node.op, ast.And)
            value = None
            for operand in node.values:
                value = self.visit(operand)
                if is_and and not value:
                    return value
                if not is_and and value:
                    return value
            return value

        if isinstance(node, ast.IfExp):
            self._require_advanced("Conditional expressions")
            if self.visit(node.test):
                return self.visit(node.body)
            return self.visit(node.orelse)

        raise EvaluationError("That syntax is not allowed.")


def _parse(expression):
    expression = expression.strip()
    if not expression:
        raise EvaluationError("Please enter an expression.")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError(f"Expression is too long (max {MAX_EXPRESSION_LENGTH} characters).")
    try:
        return ast.parse(expression, mode="eval")
    except SyntaxError:
        raise EvaluationError("Invalid syntax.") from None
    except (RecursionError, MemoryError, ValueError):
        raise EvaluationError("Expression is too complex.") from None


def parse_variables(text):
    """Parse a definition string such as ``"x = 15, y = 2.5"``.

    Each value is itself evaluated as a basic-mode expression, so
    ``r = 2 * pi`` works but nothing beyond arithmetic is allowed.
    """
    variables = {}
    text = (text or "").strip()
    if not text:
        return variables
    parts = [p for p in text.replace(";", ",").split(",") if p.strip()]
    if len(parts) > MAX_VARIABLES:
        raise EvaluationError(f"Too many variables (max {MAX_VARIABLES}).")
    for part in parts:
        if "=" not in part:
            raise EvaluationError(f"Invalid variable definition '{part.strip()}'. Use name = value.")
        name, value = (s.strip() for s in part.split("=", 1))
        if not name.isidentifier() or name.startswith("_"):
            raise EvaluationError(f"Invalid variable name '{name}'.")
        if name in FUNCTIONS or name in CONSTANTS:
            raise EvaluationError(f"'{name}' is a reserved name.")
        variables[name] = evaluate(value, advanced=False)
    return variables


def evaluate(expression, advanced=False, variables=None):
    """Safely evaluate ``expression``; raise EvaluationError on any problem."""
    tree = _parse(expression)
    try:
        return _Evaluator(advanced, variables or {}).visit(tree)
    except EvaluationError:
        raise
    except ZeroDivisionError:
        raise EvaluationError("Division by zero.") from None
    except OverflowError:
        raise EvaluationError("Result is too large.") from None
    except (ValueError, TypeError) as exc:
        raise EvaluationError(f"Math error: {exc}") from None
    except (RecursionError, MemoryError):
        raise EvaluationError("Expression is too complex.") from None


def format_result(value):
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e16:
            return str(int(value))
        return repr(round(value, 12))
    return str(value)

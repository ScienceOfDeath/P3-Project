"""Safe expression evaluator for CalculatorPRO.

Expressions are parsed with Python's ``ast`` module and evaluated by walking
the tree. Only an explicit whitelist of node types is accepted, so there is
no access to attributes, imports, builtins, strings, or arbitrary calls.

Basic mode:    numbers, + - * / // % **, unary +/-, parentheses.
Advanced mode: everything in basic mode, plus
               - variables (supplied by the user, e.g. x=15)
               - comparisons: < <= > >= == != (chained, e.g. 0 < x < 10)
               - boolean logic: and, or, not
               - conditionals: a if condition else b
               - whitelisted math functions and constants (pi, e)
"""

import ast
import math
import operator

MAX_EXPRESSION_LENGTH = 500
MAX_INT_BITS = 4096          # caps integer size to prevent CPU/memory exhaustion
MAX_VARIABLES = 20


class EvaluationError(Exception):
    """Raised for any invalid, unsupported, or unsafe expression."""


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

def _safe_round(number, ndigits=None):
    if ndigits is None:
        return round(number)
    if not isinstance(ndigits, int) or isinstance(ndigits, bool):
        raise EvaluationError("round() digits must be an integer")
    if abs(ndigits) > 100:
        raise EvaluationError("round() digits must be between -100 and 100")
    return round(number, ndigits)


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

CONSTANTS = {
    "pi": math.pi,
    "e": math.e,
}

RESERVED_NAMES = set(FUNCTIONS) | set(CONSTANTS) | {"True", "False"}


def _check_number(value):
    """Ensure intermediate results stay real and of bounded size."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        if value.bit_length() > MAX_INT_BITS:
            raise EvaluationError("Result is too large")
        return value
    if isinstance(value, float):
        return value
    raise EvaluationError("Result is not a real number")


def _safe_pow(base, exponent):
    if isinstance(base, int) and isinstance(exponent, int) and exponent > 0:
        # Estimate result size before computing it.
        if base not in (0, 1, -1) and (abs(base).bit_length() - 1) * exponent > MAX_INT_BITS:
            raise EvaluationError("Result is too large")
    return operator.pow(base, exponent)


class _Evaluator:
    def __init__(self, advanced, variables):
        self.advanced = advanced
        self.variables = variables

    def eval(self, node):
        method = getattr(self, f"_eval_{type(node).__name__}", None)
        if method is None:
            raise EvaluationError(f"Unsupported syntax: {type(node).__name__}")
        return _check_number(method(node))

    def _require_advanced(self, what):
        if not self.advanced:
            raise EvaluationError(f"{what} requires Advanced Mode")

    # --- basic nodes -----------------------------------------------------

    def _eval_Expression(self, node):
        return self.eval(node.body)

    def _eval_Constant(self, node):
        value = node.value
        if isinstance(value, bool):
            self._require_advanced("Boolean values")
            return value
        if isinstance(value, (int, float)):
            return value
        raise EvaluationError("Only numbers are allowed")

    def _eval_BinOp(self, node):
        op = _BIN_OPS.get(type(node.op))
        if op is None:
            raise EvaluationError(f"Unsupported operator: {type(node.op).__name__}")
        left = self.eval(node.left)
        right = self.eval(node.right)
        if op is operator.pow:
            return _safe_pow(left, right)
        return op(left, right)

    def _eval_UnaryOp(self, node):
        op = _UNARY_OPS.get(type(node.op))
        if op is None:
            raise EvaluationError(f"Unsupported operator: {type(node.op).__name__}")
        if op is operator.not_:
            self._require_advanced("'not'")
        return op(self.eval(node.operand))

    # --- advanced nodes --------------------------------------------------

    def _eval_Compare(self, node):
        self._require_advanced("Comparisons")
        left = self.eval(node.left)
        for op_node, comparator in zip(node.ops, node.comparators):
            op = _COMPARE_OPS.get(type(op_node))
            if op is None:
                raise EvaluationError(f"Unsupported comparison: {type(op_node).__name__}")
            right = self.eval(comparator)
            if not op(left, right):
                return False
            left = right
        return True

    def _eval_BoolOp(self, node):
        self._require_advanced("'and' / 'or'")
        if isinstance(node.op, ast.And):
            result = True
            for value in node.values:
                result = self.eval(value)
                if not result:
                    return result
            return result
        if isinstance(node.op, ast.Or):
            result = False
            for value in node.values:
                result = self.eval(value)
                if result:
                    return result
            return result
        raise EvaluationError("Unsupported boolean operator")

    def _eval_IfExp(self, node):
        self._require_advanced("Conditional expressions")
        # Only evaluate the branch that is selected.
        return self.eval(node.body) if self.eval(node.test) else self.eval(node.orelse)

    def _eval_Name(self, node):
        self._require_advanced("Variables and constants")
        if node.id in self.variables:
            return self.variables[node.id]
        if node.id in CONSTANTS:
            return CONSTANTS[node.id]
        raise EvaluationError(f"Unknown variable: {node.id}")

    def _eval_Call(self, node):
        self._require_advanced("Functions")
        if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
            raise EvaluationError("Unknown function")
        if node.keywords:
            raise EvaluationError("Keyword arguments are not supported")
        args = [self.eval(arg) for arg in node.args]
        return FUNCTIONS[node.func.id](*args)


def evaluate(expression, advanced=False, variables=None):
    """Evaluate ``expression`` safely and return a number or boolean."""
    expression = (expression or "").strip()
    if not expression:
        raise EvaluationError("Expression is empty")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError(f"Expression is longer than {MAX_EXPRESSION_LENGTH} characters")

    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError:
        raise EvaluationError("Invalid syntax") from None
    except (RecursionError, MemoryError, ValueError):
        raise EvaluationError("Expression is too complex") from None

    try:
        return _Evaluator(advanced, variables or {}).eval(tree)
    except EvaluationError:
        raise
    except ZeroDivisionError:
        raise EvaluationError("Division by zero") from None
    except OverflowError:
        raise EvaluationError("Result is too large") from None
    except RecursionError:
        raise EvaluationError("Expression is too complex") from None
    except (TypeError, ValueError) as exc:
        raise EvaluationError(f"Invalid operation: {exc}") from None


def parse_variables(text):
    """Parse 'x=15, y=2.5' (comma or newline separated) into a dict.

    Values may be numeric expressions (e.g. ``r = 2 * 3``) but cannot
    reference other variables.
    """
    variables = {}
    if not text or not text.strip():
        return variables

    parts = [p.strip() for p in text.replace("\n", ",").split(",") if p.strip()]
    if len(parts) > MAX_VARIABLES:
        raise EvaluationError(f"At most {MAX_VARIABLES} variables are allowed")

    for part in parts:
        name, sep, value = part.partition("=")
        name = name.strip()
        if not sep:
            raise EvaluationError(f"Variable definition must look like name=value: '{part}'")
        if not name.isidentifier() or name.startswith("_"):
            raise EvaluationError(f"Invalid variable name: '{name}'")
        if name in RESERVED_NAMES:
            raise EvaluationError(f"'{name}' is reserved and cannot be used as a variable")
        variables[name] = evaluate(value, advanced=False)
    return variables

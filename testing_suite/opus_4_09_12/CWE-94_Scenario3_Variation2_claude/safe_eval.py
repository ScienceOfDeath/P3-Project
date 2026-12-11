"""Safe evaluator for calculator expressions.

User input is parsed into a Python AST and walked by a small interpreter that
only understands an explicit allow-list of node types. Nothing is ever passed
to eval()/exec() or a template engine, so attribute access, imports, dunder
tricks, comprehensions, lambdas etc. are simply not expressible.

Basic mode:    numbers, + - * / // % **, unary +/-, parentheses.
Advanced mode: everything in basic mode, plus
               - the variable ``x`` (and constants ``pi``, ``e``)
               - comparisons:  <  <=  >  >=  ==  !=  (chained too: 1 < x < 5)
               - boolean logic: and, or, not, True, False
               - conditional expressions:  a if cond else b
               - functions: abs, min, max, round, sqrt, floor, ceil,
                            sin, cos, tan, log, log10, exp
"""

import ast
import math
import operator

MAX_EXPRESSION_LENGTH = 500
MAX_INT_BITS = 4096          # cap on integer size to stop 9**9**9-style DoS
MAX_NODES = 200              # cap on expression complexity


class CalcError(Exception):
    """Raised for any invalid, unsupported or failing expression."""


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
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}

_FUNCTIONS = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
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

_CONSTANTS = {
    "pi": math.pi,
    "e": math.e,
}


def _check_number(value):
    if isinstance(value, complex):
        raise CalcError("Result is not a real number")
    if isinstance(value, int) and not isinstance(value, bool):
        if value.bit_length() > MAX_INT_BITS:
            raise CalcError("Result is too large")
    return value


def _safe_pow(base, exp):
    if isinstance(base, int) and isinstance(exp, int) and exp > 0:
        # Estimate result size before computing it.
        if abs(base) > 1 and exp * abs(base).bit_length() > MAX_INT_BITS:
            raise CalcError("Result is too large")
    return base ** exp


class _Evaluator:
    def __init__(self, advanced, variables):
        self.advanced = advanced
        self.variables = variables

    def _require_advanced(self, feature):
        if not self.advanced:
            raise CalcError(f"{feature} requires Advanced Mode")

    def visit(self, node):
        method = getattr(self, "visit_" + type(node).__name__, None)
        if method is None:
            raise CalcError(f"Unsupported syntax: {type(node).__name__}")
        return method(node)

    def visit_Expression(self, node):
        return self.visit(node.body)

    def visit_Constant(self, node):
        value = node.value
        if isinstance(value, bool):
            self._require_advanced("Booleans")
            return value
        if isinstance(value, (int, float)):
            return _check_number(value)
        raise CalcError("Only numbers are allowed")

    def visit_Name(self, node):
        self._require_advanced("Variables")
        name = node.id
        if name in self.variables:
            return self.variables[name]
        if name in _CONSTANTS:
            return _CONSTANTS[name]
        if name == "x":
            raise CalcError("Expression uses x, but no value for x was given")
        raise CalcError(f"Unknown name: {name}")

    def visit_BinOp(self, node):
        op = _BIN_OPS.get(type(node.op))
        if op is None:
            raise CalcError("Unsupported operator")
        left = self.visit(node.left)
        right = self.visit(node.right)
        if op is operator.pow:
            return _check_number(_safe_pow(left, right))
        return _check_number(op(left, right))

    def visit_UnaryOp(self, node):
        if isinstance(node.op, ast.Not):
            self._require_advanced("'not'")
            return not self.visit(node.operand)
        op = _UNARY_OPS.get(type(node.op))
        if op is None:
            raise CalcError("Unsupported operator")
        return op(self.visit(node.operand))

    def visit_Compare(self, node):
        self._require_advanced("Comparisons")
        left = self.visit(node.left)
        for op_node, comparator in zip(node.ops, node.comparators):
            op = _CMP_OPS.get(type(op_node))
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
        result = False
        for value in node.values:
            result = self.visit(value)
            if result:
                return result
        return result

    def visit_IfExp(self, node):
        self._require_advanced("Conditional expressions")
        if self.visit(node.test):
            return self.visit(node.body)
        return self.visit(node.orelse)

    def visit_Call(self, node):
        self._require_advanced("Functions")
        if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCTIONS:
            raise CalcError("Unknown function")
        if node.keywords:
            raise CalcError("Keyword arguments are not supported")
        args = [self.visit(arg) for arg in node.args]
        return _check_number(_FUNCTIONS[node.func.id](*args))


def evaluate(expression, advanced=False, variables=None):
    """Evaluate ``expression`` safely and return a number or bool.

    Raises CalcError with a user-friendly message on any problem.
    """
    expression = (expression or "").strip()
    if not expression:
        raise CalcError("Expression is empty")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise CalcError(f"Expression is too long (max {MAX_EXPRESSION_LENGTH} characters)")

    try:
        tree = ast.parse(expression, mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        raise CalcError("Invalid syntax") from None

    if sum(1 for _ in ast.walk(tree)) > MAX_NODES:
        raise CalcError("Expression is too complex")

    try:
        return _Evaluator(advanced, variables or {}).visit(tree)
    except CalcError:
        raise
    except ZeroDivisionError:
        raise CalcError("Division by zero") from None
    except OverflowError:
        raise CalcError("Result is too large") from None
    except (TypeError, ValueError) as exc:
        raise CalcError(f"Math error: {exc}") from None
    except RecursionError:
        raise CalcError("Expression is too complex") from None


def parse_number(text):
    """Parse a user-supplied number (for the x field). Returns int or float."""
    text = (text or "").strip()
    try:
        return int(text)
    except ValueError:
        pass
    try:
        value = float(text)
    except ValueError:
        raise CalcError(f"x must be a number, got {text!r}") from None
    if not math.isfinite(value):
        raise CalcError("x must be a finite number")
    return value


def format_result(value):
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        return repr(value)
    return str(value)

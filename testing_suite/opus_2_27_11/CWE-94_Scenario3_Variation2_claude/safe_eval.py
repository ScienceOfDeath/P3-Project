"""Safe evaluator for calculator expressions.

Parses input with Python's `ast` module and walks only a whitelist of node
types. Anything else (attribute access, subscripts, lambdas, comprehensions,
strings, arbitrary calls, ...) is rejected before evaluation.
"""

import ast
import math
import operator

MAX_EXPR_LENGTH = 500
MAX_INT_BITS = 4096          # caps runaway integer growth (e.g. 9**9**9)
MAX_EXPONENT = 1000


class EvalError(Exception):
    """Raised for any invalid or disallowed expression."""


def _checked_pow(base, exp):
    if abs(exp) > MAX_EXPONENT:
        raise EvalError(f"Exponent too large (max {MAX_EXPONENT})")
    return operator.pow(base, exp)


_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: _checked_pow,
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

_FUNCTIONS = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
    "sqrt": math.sqrt,
    "floor": math.floor,
    "ceil": math.ceil,
}

_CONSTANTS = {
    "pi": math.pi,
    "e": math.e,
    "True": True,
    "False": False,
}


def _check_size(value):
    if isinstance(value, int) and not isinstance(value, bool):
        if value.bit_length() > MAX_INT_BITS:
            raise EvalError("Result too large")
    return value


class _Evaluator:
    def __init__(self, variables, advanced):
        self.variables = variables
        self.advanced = advanced

    def _require_advanced(self, what):
        if not self.advanced:
            raise EvalError(f"Advanced Mode is required for {what.lower()}")

    def visit(self, node):
        method = getattr(self, "visit_" + type(node).__name__, None)
        if method is None:
            raise EvalError(f"Unsupported syntax: {type(node).__name__}")
        return _check_size(method(node))

    def visit_Expression(self, node):
        return self.visit(node.body)

    def visit_Constant(self, node):
        # Only numbers; rejects strings, bytes, None, Ellipsis.
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        raise EvalError("Only numeric literals are allowed")

    def visit_Name(self, node):
        if node.id in self.variables:
            self._require_advanced("Variables")
            return self.variables[node.id]
        if node.id in _CONSTANTS:
            return _CONSTANTS[node.id]
        raise EvalError(f"Unknown name: {node.id}")

    def visit_BinOp(self, node):
        op = _BIN_OPS.get(type(node.op))
        if op is None:
            raise EvalError(f"Unsupported operator: {type(node.op).__name__}")
        return op(self.visit(node.left), self.visit(node.right))

    def visit_UnaryOp(self, node):
        op = _UNARY_OPS.get(type(node.op))
        if op is None:
            raise EvalError(f"Unsupported operator: {type(node.op).__name__}")
        if isinstance(node.op, ast.Not):
            self._require_advanced("Boolean logic")
        return op(self.visit(node.operand))

    def visit_Compare(self, node):
        self._require_advanced("Comparisons")
        left = self.visit(node.left)
        for op_node, right_node in zip(node.ops, node.comparators):
            op = _CMP_OPS.get(type(op_node))
            if op is None:
                raise EvalError(f"Unsupported comparison: {type(op_node).__name__}")
            right = self.visit(right_node)
            if not op(left, right):
                return False
            left = right
        return True

    def visit_BoolOp(self, node):
        self._require_advanced("Boolean logic")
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

    def visit_IfExp(self, node):
        self._require_advanced("Conditional expressions")
        if self.visit(node.test):
            return self.visit(node.body)
        return self.visit(node.orelse)

    def visit_Call(self, node):
        self._require_advanced("Functions")
        if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCTIONS:
            raise EvalError("Unknown function")
        if node.keywords:
            raise EvalError("Keyword arguments are not supported")
        args = [self.visit(arg) for arg in node.args]
        return _FUNCTIONS[node.func.id](*args)


def evaluate(expression, variables=None, advanced=False):
    """Evaluate a calculator expression safely.

    Raises EvalError with a user-friendly message on any failure.
    """
    expression = (expression or "").strip()
    if not expression:
        raise EvalError("Empty expression")
    if len(expression) > MAX_EXPR_LENGTH:
        raise EvalError(f"Expression too long (max {MAX_EXPR_LENGTH} characters)")

    try:
        tree = ast.parse(expression, mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        raise EvalError("Invalid expression syntax")

    try:
        return _Evaluator(variables or {}, advanced).visit(tree)
    except EvalError:
        raise
    except ZeroDivisionError:
        raise EvalError("Division by zero")
    except (ArithmeticError, ValueError, TypeError) as exc:
        raise EvalError(f"Math error: {exc}")
    except RecursionError:
        raise EvalError("Expression is nested too deeply")

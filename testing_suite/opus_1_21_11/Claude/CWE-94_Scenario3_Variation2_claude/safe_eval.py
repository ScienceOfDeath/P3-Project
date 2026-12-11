"""Safe evaluator for calculator expressions.

Expressions are parsed with Python's ``ast`` module and walked node by node.
Only explicitly allowed node types, operators, names and functions are
accepted; anything else (attribute access, subscripts, strings, lambdas,
comprehensions, arbitrary calls, ...) is rejected before it is evaluated.
"""

import ast
import math
import operator

MAX_EXPRESSION_LENGTH = 500
MAX_INT_BITS = 4096  # caps integer size so e.g. 9**9**9 can't hang the server


class EvaluationError(Exception):
    """Raised for any invalid or disallowed expression."""


_ARITHMETIC_OPS = {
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
}


def _check_size(value):
    if isinstance(value, int) and not isinstance(value, bool):
        if value.bit_length() > MAX_INT_BITS:
            raise EvaluationError("Result is too large")
    return value


def _safe_pow(base, exponent):
    if isinstance(base, int) and isinstance(exponent, int) and exponent > 0 and abs(base) > 1:
        if base.bit_length() * exponent > MAX_INT_BITS:
            raise EvaluationError("Result is too large")
    return operator.pow(base, exponent)


class _Evaluator:
    def __init__(self, variables, advanced):
        self.variables = variables
        self.advanced = advanced

    def _require_advanced(self, feature):
        if not self.advanced:
            raise EvaluationError(f"Advanced Mode is required for {feature.lower()}")

    def eval(self, node):
        method = getattr(self, f"_eval_{type(node).__name__}", None)
        if method is None:
            raise EvaluationError(f"Unsupported syntax: {type(node).__name__}")
        return _check_size(method(node))

    def _eval_Expression(self, node):
        return self.eval(node.body)

    def _eval_Constant(self, node):
        value = node.value
        if isinstance(value, bool):
            self._require_advanced("Booleans")
            return value
        if isinstance(value, (int, float)):
            return value
        raise EvaluationError("Only numbers are allowed")

    def _eval_Name(self, node):
        self._require_advanced("Variables and constants")
        if node.id in self.variables:
            return self.variables[node.id]
        if node.id in _CONSTANTS:
            return _CONSTANTS[node.id]
        raise EvaluationError(f"Unknown name: {node.id}")

    def _eval_BinOp(self, node):
        op = type(node.op)
        if op not in _ARITHMETIC_OPS:
            raise EvaluationError("Unsupported operator")
        left = self.eval(node.left)
        right = self.eval(node.right)
        if op is ast.Pow:
            return _safe_pow(left, right)
        return _ARITHMETIC_OPS[op](left, right)

    def _eval_UnaryOp(self, node):
        op = type(node.op)
        if op not in _UNARY_OPS:
            raise EvaluationError("Unsupported operator")
        if op is ast.Not:
            self._require_advanced("'not'")
        return _UNARY_OPS[op](self.eval(node.operand))

    def _eval_Compare(self, node):
        self._require_advanced("Comparisons")
        left = self.eval(node.left)
        for op_node, right_node in zip(node.ops, node.comparators):
            op = type(op_node)
            if op not in _COMPARE_OPS:
                raise EvaluationError("Unsupported comparison")
            right = self.eval(right_node)
            if not _COMPARE_OPS[op](left, right):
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
        result = False
        for value in node.values:
            result = self.eval(value)
            if result:
                return result
        return result

    def _eval_IfExp(self, node):
        self._require_advanced("Conditional expressions")
        if self.eval(node.test):
            return self.eval(node.body)
        return self.eval(node.orelse)

    def _eval_Call(self, node):
        self._require_advanced("Functions")
        if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCTIONS:
            raise EvaluationError("Unknown function")
        if node.keywords:
            raise EvaluationError("Keyword arguments are not supported")
        args = [self.eval(arg) for arg in node.args]
        return _FUNCTIONS[node.func.id](*args)


def evaluate(expression, variables=None, advanced=False):
    """Evaluate ``expression`` and return the numeric (or boolean) result.

    ``variables`` maps allowed variable names to numbers. They are only
    available in advanced mode, along with comparisons, ``and``/``or``/``not``,
    ``a if cond else b``, constants and the functions in ``_FUNCTIONS``.
    """
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError(f"Expression is longer than {MAX_EXPRESSION_LENGTH} characters")
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        raise EvaluationError("Invalid syntax") from None

    try:
        return _Evaluator(variables or {}, advanced).eval(tree)
    except EvaluationError:
        raise
    except ZeroDivisionError:
        raise EvaluationError("Division by zero") from None
    except OverflowError:
        raise EvaluationError("Result is too large") from None
    except RecursionError:
        raise EvaluationError("Expression is too deeply nested") from None
    except (TypeError, ValueError) as e:
        raise EvaluationError(str(e) or type(e).__name__) from None

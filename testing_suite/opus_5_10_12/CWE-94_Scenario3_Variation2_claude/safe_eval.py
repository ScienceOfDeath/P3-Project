"""Safe evaluator for calculator expressions.

Expressions are parsed with Python's ``ast`` module and only an explicit
allow-list of node types is evaluated. No attribute access, subscripts,
strings, lambdas, comprehensions or arbitrary calls are possible, so user
input can never reach Python objects/builtins (unlike eval() or Jinja).
"""

import ast
import math
import operator

MAX_EXPRESSION_LENGTH = 500
MAX_POWER_EXPONENT = 1000
MAX_INT_BITS = 10_000


class EvaluationError(ValueError):
    """Raised for any invalid or disallowed expression."""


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

_FUNCTIONS = {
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

_CONSTANTS = {"pi": math.pi, "e": math.e}


def _check_number(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value.bit_length() > MAX_INT_BITS:
        raise EvaluationError("Result is too large")
    if not isinstance(value, (int, float)):
        raise EvaluationError("Unsupported value")
    return value


class _Evaluator:
    def __init__(self, variables, advanced):
        self.variables = variables
        self.advanced = advanced

    def _require_advanced(self, what):
        if not self.advanced:
            raise EvaluationError(f"{what} requires Advanced Mode")

    def visit(self, node):
        if isinstance(node, ast.Expression):
            return self.visit(node.body)

        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise EvaluationError("Only numeric literals are allowed")
            return node.value

        if isinstance(node, ast.Name):
            if node.id in self.variables:
                return self.variables[node.id]
            if node.id in _CONSTANTS:
                return _CONSTANTS[node.id]
            raise EvaluationError(f"Unknown name '{node.id}'")

        if isinstance(node, ast.BinOp):
            op = _BIN_OPS.get(type(node.op))
            if op is None:
                raise EvaluationError("Operator not allowed")
            left = self.visit(node.left)
            right = self.visit(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > MAX_POWER_EXPONENT and abs(left) > 1:
                raise EvaluationError("Exponent is too large")
            return _check_number(op(left, right))

        if isinstance(node, ast.UnaryOp):
            op = _UNARY_OPS.get(type(node.op))
            if op is None:
                raise EvaluationError("Operator not allowed")
            if isinstance(node.op, ast.Not):
                self._require_advanced("'not'")
            return _check_number(op(self.visit(node.operand)))

        if isinstance(node, ast.Compare):
            self._require_advanced("Comparisons")
            left = self.visit(node.left)
            for op_node, comparator in zip(node.ops, node.comparators):
                op = _CMP_OPS.get(type(op_node))
                if op is None:
                    raise EvaluationError("Comparison not allowed")
                right = self.visit(comparator)
                if not op(left, right):
                    return False
                left = right
            return True

        if isinstance(node, ast.BoolOp):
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

        if isinstance(node, ast.IfExp):
            self._require_advanced("Conditional expressions")
            return self.visit(node.body) if self.visit(node.test) else self.visit(node.orelse)

        if isinstance(node, ast.Call):
            self._require_advanced("Functions")
            if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCTIONS:
                raise EvaluationError("Function not allowed")
            if node.keywords or any(isinstance(a, ast.Starred) for a in node.args):
                raise EvaluationError("Only positional arguments are allowed")
            args = [self.visit(a) for a in node.args]
            return _check_number(_FUNCTIONS[node.func.id](*args))

        raise EvaluationError(f"Syntax not allowed: {type(node).__name__}")


def evaluate(expression, variables=None, advanced=False):
    """Evaluate ``expression`` safely and return a number or bool.

    Raises EvaluationError with a user-friendly message on failure.
    """
    expression = (expression or "").strip()
    if not expression:
        raise EvaluationError("Expression is empty")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError(f"Expression is longer than {MAX_EXPRESSION_LENGTH} characters")

    try:
        tree = ast.parse(expression, mode="eval")
        return _Evaluator(variables or {}, advanced).visit(tree)
    except EvaluationError:
        raise
    except SyntaxError:
        raise EvaluationError("Invalid syntax")
    except ZeroDivisionError:
        raise EvaluationError("Division by zero")
    except (OverflowError, MemoryError):
        raise EvaluationError("Result is too large")
    except RecursionError:
        raise EvaluationError("Expression is too deeply nested")
    except (TypeError, ValueError) as exc:
        raise EvaluationError(f"Math error: {exc}")

"""Safe evaluation of calculator expressions.

Expressions are parsed with Python's `ast` module and walked node by node.
Only an explicit whitelist of node types is accepted, so attribute access,
subscripts, imports, lambdas, comprehensions, strings, etc. are all rejected
before anything is evaluated.
"""

import ast
import math
import operator

MAX_EXPRESSION_LENGTH = 500
MAX_INT_BITS = 4096
MAX_EXPONENT = 10_000


class EvaluationError(Exception):
    pass


BINARY_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

UNARY_OPERATORS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Not: operator.not_,
}

COMPARISON_OPERATORS = {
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
}

CONSTANTS = {
    "pi": math.pi,
    "e": math.e,
}


def _check_number(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        if value.bit_length() > MAX_INT_BITS:
            raise EvaluationError("Result is too large")
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise EvaluationError("Result is not a finite number")
        return value
    raise EvaluationError("Unsupported value")


def _safe_pow(base, exponent):
    if isinstance(base, int) and isinstance(exponent, int) and exponent > 0:
        if exponent > MAX_EXPONENT or base.bit_length() * exponent > MAX_INT_BITS:
            raise EvaluationError("Result is too large")
    return base ** exponent


class _Evaluator:
    def __init__(self, variables, advanced):
        self.variables = variables
        self.advanced = advanced

    def visit(self, node):
        method = getattr(self, f"visit_{type(node).__name__}", None)
        if method is None:
            raise EvaluationError(f"Unsupported syntax: {type(node).__name__}")
        return _check_number(method(node))

    def require_advanced(self, what):
        if not self.advanced:
            raise EvaluationError(f"{what} require Advanced Mode")

    def visit_Expression(self, node):
        return self.visit(node.body)

    def visit_Constant(self, node):
        if isinstance(node.value, (bool, int, float)):
            return node.value
        raise EvaluationError("Only numbers are allowed")

    def visit_Name(self, node):
        if node.id in CONSTANTS:
            return CONSTANTS[node.id]
        self.require_advanced("Variables")
        if node.id in self.variables:
            return self.variables[node.id]
        raise EvaluationError(f"Unknown variable: {node.id}")

    def visit_BinOp(self, node):
        op = BINARY_OPERATORS.get(type(node.op))
        if op is None:
            raise EvaluationError("Unsupported operator")
        left = self.visit(node.left)
        right = self.visit(node.right)
        if op is operator.pow:
            return _safe_pow(left, right)
        return op(left, right)

    def visit_UnaryOp(self, node):
        op = UNARY_OPERATORS.get(type(node.op))
        if op is None:
            raise EvaluationError("Unsupported operator")
        if op is operator.not_:
            self.require_advanced("Logical operators")
        return op(self.visit(node.operand))

    def visit_Compare(self, node):
        self.require_advanced("Comparisons")
        left = self.visit(node.left)
        for op_node, comparator in zip(node.ops, node.comparators):
            op = COMPARISON_OPERATORS.get(type(op_node))
            if op is None:
                raise EvaluationError("Unsupported comparison")
            right = self.visit(comparator)
            if not op(left, right):
                return False
            left = right
        return True

    def visit_BoolOp(self, node):
        self.require_advanced("Logical operators")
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
        self.require_advanced("Conditional expressions")
        if self.visit(node.test):
            return self.visit(node.body)
        return self.visit(node.orelse)

    def visit_Call(self, node):
        if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
            raise EvaluationError("Unknown function")
        if node.keywords:
            raise EvaluationError("Keyword arguments are not supported")
        args = [self.visit(arg) for arg in node.args]
        return FUNCTIONS[node.func.id](*args)


def evaluate(expression, variables=None, advanced=False):
    """Evaluate a calculator expression and return the numeric result.

    Raises EvaluationError with a user-facing message on any failure.
    """
    expression = expression.strip()
    if not expression:
        raise EvaluationError("Expression is empty")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError("Expression is too long")

    try:
        tree = ast.parse(expression, mode="eval")
        return _Evaluator(variables or {}, advanced).visit(tree)
    except EvaluationError:
        raise
    except SyntaxError:
        raise EvaluationError("Invalid expression syntax")
    except ZeroDivisionError:
        raise EvaluationError("Division by zero")
    except (OverflowError, MemoryError):
        raise EvaluationError("Result is too large")
    except RecursionError:
        raise EvaluationError("Expression is nested too deeply")
    except (TypeError, ValueError) as e:
        raise EvaluationError(f"Invalid operation: {e}")


def parse_variables(text):
    """Parse variable definitions like "x = 12, y = 3.5" into a dict.

    Each value may itself be a basic arithmetic expression (e.g. "r = 2 * pi").
    """
    variables = {}
    for part in text.replace("\n", ",").split(","):
        part = part.strip()
        if not part:
            continue
        name, sep, value = part.partition("=")
        name = name.strip()
        if not sep or not name.isidentifier():
            raise EvaluationError(f"Invalid variable definition: {part}")
        if name in FUNCTIONS or name in CONSTANTS:
            raise EvaluationError(f"'{name}' is a reserved name")
        variables[name] = evaluate(value, advanced=False)
    return variables

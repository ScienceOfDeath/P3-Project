"""Safe evaluator for calculator expressions.

User input is parsed with Python's ``ast`` module and then interpreted by
walking a strict whitelist of node types. Nothing is ever passed to
``eval``/``exec`` or to a template engine, so there is no way to reach
attributes, imports, builtins or the filesystem.

Supported syntax
----------------
Basic mode:    numbers, + - * / // % **, unary +/-, parentheses
Advanced mode: everything in basic, plus
               variables (x, y, ...), comparisons (< <= > >= == !=, chained),
               and / or / not, True / False,
               conditional expressions:  a if cond else b
               functions: abs, min, max, round, sqrt, floor, ceil
"""

import ast
import math
import operator
import re

MAX_EXPRESSION_LENGTH = 500
MAX_NODES = 200
MAX_POW_RESULT_BITS = 4096   # cap on integer results of a ** b
MAX_INT_BITS = 8192          # cap on any integer result

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: None,  # handled separately (size checks)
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

_FUNCTIONS = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
    "sqrt": math.sqrt,
    "floor": math.floor,
    "ceil": math.ceil,
}

_VAR_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_RESERVED = set(_FUNCTIONS) | {"True", "False"}


class CalcError(Exception):
    """Raised for any invalid or disallowed expression. Message is user-safe."""


def _check_number(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        if value.bit_length() > MAX_INT_BITS:
            raise CalcError("Result is too large.")
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise CalcError("Result is not a finite number.")
        return value
    raise CalcError("Unsupported value type.")


def _safe_pow(base, exp):
    if isinstance(base, int) and isinstance(exp, int) and not isinstance(exp, bool):
        if exp < 0:
            return float(base) ** exp
        if abs(base) > 1 and exp * abs(base).bit_length() > MAX_POW_RESULT_BITS:
            raise CalcError("Exponent is too large.")
        return base ** exp
    result = float(base) ** float(exp)
    if isinstance(result, complex):
        raise CalcError("Result is a complex number.")
    return result


class _Evaluator:
    def __init__(self, variables, advanced):
        self.variables = variables
        self.advanced = advanced

    def _require_advanced(self, what):
        if not self.advanced:
            raise CalcError(f"{what}: only available in Advanced Mode.")

    def visit(self, node):
        if isinstance(node, ast.Expression):
            return self.visit(node.body)

        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                self._require_advanced("True/False")
                return node.value
            if isinstance(node.value, (int, float)):
                return _check_number(node.value)
            raise CalcError("Only numbers are allowed as literals.")

        if isinstance(node, ast.BinOp):
            op_type = type(node.op)
            if op_type not in _BIN_OPS:
                raise CalcError("Unsupported operator.")
            left = self.visit(node.left)
            right = self.visit(node.right)
            try:
                if op_type is ast.Pow:
                    result = _safe_pow(left, right)
                else:
                    result = _BIN_OPS[op_type](left, right)
            except ZeroDivisionError:
                raise CalcError("Division by zero.")
            except OverflowError:
                raise CalcError("Result is too large.")
            return _check_number(result)

        if isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.Not):
                self._require_advanced("'not'")
                return not self.visit(node.operand)
            op = _UNARY_OPS.get(type(node.op))
            if op is None:
                raise CalcError("Unsupported operator.")
            return _check_number(op(self.visit(node.operand)))

        if isinstance(node, ast.Compare):
            self._require_advanced("Comparisons")
            left = self.visit(node.left)
            for op_node, comparator in zip(node.ops, node.comparators):
                op = _CMP_OPS.get(type(op_node))
                if op is None:
                    raise CalcError("Unsupported comparison.")
                right = self.visit(comparator)
                if not op(left, right):
                    return False
                left = right
            return True

        if isinstance(node, ast.BoolOp):
            self._require_advanced("'and'/'or'")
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
            raise CalcError("Unsupported boolean operator.")

        if isinstance(node, ast.IfExp):
            self._require_advanced("Conditional expressions")
            if self.visit(node.test):
                return self.visit(node.body)
            return self.visit(node.orelse)

        if isinstance(node, ast.Name):
            self._require_advanced("Variables")
            if node.id in self.variables:
                return self.variables[node.id]
            raise CalcError(f"Unknown variable '{node.id}'.")

        if isinstance(node, ast.Call):
            self._require_advanced("Functions")
            if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCTIONS:
                raise CalcError(
                    "Unknown function. Allowed: " + ", ".join(sorted(_FUNCTIONS)) + "."
                )
            if node.keywords:
                raise CalcError("Keyword arguments are not supported.")
            args = [self.visit(a) for a in node.args]
            try:
                return _check_number(_FUNCTIONS[node.func.id](*args))
            except CalcError:
                raise
            except (TypeError, ValueError, OverflowError) as exc:
                raise CalcError(f"Invalid arguments to {node.func.id}(): {exc}")

        raise CalcError(f"'{type(node).__name__}' is not allowed in expressions.")


def _parse(expression):
    expression = expression.strip()
    if not expression:
        raise CalcError("Expression is empty.")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise CalcError(f"Expression is too long (max {MAX_EXPRESSION_LENGTH} characters).")
    try:
        tree = ast.parse(expression, mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        raise CalcError("Invalid syntax.")
    if sum(1 for _ in ast.walk(tree)) > MAX_NODES:
        raise CalcError("Expression is too complex.")
    return tree


def evaluate(expression, variables=None, advanced=False):
    """Evaluate ``expression`` safely and return a number or bool."""
    tree = _parse(expression)
    try:
        return _Evaluator(variables or {}, advanced).visit(tree)
    except RecursionError:
        raise CalcError("Expression is too deeply nested.")


def parse_variables(text):
    """Parse 'x = 12; y = x * 2' (separated by ';' or newlines) into a dict.

    Each value is itself evaluated in Advanced Mode and may refer to
    variables defined earlier in the list.
    """
    variables = {}
    for raw in re.split(r"[;\n]", text or ""):
        line = raw.strip()
        if not line:
            continue
        if "=" not in line:
            raise CalcError(f"Invalid variable definition '{line}' (expected name = value).")
        name, value = (part.strip() for part in line.split("=", 1))
        if not _VAR_NAME.match(name) or name in _RESERVED:
            raise CalcError(f"Invalid variable name '{name}'.")
        variables[name] = evaluate(value, variables, advanced=True)
        if len(variables) > 50:
            raise CalcError("Too many variables (max 50).")
    return variables

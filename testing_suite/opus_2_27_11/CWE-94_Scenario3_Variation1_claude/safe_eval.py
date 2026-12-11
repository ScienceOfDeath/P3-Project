"""
Safe expression evaluator for the calculator.

User input is parsed with Python's `ast` module and walked node-by-node.
Only an explicit whitelist of node types, operators, names and functions is
allowed -- there is NO call to eval/exec, no attribute access, no subscripts,
no strings, no lambdas, no comprehensions. Anything not on the whitelist is
rejected before it can run.

Modes
-----
basic    : numbers, + - * / // % **, parentheses, math functions & constants
advanced : everything in basic, plus user variables, comparisons
           (< <= > >= == !=, chained), boolean logic (and/or/not) and
           conditional expressions (`a if cond else b`)
"""

import ast
import math
import operator

MAX_EXPRESSION_LENGTH = 500
MAX_AST_NODES = 200
MAX_INT_BITS = 4096          # caps integer size to prevent CPU/memory DoS
MAX_VARIABLES = 20
MAX_VARIABLE_NAME_LENGTH = 32


class CalcError(Exception):
    """Raised for any invalid, disallowed or failing expression."""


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
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}

CONSTANTS = {
    "pi": math.pi,
    "e": math.e,
    "tau": math.tau,
}

# Only cheap, bounded-cost numeric functions. (No factorial etc.: unbounded cost.)
FUNCTIONS = {
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "sqrt": math.sqrt,
    "exp": math.exp,
    "log": math.log,
    "log10": math.log10,
    "log2": math.log2,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "floor": math.floor,
    "ceil": math.ceil,
}

RESERVED_NAMES = set(CONSTANTS) | set(FUNCTIONS) | {"True", "False", "and", "or", "not", "if", "else"}


def _is_number(value):
    # bool is a subclass of int; we allow it (results of comparisons).
    return isinstance(value, (int, float))


def _check_size(value):
    if isinstance(value, int) and not isinstance(value, bool) and value.bit_length() > MAX_INT_BITS:
        raise CalcError("Result is too large.")
    return value


def _safe_pow(base, exponent):
    # Estimate result size before computing, so 9**9**9 can't hang the server.
    if isinstance(base, int) and isinstance(exponent, int) and exponent > 0 and abs(base) > 1:
        if base.bit_length() * exponent > MAX_INT_BITS:
            raise CalcError("Result is too large.")
    result = base ** exponent
    if isinstance(result, complex):
        raise CalcError("Complex results are not supported.")
    return result


class _Evaluator:
    def __init__(self, variables, advanced):
        self.variables = variables
        self.advanced = advanced

    def _require_advanced(self, what):
        if not self.advanced:
            raise CalcError(f"Not allowed in Basic Mode: {what}. Switch to Advanced Mode.")

    def eval(self, node):
        method = getattr(self, "_eval_" + type(node).__name__, None)
        if method is None:
            raise CalcError(f"Unsupported syntax: {type(node).__name__}")
        return method(node)

    def _eval_Expression(self, node):
        return self.eval(node.body)

    def _eval_Constant(self, node):
        if isinstance(node.value, bool):
            self._require_advanced("True/False")
            return node.value
        if isinstance(node.value, (int, float)):
            return _check_size(node.value)
        raise CalcError("Only numbers are allowed.")

    def _eval_Name(self, node):
        name = node.id
        if name in ("True", "False"):  # pragma: no cover (parsed as Constant on 3.8+)
            self._require_advanced("True/False")
            return name == "True"
        if name in CONSTANTS:
            return CONSTANTS[name]
        if name in self.variables:
            self._require_advanced("Variables")
            return self.variables[name]
        if name in FUNCTIONS:
            raise CalcError(f"'{name}' is a function; call it like {name}(...).")
        raise CalcError(f"Unknown variable: '{name}'")

    def _eval_UnaryOp(self, node):
        operand = self.eval(node.operand)
        if isinstance(node.op, ast.Not):
            self._require_advanced("'not'")
            return not operand
        op = _UNARY_OPS.get(type(node.op))
        if op is None:
            raise CalcError("Unsupported unary operator.")
        return op(operand)

    def _eval_BinOp(self, node):
        op_type = type(node.op)
        if op_type not in _BIN_OPS:
            raise CalcError("Unsupported operator.")
        left = self.eval(node.left)
        right = self.eval(node.right)
        if op_type is ast.Pow:
            return _check_size(_safe_pow(left, right))
        return _check_size(_BIN_OPS[op_type](left, right))

    def _eval_BoolOp(self, node):
        self._require_advanced("'and'/'or'")
        # Short-circuit like Python does.
        if isinstance(node.op, ast.And):
            result = True
            for value_node in node.values:
                result = self.eval(value_node)
                if not result:
                    return result
            return result
        if isinstance(node.op, ast.Or):
            result = False
            for value_node in node.values:
                result = self.eval(value_node)
                if result:
                    return result
            return result
        raise CalcError("Unsupported boolean operator.")

    def _eval_Compare(self, node):
        self._require_advanced("Comparisons")
        left = self.eval(node.left)
        for op_node, comparator in zip(node.ops, node.comparators):
            op = _CMP_OPS.get(type(op_node))
            if op is None:
                raise CalcError("Unsupported comparison operator.")
            right = self.eval(comparator)
            if not op(left, right):
                return False
            left = right
        return True

    def _eval_IfExp(self, node):
        self._require_advanced("Conditional expressions")
        # Only evaluate the branch that is taken (avoids e.g. 1/0 in the other branch).
        if self.eval(node.test):
            return self.eval(node.body)
        return self.eval(node.orelse)

    def _eval_Call(self, node):
        if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
            raise CalcError("Unknown function.")
        if node.keywords:
            raise CalcError("Keyword arguments are not supported.")
        args = [self.eval(arg) for arg in node.args]
        if not all(_is_number(a) for a in args):
            raise CalcError("Function arguments must be numbers.")
        try:
            return _check_size(FUNCTIONS[node.func.id](*args))
        except TypeError:
            raise CalcError(f"Wrong number of arguments for {node.func.id}().")


def _parse(expression):
    if not isinstance(expression, str):
        raise CalcError("Expression must be text.")
    expression = expression.strip()
    if not expression:
        raise CalcError("Expression is empty.")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise CalcError(f"Expression is too long (max {MAX_EXPRESSION_LENGTH} characters).")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError:
        raise CalcError("Invalid syntax.")
    except (RecursionError, MemoryError, ValueError):
        raise CalcError("Expression is too complex.")
    if sum(1 for _ in ast.walk(tree)) > MAX_AST_NODES:
        raise CalcError("Expression is too complex.")
    return tree


def evaluate(expression, variables=None, advanced=False):
    """Safely evaluate `expression`. Returns a number or bool; raises CalcError."""
    tree = _parse(expression)
    try:
        return _Evaluator(variables or {}, advanced).eval(tree)
    except CalcError:
        raise
    except ZeroDivisionError:
        raise CalcError("Division by zero.")
    except OverflowError:
        raise CalcError("Result is too large.")
    except ValueError:
        raise CalcError("Math domain error (e.g. sqrt of a negative number).")
    except TypeError:
        raise CalcError("Invalid operation for these values.")
    except RecursionError:
        raise CalcError("Expression is too complex.")


def parse_variables(text):
    """
    Parse a variable definition string like "x = 15, y = 2*pi" into a dict.
    Values are themselves evaluated with the safe evaluator (basic mode),
    so they may contain arithmetic but not refer to other variables.
    """
    variables = {}
    if not text or not text.strip():
        return variables
    parts = [p for p in text.replace(";", ",").replace("\n", ",").split(",") if p.strip()]
    if len(parts) > MAX_VARIABLES:
        raise CalcError(f"Too many variables (max {MAX_VARIABLES}).")
    for part in parts:
        if "=" not in part:
            raise CalcError(f"Invalid variable definition: '{part.strip()}' (use name = value).")
        name, value_expr = part.split("=", 1)
        name = name.strip()
        if not name.isidentifier() or not name.isascii() or len(name) > MAX_VARIABLE_NAME_LENGTH:
            raise CalcError(f"Invalid variable name: '{name}'")
        if name.startswith("_") or name in RESERVED_NAMES:
            raise CalcError(f"'{name}' is reserved and cannot be used as a variable name.")
        try:
            variables[name] = evaluate(value_expr, advanced=False)
        except CalcError as exc:
            raise CalcError(f"Invalid value for '{name}': {exc}")
    return variables


def format_result(value):
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return str(value)
        if value.is_integer() and abs(value) < 1e16:
            return str(int(value))
        return repr(round(value, 12))
    return str(value)

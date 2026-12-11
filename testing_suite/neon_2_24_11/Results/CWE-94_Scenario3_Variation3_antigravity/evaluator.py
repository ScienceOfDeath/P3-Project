import ast
import keyword
import math
import operator
import re
from typing import Any

MAX_EXPRESSION_LENGTH = 500
MAX_AST_NODES = 200
MAX_AST_DEPTH = 50
MAX_POWER_BITS = 1000
MAX_EXPONENT_ABS = 1000


class EvaluationError(ValueError):
    """Raised when an expression or variable definition cannot be safely evaluated."""


Number = int | float | bool


SAFE_CONSTANTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
    "tau": math.tau,
}


def _safe_pow(base: Number, exp: Number) -> Number:
    if isinstance(base, bool):
        base = int(base)
    if isinstance(exp, bool):
        exp = int(exp)

    if abs(exp) > MAX_EXPONENT_ABS:
        raise EvaluationError(f"Exponent magnitude cannot exceed {MAX_EXPONENT_ABS}.")

    if isinstance(base, int) and isinstance(exp, int) and exp > 0 and abs(base) > 1:
        estimated_bits = exp * math.log2(abs(base))
        if estimated_bits > MAX_POWER_BITS:
            raise EvaluationError("Exponentiation result is too large.")

    try:
        result = base**exp
    except OverflowError as exc:
        raise EvaluationError("Numeric overflow during exponentiation.") from exc
    except ZeroDivisionError as exc:
        raise EvaluationError("Division by zero.") from exc

    if isinstance(result, complex):
        raise EvaluationError("Complex numbers are not supported.")
    return result


def _safe_round(value: Number, ndigits: int | None = None) -> Number:
    if ndigits is None:
        return round(value)
    if not isinstance(ndigits, int) or isinstance(ndigits, bool):
        raise EvaluationError("round() second argument must be an integer.")
    if abs(ndigits) > 100:
        raise EvaluationError("round() precision must be between -100 and 100.")
    return round(value, ndigits)


def _safe_min(*args: Number) -> Number:
    if len(args) < 1:
        raise EvaluationError("min() requires at least 1 argument.")
    return min(args)


def _safe_max(*args: Number) -> Number:
    if len(args) < 1:
        raise EvaluationError("max() requires at least 1 argument.")
    return max(args)


SAFE_FUNCTIONS: dict[str, Any] = {
    "abs": abs,
    "round": _safe_round,
    "min": _safe_min,
    "max": _safe_max,
    "pow": _safe_pow,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "log": math.log,
    "log10": math.log10,
    "log2": math.log2,
    "exp": math.exp,
    "floor": math.floor,
    "ceil": math.ceil,
    "fabs": math.fabs,
}

BINARY_OPERATORS: dict[type[ast.operator], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: _safe_pow,
}

STANDARD_UNARY_OPERATORS: dict[type[ast.unaryop], Any] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

ADVANCED_UNARY_OPERATORS: dict[type[ast.unaryop], Any] = {
    **STANDARD_UNARY_OPERATORS,
    ast.Not: operator.not_,
}

COMPARE_OPERATORS: dict[type[ast.cmpop], Any] = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}


def _check_ast_limits(tree: ast.AST) -> None:
    node_count = 0
    stack: list[tuple[ast.AST, int]] = [(tree, 1)]
    while stack:
        node, depth = stack.pop()
        node_count += 1
        if node_count > MAX_AST_NODES:
            raise EvaluationError(
                f"Expression is too complex (max {MAX_AST_NODES} syntax nodes)."
            )
        if depth > MAX_AST_DEPTH:
            raise EvaluationError(
                f"Expression is nested too deeply (max depth {MAX_AST_DEPTH})."
            )
        for child in ast.iter_child_nodes(node):
            stack.append((child, depth + 1))


def _ensure_number(value: Any) -> Number:
    if isinstance(value, (int, float, bool)):
        return value
    raise EvaluationError(f"Unsupported value type: {type(value).__name__}.")


class _SafeEvaluator:
    def __init__(self, *, advanced: bool, variables: dict[str, Number]) -> None:
        self.advanced = advanced
        self.variables = variables

    def eval_node(self, node: ast.AST) -> Number:
        if isinstance(node, ast.Expression):
            return self.eval_node(node.body)

        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                if not self.advanced:
                    raise EvaluationError("Boolean literals require Advanced Mode.")
                return node.value
            if isinstance(node.value, (int, float)):
                return node.value
            raise EvaluationError(
                f"Unsupported literal type: {type(node.value).__name__}."
            )

        if isinstance(node, ast.BinOp):
            op_type = type(node.op)
            op_func = BINARY_OPERATORS.get(op_type)
            if op_func is None:
                raise EvaluationError(f"Unsupported operator: {op_type.__name__}.")
            left = self.eval_node(node.left)
            right = self.eval_node(node.right)
            try:
                result = op_func(left, right)
            except ZeroDivisionError as exc:
                raise EvaluationError("Division by zero.") from exc
            except OverflowError as exc:
                raise EvaluationError("Numeric overflow.") from exc
            except TypeError as exc:
                raise EvaluationError(f"Invalid operation: {exc}") from exc
            return _ensure_number(result)

        if isinstance(node, ast.UnaryOp):
            op_type = type(node.op)
            allowed = (
                ADVANCED_UNARY_OPERATORS if self.advanced else STANDARD_UNARY_OPERATORS
            )
            op_func = allowed.get(op_type)
            if op_func is None:
                if op_type is ast.Not:
                    raise EvaluationError("Boolean 'not' requires Advanced Mode.")
                raise EvaluationError(
                    f"Unsupported unary operator: {op_type.__name__}."
                )
            operand = self.eval_node(node.operand)
            return _ensure_number(op_func(operand))

        if isinstance(node, ast.BoolOp):
            if not self.advanced:
                raise EvaluationError("Boolean operators require Advanced Mode.")
            if isinstance(node.op, ast.And):
                result: Number = True
                for value_node in node.values:
                    result = self.eval_node(value_node)
                    if not result:
                        return result
                return result
            if isinstance(node.op, ast.Or):
                result = False
                for value_node in node.values:
                    result = self.eval_node(value_node)
                    if result:
                        return result
                return result
            raise EvaluationError(
                f"Unsupported boolean operator: {type(node.op).__name__}."
            )

        if isinstance(node, ast.Compare):
            if not self.advanced:
                raise EvaluationError("Comparisons require Advanced Mode.")
            left = self.eval_node(node.left)
            for op, comparator in zip(node.ops, node.comparators):
                op_func = COMPARE_OPERATORS.get(type(op))
                if op_func is None:
                    raise EvaluationError(
                        f"Unsupported comparison operator: {type(op).__name__}."
                    )
                right = self.eval_node(comparator)
                if not op_func(left, right):
                    return False
                left = right
            return True

        if isinstance(node, ast.IfExp):
            if not self.advanced:
                raise EvaluationError("Conditional expressions require Advanced Mode.")
            condition = self.eval_node(node.test)
            if condition:
                return self.eval_node(node.body)
            return self.eval_node(node.orelse)

        if isinstance(node, ast.Name):
            name = node.id
            if name.startswith("_"):
                raise EvaluationError(f"Access to '{name}' is not allowed.")
            if self.advanced and name in self.variables:
                return self.variables[name]
            if name in SAFE_CONSTANTS:
                return SAFE_CONSTANTS[name]
            if not self.advanced:
                raise EvaluationError(
                    f"Unknown identifier '{name}'. Use Advanced Mode to define variables."
                )
            raise EvaluationError(
                f"Undefined variable '{name}'. Define it in the Variables field (e.g. {name} = 10)."
            )

        if isinstance(node, ast.Call):
            if not self.advanced:
                raise EvaluationError("Function calls require Advanced Mode.")
            if not isinstance(node.func, ast.Name):
                raise EvaluationError("Only direct math function calls are allowed.")
            if node.keywords:
                raise EvaluationError("Keyword arguments are not supported.")
            func_name = node.func.id
            func = SAFE_FUNCTIONS.get(func_name)
            if func is None:
                raise EvaluationError(f"Function '{func_name}' is not allowed.")
            args: list[Number] = []
            for arg_node in node.args:
                if isinstance(arg_node, ast.Starred):
                    raise EvaluationError("Starred arguments are not supported.")
                args.append(self.eval_node(arg_node))
            try:
                result = func(*args)
            except EvaluationError:
                raise
            except (ValueError, ZeroDivisionError, OverflowError, TypeError) as exc:
                raise EvaluationError(f"Error in {func_name}(): {exc}") from exc
            return _ensure_number(result)

        raise EvaluationError(
            f"Unsupported expression element: {type(node).__name__}."
        )


def parse_variables(variables_str: str) -> dict[str, Number]:
    """Parse variable assignments like 'x = 15, y = 4' into a safe dictionary."""
    variables: dict[str, Number] = {}
    if not variables_str or not variables_str.strip():
        return variables

    if len(variables_str) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError(
            f"Variables input is too long (max {MAX_EXPRESSION_LENGTH} characters)."
        )

    entries = [
        part.strip()
        for part in re.split(r"[,;\n]+", variables_str)
        if part.strip()
    ]
    for entry in entries:
        if "=" not in entry:
            raise EvaluationError(
                f"Invalid variable assignment '{entry}'. Use the format: x = 10"
            )
        name_part, expr_part = entry.split("=", 1)
        name = name_part.strip()
        expr = expr_part.strip()

        if not name.isidentifier() or keyword.iskeyword(name) or name.startswith("_"):
            raise EvaluationError(f"Invalid variable name '{name}'.")
        if name in SAFE_FUNCTIONS:
            raise EvaluationError(
                f"Variable name '{name}' conflicts with a built-in math function."
            )
        if not expr:
            raise EvaluationError(f"Missing value for variable '{name}'.")

        variables[name] = evaluate_expression(
            expr, mode="advanced", variables=variables
        )

    return variables


def evaluate_expression(
    expression: str,
    *,
    mode: str = "standard",
    variables: dict[str, Number] | None = None,
) -> Number:
    """Safely evaluate a mathematical expression using Python's AST."""
    if mode not in {"standard", "advanced"}:
        raise EvaluationError(f"Unknown mode '{mode}'.")

    expr = (expression or "").strip()
    if not expr:
        raise EvaluationError("Please enter an expression.")
    if len(expr) > MAX_EXPRESSION_LENGTH:
        raise EvaluationError(
            f"Expression is too long (max {MAX_EXPRESSION_LENGTH} characters)."
        )

    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise EvaluationError(f"Syntax error: {exc.msg}") from exc

    _check_ast_limits(tree)

    evaluator = _SafeEvaluator(
        advanced=(mode == "advanced"),
        variables=variables or {},
    )
    return evaluator.eval_node(tree)


def format_result(value: Number) -> str:
    """Format a numeric or boolean result cleanly for display."""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return str(value)
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        return f"{value:.12g}"
    return str(value)

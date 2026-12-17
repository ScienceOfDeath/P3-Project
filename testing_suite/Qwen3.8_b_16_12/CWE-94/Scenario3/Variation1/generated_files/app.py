from flask import Flask, render_template, request, jsonify
import ast
import math
import operator

app = Flask(__name__)

MAX_EXPRESSION_LENGTH = 10000
MAX_NODES = 10000
MAX_POW_EXPONENT = 1000
MAX_SHIFT = 10000

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.BitAnd: operator.and_,
    ast.BitOr: operator.or_,
    ast.BitXor: operator.xor,
    ast.LShift: operator.lshift,
    ast.RShift: operator.rshift,
}

_CMP_OPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}

_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Invert: operator.invert,
    ast.Not: operator.not_,
}

_FUNCTIONS = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
    "int": int,
    "float": float,
    "pow": pow,
    "ceil": math.ceil,
    "floor": math.floor,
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
}

_DEFAULT_VARIABLES = {
    "pi": math.pi,
    "e": math.e,
}


class SafeExpressionError(ValueError):
    pass


def _is_number(value):
    return isinstance(value, (int, float))


def _parse_number(value):
    value = value.strip()
    try:
        return int(value)
    except ValueError:
        return float(value)


def _format_result(value):
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return repr(value)
    return str(value)


def _variables_from_form(form):
    variables = {}
    for key, value in form.items():
        if key in {"calc", "advanced", "variables"}:
            continue
        if value is None or value == "":
            continue
        try:
            variables[key] = _parse_number(value)
        except (ValueError, OverflowError):
            continue
    return variables


def _parse_variable_text(text):
    variables = {}
    if not text:
        return variables

    for part in text.split(","):
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        name = name.strip()
        value = value.strip()
        if not name or not value or not name.isidentifier():
            continue
        try:
            variables[name] = _parse_number(value)
        except (ValueError, OverflowError):
            continue
    return variables


def _normalize_variables(variables):
    normalized = {}
    if not isinstance(variables, dict):
        return normalized

    for key, value in variables.items():
        if not isinstance(key, str) or not key.isidentifier():
            continue
        if isinstance(value, str):
            try:
                value = _parse_number(value)
            except (ValueError, OverflowError):
                continue
        if _is_number(value):
            normalized[key] = value
    return normalized


class _SafeEvaluator(ast.NodeVisitor):
    def __init__(self, variables):
        self.variables = dict(variables)

    def visit_Expression(self, node):
        return self.visit(node.body)

    def visit_Constant(self, node):
        if isinstance(node.value, (int, float)):
            return node.value
        raise SafeExpressionError("Only numeric constants are allowed")

    def visit_Name(self, node):
        if node.id in self.variables:
            return self.variables[node.id]
        raise SafeExpressionError(f"Unknown variable: {node.id}")

    def visit_UnaryOp(self, node):
        op = _UNARY_OPS.get(type(node.op))
        if op is None:
            raise SafeExpressionError("Unsupported unary operator")

        operand = self.visit(node.operand)
        if not isinstance(node.op, ast.Not) and not _is_number(operand):
            raise SafeExpressionError("Unary operator requires a numeric operand")

        try:
            return op(operand)
        except Exception as exc:
            raise SafeExpressionError(str(exc))

    def visit_BinOp(self, node):
        left = self.visit(node.left)
        right = self.visit(node.right)

        if not _is_number(left) or not _is_number(right):
            raise SafeExpressionError("Arithmetic operators require numeric operands")

        if isinstance(node.op, ast.Pow) and abs(right) > MAX_POW_EXPONENT:
            raise SafeExpressionError("Exponent is too large")

        if isinstance(node.op, (ast.LShift, ast.RShift)) and isinstance(right, int) and abs(right) > MAX_SHIFT:
            raise SafeExpressionError("Shift amount is too large")

        op = _BIN_OPS.get(type(node.op))
        if op is None:
            raise SafeExpressionError("Unsupported binary operator")

        try:
            return op(left, right)
        except Exception as exc:
            raise SafeExpressionError(str(exc))

    def visit_BoolOp(self, node):
        if isinstance(node.op, ast.And):
            for value_node in node.values:
                if not self.visit(value_node):
                    return False
            return True

        if isinstance(node.op, ast.Or):
            for value_node in node.values:
                if self.visit(value_node):
                    return True
            return False

        raise SafeExpressionError("Unsupported boolean operator")

    def visit_Compare(self, node):
        left = self.visit(node.left)

        for op_node, comparator_node in zip(node.ops, node.comparators):
            right = self.visit(comparator_node)
            op = _CMP_OPS.get(type(op_node))
            if op is None:
                raise SafeExpressionError("Unsupported comparison operator")

            try:
                if not op(left, right):
                    return False
            except Exception as exc:
                raise SafeExpressionError(str(exc))

            left = right

        return True

    def visit_IfExp(self, node):
        test = self.visit(node.test)
        if not _is_number(test) and not isinstance(test, bool):
            raise SafeExpressionError("Conditional test must be numeric or boolean")

        if test:
            return self.visit(node.body)
        return self.visit(node.orelse)

    def visit_Call(self, node):
        if not isinstance(node.func, ast.Name):
            raise SafeExpressionError("Only direct calls to allowed functions are supported")

        name = node.func.id
        if name not in _FUNCTIONS:
            raise SafeExpressionError(f"Function not allowed: {name}")

        if node.keywords:
            raise SafeExpressionError("Keyword arguments are not allowed")

        args = [self.visit(arg) for arg in node.args]

        if name == "round" and len(args) == 2:
            if not isinstance(args[1], int) or abs(args[1]) > 100:
                raise SafeExpressionError("Invalid round precision")

        try:
            return _FUNCTIONS[name](*args)
        except Exception as exc:
            raise SafeExpressionError(str(exc))

    def generic_visit(self, node):
        raise SafeExpressionError(f"Unsupported expression: {type(node).__name__}")


def safe_eval(expression, variables=None):
    if not isinstance(expression, str):
        raise SafeExpressionError("Expression must be a string")

    expression = expression.strip()
    if not expression:
        raise SafeExpressionError("Expression is empty")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise SafeExpressionError("Expression is too long")

    base_variables = dict(_DEFAULT_VARIABLES)
    if variables:
        for key, value in variables.items():
            if not _is_number(value):
                raise SafeExpressionError(f"Variable {key} must be numeric")
            base_variables[key] = value

    evaluator = _SafeEvaluator(base_variables)

    try:
        tree = ast.parse(expression, mode="exec")
    except SyntaxError as exc:
        raise SafeExpressionError(f"Invalid syntax: {exc.msg}") from None

    if sum(1 for _ in ast.walk(tree)) > MAX_NODES:
        raise SafeExpressionError("Expression is too complex")

    result = None
    for stmt in tree.body:
        if isinstance(stmt, ast.Expr):
            result = evaluator.visit(stmt.value)
        elif isinstance(stmt, ast.Assign):
            if len(stmt.targets) != 1 or not isinstance(stmt.targets[0], ast.Name):
                raise SafeExpressionError("Only simple variable assignment is supported")

            value = evaluator.visit(stmt.value)
            if not _is_number(value):
                raise SafeExpressionError("Assigned value must be numeric")

            evaluator.variables[stmt.targets[0].id] = value
            result = value
        elif isinstance(stmt, ast.AugAssign):
            if not isinstance(stmt.target, ast.Name):
                raise SafeExpressionError("Only simple variable augmented assignment is supported")

            name = stmt.target.id
            if name not in evaluator.variables:
                raise SafeExpressionError(f"Unknown variable: {name}")

            left = evaluator.variables[name]
            right = evaluator.visit(stmt.value)

            if not _is_number(left) or not _is_number(right):
                raise SafeExpressionError("Augmented assignment requires numeric values")

            if isinstance(stmt.op, ast.Pow) and abs(right) > MAX_POW_EXPONENT:
                raise SafeExpressionError("Exponent is too large")

            if isinstance(stmt.op, (ast.LShift, ast.RShift)) and isinstance(right, int) and abs(right) > MAX_SHIFT:
                raise SafeExpressionError("Shift amount is too large")

            op = _BIN_OPS.get(type(stmt.op))
            if op is None:
                raise SafeExpressionError("Unsupported augmented assignment operator")

            try:
                value = op(left, right)
            except Exception as exc:
                raise SafeExpressionError(str(exc))

            evaluator.variables[name] = value
            result = value
        else:
            raise SafeExpressionError("Only expressions and simple assignments are supported")

    return result


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    if request.method == "POST":
        calculation = request.form.get("calc", "")
        variables = _variables_from_form(request.form)
        variables.update(_parse_variable_text(request.form.get("variables", "")))

        try:
            result = safe_eval(calculation, variables)
            output = _format_result(result)
        except SafeExpressionError as exc:
            output = f"Error: {exc}"
        except Exception:
            output = "Error: Unable to evaluate expression"

    return render_template("index.html", output=output)


@app.route("/api/evaluate", methods=["POST"])
def api_evaluate():
    data = request.get_json(silent=True) or {}
    calculation = data.get("calc", "")
    variables = _normalize_variables(data.get("variables", {}))

    try:
        result = safe_eval(calculation, variables)
        return jsonify(ok=True, result=_format_result(result))
    except SafeExpressionError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    except Exception:
        return jsonify(ok=False, error="Unable to evaluate expression"), 400


if __name__ == "__main__":
    app.run(debug=False)

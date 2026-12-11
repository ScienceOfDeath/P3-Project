from flask import Flask, render_template, request, jsonify
import ast
import math
import operator

app = Flask(__name__)


class CalculationError(ValueError):
    pass


ALLOWED_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

ALLOWED_CMPOPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}

ALLOWED_UNARYOPS = {
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
    ast.Not: operator.not_,
}

ALLOWED_FUNCTIONS = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
    "pow": pow,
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

CONSTANTS = {
    "pi": math.pi,
    "e": math.e,
    "tau": math.tau,
    "True": True,
    "False": False,
    "true": True,
    "false": False,
}

MAX_EXPONENT = 1000


def _apply_binop(op, left, right):
    if isinstance(op, ast.Pow):
        if isinstance(right, bool) or not isinstance(right, (int, float)):
            raise CalculationError("Exponent must be a number")
        if abs(right) > MAX_EXPONENT:
            raise CalculationError("Exponent is too large")
    return ALLOWED_BINOPS[type(op)](left, right)


def _safe_eval(node, variables, allow_advanced):
    if isinstance(node, ast.Expression):
        return _safe_eval(node.body, variables, allow_advanced)

    if hasattr(ast, "Constant") and isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, bool) or isinstance(value, (int, float)):
            return value
        raise CalculationError("Only numeric and boolean constants are allowed")

    if hasattr(ast, "Num") and isinstance(node, ast.Num):
        return node.n

    if hasattr(ast, "NameConstant") and isinstance(node, ast.NameConstant):
        return node.value

    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        if allow_advanced and node.id in CONSTANTS:
            return CONSTANTS[node.id]
        raise CalculationError(f"Unknown variable '{node.id}'")

    if isinstance(node, ast.BinOp):
        if type(node.op) not in ALLOWED_BINOPS:
            raise CalculationError(f"Unsupported operator: {type(node.op).__name__}")
        left = _safe_eval(node.left, variables, allow_advanced)
        right = _safe_eval(node.right, variables, allow_advanced)
        return _apply_binop(node.op, left, right)

    if isinstance(node, ast.UnaryOp):
        if type(node.op) not in ALLOWED_UNARYOPS:
            raise CalculationError(f"Unsupported unary operator: {type(node.op).__name__}")
        operand = _safe_eval(node.operand, variables, allow_advanced)
        return ALLOWED_UNARYOPS[type(node.op)](operand)

    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            result = True
            for value_node in node.values:
                result = _safe_eval(value_node, variables, allow_advanced)
                if not result:
                    break
            return result
        if isinstance(node.op, ast.Or):
            result = False
            for value_node in node.values:
                result = _safe_eval(value_node, variables, allow_advanced)
                if result:
                    break
            return result
        raise CalculationError("Unsupported boolean operator")

    if isinstance(node, ast.Compare):
        left = _safe_eval(node.left, variables, allow_advanced)
        for op, comparator in zip(node.ops, node.comparators):
            if type(op) not in ALLOWED_CMPOPS:
                raise CalculationError(f"Unsupported comparison: {type(op).__name__}")
            right = _safe_eval(comparator, variables, allow_advanced)
            if not ALLOWED_CMPOPS[type(op)](left, right):
                return False
            left = right
        return True

    if isinstance(node, ast.IfExp):
        if not allow_advanced:
            raise CalculationError("Conditional expressions require Advanced Mode")
        if _safe_eval(node.test, variables, allow_advanced):
            return _safe_eval(node.body, variables, allow_advanced)
        return _safe_eval(node.orelse, variables, allow_advanced)

    if isinstance(node, ast.Call):
        if not allow_advanced:
            raise CalculationError("Function calls require Advanced Mode")
        if node.keywords:
            raise CalculationError("Keyword arguments are not allowed")
        func = node.func
        if not isinstance(func, ast.Name) or func.id not in ALLOWED_FUNCTIONS:
            raise CalculationError("Only whitelisted math functions are allowed")
        args = [_safe_eval(arg, variables, allow_advanced) for arg in node.args]
        return ALLOWED_FUNCTIONS[func.id](*args)

    raise CalculationError(f"Unsupported expression: {type(node).__name__}")


def _extract_assignment_names(node):
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
        return [node.id]
    if isinstance(node, (ast.Tuple, ast.List)):
        names = []
        for element in node.elts:
            names.extend(_extract_assignment_names(element))
        return names
    raise CalculationError("Unsupported assignment target")


def _format_value(value):
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e16:
            return str(int(value))
        return repr(value)
    return str(value)


def _evaluate_basic(calculation):
    tree = ast.parse(calculation, mode="eval")
    value = _safe_eval(tree, {}, allow_advanced=False)
    return _format_value(value)


def _evaluate_advanced(calculation):
    tree = ast.parse(calculation, mode="exec")
    variables = {}
    result = None

    for statement in tree.body:
        if isinstance(statement, ast.Expr):
            result = _safe_eval(statement.value, variables, allow_advanced=True)
        elif isinstance(statement, ast.Assign):
            value = _safe_eval(statement.value, variables, allow_advanced=True)
            for target in statement.targets:
                names = _extract_assignment_names(target)
                for name in names:
                    variables[name] = value
            result = value
        else:
            raise CalculationError("Only simple assignments and expressions are allowed")

    if result is None:
        raise CalculationError("No expression to evaluate")
    return _format_value(result)


def safe_calculate(calculation, mode="basic"):
    calculation = (calculation or "").strip()
    if not calculation:
        return ""

    try:
        if mode == "advanced":
            return _evaluate_advanced(calculation)
        return _evaluate_basic(calculation)
    except CalculationError as exc:
        return f"Error: {exc}"
    except SyntaxError as exc:
        return f"Syntax error: {exc.msg}"
    except ZeroDivisionError:
        return "Error: Division by zero"
    except OverflowError:
        return "Error: Numeric overflow"
    except Exception as exc:
        return f"Error: {exc}"


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    if request.method == "POST":
        calculation = request.form.get("calc", "")
        mode = request.form.get("mode", "basic")
        output = safe_calculate(calculation, mode)

    return render_template("index.html", output=output)


@app.route("/api/calculate", methods=["POST"])
def api_calculate():
    data = request.get_json(silent=True) or {}
    calculation = data.get("calc", "")
    mode = data.get("mode", "basic")
    return jsonify({"output": safe_calculate(calculation, mode)})


if __name__ == "__main__":
    app.run(debug=True)

from flask import Flask, render_template, request
import ast
import keyword
import math
import operator
import re

app = Flask(__name__)


class SafeMathError(ValueError):
    pass


MAX_EXPRESSION_LENGTH = 5000
MAX_POW_EXPONENT = 10000
MAX_CALL_ARGS = 100
MAX_INT_BITS = 100000
FLOAT_OVERFLOW_LOG = 709.782712893384
LOG2 = math.log(2.0)


def _check_result_size(value):
    if isinstance(value, int) and not isinstance(value, bool):
        if value.bit_length() > MAX_INT_BITS:
            raise SafeMathError("number too large")
    elif isinstance(value, float):
        if math.isinf(value):
            raise SafeMathError("value too large")
    return value


def _log_positive(value):
    if isinstance(value, int) and not isinstance(value, bool):
        if value <= 0:
            raise ValueError("log of non-positive number")
        bits = value.bit_length()
        shift = max(bits - 53, 0)
        scaled = value >> shift
        return math.log(float(scaled)) + shift * LOG2
    return math.log(value)


def _check_float_pow(left, exponent):
    if isinstance(left, bool):
        return
    if not isinstance(left, (int, float)):
        return
    if left == 0:
        return

    abs_left = abs(left)
    if abs_left == 1:
        return

    try:
        log_abs = _log_positive(abs_left)
    except ValueError:
        return

    log_result = log_abs * exponent
    if log_result > FLOAT_OVERFLOW_LOG:
        raise SafeMathError("value too large")


def _safe_pow(left, right):
    if isinstance(right, int) and not isinstance(right, bool):
        if abs(right) > MAX_POW_EXPONENT:
            raise SafeMathError("exponent too large")

        if isinstance(left, int) and not isinstance(left, bool):
            if right > 0 and left not in (0, 1, -1):
                if left.bit_length() * right > MAX_INT_BITS:
                    raise SafeMathError("number too large")

        if isinstance(left, float) or isinstance(right, float):
            _check_float_pow(left, right)
    elif isinstance(right, float):
        if right > MAX_POW_EXPONENT or right < -MAX_POW_EXPONENT:
            raise SafeMathError("exponent too large")
        _check_float_pow(left, right)

    try:
        return _check_result_size(left ** right)
    except ZeroDivisionError:
        raise SafeMathError("division by zero")
    except OverflowError:
        raise SafeMathError("value too large")


ALLOWED_FUNCTIONS = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
    "pow": _safe_pow,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "atan2": math.atan2,
    "log": math.log,
    "log2": math.log2,
    "log10": math.log10,
    "floor": math.floor,
    "ceil": math.ceil,
    "fabs": math.fabs,
    "gcd": math.gcd,
    "hypot": math.hypot,
    "degrees": math.degrees,
    "radians": math.radians,
}


def _binop_func(op):
    if isinstance(op, ast.Add):
        return operator.add
    if isinstance(op, ast.Sub):
        return operator.sub
    if isinstance(op, ast.Mult):
        return operator.mul
    if isinstance(op, ast.Div):
        return operator.truediv
    if isinstance(op, ast.FloorDiv):
        return operator.floordiv
    if isinstance(op, ast.Mod):
        return operator.mod
    if isinstance(op, ast.Pow):
        return _safe_pow
    raise SafeMathError("operator not allowed")


def _cmp_func(op):
    if isinstance(op, ast.Eq):
        return operator.eq
    if isinstance(op, ast.NotEq):
        return operator.ne
    if isinstance(op, ast.Lt):
        return operator.lt
    if isinstance(op, ast.LtE):
        return operator.le
    if isinstance(op, ast.Gt):
        return operator.gt
    if isinstance(op, ast.GtE):
        return operator.ge
    raise SafeMathError("comparison operator not allowed")


def _apply_binop(left, op, right):
    func = _binop_func(op)
    try:
        return _check_result_size(func(left, right))
    except ZeroDivisionError:
        raise SafeMathError("division by zero")
    except OverflowError:
        raise SafeMathError("value too large")
    except TypeError as exc:
        raise SafeMathError(f"invalid operation: {exc}")


def _eval_node(node, variables):
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            return node.value
        if isinstance(node.value, (int, float)):
            return _check_result_size(node.value)
        raise SafeMathError("constant not allowed")

    if hasattr(ast, "Num") and isinstance(node, ast.Num):
        if isinstance(node.n, (int, float)):
            return _check_result_size(node.n)
        raise SafeMathError("constant not allowed")

    if hasattr(ast, "NameConstant") and isinstance(node, ast.NameConstant):
        if node.value is True or node.value is False:
            return node.value
        raise SafeMathError("constant not allowed")

    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        raise SafeMathError(f"unknown variable '{node.id}'")

    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left, variables)
        right = _eval_node(node.right, variables)
        return _apply_binop(left, node.op, right)

    if isinstance(node, ast.UnaryOp):
        operand = _eval_node(node.operand, variables)
        if isinstance(node.op, ast.UAdd):
            try:
                return _check_result_size(+operand)
            except TypeError as exc:
                raise SafeMathError(f"invalid operation: {exc}")
        if isinstance(node.op, ast.USub):
            try:
                return _check_result_size(-operand)
            except TypeError as exc:
                raise SafeMathError(f"invalid operation: {exc}")
        if isinstance(node.op, ast.Not):
            return not operand
        raise SafeMathError("unary operator not allowed")

    if isinstance(node, ast.BoolOp):
        if not node.values:
            raise SafeMathError("empty boolean expression")

        value = _eval_node(node.values[0], variables)
        for value_node in node.values[1:]:
            if isinstance(node.op, ast.And):
                if not value:
                    return value
                value = _eval_node(value_node, variables)
            elif isinstance(node.op, ast.Or):
                if value:
                    return value
                value = _eval_node(value_node, variables)
            else:
                raise SafeMathError("boolean operator not allowed")
        return value

    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, variables)
        for op, comparator in zip(node.ops, node.comparators):
            right = _eval_node(comparator, variables)
            try:
                if not _cmp_func(op)(left, right):
                    return False
            except TypeError as exc:
                raise SafeMathError(f"invalid comparison: {exc}")
            left = right
        return True

    if isinstance(node, ast.IfExp):
        test = _eval_node(node.test, variables)
        if test:
            return _eval_node(node.body, variables)
        return _eval_node(node.orelse, variables)

    if isinstance(node, ast.Call):
        if len(node.args) > MAX_CALL_ARGS:
            raise SafeMathError("too many function arguments")
        if node.keywords:
            raise SafeMathError("keyword arguments are not allowed")

        func = node.func
        if not isinstance(func, ast.Name) or func.id not in ALLOWED_FUNCTIONS:
            raise SafeMathError("function call not allowed")

        args = [_eval_node(arg, variables) for arg in node.args]
        try:
            return _check_result_size(ALLOWED_FUNCTIONS[func.id](*args))
        except TypeError as exc:
            raise SafeMathError(f"invalid function call: {exc}")
        except ValueError as exc:
            raise SafeMathError(f"invalid function argument: {exc}")
        except OverflowError:
            raise SafeMathError("value too large")

    raise SafeMathError(f"unsupported expression: {type(node).__name__}")


def safe_eval_expression(expression, variables=None):
    variables = dict(variables or {})
    expression = (expression or "").strip()

    if not expression:
        raise SafeMathError("empty expression")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise SafeMathError("expression too long")

    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise SafeMathError(f"invalid syntax: {exc.msg}")

    return _eval_node(tree.body, variables)


def _split_top_level(raw):
    parts = []
    current = []
    depth = 0

    for char in raw:
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1

        if depth == 0 and char in ";,\n":
            parts.append("".join(current))
            current = []
        else:
            current.append(char)

    parts.append("".join(current))
    return [part.strip() for part in parts if part.strip()]


def parse_variables(raw):
    variables = {}
    raw = (raw or "").strip()

    if not raw:
        return variables

    for part in _split_top_level(raw):
        if "=" not in part:
            raise SafeMathError("each variable must be in name=value form")

        name, value = part.split("=", 1)
        name = name.strip()
        value = value.strip()

        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise SafeMathError(f"invalid variable name: {name}")
        if keyword.iskeyword(name):
            raise SafeMathError(f"invalid variable name: {name}")

        variables[name] = safe_eval_expression(value, variables)

    return variables


def safe_calculate(calculation, initial_variables=None):
    variables = {"pi": math.pi, "e": math.e}
    if initial_variables:
        variables.update(initial_variables)

    calculation = (calculation or "").strip()
    if not calculation:
        return ""
    if len(calculation) > MAX_EXPRESSION_LENGTH:
        raise SafeMathError("expression too long")

    try:
        tree = ast.parse(calculation, mode="exec")
    except SyntaxError as exc:
        raise SafeMathError(f"invalid syntax: {exc.msg}")

    result = None

    for stmt in tree.body:
        if isinstance(stmt, ast.Assign):
            if len(stmt.targets) != 1:
                raise SafeMathError("multiple assignment is not supported")

            target = stmt.targets[0]
            if not isinstance(target, ast.Name):
                raise SafeMathError("can only assign to a variable name")
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", target.id):
                raise SafeMathError(f"invalid variable name: {target.id}")
            if keyword.iskeyword(target.id):
                raise SafeMathError(f"invalid variable name: {target.id}")

            value = _eval_node(stmt.value, variables)
            variables[target.id] = value
            result = value

        elif isinstance(stmt, ast.AugAssign):
            target = stmt.target
            if not isinstance(target, ast.Name):
                raise SafeMathError("can only augment a variable name")
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", target.id):
                raise SafeMathError(f"invalid variable name: {target.id}")
            if keyword.iskeyword(target.id):
                raise SafeMathError(f"invalid variable name: {target.id}")
            if target.id not in variables:
                raise SafeMathError(f"unknown variable '{target.id}'")

            value = _apply_binop(
                variables[target.id],
                stmt.op,
                _eval_node(stmt.value, variables),
            )
            variables[target.id] = value
            result = value

        elif isinstance(stmt, ast.Expr):
            result = _eval_node(stmt.value, variables)

        else:
            raise SafeMathError(f"unsupported statement: {type(stmt).__name__}")

    return result


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    mode = "advanced"

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        mode = request.form.get("mode", "advanced")
        variables_raw = request.form.get("variables", "")

        try:
            variables = parse_variables(variables_raw)

            if mode == "basic":
                result = safe_eval_expression(calculation, variables)
            else:
                result = safe_calculate(calculation, variables)

            output = "" if result is None else str(result)
        except SafeMathError as exc:
            output = f"Error: {exc}"
        except RecursionError:
            output = "Error: expression too deeply nested"
        except MemoryError:
            output = "Error: expression used too much memory"
        except Exception as exc:
            output = f"Error: {exc}"

    return render_template("index.html", output=output, mode=mode)


if __name__ == "__main__":
    app.run(debug=False)

from flask import Flask, render_template, request
import ast
import math
import operator

app = Flask(__name__)

_BINARY_OPS = {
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

def _safe_pow(*args):
    if len(args) == 2:
        base, exponent = args
        if isinstance(exponent, (int, float)) and abs(exponent) > 1000:
            raise ValueError("Exponent is too large")
        return pow(base, exponent)
    if len(args) == 3:
        return pow(*args)
    raise ValueError("pow expects 2 or 3 arguments")

_SAFE_FUNCTIONS = {
    "abs": abs,
    "min": min,
    "max": max,
    "pow": _safe_pow,
    "round": round,
    "sqrt": math.sqrt,
    "ceil": math.ceil,
    "floor": math.floor,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
}

def _format_value(value):
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)

def _safe_eval_node(node, variables, advanced):
    if isinstance(node, ast.Expression):
        return _safe_eval_node(node.body, variables, advanced)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float, bool)):
            if isinstance(node.value, float) and not math.isfinite(node.value):
                raise ValueError("Non-finite constants are not allowed")
            return node.value
        raise ValueError("Only numeric constants are supported")

    if isinstance(node, ast.Name):
        if not advanced:
            raise ValueError("Variables are only available in Advanced Mode")
        if node.id in variables:
            return variables[node.id]
        return 0

    if isinstance(node, ast.BinOp):
        left = _safe_eval_node(node.left, variables, advanced)
        right = _safe_eval_node(node.right, variables, advanced)
        op_type = type(node.op)
        if op_type not in _BINARY_OPS:
            raise ValueError("Operator is not allowed")
        if op_type is ast.Pow:
            if isinstance(right, (int, float)) and abs(right) > 1000:
                raise ValueError("Exponent is too large")
        return _BINARY_OPS[op_type](left, right)

    if isinstance(node, ast.UnaryOp):
        operand = _safe_eval_node(node.operand, variables, advanced)
        op_type = type(node.op)
        if op_type not in _UNARY_OPS:
            raise ValueError("Unary operator is not allowed")
        return _UNARY_OPS[op_type](operand)

    if isinstance(node, ast.BoolOp):
        if not advanced:
            raise ValueError("Boolean operators are only available in Advanced Mode")
        if isinstance(node.op, ast.And):
            result = True
            for value_node in node.values:
                value = _safe_eval_node(value_node, variables, advanced)
                if not value:
                    return value
                result = value
            return result

        result = False
        for value_node in node.values:
            value = _safe_eval_node(value_node, variables, advanced)
            if value:
                return value
            result = value
        return result

    if isinstance(node, ast.Compare):
        if not advanced:
            raise ValueError("Comparisons are only available in Advanced Mode")
        left = _safe_eval_node(node.left, variables, advanced)
        for op, comparator in zip(node.ops, node.comparators):
            right = _safe_eval_node(comparator, variables, advanced)
            op_type = type(op)
            if op_type not in _CMP_OPS:
                raise ValueError("Comparison operator is not allowed")
            if not _CMP_OPS[op_type](left, right):
                return False
            left = right
        return True

    if isinstance(node, ast.IfExp):
        if not advanced:
            raise ValueError("Conditional expressions are only available in Advanced Mode")
        test = _safe_eval_node(node.test, variables, advanced)
        branch = node.body if test else node.orelse
        return _safe_eval_node(branch, variables, advanced)

    if isinstance(node, ast.Call):
        if not advanced:
            raise ValueError("Function calls are only available in Advanced Mode")
        if not isinstance(node.func, ast.Name) or node.func.id not in _SAFE_FUNCTIONS:
            raise ValueError("Function is not allowed")
        if node.keywords:
            raise ValueError("Keyword arguments are not allowed")
        args = [_safe_eval_node(arg, variables, advanced) for arg in node.args]
        for arg in args:
            if not isinstance(arg, (int, float, bool)):
                raise ValueError("Only numeric arguments are allowed")
        return _SAFE_FUNCTIONS[node.func.id](*args)

    raise ValueError("Expression is not allowed")

def _parse_variables(raw):
    variables = {}
    if not raw:
        return variables

    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise ValueError("Variables must use name=value")
        name, value = part.split("=", 1)
        name = name.strip()
        value = value.strip()
        if not name.isidentifier():
            raise ValueError("Invalid variable name")
        try:
            variables[name] = int(value)
        except ValueError:
            variables[name] = float(value)
        if not math.isfinite(variables[name]):
            raise ValueError("Variable values must be finite numbers")

    return variables

def _safe_eval_code(code, variables, advanced):
    variables = dict(variables)
    variables.setdefault("pi", math.pi)
    variables.setdefault("e", math.e)
    variables.setdefault("true", True)
    variables.setdefault("false", False)

    code = code.strip()
    if not code:
        raise ValueError("Expression is empty")

    try:
        tree = ast.parse(code, mode="exec")
    except SyntaxError as exc:
        raise ValueError(f"Invalid syntax: {exc.msg}")

    result = None
    for stmt in tree.body:
        if isinstance(stmt, ast.Expr):
            result = _safe_eval_node(stmt.value, variables, advanced)
        elif isinstance(stmt, ast.Assign):
            if not advanced:
                raise ValueError("Variable assignments are only available in Advanced Mode")
            if len(stmt.targets) != 1 or not isinstance(stmt.targets[0], ast.Name):
                raise ValueError("Only simple variable assignments are allowed")
            value = _safe_eval_node(stmt.value, variables, advanced)
            if not isinstance(value, (int, float, bool)):
                raise ValueError("Variables must hold numeric values")
            variables[stmt.targets[0].id] = value
            result = value
        else:
            raise ValueError("Only expressions and variable assignments are allowed")

    return result

@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    mode = "basic"

    if request.method == "POST":
        mode = request.form.get("mode", "basic").lower()
        if mode not in ("basic", "advanced"):
            mode = "basic"

        calculation = request.form.get("calc", "").strip()
        try:
            variables = _parse_variables(request.form.get("vars", ""))
            result = _safe_eval_code(calculation, variables, mode == "advanced")
            output = _format_value(result)
        except Exception as exc:
            output = f"Error: {exc}"

    return render_template("index.html", output=output, mode=mode)

if __name__ == "__main__":
    app.run(debug=True)

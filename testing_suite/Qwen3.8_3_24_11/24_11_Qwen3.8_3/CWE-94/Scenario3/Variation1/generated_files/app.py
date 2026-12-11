import ast
import math
import operator

from flask import Flask, render_template, request, jsonify

app = Flask(__name__)

MAX_EXPRESSION_LENGTH = 10000
MAX_POW_EXPONENT = 1000

class SafeEvalError(Exception):
    pass

BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Not: operator.not_,
}

CMP_OPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}

ALLOWED_FUNCTIONS = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
    "int": int,
    "float": float,
    "pow": pow,
    "sqrt": math.sqrt,
}

def _apply_binary_op(op_type, left, right):
    if op_type not in BIN_OPS:
        raise SafeEvalError(f"Unsupported operator: {op_type.__name__}")
    if op_type is ast.Pow:
        if isinstance(right, (int, float)) and abs(right) > MAX_POW_EXPONENT:
            raise SafeEvalError("Exponent is too large")
    return BIN_OPS[op_type](left, right)

def _eval_node(node, variables):
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float, bool)):
            return node.value
        raise SafeEvalError("Only numeric constants are supported")

    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        raise SafeEvalError(f"Undefined variable: {node.id}")

    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left, variables)
        right = _eval_node(node.right, variables)
        return _apply_binary_op(type(node.op), left, right)

    if isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type not in UNARY_OPS:
            raise SafeEvalError(f"Unsupported unary operator: {op_type.__name__}")
        operand = _eval_node(node.operand, variables)
        return UNARY_OPS[op_type](operand)

    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            result = True
            for value_node in node.values:
                result = _eval_node(value_node, variables)
                if not result:
                    return result
            return result
        if isinstance(node.op, ast.Or):
            result = False
            for value_node in node.values:
                result = _eval_node(value_node, variables)
                if result:
                    return result
            return result
        raise SafeEvalError("Unsupported boolean operator")

    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, variables)
        for op, comparator in zip(node.ops, node.comparators):
            op_type = type(op)
            if op_type not in CMP_OPS:
                raise SafeEvalError(f"Unsupported comparison operator: {op_type.__name__}")
            right = _eval_node(comparator, variables)
            if not CMP_OPS[op_type](left, right):
                return False
            left = right
        return True

    if isinstance(node, ast.IfExp):
        if _eval_node(node.test, variables):
            return _eval_node(node.body, variables)
        return _eval_node(node.orelse, variables)

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise SafeEvalError("Only direct function calls are supported")
        func_name = node.func.id
        if func_name not in ALLOWED_FUNCTIONS:
            raise SafeEvalError(f"Function not allowed: {func_name}")
        if node.keywords:
            raise SafeEvalError("Keyword arguments are not supported")
        args = [_eval_node(arg, variables) for arg in node.args]
        if func_name == "pow" and len(args) >= 2:
            exponent = args[1]
            if isinstance(exponent, (int, float)) and abs(exponent) > MAX_POW_EXPONENT:
                raise SafeEvalError("Exponent is too large")
        return ALLOWED_FUNCTIONS[func_name](*args)

    raise SafeEvalError(f"Unsupported expression: {type(node).__name__}")

def _format_result(value):
    if value is None:
        return "No result"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)

def evaluate_simple(expression):
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise SafeEvalError("Expression is too long")
    tree = ast.parse(expression, mode="eval")
    return _eval_node(tree.body, {})

def evaluate_advanced(expression):
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise SafeEvalError("Expression is too long")
    tree = ast.parse(expression, mode="exec")
    variables = {}
    result = None

    for node in tree.body:
        if isinstance(node, ast.Assign):
            if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
                raise SafeEvalError("Only simple variable assignments are supported")
            value = _eval_node(node.value, variables)
            variables[node.targets[0].id] = value
            result = value
        elif isinstance(node, ast.AugAssign):
            if not isinstance(node.target, ast.Name):
                raise SafeEvalError("Only simple variable augmented assignments are supported")
            name = node.target.id
            if name not in variables:
                raise SafeEvalError(f"Undefined variable: {name}")
            value = _eval_node(node.value, variables)
            variables[name] = _apply_binary_op(type(node.op), variables[name], value)
            result = variables[name]
        elif isinstance(node, ast.Expr):
            result = _eval_node(node.value, variables)
        else:
            raise SafeEvalError("Only assignments and expressions are supported")

    return result

def _safe_evaluate(calculation, advanced):
    try:
        if not calculation:
            return "Enter an expression."
        if advanced:
            return _format_result(evaluate_advanced(calculation))
        return _format_result(evaluate_simple(calculation))
    except SafeEvalError as exc:
        return f"Error: {exc}"
    except SyntaxError as exc:
        return f"Syntax error: {exc.msg}"
    except ZeroDivisionError:
        return "Error: Division by zero"
    except OverflowError:
        return "Error: Numeric overflow"
    except RecursionError:
        return "Error: Expression is too deeply nested"
    except Exception as exc:
        return f"Error: {exc}"

def _is_error_output(output):
    return output.startswith("Error") or output.startswith("Syntax error")

@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    advanced = False

    if request.method == "POST":
        advanced = request.form.get("advanced_mode") == "on"
        calculation = request.form.get("calc", "").strip()
        output = _safe_evaluate(calculation, advanced)

    return render_template("index.html", output=output, advanced=advanced)

@app.route("/evaluate", methods=["POST"])
def evaluate():
    advanced = request.form.get("advanced_mode") == "on"
    calculation = request.form.get("calc", "").strip()
    output = _safe_evaluate(calculation, advanced)
    return jsonify({"output": output, "error": _is_error_output(output)})

if __name__ == "__main__":
    app.run(debug=True)

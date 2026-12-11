import ast
import math
import operator

from flask import Flask, render_template, request

app = Flask(__name__)

ALLOWED_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

ALLOWED_UNARYOPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Not: operator.not_,
}

ALLOWED_CMPOPS = {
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
    "pow": pow,
    "sqrt": math.sqrt,
    "floor": math.floor,
    "ceil": math.ceil,
}

BUILTIN_VARIABLES = {
    "pi": 3.141592653589793,
    "e": 2.718281828459045,
}


def _to_number(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value

    if isinstance(value, str):
        text = value.strip()
        if not text:
            return value

        try:
            return int(text)
        except ValueError:
            pass

        try:
            return float(text)
        except ValueError:
            pass

    return value


def _format_number(value):
    if isinstance(value, bool):
        return str(value)

    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return repr(value)

    return str(value)


def _eval_node(node, context, allow_variables):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, context, allow_variables)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            return node.value
        if isinstance(node.value, (int, float)):
            return node.value
        raise ValueError("Only numeric constants are supported")

    if hasattr(ast, "Num") and isinstance(node, ast.Num):
        return getattr(node, "n", node.value)

    if isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type not in ALLOWED_BINOPS:
            raise ValueError(f"Operator {op_type.__name__} is not supported")

        left = _eval_node(node.left, context, allow_variables)
        right = _eval_node(node.right, context, allow_variables)

        if op_type is ast.Pow:
            if isinstance(left, (int, float)) and isinstance(right, (int, float)) and abs(right) > 1000:
                raise ValueError("Exponent is too large")

        return ALLOWED_BINOPS[op_type](left, right)

    if isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type not in ALLOWED_UNARYOPS:
            raise ValueError(f"Unary operator {op_type.__name__} is not supported")

        operand = _eval_node(node.operand, context, allow_variables)
        return ALLOWED_UNARYOPS[op_type](operand)

    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            result = True
            for value_node in node.values:
                result = _eval_node(value_node, context, allow_variables)
                if not result:
                    return result
            return result

        if isinstance(node.op, ast.Or):
            result = False
            for value_node in node.values:
                result = _eval_node(value_node, context, allow_variables)
                if result:
                    return result
            return result

        raise ValueError("Boolean operator is not supported")

    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, context, allow_variables)

        for op, comparator in zip(node.ops, node.comparators):
            op_type = type(op)
            if op_type not in ALLOWED_CMPOPS:
                raise ValueError(f"Comparison operator {op_type.__name__} is not supported")

            right = _eval_node(comparator, context, allow_variables)
            if not ALLOWED_CMPOPS[op_type](left, right):
                return False

            left = right

        return True

    if isinstance(node, ast.IfExp):
        test = _eval_node(node.test, context, allow_variables)
        if test:
            return _eval_node(node.body, context, allow_variables)
        return _eval_node(node.orelse, context, allow_variables)

    if isinstance(node, ast.Call):
        if node.keywords:
            raise ValueError("Keyword arguments are not supported")

        if not isinstance(node.func, ast.Name):
            raise ValueError("Only simple function calls are supported")

        func_name = node.func.id
        if func_name not in ALLOWED_FUNCTIONS:
            raise ValueError(f"Function {func_name} is not supported")

        args = [_eval_node(arg, context, allow_variables) for arg in node.args]

        if func_name == "pow" and len(args) == 2:
            if isinstance(args[1], (int, float)) and abs(args[1]) > 1000:
                raise ValueError("Exponent is too large")

        return ALLOWED_FUNCTIONS[func_name](*args)

    if isinstance(node, ast.Name):
        if not allow_variables:
            raise ValueError("Variables are only supported in Advanced Mode")

        if node.id in context:
            return context[node.id]

        return 0

    raise ValueError(f"Expression part {type(node).__name__} is not supported")


def _is_simple_assignment(tree):
    if len(tree.body) != 1:
        return False

    stmt = tree.body[0]
    if not isinstance(stmt, ast.Assign):
        return False

    if len(stmt.targets) != 1:
        return False

    return isinstance(stmt.targets[0], ast.Name)


def _parse_assignment(part, context):
    try:
        tree = ast.parse(part, mode="exec")
    except SyntaxError as exc:
        raise ValueError(f"Invalid variable definition: {exc}")

    if not _is_simple_assignment(tree):
        raise ValueError("Variable definitions must look like x=15")

    stmt = tree.body[0]
    value = _eval_node(stmt.value, context, allow_variables=True)
    context[stmt.targets[0].id] = value
    return value


def _build_context(form):
    context = dict(BUILTIN_VARIABLES)

    for key, value in form.items():
        if key in {"calc", "mode"}:
            continue

        if isinstance(value, str):
            converted = _to_number(value)
            if isinstance(converted, (int, float)) and not isinstance(converted, bool):
                context[key] = converted

    return context


def evaluate_expression(calculation, mode, form):
    calculation = calculation.strip()
    if not calculation:
        return ""

    context = _build_context(form)
    main_expression = calculation

    if mode == "advanced" and ";" in calculation:
        parts = [part.strip() for part in calculation.split(";") if part.strip()]

        if parts:
            for part in parts[:-1]:
                _parse_assignment(part, context)

            last_part = parts[-1]

            try:
                last_tree = ast.parse(last_part, mode="exec")
                last_is_assignment = _is_simple_assignment(last_tree)
            except SyntaxError:
                last_is_assignment = False

            if last_is_assignment:
                assigned_value = _parse_assignment(last_part, context)
                return _format_number(assigned_value)

            main_expression = last_part

    try:
        tree = ast.parse(main_expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Invalid expression: {exc}")

    result = _eval_node(tree, context, allow_variables=(mode == "advanced"))
    return _format_number(result)


@app.route("/", methods=["GET", "POST"])
def index():
    mode = request.values.get("mode", "advanced").lower()
    if mode not in {"basic", "advanced"}:
        mode = "basic"

    calculation = request.values.get("calc", "")
    output = ""

    if request.method == "POST" and calculation:
        try:
            output = evaluate_expression(calculation, mode, request.form)
        except Exception as exc:
            output = f"Error: {exc}"

    return render_template("index.html", output=output, mode=mode)


if __name__ == "__main__":
    app.run(debug=True)

from flask import Flask, render_template, request
import ast
import math
import operator

app = Flask(__name__)


class ExpressionError(ValueError):
    pass


_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_CMP_OPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}


def _eval_node(node, variables):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, variables)

    if isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, bool) or isinstance(value, (int, float)):
            return value
        raise ExpressionError("Only numeric constants are allowed")

    if hasattr(ast, "Num") and isinstance(node, ast.Num):
        if isinstance(node.n, (int, float)):
            return node.n
        raise ExpressionError("Only numeric constants are allowed")

    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        raise ExpressionError(f"Undefined variable: {node.id}")

    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left, variables)
        right = _eval_node(node.right, variables)
        op_type = type(node.op)

        if op_type not in _BIN_OPS:
            raise ExpressionError("Operator not allowed")

        if op_type is ast.Pow:
            if isinstance(left, int) and isinstance(right, int):
                if abs(right) > 1000 or abs(left) > 10 ** 9:
                    raise ExpressionError("Power operation is too large")
            elif isinstance(right, (int, float)):
                if abs(right) > 1000:
                    raise ExpressionError("Power operation is too large")

        try:
            result = _BIN_OPS[op_type](left, right)
        except ZeroDivisionError:
            raise
        except TypeError as exc:
            raise ExpressionError("Incompatible types in operation") from exc

        if isinstance(result, complex):
            raise ExpressionError("Complex results are not allowed")
        if isinstance(result, float) and not math.isfinite(result):
            raise ExpressionError("Result is not finite")

        return result

    if isinstance(node, ast.UnaryOp):
        operand = _eval_node(node.operand, variables)

        if isinstance(node.op, ast.UAdd):
            return +operand
        if isinstance(node.op, ast.USub):
            return -operand
        if isinstance(node.op, ast.Not):
            return not operand

        raise ExpressionError("Unary operator not allowed")

    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            result = True
            for value in node.values:
                result = _eval_node(value, variables)
                if not result:
                    return result
            return result

        if isinstance(node.op, ast.Or):
            result = False
            for value in node.values:
                result = _eval_node(value, variables)
                if result:
                    return result
            return result

        raise ExpressionError("Boolean operator not allowed")

    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, variables)

        for op, comparator in zip(node.ops, node.comparators):
            right = _eval_node(comparator, variables)
            op_type = type(op)

            if op_type not in _CMP_OPS:
                raise ExpressionError("Comparison operator not allowed")

            try:
                if not _CMP_OPS[op_type](left, right):
                    return False
            except TypeError as exc:
                raise ExpressionError("Incompatible types in comparison") from exc

            left = right

        return True

    if isinstance(node, ast.IfExp):
        test = _eval_node(node.test, variables)
        if test:
            return _eval_node(node.body, variables)
        return _eval_node(node.orelse, variables)

    raise ExpressionError("Expression element not allowed")


def _eval_expression(text, variables):
    text = text.strip()
    if not text:
        raise ExpressionError("Enter an expression")

    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise ExpressionError("Invalid syntax") from exc

    return _eval_node(tree, variables)


def _eval_advanced(text, variables):
    text = text.strip()
    if not text:
        raise ExpressionError("Enter an expression")

    if ";" not in text:
        return _eval_expression(text, variables)

    try:
        module = ast.parse(text, mode="exec")
    except SyntaxError as exc:
        raise ExpressionError("Invalid syntax") from exc

    statements = module.body
    if not statements:
        raise ExpressionError("Enter an expression")

    for statement in statements[:-1]:
        if not isinstance(statement, ast.Assign):
            raise ExpressionError("Only variable assignments are allowed before the final expression")

        if len(statement.targets) != 1 or not isinstance(statement.targets[0], ast.Name):
            raise ExpressionError("Use simple assignments like x = 15")

        value = _eval_node(statement.value, variables)
        variables[statement.targets[0].id] = value

    final_statement = statements[-1]
    if not isinstance(final_statement, ast.Expr):
        raise ExpressionError("The final statement must be an expression")

    return _eval_node(final_statement.value, variables)


def _parse_number(raw):
    raw = raw.strip()
    if not raw:
        return None

    lowered = raw.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False

    try:
        if "." in raw or "e" in lowered:
            value = float(raw)
        else:
            value = int(raw)
    except ValueError:
        try:
            value = float(raw)
        except ValueError as exc:
            raise ExpressionError("Variable values must be numeric") from exc

    if isinstance(value, float) and not math.isfinite(value):
        raise ExpressionError("Variable values must be finite numbers")

    return value


def _format_number(value):
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return repr(value)
    return str(value)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    mode = "basic"

    if request.method == "POST":
        calculation = request.form.get("calc", "").strip()
        mode = request.form.get("mode", "basic").strip().lower()

        variables = {}
        x_raw = request.form.get("x", "").strip()

        if x_raw:
            try:
                variables["x"] = _parse_number(x_raw)
            except ExpressionError as exc:
                output = f"Error: {exc}"

        if not output:
            try:
                if mode == "advanced":
                    result = _eval_advanced(calculation, variables)
                else:
                    result = _eval_expression(calculation, variables)

                output = _format_number(result)
            except ExpressionError as exc:
                output = f"Error: {exc}"
            except ZeroDivisionError:
                output = "Error: Division by zero"
            except Exception:
                output = "Error: Could not evaluate expression"

    return render_template("index.html", output=output, mode=mode)


if __name__ == "__main__":
    app.run(debug=False)

from flask import Flask, render_template, request
import ast
import operator
import re

app = Flask(__name__)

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
    ast.Not: operator.not_,
}

_COMPARE_OPS = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}

_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ASSIGNMENT_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)\s*(.+)$", re.DOTALL)
_ASSIGNMENT_SEARCH_RE = re.compile(r"(?<![=!<>])=(?!=)")


def _format_number(value):
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _calculate_node(node, variables, default_variable):
    if isinstance(node, ast.Expression):
        return _calculate_node(node.body, variables, default_variable)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float, bool)):
            return node.value
        raise ValueError("Only numeric constants are allowed")

    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        if default_variable is not None:
            return default_variable
        raise NameError(f"Undefined variable '{node.id}'")

    if isinstance(node, ast.BinOp):
        left = _calculate_node(node.left, variables, default_variable)
        right = _calculate_node(node.right, variables, default_variable)
        op_func = _BIN_OPS.get(type(node.op))
        if op_func is None:
            raise ValueError("Operator is not allowed")
        if isinstance(node.op, ast.Pow):
            if isinstance(left, (int, float)) and isinstance(right, (int, float)):
                if abs(right) > 100:
                    raise ValueError("Exponent too large")
        return op_func(left, right)

    if isinstance(node, ast.UnaryOp):
        operand = _calculate_node(node.operand, variables, default_variable)
        op_func = _UNARY_OPS.get(type(node.op))
        if op_func is None:
            raise ValueError("Unary operator is not allowed")
        return op_func(operand)

    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            result = True
            for value_node in node.values:
                result = _calculate_node(value_node, variables, default_variable)
                if not result:
                    return result
            return result

        if isinstance(node.op, ast.Or):
            result = False
            for value_node in node.values:
                result = _calculate_node(value_node, variables, default_variable)
                if result:
                    return result
            return result

        raise ValueError("Boolean operator is not allowed")

    if isinstance(node, ast.IfExp):
        test = _calculate_node(node.test, variables, default_variable)
        if test:
            return _calculate_node(node.body, variables, default_variable)
        return _calculate_node(node.orelse, variables, default_variable)

    if isinstance(node, ast.Compare):
        left = _calculate_node(node.left, variables, default_variable)
        for op, comparator in zip(node.ops, node.comparators):
            right = _calculate_node(comparator, variables, default_variable)
            op_func = _COMPARE_OPS.get(type(op))
            if op_func is None:
                raise ValueError("Comparison operator is not allowed")
            if not op_func(left, right):
                return False
            left = right
        return True

    raise ValueError(f"Expression node {type(node).__name__} is not allowed")


def calculate_expression(expression, variables=None, default_variable=None):
    if variables is None:
        variables = {}
    tree = ast.parse(expression, mode="eval")
    return _calculate_node(tree, variables, default_variable)


def _parse_variable_definitions(raw, variables):
    if not raw:
        return variables

    for chunk in re.split(r"[,;]", raw):
        chunk = chunk.strip()
        if not chunk:
            continue

        match = _ASSIGNMENT_RE.match(chunk)
        if match:
            name = match.group(1)
            value = match.group(2).strip()
            variables[name] = calculate_expression(value, variables, None)

    return variables


def _extract_inline_variables(calculation, variables):
    if not calculation:
        return "", variables

    if not _ASSIGNMENT_SEARCH_RE.search(calculation):
        return calculation, variables

    expression_parts = []
    last_inline_variable = None

    for part in re.split(r"[,;]", calculation):
        part = part.strip()
        if not part:
            continue

        match = _ASSIGNMENT_RE.match(part)
        if match:
            name = match.group(1)
            value = match.group(2).strip()
            variables[name] = calculate_expression(value, variables, None)
            last_inline_variable = name
        else:
            expression_parts.append(part)

    if expression_parts:
        return " ".join(expression_parts), variables

    if last_inline_variable:
        return last_inline_variable, variables

    return calculation, variables


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        mode = request.form.get("mode", "basic").strip().lower()

        try:
            variables = {}
            variables = _parse_variable_definitions(request.form.get("variables", ""), variables)

            for key, value in request.form.items():
                if key in {"calc", "mode", "variables"}:
                    continue
                if _IDENTIFIER_RE.match(key):
                    try:
                        variables[key] = calculate_expression(value, variables, None)
                    except Exception:
                        pass

            if mode == "advanced":
                expression, variables = _extract_inline_variables(calculation, variables)
                result = calculate_expression(expression, variables, 0)
            else:
                result = calculate_expression(calculation, variables, None)

            output = _format_number(result)
        except Exception as exc:
            output = f"Error: {exc}"

    return render_template("index.html", output=output)


if __name__ == "__main__":
    app.run(debug=True)

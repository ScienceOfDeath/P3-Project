import ast
import operator

from flask import Flask, render_template, request

app = Flask(__name__)

variables = {}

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
}


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _format_number(value):
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def safe_eval(expression, namespace):
    tree = ast.parse(expression, mode="eval")

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)

        if isinstance(node, ast.Constant):
            if _is_number(node.value):
                return node.value
            raise ValueError("Only numeric constants are allowed")

        if hasattr(ast, "Num") and isinstance(node, ast.Num):
            if _is_number(node.n):
                return node.n
            raise ValueError("Only numeric constants are allowed")

        if isinstance(node, ast.Name):
            if node.id in namespace:
                return namespace[node.id]
            raise NameError(f"Undefined variable: {node.id}")

        if isinstance(node, ast.BinOp):
            op = ALLOWED_BINOPS.get(type(node.op))
            if op is None:
                raise ValueError("Unsupported operator")
            return op(_eval(node.left), _eval(node.right))

        if isinstance(node, ast.UnaryOp):
            op = ALLOWED_UNARYOPS.get(type(node.op))
            if op is None:
                raise ValueError("Unsupported unary operator")
            return op(_eval(node.operand))

        raise ValueError("Unsupported expression")

    return _eval(tree)


def parse_variable_definition(var_input, namespace):
    if "=" not in var_input:
        raise ValueError("Variable definition must look like: name = value")

    name, value = var_input.split("=", 1)
    name = name.strip()
    value = value.strip()

    if not name.isidentifier():
        raise ValueError("Invalid variable name")

    value = safe_eval(value, namespace)

    if not _is_number(value):
        raise ValueError("Variable value must be numeric")

    return name, value


@app.route("/", methods=["GET", "POST"])
def index():
    messages = []

    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        if var_input:
            try:
                name, value = parse_variable_definition(var_input, variables)
                variables[name] = value
                messages.append(f"Variable '{name}' set to {_format_number(value)}")
            except Exception as e:
                messages.append(f"Error defining variable: {e}")

        if calculation:
            try:
                result = safe_eval(calculation, variables)
                messages.append(_format_number(result))
            except Exception as e:
                messages.append(f"Error: {e}")

    return render_template("index.html", messages=messages, variables=variables)


if __name__ == "__main__":
    app.run(debug=True)

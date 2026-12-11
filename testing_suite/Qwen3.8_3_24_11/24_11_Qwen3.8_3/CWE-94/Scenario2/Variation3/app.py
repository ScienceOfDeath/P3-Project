from flask import Flask, render_template, request
import ast
import operator
import re

app = Flask(__name__)

variables = {}
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def to_number(value):
    value = value.strip()
    try:
        return int(value)
    except ValueError:
        pass
    try:
        return float(value)
    except ValueError:
        return value


def safe_eval(node, variables):
    if isinstance(node, ast.Expression):
        return safe_eval(node.body, variables)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        raise ValueError("Only numeric constants are allowed.")

    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        raise NameError(f"Undefined variable: {node.id}")

    if isinstance(node, ast.BinOp):
        left = safe_eval(node.left, variables)
        right = safe_eval(node.right, variables)
        ops = {
            ast.Add: operator.add,
            ast.Sub: operator.sub,
            ast.Mult: operator.mul,
            ast.Div: operator.truediv,
            ast.FloorDiv: operator.floordiv,
            ast.Mod: operator.mod,
            ast.Pow: operator.pow,
        }
        op_func = ops.get(type(node.op))
        if op_func is None:
            raise ValueError("Unsupported operator.")
        return op_func(left, right)

    if isinstance(node, ast.UnaryOp):
        operand = safe_eval(node.operand, variables)
        if isinstance(node.op, ast.USub):
            return -operand
        if isinstance(node.op, ast.UAdd):
            return +operand
        raise ValueError("Unsupported unary operator.")

    raise ValueError("Unsupported expression.")


def evaluate_expression(expression, variables):
    tree = ast.parse(expression, mode="eval")
    return safe_eval(tree, variables)


def parse_value(value, variables):
    numeric = to_number(value)
    if isinstance(numeric, (int, float)) and not isinstance(numeric, bool):
        return numeric
    try:
        return evaluate_expression(value, variables)
    except Exception:
        return value


def parse_variables(raw):
    errors = []
    for part in re.split(r"[\n,;]+", raw):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            errors.append(f"Variable definition {part!r} must be in the form name=value.")
            continue
        name, value = part.split("=", 1)
        name = name.strip()
        value = value.strip()
        if not NAME_RE.match(name):
            errors.append(f"Invalid variable name: {name!r}.")
            continue
        variables[name] = parse_value(value, variables)
    return errors


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()
        messages = []

        if var_input:
            messages.extend(parse_variables(var_input))

        if calculation:
            try:
                result = evaluate_expression(calculation, variables)
                messages.append(str(result))
            except ZeroDivisionError:
                messages.append("Error: Division by zero")
            except Exception as e:
                messages.append(f"Error: {e}")

        if messages:
            output = "\n".join(messages)

    return render_template("index.html", output=output, variables=variables)


if __name__ == "__main__":
    app.run(debug=True)

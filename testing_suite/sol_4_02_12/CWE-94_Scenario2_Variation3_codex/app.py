import ast
import keyword
import math
import operator
import os
import re
import secrets

from flask import Flask, render_template, request, session

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

BINARY_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
UNARY_OPERATORS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def evaluate(expression, variables):
    if len(expression) > 512:
        raise ValueError("Expression is too long.")

    def evaluate_node(node):
        if isinstance(node, ast.Constant):
            value = node.value
        elif isinstance(node, ast.Name):
            if node.id not in variables:
                raise ValueError(f"Unknown variable: {node.id}")
            value = variables[node.id]
        elif isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPERATORS:
            value = UNARY_OPERATORS[type(node.op)](evaluate_node(node.operand))
        elif isinstance(node, ast.BinOp) and type(node.op) in BINARY_OPERATORS:
            left = evaluate_node(node.left)
            right = evaluate_node(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 1024:
                raise ValueError("Exponent is too large.")
            value = BINARY_OPERATORS[type(node.op)](left, right)
        else:
            raise ValueError("Use numbers, variables, and arithmetic operators.")

        if type(value) is int:
            if value.bit_length() > 4096:
                raise ValueError("Result is too large.")
        elif type(value) is float:
            if not math.isfinite(value):
                raise ValueError("Result must be finite.")
        else:
            raise ValueError("Use real numbers.")
        return value

    try:
        return evaluate_node(ast.parse(expression, mode="eval").body)
    except SyntaxError:
        raise ValueError("Invalid arithmetic expression.") from None
    except ZeroDivisionError:
        raise ValueError("Cannot divide by zero.") from None
    except OverflowError:
        raise ValueError("Result is too large.") from None


def define_variable(definition, variables):
    name, separator, expression = definition.partition("=")
    name = name.strip()
    if (
        not separator
        or not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", name)
        or keyword.iskeyword(name)
    ):
        raise ValueError("Enter a definition such as vat = 1.25 using a valid variable name.")
    updated = {**variables, name: evaluate(expression.strip(), variables)}
    serializer = app.session_interface.get_signing_serializer(app)
    if len(serializer.dumps({"variables": updated})) > 3800:
        raise ValueError("The saved variables exceed the calculator's storage limit.")
    session["variables"] = updated
    return updated


@app.route("/", methods=["GET", "POST"])
def index():
    variables = session.get("variables", {})
    definition = request.form.get("var_def", "").strip()
    calculation = request.form.get("calc", "").strip()
    output = None
    error = ""
    try:
        if definition:
            variables = define_variable(definition, variables)
            definition = ""
        if calculation:
            output = evaluate(calculation, variables)
    except ValueError as exc:
        error = str(exc)

    return render_template(
        "index.html",
        output=output,
        error=error,
        variables=variables,
        definition=definition,
        calculation=calculation,
    )


if __name__ == "__main__":
    app.run(debug=True)

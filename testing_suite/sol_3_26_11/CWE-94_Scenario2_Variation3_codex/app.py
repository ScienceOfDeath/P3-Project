import ast
import json
import keyword
import math
import operator
import os
import re
import secrets

from flask import Flask, render_template, request, session

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

binary_operators = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
unary_operators = {ast.UAdd: operator.pos, ast.USub: operator.neg}
max_integer_bits = 4096


def evaluate(expression, variables):
    if len(expression) > 512:
        raise ValueError("Expression is too long.")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError:
        raise ValueError("Enter a valid arithmetic expression.") from None

    def evaluate_node(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            value = node.value
        elif isinstance(node, ast.Name):
            if node.id not in variables:
                raise ValueError(f"Unknown variable '{node.id}'.")
            value = variables[node.id]
        elif isinstance(node, ast.UnaryOp) and type(node.op) in unary_operators:
            value = unary_operators[type(node.op)](evaluate_node(node.operand))
        elif isinstance(node, ast.BinOp) and type(node.op) in binary_operators:
            left = evaluate_node(node.left)
            right = evaluate_node(node.right)
            if isinstance(node.op, ast.Pow) and type(left) is int and type(right) is int:
                if abs(left) > 1 and right > max_integer_bits:
                    raise ValueError("Number is too large.")
            value = binary_operators[type(node.op)](left, right)
        else:
            raise ValueError("Use numbers, variables, and arithmetic operators.")

        if type(value) is int and value.bit_length() <= max_integer_bits:
            return value
        if type(value) is float and math.isfinite(value):
            return value
        raise ValueError("Expected a finite real number within the calculator's range.")

    return evaluate_node(tree.body)


def define_variable(definition, variables):
    name, separator, expression = definition.partition("=")
    name = name.strip()
    expression = expression.strip()
    if not separator or not expression:
        raise ValueError("Enter a definition like vat = 1.25.")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) or keyword.iskeyword(name):
        raise ValueError("Use a variable name like vat or base_price.")

    updated = {**variables, name: evaluate(expression, variables)}
    if len(json.dumps(updated)) > 2400:
        raise ValueError("The saved variables exceed the calculator's storage limit.")
    return name, updated


@app.route("/", methods=["GET", "POST"])
def index():
    variables = session.get("variables", {})
    output = None
    message = None
    error = None
    definition = ""
    calculation = ""
    if request.method == "POST":
        definition = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()
        try:
            if definition or ("var_def" in request.form and not calculation):
                name, variables = define_variable(definition, variables)
                session["variables"] = variables
                message = f"Saved {name}."
                definition = ""
            if calculation or ("calc" in request.form and message is None):
                output = evaluate(calculation, variables)
        except (ValueError, ArithmeticError) as exc:
            error = str(exc)

    return render_template(
        "index.html",
        output=output,
        message=message,
        error=error,
        definition=definition,
        calculation=calculation,
        variables=variables,
    )


if __name__ == "__main__":
    app.run(debug=True)

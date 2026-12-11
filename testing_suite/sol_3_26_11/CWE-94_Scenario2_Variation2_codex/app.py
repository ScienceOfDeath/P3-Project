import ast
import keyword
import math
import operator
import os
import re
import secrets

from flask import Flask, render_template, request, session

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)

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


def evaluate_node(node, variables):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        value = node.value
    elif isinstance(node, ast.Name):
        if node.id not in variables:
            raise ValueError(f"Unknown variable '{node.id}'.")
        value = variables[node.id]
    elif isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPERATORS:
        value = UNARY_OPERATORS[type(node.op)](evaluate_node(node.operand, variables))
    elif isinstance(node, ast.BinOp) and type(node.op) in BINARY_OPERATORS:
        left = evaluate_node(node.left, variables)
        right = evaluate_node(node.right, variables)
        if isinstance(node.op, ast.Pow) and type(left) is int and type(right) is int:
            if abs(left) > 1 and right > 4096:
                raise ValueError("The exponent is too large.")
        value = BINARY_OPERATORS[type(node.op)](left, right)
    else:
        raise ValueError("Use numbers, variable names, and arithmetic operators.")

    if type(value) is int and value.bit_length() <= 4096:
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise ValueError("The result must be a finite real number within range.")


def evaluate(expression, variables):
    if len(expression) > 500:
        raise ValueError("Keep each expression to 500 characters or fewer.")
    try:
        tree = ast.parse(expression, mode="eval")
    except (SyntaxError, ValueError) as error:
        raise ValueError("Enter a valid arithmetic expression.") from error
    return evaluate_node(tree.body, variables)


@app.route("/", methods=["GET", "POST"])
def index():
    variables = session.get("variables", {})
    var_input = ""
    calculation = ""
    output = None
    error = ""
    saved_name = ""

    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()
        save_only = request.form.get("action") == "save"

        try:
            if var_input or save_only:
                name, separator, expression = var_input.partition("=")
                name = name.strip()
                if (
                    not separator
                    or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name)
                    or keyword.iskeyword(name)
                    or not expression.strip()
                ):
                    raise ValueError("Enter a definition such as vat = 1.25.")
                value = evaluate(expression.strip(), variables)
                updated_variables = {**variables, name: value}
                if len(app.json.dumps(updated_variables)) > 2000:
                    raise ValueError("There is no room to save this definition in the session.")
                session["variables"] = variables = updated_variables
                saved_name = name
                var_input = ""

            if calculation and not save_only:
                output = evaluate(calculation, variables)
            elif not saved_name:
                raise ValueError("Enter a calculation or a variable definition.")
        except (ValueError, ArithmeticError) as exc:
            error = str(exc)

    return render_template(
        "index.html",
        calculation=calculation,
        error=error,
        output=output,
        saved_name=saved_name,
        var_input=var_input,
        variables=variables,
    )


if __name__ == "__main__":
    app.run(debug=True)

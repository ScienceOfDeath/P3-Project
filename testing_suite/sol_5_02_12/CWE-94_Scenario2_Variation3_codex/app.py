import ast
import keyword
import math
import operator
import os
import re
import secrets

from flask import Flask, render_template, request, session

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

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


def check_number(value):
    if type(value) is int and value.bit_length() <= 4096:
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise ValueError("Use finite real numbers within the calculator's range.")


def evaluate(node, variables):
    if isinstance(node, ast.Constant):
        return check_number(node.value)

    if isinstance(node, ast.Name):
        if node.id not in variables:
            raise ValueError(f"Unknown variable: {node.id}")
        return variables[node.id]

    if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPERATORS:
        operand = evaluate(node.operand, variables)
        return check_number(UNARY_OPERATORS[type(node.op)](operand))

    if isinstance(node, ast.BinOp) and type(node.op) in BINARY_OPERATORS:
        left = evaluate(node.left, variables)
        right = evaluate(node.right, variables)
        if isinstance(node.op, ast.Pow) and abs(right) > 1024:
            raise ValueError("The exponent must be between -1024 and 1024.")
        return check_number(BINARY_OPERATORS[type(node.op)](left, right))

    raise ValueError("Use numbers, variables, and arithmetic operators.")


def save_variable(definition, variables):
    name, separator, value = definition.partition("=")
    name = name.strip()
    value = value.strip()
    if not separator or len(definition) > 80:
        raise ValueError("Enter a definition such as vat = 1.25 (up to 80 characters).")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{0,31}", name) or keyword.iskeyword(name):
        raise ValueError("Use a variable name such as vat or tax_rate (up to 32 characters).")

    try:
        number = check_number(ast.literal_eval(value))
    except (SyntaxError, ValueError):
        raise ValueError("Enter a finite real number after the equals sign.") from None

    # Keep the signed session cookie small enough for browsers to store it.
    if name not in variables and len(variables) >= 20:
        raise ValueError("You can save up to 20 variables.")
    variables[name] = number
    session["variables"] = variables


@app.route("/", methods=["GET", "POST"])
def index():
    variables = session.get("variables", {})
    definition = calculation = error = ""
    output = None

    if request.method == "POST":
        definition = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        try:
            if not definition and not calculation:
                if "var_def" in request.form:
                    raise ValueError("Enter a definition such as vat = 1.25.")
                raise ValueError("Enter an expression to calculate.")

            if definition:
                save_variable(definition, variables)
                definition = ""

            if calculation:
                if len(calculation) > 512:
                    raise ValueError("Enter an expression up to 512 characters.")
                output = evaluate(ast.parse(calculation, mode="eval").body, variables)
        except SyntaxError:
            error = "Enter a valid arithmetic expression."
        except (ArithmeticError, ValueError) as exc:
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

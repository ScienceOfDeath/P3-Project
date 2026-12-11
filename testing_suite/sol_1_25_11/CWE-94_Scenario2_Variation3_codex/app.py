import ast
import keyword
import math
import operator
import os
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


def checked_number(value):
    if type(value) is int and value.bit_length() <= 4096:
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise ValueError("Use real, finite numbers of a supported size.")


def evaluate(node, variables):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return checked_number(node.value)
    if isinstance(node, ast.Name):
        if node.id not in variables:
            raise ValueError(f"Unknown variable: {node.id}")
        return variables[node.id]
    if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPERATORS:
        return UNARY_OPERATORS[type(node.op)](evaluate(node.operand, variables))
    if isinstance(node, ast.BinOp) and type(node.op) in BINARY_OPERATORS:
        left = evaluate(node.left, variables)
        right = evaluate(node.right, variables)
        if isinstance(node.op, ast.Pow) and type(right) is int and right > 4096:
            raise ValueError("The exponent is too large.")
        return checked_number(BINARY_OPERATORS[type(node.op)](left, right))
    raise ValueError("Use numbers, variable names, and arithmetic operators.")


def parse_definition(definition):
    name, separator, value = (part.strip() for part in definition.partition("="))
    if not separator:
        raise ValueError("Enter a variable as name = number, for example vat = 1.25.")
    if not name.isascii() or not name.isidentifier() or keyword.iskeyword(name):
        raise ValueError("Use a variable name such as vat or item_price.")

    try:
        number = int(value)
    except ValueError:
        try:
            number = float(value)
        except ValueError:
            raise ValueError("Enter a number after the equals sign.") from None
    return name, checked_number(number)


@app.route("/", methods=["GET", "POST"])
def index():
    variables = session.get("variables", {})
    definition = ""
    calculation = ""
    output = None
    error = None
    if request.method == "POST":
        definition = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()
        saving_only = request.form.get("action") == "save"

        try:
            if not definition and not calculation and not saving_only:
                raise ValueError("Enter a calculation or a variable definition.")
            if definition or saving_only:
                name, number = parse_definition(definition)
                updated_variables = {**variables, name: number}
                serializer = app.session_interface.get_signing_serializer(app)
                # Leave room for the cookie name and attributes in the header.
                if len(serializer.dumps({"variables": updated_variables})) > 3800:
                    raise ValueError("There is too little session space for this variable.")
                variables = updated_variables
                session["variables"] = variables
                definition = ""
            if calculation and not saving_only:
                if len(calculation) > 500:
                    raise ValueError("Keep the expression to 500 characters or fewer.")
                output = evaluate(ast.parse(calculation, mode="eval").body, variables)
        except SyntaxError:
            error = "Enter a valid arithmetic expression."
        except (ValueError, ArithmeticError) as exc:
            error = str(exc)

    return render_template(
        "index.html",
        variables=variables,
        definition=definition,
        calculation=calculation,
        output=output,
        error=error,
    )


if __name__ == "__main__":
    app.run(debug=True)

import math
import operator
import os
import re
import secrets

from flask import Flask, render_template, request, session
from jinja2 import TemplateSyntaxError, nodes

app = Flask(__name__)
app.secret_key = os.environ.get("CALCULATOR_SECRET_KEY") or secrets.token_hex(32)

MAX_VARIABLES = 24
RESERVED_NAMES = {"true", "false", "none", "True", "False", "None"}
VARIABLE_DEFINITION = re.compile(
    r"([A-Za-z_][A-Za-z_0-9]{0,31})\s*=\s*([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)"
)
BINARY_OPERATORS = {
    nodes.Add: operator.add,
    nodes.Sub: operator.sub,
    nodes.Mul: operator.mul,
    nodes.Div: operator.truediv,
    nodes.FloorDiv: operator.floordiv,
    nodes.Mod: operator.mod,
    nodes.Pow: operator.pow,
}
UNARY_OPERATORS = {nodes.Pos: operator.pos, nodes.Neg: operator.neg}


def parse_variable(definition):
    match = VARIABLE_DEFINITION.fullmatch(definition)
    if not match:
        raise ValueError("Enter a variable name and a number, for example vat = 1.25.")

    name, number = match.groups()
    if name in RESERVED_NAMES:
        raise ValueError(f"'{name}' is reserved. Choose another variable name.")
    if len(number) > 64:
        raise ValueError("Variable values can contain at most 64 characters.")
    if any(marker in number.lower() for marker in ".e"):
        value = float(number)
        if not math.isfinite(value):
            raise ValueError("Variable values must be finite numbers.")
    else:
        value = int(number)
    return name, value


def evaluate(node, variables):
    if isinstance(node, nodes.Const) and type(node.value) in (int, float):
        value = node.value
    elif isinstance(node, nodes.Name):
        if node.name not in variables:
            raise ValueError(f"Unknown variable '{node.name}'.")
        value = variables[node.name]
    elif type(node) in UNARY_OPERATORS:
        value = UNARY_OPERATORS[type(node)](evaluate(node.node, variables))
    elif type(node) in BINARY_OPERATORS:
        left = evaluate(node.left, variables)
        right = evaluate(node.right, variables)
        if isinstance(node, nodes.Pow) and abs(right) > 1024:
            raise ValueError("Exponents must be between -1024 and 1024.")
        value = BINARY_OPERATORS[type(node)](left, right)
    else:
        raise ValueError("Use numbers, variable names, and arithmetic operators.")

    if type(value) is int and value.bit_length() <= 4096:
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise ValueError("The expression must use finite real numbers within the calculator's range.")


def calculate(expression, variables):
    if len(expression) > 512:
        raise ValueError("Calculations can contain at most 512 characters.")

    # Read the calculator's existing expression grammar without rendering user input.
    body = app.jinja_env.parse(f"{{{{ {expression} }}}}").body
    if len(body) != 1 or not isinstance(body[0], nodes.Output) or len(body[0].nodes) != 1:
        raise ValueError("Enter a single arithmetic expression.")
    return evaluate(body[0].nodes[0], variables)


@app.route("/", methods=["GET", "POST"])
def index():
    variables = session.get("variables", {})
    output = None
    error = ""
    definition = ""
    calculation = ""
    if request.method == "POST":
        definition = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        try:
            if definition:
                name, value = parse_variable(definition)
                if name not in variables and len(variables) >= MAX_VARIABLES:
                    raise ValueError(f"You can save up to {MAX_VARIABLES} variables.")
                variables[name] = value
                session["variables"] = variables
                definition = ""

            if calculation:
                output = calculate(calculation, variables)
                calculation = ""
        except (TemplateSyntaxError, RecursionError):
            error = "Enter a valid arithmetic expression."
        except (ArithmeticError, ValueError) as exc:
            error = str(exc)

    return render_template(
        "index.html", output=output, error=error, variables=variables,
        definition=definition, calculation=calculation,
    )


if __name__ == "__main__":
    app.run(debug=True)

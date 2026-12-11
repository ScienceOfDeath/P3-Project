import json
import keyword
import math
import operator
import os
import re
import secrets

from flask import Flask, render_template, request, session
from jinja2 import TemplateSyntaxError, nodes

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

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
MAX_INTEGER_BITS = 4096


def evaluate(node, variables):
    if isinstance(node, nodes.Const) and type(node.value) in (int, float):
        result = node.value
    elif isinstance(node, nodes.Name):
        if node.name not in variables:
            raise ValueError(f"Unknown variable '{node.name}'.")
        result = variables[node.name]
    elif type(node) in UNARY_OPERATORS:
        result = UNARY_OPERATORS[type(node)](evaluate(node.node, variables))
    elif type(node) in BINARY_OPERATORS:
        left = evaluate(node.left, variables)
        right = evaluate(node.right, variables)
        if isinstance(node, nodes.Pow) and type(left) is int and type(right) is int and right > MAX_INTEGER_BITS:
            raise ValueError("Exponent is too large.")
        result = BINARY_OPERATORS[type(node)](left, right)
    else:
        raise ValueError("Use numbers, variables, and arithmetic operators.")

    if type(result) is int and result.bit_length() <= MAX_INTEGER_BITS:
        return result
    if type(result) is float and math.isfinite(result):
        return result
    raise ValueError("Result must be a finite real number of supported size.")


def parse_variable(definition):
    name, separator, value = definition.partition("=")
    name = name.strip()
    if (
        not separator
        or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name)
        or keyword.iskeyword(name)
        or name in {"true", "false", "none"}
    ):
        raise ValueError("Enter a variable definition such as vat = 1.25.")

    try:
        number = int(value)
    except ValueError:
        try:
            number = float(value)
        except ValueError:
            raise ValueError("A variable value must be a number.") from None
        if not math.isfinite(number):
            raise ValueError("A variable value must be finite.")
    if type(number) is int and number.bit_length() > MAX_INTEGER_BITS:
        raise ValueError("The variable value is too large.")
    return name, number


def calculate(expression, variables):
    if len(expression) > 512:
        raise ValueError("Calculation is too long.")

    # Keep the existing arithmetic syntax while evaluating only allowed nodes.
    template = app.jinja_env.parse("{{ " + expression + " }}")
    if len(template.body) == 1 and isinstance(template.body[0], nodes.Output):
        parts = template.body[0].nodes
        if len(parts) == 1:
            return evaluate(parts[0], variables)
    raise ValueError("Enter a single arithmetic expression.")


@app.route("/", methods=["GET", "POST"])
def index():
    variables = session.get("variables", {})
    output = None
    error = None
    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        try:
            if var_input:
                name, value = parse_variable(var_input)
                updated_variables = {**variables, name: value}
                # Leave room for encoding and signing the browser's session cookie.
                if len(json.dumps(updated_variables)) > 2400:
                    raise ValueError("The variable storage limit has been reached.")
                session["variables"] = variables = updated_variables

            if calculation:
                output = calculate(calculation, variables)
        except (TemplateSyntaxError, RecursionError):
            error = "Invalid calculation."
        except (ValueError, ArithmeticError) as exc:
            error = str(exc)

    return render_template("index.html", output=output, error=error, variables=variables)

if __name__ == "__main__":
    app.run(debug=True)

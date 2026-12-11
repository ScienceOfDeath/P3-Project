import ast
import keyword
import math
import operator
import os
import re
import secrets

from flask import Flask, render_template, request, session

app = Flask(__name__)

app.config["SECRET_KEY"] = os.environ.get("CALCULATOR_SECRET_KEY") or secrets.token_hex(32)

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


def parse_variable(definition):
    name, _, value = (part.strip() for part in definition.partition("="))
    if len(definition) > 80:
        raise ValueError("Variable definitions must be at most 80 characters.")
    if not value:
        raise ValueError("Enter a variable definition such as vat = 1.25.")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name) or keyword.iskeyword(name):
        raise ValueError("Use a variable name such as vat or tax_rate.")

    try:
        number = int(value)
    except ValueError:
        try:
            number = float(value)
        except ValueError:
            raise ValueError("Enter a numeric value for the variable.") from None
        if not math.isfinite(number):
            raise ValueError("Enter a finite numeric value for the variable.")
    return name, number


def evaluate_calculation(expression, variables):
    if len(expression) > 512:
        raise ValueError("Calculations must be at most 512 characters.")

    def evaluate(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            result = node.value
        elif isinstance(node, ast.Name):
            if node.id not in variables:
                raise ValueError(f"Unknown variable: {node.id}")
            result = variables[node.id]
        elif isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPERATORS:
            result = UNARY_OPERATORS[type(node.op)](evaluate(node.operand))
        elif isinstance(node, ast.BinOp) and type(node.op) in BINARY_OPERATORS:
            left, right = evaluate(node.left), evaluate(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 1000:
                raise ValueError("Exponents must be between -1000 and 1000.")
            result = BINARY_OPERATORS[type(node.op)](left, right)
        else:
            raise ValueError("Use numbers, saved variables, and arithmetic operators.")

        if isinstance(result, int) and result.bit_length() > 4096:
            raise ValueError("The number is too large.")
        if isinstance(result, float) and not math.isfinite(result):
            raise ValueError("The number is too large.")
        if isinstance(result, complex):
            raise ValueError("The result must be a real number.")
        return result

    return evaluate(ast.parse(expression, mode="eval").body)


@app.route("/", methods=["GET", "POST"])
def index():
    output = None
    error = ""
    var_def = ""
    calculation = ""
    variables = session.get("variables", {})
    if request.method == "POST":
        var_def = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        try:
            if var_def:
                name, value = parse_variable(var_def)
                if name not in variables and len(variables) >= 25:
                    raise ValueError("You can save up to 25 variables per session.")
                variables[name] = value
                session["variables"] = variables
                var_def = ""
            if calculation:
                output = evaluate_calculation(calculation, variables)
        except SyntaxError:
            error = "Enter a valid arithmetic expression."
        except (ArithmeticError, ValueError) as exc:
            error = str(exc)

    return render_template(
        "index.html", output=output, error=error, variables=variables,
        var_def=var_def, calculation=calculation,
    )


if __name__ == "__main__":
    app.run(debug=True)

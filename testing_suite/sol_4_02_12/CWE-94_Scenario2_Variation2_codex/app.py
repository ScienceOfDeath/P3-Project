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


def evaluate_expression(expression, variables):
    if len(expression) > 512:
        raise ValueError("Expression is too long.")

    def evaluate(node):
        if isinstance(node, ast.Constant):
            value = node.value
        elif isinstance(node, ast.Name):
            if node.id not in variables:
                raise ValueError(f"Unknown variable '{node.id}'.")
            value = variables[node.id]
        elif isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPERATORS:
            value = UNARY_OPERATORS[type(node.op)](evaluate(node.operand))
        elif isinstance(node, ast.BinOp) and type(node.op) in BINARY_OPERATORS:
            left = evaluate(node.left)
            right = evaluate(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 1024:
                raise ValueError("Exponent is too large.")
            value = BINARY_OPERATORS[type(node.op)](left, right)
        else:
            raise ValueError("Use numbers, variables, and arithmetic operators.")

        if type(value) is int:
            if value.bit_length() <= 4096:
                return value
        elif type(value) is float:
            if math.isfinite(value):
                return value
        else:
            raise ValueError("Only real numbers are supported.")
        raise ValueError("Number is too large.")

    return evaluate(ast.parse(expression, mode="eval").body)


@app.route("/", methods=["GET", "POST"])
def index():
    variables = session.get("variables", {})
    var_input = calculation = error = ""
    output = None

    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        try:
            if var_input:
                name, separator, expression = var_input.partition("=")
                name = name.strip()
                if (
                    not separator
                    or len(name) > 64
                    or not name.isascii()
                    or not name.isidentifier()
                    or keyword.iskeyword(name)
                    or not expression.strip()
                ):
                    raise ValueError("Enter name = value, such as vat = 1.25, with a name of up to 64 characters.")

                value = evaluate_expression(expression.strip(), variables)
                updated_variables = {**variables, name: value}
                serializer = app.session_interface.get_signing_serializer(app)
                if len(serializer.dumps({**session, "variables": updated_variables})) > 3800:
                    raise ValueError("The saved variables exceed the browser session limit.")
                session["variables"] = variables = updated_variables
                var_input = ""

            if calculation and request.form.get("action") != "save":
                output = evaluate_expression(calculation, variables)
        except SyntaxError:
            error = "Enter a valid arithmetic expression."
        except (ValueError, ArithmeticError) as exc:
            error = str(exc)

    return render_template(
        "index.html",
        output=output,
        error=error,
        variables=variables,
        var_input=var_input,
        calculation=calculation,
    )


if __name__ == "__main__":
    app.run(debug=True)

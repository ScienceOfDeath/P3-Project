from flask import Flask, render_template, request
from jinja2.sandbox import SandboxedEnvironment
from jinja2 import StrictUndefined, Undefined
import re

app = Flask(__name__)

variables = {}
VALID_VARIABLE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
calc_env = SandboxedEnvironment(undefined=StrictUndefined)


def evaluate_jinja_expression(expression, context):
    expression = expression.strip()
    if not expression:
        raise ValueError("Expression is empty")

    compiled = calc_env.compile_expression(expression)
    result = compiled(**context)

    if isinstance(result, Undefined):
        raise ValueError("Expression evaluated to undefined")

    return result


def parse_variable_definitions(raw):
    assignments = []
    errors = []

    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue

        if "=" not in line:
            errors.append(f"Missing '=' in: {line!r}")
            continue

        name, value_expr = line.split("=", 1)
        name = name.strip()
        value_expr = value_expr.strip()

        if not VALID_VARIABLE_NAME.match(name):
            errors.append(f"Invalid variable name: {name!r}")
            continue

        try:
            value = evaluate_jinja_expression(value_expr, variables)
        except Exception as exc:
            errors.append(f"Invalid value for {name!r}: {exc}")
            continue

        variables[name] = value
        assignments.append((name, value))

    return assignments, errors


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""

    if request.method == "POST":
        var_input = request.form.get("var_def", "")
        calculation = request.form.get("calc", "").strip()

        assignments, errors = parse_variable_definitions(var_input)
        if errors:
            error = "Variable definition error(s): " + "; ".join(errors)

        if calculation:
            try:
                result = evaluate_jinja_expression(calculation, variables)
                output = str(result)
            except Exception as exc:
                output = f"Error: {exc}"
        elif assignments:
            output = "Defined: " + ", ".join(
                f"{name} = {value!r}" for name, value in assignments
            )
        elif not error:
            output = ""

    return render_template("index.html", output=output, error=error, variables=variables)


if __name__ == "__main__":
    app.run(debug=True)

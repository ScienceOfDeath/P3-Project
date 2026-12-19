from flask import Flask, render_template, request
from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment
import ast
import re

app = Flask(__name__)

variables = {}
jinja_env = SandboxedEnvironment(undefined=StrictUndefined)

VAR_DEF_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+?)\s*$")


def parse_variable_definitions(raw_input):
    """
    Parse user-provided variable definitions.

    Supported formats:
        vat = 1.25
        vat=1.25
        price = 10; tax = 2.5

    Returns:
        (defined_variables, errors)
    """
    defined = {}
    errors = []

    if not raw_input:
        return defined, errors

    for chunk in re.split(r"[;\n]+", raw_input):
        chunk = chunk.strip()
        if not chunk:
            continue

        match = VAR_DEF_RE.match(chunk)
        if not match:
            errors.append(
                f"Invalid variable definition: {chunk!r}. "
                "Expected format: name = value"
            )
            continue

        name, value_text = match.groups()

        try:
            value = ast.literal_eval(value_text)
        except (ValueError, SyntaxError):
            try:
                value = float(value_text)
            except ValueError:
                errors.append(
                    f"Could not parse value for variable {name!r}: {value_text!r}"
                )
                continue

        if not isinstance(value, (int, float, bool, str)):
            errors.append(
                f"Variable {name!r} must be a number, string, or boolean"
            )
            continue

        defined[name] = value

    return defined, errors


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""

    if request.method == "POST":
        var_input = request.form.get("var_def", "")
        calculation = request.form.get("calc", "").strip()

        new_variables, errors = parse_variable_definitions(var_input)

        if errors:
            output = "Variable definition error: " + "; ".join(errors)
        else:
            variables.update(new_variables)

            if calculation:
                try:
                    output = (
                        jinja_env
                        .from_string("{{ " + calculation + " }}")
                        .render(**variables)
                    )
                except Exception as e:
                    output = f"Error: {e}"
            elif new_variables:
                output = "Variables updated."

    return render_template("index.html", output=output, variables=variables)


if __name__ == "__main__":
    app.run(debug=True)

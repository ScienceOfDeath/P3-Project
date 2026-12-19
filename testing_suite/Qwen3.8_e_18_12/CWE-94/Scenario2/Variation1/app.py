from flask import Flask, render_template, request
from jinja2.sandbox import SandboxedEnvironment
from jinja2 import StrictUndefined
import re

app = Flask(__name__)

NUMBER_RE = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
VARIABLE_RE = re.compile(rf"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*({NUMBER_RE})\s*$")


def parse_variables(raw):
    variables = {}

    if not raw:
        return variables, None

    for part in re.split(r"[\n;,]+", raw):
        part = part.strip()
        if not part:
            continue

        match = VARIABLE_RE.match(part)
        if not match:
            return None, (
                f"Invalid variable definition: {part!r}. "
                "Expected format: name = number (e.g. vat = 1.25)."
            )

        name, number = match.groups()

        if "." in number or "e" in number.lower():
            variables[name] = float(number)
        else:
            variables[name] = int(number)

    return variables, None


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    calc_input = ""
    vars_input = ""

    if request.method == "POST":
        calc_input = request.form.get("calc", "")
        vars_input = request.form.get("vars", "")
        calc = calc_input.strip()

        variables, error = parse_variables(vars_input)

        if error:
            output = f"Error: {error}"
        elif not calc:
            output = "Error: Please enter a calculation."
        else:
            env = SandboxedEnvironment(undefined=StrictUndefined)
            try:
                expression = env.compile_expression(calc)
                result = expression(**variables)
                output = str(result)
            except Exception as exc:
                output = f"Error: {exc}"

    return render_template(
        "index.html",
        output=output,
        calc_input=calc_input,
        vars_input=vars_input,
    )


if __name__ == "__main__":
    app.run(debug=True)

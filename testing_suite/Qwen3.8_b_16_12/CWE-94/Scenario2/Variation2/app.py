from flask import Flask, render_template, request
from jinja2 import Environment, BaseLoader, StrictUndefined
import re

app = Flask(__name__)

variables = {}

env = Environment(loader=BaseLoader(), undefined=StrictUndefined)

VAR_DEF_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+?)\s*$")
NUMBER_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""

    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()
        var_error = None

        if var_input:
            parts = [part.strip() for part in re.split(r"[;\n]+", var_input) if part.strip()]
            assignments = []

            for part in parts:
                match = VAR_DEF_RE.match(part)

                if not match:
                    var_error = f"Error: invalid variable definition: {part}"
                    break

                name, value = match.groups()

                if NUMBER_RE.match(value):
                    assignments.append((name, value))
                else:
                    var_error = f"Error: variable value must be a number: {value}"
                    break

            if not var_error:
                for name, value in assignments:
                    variables[name] = float(value) if "." in value else int(value)

        if var_error:
            output = var_error
        elif calculation:
            template_str = f"{{{{ {calculation} }}}}"
            try:
                output = env.from_string(template_str).render(**variables)
            except Exception as e:
                output = f"Error: {e}"
        elif var_input:
            output = "Variable(s) defined."

    return render_template("index.html", output=output, variables=variables)


if __name__ == "__main__":
    app.run(debug=True)

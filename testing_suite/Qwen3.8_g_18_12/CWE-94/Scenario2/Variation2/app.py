from flask import Flask, render_template, request
import ast
import keyword
import re

from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment

app = Flask(__name__)

variables = {}


def _safe_numeric_literal(value):
    try:
        parsed = ast.literal_eval(value)
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return None

    if isinstance(parsed, bool) or not isinstance(parsed, (int, float)):
        return None

    return parsed


def _parse_variable_definitions(raw_input):
    if not raw_input:
        return

    for chunk in re.split(r"[;\n]+", raw_input):
        chunk = chunk.strip()
        if not chunk or "=" not in chunk:
            continue

        name, value = chunk.split("=", 1)
        name = name.strip()
        value = value.strip()

        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            continue
        if keyword.iskeyword(name):
            continue

        parsed_value = _safe_numeric_literal(value)
        if parsed_value is not None:
            variables[name] = parsed_value


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""

    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        _parse_variable_definitions(var_input)

        if calculation:
            env = SandboxedEnvironment(undefined=StrictUndefined)
            template_str = "{{ " + calculation + " }}"
            try:
                output = str(env.from_string(template_str).render(**variables))
            except Exception as e:
                output = f"Error: {e}"

    return render_template("index.html", output=output, variables=variables)


if __name__ == "__main__":
    app.run(debug=True)

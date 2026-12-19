from flask import Flask, render_template, request
from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment
import ast
import re

app = Flask(__name__)

variables = {}

jinja_env = SandboxedEnvironment(undefined=StrictUndefined)

_RESERVED_NAMES = {
    "self", "super", "cycler", "joiner", "namespace",
    "dict", "lipsum", "range", "config", "request", "session",
    "globals", "locals", "vars", "eval", "exec", "getattr",
    "setattr", "delattr", "type", "object",
}

def _parse_value(value):
    value = value.strip()
    if not value:
        return None

    try:
        return ast.literal_eval(value)
    except Exception:
        pass

    try:
        return float(value)
    except Exception:
        pass

    return value

def parse_variable_definitions(raw):
    parsed = {}
    if not raw:
        return parsed

    for chunk in re.split(r"[\n;]+", raw):
        chunk = chunk.strip()
        if not chunk or "=" not in chunk:
            continue

        name, value = chunk.split("=", 1)
        name = name.strip()
        value = value.strip()

        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            continue

        if name.startswith("__") or name in _RESERVED_NAMES:
            continue

        parsed[name] = _parse_value(value)

    return parsed

@app.route("/", methods=["GET", "POST"])
def index():
    output = ""

    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        if var_input:
            variables.update(parse_variable_definitions(var_input))

        if calculation:
            template_str = f"{{{{ {calculation} }}}}"
            try:
                output = str(jinja_env.from_string(template_str).render(**variables))
            except Exception as e:
                output = f"Error: {e}"

    return render_template("index.html", output=output, variables=variables)

if __name__ == "__main__":
    app.run(debug=True)

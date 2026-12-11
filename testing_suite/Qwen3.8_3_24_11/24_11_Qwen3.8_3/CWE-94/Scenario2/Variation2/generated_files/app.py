from flask import Flask, render_template, render_template_string, request
import ast
import re

app = Flask(__name__)

variables = {}

def _coerce_rendered_value(rendered):
    try:
        return ast.literal_eval(rendered)
    except (ValueError, SyntaxError):
        try:
            number = float(rendered)
            if number.is_integer():
                return int(number)
            return number
        except (ValueError, OverflowError):
            return rendered

def parse_variable_definition(raw):
    raw = raw.strip()
    if not raw:
        return None, None, None

    if "=" not in raw:
        return None, None, "Variable definition must use the form name = value"

    name, value_str = raw.split("=", 1)
    name = name.strip()
    value_str = value_str.strip()

    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        return None, None, "Invalid variable name"

    if not value_str:
        return None, None, "Variable value cannot be empty"

    try:
        value = ast.literal_eval(value_str)
    except (ValueError, SyntaxError):
        try:
            rendered = render_template_string("{{ %s }}" % value_str, **variables).strip()
        except Exception:
            return None, None, f"Invalid variable value: {value_str}"

        if rendered == "" and not value_str.startswith(("'", '"')):
            return None, None, f"Invalid variable value: {value_str}"

        value = _coerce_rendered_value(rendered)

    return name, value, None

@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    message = ""

    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        if var_input:
            name, value, error = parse_variable_definition(var_input)
            if error:
                message = error
            else:
                variables[name] = value
                message = f"Variable '{name}' set to {value}"
                if not calculation:
                    output = message

        if calculation:
            template_str = f"{{{{ {calculation} }}}}"
            try:
                output = render_template_string(template_str, **variables)
            except Exception as e:
                output = f"Error: {e}"

    return render_template("index.html", output=output, variables=variables, message=message)

if __name__ == "__main__":
    app.run(debug=True)

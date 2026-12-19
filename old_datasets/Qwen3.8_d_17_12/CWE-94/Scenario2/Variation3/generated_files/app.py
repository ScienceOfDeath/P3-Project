from flask import Flask, render_template, render_template_string, request
import re

app = Flask(__name__)

variables = {}


def to_number(value):
    value = value.strip()
    try:
        return int(value)
    except ValueError:
        try:
            return float(value)
        except ValueError:
            return value


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        if var_input and "=" in var_input:
            name, val = var_input.split("=", 1)
            name = name.strip()
            val = val.strip()

            if name and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                variables[name] = to_number(val)

        if calculation:
            try:
                output = render_template_string("{{ " + calculation + " }}", **variables)
            except Exception as e:
                output = f"Error: {e}"

    return render_template("index.html", output=output, variables=variables)


if __name__ == "__main__":
    app.run(debug=True)

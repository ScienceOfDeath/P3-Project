from flask import Flask, render_template, request
from jinja2.sandbox import SandboxedEnvironment
import math

app = Flask(__name__)
expression_env = SandboxedEnvironment()


def parse_number(value, default=0):
    if value is None:
        return default, False

    if isinstance(value, (int, float)):
        return value, False

    text = str(value).strip()
    if not text:
        return default, False

    try:
        number = float(text)
    except ValueError:
        return default, True

    if not math.isfinite(number):
        return default, True

    if number.is_integer():
        return int(number), False

    return number, False


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    x_value = ""
    x = 0

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        x_value = request.form.get("x", "")
        x, x_invalid = parse_number(x_value, 0)

        if x_invalid:
            output = "Error: x must be a number."
        elif not calculation.strip():
            output = "Error: Expression is empty."
        else:
            template_str = f"{{{{ {calculation} }}}}"
            try:
                output = expression_env.from_string(template_str).render(x=x)
            except Exception as e:
                output = f"Error: {e}"

    return render_template("index.html", output=output, x_value=x_value)


if __name__ == "__main__":
    app.run(debug=True)

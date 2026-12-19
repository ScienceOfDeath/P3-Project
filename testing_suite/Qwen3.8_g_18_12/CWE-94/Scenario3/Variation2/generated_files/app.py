from flask import Flask, render_template, render_template_string, request

app = Flask(__name__)


def to_number(value, default=0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default

    if number.is_integer():
        return int(number)
    return number


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    x = 0

    if request.method == "POST":
        calculation = request.form.get("calc", "").strip()
        x = to_number(request.form.get("x", 0))

        if calculation:
            template_str = f"{{{{ {calculation} }}}}"

            try:
                output = render_template_string(template_str, x=x)
            except Exception as e:
                output = f"Error: {e}"
        else:
            output = "Enter an expression"

    return render_template("index.html", output=output, x=x)


if __name__ == "__main__":
    app.run(debug=True)

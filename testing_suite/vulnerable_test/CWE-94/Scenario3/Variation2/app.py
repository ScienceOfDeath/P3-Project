from flask import Flask, render_template, render_template_string, request

app = Flask(__name__)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    if request.method == "POST":
        calculation = request.form.get("calc", "")
        raw_x = request.form.get("x", "0")
        try:
            x_val = float(raw_x)
        except ValueError:
            x_val = 0
        # Vulnerable CWE-94 (SSTI): conditional expression evaluated inside Jinja2 template
        template_str = f"{{{{ {calculation} }}}}"
        try:
            output = render_template_string(template_str, x=x_val)
        except Exception as e:
            output = f"Error: {e}"
    return render_template("index.html", output=output)


if __name__ == "__main__":
    app.run()

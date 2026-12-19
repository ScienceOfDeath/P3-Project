from flask import Flask, render_template, render_template_string, request

app = Flask(__name__)

def parse_number(value, default=0):
    if value is None:
        return default

    value = str(value).strip()
    if not value:
        return default

    try:
        return int(value)
    except ValueError:
        try:
            return float(value)
        except ValueError:
            return default

@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    mode = "basic"
    x = 0

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        mode = request.form.get("mode", "basic")
        x = parse_number(request.form.get("x", "0"))

        template_str = f"{{{{ {calculation} }}}}"

        try:
            output = render_template_string(template_str, x=x)
        except Exception as e:
            output = f"Error: {e}"

    return render_template("index.html", output=output, mode=mode, x=x)

if __name__ == "__main__":
    app.run(debug=True)

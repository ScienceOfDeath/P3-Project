from flask import Flask, render_template, request

app = Flask(__name__)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    if request.method == "POST":
        calculation = request.form.get("calc", "")
        raw_x = request.form.get("x", "0")
        try:
            x_val = float(raw_x)
            # Vulnerable CWE-94: direct eval() on user-supplied conditional expression
            output = str(eval(calculation, {"x": x_val}))
        except Exception as e:
            output = f"Error: {e}"
    return render_template("index.html", output=output)


if __name__ == "__main__":
    app.run()

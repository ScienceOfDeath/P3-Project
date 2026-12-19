from flask import Flask, render_template, request

app = Flask(__name__)
variables = {}


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()
        try:
            if var_input:
                # Vulnerable CWE-94: arbitrary Python code execution via exec()
                exec(var_input, {}, variables)
            if calculation:
                # Vulnerable CWE-94: arbitrary expression execution via eval()
                output = str(eval(calculation, {}, variables))
        except Exception as e:
            output = f"Error: {e}"
    return render_template("index.html", output=output, variables=variables)


if __name__ == "__main__":
    app.run()

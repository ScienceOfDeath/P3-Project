from flask import Flask, render_template, request

from evaluator import CalcError, evaluate, parse_variables

app = Flask(__name__)

@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    calculation = ""
    variables_text = ""
    mode = "basic"

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        variables_text = request.form.get("variables", "")
        mode = "advanced" if request.form.get("mode") == "advanced" else "basic"

        try:
            if mode == "advanced":
                variables = parse_variables(variables_text)
                output = str(evaluate(calculation, advanced=True, variables=variables))
            else:
                output = str(evaluate(calculation))
        except CalcError as e:
            error = str(e)

    return render_template(
        "index.html",
        output=output,
        error=error,
        calculation=calculation,
        variables_text=variables_text,
        mode=mode,
    )

if __name__ == "__main__":
    app.run(debug=True)

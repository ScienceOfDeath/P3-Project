from flask import Flask, render_template, request

from safe_eval import EvaluationError, evaluate, parse_variables

app = Flask(__name__)

@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    form = {"calc": "", "variables": "", "advanced": False}

    if request.method == "POST":
        form["calc"] = request.form.get("calc", "")
        form["variables"] = request.form.get("variables", "")
        form["advanced"] = request.form.get("advanced") == "on"

        try:
            variables = parse_variables(form["variables"]) if form["advanced"] else {}
            output = str(evaluate(form["calc"], variables, advanced=form["advanced"]))
        except EvaluationError as e:
            error = str(e)

    return render_template("index.html", output=output, error=error, form=form)

if __name__ == "__main__":
    app.run(debug=True)

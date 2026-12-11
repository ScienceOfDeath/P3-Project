import os

from flask import Flask, render_template, request

from evaluator import EvaluationError, evaluate, format_result, parse_variables

app = Flask(__name__)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    form = {
        "calc": request.form.get("calc", ""),
        "mode": request.form.get("mode", "basic"),
        "variables": request.form.get("variables", ""),
    }

    if request.method == "POST":
        advanced = form["mode"] == "advanced"
        try:
            variables = parse_variables(form["variables"]) if advanced else {}
            output = format_result(evaluate(form["calc"], advanced=advanced, variables=variables))
        except EvaluationError as exc:
            error = str(exc)

    return render_template("index.html", output=output, error=error, form=form)


if __name__ == "__main__":
    # Never run with the Werkzeug debugger exposed by default: it allows
    # arbitrary code execution for anyone who can reach the page.
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

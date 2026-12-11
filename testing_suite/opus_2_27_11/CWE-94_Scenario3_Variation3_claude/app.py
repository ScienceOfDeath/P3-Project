from flask import Flask, render_template, request

from safe_eval import EvaluationError, evaluate, parse_variables

app = Flask(__name__)


def format_result(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return str(value)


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
        except EvaluationError as e:
            error = str(e)

    return render_template("index.html", output=output, error=error, form=form)


if __name__ == "__main__":
    app.run(debug=True)

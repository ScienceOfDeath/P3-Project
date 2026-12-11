from flask import Flask, render_template, request

from safe_eval import EvaluationError, evaluate, format_result

app = Flask(__name__)


@app.route("/", methods=["GET", "POST"])
def index():
    output = None
    error = None
    form = {"calc": "", "x": "", "advanced": False}

    if request.method == "POST":
        form["calc"] = request.form.get("calc", "")
        form["x"] = request.form.get("x", "").strip()
        form["advanced"] = request.form.get("advanced") == "on"

        try:
            variables = {}
            if form["advanced"] and form["x"]:
                try:
                    # x may be a plain number or simple arithmetic (e.g. "-2.5", "10/4").
                    variables["x"] = evaluate(form["x"])
                except EvaluationError as e:
                    raise EvaluationError(f"Invalid value for x: {e}")

            result = evaluate(form["calc"], variables, advanced=form["advanced"])
            output = format_result(result)
        except EvaluationError as e:
            error = str(e)

    return render_template("index.html", output=output, error=error, form=form)


if __name__ == "__main__":
    app.run(debug=True)

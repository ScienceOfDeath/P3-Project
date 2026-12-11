import os

from flask import Flask, render_template, request

from safe_eval import EvaluationError, evaluate

app = Flask(__name__)


def _parse_number(raw):
    raw = (raw or "").strip()
    if raw == "":
        return None
    try:
        value = float(raw)
    except ValueError:
        raise EvaluationError(f"x must be a number, got '{raw}'")
    if value != value or value in (float("inf"), float("-inf")):
        raise EvaluationError("x must be a finite number")
    return int(value) if value.is_integer() else value


def _format_result(value):
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e16:
        return str(int(value))
    return str(value)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    form = {"calc": "", "x": "", "advanced": False}

    if request.method == "POST":
        form["calc"] = request.form.get("calc", "")
        form["x"] = request.form.get("x", "")
        form["advanced"] = request.form.get("advanced") == "on"

        try:
            variables = {}
            x = _parse_number(form["x"])
            if x is not None:
                variables["x"] = x
            result = evaluate(form["calc"], variables, advanced=form["advanced"])
            output = _format_result(result)
        except EvaluationError as e:
            error = str(e)

    return render_template("index.html", output=output, error=error, form=form)


if __name__ == "__main__":
    # Never enable the Werkzeug debugger on a reachable server: it allows code execution.
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

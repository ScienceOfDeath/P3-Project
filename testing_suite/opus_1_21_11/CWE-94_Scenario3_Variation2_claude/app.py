import math
import os

from flask import Flask, jsonify, render_template, request

from safe_eval import EvaluationError, evaluate

app = Flask(__name__)


def parse_number(raw):
    raw = raw.strip()
    try:
        return int(raw)
    except ValueError:
        pass
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError
    return value


def calculate(form):
    """Evaluate the submitted form. Returns (result, error)."""
    calculation = form.get("calc", "")
    advanced = form.get("advanced") == "on"

    variables = {}
    if advanced:
        raw_x = form.get("x", "")
        if raw_x.strip():
            try:
                variables["x"] = parse_number(raw_x)
            except ValueError:
                return None, "x must be a number"

    try:
        return str(evaluate(calculation, variables, advanced)), None
    except EvaluationError as e:
        return None, str(e)


@app.route("/", methods=["GET", "POST"])
def index():
    output = error = None
    if request.method == "POST":
        output, error = calculate(request.form)
    return render_template("index.html", output=output, error=error, form=request.form)


@app.route("/evaluate", methods=["POST"])
def evaluate_endpoint():
    output, error = calculate(request.form)
    return jsonify(result=output, error=error)


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

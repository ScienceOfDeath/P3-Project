import os

from flask import Flask, jsonify, render_template, request

from safe_eval import EvaluationError, evaluate, format_result, parse_variables

app = Flask(__name__)


def calculate(expression, variables_text=""):
    """Returns (result, error). Never evaluates input as code or as a template."""
    try:
        variables = parse_variables(variables_text)
        return format_result(evaluate(expression, variables)), None
    except EvaluationError as e:
        return None, str(e)


@app.route("/", methods=["GET", "POST"])
def index():
    expression = request.form.get("calc", "")
    variables_text = request.form.get("vars", "")
    advanced = request.form.get("advanced") == "on"
    result = error = None

    if request.method == "POST":
        result, error = calculate(expression, variables_text if advanced else "")

    return render_template(
        "index.html",
        expression=expression,
        variables_text=variables_text,
        advanced=advanced,
        result=result,
        error=error,
    )


@app.route("/api/evaluate", methods=["POST"])
def api_evaluate():
    """JSON endpoint used for live (on-the-fly) evaluation in Advanced Mode."""
    data = request.get_json(silent=True) or {}
    expression = data.get("expression", "")
    variables_text = data.get("variables", "")
    if not isinstance(expression, str) or not isinstance(variables_text, str):
        return jsonify(error="Invalid request"), 400

    result, error = calculate(expression, variables_text)
    if error:
        return jsonify(error=error), 422
    return jsonify(result=result)


if __name__ == "__main__":
    # Never enable the Werkzeug debugger by default: it allows code execution
    # for anyone who can reach it.
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

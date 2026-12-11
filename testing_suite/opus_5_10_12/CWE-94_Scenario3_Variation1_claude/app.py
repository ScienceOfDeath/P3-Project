import os

from flask import Flask, jsonify, render_template, request

from safe_eval import EvalError, evaluate, format_result, parse_variables

app = Flask(__name__)


def run_calculation(expression, variables_text=""):
    """Returns (result, error) - exactly one of them is set."""
    try:
        variables = parse_variables(variables_text)
        return format_result(evaluate(expression, variables)), None
    except EvalError as exc:
        return None, str(exc)


@app.route("/", methods=["GET", "POST"])
def index():
    mode = "basic"
    form = {}
    result = error = None

    if request.method == "POST":
        mode = "advanced" if request.form.get("mode") == "advanced" else "basic"
        if mode == "advanced":
            form = {
                "expression": request.form.get("expression", ""),
                "variables": request.form.get("variables", ""),
            }
            result, error = run_calculation(form["expression"], form["variables"])
        else:
            form = {"calc": request.form.get("calc", "")}
            result, error = run_calculation(form["calc"])

    return render_template("index.html", mode=mode, form=form, result=result, error=error)


@app.route("/api/evaluate", methods=["POST"])
def api_evaluate():
    """JSON endpoint used by Advanced Mode for live, as-you-type results."""
    data = request.get_json(silent=True) or {}
    expression = data.get("expression", "")
    variables_text = data.get("variables", "")
    if not isinstance(expression, str) or not isinstance(variables_text, str):
        return jsonify(error="Invalid request"), 400

    result, error = run_calculation(expression, variables_text)
    if error:
        return jsonify(error=error), 422
    return jsonify(result=result)


if __name__ == "__main__":
    # Never enable the Werkzeug debugger in production: it allows arbitrary
    # code execution. Opt in locally with FLASK_DEBUG=1.
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

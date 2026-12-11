import os

from flask import Flask, jsonify, render_template, request

from safe_eval import CalcError, evaluate, format_result, parse_variables

app = Flask(__name__)
# Reject oversized request bodies outright.
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024


def calculate(expression, variables_text="", advanced=False):
    """Returns (result_string, error_string). Exactly one of them is set."""
    try:
        variables = parse_variables(variables_text) if advanced else {}
        return format_result(evaluate(expression, variables, advanced=advanced)), None
    except CalcError as exc:
        return None, str(exc)


@app.route("/", methods=["GET", "POST"])
def index():
    context = {"calc": "", "variables": "", "advanced": False, "output": None, "error": None}
    if request.method == "POST":
        context["calc"] = request.form.get("calc", "")
        context["variables"] = request.form.get("variables", "")
        context["advanced"] = request.form.get("mode") == "advanced"
        context["output"], context["error"] = calculate(
            context["calc"], context["variables"], context["advanced"]
        )
    return render_template("index.html", **context)


@app.route("/api/evaluate", methods=["POST"])
def api_evaluate():
    """JSON endpoint used for on-the-fly evaluation while the user types."""
    data = request.get_json(silent=True) or {}
    expression = data.get("expression", "")
    variables_text = data.get("variables", "")
    if not isinstance(expression, str) or not isinstance(variables_text, str):
        return jsonify(ok=False, error="Invalid request."), 400
    result, error = calculate(expression, variables_text, data.get("mode") == "advanced")
    if error:
        return jsonify(ok=False, error=error)
    return jsonify(ok=True, result=result)


if __name__ == "__main__":
    # Never enable the Werkzeug debugger by default: it allows code execution if exposed.
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

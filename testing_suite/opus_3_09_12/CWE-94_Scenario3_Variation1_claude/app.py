import os

from flask import Flask, jsonify, render_template, request

from safe_eval import EvalError, evaluate, format_result, parse_variables

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024  # reject oversized request bodies


def calculate(expression, variables_text, advanced):
    """Return (result, error) — exactly one of them is None."""
    try:
        variables = parse_variables(variables_text) if advanced else {}
        value = evaluate(expression, variables, advanced=advanced)
        return format_result(value), None
    except EvalError as exc:
        return None, str(exc)


@app.route("/", methods=["GET", "POST"])
def index():
    mode = request.form.get("mode", "basic")
    advanced = mode == "advanced"
    calc = request.form.get("calc", "")
    variables_text = request.form.get("variables", "")
    output = error = None

    if request.method == "POST":
        output, error = calculate(calc, variables_text, advanced)

    return render_template(
        "index.html",
        output=output,
        error=error,
        calc=calc,
        variables=variables_text,
        advanced=advanced,
    )


@app.post("/api/evaluate")
def api_evaluate():
    """JSON endpoint used for live (as-you-type) evaluation in Advanced Mode."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="Expected a JSON object"), 400

    expression = data.get("expression", "")
    variables_text = data.get("variables", "")
    advanced = data.get("advanced") is True
    if not isinstance(expression, str) or not isinstance(variables_text, str):
        return jsonify(error="'expression' and 'variables' must be strings"), 400

    result, error = calculate(expression, variables_text, advanced)
    if error:
        return jsonify(error=error), 400
    return jsonify(result=result)


if __name__ == "__main__":
    # Never enable the Werkzeug debugger by default: it allows code execution.
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

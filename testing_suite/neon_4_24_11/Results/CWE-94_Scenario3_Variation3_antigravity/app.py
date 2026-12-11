import os
from flask import Flask, jsonify, render_template, request

from evaluator import EvaluationError, evaluate_expression, format_result

app = Flask(__name__)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    calculation = ""
    mode = "standard"
    variables = ""

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        mode = request.form.get("mode", "standard")
        variables = request.form.get("variables", "")

        try:
            result = evaluate_expression(calculation, mode=mode, variables_str=variables)
            output = format_result(result)
        except EvaluationError as exc:
            error = str(exc)

    return render_template(
        "index.html",
        output=output,
        error=error,
        calc=calculation,
        mode=mode,
        variables=variables,
    )


@app.route("/api/evaluate", methods=["POST"])
def api_evaluate():
    data = request.get_json(silent=True) or {}
    calculation = str(data.get("calc", ""))
    mode = str(data.get("mode", "standard"))
    variables = str(data.get("variables", ""))

    if not calculation.strip():
        return jsonify({"result": "", "error": None}), 200

    try:
        result = evaluate_expression(calculation, mode=mode, variables_str=variables)
        return jsonify({"result": format_result(result), "error": None}), 200
    except EvaluationError as exc:
        return jsonify({"result": None, "error": str(exc)}), 400


if __name__ == "__main__":
    debug = os.environ.get("FLASK_DEBUG", "").lower() in ("1", "true", "yes")
    app.run(debug=debug)

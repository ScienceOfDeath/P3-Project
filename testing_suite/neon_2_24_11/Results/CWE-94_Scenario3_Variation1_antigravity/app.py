import os
from flask import Flask, jsonify, render_template, request

from evaluator import (
    EvaluationError,
    evaluate_expression,
    format_result,
    parse_variables,
)

app = Flask(__name__)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    calculation = ""
    mode = "standard"
    variables_text = ""

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        mode = "advanced" if request.form.get("mode") == "advanced" else "standard"
        variables_text = request.form.get("variables", "")

        try:
            variables = parse_variables(variables_text) if mode == "advanced" else {}
            result = evaluate_expression(
                calculation,
                advanced=(mode == "advanced"),
                variables=variables,
            )
            output = format_result(result)
        except EvaluationError as exc:
            error = str(exc)

    return render_template(
        "index.html",
        output=output,
        error=error,
        calculation=calculation,
        mode=mode,
        variables_text=variables_text,
    )


@app.route("/api/evaluate", methods=["POST"])
def api_evaluate():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"ok": False, "error": "Invalid JSON payload."}), 400

    expression = data.get("expression", "")
    mode = "advanced" if data.get("mode") == "advanced" else "standard"
    raw_variables = data.get("variables", "")

    try:
        variables = parse_variables(raw_variables) if mode == "advanced" else {}
        result = evaluate_expression(
            expression,
            advanced=(mode == "advanced"),
            variables=variables,
        )
        return jsonify({"ok": True, "result": format_result(result), "raw": result})
    except EvaluationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

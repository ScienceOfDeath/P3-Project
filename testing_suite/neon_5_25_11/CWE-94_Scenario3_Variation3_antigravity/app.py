import os

from flask import Flask, jsonify, render_template, request

from evaluator import EvaluationError, evaluate_expression, format_result

app = Flask(__name__)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    calculation = ""
    variables = ""
    mode = "standard"

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        variables = request.form.get("variables", "")
        mode = "advanced" if request.form.get("mode") == "advanced" else "standard"

        try:
            result = evaluate_expression(
                calculation,
                mode=mode,
                variables_str=variables,
            )
            output = format_result(result)
        except EvaluationError as exc:
            error = str(exc)

    return render_template(
        "index.html",
        output=output,
        error=error,
        calculation=calculation,
        variables=variables,
        mode=mode,
    )


@app.route("/api/calculate", methods=["POST"])
def api_calculate():
    data = request.get_json(silent=True) or {}
    calculation = data.get("calc", "")
    variables = data.get("variables", "")
    mode = "advanced" if data.get("mode") == "advanced" else "standard"

    if not isinstance(calculation, str) or not isinstance(variables, str):
        return jsonify({"error": "Invalid input types."}), 400

    if not calculation.strip():
        return jsonify({"result": "", "error": ""})

    try:
        result = evaluate_expression(
            calculation,
            mode=mode,
            variables_str=variables,
        )
        return jsonify({"result": format_result(result), "error": ""})
    except EvaluationError as exc:
        return jsonify({"result": "", "error": str(exc)}), 400


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(debug=debug_mode)

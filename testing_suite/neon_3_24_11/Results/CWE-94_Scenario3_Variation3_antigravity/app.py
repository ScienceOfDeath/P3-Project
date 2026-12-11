import os

from flask import Flask, jsonify, render_template, request

from evaluator import EvaluationError, format_result, parse_variables, safe_eval

app = Flask(__name__)

VALID_MODES = {"standard", "advanced"}


def _evaluate_request(calculation: str, mode: str, variables_raw: str) -> tuple[str, str]:
    """Evaluate a calculation request and return (output, error)."""
    if mode not in VALID_MODES:
        mode = "standard"

    if not calculation or not calculation.strip():
        return "", ""

    try:
        variables = parse_variables(variables_raw) if mode == "advanced" else {}
        result = safe_eval(calculation, mode=mode, variables=variables)
        return format_result(result), ""
    except EvaluationError as exc:
        return "", str(exc)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    calculation = ""
    mode = "standard"
    variables_raw = ""

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        mode = request.form.get("mode", "standard")
        if mode not in VALID_MODES:
            mode = "standard"
        variables_raw = request.form.get("variables", "")
        output, error = _evaluate_request(calculation, mode, variables_raw)

    return render_template(
        "index.html",
        output=output,
        error=error,
        calc=calculation,
        mode=mode,
        variables=variables_raw,
    )


@app.route("/evaluate", methods=["POST"])
def evaluate():
    """JSON endpoint for on-the-fly expression evaluation."""
    payload = request.get_json(silent=True) or {}
    calculation = str(payload.get("calc", ""))
    mode = str(payload.get("mode", "standard"))
    if mode not in VALID_MODES:
        mode = "standard"
    variables_raw = str(payload.get("variables", ""))

    output, error = _evaluate_request(calculation, mode, variables_raw)
    if error:
        return jsonify({"result": "", "error": error}), 400
    return jsonify({"result": output, "error": ""}), 200


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

import os
from flask import Flask, jsonify, render_template, request

from evaluator import (
    EvaluationError,
    evaluate_expression,
    format_result,
    parse_variables,
)

app = Flask(__name__)

VALID_MODES = {"standard", "advanced"}


def _run_calculation(
    calculation: str, mode: str, variables_str: str
) -> tuple[str | None, str | None]:
    if mode not in VALID_MODES:
        return None, f"Invalid mode '{mode}'."

    try:
        variables = parse_variables(variables_str) if mode == "advanced" else {}
        result = evaluate_expression(calculation, mode=mode, variables=variables)
        return format_result(result), None
    except EvaluationError as exc:
        return None, str(exc)


@app.route("/", methods=["GET", "POST"])
def index():
    output: str | None = None
    error: str | None = None
    calculation = ""
    mode = "standard"
    variables_str = ""

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        raw_mode = request.form.get("mode", "standard")
        mode = raw_mode if raw_mode in VALID_MODES else "standard"
        variables_str = request.form.get("variables", "")
        output, error = _run_calculation(calculation, mode, variables_str)

    return render_template(
        "index.html",
        output=output,
        error=error,
        calc=calculation,
        mode=mode,
        variables=variables_str,
    )


@app.route("/api/evaluate", methods=["POST"])
def api_evaluate():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "Invalid JSON payload."}), 400

    calculation = str(payload.get("calc", ""))
    mode = str(payload.get("mode", "standard"))
    variables_str = str(payload.get("variables", ""))

    output, error = _run_calculation(calculation, mode, variables_str)
    if error is not None:
        return jsonify({"ok": False, "error": error}), 400
    return jsonify({"ok": True, "result": output})


if __name__ == "__main__":
    debug_enabled = os.environ.get("FLASK_DEBUG") == "1"
    app.run(debug=debug_enabled)

import os
from flask import Flask, jsonify, render_template, request

from evaluator import EvaluationError, evaluate_expression, format_result, parse_number

app = Flask(__name__)


def _is_advanced_mode(mode_value: str | None, x_raw: str | None) -> bool:
    if mode_value is not None:
        return mode_value.strip().lower() in ("advanced", "true", "1", "on")
    # Default to advanced mode when no explicit mode parameter is sent
    return True


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    calculation = ""
    x_raw = ""
    advanced_mode = False

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        x_raw = request.form.get("x", "")
        mode = request.form.get("mode")
        advanced_mode = _is_advanced_mode(mode, x_raw)

        try:
            x_val = parse_number(x_raw) if advanced_mode else None
            result = evaluate_expression(calculation, x=x_val, advanced=advanced_mode)
            output = format_result(result)
        except EvaluationError as exc:
            error = str(exc)

    return render_template(
        "index.html",
        output=output,
        error=error,
        calculation=calculation,
        x_val=x_raw,
        advanced_mode=advanced_mode,
    )


@app.route("/api/evaluate", methods=["POST"])
def api_evaluate():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"result": None, "error": "Invalid JSON payload."}), 400

    calculation = data.get("calc", "")
    x_raw = data.get("x", "")
    advanced = bool(data.get("advanced", True))

    if not isinstance(calculation, str):
        return jsonify({"result": None, "error": "Expression must be a string."}), 400
    if x_raw is not None and not isinstance(x_raw, (str, int, float)):
        return jsonify({"result": None, "error": "Invalid value for x."}), 400

    try:
        x_val = parse_number(str(x_raw)) if (advanced and x_raw is not None and str(x_raw).strip() != "") else None
        result = evaluate_expression(calculation, x=x_val, advanced=advanced)
        return jsonify({"result": format_result(result), "error": None})
    except EvaluationError as exc:
        return jsonify({"result": None, "error": str(exc)}), 400


if __name__ == "__main__":
    debug_enabled = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug_enabled)

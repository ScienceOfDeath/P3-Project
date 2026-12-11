import os
from flask import Flask, jsonify, render_template, request

from evaluator import EvaluationError, evaluate_expression, parse_variables

app = Flask(__name__)


def _format_result(value: int | float | bool) -> str:
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _run_calculation(calculation: str, raw_vars: str, mode: str) -> tuple[str | None, str | None]:
    """Return (result_str, error_str) for the given calculation input."""
    allow_advanced = mode == "advanced"
    try:
        variables = parse_variables(raw_vars) if allow_advanced else None
        result = evaluate_expression(
            calculation,
            variables=variables,
            allow_advanced=allow_advanced,
        )
        return _format_result(result), None
    except EvaluationError as exc:
        return None, str(exc)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    calculation = ""
    raw_vars = ""
    mode = "standard"

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        raw_vars = request.form.get("variables", "")
        mode = "advanced" if request.form.get("mode") == "advanced" else "standard"

        result, err = _run_calculation(calculation, raw_vars, mode)
        if err is not None:
            error = err
        elif result is not None:
            output = result

    return render_template(
        "index.html",
        output=output,
        error=error,
        calculation=calculation,
        raw_vars=raw_vars,
        mode=mode,
    )


@app.route("/api/evaluate", methods=["POST"])
def api_evaluate():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"ok": False, "error": "Invalid JSON payload."}), 400

    calculation = data.get("expression", "")
    raw_vars = data.get("variables", "")
    mode = "advanced" if data.get("mode") == "advanced" else "standard"

    if not isinstance(calculation, str) or not isinstance(raw_vars, str):
        return jsonify({"ok": False, "error": "Expression and variables must be strings."}), 400

    result, err = _run_calculation(calculation, raw_vars, mode)
    if err is not None:
        return jsonify({"ok": False, "error": err}), 400
    return jsonify({"ok": True, "result": result})


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug_mode)

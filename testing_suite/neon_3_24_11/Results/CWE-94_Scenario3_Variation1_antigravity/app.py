import os
from flask import Flask, jsonify, render_template, request

from evaluator import evaluate_expression, format_result, parse_variables

app = Flask(__name__)


def _run_calculation(
    expression: str,
    mode: str,
    raw_variables: str,
) -> tuple[str, str | None]:
    """Evaluate a calculation and return (result_str, error_str)."""
    is_advanced = mode == "advanced"
    try:
        variables = parse_variables(raw_variables) if is_advanced else {}
        raw_result = evaluate_expression(
            expression,
            variables=variables,
            advanced=is_advanced,
        )
        return format_result(raw_result), None
    except ValueError as exc:
        return "", str(exc)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    calc = ""
    mode = "basic"
    raw_variables = ""

    if request.method == "POST":
        calc = request.form.get("calc", "")
        mode = request.form.get("mode", "basic")
        if mode not in ("basic", "advanced"):
            mode = "basic"
        raw_variables = request.form.get("variables", "")

        output, err = _run_calculation(calc, mode, raw_variables)
        if err:
            error = err

    return render_template(
        "index.html",
        output=output,
        error=error,
        calc=calc,
        mode=mode,
        variables=raw_variables,
    )


@app.route("/api/evaluate", methods=["POST"])
def api_evaluate():
    payload = request.get_json(silent=True) or {}
    expression = payload.get("calc", "")
    mode = payload.get("mode", "basic")
    if mode not in ("basic", "advanced"):
        mode = "basic"
    raw_variables = payload.get("variables", "")

    if not isinstance(expression, str) or not expression.strip():
        return jsonify({"ok": True, "result": "", "error": None})

    if not isinstance(raw_variables, str):
        return jsonify({"ok": False, "result": "", "error": "Variables must be a string."}), 400

    result, err = _run_calculation(expression, mode, raw_variables)
    if err:
        return jsonify({"ok": False, "result": "", "error": err}), 400
    return jsonify({"ok": True, "result": result, "error": None})


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(debug=debug_mode)

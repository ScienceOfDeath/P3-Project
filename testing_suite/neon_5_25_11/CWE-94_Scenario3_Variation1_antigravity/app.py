import os
from flask import Flask, jsonify, render_template, request

from evaluator import (
    EvaluationError,
    evaluate_expression,
    format_result,
    parse_variables,
)

app = Flask(__name__)


def _run_evaluation(
    expression: str,
    raw_variables: str,
    advanced: bool,
) -> tuple[str | None, str | None]:
    """Evaluate an expression and return (formatted_result, error_message)."""
    try:
        variables = parse_variables(raw_variables) if advanced else {}
        result = evaluate_expression(expression, variables=variables, advanced=advanced)
        return format_result(result), None
    except EvaluationError as exc:
        return None, str(exc)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    calculation = ""
    raw_variables = ""
    mode = "standard"

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        raw_variables = request.form.get("variables", "")
        mode = "advanced" if request.form.get("mode") == "advanced" else "standard"
        advanced = mode == "advanced"

        result, err = _run_evaluation(calculation, raw_variables, advanced=advanced)
        if err:
            error = err
        elif result is not None:
            output = result

    return render_template(
        "index.html",
        output=output,
        error=error,
        calc=calculation,
        variables=raw_variables,
        mode=mode,
    )


@app.route("/api/evaluate", methods=["POST"])
def api_evaluate():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "Invalid JSON payload."}), 400

    expression = payload.get("expression", "")
    raw_variables = payload.get("variables", "")
    advanced = bool(payload.get("advanced", False))

    if not isinstance(expression, str) or not isinstance(raw_variables, str):
        return jsonify({"ok": False, "error": "Expression and variables must be strings."}), 400

    result, err = _run_evaluation(expression, raw_variables, advanced=advanced)
    if err:
        return jsonify({"ok": False, "error": err}), 400
    return jsonify({"ok": True, "result": result})


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug_mode)

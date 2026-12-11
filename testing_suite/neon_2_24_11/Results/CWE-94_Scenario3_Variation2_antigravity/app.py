import os

from flask import Flask, jsonify, render_template, request

from evaluator import EvaluationError, evaluate_expression, parse_number

app = Flask(__name__)


def _build_variables(raw_x: str) -> dict[str, int | float]:
    variables: dict[str, int | float] = {}
    if raw_x.strip():
        variables["x"] = parse_number(raw_x)
    return variables


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    is_error = False
    calculation = ""
    x_value = ""
    advanced_mode = False

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        x_value = request.form.get("x", "")
        advanced_mode = request.form.get("mode") == "advanced"

        try:
            variables = _build_variables(x_value)
            result = evaluate_expression(calculation, variables)
            output = str(result)
        except EvaluationError as exc:
            output = f"Error: {exc}"
            is_error = True

    return render_template(
        "index.html",
        output=output,
        is_error=is_error,
        calculation=calculation,
        x_value=x_value,
        advanced_mode=advanced_mode,
    )


@app.route("/api/evaluate", methods=["POST"])
def api_evaluate():
    payload = request.get_json(silent=True) or {}
    calculation = payload.get("calc", "")
    raw_x = payload.get("x", "")

    if not isinstance(calculation, str):
        return jsonify({"ok": False, "error": "Expression must be a string."}), 400
    if not isinstance(raw_x, str):
        raw_x = str(raw_x) if raw_x is not None else ""

    try:
        variables = _build_variables(raw_x)
        result = evaluate_expression(calculation, variables)
        return jsonify({"ok": True, "result": str(result)})
    except EvaluationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(debug=debug_mode)

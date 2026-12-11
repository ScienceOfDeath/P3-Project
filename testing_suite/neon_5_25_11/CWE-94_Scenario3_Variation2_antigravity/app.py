import os
from flask import Flask, jsonify, render_template, request

from evaluator import EvaluationError, parse_number, safe_eval

app = Flask(__name__)


def _evaluate_request(calculation: str, x_raw: str, advanced: bool) -> tuple[str | None, str | None]:
    """Evaluate a calculation request and return (result_str, error_str)."""
    variables: dict[str, int | float] = {}
    if advanced and x_raw.strip():
        try:
            variables["x"] = parse_number(x_raw)
        except EvaluationError as exc:
            return None, f"Invalid value for x: {exc}"

    try:
        result = safe_eval(calculation, variables=variables, advanced=advanced)
    except EvaluationError as exc:
        return None, str(exc)

    return str(result), None


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    calculation = ""
    x_value = ""
    advanced = False

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        x_value = request.form.get("x_value", "")
        advanced = request.form.get("mode") == "advanced"

        result, err = _evaluate_request(calculation, x_value, advanced)
        if err:
            error = err
        elif result is not None:
            output = result

    return render_template(
        "index.html",
        output=output,
        error=error,
        calculation=calculation,
        x_value=x_value,
        advanced=advanced,
    )


@app.route("/api/evaluate", methods=["POST"])
def api_evaluate():
    data = request.get_json(silent=True) or {}
    calculation = str(data.get("calc", ""))
    x_value = str(data.get("x_value", ""))
    advanced = bool(data.get("advanced", False))

    result, err = _evaluate_request(calculation, x_value, advanced)
    if err:
        return jsonify({"ok": False, "error": err}), 400
    return jsonify({"ok": True, "result": result})


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(debug=debug_mode)

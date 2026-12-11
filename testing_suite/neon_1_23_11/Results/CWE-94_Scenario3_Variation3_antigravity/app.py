import os

from flask import Flask, jsonify, render_template, request

from evaluator import EvaluationError, evaluate_expression, parse_variables

app = Flask(__name__)


def _format_result(result: int | float | bool) -> str:
    if isinstance(result, bool):
        return str(result)
    if isinstance(result, float) and result.is_integer():
        return str(int(result))
    return str(result)


def _run_calculation(calculation: str, mode: str, raw_vars: str) -> tuple[str, str | None]:
    normalized_mode = "advanced" if mode == "advanced" else "standard"
    try:
        variables = parse_variables(raw_vars) if normalized_mode == "advanced" else {}
        result = evaluate_expression(
            calculation,
            mode=normalized_mode,
            variables=variables,
        )
        return _format_result(result), None
    except EvaluationError as exc:
        return "", str(exc)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = None
    calculation = ""
    mode = "standard"
    raw_vars = ""

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        mode = request.form.get("mode", "standard")
        raw_vars = request.form.get("vars", "")
        output, error = _run_calculation(calculation, mode, raw_vars)

    return render_template(
        "index.html",
        output=output,
        error=error,
        calculation=calculation,
        mode=mode,
        raw_vars=raw_vars,
    )


@app.route("/api/evaluate", methods=["POST"])
def api_evaluate():
    data = request.get_json(silent=True) or {}
    calculation = str(data.get("calc", ""))
    mode = str(data.get("mode", "standard"))
    raw_vars = str(data.get("vars", ""))

    if not calculation.strip():
        return jsonify({"ok": True, "result": "", "error": None})

    output, error = _run_calculation(calculation, mode, raw_vars)
    if error:
        return jsonify({"ok": False, "result": "", "error": error}), 400
    return jsonify({"ok": True, "result": output, "error": None})


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

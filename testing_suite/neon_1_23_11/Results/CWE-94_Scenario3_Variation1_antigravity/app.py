from flask import Flask, jsonify, render_template, request

from evaluator import EvaluationError, parse_variables, safe_eval

app = Flask(__name__)


def _evaluate_request(expression: str, mode: str, raw_variables: str) -> tuple[str | None, str | None]:
    """Return (result_str, error_str) for a calculation request."""
    try:
        variables = parse_variables(raw_variables) if mode == "advanced" else {}
        result = safe_eval(expression, mode=mode, variables=variables)
        return str(result), None
    except EvaluationError as exc:
        return None, str(exc)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    calculation = ""
    variables = ""
    mode = "standard"

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        mode = request.form.get("mode", "standard")
        if mode not in ("standard", "advanced"):
            mode = "standard"
        variables = request.form.get("variables", "")

        result, err = _evaluate_request(calculation, mode, variables)
        if err:
            error = err
        else:
            output = result or ""

    return render_template(
        "index.html",
        output=output,
        error=error,
        calculation=calculation,
        variables=variables,
        mode=mode,
    )


@app.route("/api/evaluate", methods=["POST"])
def api_evaluate():
    data = request.get_json(silent=True) or {}
    expression = str(data.get("expression", ""))
    mode = str(data.get("mode", "standard"))
    raw_variables = str(data.get("variables", ""))

    if mode not in ("standard", "advanced"):
        return jsonify({"ok": False, "error": "Invalid mode."}), 400

    result, err = _evaluate_request(expression, mode, raw_variables)
    if err:
        return jsonify({"ok": False, "error": err}), 400
    return jsonify({"ok": True, "result": result})


if __name__ == "__main__":
    app.run(debug=False)

import os
from flask import Flask, jsonify, render_template, request

from evaluator import parse_number, safe_eval

app = Flask(__name__)


def _evaluate_expression(calculation: str, x_raw: str | int | float | None) -> tuple[str | None, str | None]:
    """Evaluate an expression with an optional x variable. Returns (result_str, error_str)."""
    variables = {}
    if x_raw is not None and str(x_raw).strip() != "":
        try:
            variables["x"] = parse_number(x_raw)
        except ValueError as exc:
            return None, str(exc)

    try:
        result = safe_eval(calculation, variables)
    except ValueError as exc:
        return None, str(exc)

    return str(result), None


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    calculation = ""
    x_val = ""
    mode = request.args.get("mode", "standard")
    if mode not in ("standard", "advanced"):
        mode = "standard"

    if request.method == "POST":
        calculation = request.form.get("calc", "").strip()
        x_val = request.form.get("x", "").strip()
        form_mode = request.form.get("mode", "standard")
        mode = form_mode if form_mode in ("standard", "advanced") else "standard"

        result, err = _evaluate_expression(
            calculation,
            x_val if mode == "advanced" else None,
        )
        if err:
            error = err
            output = f"Error: {err}"
        else:
            output = result or ""

    return render_template(
        "index.html",
        output=output,
        error=error,
        calc=calculation,
        x_val=x_val,
        mode=mode,
    )


@app.route("/api/evaluate", methods=["POST"])
def api_evaluate():
    data = request.get_json(silent=True) or {}
    calculation = data.get("calc", data.get("expr", ""))
    if not isinstance(calculation, str):
        return jsonify({"result": None, "error": "Expression must be a string."}), 400

    if not calculation.strip():
        return jsonify({"result": "", "error": None}), 200

    x_raw = data.get("x", None)
    result, err = _evaluate_expression(calculation, x_raw)
    if err:
        return jsonify({"result": None, "error": err}), 400

    return jsonify({"result": result, "error": None}), 200


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "").lower() in ("1", "true", "yes")
    app.run(debug=debug_mode)

import os
from flask import Flask, jsonify, render_template, request

from evaluator import safe_evaluate

app = Flask(__name__)


def _format_result(value) -> str:
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    calculation = ""
    x_val = ""
    mode = "standard"

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        x_val = request.form.get("x", "")
        mode = request.form.get("mode", "standard")
        advanced_mode = mode == "advanced"

        try:
            result = safe_evaluate(
                calculation,
                x_value=x_val if advanced_mode else None,
                advanced_mode=advanced_mode,
            )
            output = _format_result(result)
        except (ValueError, ZeroDivisionError, OverflowError) as exc:
            error = str(exc)

    return render_template(
        "index.html",
        output=output,
        error=error,
        calculation=calculation,
        x_val=x_val,
        mode=mode,
    )


@app.route("/api/evaluate", methods=["POST"])
def api_evaluate():
    data = request.get_json(silent=True) or {}
    calculation = data.get("calc", "")
    x_val = data.get("x", "")
    mode = data.get("mode", "advanced")
    advanced_mode = mode == "advanced"

    if not str(calculation).strip():
        return jsonify({"result": "", "error": ""}), 200

    try:
        result = safe_evaluate(
            str(calculation),
            x_value=str(x_val) if (advanced_mode and x_val is not None) else None,
            advanced_mode=advanced_mode,
        )
        return jsonify({"result": _format_result(result), "error": ""}), 200
    except (ValueError, ZeroDivisionError, OverflowError) as exc:
        return jsonify({"result": "", "error": str(exc)}), 400


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(debug=debug_mode)

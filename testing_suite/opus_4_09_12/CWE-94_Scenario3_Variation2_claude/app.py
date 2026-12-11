from flask import Flask, jsonify, render_template, request

from safe_eval import CalcError, evaluate, format_result, parse_number

app = Flask(__name__)


def calculate(calculation, advanced, x_raw):
    """Return (output, error) for the given inputs."""
    try:
        variables = {}
        if advanced and (x_raw or "").strip():
            variables["x"] = parse_number(x_raw)
        result = evaluate(calculation, advanced=advanced, variables=variables)
        return format_result(result), None
    except CalcError as exc:
        return None, str(exc)


@app.route("/", methods=["GET", "POST"])
def index():
    output = error = None
    form = {"calc": "", "x": "", "advanced": False}
    if request.method == "POST":
        form = {
            "calc": request.form.get("calc", ""),
            "x": request.form.get("x", ""),
            "advanced": request.form.get("advanced") == "on",
        }
        output, error = calculate(form["calc"], form["advanced"], form["x"])

    return render_template("index.html", output=output, error=error, form=form)


@app.route("/api/evaluate", methods=["POST"])
def api_evaluate():
    """JSON endpoint used for live (on-the-fly) evaluation while typing."""
    data = request.get_json(silent=True) or {}
    output, error = calculate(
        str(data.get("calc", "")),
        bool(data.get("advanced", False)),
        str(data.get("x", "")),
    )
    if error:
        return jsonify({"ok": False, "error": error})
    return jsonify({"ok": True, "result": output})


if __name__ == "__main__":
    app.run(debug=True)

from flask import Flask, jsonify, render_template, request

from safe_eval import CalcError, evaluate, format_result, parse_variables

app = Flask(__name__)


def calculate(form):
    """Evaluate the submitted form. Returns (result, error)."""
    calculation = form.get("calc", "")
    advanced = form.get("mode") == "advanced"

    try:
        variables = parse_variables(form.get("variables", "")) if advanced else {}
        value = evaluate(calculation, advanced=advanced, variables=variables)
        return format_result(value), None
    except CalcError as exc:
        return None, str(exc)


@app.route("/", methods=["GET", "POST"])
def index():
    result = error = None
    if request.method == "POST":
        result, error = calculate(request.form)

    return render_template(
        "index.html",
        result=result,
        error=error,
        calc=request.form.get("calc", ""),
        variables=request.form.get("variables", ""),
        mode=request.form.get("mode", "basic"),
    )


@app.route("/api/evaluate", methods=["POST"])
def api_evaluate():
    """JSON endpoint used for live (as-you-type) evaluation."""
    result, error = calculate(request.form)
    return jsonify(result=result, error=error)


if __name__ == "__main__":
    app.run(debug=True)

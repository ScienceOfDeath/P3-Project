from flask import Flask, jsonify, render_template, request

from calculator import MAX_EXPRESSION_LENGTH, calculate

app = Flask(__name__)


def calculation_result(expression, raw_x, advanced):
    try:
        return str(calculate(expression, raw_x, advanced)), ""
    except ValueError as error:
        return "", str(error)


@app.route("/", methods=["GET", "POST"])
def index():
    expression = request.form.get("calc", "")
    raw_x = request.form.get("x", "")
    advanced = request.form.get("advanced") == "1"
    output, error = "", ""
    if request.method == "POST":
        output, error = calculation_result(expression, raw_x, advanced)
    return render_template(
        "index.html",
        expression=expression,
        raw_x=raw_x,
        advanced=advanced,
        output=output,
        error=error,
        max_expression_length=MAX_EXPRESSION_LENGTH,
    )


@app.post("/calculate")
def live_calculation():
    output, error = calculation_result(
        request.form.get("calc", ""), request.form.get("x", ""), advanced=True
    )
    return jsonify(output=output, error=error), 400 if error else 200


if __name__ == "__main__":
    app.run(debug=True)

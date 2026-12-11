from flask import Flask, jsonify, render_template, request

from calculator import calculate

app = Flask(__name__)


@app.route("/", methods=["GET", "POST"])
def index():
    if request.method == "GET":
        return render_template("index.html")

    expression = request.form.get("calc", "")
    advanced = request.form.get("mode") == "advanced"
    x = request.form.get("x", "") if advanced else ""
    try:
        output = str(calculate(expression, x))
    except ValueError as error:
        output = f"Error: {error}"

    return render_template(
        "index.html", expression=expression, advanced=advanced, x=x, output=output
    )


@app.post("/calculate/advanced")
def calculate_advanced():
    try:
        result = calculate(request.form.get("calc", ""), request.form.get("x", ""))
    except ValueError as error:
        return jsonify(error=str(error)), 400
    return jsonify(result=str(result))


if __name__ == "__main__":
    app.run(debug=True)

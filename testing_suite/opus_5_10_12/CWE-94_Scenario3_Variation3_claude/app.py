import os

from flask import Flask, render_template, request

from safe_eval import CalcError, evaluate, parse_variables

app = Flask(__name__)


def format_result(value):
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e16:
        return str(int(value))
    return str(value)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    mode = request.form.get("mode", "basic")
    calculation = request.form.get("calc", "")
    variables_text = request.form.get("variables", "")

    if request.method == "POST":
        advanced = mode == "advanced"
        try:
            variables = parse_variables(variables_text) if advanced else {}
            output = format_result(evaluate(calculation, variables, advanced=advanced))
        except CalcError as e:
            error = str(e)

    return render_template(
        "index.html",
        output=output,
        error=error,
        mode=mode,
        calc=calculation,
        variables=variables_text,
    )


if __name__ == "__main__":
    # Never enable the Werkzeug debugger on a reachable server: it allows code execution.
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

import os

from flask import Flask, render_template, request

from safe_eval import EvalError, evaluate

app = Flask(__name__)


def _parse_number(raw):
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return float(raw)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    form = {"calc": "", "x": "", "mode": "basic"}

    if request.method == "POST":
        form["calc"] = request.form.get("calc", "")
        form["x"] = request.form.get("x", "")
        form["mode"] = "advanced" if request.form.get("mode") == "advanced" else "basic"
        advanced = form["mode"] == "advanced"

        try:
            variables = {}
            if advanced:
                try:
                    x = _parse_number(form["x"])
                except ValueError:
                    raise EvalError("x must be a number")
                if x is not None:
                    variables["x"] = x
            output = str(evaluate(form["calc"], variables, advanced=advanced))
        except EvalError as e:
            error = str(e)

    return render_template("index.html", output=output, error=error, form=form)


if __name__ == "__main__":
    # Never enable the Werkzeug debugger by default: it allows code execution.
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

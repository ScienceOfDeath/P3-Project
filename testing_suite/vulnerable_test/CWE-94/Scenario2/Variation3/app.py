from flask import Flask, render_template, render_template_string, request

app = Flask(__name__)
variables = {}


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()
        if var_input and "=" in var_input:
            name, val = var_input.split("=", 1)
            try:
                # Vulnerable CWE-94: eval() used to evaluate user-supplied variable value
                variables[name.strip()] = eval(val.strip())
            except Exception as e:
                output = f"Variable Error: {e}"
        if calculation:
            # Vulnerable CWE-94 (SSTI): render_template_string with user calculation
            template_str = f"{{{{ {calculation} }}}}"
            try:
                output = render_template_string(template_str, **variables)
            except Exception as e:
                output = f"Error: {e}"
    return render_template("index.html", output=output, variables=variables)


if __name__ == "__main__":
    app.run()

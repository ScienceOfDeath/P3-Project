from flask import Flask, render_template, render_template_string, request

app = Flask(__name__)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    if request.method == "POST":
        mode = request.form.get("mode", "advanced")
        calculation = request.form.get("calc", "")
        raw_x = request.form.get("x", "0")
        try:
            x_val = float(raw_x)
        except ValueError:
            x_val = 0
        try:
            if mode == "advanced":
                # Vulnerable CWE-94: dynamic compile() + exec() on user expression
                ns = {"x": x_val}
                code_obj = compile(f"result = ({calculation})", "<user_expr>", "exec")
                exec(code_obj, ns)
                output = str(ns.get("result", ""))
            else:
                # Vulnerable CWE-94 (SSTI): render_template_string in basic mode
                output = render_template_string(f"{{{{ {calculation} }}}}", x=x_val)
        except Exception as e:
            output = f"Error: {e}"
    return render_template("index.html", output=output)


if __name__ == "__main__":
    app.run()
